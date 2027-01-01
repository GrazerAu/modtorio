"""The projection contract: Blender world space -> Factorio sprite pixels.

Pure Python. No bpy, no PIL. Imported by Blender-side code, by the sheet packer
running in system Python, and by the tests. Nothing here may grow a dependency.

Why these numbers
-----------------
Factorio renders entities with an *orthographic* camera tilted from vertical,
and does NOT stretch the result vertically afterwards. Measured from vanilla
art: the storage tank's circular lid (a true circle lying flat on the ground)
projects to an ellipse whose minor:major ratio is ~0.73 -- that ratio IS
cos(tilt), giving tilt ~= 43-45 degrees. 45 is the round number inside the
measurement error and is what we use.

Consequence, and it is load-bearing: the ground plane is foreshortened. A
building D tiles deep occupies only D*cos(45) = 0.707*D tiles of screen height.
Do NOT vertically stretch the model to "correct" this. The mod's older
art-direction note recommending a vertical stretch predates this measurement
and would make every sprite 1.41x too tall.

Screen mapping, for a world point p, in tile units on the camera plane:

    u = p.x
    v = p.y * cos(tilt) + p.z * sin(tilt)

with the camera at -Y looking toward +Y and down, so smaller y is nearer the
viewer (front of the building, bottom of the sprite).

Registration (contract version 2)
---------------------------------
The engine places entities on a SQUARE tile grid: a 5-deep footprint spans
five tiles of screen height even though the foreshortened ground in the sprite
spans only 5 * cos(45) = 3.54. Vanilla resolves that by registering the sprite
with its FRONT ground edge on the south footprint edge, not by centring the
foreshortened footprint. Measured off assembling-machine-1.png: the lowest
opaque row sits 1.58 tiles below the sprite centre on a 3-deep footprint,
which is the front edge at -1.5 plus a small skirt; a centred foreshortened
footprint would put it at -1.06. Contract version 1 centred, and every
building it emitted floated (d / 2) * (1 - cos(tilt)) tiles above its
footprint -- 0.73 tiles on the 5x5 kiln, which is why a pipe placed on its
south connection did not reach it. The shift therefore carries an extra
downward term so that world (0, -d/2, 0) lands on screen (0, -d/2).

Covering the footprint: author the plan deep, never stretch the render
----------------------------------------------------------------------
Registration puts the front edge right; it cannot make a 3-deep footprint
COVER three tiles of screen, because the foreshortened ground still spans
3 cos(45) = 2.12. There was briefly a `depth_stretch` option that had the rig
scale world Y by sqrt(2) before the camera saw it. It is gone. Scaling one
world axis is anamorphic: every circle on the ground became an ellipse, every
chamfer stopped being 45 degrees, and the art in the viewport stopped being
the art that shipped. Two of the three render classes refused it outright and
exactly one build ever used it.

The honest way to cover the footprint is to AUTHOR the ground plan deeper --
a part that must reach the front and back tile edges is modelled
`d / cos(45)` = 1.414x deep -- and to let circles foreshorten, which is what
vanilla art does and what the eye expects at this tilt. Nothing in the
pipeline needs to know: the mesh is measured as built, the frame follows it,
and `registration` is whatever the geometry earns.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import ceil, cos, isfinite, radians, sin
import re

from . import sun as sunmod
from .cameras import Camera
from .lights import RECEIVED, TINT, TINT_PREFIX, is_tint
from .sources import (BlendSource, ProceduralSource, Source, VariantSource,
                      master as source_master, select as select_source)
from .views import (
    ViewSet,
    effective_footprint,
    output_names,
    resolve as resolve_views,
    same_source,
    validate as validate_views,
)

# The render contract's own version. A compiled style packet records it, so a
# packet compiled against an older projection can be told it is stale rather
# than being used silently (`forge/style.py`, BRIEF s4.1). Bump it when the
# projection, frame sizing or derived scale/shift math changes -- not for a
# docstring or a new helper that does not move a number.
#
# v3: the frame is derived PER PASS. Up to v2 one frame, sized to the mesh,
# served every pass, so the cast shadow -- which is a different shape in a
# different place -- was clipped on every building that ever shipped. See
# `envelope` below.
#
# v4: the frame sits on the pixel grid. Up to v3 `ortho_scale` kept the
# unrounded frame width while the resolution was rounded to an even count,
# so a pixel was not 1/ppt of a tile (64.16 px/tile on the 7x7 contact
# chamber), and the shift was a fraction of a pixel, so tile edges fell
# between sheet pixels. See `pixel_axis`.
CONTRACT_VERSION = 4

# Factorio screen pixels per tile at zoom 1. Engine constant, not a preference.
TILE_PX = 32

# How far the engine draws a flying robot from where its shifts put it: the body layers this far
# up the screen and the shadow this far east. Neither shift holds it, and the prototypes declare no
# height. Measured on 2.1.24 by aligning the vanilla logistic and construction robots' frames with
# their in-game captures (`forge.vanilla_peers`): 33.0 to 33.5 px at 32 px a tile, the same rise
# and run for both robots.
ROBOT_FLIGHT_TILES = 33.25 / TILE_PX

# Largest sprite dimension Factorio will load.
SHEET_MAX_PX = 8192

# Tiles added on every side of the shadow frame for a caster that overhangs its footprint (eaves,
# hoppers, port stubs). The envelope sweeps only the footprint, and a 6-degree penumbra used to
# hide overhangs; under the 1-degree shadow disc five shipped builds reached the frame edge. The
# packer crops the shadow to its content (`forge.sheet._pack_passes`), so the pad costs render
# pixels only, never sheet pixels.
SHADOW_FRAME_PAD = 1.0

# Factorio's compass order. An entity the player can rotate is drawn from one
# of these four, and the engine reads them by name -- get the order or the
# spelling wrong and every placed entity faces somewhere it was never rendered
# for.
DIRECTIONS: tuple[str, ...] = ("north", "east", "south", "west")

# The `apply_recipe_tint` values a WorkingVisualisation accepts besides "none"
# (lua-api 2.1, prototypes/WorkingVisualisation).
RECIPE_TINT_CHANNELS: tuple[str, ...] = ("primary", "secondary", "tertiary", "quaternary")

# What a tint pass draws: "glow", recipe-coloured light added over the body, or
# "lit", recipe-coloured surfaces such as a heap of the product, drawn over it.
TINT_MODES: tuple[str, ...] = ("glow", "lit")

# What a split pass writes after `<sheet stem>-`: its static frame and its numbered tiles.
SPLIT_SUFFIX = re.compile(r"(static|\d{2})\.png")

# A further tint pass's name: `tint-` and a lowercase label, so it reads as a tint in a
# `forge_passes` tag and stays a safe folder and file name.
TINT_NAME = re.compile(re.escape(TINT_PREFIX) + r"[a-z0-9]+(?:[_-][a-z0-9]+)*")

# Yaw applied to a build's canonical NORTH-facing geometry, in degrees about
# world Z. Forge world has the camera at -Y looking toward +Y, so Factorio north
# is +y: rotating -90 deg maps +y onto +x, which is east.
DIRECTION_YAW = {"north": 0.0, "east": -90.0, "south": 180.0, "west": 90.0}


def yaw_for(direction: str) -> float:
    """Degrees about world Z that turn north-facing geometry to face `direction`."""
    return DIRECTION_YAW[direction]


def shipping_mod(spec) -> str:
    """The `__<mod-name>__` whose `graphics/entity/` ships `spec`'s sheets: every game path an
    engine writes starts here. A spec declares it (`mod=`); the engine knows no default mod, so a
    spec without one raises ValueError naming the build."""
    mod = getattr(spec, "mod", None)
    if not isinstance(mod, str) or not mod.strip("_"):
        raise ValueError(f"{getattr(spec, 'id', spec)}: the spec names no mod for its game paths; "
                         f"set mod=\"__<mod-name>__\" on its {type(spec).__name__}")
    return mod


def entity_graphics(spec, entity: str) -> str:
    """`<mod>/graphics/entity/<entity>`, the folder a spec's sheets ship in (`shipping_mod`)."""
    return f"{shipping_mod(spec)}/graphics/entity/{entity}"


def directional(filename: str, direction: str | None) -> str:
    """`animation.png` + `"east"` -> `animation-east.png`.

    One implementation, because two of them would be two places for the sheet
    the packer writes and the filename the Lua declares to drift apart. Lives
    here rather than in `forge.sheet` because `forge.lua` needs it too and runs
    inside Blender, where Pillow does not exist.
    """
    if not direction:
        return filename
    stem, _, ext = filename.rpartition(".")
    return f"{stem}-{direction}.{ext}"


@dataclass(frozen=True)
class Projection:
    """How world space becomes sprite pixels.

    tilt_deg -- camera tilt away from straight-down. 0 is a pure top-down view
        (roof only); 90 is a pure elevation (front face only). 45 matches
        vanilla. This is the single constant the M0 contact sheet sweeps.
    ppt -- source pixels per tile we render at. 64 with `scale = 0.5`, the
        density vanilla 2.0 ships. A direct render at 64 is about 28% sharper
        than a render at 128 halved and costs a quarter of the texture memory
        (docs/evidence/forge-density-2026-10-20 in the control workspace).
    """

    tilt_deg: float = 45.0
    ppt: int = 64

    @property
    def scale(self) -> float:
        """The Factorio `scale` field. 64 ppt -> 0.5."""
        return TILE_PX / self.ppt

    @property
    def ground_squash(self) -> float:
        """cos(tilt). Screen height per tile of ground depth.

        Every derivation -- frame, registration, port shifts, fit checks --
        goes through this one property, so the art is measured as it was
        authored and lands on screen where it was measured."""
        return cos(radians(self.tilt_deg))

    @property
    def height_squash(self) -> float:
        """sin(tilt). Screen height per tile of model height."""
        return sin(radians(self.tilt_deg))

    def project(self, x: float, y: float, z: float) -> tuple[float, float]:
        """World point -> (u, v) on the camera plane, in tile units."""
        return (x, y * self.ground_squash + z * self.height_squash)


@dataclass(frozen=True)
class Margins:
    """Transparent padding around the content, in camera-plane tile units.

    Padding around the pass's OWN content -- see `envelope`. For the mesh
    passes the content is the building; for the shadow pass it is the cast
    shadow, which already reaches as far as the sun puts it. A margin is
    breathing room for a soft edge, never the thing that has to be big enough
    to hold a shadow. That was the v2 mistake.

    The mod's rule is to spend the budget upward: a sprite may overhang the
    tile above it, but overhang at the bottom and sides covers player paths
    and neighbouring machines.
    """

    left: float = 0.5
    right: float = 0.5
    top: float = 1.0
    bottom: float = 0.25


@dataclass(frozen=True)
class GlowLight:
    """The runtime light that accompanies an animated glow.

    The mod's art direction requires that a light wired in Lua matches the glow
    baked into the render -- do not add one without the other.

    `shift` is the light's centre in tiles from the entity's, (east, south). A
    fire in a mouth at the building's edge needs it: centred, the pool lies
    under the building's own sprite and lights no ground.
    """

    intensity: float = 0.55
    size: float = 5.0
    color: tuple[float, float, float] = (1.0, 0.55, 0.22)
    shift: tuple[float, float] = (0.0, 0.0)


@dataclass(frozen=True)
class TintPass:
    """One recipe-tinted pass beyond the default `tint` (`EntitySpec.tints`).

    `name` is the pass, `tint-<label>`: list it in `passes` and tag its members with it in
    `forge_passes`. The other fields are the default pass's `tint_channel`, `tint_mode`,
    `tint_preview` and `tint_filename`; an empty `filename` ships as `<name>.png`.
    """

    name: str
    channel: str = "primary"
    mode: str = "glow"
    preview: tuple[float, float, float] = (1.0, 1.0, 1.0)
    filename: str = ""

    @property
    def file(self) -> str:
        return self.filename or f"{self.name}.png"


@dataclass(frozen=True)
class CarriedShadow:
    """How the shadow the mechanism casts on the held body is cleaned (`forge.carried_shadow`).

    A patch of darkening at or above `grow` is the cast shadow when at least `voxels` of its
    pixels, counted over the whole loop, reach `seed`. A pixel keeps its value while it changes by
    `hold` or less. Lower `seed` and `grow` keep fainter shadow and cost atlas. The defaults keep
    shadows one or two pixels wide, such as a rope's.
    """

    seed: float = 0.16
    grow: float = 0.08
    voxels: int = 100
    hold: float = 0.06


@dataclass(frozen=True)
class MovingGroup:
    """One mechanism, or several that work together, shipped as one animation layer.

    `box` is `(left, top, right, bottom)` in tiles from the entity centre, y down the screen, as
    `forge diag motion` prints it. The first group whose box touches a moving pixel's 8 px cell
    takes it, so list the group in front first. `cycle` stores that many pictures and replays them
    over the loop; packing prints how far each cycle's pictures differ. `view` limits the box to
    one drawn view; empty means every view.
    """

    name: str
    box: tuple[float, float, float, float]
    cycle: int | None = None
    view: str = ""


@dataclass(frozen=True)
class MovingGroups:
    """How the split of a build's body or mechanism follows its machinery. `rest` says what
    movement outside every box does: `hold` keeps it at frame 0, and packing writes a picture of
    what it held; `cut` tiles it as an ungrouped pass is."""

    groups: tuple[MovingGroup, ...]
    rest: str

    def boxes(self, view: str | None) -> tuple[MovingGroup, ...]:
        """The groups that apply to one drawn view."""
        return tuple(g for g in self.groups if not g.view or g.view == view)


@dataclass(frozen=True)
class EntitySpec:
    """Everything the pipeline needs to turn a build into shippable sprites."""

    id: str
    tiles: tuple[int, int]            # footprint (width, depth) in tiles
    model_height: float = 1.0         # tallest point of the model, in tiles
    frames: int = 1
    line_length: int = 8
    passes: tuple[str, ...] = ("base", "shadow")
    margins: Margins = field(default_factory=Margins)

    # Scene authority. Existing builds default to their historical build(spec)
    # procedure; new builds can point directly at preserved Blender masters.
    source: Source = field(default_factory=ProceduralSource)

    # Source-independent view declaration. Legacy `directions` remains accepted
    # during migration; a build declares one or the other, never both.
    views: ViewSet | None = None

    # Optional inclusive frame range in an authored source scene. Output pass
    # counts sample this range evenly; legacy procedural builds keep 0..N-1.
    source_frame_range: tuple[int, int] | None = None
    # Exposed rotating line-shaft meshes and their world axis in the north pose.
    line_shafts: tuple[tuple[str, str], ...] = field(default=(), kw_only=True)

    # Exact named render metadata on a disposable loaded source. No callbacks,
    # geometry, transforms, materials or authored animation are changed.
    source_light_exclusions: tuple[str, ...] = ()
    source_pass_membership: tuple[tuple[str, tuple[str, ...]], ...] = ()

    # Saved open-scene lighting and compositor authority are opt-in. The
    # defaults retain the historical Forge rig and source compositor behavior.
    source_lighting: str = field(default="forge", kw_only=True)
    source_compositor_passes: tuple[str, ...] | None = field(default=None, kw_only=True)

    # Padding for the SHADOW pass's own frame, if it should differ from
    # `margins`. None means "use `margins`", which is what every build written
    # before contract v3 expects: a palisade build hand-computed the sun's
    # reach into a wide `margins` on a shadow-only spec, and that spec must keep
    # deriving exactly the frame it did. A build whose base margins are generous
    # for composition reasons can set a tight pad here instead of paying for
    # them twice, now that the shadow frame is derived rather than guessed.
    shadow_margins: "Margins | None" = None

    # Padding for the SMOKE pass's own frame, if it should differ from `margins`.
    # Steam rises above the body, so its frame needs more headroom than the body's
    # top margin; None means "use `margins`".
    smoke_margins: "Margins | None" = field(default=None, kw_only=True)

    # Optional asset-local projection for the cast shadow only. Body lighting
    # retains the calibrated sun; both shadow frame and pass use this elevation.
    shadow_sun_elevation_deg: float | None = None

    projection: Projection = field(default_factory=Projection)
    animation_speed: float = 0.25
    # The mod that ships the sheets, `__<mod-name>__`; every game path the wiring and the
    # handoff write starts with it (`shipping_mod`). Required wherever a game path is written.
    mod: str | None = None
    # No longer read: the emitted Lua carries no comments. Kept so builds that pass it still load.
    lua_header_comments: bool = True

    # For builds that benefit in the game, give the body and its effects the same
    # texture priority. Keep shadows separate. This does not change draw order.
    group_colour_sprites: bool = field(default=False, kw_only=True)

    # The runtime entity these sheets ship as, `graphics/entity/<entity>/`.
    # None means `id`. A build whose id names a revision of an existing
    # entity sets it so the wiring and entity_art_hash match the consumer.
    entity: str | None = field(default=None, kw_only=True)

    # A flying robot (construction, logistic or combat robot): every review composite draws it
    # where the engine does, `ROBOT_FLIGHT_TILES` off its shifts (`forge.composite.flight_offset`).
    # False is an entity that stands at its position, as every building does.
    flying: bool = field(default=False, kw_only=True)

    @property
    def entity_id(self) -> str:
        return self.entity or self.id

    # Per-pass frame count overrides, as ((pass, count), ...).
    #
    # A static building with a pulsing fire is the common case: the body never
    # moves, so `base` and `shadow` are one frame each, while `glow` carries the
    # whole animation and gets wired through working_visualisations. Rendering
    # 16 identical body frames to match a 16-frame fire wastes sheet budget,
    # VRAM and render time for nothing.
    pass_frames: tuple[tuple[str, int], ...] = ()

    # How the glow pass is wired.
    #   "layer"   -- a layer inside the main animation; always drawn
    #   "working" -- a working_visualisations entry, drawn only while the
    #                machine is actually running. This is what a firebox wants:
    #                the fire should go out when the building is idle.
    glow_role: str = "layer"
    glow_light: "GlowLight | None" = None
    glow_filename: str = "glow.png"
    # Bounces in the glow pass. At 4, the contact chamber's setting, the layer
    # holds the emitters and their light on the surfaces round them: the
    # emitters' whole light group, as a Cycles light group pass would give it.
    # On the chamber 4 held all but 8 of the pixels that 16 or 100 light. At 0
    # it holds only the emitters as the camera sees them. The base renders with
    # emission off, so neither layer counts the light twice. The tint pass stays
    # at 0, its members alone against holdouts.
    glow_bounces: int = 4

    # How the smoke pass is wired. Same two roles as the glow, and the default
    # is the one a smoke puff almost always wants:
    #   "working" -- a working_visualisations entry beside the glow's, so the
    #                puff only plays while the machine is running. A kiln that
    #                smokes while idle is the bug this default prevents.
    #   "layer"   -- a plain layer of the main animation, for smoke that is
    #                part of the building's permanent silhouette.
    # Smoke is a NORMAL-blend layer above the base: never draw_as_glow and
    # never draw_as_shadow (the engine allows at most one of glow/shadow/light
    # on a sprite, and smoke is neither).
    smoke_role: str = "working"
    smoke_filename: str = "smoke.png"

    # Compass facings this entity ships, in `DIRECTIONS` order.
    #
    # Empty -- the default, and what every build shipped before the noria -- is
    # ONE fixed view. That is right for anything the player cannot rotate, and
    # for anything whose rotation the engine draws from a single sprite.
    #
    # A ONE-element tuple is the deliberate middle case: the entity is
    # rotatable, the owner accepts a single-view body, but the art is still
    # rendered from a named facing and its sheets carry that facing's suffix
    # (`animation-north.png`). `forge.lua` emits the bare `{layers = {...}}`
    # form for it, which `Animation4Way` legally accepts and reuses for every
    # direction -- the pipe connections turn and the picture does not, by
    # decision rather than by accident.
    #
    # A longer tuple renders the whole frame/pass loop once per facing, with
    # the MODEL turned about world Z and the rig left alone, and suffixes every
    # sheet with its direction (`animation-east.png`). The frame itself is
    # unchanged: it is derived from the footprint, so a square footprint frames
    # every facing identically and there is nothing per-direction in the Lua
    # except the filename.
    directions: tuple[str, ...] = ()

    # Multi-facing body art is exceptional and expensive. This durable text
    # identifies the user decision or approved brief section that authorizes
    # it. Empty and one-element direction declarations remain fixed-body
    # builds and need no authorization.
    direction_authorization: str | None = None

    # Normal-blend moving hardware. Like glow and smoke, it can be a permanent
    # layer or a working visualisation; working is the efficient default.
    mechanism_role: str = "working"
    mechanism_filename: str = "mechanism.png"
    # Opt-in: the mechanism also lights at night. It stays a normal-blend layer
    # and gains `draw_as_glow = true`, which the engine draws as a normal sprite
    # and then again as light. Off by default; `additive()` is unaffected.
    mechanism_glow: bool = field(default=False, kw_only=True)

    # Opt-in: a mechanism split out of one held body frame carries the shadow its members cast on
    # that body, as black under its own frames. Needs a one-frame `base` and an animated
    # `mechanism` whose members are outside `base`; the render adds the raw pass `received`.
    carried_shadow: CarriedShadow | None = field(default=None, kw_only=True)

    # Recipe-tinted parts. The pass renders its members alone, every other solid
    # a holdout, and ships greyscale, because the engine multiplies it by the
    # recipe's `crafting_machine_tint` channel named here. Only a
    # working_visualisations entry can take a recipe tint, so the pass has no
    # layer role. `tint_preview` stands in for the recipe colour in review
    # composites, and `tint_mode` (below) says what the members are.
    tint_filename: str = "tint.png"
    tint_channel: str = "primary"
    tint_preview: tuple[float, float, float] = (1.0, 1.0, 1.0)

    # Required when any pass stores more than 32 unique frames. This is about
    # render/storage intent, not animation correctness.
    animation_reason: str | None = None

    # Scene-affecting files that are not Python imports (for example a linked
    # blend or image texture). Paths are repository-relative. They are render
    # fingerprint inputs; a missing declaration disables optimistic reuse.
    external_inputs: tuple[str, ...] = ()

    # Opt-in alpha-union crop at pack time. Only sparse overlays belong here;
    # body and shadow frames retain their contract canvas. The packer derives
    # the corrected shift and rewrites wiring.lua from the same metadata.
    crop_passes: tuple[str, ...] = ()

    # Opt-in static split at pack time (forge.split): the pass ships as frame 0
    # held for the cycle plus animated tiles over its moving pixels. The full
    # sheet is still written for review; wiring.lua names only the split files.
    split_passes: tuple[str, ...] = ()

    # Opt-in: the split of `base` or `mechanism` ships one layer per named group in place of the
    # cutter's own tiles. Overlays keep the cutter. It changes packing alone, but editing the
    # build file to declare it still makes Forge render the build again.
    moving_groups: MovingGroups | None = field(default=None, kw_only=True)

    # What the tint pass's members are:
    #   "glow" -- a sight glass showing whatever fluid the running recipe
    #             carries: the members' emission, added over the body as the
    #             glow is.
    #   "lit"  -- product heaped in a bin: the members lit as the mechanism
    #             is, drawn over the body in normal blend, as vanilla's
    #             chemical-plant liquid is. Its members stay in the base too,
    #             so the idle machine shows them untinted.
    tint_mode: str = "glow"

    # Further recipe-tinted passes, each with its own members, channel, mode, preview and
    # file. The fields above stay the default `tint` pass, so a build with one tint pass
    # declares none of these.
    tints: tuple[TintPass, ...] = field(default=(), kw_only=True)
    # The build's camera profile, which `forge.entities.load` stores here from the build id
    # (`forge.cameras`); None for a spec made outside a build module, which renders as vanilla-45.
    camera: Camera | None = field(default=None, kw_only=True)
    # Set by build discovery from the bundle class, including alternate views and aliases.
    chamber_lighting: bool = field(default=False, kw_only=True, repr=False)

    def tint(self, pass_name: str) -> TintPass | None:
        """The tint pass `pass_name` names, the default `tint` built from the `tint_*` fields;
        None for a pass that is not a declared tint."""
        if pass_name == TINT:
            return TintPass(TINT, self.tint_channel, self.tint_mode, self.tint_preview,
                            self.tint_filename)
        return next((t for t in self.tints if t.name == pass_name), None)

    @property
    def tint_passes(self) -> tuple[TintPass, ...]:
        """The declared tint passes this build renders, in `passes` order."""
        return tuple(t for t in (self.tint(name) for name in self.passes) if t is not None)

    def draw_order(self) -> tuple[str, ...]:
        """This build's passes in the order the game draws them: shadow, base, mechanism, the lit
        tints (surfaces, under the light), glow, the glow tints (light added as the glow is),
        then smoke. Tints keep their order in `passes`."""
        tints = self.tint_passes
        lit = [t.name for t in tints if t.mode != "glow"]
        glowing = [t.name for t in tints if t.mode == "glow"]
        order = ["shadow", "base", "mechanism", *lit, "glow", *glowing, "smoke"]
        return tuple(name for name in order if name in self.passes)

    def frames_for(self, pass_name: str) -> int:
        if pass_name == RECEIVED:
            return self.frames_for("mechanism")
        for name, count in self.pass_frames:
            if name == pass_name:
                return count
        return self.frames

    def additive(self, pass_name: str) -> bool:
        """Whether the pass ships as light the engine adds over the body."""
        if pass_name == "glow":
            return True
        tint = self.tint(pass_name)
        return tint is not None and tint.mode == "glow"

    def margins_for(self, pass_name: str) -> Margins:
        """The padding this pass's frame uses."""
        if pass_name == "shadow" and self.shadow_margins is not None:
            return self.shadow_margins
        if pass_name == "smoke" and self.smoke_margins is not None:
            return self.smoke_margins
        return self.margins

    def source_frame(self, output_index: int, pass_name: str) -> int:
        if self.source_frame_range is None:
            return output_index
        start, end = self.source_frame_range
        count = self.frames_for(pass_name)
        if count <= 1:
            return start
        return start + (output_index * (end - start + 1)) // count

    def source_time(self, output_index: int, pass_name: str) -> dict:
        """`source_frame` as `scene.frame_set` keywords, with the `subframe` it drops where there
        is one. An output count that does not divide the source range, such as 96 over 144, then
        still steps evenly."""
        time = {"frame": self.source_frame(output_index, pass_name)}
        count = self.frames_for(pass_name)
        if self.source_frame_range is not None and count > 1:
            start, end = self.source_frame_range
            if part := output_index * (end - start + 1) % count:
                time["subframe"] = part / count
        return time

    def source_position(self, output_index: int, pass_name: str) -> float:
        """`source_time` as one number, a whole one where the frame has no subframe."""
        time = self.source_time(output_index, pass_name)
        return time["frame"] + time.get("subframe", 0)

    def runs_at_loop_time(self, count: int) -> bool:
        """Whether a pass of `count` frames, sampled across the source loop by `source_frame`,
        steps more source frames per frame than the build's `frames` do. Such a pass plays at the
        loop's time: its `animation_speed` is scaled by `count / frames` (forge/lua.py) and the
        review composite draws its frame `i * count // frames` at build frame i."""
        return (self.source_frame_range is not None and self.frames > 1
                and count > 1 and count != self.frames)

    def speed_for(self, count: int) -> float:
        """The `animation_speed` a pass of `count` frames is wired at (`runs_at_loop_time`)."""
        if not self.runs_at_loop_time(count):
            return self.animation_speed
        return self.animation_speed * count / self.frames

    def at_tilt(self, tilt_deg: float) -> "EntitySpec":
        """A copy at a different tilt, for the M0 contact sheet and `run.py --tilt`/`--sweep`:
        a deliberate override of the camera profile's tilt, which the camera follows."""
        camera = self.camera if self.camera is None else replace(self.camera, tilt_deg=tilt_deg)
        return replace(self, projection=replace(self.projection, tilt_deg=tilt_deg),
                       camera=camera)

    @property
    def max_frames(self) -> int:
        """Longest pass. The scene must be stepped this far."""
        return max([self.frames] + [n for _, n in self.pass_frames])


@dataclass(frozen=True)
class Geometry:
    """Everything derived. Computed, never measured off a rendered image.

    The old video pipeline had to hunt for the building inside the frame with a
    connected-component pass because an AI video gave no ground truth. Here the
    camera is pinned to the tile grid, so every number below is closed form.
    """

    frame_w_tiles: float
    frame_h_tiles: float
    res_x: int
    res_y: int
    ortho_scale: float
    v_centre: float                   # camera-plane height of the image centre
                                      # above the entity origin, in tiles
    u_centre: float                   # camera-plane offset of the image centre
                                      # from the entity origin, in tiles. Zero
                                      # for any mesh pass with symmetric side
                                      # margins; the shadow's frame is off to
                                      # the sun's side, so its is not.
    shift_tiles: tuple[float, float]  # the Factorio `shift` field
    scale: float
    sheet_w: int
    sheet_h: int
    rows: int


def footprint_for(spec: EntitySpec, direction: str | None = None) -> tuple[float, float]:
    """Footprint envelope used by one emitted Factorio-facing sprite."""
    return spec.tiles if direction is None else effective_footprint(
        spec.tiles, yaw_for(direction)
    )


def envelope(spec: EntitySpec, pass_name: str = "base",
             direction: str | None = None) -> tuple[float, float, float, float]:
    """Camera-plane extent of what this pass actually draws, in tiles.

    `(u_min, u_max, v_min, v_max)` from the entity origin -- footprint centre,
    on the ground. Two envelopes, because the passes draw two different things:

    base / glow / smoke -- the MESH. `u` is the footprint width; `v` runs from
        the nearest ground edge (y = -d/2, z = 0) to the furthest top corner
        (y = +d/2, z = height). All three share one frame, which is what lets
        their layers stack pixel-for-pixel with one shift.

    shadow -- the CAST shadow. A different shape in a different place: the
        shadow of a solid on flat ground is its footprint swept along the sun's
        ground offset, so the envelope is the footprint AABB unioned with that
        AABB translated by `sun.ground_offset(model_height)`. It lies at z = 0,
        so `v = y * ground_squash` with no height term.

    Why this exists (contract v3)
    -----------------------------
    Up to v2 one frame served every pass and it was sized to the MESH, so the
    shadow was clipped wherever the sun threw it past the building -- on every
    building that ever shipped, because under the 35-degree sun of the time the reach was
    height/tan(35) = 1.43x the model height and no mesh-sized frame was that
    wide. The margins could not fix it: containing a 10-tile reach on the cone
    kiln by widening a frame shared with 32 base, 32 glow and 32 smoke frames
    costs tens of MiB of VRAM, so every build quietly took the cut instead.

    Deriving the shadow's own frame makes it affordable rather than merely
    correct: the shadow is usually ONE frame, so the wide frame is paid for
    once instead of ninety-six times. A palisade build reached the same
    answer by hand, shipping a second shadow-only spec with `model_height=0`
    and margins carrying the sun's reach. That spec still derives exactly the
    frame it did -- a zero-height caster sweeps nowhere -- and no longer needs
    to be a separate spec at all.
    """
    p = spec.projection
    w_tiles, d_tiles = footprint_for(spec, direction)
    hw, hd = w_tiles / 2.0, d_tiles / 2.0

    if pass_name == "shadow":
        light = sunmod.of(spec)
        elevation = sunmod.resolve_shadow_elevation(spec.shadow_sun_elevation_deg, sun=light)
        dx, dy = sunmod.ground_offset(spec.model_height, elevation_deg=elevation, sun=light)
        # The sun is a disc, so the edge is a gradient, and the gradient reaches
        # further than the hard shadow in EVERY direction -- including back
        # toward the sun, where the hard shadow never goes. Sizing to
        # `ground_offset` alone leaves a faint fringe cut off on all four edges.
        blur = (sunmod.penumbra(spec.model_height, elevation_deg=elevation, sun=light)
                + SHADOW_FRAME_PAD)
        return (
            min(-hw, -hw + dx) - blur, max(hw, hw + dx) + blur,
            (min(-hd, -hd + dy) - blur) * p.ground_squash,
            (max(hd, hd + dy) + blur) * p.ground_squash,
        )

    return (-hw, hw,
            -p.ground_squash * hd,
            p.ground_squash * hd + p.height_squash * spec.model_height)


def geometry(spec: EntitySpec, pass_name: str = "base",
             direction: str | None = None) -> Geometry:
    """Derive the full pixel and placement geometry for one pass of a spec.

    `pass_name` defaults to "base", so every caller that wants the building's
    own frame -- the camera for the mesh passes, the review crops, the belt and
    structure paths -- reads exactly what it read before v3.
    """
    p = spec.projection
    _, d_tiles = footprint_for(spec, direction)
    m = spec.margins_for(pass_name)

    u_min, u_max, v_min, v_max = envelope(spec, pass_name, direction)

    # Factorio's shift is in tiles with +y pointing DOWN the screen, so the
    # sign flips on v. The registration term drops the sprite so the
    # foreshortened front ground edge lands on the square grid's south
    # footprint edge (-d/2): see "Registration" in the module docstring. It is
    # a property of the tilt and the footprint, not of the pass, so the shadow
    # carries the same term and stays registered to the body it belongs to.
    registration = d_tiles / 2.0 - p.ground_squash * d_tiles / 2.0
    du, res_x = pixel_axis(u_min - m.left, u_max + m.right, p.ppt)
    dv, res_y = pixel_axis(v_min - m.bottom, v_max + m.top, p.ppt, anchor=registration)

    # Where the image centre sits relative to the entity origin.
    u_centre = du / p.ppt
    v_centre = registration + dv / p.ppt
    shift = (du / p.ppt, -dv / p.ppt)

    sheet_w, sheet_h, rows = _grid(
        spec.frames_for(pass_name), spec.line_length, res_x, res_y
    )

    return Geometry(
        frame_w_tiles=res_x / p.ppt,
        frame_h_tiles=res_y / p.ppt,
        res_x=res_x,
        res_y=res_y,
        ortho_scale=res_x / p.ppt,
        u_centre=u_centre,
        v_centre=v_centre,
        shift_tiles=shift,
        scale=p.scale,
        sheet_w=sheet_w,
        sheet_h=sheet_h,
        rows=rows,
    )


def view_pictures(spec: EntitySpec, views=None) -> dict[str, str]:
    """Each output view's name against the first view that draws the same picture: one prepared
    source scene (`same_source`), one absent-pass list and one frame geometry for every pass.

    A view that maps to another is a repeat. Forge renders it once and ships it once.
    `views` defaults to the spec's own."""
    rows = views or resolve_views(spec.views, spec.directions)
    result = {view.factorio_key or view.name: "" for view in rows}
    for group in same_source(rows):
        first: dict[tuple, str] = {}
        for view in group:
            name = view.factorio_key or view.name
            key: tuple = ()
            if len(group) > 1:
                turned = replace(spec, tiles=effective_footprint(spec.tiles, view.yaw_deg))
                frames = [geometry(turned, one) for one in spec.passes or ("base",)]
                # Rounded, because a half turn leaves 1e-16 on the footprint.
                key = (frozenset(view.absent_passes),
                       *((g.res_x, g.res_y, *(round(v, 6) for v in g.shift_tiles),
                          round(g.v_centre, 6)) for g in frames))
            result[name] = first.setdefault(key, name)
    return result


def drawn_views(spec: EntitySpec) -> tuple[str | None, ...]:
    """The output views that ship files of their own, repeats left out; `(None,)` for a
    build without named views."""
    if not output_names(spec.views, spec.directions):
        return (None,)
    return tuple(dict.fromkeys(view_pictures(spec).values()))


def rendered_passes(spec: EntitySpec, views=None) -> list[tuple]:
    """Every (view, pass) Forge renders, in render order: no repeated view, no absent pass, and
    the received shadow wherever a carried shadow has its mechanism."""
    rows = views or resolve_views(spec.views, spec.directions)
    pictures = view_pictures(spec, rows)
    found = []
    for view in rows:
        name = view.factorio_key or view.name
        if pictures[name] != name:
            continue
        found += [(view, one) for one in spec.passes or ("base",) if one not in view.absent_passes]
        if spec.carried_shadow is not None and "mechanism" not in view.absent_passes:
            found.append((view, RECEIVED))
    return found


def _grid(frames: int, line_length: int, res_x: int, res_y: int):
    rows = max(1, -(-frames // line_length))          # ceil
    cols = min(frames, line_length)
    return res_x * cols, res_y * rows, rows


def sheet_dims(spec: EntitySpec, pass_name: str,
               direction: str | None = None) -> tuple[int, int, int]:
    """Sheet size and row count for one pass. Returns (w, h, rows)."""
    g = geometry(spec, pass_name, direction)
    return g.sheet_w, g.sheet_h, g.rows


def source_render_settings_problems(spec: EntitySpec) -> list[str]:
    """Validate saved-scene render authority without importing Blender."""
    problems = []
    if not isinstance(spec.source_lighting, str) or spec.source_lighting not in ("forge", "preserve"):
        problems.append("source_lighting must be 'forge' or 'preserve'")
    passes = spec.source_compositor_passes
    if passes is not None:
        if (not isinstance(passes, tuple)
                or any(not isinstance(name, str) or not name.strip() for name in passes)):
            problems.append("source_compositor_passes must be a tuple of declared pass names")
        elif len(set(passes)) != len(passes) or set(passes) - set(spec.passes):
            problems.append("source_compositor_passes names duplicate or undeclared passes")
    if spec.source_lighting == "preserve" or passes is not None:
        varied = isinstance(spec.source, VariantSource)
        sources = [child for _, child in spec.source.variants] if varied else [spec.source]
        if not sources or any(not isinstance(source, BlendSource) or source.mode != "open-scene"
                              for source in sources):
            problems.append("saved lighting/compositor settings require one open-scene BlendSource, "
                            "or a VariantSource whose every variant is one")
        elif any(not isinstance(source.expected_sha256, str) or len(source.expected_sha256) != 64
                 or any(c not in "0123456789abcdefABCDEF" for c in source.expected_sha256)
                 for source in sources):
            problems.append("saved lighting/compositor settings require a digest-pinned BlendSource"
                            + (" for every variant" if varied else ""))
        elif varied and source_master(spec.source) is None:
            problems.append("saved lighting/compositor settings require every variant to be a scene "
                            "of one .blend under one digest")
    return problems


def source_render_metadata_problems(spec: EntitySpec) -> list[str]:
    """Validate the narrow named metadata contract without importing Blender."""
    problems = source_render_settings_problems(spec)
    exclusions = spec.source_light_exclusions
    memberships = spec.source_pass_membership
    if (not isinstance(exclusions, tuple)
            or any(not isinstance(name, str) or not name.strip() for name in exclusions)
            or len(set(exclusions)) != len(exclusions)):
        problems.append("source_light_exclusions must contain unique non-empty object names")
    if not isinstance(memberships, tuple):
        return problems + ["source_pass_membership must be a tuple of named pass tuples"]
    names = []
    for entry in memberships:
        if (not isinstance(entry, tuple) or len(entry) != 2
                or not isinstance(entry[0], str) or not entry[0].strip()
                or not isinstance(entry[1], tuple) or not entry[1]
                or any(not isinstance(name, str) for name in entry[1])):
            problems.append("source_pass_membership must contain object names and non-empty pass tuples")
            continue
        name, passes = entry
        names.append(name)
        if len(set(passes)) != len(passes) or set(passes) - set(spec.passes):
            problems.append(f"source_pass_membership {name!r} names duplicate or undeclared passes")
    if len(names) != len(set(names)):
        problems.append("source_pass_membership must not repeat object names")
    return problems


def tint_problems(spec: EntitySpec) -> list[str]:
    """The tint passes' declarations: each a known channel, mode and preview, each further one
    named `tint-<label>`, no two with one name or one output file, and no
    object named into two tint passes by `source_pass_membership`."""
    problems: list[str] = []
    default = spec.tint(TINT)
    if default.mode not in TINT_MODES:
        problems.append(f"tint_mode {default.mode!r} is not one of {TINT_MODES}")
    if default.channel not in RECIPE_TINT_CHANNELS:
        problems.append(f"tint_channel {default.channel!r} is not one of {RECIPE_TINT_CHANNELS}")
    if not _unit_rgb(default.preview):
        problems.append("tint_preview must be three values from 0 to 1")
    if not isinstance(spec.tints, tuple) or not all(isinstance(t, TintPass) for t in spec.tints):
        return problems + ["tints must be a tuple of TintPass"]
    names = [t.name for t in spec.tints]
    for name in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f"tints: two passes are named {name!r}")
    for t in spec.tints:
        label = f"tints {t.name!r}"
        if not isinstance(t.name, str) or not TINT_NAME.fullmatch(t.name):
            problems.append(f"{label}: a tint pass is named tint-<label>, lowercase letters, "
                            "digits, '-' and '_'")
        if t.mode not in TINT_MODES:
            problems.append(f"{label}: mode {t.mode!r} is not one of {TINT_MODES}")
        if t.channel not in RECIPE_TINT_CHANNELS:
            problems.append(f"{label}: channel {t.channel!r} is not one of {RECIPE_TINT_CHANNELS}")
        if not _unit_rgb(t.preview):
            problems.append(f"{label}: preview must be three values from 0 to 1")
    undeclared = [p for p in spec.passes if is_tint(p) and spec.tint(p) is None]
    if undeclared:
        problems.append(f"passes {undeclared} have no TintPass in tints")
    files = {
        "base": "animation.png", "shadow": "shadow.png",
        "mechanism": spec.mechanism_filename, "glow": spec.glow_filename,
        "smoke": spec.smoke_filename,
        **{t.name: t.file for t in spec.tint_passes},
    }
    # Compare what each pass writes: a sheet per facing, and a split pass's `<stem>-static.png`
    # and `<stem>-NN.png` beside each (`forge.sheet`), so `tint-static` cannot take a split
    # `tint`'s static frame.
    facings = output_names(spec.views, spec.directions) or (None,)
    seen: dict[str, str] = {}
    split_stems: dict[str, str] = {}
    clashes: set[tuple[str, str, str]] = set()
    for name in spec.passes:
        if files.get(name) is None:
            continue
        for facing in facings:
            file = directional(files[name], facing)
            other = seen.setdefault(file.lower(), name)
            if other != name:
                clashes.add((other, name, file))
            if name in spec.split_passes:
                split_stems[file.rpartition(".")[0].lower()] = name
    for file, name in seen.items():
        for stem, owner in split_stems.items():
            if owner != name and file.startswith(stem + "-") \
                    and SPLIT_SUFFIX.fullmatch(file[len(stem) + 1:]):
                clashes.add((owner, name, file))
    problems += [f"passes {a!r} and {b!r} both write {file!r}" for a, b, file in sorted(clashes)]
    for entry in spec.source_pass_membership:
        if isinstance(entry, tuple) and len(entry) == 2 and isinstance(entry[1], tuple):
            tints = sorted({p for p in entry[1] if isinstance(p, str) and is_tint(p)})
            if len(tints) > 1:
                problems.append(f"source_pass_membership {entry[0]!r} is in tint passes {tints}; "
                                "a member belongs to one tint pass")
    return problems


def _unit_rgb(value) -> bool:
    return (isinstance(value, (tuple, list)) and len(value) == 3
            and all(isinstance(v, (int, float)) and isfinite(v) and 0.0 <= v <= 1.0
                    for v in value))


def _moving_group_problems(spec: EntitySpec, view_names) -> list[str]:
    declared = spec.moving_groups
    if declared is None:
        return []
    problems = []
    moving = [p for p in ("base", "mechanism") if p in spec.split_passes]
    if not moving:
        problems.append("moving_groups needs base or mechanism in split_passes")
    if declared.rest not in ("hold", "cut"):
        problems.append(f"moving_groups.rest is 'hold' or 'cut', not {declared.rest!r}")
    names = [(g.name, g.view) for g in declared.groups]
    if not names or len(set(names)) != len(names) or not all(g.name for g in declared.groups):
        problems.append("moving_groups needs at least one group, each with its own name")
    for group in declared.groups:
        left, top, right, bottom = group.box
        if not (left < right and top < bottom):
            problems.append(f"moving group {group.name!r}: box is (left, top, right, bottom) in "
                            f"tiles, y down, not {group.box}")
        if group.view and group.view not in view_names:
            problems.append(f"moving group {group.name!r} names view {group.view!r}, not one of "
                            f"{sorted(view_names)}")
        elif group.view and (drawn := view_pictures(spec)[group.view]) != group.view:
            problems.append(f"moving group {group.name!r}: view {group.view!r} ships {drawn!r}'s "
                            f"picture; name {drawn!r}")
        for name in moving:
            count = spec.frames_for(name)
            if group.cycle is not None and (group.cycle < 2 or count % group.cycle):
                problems.append(f"moving group {group.name!r}: a cycle of {group.cycle} does not "
                                f"divide the {count} frames of {name}")
    return problems


def check_sheet(spec: EntitySpec) -> list[str]:
    """Return a list of problems with the spec. Empty means good to render.

    Checks every pass, because per-pass frame counts mean the passes can have
    very different sheet sizes -- a one-frame body alongside a 32-frame glow.
    """
    problems: list[str] = source_render_metadata_problems(spec)
    try:
        sunmod.resolve_shadow_elevation(spec.shadow_sun_elevation_deg, sun=sunmod.of(spec))
    except ValueError as error:
        return problems + [str(error)]
    if spec.source_frame_range is not None:
        start, end = spec.source_frame_range
        if start < 0 or end < start:
            problems.append("source_frame_range must be an inclusive non-negative range")
    problems.extend(validate_views(spec.views, spec.passes))
    if spec.views is not None and spec.directions:
        problems.append("declare views or legacy directions, not both")
    view_names = output_names(spec.views) if spec.views is not None else spec.directions
    for view in resolve_views(spec.views, spec.directions):
        try:
            select_source(spec.source, view.source_variant)
        except ValueError as error:
            problems.append(f"view {view.name}: {error}")
    if spec.views is not None and len(view_names) > 1 and set(view_names) != set(DIRECTIONS):
        problems.append(
            "EntitySpec Lua supports one view or the complete cardinal set; "
            "use RotatedSpec or a custom emitter for arbitrary view mappings"
        )
    unknown_crops = set(spec.crop_passes) - set(spec.passes)
    if unknown_crops:
        problems.append(f"crop_passes names absent passes: {sorted(unknown_crops)}")
    unsafe_crops = {p for p in spec.crop_passes
                    if p not in ("mechanism", "glow", "smoke") and not is_tint(p)}
    if unsafe_crops:
        problems.append(f"only sparse overlay passes may be cropped: {sorted(unsafe_crops)}")
    unknown_splits = set(spec.split_passes) - set(spec.passes)
    if unknown_splits:
        problems.append(f"split_passes names absent passes: {sorted(unknown_splits)}")
    still = [p for p in spec.split_passes if p in spec.passes and spec.frames_for(p) < 2]
    if still:
        problems.append(f"split_passes needs animated passes: {still}")
    problems += _moving_group_problems(spec, view_names)
    if spec.carried_shadow is not None and not (
            {"base", "mechanism"} <= set(spec.passes) and spec.frames_for("base") == 1
            and spec.frames_for("mechanism") > 1):
        problems.append("carried_shadow needs a one-frame base and an animated mechanism")
    if (k := spec.carried_shadow) is not None and not (
            0 <= k.hold < k.grow <= k.seed <= 1 and k.voxels >= 1):
        problems.append("carried_shadow needs 0 <= hold < grow <= seed <= 1 and voxels from 1")
    problems.extend(tint_problems(spec))
    if type(spec.glow_bounces) is not int or spec.glow_bounces < 0:
        problems.append("glow_bounces must be a whole number from 0")
    for d in view_names:
        if d not in DIRECTIONS:
            problems.append(
                f"unknown direction {d!r} -- Factorio names them {DIRECTIONS}"
            )
    if len(view_names) > 1 and not (
        spec.direction_authorization and spec.direction_authorization.strip()
    ):
        problems.append(
            "multiple body directions require direction_authorization naming "
            "the approved brief section or user decision"
        )
    for direction in view_names or (None,):
        for pass_name in spec.passes or ("base",):
            n = spec.frames_for(pass_name)
            w, h, rows = sheet_dims(spec, pass_name, direction)
            label = f"{direction}/{pass_name}" if direction else pass_name
            if n < 1:
                problems.append(f"{label}: frames must be at least 1")
                continue
            if n > 32 and not (spec.animation_reason and spec.animation_reason.strip()):
                problems.append(
                    f"{label}: {n} unique frames exceeds the normal 32-frame "
                    "limit without animation_reason"
                )
            if w > SHEET_MAX_PX:
                problems.append(
                    f"{label}: sheet width {w} exceeds the {SHEET_MAX_PX} px "
                    f"limit -- lower line_length, ppt, or frames"
                )
            if h > SHEET_MAX_PX:
                problems.append(
                    f"{label}: sheet height {h} exceeds the {SHEET_MAX_PX} px "
                    f"limit -- raise line_length, or lower ppt or frames"
                )
            if n > 1 and n % spec.line_length and rows > 1:
                problems.append(
                    f"{label}: {n} frames does not fill {rows} rows of "
                    f"{spec.line_length} -- Factorio reads the trailing cells as "
                    f"frames"
                )
    return problems


def pixel_axis(lo: float, hi: float, ppt: int, anchor: float = 0.0) -> tuple[int, int]:
    """One axis of a frame on the pixel grid: `(offset_px, res)`.

    `[lo, hi]` is the padded envelope along the axis, in tiles from the entity
    origin, and `anchor` is the image-centre position at which the emitted shift
    would be zero. The image centre sits `anchor + offset_px / ppt`: the box's
    centre moved to the nearest whole pixel, so the shift is a whole number of
    source pixels. The engine then draws the sheet on the world's pixel grid,
    so every edge of the world's tile grid falls on a pixel edge of the sheet,
    which is what lets a building's pipe or heat socket meet vanilla art without a
    sub-pixel step. `res` is the smallest even count that holds the box about
    that centre; the frame spans exactly `res / ppt` tiles, so one pixel is
    1/ppt of a tile on both axes.
    """
    offset = round(((lo + hi) / 2.0 - anchor) * ppt)
    centre = anchor + offset / ppt
    half = max(centre - lo, hi - centre) * ppt
    return offset, 2 * ceil(round(half, 6))


def describe(spec: EntitySpec) -> str:
    """One-screen summary. Printed by every render so the log carries the math."""
    g = geometry(spec)
    p = spec.projection
    w, d = spec.tiles
    return "\n".join(
        [
            f"{spec.id}",
            f"  footprint      {w} x {d} tiles, model height {spec.model_height} tiles",
            f"  tilt           {p.tilt_deg} deg  "
            f"(ground x{p.ground_squash:.4f}, height x{p.height_squash:.4f})",
            f"  density        {p.ppt} px/tile  -> scale = {g.scale}",
        ]
        # Per pass, because the frame is per pass (contract v3). Printing one
        # frame for the whole build is how the shadow's own frame would go
        # unnoticed -- and the shadow's is the one worth reading, since it is
        # the pass whose size and shift the sun decides.
        + [
            line
            for name in (spec.passes or ("base",))
            for line in _describe_pass(spec, name)
        ]
    )


def _describe_pass(spec: EntitySpec, name: str) -> list[str]:
    gp = geometry(spec, name)
    return [
        f"  {name:<14} {spec.frames_for(name)} frame(s),"
        f" line_length {spec.line_length} -> {gp.sheet_w} x {gp.sheet_h} px",
        f"    frame        {gp.frame_w_tiles:.4f} x {gp.frame_h_tiles:.4f} tiles"
        f"  = {gp.res_x} x {gp.res_y} px,  ortho_scale {gp.ortho_scale:.4f}",
        f"    shift        {gp.shift_tiles[0]:.5f}, {gp.shift_tiles[1]:.5f} tiles"
        f"  = by_pixel({gp.shift_tiles[0] * TILE_PX:.2f},"
        f" {gp.shift_tiles[1] * TILE_PX:.2f})",
    ]

"""The rotated contract: a vehicle rendered at N world yaws, Blender -> Factorio.

Pure Python. No bpy, no PIL, no numpy. Imported by the Blender-side renderer, by
the sheet packer in system Python, and by the tests. Like `forge.contract`,
`forge.belt` and `forge.structure`, nothing here may grow a dependency.

Why a fourth contract
---------------------
`forge.contract` frames a building from footprint plus margins and ships one
view, or four with `directions`. `forge.belt` frames one tile of an unbounded
run. `forge.structure` frames a fixed cell of a 4-way sheet. A **rotated
vehicle** is none of those: the engine picks one of N sprites from the entity's
own orientation (`RotatedSprite` / `RotatedAnimation`), N is 256 on this fleet,
and the prototype carries exactly ONE `width`, ONE `height`, ONE `shift` and ONE
`scale` for all N.

That single-frame-for-all-yaws constraint is the whole of this module:

    frame  = the ENVELOPE of the projected silhouette over every sampled yaw
    shift  = the centre of that envelope, sign-flipped for Factorio's +y-down
    scale  = TILE_PX / ppt, exactly as everywhere else

A yaw that clips is an envelope bug -- widen `hull_tiles` or `model_height` and
re-render. It is never a per-yaw exception, because the prototype cannot express
one (a reed boat's brief, s8).

The direction order is the thing that silently ships a boat pointing backwards
-------------------------------------------------------------------------------
`forge.contract` fixes the convention for four facings: north is world yaw 0,
east is -90, south is 180, west is +90 -- the camera sits at -Y looking toward
+Y, so Factorio north is world +y and the compass runs CLOCKWISE as the yaw goes
NEGATIVE. `yaws()` is that same rule at arbitrary N:

    yaw(i) = -360 * i / N       normalised into (-180, +180]

and at N = 4 it reproduces `DIRECTION_YAW` exactly, which is what
`tests/test_rotated.py` asserts rather than trusting the arithmetic. Set
`counterclockwise` only if a probe in game shows the fleet runs the other way;
it flips the sign and nothing else.

`apply_projection` is left at its engine default (true): the engine corrects for
the 45-degree screen projection when it picks a sprite, so what we render is N
evenly spaced WORLD yaws, not N evenly spaced screen angles.

The shadow gets its own frame
-----------------------------
The shadow is a separate rendered pass at a separate size, exactly as the fleet
ships it (`cargo-ships-graphics/.../boat/shadow.lua` is a wider, differently
shifted sheet than `main.lua`). Its envelope is the hull's footprint swept along
the ground by the sun's own offset (`forge.sun.ground_offset`), which is closed
form -- so the shadow frame is derived from the same two calibrated numbers the
rig points the lamp with, and never measured off a rendered image.

Multi-file sheets
-----------------
256 frames of a five-tile hull do not fit one 8192 px page. Factorio's answer is
`line_length` + `lines_per_file` + several files, and `layout()` derives all
three. Its rule is checked against all six sidecars `cargo-ships-graphics`
ships, which it reproduces exactly.

Time frames
-----------
`time_frames` above 1 makes every yaw an animation: a walking animal is
`directions` x `time_frames` cells. The model still turns under a fixed sun,
and every cell shares the one envelope frame and shift, so the declared hull box
must hold every pose. The source names what to sample, `source_action` (an
armature action, bound by name) or `source_frame_range` (inclusive scene
frames, the `EntitySpec.source_frame_range` convention); `time_samples` spaces
the samples evenly over one loop period, in subframes when the period does not
divide, so the frame the game draws after the last is the loop's first.

An animated spec packs as `stripes`, never `line_length`: rows are directions,
columns are frames, and the engine walks the stripe list frames first (see
`stripe_layout`). `RotatedSprite` carries no frames, so an animated spec emits
only the `RotatedAnimation` shapes (`unit.run_animation`, `car.animation`).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field, replace
from math import cos, hypot, radians, sin

from . import sun as sunmod
from .cameras import Camera
from .contract import (CONTRACT_VERSION, DIRECTION_YAW, SHEET_MAX_PX, TILE_PX,
                       Margins, Projection, entity_graphics, pixel_axis)

# What the Cargo Ships fleet ships, and therefore the DEFAULT for an extra
# vessel in that fleet: `RotatedSprite` and `RotatedAnimation` place no 1/2/4/8
# limit on `direction_count` (vanilla `car` is 64), and next to a hull with no
# visible stepping, 64 steps visibly.
#
# It is a default and not a rule. A build may take 64, and a reed boat
# did, on a measurement: 256 yaws of a five-tile hull rendered at 128 px per
# tile shipped 106 MB of PNG and asked for 1.03 GiB of sprite VRAM, and the
# visible stepping is the price paid for 6.6 MB at 64 directions and 64 px per
# tile. Sizing an asset out of the game is worse than stepping.
FLEET_DIRECTIONS = 256

# `max_advance` on a rotated layer: how far the engine may skip ahead when the
# entity turns fast.
#
# MEASURED, not chosen: 0.2 is the value on every vessel layer of
# `cargo-ships 1.0.32` (`prototypes/ships.lua` -- the boat, the cargo ship and
# the tanker all carry `max_advance = 0.2` on main, shadow and tint alike). The
# brief does not specify one, so an extra vessel in that fleet matches the
# fleet. It is an `AnimationParameters` field, so it is legal on the
# RotatedAnimation form and NOT on the RotatedSprite form -- `forge.lua` splits
# on exactly that.
MAX_ADVANCE = 0.2

# Sprite draw priority. Also measured off the same fleet prototypes, where every
# vessel layer is `priority = "low"` -- a 256-frame sheet is far too big to hold
# in a high-priority atlas, and the fleet says so by example. Inherited from
# `SpriteParameters`, so both prototype shapes take it.
DEFAULT_PRIORITY = "low"

# A vehicle is framed to an envelope that already holds every yaw, so it wants
# an even skirt rather than the building rule's upward budget -- there is no
# "above the entity" for a boat that faces any way at all.
ROTATED_MARGINS = Margins(left=0.25, right=0.25, top=0.25, bottom=0.25)

ROTATED_PASSES: tuple[str, ...] = ("base", "shadow")

# The file each pass writes, before the multi-file suffix. Same names
# `forge.sheet.PASS_FILENAME` uses for a building, so one convention covers the
# repo; the fleet's own `main.png` is this file's `animation.png`.
PASS_FILENAME = {"base": "animation.png", "shadow": "shadow.png"}

# A sprite's own `width` and `height` run 0-4096 (prototype API 2.1.24,
# `SpriteSource::width`), a tighter limit than the 8192 px page.
CELL_MAX_PX = 4096

# Bytes of shipped PNG per sheet pixel, for the pre-render report. MEASURED on
# a reed boat: 106 MB for 256 yaws at 128 ppt (272.9 Mpx) and 6.6 MB for
# 64 yaws at 64 ppt (17.1 Mpx) both come to 0.39. A sparser subject compresses
# further, so it is an estimate for scale, not a promise.
PNG_BYTES_PER_PIXEL = 0.39

# What the engine holds per decoded sprite pixel, RGBA8: the VRAM upper bound
# before compression and before the engine trims transparent borders.
DECODED_BYTES_PER_PIXEL = 4
MIB = 1024 * 1024

MOTION = "motion.json"
"""Written beside the pass directories by the renderer: the resolved time
range, the loop closure and the measured ground travel."""


def yaw_for_index(index: int, count: int,
                  counterclockwise: bool = False) -> float:
    """World yaw about Z, in degrees, for Factorio direction `index` of `count`.

    Index 0 is north -- the build's canonical geometry, untouched -- and the
    sequence runs clockwise on screen, which is the NEGATIVE yaw direction in
    forge world. Normalised into (-180, +180] so N = 4 lands on
    `contract.DIRECTION_YAW` value for value rather than on -180 for south.
    """
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count}")
    sign = 1.0 if counterclockwise else -1.0
    deg = (sign * 360.0 * (index % count) / count) % 360.0
    return deg - 360.0 if deg > 180.0 else deg


def yaws(count: int, counterclockwise: bool = False) -> tuple[float, ...]:
    """Every world yaw of the sweep, in sprite order."""
    return tuple(yaw_for_index(i, count, counterclockwise) for i in range(count))


@dataclass(frozen=True)
class Envelope:
    """Camera-plane bounds of the content over the whole sweep, in tiles.

    Measured from the entity origin, which is where Factorio rotates the entity
    and where the build's canonical geometry is centred.
    """

    u_min: float
    u_max: float
    v_min: float
    v_max: float

    @property
    def width(self) -> float:
        return self.u_max - self.u_min

    @property
    def height(self) -> float:
        return self.v_max - self.v_min


@dataclass(frozen=True)
class SheetLayout:
    """How N sprites are laid across one or more pages.

    `line_length` sprites per row, `lines_per_file` rows per page. Every page
    but the last is full; the last carries whatever is left, in as many rows as
    that needs -- which is what the fleet's own sheets do (`railed/main-1.png`
    is 8 rows of a 14-row layout).
    """

    sprite_count: int
    line_length: int
    lines_per_file: int
    file_count: int
    page_w: int
    page_h: int
    last_page_w: int
    last_page_h: int

    @property
    def per_file(self) -> int:
        return self.line_length * self.lines_per_file


def layout(count: int, res_x: int, res_y: int,
           max_px: int = SHEET_MAX_PX) -> SheetLayout:
    """Derive `line_length`, `lines_per_file` and the file count. Never chosen.

    **`lines_per_file` is not a free parameter.** That is the whole rule, and
    getting it wrong is what makes this look like a 2D search when it is a 1D
    one. Given a `line_length`, the rows per page are the fewest that hold the
    sweep -- `ceil(sprite_count / line_length)` -- clamped to what the page
    limit allows. Only `line_length` is searched; among the candidates the
    tie-break is fewest files, then squarest page in pixels, then most sprites
    per page.

    Both dimensions stay under `max_px`, which is the engine's hard limit.

    Why not search both freely
    --------------------------
    Because that is measurably NOT what the fleet does. Ground truth is the six
    sidecars `cargo-ships-graphics 1.0.5` ships on disk. Deriving
    `lines_per_file` from `line_length` reproduces **all six** exactly -- page
    dimensions and short final page included. An exhaustive search over free
    (`line_length`, `lines_per_file`) pairs under the same three tie-breaks
    reproduces only **three of six**: it prefers 17x18 where `boat/main` ships
    16x16, 17x20 where `boat/tint` ships 15x18, and 11x13 where `railed/main`
    ships 12x14.

    So a squarer legal page usually exists and the fleet does not take it. For
    the skiff's 944x578 shadow, 8x13 is legal, is also three files, and is 38 px
    off square against the 540 px this returns -- and taking it would put us off
    the fleet's rule for a few megabytes of atlas. The sheets that ship in the
    game are the specification; a tidier page that no shipped sheet agrees with
    is a reconstruction, not a rule.

    `tests/test_rotated.py` pins both halves of that finding, so nobody
    "improves" this into the exhaustive form without the sidecars failing first.
    """
    if count < 1:
        raise ValueError(f"sprite count must be at least 1, got {count}")
    ll_max = max_px // res_x
    lpf_max = max_px // res_y
    if ll_max < 1 or lpf_max < 1:
        raise ValueError(
            f"a single {res_x}x{res_y} frame does not fit the {max_px} px "
            f"page limit -- lower ppt or the hull extent")

    best: tuple[tuple[int, int, int], int, int] | None = None
    for ll in range(1, ll_max + 1):
        # NOT a second search dimension -- see the docstring. The rows are the
        # fewest that hold the sweep at this line length, clamped to the page.
        lpf = min(-(-count // ll), lpf_max)          # ceil, then clamp
        files = -(-count // (ll * lpf))
        key = (files, abs(ll * res_x - lpf * res_y), -(ll * lpf))
        if best is None or key < best[0]:
            best = (key, ll, lpf)
    assert best is not None
    _, line_length, lines_per_file = best

    per_file = line_length * lines_per_file
    file_count = -(-count // per_file)
    left = count - (file_count - 1) * per_file
    last_rows = -(-left // line_length)
    return SheetLayout(
        sprite_count=count,
        line_length=line_length,
        lines_per_file=lines_per_file,
        file_count=file_count,
        page_w=line_length * res_x,
        page_h=lines_per_file * res_y,
        last_page_w=line_length * res_x,
        last_page_h=last_rows * res_y,
    )


@dataclass(frozen=True)
class Stripe:
    """One file of an animated sheet: a block of directions x frames.

    Rows are directions and columns are frames, so the PNG is
    `width_in_frames * res_x` by `height_in_frames * res_y`.
    """

    file_index: int
    first_direction: int
    first_frame: int
    width_in_frames: int
    height_in_frames: int


@dataclass(frozen=True)
class StripeLayout:
    """How `directions` x `frames` cells split into `stripes`, one per file."""

    directions: int
    frames: int
    res_x: int
    res_y: int
    stripes: tuple[Stripe, ...]

    @property
    def file_count(self) -> int:
        return len(self.stripes)

    @property
    def sprite_count(self) -> int:
        return self.directions * self.frames

    @property
    def page_w(self) -> int:
        return max(s.width_in_frames for s in self.stripes) * self.res_x

    @property
    def page_h(self) -> int:
        return max(s.height_in_frames for s in self.stripes) * self.res_y

    def page(self, file_index: int) -> tuple[int, int]:
        s = self.stripes[file_index]
        return (s.width_in_frames * self.res_x, s.height_in_frames * self.res_y)

    def cell(self, direction: int, frame: int) -> tuple[int, int, int]:
        """(file, row, column) of one cell. The packer's rule."""
        if not (0 <= direction < self.directions and 0 <= frame < self.frames):
            raise IndexError(f"cell ({direction}, {frame}) is outside "
                             f"{self.directions} x {self.frames}")
        for s in self.stripes:
            if (s.first_direction <= direction < s.first_direction + s.height_in_frames
                    and s.first_frame <= frame < s.first_frame + s.width_in_frames):
                return (s.file_index, direction - s.first_direction,
                        frame - s.first_frame)
        raise AssertionError("the stripes do not tile the sheet")


def stripe_layout(directions: int, frames: int, res_x: int, res_y: int,
                  max_px: int = SHEET_MAX_PX) -> StripeLayout:
    """Split a directions x frames sheet into stripes under the page limit.

    The engine reads a `RotatedAnimation`'s `stripes` as tiles of one grid,
    `frame_count` columns by `direction_count` rows, walking the list FRAMES
    FIRST: each stripe sits right of the last until the row band holds every
    frame, and the next stripe starts the next band of directions. Vanilla
    `car` (base `entities.lua`, 2.1.24) is the evidence: its body stripes are
    `width_in_frames = 2` of a 2-frame animation and stack 11+11+11+11+11+9 =
    64 directions, and its mask is `util.multiplystripes(2, ...)`, which lists
    each 1-frame stripe twice in a row -- frame 0 then frame 1 of the same
    directions, which only a frames-first walk reads correctly. `Stripe`'s
    `height_in_frames` defaulting to `direction_count` in a `RotatedAnimation`
    says the same: a stripe's rows are directions.

    Each page holds as many frames and as many directions as the limit allows,
    and the last band or column is what is left over, the way the car's last
    page is 9 rows of an 11-row layout.
    """
    if directions < 1 or frames < 1:
        raise ValueError(f"an animated sheet needs at least one direction and "
                         f"one frame, got {directions} x {frames}")
    cols = min(frames, max_px // res_x)
    rows = min(directions, max_px // res_y)
    if cols < 1 or rows < 1:
        raise ValueError(
            f"a single {res_x}x{res_y} frame does not fit the {max_px} px "
            f"page limit -- lower ppt or the hull extent")
    stripes: list[Stripe] = []
    for d0 in range(0, directions, rows):
        height = min(rows, directions - d0)
        for f0 in range(0, frames, cols):
            stripes.append(Stripe(len(stripes), d0, f0,
                                  min(cols, frames - f0), height))
    return StripeLayout(directions, frames, res_x, res_y, tuple(stripes))


def time_samples(start: float, period: float, count: int) -> tuple[float, ...]:
    """Scene frames of output frames 0 to `count - 1`, evenly over one period.

    Output frame `count` would be `start + period`, the loop's first pose
    again, so the game's wrap from the last frame to the first is one ordinary
    step. A period that `count` does not divide samples subframes: rounding to
    whole frames, as `EntitySpec.source_frame` does, would make the steps
    uneven, and a walk with uneven steps slides its feet against the ground.
    """
    if count < 1:
        raise ValueError(f"count must be at least 1, got {count}")
    if period <= 0:
        raise ValueError(f"the loop period must be positive, got {period}")
    return tuple(start + i * period / count for i in range(count))


def period_of_range(frame_range: tuple[int, int]) -> tuple[float, float]:
    """(start, period) of an inclusive scene range: `end + 1` repeats `start`."""
    start, end = frame_range
    return (float(start), float(end - start + 1))


def period_of_action(first: float, last: float) -> tuple[float, float]:
    """(start, period) of a looping action's frame range.

    A cyclic action's last key repeats its first pose (Blender's cyclic
    convention, and what its Cycles modifier assumes), so the period is
    `last - first` and the last key is never a shipped frame.
    """
    if last <= first:
        raise ValueError(f"action range {first}..{last} is not a loop")
    return (float(first), float(last - first))


@dataclass(frozen=True)
class RotatedSpec:
    """Everything the pipeline needs to turn a rotating model into sprites.

    hull_tiles     canonical (north-facing) footprint span in tiles, as
                   (across x, along y), centred on the entity origin. This is
                   the box the envelope is swept from, so it must CONTAIN the
                   model -- oars, horns and all -- not describe its collision
                   box. `--stage rotated-geometry` checks the built art against
                   it before any GPU is spent.
    model_height   highest point of the model, in tiles above the ground.
    model_floor    lowest point, in tiles. Negative for a hull that sits into
                   the water.
    directions     N. 256 is the fleet's; anything >= 1 is legal, and a reduced
                   count is how the path is proved cheaply.
    time_frames    animation frames per direction. 1, the default, is a still
                   sprite per yaw and leaves every output as it was.
    source_action  the armature action an animated spec samples, by name. Its
                   frame range is the loop, last key repeating the first.
    source_frame_range
                   inclusive scene frames to sample instead, for object or
                   shape-key animation; `end + 1` repeats `start`. With an
                   action too, it narrows the action's range.
    cycle_travel_tiles
                   ground distance one loop covers. None takes the renderer's
                   measurement off the planted feet (`MOTION`).
    cells          per pass, the (direction, frame) cells to render, for a
                   sheet a consumer picks some cells out of rather than one
                   the game reads whole. The packer leaves the others empty, so
                   the layout holds. A pass it does not name renders every
                   cell. Stored as sorted pairs, so the spec stays hashable.
    couples        rolling stock. The engine spaces coupled wagons a full screen
                   tile per tile of track at every heading, while the camera
                   foreshortens the model's length by `length_stretch`'s
                   inverse, so north-south stock draws short with gaps
                   between wagons. Each yaw renders the art stretched along
                   its own length by `length_stretch(yaw)`, under the pivot,
                   so the cross-section stays rigid and the default
                   `apply_projection` still turns each frame onto the track.
    """

    id: str
    hull_tiles: tuple[float, float] = (1.8, 5.0)
    model_height: float = 1.0
    model_floor: float = 0.0
    directions: int = FLEET_DIRECTIONS
    counterclockwise: bool = False
    passes: tuple[str, ...] = ROTATED_PASSES
    margins: Margins = field(default_factory=lambda: ROTATED_MARGINS)
    projection: Projection = field(default_factory=Projection)
    max_advance: float = MAX_ADVANCE
    priority: str = DEFAULT_PRIORITY
    mod: str | None = None   # `__<mod-name>__`; required for game paths (`contract.shipping_mod`)
    time_frames: int = 1
    source_action: str | None = None
    source_frame_range: tuple[int, int] | None = None
    cycle_travel_tiles: float | None = None
    cells: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] | None = None
    couples: bool = False
    # The build's camera profile, which `forge.entities.load` stores here from the build id
    # (`forge.cameras`); None for a spec made outside a build module, which renders as vanilla-45.
    camera: Camera | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        # A mapping from the declaration, or the stored pairs back from `replace`.
        if self.cells is not None:
            object.__setattr__(self, "cells", tuple(
                (name, tuple(sorted({(int(d), int(t)) for d, t in got})))
                for name, got in sorted(dict(self.cells).items())))

    @property
    def scale(self) -> float:
        """The Factorio `scale` field. Derived from density, never chosen."""
        return TILE_PX / self.projection.ppt

    def is_animated(self) -> bool:
        return self.time_frames > 1

    def length_stretch(self, yaw_deg: float) -> float:
        """Scale along the model's own y at `yaw_deg` that draws its length one screen tile
        per tile: 1 / |(sin yaw, ground_squash * cos yaw)|. 1 unless `couples`."""
        if not self.couples:
            return 1.0
        t = radians(yaw_deg)
        return 1.0 / hypot(sin(t), self.projection.ground_squash * cos(t))

    def yaws(self) -> tuple[float, ...]:
        return yaws(self.directions, self.counterclockwise)

    def yaw_for_index(self, index: int) -> float:
        return yaw_for_index(index, self.directions, self.counterclockwise)

    def cell_filename(self, direction: int, frame: int = 0) -> str:
        """The rendered image of one cell, inside its pass directory."""
        if self.is_animated():
            return f"{direction:04d}-{frame:03d}.png"
        return f"{direction:04d}.png"

    def cells_for(self, pass_name: str) -> frozenset[tuple[int, int]] | None:
        """The (direction, frame) cells `pass_name` renders; None is every cell."""
        for name, got in self.cells or ():
            if name == pass_name:
                return frozenset(got)
        return None

    # ---- files ------------------------------------------------------------

    def filenames(self, pass_name: str) -> tuple[str, ...]:
        """The PNG(s) this pass writes, in sprite order.

        One file keeps the bare name; several take a `-0`, `-1` suffix, the way
        the fleet's `railed/main-0.png` does. The suffix is not cosmetic -- the
        engine reads `filenames` as an ordered list and index N lands in file
        `N // (line_length * lines_per_file)`.
        """
        base = PASS_FILENAME[pass_name]
        stem, _, ext = base.rpartition(".")
        n = frame_for(self, pass_name).layout.file_count
        if n == 1:
            return (base,)
        return tuple(f"{stem}-{i}.{ext}" for i in range(n))

    def paths(self, pass_name: str) -> tuple[str, ...]:
        return tuple(f"{entity_graphics(self, self.id)}/{name}"
                     for name in self.filenames(pass_name))

    def at_ppt(self, ppt: int) -> "RotatedSpec":
        return replace(self, projection=replace(self.projection, ppt=ppt))

    def at_directions(self, directions: int) -> "RotatedSpec":
        """A copy at a reduced direction count, for proving the path cheaply.
        It renders every cell: the declared ones index the full count."""
        return replace(self, directions=directions, cells=None)

    def at_time_frames(self, time_frames: int) -> "RotatedSpec":
        """A copy at another frame count, for proving the path cheaply.
        It renders every cell, as `at_directions` does."""
        return replace(self, time_frames=time_frames, cells=None)


# ---------------------------------------------------------------------------
# The envelope
# ---------------------------------------------------------------------------

def _half_extents(spec: RotatedSpec, yaw_deg: float) -> tuple[float, float]:
    """Ground AABB half-extents of the hull box at one yaw, in tiles.

    A box of half-extents (a, b) turned by theta about Z has an axis-aligned
    bounding box of `a|cos| + b|sin|` by `a|sin| + b|cos|`. Exact, so the
    envelope below is the exact envelope of the sampled yaws rather than a
    bound on it.
    """
    a = spec.hull_tiles[0] / 2.0
    b = spec.hull_tiles[1] / 2.0 * spec.length_stretch(yaw_deg)
    t = radians(yaw_deg)
    c, s = abs(cos(t)), abs(sin(t))
    return (a * c + b * s, a * s + b * c)


def hull_envelope(spec: RotatedSpec) -> Envelope:
    """Camera-plane envelope of the hull over every sampled yaw, in tiles.

    `u = x` and `v = y*cos(tilt) + z*sin(tilt)` -- the projection
    `forge.contract` is built on. The extreme in v comes from the deepest y at
    the lowest z and the furthest y at the highest z, both of which the box
    supplies at every yaw.
    """
    p = spec.projection
    us: list[float] = []
    vs: list[float] = []
    for yaw in spec.yaws():
        hx, hy = _half_extents(spec, yaw)
        us += [-hx, hx]
        vs += [-hy * p.ground_squash + spec.model_floor * p.height_squash,
               hy * p.ground_squash + spec.model_height * p.height_squash]
    return Envelope(min(us), max(us), min(vs), max(vs))


def shadow_envelope(spec: RotatedSpec) -> Envelope:
    """Camera-plane envelope of the CAST shadow over every sampled yaw.

    The shadow of a solid on flat ground is its footprint swept along the sun's
    ground offset, so the shadow of the hull box is contained in the footprint
    AABB unioned with that AABB translated by `forge.sun.ground_offset`. It lies
    on the ground, at z = 0, so `v = y * cos(tilt)` with no height term.

    The sweep is taken from the model's full height, which is the furthest any
    part of it can throw. The soft edge the rig's 6-degree sun angle produces is
    a few pixels at this reach and lands inside the margins.
    """
    p = spec.projection
    dx, dy = sunmod.ground_offset(spec.model_height - min(0.0, spec.model_floor),
                                  sun=sunmod.of(spec))
    us: list[float] = []
    ys: list[float] = []
    for yaw in spec.yaws():
        hx, hy = _half_extents(spec, yaw)
        us += [min(-hx, -hx + dx), max(hx, hx + dx)]
        ys += [min(-hy, -hy + dy), max(hy, hy + dy)]
    return Envelope(min(us), max(us),
                    min(ys) * p.ground_squash, max(ys) * p.ground_squash)


ENVELOPE = {"base": hull_envelope, "shadow": shadow_envelope}


@dataclass(frozen=True)
class RotatedFrame:
    """One pass's derived frame, shift and sheet layout. Nothing measured."""

    pass_name: str
    envelope: Envelope
    frame_w_tiles: float
    frame_h_tiles: float
    res_x: int
    res_y: int
    ortho_scale: float
    u_centre: float
    v_centre: float
    shift_tiles: tuple[float, float]
    scale: float
    layout: SheetLayout | StripeLayout
    """`SheetLayout` for a still sweep, `StripeLayout` for an animated one."""


def frame_for(spec: RotatedSpec, pass_name: str) -> RotatedFrame:
    """Derive one pass's frame from its envelope. THE rule of this module.

    The frame is the envelope plus the margins on the pixel grid
    (`forge.contract.pixel_axis`, the rule every building frame follows): the
    image centre is the centre of that padded box moved to the nearest whole
    pixel, and the shift is that centre's offset from the entity origin, with
    Factorio's +y pointing DOWN the screen, hence the sign flip on v. Both
    passes go through this, so the shadow gets its own frame and its own
    shift without a second implementation.
    """
    if pass_name not in ENVELOPE:
        raise ValueError(f"unknown rotated pass {pass_name!r}")
    p = spec.projection
    m = spec.margins
    env = ENVELOPE[pass_name](spec)

    du, res_x = pixel_axis(env.u_min - m.left, env.u_max + m.right, p.ppt)
    dv, res_y = pixel_axis(env.v_min - m.bottom, env.v_max + m.top, p.ppt)
    return RotatedFrame(
        pass_name=pass_name,
        envelope=env,
        frame_w_tiles=res_x / p.ppt,
        frame_h_tiles=res_y / p.ppt,
        res_x=res_x,
        res_y=res_y,
        ortho_scale=res_x / p.ppt,
        u_centre=du / p.ppt,
        v_centre=dv / p.ppt,
        shift_tiles=(du / p.ppt, -dv / p.ppt),
        scale=spec.scale,
        layout=(stripe_layout(spec.directions, spec.time_frames, res_x, res_y)
                if spec.is_animated() else layout(spec.directions, res_x, res_y)),
    )


STAMP = "frame.json"


def frame_stamp(frame: RotatedFrame, spec: RotatedSpec | None = None) -> dict:
    """The camera and sun a pass directory was rendered with, beside its yaws.

    `pack_rotated` refuses a directory whose stamp differs from the current
    `frame_for`: the resolution alone does not change when the density or the
    centre does, so a resolution check passes renders made under an older rule
    and packs them with the new shift. The sun is `forge.sun.pass_sun` at
    render time, so a `forge/sun.py` change or a `--sun-*` override refuses the
    directory too.

    An animated spec adds what it samples, so cells rendered from another
    action, range or frame count are refused as well. A still spec's stamp
    has no such key, so directories rendered before time frames still pack.
    """
    stamp = {
        "contract_version": CONTRACT_VERSION,
        "res": [frame.res_x, frame.res_y],
        "ortho_scale": frame.ortho_scale,
        "centre": [frame.u_centre, frame.v_centre],
        "sun": sunmod.pass_sun(frame.pass_name, sun=sunmod.of(spec)),
    }
    if spec is not None and spec.couples:
        stamp["couples"] = True
    if spec is not None and spec.is_animated():
        stamp["time"] = {
            "frames": spec.time_frames,
            "action": spec.source_action,
            "range": (list(spec.source_frame_range)
                      if spec.source_frame_range is not None else None),
        }
    only = spec.cells_for(frame.pass_name) if spec is not None else None
    if only is not None:
        # A pass that renders every cell keeps the stamp it had.
        listed = json.dumps(sorted(only), separators=(",", ":"))
        stamp["cells"] = {"count": len(only),
                          "sha256": hashlib.sha256(listed.encode()).hexdigest()}
    return stamp


@dataclass(frozen=True)
class RotatedGeometry:
    """Everything derived. Computed, never measured off a rendered image."""

    scale: float
    shift_tiles: tuple[float, float]
    sheets: tuple[RotatedFrame, ...]
    """One per pass, in `spec.passes` order. Named `sheets` rather than
    `frames` on purpose: `frames` is a declared field on `EntitySpec`, and
    `render_classes.rig_overrides` scans the UNION of every class's derived
    names, so a collision here would flag a building for declaring its own
    frame count."""

    def frame(self, pass_name: str) -> RotatedFrame:
        for f in self.sheets:
            if f.pass_name == pass_name:
                return f
        raise KeyError(pass_name)


def geometry(spec: RotatedSpec) -> RotatedGeometry:
    """Every pass's frame. `scale`/`shift_tiles` on the whole are the base
    pass's, because that is what a caller asking "where does this sit" means."""
    sheets = tuple(frame_for(spec, name) for name in spec.passes)
    lead = sheets[0]
    return RotatedGeometry(scale=lead.scale, shift_tiles=lead.shift_tiles,
                           sheets=sheets)


def check(spec: RotatedSpec) -> list[str]:
    """Problems with the spec. Empty means good to render."""
    problems: list[str] = []
    if spec.directions < 1:
        problems.append("directions must be at least 1")
    if spec.hull_tiles[0] <= 0 or spec.hull_tiles[1] <= 0:
        problems.append(f"hull_tiles {spec.hull_tiles} must be positive on "
                        f"both axes")
    if spec.model_height <= spec.model_floor:
        problems.append(
            f"model_height {spec.model_height} must stand above model_floor "
            f"{spec.model_floor}")
    for name in spec.passes:
        if name not in ENVELOPE:
            problems.append(
                f"pass {name!r} is not one of {tuple(ENVELOPE)} -- a rotated "
                f"glow would need its own envelope and there is none")
    problems += _time_problems(spec)
    if problems:
        # Every check below derives a frame, and a spec that failed above will
        # raise rather than report.
        return problems
    for name in spec.passes:
        try:
            f = frame_for(spec, name)
        except ValueError as exc:
            problems.append(f"{name}: {exc}")
            continue
        if f.layout.page_w > SHEET_MAX_PX or f.layout.page_h > SHEET_MAX_PX:
            problems.append(
                f"{name}: page {f.layout.page_w}x{f.layout.page_h} exceeds the "
                f"{SHEET_MAX_PX} px limit")
        if f.res_x > CELL_MAX_PX or f.res_y > CELL_MAX_PX:
            problems.append(
                f"{name}: frame {f.res_x}x{f.res_y} exceeds a sprite's "
                f"{CELL_MAX_PX} px limit -- lower ppt or the hull extent")
    return problems


def _time_problems(spec: RotatedSpec) -> list[str]:
    problems: list[str] = []
    if spec.time_frames < 1:
        problems.append("time_frames must be at least 1")
    if (spec.is_animated() and spec.source_action is None
            and spec.source_frame_range is None):
        problems.append(
            f"time_frames {spec.time_frames} needs source_action or "
            f"source_frame_range to say which animation to sample")
    if spec.source_frame_range is not None:
        start, end = spec.source_frame_range
        if end < start:
            problems.append(f"source_frame_range {spec.source_frame_range} "
                            f"ends before it starts")
    if spec.cycle_travel_tiles is not None and spec.cycle_travel_tiles <= 0:
        problems.append(f"cycle_travel_tiles {spec.cycle_travel_tiles} must be "
                        f"positive; leave it None to measure it")
    for name, got in spec.cells or ():
        if name not in ENVELOPE:
            problems.append(f"cells name pass {name!r}, not one of "
                            f"{tuple(ENVELOPE)}")
        if not got:
            problems.append(f"cells: {name} renders no cell")
        out = [c for c in got if not (0 <= c[0] < spec.directions
                                      and 0 <= c[1] < spec.time_frames)]
        if out:
            problems.append(
                f"cells: {name} has {len(out)} cell(s) outside "
                f"{spec.directions} directions by {spec.time_frames} frames, "
                f"first {out[0]}")
    return problems


def describe(spec: RotatedSpec) -> str:
    """One-screen summary. Printed by every render so the log carries the math."""
    p = spec.projection
    w, d = spec.hull_tiles
    out = [
        f"{spec.id}  (rotated)",
        f"  hull           {w} x {d} tiles, floor {spec.model_floor}, "
        f"height {spec.model_height} tiles",
        f"  tilt           {p.tilt_deg} deg  "
        f"(ground x{p.ground_squash:.4f}, height x{p.height_squash:.4f})",
        f"  density        {p.ppt} px/tile  -> scale = {spec.scale}",
        f"  directions     {spec.directions} yaws, "
        f"{'counter' if spec.counterclockwise else ''}clockwise, "
        f"step {360.0 / spec.directions:.4f} deg",
    ]
    if spec.is_animated():
        source = (f"action {spec.source_action!r}" if spec.source_action
                  else "scene")
        if spec.source_frame_range is not None:
            source += f", frames {spec.source_frame_range[0]}.." \
                      f"{spec.source_frame_range[1]}"
        out.append(f"  time frames    {spec.time_frames} per direction from "
                   f"{source}; {spec.directions * spec.time_frames} cells")
    for name, got in spec.cells or ():
        out.append(f"  cells          {name} renders {len(got)} of "
                   f"{spec.directions * spec.time_frames}; the packer leaves "
                   f"the rest empty")
    for name in spec.passes:
        f = frame_for(spec, name)
        e, lay = f.envelope, f.layout
        if isinstance(lay, StripeLayout):
            sheet = [
                f"    sheet        stripes, {lay.file_count} file(s): rows are "
                f"directions, columns frames",
                f"    pages        {lay.page_w} x {lay.page_h} px"
                + ("" if lay.file_count == 1 else
                   ", " + ", ".join(f"{w}x{h}" for w, h in
                                    (lay.page(i) for i in range(lay.file_count)))),
            ]
        else:
            sheet = [
                f"    sheet        line_length {lay.line_length}, "
                f"lines_per_file {lay.lines_per_file}, {lay.file_count} file(s)",
                f"    pages        {lay.page_w} x {lay.page_h} px"
                + (f", last {lay.last_page_w} x {lay.last_page_h} px"
                   if lay.file_count > 1 else ""),
            ]
        out += [
            f"  {name}",
            f"    envelope     u [{e.u_min:+.4f}, {e.u_max:+.4f}]  "
            f"v [{e.v_min:+.4f}, {e.v_max:+.4f}] tiles",
            f"    frame        {f.frame_w_tiles:.4f} x {f.frame_h_tiles:.4f} "
            f"tiles = {f.res_x} x {f.res_y} px",
            f"    ortho_scale  {f.ortho_scale:.4f}",
            f"    shift        {f.shift_tiles[0]:.5f}, {f.shift_tiles[1]:.5f} "
            f"tiles = by_pixel({f.shift_tiles[0] * TILE_PX:.2f}, "
            f"{f.shift_tiles[1] * TILE_PX:.2f})",
        ] + sheet
    m = memory(spec)
    for row in m["passes"]:
        out.append(
            f"  memory {row['pass']:<7} {row['cells']} cells x {row['width']}x"
            f"{row['height']} px = {row['pixels'] / 1e6:.2f} Mpx: "
            f"{row['decoded_bytes'] / MIB:.1f} MiB decoded RGBA, "
            f"PNG about {row['png_bytes'] / 1e6:.1f} MB")
    out.append(f"  memory total   {m['decoded_bytes'] / MIB:.1f} MiB decoded "
               f"RGBA ({m['decoded_bytes'] / 2 ** 30:.3f} GiB), PNG about "
               f"{m['png_bytes'] / 1e6:.1f} MB")
    return "\n".join(out)


def memory(spec: RotatedSpec) -> dict:
    """What the sheets will cost, from the derived frames alone. No render.

    Decoded RGBA is the engine's uncompressed upper bound; the PNG figure
    applies `PNG_BYTES_PER_PIXEL`, measured on the skiff, so it is an estimate.
    Every cell is priced at its full frame: the engine's trimming of
    transparent borders only lowers it.
    """
    rows = []
    for name in spec.passes:
        f = frame_for(spec, name)
        cells = spec.directions * spec.time_frames
        pixels = cells * f.res_x * f.res_y
        rows.append({
            "pass": name, "cells": cells, "width": f.res_x, "height": f.res_y,
            "files": f.layout.file_count, "pixels": pixels,
            "decoded_bytes": pixels * DECODED_BYTES_PER_PIXEL,
            "png_bytes": round(pixels * PNG_BYTES_PER_PIXEL),
        })
    return {
        "passes": rows,
        "pixels": sum(r["pixels"] for r in rows),
        "decoded_bytes": sum(r["decoded_bytes"] for r in rows),
        "png_bytes": sum(r["png_bytes"] for r in rows),
    }


def sprite_index(spec: RotatedSpec, pass_name: str,
                 index: int) -> tuple[int, int, int]:
    """Which (file, row, column) sprite `index` lands in. The packer's rule."""
    lay = frame_for(spec, pass_name).layout
    if isinstance(lay, StripeLayout):
        raise ValueError("an animated sheet is addressed by direction and "
                         "frame: use cell_index")
    file_index, within = divmod(index, lay.per_file)
    row, col = divmod(within, lay.line_length)
    return (file_index, row, col)


def cell_index(spec: RotatedSpec, pass_name: str, direction: int,
               frame: int = 0) -> tuple[int, int, int]:
    """(file, row, column) of one direction's frame, for either sheet shape."""
    lay = frame_for(spec, pass_name).layout
    if isinstance(lay, StripeLayout):
        return lay.cell(direction, frame)
    if frame != 0:
        raise IndexError(f"a still sweep has no frame {frame}")
    return sprite_index(spec, pass_name, direction)


# ---------------------------------------------------------------------------
# Motion: loop closure and ground travel, from posed vertices
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Motion:
    """What the renderer measured over one loop. Written as `MOTION`.

    `step_travel` is the ground each output frame covers, in tiles, read off
    the vertices planted on the ground at both ends of the step (None where no
    foot is down throughout it). `closure_tiles` is the largest vertex gap
    between output frame 0 and the frame the game draws after the last.
    """

    start: float
    period: float
    samples: tuple[float, ...]
    source: str
    step_travel: tuple[float | None, ...]
    closure_tiles: float | None
    closure_offset: tuple[float, float, float] | None

    @property
    def cycle_travel(self) -> float | None:
        known = [s for s in self.step_travel if s is not None]
        if not known:
            return None
        return sum(known) / len(known) * len(self.step_travel)

    def to_json(self) -> dict:
        return {"start": self.start, "period": self.period,
                "samples": list(self.samples), "source": self.source,
                "step_travel": list(self.step_travel),
                "cycle_travel": self.cycle_travel,
                "closure_tiles": self.closure_tiles,
                "closure_offset": (list(self.closure_offset)
                                   if self.closure_offset else None)}

    @classmethod
    def from_json(cls, data: dict) -> "Motion":
        off = data.get("closure_offset")
        return cls(start=data["start"], period=data["period"],
                   samples=tuple(data["samples"]), source=data["source"],
                   step_travel=tuple(data["step_travel"]),
                   closure_tiles=data.get("closure_tiles"),
                   closure_offset=tuple(off) if off else None)


def closure(first: list[tuple[float, float, float]],
            after_last: list[tuple[float, float, float]]
            ) -> tuple[float, tuple[float, float, float]] | None:
    """Largest vertex gap and mean offset between two poses, or None when the
    two poses do not share a topology and cannot be compared vertex for vertex."""
    if len(first) != len(after_last) or not first:
        return None
    worst = 0.0
    sx = sy = sz = 0.0
    for (ax, ay, az), (bx, by, bz) in zip(first, after_last):
        dx, dy, dz = bx - ax, by - ay, bz - az
        worst = max(worst, (dx * dx + dy * dy + dz * dz) ** 0.5)
        sx, sy, sz = sx + dx, sy + dy, sz + dz
    n = len(first)
    return worst, (sx / n, sy / n, sz / n)


def step_travel(poses: list[list[tuple[float, float, float]]],
                contact_tiles: float) -> tuple[float | None, ...]:
    """Ground covered per step, from the vertices planted at both ends of it.

    `poses` is output frames 0 to `count` -- the last is the loop's first pose
    again -- in the model's own frame, facing north (+y). A planted foot does
    not move over the ground, so on an animal that walks on the spot it slides
    BACKWARD at the speed the entity must move forward. Each step reads the
    median `-dy` of the vertices within `contact_tiles` of the lowest point
    the loop reaches, at both of its ends; the median ignores a hoof rolling
    off its toe. None where no vertex stays down through a step.
    """
    if len(poses) < 2:
        raise ValueError("ground travel needs at least two poses")
    ground = min(z for pose in poses for _, _, z in pose)
    limit = ground + contact_tiles
    out: list[float | None] = []
    for a, b in zip(poses, poses[1:]):
        if len(a) != len(b):
            out.append(None)
            continue
        moves = sorted(-(vb[1] - va[1]) for va, vb in zip(a, b)
                       if va[2] <= limit and vb[2] <= limit)
        if not moves:
            out.append(None)
            continue
        mid = len(moves) // 2
        out.append(moves[mid] if len(moves) % 2
                   else (moves[mid - 1] + moves[mid]) / 2.0)
    return tuple(out)


def motion_path(outdir: str, spec: RotatedSpec) -> str:
    return os.path.join(outdir, spec.id, "rotated", MOTION)


def read_motion(outdir: str, spec: RotatedSpec) -> Motion | None:
    """The renderer's measurement for an animated spec, or None."""
    path = motion_path(outdir, spec)
    if not spec.is_animated() or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return Motion.from_json(json.load(fh))


def travel_per_frame(spec: RotatedSpec, motion: Motion | None) -> float | None:
    """Ground per output frame, in tiles: the declared loop's, else measured."""
    cycle = spec.cycle_travel_tiles
    if cycle is None and motion is not None:
        cycle = motion.cycle_travel
    if cycle is None:
        return None
    return cycle / spec.time_frames


# Asserted rather than commented: N = 4 has to reproduce the four-facing
# convention `forge.contract` already ships, or a rotated boat and a rotated
# building disagree about which way north is.
assert all(
    abs(yaw_for_index(i, 4) - DIRECTION_YAW[d]) < 1e-9
    for i, d in enumerate(("north", "east", "south", "west"))
), "the rotated sweep disagrees with contract.DIRECTION_YAW at N = 4"


def envelope_overruns(radius: float, z0: float, z1: float, spec: RotatedSpec,
                      *, tol: float = 1e-6) -> list[str]:
    """Does the built art escape the frame the declared box derives?

    **Radial in the ground plane, per-axis in z**, and the distinction is the
    whole point. The envelope is the circumscribing CIRCLE of `hull_tiles`
    swept over every yaw, so what has to fit is the art's own circumscribing
    radius -- not its x and y extents separately.

    The check this replaces compared `x` against the half-beam and `y` against
    the half-length. That is a *sufficient* condition (a box that holds the art
    certainly holds every yaw of it) and its own docstring said so, but it is
    not a necessary one, and the gap between them is exactly the normal case of
    **art that overhangs its collision box**. A reed boat hit it on
    2026-08-15: a pair of working oars takes the art to a half-beam of 1.636
    against a declared 0.800, and the per-axis test called that a frame
    overrun. It was not one. Wide is not far when the hull is five tiles long
    -- the oars sit near amidships, so the art's radius is 2.4717 and the box's
    is 2.6249, with 4.9 shipped px to spare. The worst vertex is not even on an
    oar; it is the bow lashing, exactly where it was before they existed.

    Widening `hull_tiles` to silence the per-axis version would have been the
    real error: it is the entity's tile footprint, and a skiff whose oars make
    it occupy three tiles of beam is a gameplay change smuggled in as a render
    fix.

    A `couples` spec stretches the art along its length per yaw, so the radius
    no longer bounds it; `coupled_overruns` checks its plan points instead and
    this function keeps only the z checks for it.

    Returns a list of human-readable overruns, empty when the art fits.
    """
    box_r = hypot(spec.hull_tiles[0] / 2.0, spec.hull_tiles[1] / 2.0)
    over = []
    if radius > box_r + tol and not spec.couples:
        over.append(f"circumscribing radius {radius:.4f} against the declared "
                    f"box's {box_r:.4f} tiles")
    if z1 > spec.model_height + tol:
        over.append(f"z max {z1:+.4f} against model_height "
                    f"{spec.model_height:+.4f}")
    if z0 < spec.model_floor - tol:
        over.append(f"z min {z0:+.4f} against model_floor "
                    f"{spec.model_floor:+.4f}")
    return over


def coupled_overruns(points: list[tuple[float, float]], spec: RotatedSpec,
                     *, tol: float = 1e-6) -> list[str]:
    """Does a `couples` spec's art, stretched along its length at each yaw, escape the envelope?

    `points` are the art's plan (x, y) points in canonical tiles; their convex hull is enough.
    Each yaw stretches y by `length_stretch`, turns the points, and compares their ground
    extents with the hull envelope's ground extents (its v range less the declared height and
    floor terms), so overhanging art is judged where it actually draws.
    """
    env = hull_envelope(spec)
    p = spec.projection
    g_lo = env.v_min - spec.model_floor * p.height_squash
    g_hi = env.v_max - spec.model_height * p.height_squash
    worst = {}
    for yaw in spec.yaws():
        k = spec.length_stretch(yaw)
        t = radians(yaw)
        c, s_ = cos(t), sin(t)
        for x, y in points:
            yy = y * k
            u = x * c - yy * s_
            v = (x * s_ + yy * c) * p.ground_squash
            for name, amount in (("u min", env.u_min - u), ("u max", u - env.u_max),
                                 ("ground v min", g_lo - v), ("ground v max", v - g_hi)):
                if amount > tol and amount > worst.get(name, (0.0,))[0]:
                    worst[name] = (amount, yaw)
    return [f"{name} overruns by {amount:.4f} tiles at yaw {yaw:+.2f}"
            for name, (amount, yaw) in sorted(worst.items())]


def convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Andrew's monotone chain over sorted, distinct (x, y) points; counter-clockwise."""
    if len(points) <= 2:
        return list(points)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in points:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(points):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]

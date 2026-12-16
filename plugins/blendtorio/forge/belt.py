"""The belt contract: a transport-belt animation set, Blender -> Factorio.

Pure Python. No bpy, no PIL. Imported by Blender-side code, by the sheet packer
in system Python, and by the tests. Like `forge.contract`, nothing here may grow
a dependency.

Why a second contract
---------------------
`forge.contract` derives a frame from *footprint plus margins* and hands the
leftover placement error to the `shift` field. A belt cannot work that way. Its
sprite is one tile of an unbounded run, so it carries two constraints a building
never has, and both are geometry rather than art direction:

  1. SPATIAL PERIODICITY. The drawn content must repeat with period exactly one
     tile along the flow axis. Anything that does not -- a leaf, a crack, a
     patch of moss -- appears in *every* tile of the run simultaneously, and any
     mismatch at x = +-0.5 is a visible seam on every belt in the factory.

  2. PHASE LOCK. Factorio picks the frame index from the transport line, not
     from the entity, so every belt of one prototype shows the same frame on the
     same tick. Continuity down a run is therefore already free -- *provided*
     frame k is frame 0 translated downstream by exactly k/frames of one
     pattern period. Get that wrong and the whole factory stutters in unison.

  3. SQUARE GROUND. The engine steps a north neighbour a FULL tile of screen
     height, exactly as many pixels as an east neighbour steps sideways. A
     building may be drawn with its ground plane foreshortened and nobody
     notices; a tiling asset that is 0.707 tiles tall where the engine leaves a
     1.0-tile hole shows bare terrain between every pair of tiles in a
     north-south run. See `ground_stretch` below.

Together those give the useful lever:

    apparent flow speed = belt speed / periods_per_tile

A pattern with two periods per tile advances half a tile over the full loop and
still closes at both the tile seam and the frame wrap, so it reads at half belt
speed. That is how "keep the water slower than the cargo" is bought -- by
choosing the pattern's spatial period, never by slowing the animation, which the
engine does not let us do independently.

Frame geometry
--------------
Measured off vanilla `__base__/graphics/entity/transport-belt/transport-belt.png`:
the sheet is 2048x2560, `size = 128`, `scale = 0.5`, `frame_count = 16`,
`direction_count = 20` -- so 16 columns of frames by 20 rows of directions, and
each frame covers 2.0 x 2.0 tiles of camera plane. The drawn content inside it
is only 68 x 74 px (1.06 x 1.16 tiles): a belt is allowed roughly one tile of
width and a little over one of height, and everything past that overlaps its
neighbours.

The frame is centred on the tile origin, so unlike a building there is no shift
to derive -- v_centre is 0 by construction and any asymmetry in the art is the
art's own.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from math import ceil, cos, pi, radians, sin

from .cameras import Camera
from .contract import SHEET_MAX_PX, TILE_PX, Projection, entity_graphics, pixel_axis

# The 20 rows of a belt_animation_set, in Factorio's default index order. The
# prototype's *_index fields are 1-based; the sheet row is index - 1.
#
# **`D` in a patch row names the SIDE OF THE RUN the patch sits on, not the
# flow.** `ending_D` belongs to a belt flowing D and is drawn one tile past its
# last; `starting_D` belongs to a belt flowing *opposite* D and is drawn one
# tile before its first. So `starting_north` is the inlet of a SOUTH-flowing
# canal, and its water has to run south. Probed in game, per direction, by
# overwriting one row with coloured bars -- see `seam_edges`.
BELT_DIRECTIONS: tuple[str, ...] = (
    "east", "west", "north", "south",
    "east_to_north", "north_to_east",
    "west_to_north", "north_to_west",
    "south_to_east", "east_to_south",
    "south_to_west", "west_to_south",
    "starting_south", "ending_south",
    "starting_west", "ending_west",
    "starting_north", "ending_north",
    "starting_east", "ending_east",
)

DIRECTION_COUNT = len(BELT_DIRECTIONS)

# Flow direction as a unit vector in forge world space, where the camera sits at
# -Y looking toward +Y. Factorio's north is up-screen, which is forge +y.
_FLOW: dict[str, tuple[float, float]] = {
    "east": (1.0, 0.0),
    "west": (-1.0, 0.0),
    "north": (0.0, 1.0),
    "south": (0.0, -1.0),
}

# Vanilla's drawn content, in tiles, as an allowance rather than a target.
# Anything wider than this covers the neighbouring tile's art.
CONTENT_W_TILES = 1.15
CONTENT_H_TILES = 1.25

_OPPOSITE = {"east": "west", "west": "east", "north": "south", "south": "north"}


def seam_edges(direction: str) -> tuple[str, ...]:
    """Tile edges where this row's art joins ANOTHER tile's art.

    A straight hands off at both of its own edges; a curve at the two edges it
    names. **Both patch kinds are drawn on the tile OUTSIDE the run and have
    exactly one seam, the edge `opposite(D)`** -- the edge they share with the
    run. `ending_D` sits one tile past the run's last in direction D;
    `starting_D` sits one tile before the run's first, also in direction D,
    because a `starting_D` row belongs to a belt flowing *opposite* D. Measured
    in game with a coloured-bar probe, not assumed; see
    `docs/history/learnings/belts.md § The engine anchors BOTH patch rows outside the run`.

    This is the contract behind **extend-then-clip**. A form with an open
    cross-section cut exactly at +-0.5 shows that cut at the 45-degree camera on
    every north-south row: the bed and wall interior overhang the near cut at
    full alpha, and past the far cut there is a band of water with no bed behind
    it -- semi-transparent and over-bright. So the build EXTENDS the swept
    geometry past every seam edge (phase-continuous, so the extension carries
    the pixels a straight neighbour draws there; a curve draws others, so a
    north or south cut follows the surface, `seam_lift`), and the packer CLIPS the
    rendered frame back to the tile band with one half-plane per seam edge
    (`forge.sheet.clip_belt_to_band`, the single implementation). Non-seam
    sides keep their full content -- an end block's outer face and every row's
    near rim overhang from height are legitimate.
    """
    if direction in _FLOW:
        return (_OPPOSITE[direction], direction)
    if "_to_" in direction:
        frm, to = direction.split("_to_")
        return (frm, to)
    _, d = direction.split("_", 1)
    return (_OPPOSITE[d],)


def bank_overhang(spec: "BeltSpec", edge: str) -> float:
    """How far a straight running ALONG `edge` draws past that edge, in tiles.

    Derived from the frozen section, so it holds for every straight the build
    asserts against it. A station at offset `u` across the flow and height `z`
    lands `|u|` from the centreline on the ground, and height moves it up the
    screen by `z * sin(tilt)` -- the ground is squared (`ground_stretch`), so
    depth carries no factor. Past the north edge a bank therefore reaches
    `|u| + z sin t`, past the south edge `|u| - z sin t`, and past an east or
    west edge `|u|`. Either bank can face the edge, because the straight can
    flow either way along it. Zero when the section stays inside its tile, or
    when there is no section to derive from.
    """
    if spec.section is None:
        return 0.0
    lift = {"north": 1.0, "south": -1.0}.get(edge, 0.0) * sin(
        radians(spec.projection.tilt_deg))
    reach = max(abs(u) + z * lift for _, u, z in spec.section.stations)
    return max(0.0, reach - 0.5)


def seam_lift(spec: "BeltSpec", u: float) -> float:
    """How far up the screen a north or south seam is cut at offset `u` across
    the flow, in tiles. Negative where the surface there lies below ground.

    **A seam is cut where the surface the camera sees meets the tile edge.** A
    surface at height z meets its north or south tile edge `z * sin(tilt)` up
    the screen from where the ground does (`bank_overhang`). Cut on the
    ground's line, a band of a sunk canal's water went to the wrong tile: the
    southern tile drew its own seam extension where the northern tile's water
    lies. The extension runs straight on, so behind a curve it drew straight
    water against curved water, a step at every north-south join with a curve
    to its north (canal belt, user report 2026-12-01). Cut at each surface's
    own tile edge, a tile draws only what lies on it, so the join matches
    whatever its neighbour is. East and west seams are vertical on screen and
    take no lift.

    The section is swept straight across every seam, so a column of pixels at
    offset `u` sees one line of it (`CrossSection.surface`). A column sees +u
    or -u depending on which way the row flows, so the section must be
    mirrored. Zero with no section.
    """
    if spec.section is None:
        return 0.0
    if not spec.section.mirrored:
        raise ValueError(
            f"{spec.id}: the seam cut follows the section's surface, and a column "
            "sees either side of an unmirrored section depending on the flow")
    return spec.section.surface(u) * sin(radians(spec.projection.tilt_deg))


def seam_shortfall(spec: "BeltSpec", edge: str) -> float:
    """How far the run's own art stops short of its `edge` seam on screen, in
    tiles, at the column where it stops shortest (`seam_lift`): a raised surface
    at a south edge, a sunk one at a north edge. Zero for east and west."""
    if edge not in ("north", "south"):
        return 0.0
    px = geometry(spec).frame_px
    lifts = [seam_lift(spec, (x + 0.5 - px / 2.0) / spec.ppt) for x in range(px)]
    return max(0.0, max(lifts) if edge == "south" else -min(lifts))


def seam_overlap(spec: "BeltSpec", direction: str) -> int:
    """Pixels this row keeps past its seam edge when the packer clips it.

    **Only an `ending_*` row overlaps its seam, and by exactly what a main line
    draws over that seam.** A side-loading belt draws its `ending_D` on the
    main line's tile, on `transport-belt-endings`, above every belt. The main
    line's bank on that side overhangs the tile edge (`bank_overhang`) and is
    painted over the feeder's last tile, so with the patch clipped exactly at
    the seam it shows as a bank line straight across the feeder's mouth --
    measured at 3.7 px on `ending_south`, the north bank's crest standing up
    the screen. Keeping that many pixels of the patch's own seam extension
    covers it with the feeder's water and banks running on, which is what the
    feeder draws there anyway. At a plain line end the overlap lies on the
    pixels it repeats, provided the row lights its channel as the run does --
    which is why it bakes no shadow and keeps its own (`takes_shadow`).

    The run's last tile is cut where its surface meets the seam (`seam_lift`),
    so where that surface is raised or sunk it stops short of the seam's screen
    line. The patch keeps room for that band too (`seam_shortfall`), and the
    packer fills it with the run's straight beneath the patch art
    (`forge.sheet.run_end_band`), because end art need not reach that far.

    The margin is the larger of the two plus the section's own `tol`, rounded
    up to whole pixels; `forge.sheet.pack_belt` checks it against what the
    straights actually render. A build whose end art itself lies on the run's
    last tile (white water breaking over the end of the channel) declares how
    far in `BeltSpec.ending_reach`, and the margin is at least that. The patch
    itself is cut on the screen line plus this margin, because it is drawn above
    the run and the margin is measured in screen pixels. Every other row clips
    exactly at its seams: a straight or a curve hands off to a neighbour drawing
    the same section, and a `starting_*` patch sits before a run no other belt's
    bank overhangs.
    """
    if not direction.startswith("ending_"):
        return 0
    reach = ceil(spec.ending_reach * spec.ppt - 1e-9) if spec.ending_reach > 0.0 else 0
    edge = seam_edges(direction)[0]
    over = max(bank_overhang(spec, edge), seam_shortfall(spec, _OPPOSITE[edge]))
    if over <= 0.0:
        return reach
    return max(reach, ceil((over + spec.section.tol) * spec.ppt))


def start_band(spec: "BeltSpec", direction: str) -> tuple[float, float | None] | None:
    """`(outer, seam)` for a `starting_*` row the build places itself, or None.

    **The engine anchors a start patch on the tile behind the run but draws it
    in tile order, not above every belt.** Tiles draw north to south, then west
    to east, each tile's belt before the patch anchored there (coloured-bar
    probe, 2026-12-04, `docs/history/learnings/belts.md`). So the first tile of
    a north- or west-flowing run is drawn before its `starting_south` or
    `starting_east` patch, which draws over it; the first tile of a south- or
    east-flowing run is drawn after its `starting_north` or `starting_west`
    patch and covers whatever the patch reaches onto it, except where that
    straight is transparent. A patch in vanilla's band lies over whatever
    stands on the tile behind the run, such as a passing belt's bank and water.

    `outer` and `seam` are in tiles along the belt's flow from the edge the row
    shares with the run, positive onto the run's first tile. The packer erases
    the row's art upstream of `outer` and cuts its seam at `seam`, or on the
    edge's own line (`seam_lift`) when `seam` is None.
    """
    for row, outer, seam in spec.start_bands:
        if row == direction:
            return outer, seam
    return None


# The start rows an underground or a splitter draws from a companion sheet
# when the build moves its belt starts (`structure_spec`), in that sheet's row
# order, which is the order of their default indices.
STRUCTURE_STARTS: tuple[str, ...] = (
    "starting_south", "starting_west", "starting_north", "starting_east")


def structure_spec(spec: "BeltSpec") -> "BeltSpec | None":
    """The spec an underground's and a splitter's start rows are built and
    packed from, or None when the belt's own start rows serve them.

    **Both entities draw their structure over the run's first tile**, so a
    start the build moves onto that tile (`start_band`) lies under the
    structure: in game an underground's mouth showed the inlet wall's top with
    water at its corners, and a splitter's inlet showed open water with no wall
    (2026-12-04). Their start rows keep vanilla's band on the tile behind, so
    they are `spec` without `start_bands`, packed into a companion sheet
    (`forge.sheet.pack_belt`) that their animation set appends after the belt's
    twenty rows (`structure_start_index`).
    """
    if not spec.start_bands:
        return None
    return replace(spec, start_bands=())


def structure_start_index(direction: str) -> int:
    """The 1-based `starting_*_index` of `direction` in an underground's or a
    splitter's animation set: the belt's twenty rows, then the companion
    sheet's."""
    return DIRECTION_COUNT + 1 + STRUCTURE_STARTS.index(direction)


def takes_shadow(direction: str) -> bool:
    """Whether a row renders and bakes a shadow pass. AN `ending_*` ROW TAKES NONE.

    The row is drawn past the run on `transport-belt-endings`, above every
    belt, and at a side-load that tile is the main line's: a shadow baked into
    the row darkens the canal it lies on. So `forge.bl.belt_render` renders no
    shadow pass for it and `forge.sheet.pack_belt` composites none, and the
    build is free to leave the row's own geometry casting in the base frames,
    where it shades only the row's own channel -- as a straight's does. A build
    that switched the casting off to keep the patch from darkening its host
    also lost that self-shading, and the overlap the row keeps past its seam
    (`seam_overlap`) then showed as a lit step against the run's shaded water.
    `starting_*` rows still take one: their wall's cast shadow ships in the
    inlet's art, and dropping it changes that look.
    """
    return not direction.startswith("ending_")


@dataclass(frozen=True)
class CrossSection:
    """The profile every variant must present at every tile boundary.

    This is the belt equivalent of the footprint: straights, curves, starts,
    ends, culvert mouths and junctions all have to hand off to each other, so
    the section across the flow at x = +-0.5 (or y = +-0.5) is frozen once and
    every build asserts against it. A curve that closes its own seam but not the
    straight's is worse than useless -- it looks correct in isolation.

    `stations` are (offset across flow, height) pairs in tiles, ordered from one
    bank to the other, measured from the tile centreline with z = 0 the ground
    plane. `tol` is how far a build's geometry may sit from a station before the
    gate fails, in tiles. `water_z` is the waterline a channel holds between its
    walls, None for a section that holds no water.
    """

    stations: tuple[tuple[str, float, float], ...]
    tol: float = 0.004
    water_z: float | None = None

    def surface(self, u: float) -> float:
        """Height of what the camera sees at offset `u`, in tiles: the section's
        highest point over `u`, or the waterline where that lies under water.
        Zero past the section, where only ground lies."""
        top = None
        for (_, u0, z0), (_, u1, z1) in zip(self.stations, self.stations[1:]):
            if min(u0, u1) <= u <= max(u0, u1):
                z = max(z0, z1) if u0 == u1 else z0 + (z1 - z0) * (u - u0) / (u1 - u0)
                top = z if top is None else max(top, z)
        if top is None:
            return 0.0
        if self.water_z is not None and top < self.water_z:
            return self.water_z
        return top

    @property
    def mirrored(self) -> bool:
        """Whether the section is the same either way across the flow."""
        side = sorted((round(u, 9), round(z, 9)) for _, u, z in self.stations)
        return side == sorted((round(-u, 9), round(z, 9)) for _, u, z in self.stations)

    def height_at(self, name: str) -> float:
        for label, _, z in self.stations:
            if label == name:
                return z
        raise KeyError(name)

    def offset_at(self, name: str) -> float:
        for label, u, _ in self.stations:
            if label == name:
                return u
        raise KeyError(name)

    @property
    def width(self) -> float:
        us = [u for _, u, _ in self.stations]
        return max(us) - min(us)

    @property
    def top(self) -> float:
        return max(z for _, _, z in self.stations)


@dataclass(frozen=True)
class BeltSpec:
    """Everything the pipeline needs to render one belt animation set."""

    id: str
    frames: int = 16
    ppt: int = 64                     # the standard density, as Projection.ppt
    frame_tiles: float = 2.0          # camera-plane span of one frame, square
    periods_per_tile: int = 1         # pattern periods per tile along flow
    section: CrossSection | None = None
    projection: Projection = field(default_factory=Projection)
    mod: str | None = None   # `__<mod-name>__`; required for the Lua (`contract.shipping_mod`)
    # Tiles an `ending_*` row's own art reaches back past its seam onto the
    # run's last tile, which the packer keeps (`seam_overlap`).
    ending_reach: float = 0.0
    # The highest join step the `belt-joins` gate accepts between run tiles that
    # meet (`scripts/belt_joins.py`): the colour step across a seam row over the
    # steps beside it. A matched join reads near 1; textured art reads higher, so
    # set it from the build's own measured joins. None leaves the step unenforced.
    join_step_max: float | None = None
    # Where each `starting_*` row the build places itself lies (`start_band`):
    # `(row, outer, seam)`, in tiles along the belt's flow from the edge the row
    # shares with the run, positive onto the run's first tile. A row not listed
    # keeps vanilla's band on the tile behind the run.
    start_bands: tuple[tuple[str, float, float | None], ...] = ()
    # The build's camera profile, which `forge.entities.load` stores here from the build id
    # (`forge.cameras`); None for a spec made outside a build module, which renders as vanilla-45.
    camera: Camera | None = field(default=None, kw_only=True)

    @property
    def flow_period(self) -> float:
        """One pattern period, in tiles along the flow axis."""
        return 1.0 / self.periods_per_tile

    def phase(self, frame: int) -> float:
        """How far downstream frame `frame` is translated, in tiles.

        Frame 0 is the reference. Frame `frames` would be exactly one period,
        which is frame 0 again -- that identity is what closes the loop, and
        `check` asserts the arithmetic rather than trusting it.
        """
        return self.flow_period * (frame % self.frames) / self.frames

    def flow_vector(self, direction: str) -> tuple[float, float]:
        """Unit flow direction in forge world XY for a straight direction."""
        return _FLOW[direction]


@dataclass(frozen=True)
class BeltGeometry:
    """Everything derived. Computed, never measured off a rendered image."""

    frame_px: int
    scale: float
    ortho_scale: float
    sheet_w: int
    sheet_h: int
    columns: int
    rows: int
    flow_period: float
    phase_step: float
    content_w_px: int
    content_h_px: int


def geometry(spec: BeltSpec) -> BeltGeometry:
    frame_px = pixel_axis(-spec.frame_tiles / 2.0, spec.frame_tiles / 2.0, spec.ppt)[1]
    return BeltGeometry(
        frame_px=frame_px,
        scale=TILE_PX / spec.ppt,
        ortho_scale=frame_px / spec.ppt,
        sheet_w=frame_px * spec.frames,
        sheet_h=frame_px * DIRECTION_COUNT,
        columns=spec.frames,
        rows=DIRECTION_COUNT,
        flow_period=spec.flow_period,
        phase_step=spec.flow_period / spec.frames,
        content_w_px=round(CONTENT_W_TILES * spec.ppt),
        content_h_px=round(CONTENT_H_TILES * spec.ppt),
    )


def ground_stretch(spec: BeltSpec) -> float:
    """Scale to apply along world y before rendering a belt row: 1/cos(tilt).

    `forge.contract` maps ground depth to `y * cos(tilt)` and that is right for
    a building -- vanilla foreshortens too, which is why the storage tank's flat
    circular lid projects to an ellipse at 0.73. It is WRONG for anything that
    has to tile, because the engine does not foreshorten *placement*: a north
    neighbour is drawn one full tile of screen height away, the same pixel count
    an east neighbour is drawn sideways.

    Measured three ways off the game's own files, all agreeing:

      - vanilla's `north` row repeats its pattern every 32 px down screen y, the
        same 32 px the `east` row repeats along x. Under a foreshortened pitch
        it would have to be 32 * cos(45) = 22.6, and the autocorrelation there
        is strongly negative.
      - vanilla's per-row content spans y in [-0.53, +0.50] on the north row,
        the same +-0.5 tile the east row spans in x.
      - a vanilla ground tile variation is authored `size` tiles at 64 px per
        tile SQUARE, `scale = 0.5`. The ground grid is square on screen.

    Confirmed in game: two canals placed north-south left ~0.4 tiles of bare
    grass between them while the same pair placed east-west did not.

    Stretching the art by 1/cos(tilt) along world y and rendering through the
    unchanged tilted rig gives `y * (1/cos t) * cos t = y` for ground depth and
    leaves `z * sin t` for height untouched -- an oblique projection with square
    ground, which is what vanilla's belt sheet is drawn in. It is applied at
    render time only, after `build_belt`, so every cross-section assert still
    measures true model units.
    """
    # cos(tilt) alone, deliberately: a belt's square ground IS a depth stretch
    # of its own, and `belt_render` is the only thing that applies it.
    return 1.0 / cos(radians(spec.projection.tilt_deg))


def row_of(direction: str) -> int:
    """Sheet row for a direction name. The prototype index is this plus one."""
    return BELT_DIRECTIONS.index(direction)


def path_length(direction: str) -> float:
    """Length of the flow path across one tile, in tiles.

    A straight tile is 1.0; a curve is a quarter arc of radius 0.5, so 0.785.
    Factorio treats both as one tile of belt for item movement, so the phase is
    parameterised on *normalised* path position and the water on a curve
    genuinely runs 21% slower than on a straight. That is what vanilla does and
    it is invisible; resist the urge to "fix" it by lengthening the curve's
    pattern, which would break the seam with the straight it joins.
    """
    if direction in _FLOW:
        return 1.0
    if "_to_" in direction:
        return pi / 4.0
    return 1.0  # starting_* / ending_* are straight stubs


def check(spec: BeltSpec) -> list[str]:
    """Problems with the spec. Empty means good to render."""
    problems: list[str] = []
    g = geometry(spec)

    if spec.frames < 1:
        problems.append("frames must be at least 1")
    if spec.periods_per_tile < 1:
        problems.append("periods_per_tile must be at least 1")
    if g.sheet_w > SHEET_MAX_PX:
        problems.append(
            f"sheet width {g.sheet_w} exceeds the {SHEET_MAX_PX} px limit -- "
            f"lower frames or ppt"
        )
    if g.sheet_h > SHEET_MAX_PX:
        problems.append(
            f"sheet height {g.sheet_h} exceeds the {SHEET_MAX_PX} px limit -- "
            f"lower ppt ({DIRECTION_COUNT} rows is fixed by the prototype)"
        )
    if g.frame_px % 2:
        problems.append(f"frame {g.frame_px} px must be even")

    # The loop identity: frames * phase_step must be exactly one period, or the
    # wrap from the last frame back to the first jumps.
    if abs(spec.phase(spec.frames) - spec.phase(0)) > 1e-12:
        problems.append("phase does not close: frame `frames` != frame 0")
    if abs(g.phase_step * spec.frames - g.flow_period) > 1e-12:
        problems.append("phase_step * frames != flow_period")

    if spec.section is not None and spec.section.width > CONTENT_W_TILES:
        problems.append(
            f"cross-section is {spec.section.width:.3f} tiles wide against a "
            f"{CONTENT_W_TILES} tile allowance -- it will cover its neighbours"
        )
    return problems


def describe(spec: BeltSpec) -> str:
    """One-screen summary. Printed by every render so the log carries the math."""
    g = geometry(spec)
    lines = [
        f"{spec.id}",
        f"  frame          {spec.frame_tiles} x {spec.frame_tiles} tiles"
        f"  = {g.frame_px} x {g.frame_px} px  ({spec.ppt} px/tile)",
        f"  scale          {g.scale}",
        f"  sheet          {g.columns} frames x {g.rows} directions"
        f"  = {g.sheet_w} x {g.sheet_h} px",
        f"  flow           period {g.flow_period:.4f} tile"
        f"  ({spec.periods_per_tile} per tile)"
        f"  -> {1.0 / spec.periods_per_tile:.2f}x belt speed",
        f"  phase step     {g.phase_step:.6f} tile/frame",
        f"  content budget {g.content_w_px} x {g.content_h_px} px"
        f"  ({CONTENT_W_TILES} x {CONTENT_H_TILES} tiles)",
    ]
    if spec.section is not None:
        lines.append(f"  section        {spec.section.width:.3f} tiles wide,"
                     f" top {spec.section.top:+.3f}")
        for label, u, z in spec.section.stations:
            lines.append(f"    {label:<16} u {u:+.3f}   z {z:+.3f}")
    return "\n".join(lines)


def wiring(spec: BeltSpec, note: str = "") -> str:
    """The `belt_animation_set` block to paste into the mod.

    Lives here rather than in `forge.lua` because a belt shares none of that
    module's shape: no layers, no shift, no working visualisations -- one sprite
    table and twenty rows, and, when the build moves its starts, the set an
    underground and a splitter take (`structure_spec`).
    """
    g = geometry(spec)
    header = [
        "-- Rendered by the Factorio sprite forge. Do not hand-tune these",
        "-- numbers: re-render instead, or the Lua and the camera disagree.",
        f"--   {g.columns} frames x {g.rows} directions, {spec.ppt} px/tile",
        f"--   flow period {g.flow_period:.4f} tile"
        f" -> {1.0 / spec.periods_per_tile:.2f}x belt speed",
    ]
    if note:
        header.append(f"--   {note}")

    var = spec.id.replace("-", "_") + "_animation_set"
    body = [
        f"local {var} =",
        "{",
        "  animation_set =",
        "  {",
        f'    filename    = "{entity_graphics(spec, spec.id)}/'
        f'{spec.id}.png",',
        '    priority    = "extra-high",',
        f"    size        = {g.frame_px},",
        f"    scale       = {g.scale},",
        f"    frame_count = {g.columns},",
        f"    direction_count = {g.rows},",
        "  },",
        "}",
    ]
    if structure_spec(spec) is not None:
        # An underground's and a splitter's set: the belt's rows, then the
        # companion sheet's start rows (`structure_spec`).
        folder = entity_graphics(spec, spec.id)
        stripes = ((f"{spec.id}.png", g.rows),
                   (f"{spec.id}-structure-starts.png", len(STRUCTURE_STARTS)))
        body += [
            "",
            f"local {var[:-len('_animation_set')]}_structure_animation_set =",
            "{",
            "  animation_set =",
            "  {",
            '    priority    = "extra-high",',
            f"    size        = {g.frame_px},",
            f"    scale       = {g.scale},",
            f"    frame_count = {g.columns},",
            f"    direction_count = {g.rows + len(STRUCTURE_STARTS)},",
            "    stripes =",
            "    {",
            *(f'      {{filename = "{folder}/{name}", width_in_frames = {g.columns}, '
              f"height_in_frames = {rows}}}," for name, rows in stripes),
            "    },",
            "  },",
            *(f"  {d}_index = {structure_start_index(d)}," for d in STRUCTURE_STARTS),
            "}",
        ]
    return "\n".join(header) + "\n\n" + "\n".join(body)

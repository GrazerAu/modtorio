"""The structure contract: the *building* sprite of an underground-belt or a
splitter, Blender -> Factorio.

Pure Python. No bpy, no PIL. Imported by the Blender-side renderer, by the sheet
packer in system Python, and by the tests. Like `forge.contract` and
`forge.belt`, nothing here may grow a dependency.

Why a third contract
--------------------
`forge.contract` frames a building from *footprint plus margins* and hands the
leftover placement error to `shift`. `forge.belt` frames one tile of an
unbounded run. A `structure` is neither: it is a fixed-size cell in a sheet the
engine indexes by *direction* (and, for an underground belt, by *variant row*),
drawn over a belt tile that another sheet already owns. Its size is not ours to
choose per build -- it is the cell of a 4-way sheet, and every cell of that
sheet must be the same size.

So the frame is declared, in tiles, up front:

    frame_tiles = (w, h)   camera-plane span of one cell, CENTRED on the
                           entity origin.

and everything else is derived from that and `ppt`:

    width  = round(w * ppt)        (forced even)
    height = round(h * ppt)
    scale  = TILE_PX / ppt         (32 / 64 = 0.5 at the standard density)
    shift  = (0, 0)                BY CONSTRUCTION -- the frame is symmetric
                                   about the origin, so the image centre IS the
                                   entity origin and there is nothing to shift.

That last line is the whole point, and it is the repo's hard rule
(`forge-render § The one rule that outranks everything`) discharged by geometry
rather than by discipline: `scale` and `shift` are derived, never hand-tuned. A
sprite that sits wrong means the *frame* is wrong -- widen `frame_tiles` and
re-render. Vanilla crops its structure frames tight and pays for it with a
per-facing `shift` (the splitter's north frame is 160x70 at shift (7,0)); we
pay a few transparent pixels instead and keep `shift` out of the Lua entirely.

Reading vanilla's numbers into tiles
------------------------------------
Vanilla authors structure art at 64 px/tile and declares `scale = 0.5`, so a
measured frame converts as `tiles = px * scale / TILE_PX`, i.e. px / 64:

  * underground-belt structure: 192x192 px cell at scale 0.5 -> **3.0 x 3.0
    tiles**, 4 direction columns x 4 variant rows = 768x768 px. The standard
    density is vanilla's, so a Forge cell is the same 192 px and the sheet the
    same 768x768 px. (A covered canal's brief §1
    prose calls the cell "1.5x1.5 tiles"; that reading is inconsistent with its
    own pixel numbers and with the splitter measurements below, both of which
    divide by 64. `tiles_from_vanilla` is the derivation, in code.)
  * splitter structure: north 160x70 at shift (7,0) -> 2.5 x 1.09 tiles of
    content sitting 0.11 tiles off centre. Symmetrised about the origin that is
    `symmetric_tiles(160, 7) = 2.72` tiles across -- see SPLITTER_VANILLA, which
    carries all four facings and both patches.

The two sheet shapes
--------------------
`kind = "sprite4way"` -- ONE sheet. `Sprite4Way` per field, four direction
columns in Factorio's order (N, E, S, W) and one row per variant, each field
reading its row through the `y` offset. This is `underground-belt.structure`.

`kind = "animation4way"` -- one PNG PER FACING, each an `Animation` with its own
frame size, plus (east/west only) a `structure_patch` PNG drawn on a layer above
the items so cargo on the far lane vanishes behind a tall roof. This is
`splitter.structure` / `splitter.structure_patch`. `frame_count = 1` is valid and
is what these entities ship.

The model turns, the rig does not
---------------------------------
Same doctrine as `forge.belt`: the sun and camera are fixed in the game world,
so a west-facing gatehouse must be the same casting as a north-facing one, lit
by the same key. `yaw_for(direction)` is the rotation the build applies to its
canonical (north-facing) geometry. `scripts/turntable.py` swings the *rig*
instead; that is a diagnostic and must never ship.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .belt import CrossSection  # noqa: F401  (re-exported: builds gate on it)
from .cameras import Camera
from .contract import (DIRECTIONS, SHEET_MAX_PX, TILE_PX, Projection, entity_graphics,
                       pixel_axis, yaw_for)  # noqa: F401  (yaw_for re-exported: builds
                                 # import it from here)

# Factorio's direction order for a 4-way sheet. The columns of a Sprite4Way and
# the keys of an Animation4Way are both this, in this order. Get it wrong and
# every entity of the prototype faces the wrong way, silently and everywhere.
STRUCTURE_DIRECTIONS: tuple[str, ...] = DIRECTIONS

# The four rows of an `underground-belt.structure` sheet, in the order vanilla
# lays them out (a covered canal's brief §1, measured off
# `__base__/prototypes/entity/transport-belts.lua` and the PNG). Row index is
# the position here; the field's `y` offset is row * cell height.
UNDERGROUND_VARIANTS: tuple[str, ...] = (
    "direction_out",
    "direction_in",
    "direction_out_side_loading",
    "direction_in_side_loading",
)

# A splitter has one structure variant and, on east/west only, a patch.
SPLITTER_VARIANT = "structure"
PATCH_VARIANT = "structure_patch"
SPLITTER_PATCH_DIRECTIONS: tuple[str, ...] = ("east", "west")

# Vanilla's authoring density: 64 source px per tile, declared `scale = 0.5`.
VANILLA_PPT = TILE_PX * 2

KINDS = ("sprite4way", "animation4way")

OPPOSITE = {"north": "south", "east": "west", "south": "north", "west": "east"}


def sheet_direction(variant: str, direction: str) -> str:
    """The sheet COLUMN that art for an entity facing `direction` belongs in.

    The engine does NOT read all four rows of an `underground-belt.structure`
    sheet the same way. Measured in game, twice, with an opaque colour patch per
    cell and again by matching vanilla's own sprites against its own sheet:

        direction_in, direction_in_side_loading   -> column = the entity's
                                                     own direction
        direction_out, direction_out_side_loading -> column = the OPPOSITE
                                                     direction

    An exit is stored facing back down its own tunnel, so a north-flowing exit
    reads the SOUTH column of the `out` rows -- vanilla's sheet is authored that
    way and ours has to be too. Rendering is unaffected: the art for a facing is
    still rendered for that facing, it is only PLACED in the mirrored column.
    """
    if variant.startswith("direction_out"):
        return OPPOSITE[direction]
    return direction


def tiles_from_vanilla(px: float, scale: float = 0.5) -> float:
    """A measured vanilla sprite dimension, in tiles of camera plane."""
    return px * scale / TILE_PX


def symmetric_tiles(px: float, shift_px: float = 0.0, scale: float = 0.5) -> float:
    """Vanilla frame + shift -> the CENTRED frame that holds the same content.

    Vanilla crops tight and offsets with `shift`; this contract keeps the frame
    centred so `shift` is 0. The centred frame has to reach as far as the
    further edge of the offset one, hence twice the half-span plus the offset.
    """
    return 2.0 * (abs(shift_px) + px / 2.0) * scale / TILE_PX


# The vanilla splitter's four facings and two patches, measured at scale 0.5 in
# a canal divider's brief §1, converted to centred frames in tiles. Kept
# here rather than in a build so the next entity of this shape does not re-derive
# it; rounded UP to the next 1/8 tile (8 px at 64 ppt) so the numbers stay
# readable and the frame is never short.
SPLITTER_VANILLA: dict[str, tuple[float, float]] = {
    "north": (2.750, 1.125),   # 160x70 shift (7, 0)
    "east": (1.625, 1.750),    # 90x84  shift (4, 13)
    "south": (2.750, 1.000),   # 164x64 shift (4, 0)
    "west": (1.625, 1.750),    # 90x86  shift (6, 12)
}
SPLITTER_VANILLA_PATCH: dict[str, tuple[float, float]] = {
    "east": (1.500, 2.375),    # 90x104 shifted up ~20 px
    "west": (1.500, 2.250),    # 90x96  shifted up ~20 px
}


@dataclass(frozen=True)
class Cell:
    """One rendered image of a structure sheet: a variant seen from a facing.

    `name` is the CLI identity (`--structure-cells direction_out:north`) and the
    directory name under `out/<id>/structure/`. Nothing downstream ever infers a
    cell from file order.
    """

    variant: str
    direction: str

    @property
    def name(self) -> str:
        return f"{self.variant}:{self.direction}"

    @property
    def is_patch(self) -> bool:
        return self.variant == PATCH_VARIANT


def passes_for(cell: Cell,
               passes: tuple[str, ...] = ("base", "shadow")) -> tuple[str, ...]:
    """Which render passes a cell takes. A PATCH TAKES NO SHADOW.

    Every other cell bakes its shadow in (`structure` has no shadow layer), but
    a `structure_patch` is drawn on a layer **above the items**, so a baked
    ground shadow in it would be painted over the cargo it exists to hide --
    a dark smear travelling along the belt. The patch is the tall part of the
    building and nothing else; the shadow it casts is already in the base frame
    underneath.
    """
    return tuple(p for p in passes if not (cell.is_patch and p == "shadow"))


@dataclass(frozen=True)
class StructureSpec:
    """Everything the pipeline needs to render one `structure` sheet.

    frame_tiles      camera-plane span of a cell, in tiles, centred on the
                     entity origin. Fixed, not fitted: see the module docstring.
    direction_tiles  per-facing overrides as ((direction, w, h), ...). An
                     Animation4Way may size each facing separately; a
                     Sprite4Way may not, and `check` enforces that.
    patch_tiles      ((direction, w, h), ...). Presence declares the patch: a
                     facing not listed here emits `util.empty_sprite()`.
    lanes            across-flow centres of the water apertures, in tiles from
                     the entity origin. (0.0,) for a 1x1 culvert, (-0.5, +0.5)
                     for a 2x1 divider.
    section          the frozen belt cross-section this structure has to meet at
                     its open boundaries. Optional, but when given `check`
                     refuses an aperture wider than the section's own rim.
    """

    id: str
    kind: str = "sprite4way"
    ppt: int = 64                     # the standard density, as Projection.ppt
    frames: int = 1
    frame_tiles: tuple[float, float] = (3.0, 3.0)
    direction_tiles: tuple[tuple[str, float, float], ...] = ()
    patch_tiles: tuple[tuple[str, float, float], ...] = ()
    variants: tuple[str, ...] = UNDERGROUND_VARIANTS
    directions: tuple[str, ...] = STRUCTURE_DIRECTIONS

    # The water interface. Nothing solid may stand in a lane's aperture between
    # `aperture_z` and `aperture_top` -- that is where the water and the cargo
    # go, and closing it is what turns a culvert into a wall.
    lanes: tuple[float, ...] = (0.0,)
    aperture_half: float = 0.400
    aperture_z: float = -0.200
    aperture_top: float = 0.100
    section: CrossSection | None = None
    aperture_station: str = "rim_inner"

    projection: Projection = field(default_factory=Projection)
    mod: str | None = None   # `__<mod-name>__`; required for game paths (`contract.shipping_mod`)
    # The build's camera profile, which `forge.entities.load` stores here from the build id
    # (`forge.cameras`); None for a spec made outside a build module, which renders as vanilla-45.
    camera: Camera | None = field(default=None, kw_only=True)

    # ---- frames -----------------------------------------------------------

    @property
    def scale(self) -> float:
        """The Factorio `scale` field. Derived from density, never chosen."""
        return TILE_PX / self.ppt

    @property
    def shift_tiles(self) -> tuple[float, float]:
        """Always (0, 0). The frame is centred on the entity origin."""
        return (0.0, 0.0)

    def extent(self, direction: str) -> tuple[float, float]:
        """Cell span in tiles for a facing."""
        for d, w, h in self.direction_tiles:
            if d == direction:
                return (w, h)
        return self.frame_tiles

    def patch_extent(self, direction: str) -> tuple[float, float]:
        for d, w, h in self.patch_tiles:
            if d == direction:
                return (w, h)
        raise KeyError(f"{self.id}: no structure_patch for {direction}")

    def has_patch(self, direction: str) -> bool:
        return any(d == direction for d, _, _ in self.patch_tiles)

    def cell_tiles(self, cell: Cell) -> tuple[float, float]:
        return (self.patch_extent(cell.direction) if cell.is_patch
                else self.extent(cell.direction))

    def cell_px(self, cell: Cell) -> tuple[int, int]:
        """Rendered resolution of a cell: the smallest even count on each axis
        that holds the declared cell, so the centre of the image is a pixel
        boundary, the frame stays symmetric and never falls short of
        `cell_tiles`, which is what the renderer checks the content against."""
        w, h = self.cell_tiles(cell)
        return (pixel_axis(-w / 2.0, w / 2.0, self.ppt)[1],
                pixel_axis(-h / 2.0, h / 2.0, self.ppt)[1])

    def ortho_scale(self, cell: Cell) -> float:
        """Blender camera `ortho_scale`: the frame's WIDTH in tiles.

        The camera is `sensor_fit = HORIZONTAL`, so this plus the resolution
        pins one rendered pixel to exactly 1/ppt of a tile across -- the same
        guarantee `forge.contract` gives, and the reason nothing downstream ever
        searches a rendered image for the art.
        """
        return self.cell_px(cell)[0] / self.ppt

    # ---- the cell grid ----------------------------------------------------

    def cells(self) -> tuple[Cell, ...]:
        """Every image this structure needs, in sheet order.

        Sprite4Way walks variant rows then direction columns, which IS the sheet
        layout. Animation4Way walks facings, then appends the patches -- they
        are separate files, so their order is cosmetic.
        """
        out = [Cell(v, d) for v in self.variants for d in self.directions]
        out += [Cell(PATCH_VARIANT, d) for d in self.directions
                if self.has_patch(d)]
        return tuple(out)

    def row_of(self, variant: str) -> int:
        """Sheet row for a variant. The field's `y` offset is this times the
        cell height -- and the ROW ORDER is the contract: vanilla reads
        direction_out, direction_in, direction_out_side_loading,
        direction_in_side_loading, top to bottom."""
        return self.variants.index(variant)

    def column_of(self, direction: str) -> int:
        return self.directions.index(direction)

    def column_for(self, cell: Cell) -> int:
        """Sheet column a cell's ART belongs in -- which is NOT always the
        column of its own direction. See `sheet_direction`."""
        return self.column_of(sheet_direction(cell.variant, cell.direction))

    def y_offset(self, variant: str) -> int:
        return self.row_of(variant) * self.cell_px(Cell(variant, self.directions[0]))[1]

    def cell_origin(self, cell: Cell) -> tuple[int, int]:
        """Top-left pixel of a cell in the packed sheet. Sprite4Way only."""
        w, h = self.cell_px(cell)
        return (self.column_for(cell) * w, self.row_of(cell.variant) * h)

    def filename_for(self, cell: Cell) -> str:
        """The PNG this cell lands in.

        One sheet for a Sprite4Way; one file per facing for an Animation4Way,
        with the patch a sibling so a draw-order fix never disturbs the base.
        """
        if self.kind == "sprite4way":
            return f"{self.id}.png"
        if cell.is_patch:
            return f"{self.id}-{cell.direction}-patch.png"
        return f"{self.id}-{cell.direction}.png"

    def path_for(self, cell: Cell) -> str:
        return f"{entity_graphics(self, self.id)}/{self.filename_for(cell)}"

    def at_ppt(self, ppt: int) -> "StructureSpec":
        return replace(self, ppt=ppt,
                       projection=replace(self.projection, ppt=ppt))


@dataclass(frozen=True)
class StructureGeometry:
    """Everything derived. Computed, never measured off a rendered image."""

    scale: float
    shift_tiles: tuple[float, float]
    cell_w: int
    cell_h: int
    sheet_w: int
    sheet_h: int
    columns: int
    rows: int
    cells: int


def geometry(spec: StructureSpec) -> StructureGeometry:
    """Sheet arithmetic. For an Animation4Way `sheet_*` is the LARGEST file."""
    first = Cell(spec.variants[0], spec.directions[0])
    cw, ch = spec.cell_px(first)
    if spec.kind == "sprite4way":
        sheet_w = cw * len(spec.directions)
        sheet_h = ch * len(spec.variants)
    else:
        sizes = [spec.cell_px(c) for c in spec.cells()]
        sheet_w = max(w for w, _ in sizes) * spec.frames
        sheet_h = max(h for _, h in sizes)
    return StructureGeometry(
        scale=spec.scale,
        shift_tiles=spec.shift_tiles,
        cell_w=cw,
        cell_h=ch,
        sheet_w=sheet_w,
        sheet_h=sheet_h,
        columns=len(spec.directions),
        rows=len(spec.variants),
        cells=len(spec.cells()),
    )


# ---------------------------------------------------------------------------
# The water aperture gate
# ---------------------------------------------------------------------------

def aperture_windows(spec: StructureSpec) -> tuple[tuple[float, float], ...]:
    """Across-flow spans that must stay clear of solid geometry, in tiles.

    One per lane. A culvert has one; a divider has two, at x = +-0.5.
    """
    return tuple((c - spec.aperture_half, c + spec.aperture_half)
                 for c in spec.lanes)


def aperture_intrusions(
    spec: StructureSpec,
    solids: tuple[tuple[str, float, float, float, float], ...],
) -> list[str]:
    """Which solids stand in the water.

    `solids` are `(name, u_min, u_max, z_min, z_max)` boxes in tiles, `u` across
    flow and `z` up, measured on the build's canonical (north-facing) geometry.
    A solid intrudes when it overlaps a lane's aperture in `u` AND overlaps the
    clear band `[aperture_z, aperture_top]` in `z` -- a lintel spanning the
    channel high above the waterline is legal and is the whole point of a
    gatehouse; a pier standing in the channel is not.

    Pure arithmetic, so it runs at `--stage structure-geometry` with no GPU.
    """
    # Touching the edge of the window is not standing in it: a pier whose inner
    # face IS the aperture edge is exactly where the bank is meant to be, and
    # float arithmetic on a lane offset (0.5 - 0.4 = 0.09999999999999998) must
    # not turn that into a failure.
    tol = 1e-6
    bad: list[str] = []
    for name, u0, u1, z0, z1 in solids:
        if z1 <= spec.aperture_z + tol or z0 >= spec.aperture_top - tol:
            continue
        for lo, hi in aperture_windows(spec):
            if u1 > lo + tol and u0 < hi - tol:
                bad.append(
                    f"{name}: u [{u0:+.3f}, {u1:+.3f}] z [{z0:+.3f}, {z1:+.3f}] "
                    f"stands in the aperture [{lo:+.3f}, {hi:+.3f}] "
                    f"z [{spec.aperture_z:+.3f}, {spec.aperture_top:+.3f}]"
                )
                break
    return bad


def _section_rim(spec: StructureSpec) -> float | None:
    """Half-width of the frozen section's inner rim, if the section names it."""
    sec = spec.section
    if sec is None:
        return None
    for name in (spec.aperture_station,
                 f"{spec.aperture_station}_r", f"{spec.aperture_station}_l"):
        try:
            return abs(sec.offset_at(name))
        except KeyError:
            continue
    return None


def check(spec: StructureSpec) -> list[str]:
    """Problems with the spec. Empty means good to render."""
    problems: list[str] = []
    g = geometry(spec)

    if spec.kind not in KINDS:
        problems.append(f"kind {spec.kind!r} is not one of {KINDS}")
    if spec.frames < 1:
        problems.append("frames must be at least 1")
    if not spec.variants:
        problems.append("no variants: nothing to render")
    for d in spec.directions:
        if d not in STRUCTURE_DIRECTIONS:
            problems.append(f"{d!r} is not a Factorio direction")
    if tuple(spec.directions) != STRUCTURE_DIRECTIONS:
        problems.append(
            "a 4-way sheet must carry all four directions in N, E, S, W order "
            "-- the engine indexes the column, it does not read a name")

    if spec.kind == "sprite4way":
        if spec.frames != 1:
            problems.append(
                "a Sprite4Way sheet has no frame axis: frames must be 1 "
                "(a structure that animates is an Animation4Way)")
        sizes = {spec.cell_px(Cell(v, d))
                 for v in spec.variants for d in spec.directions}
        if len(sizes) > 1:
            problems.append(
                f"every cell of one sheet must be the same size, got {sorted(sizes)}"
                " -- per-direction extents need kind='animation4way'")
        if spec.patch_tiles:
            problems.append("structure_patch belongs to a splitter, not a "
                            "Sprite4Way structure sheet")
    else:
        for d, _, _ in spec.patch_tiles:
            if d not in SPLITTER_PATCH_DIRECTIONS:
                problems.append(
                    f"structure_patch on {d}: vanilla ships patches on "
                    f"{SPLITTER_PATCH_DIRECTIONS} only, the others are "
                    f"util.empty_sprite()")

    for cell in spec.cells():
        w, h = spec.cell_px(cell)
        if w % 2 or h % 2:
            problems.append(f"{cell.name}: {w}x{h} px must be even on both axes")
    if g.sheet_w > SHEET_MAX_PX or g.sheet_h > SHEET_MAX_PX:
        problems.append(
            f"sheet {g.sheet_w}x{g.sheet_h} exceeds the {SHEET_MAX_PX} px limit "
            f"-- lower ppt or the frame extent")

    rim = _section_rim(spec)
    if rim is not None and spec.aperture_half > rim + 1e-9:
        problems.append(
            f"aperture half-width {spec.aperture_half:.3f} is wider than the "
            f"frozen section's {spec.aperture_station} at {rim:.3f} -- the "
            f"opening would cut into the bank the canal hands over")
    if spec.aperture_top <= spec.aperture_z:
        problems.append("aperture_top must stand above aperture_z")
    return problems


def describe(spec: StructureSpec) -> str:
    """One-screen summary. Printed by every render so the log carries the math."""
    g = geometry(spec)
    lines = [
        f"{spec.id}  ({spec.kind})",
        f"  density        {spec.ppt} px/tile  -> scale = {g.scale}",
        f"  shift          {g.shift_tiles[0]:.1f}, {g.shift_tiles[1]:.1f}"
        f"  (frames are centred on the entity origin, by construction)",
        f"  cells          {g.cells} = {g.rows} variant(s) x {g.columns} facing(s)"
        + (f" + {len(spec.patch_tiles)} patch(es)" if spec.patch_tiles else ""),
    ]
    if spec.kind == "sprite4way":
        w, h = spec.frame_tiles
        lines.append(f"  cell           {w} x {h} tiles = {g.cell_w} x {g.cell_h} px")
        lines.append(f"  sheet          {g.sheet_w} x {g.sheet_h} px")
    for cell in spec.cells():
        tw, th = spec.cell_tiles(cell)
        cw, ch = spec.cell_px(cell)
        lines.append(f"    {cell.name:<34} {tw:.3f} x {th:.3f} tiles"
                     f" = {cw:>4} x {ch:>4} px"
                     + (f"   y {spec.y_offset(cell.variant)}"
                        if spec.kind == "sprite4way" else ""))
    for i, (lo, hi) in enumerate(aperture_windows(spec)):
        lines.append(f"  aperture {i}     u [{lo:+.3f}, {hi:+.3f}]"
                     f"  z [{spec.aperture_z:+.3f}, {spec.aperture_top:+.3f}]")
    return "\n".join(lines)


def parse_cells(spec: StructureSpec, text: str) -> tuple[Cell, ...]:
    """`--structure-cells` -> cells. Accepts `variant:direction` or a bare
    direction (every variant at that facing). Unknown names are an error, not a
    silent empty render."""
    if not text:
        return spec.cells()
    known = {c.name: c for c in spec.cells()}
    out: list[Cell] = []
    for token in (t.strip() for t in text.split(",") if t.strip()):
        if token in known:
            out.append(known[token])
            continue
        matched = [c for c in spec.cells() if c.direction == token]
        if not matched:
            raise SystemExit(
                f"[forge] unknown cell {token!r}; known: "
                + ", ".join(sorted(known)))
        out += matched
    return tuple(out)


# ---------------------------------------------------------------------------
# Lua
# ---------------------------------------------------------------------------

def _field(key: str, value: str, indent: str) -> str:
    return f"{indent}{key:<12} = {value},"


def _sprite4way(spec: StructureSpec, variant: str, indent: str) -> str:
    g = geometry(spec)
    inner = indent + "    "
    lines = [
        _field("filename", f'"{spec.path_for(Cell(variant, "north"))}"', inner),
        _field("priority", '"extra-high"', inner),
        _field("frames", str(len(spec.directions)), inner),
        _field("width", str(g.cell_w), inner),
        _field("height", str(g.cell_h), inner),
        _field("y", str(spec.y_offset(variant)), inner),
        _field("scale", str(g.scale), inner),
    ]
    body = "\n".join(lines)
    return (f"{indent}{variant} =\n{indent}{{\n"
            f"{indent}  sheet =\n{indent}  {{\n{body}\n{indent}  }},\n"
            f"{indent}}},")


def _animation(spec: StructureSpec, cell: Cell, indent: str) -> str:
    w, h = spec.cell_px(cell)
    inner = indent + "  "
    lines = [
        _field("filename", f'"{spec.path_for(cell)}"', inner),
        _field("priority", '"extra-high"', inner),
        _field("frame_count", str(spec.frames), inner),
        _field("width", str(w), inner),
        _field("height", str(h), inner),
        _field("scale", str(spec.scale), inner),
    ]
    if spec.frames > 1:
        lines.insert(3, _field("line_length", str(spec.frames), inner))
    body = "\n".join(lines)
    return f"{indent}{cell.direction} =\n{indent}{{\n{body}\n{indent}}},"


def _header(spec: StructureSpec, note: str) -> list[str]:
    g = geometry(spec)
    out = [
        "-- Rendered by the Factorio sprite forge. Do not hand-tune these",
        "-- numbers: re-render instead, or the Lua and the camera disagree.",
        f"--   {spec.kind}, {g.cells} cell(s), {spec.ppt} px/tile"
        f" -> scale {g.scale}",
        "--   no shift field: every frame is centred on the entity origin, so",
        "--   the shift is 0 by construction (forge/structure.py).",
    ]
    if spec.kind == "sprite4way":
        out.append(f"--   sheet {g.sheet_w}x{g.sheet_h}, cell {g.cell_w}x{g.cell_h},"
                   f" rows {', '.join(spec.variants)}")
    if note:
        out.append(f"--   {note}")
    return out


def wiring(spec: StructureSpec, note: str = "") -> str:
    """The `structure` (and `structure_patch`) block to paste into the mod.

    Lives here rather than in `forge.lua` for the same reason `forge.belt` keeps
    its own: a structure shares none of that module's shape -- no layers, no
    shift, no working visualisations.
    """
    var = spec.id.replace("-", "_")
    if spec.kind == "sprite4way":
        body = [f"local {var}_structure =", "{"]
        body += [_sprite4way(spec, v, "  ") for v in spec.variants]
        body.append("}")
        return "\n".join(_header(spec, note)) + "\n\n" + "\n".join(body)

    body = [f"local {var}_structure =", "{"]
    body += [_animation(spec, Cell(SPLITTER_VARIANT, d), "  ")
             for d in spec.directions]
    body.append("}")

    parts = ["\n".join(_header(spec, note)), "\n".join(body)]
    if spec.patch_tiles:
        patch = [f"local {var}_structure_patch =", "{"]
        for d in spec.directions:
            if spec.has_patch(d):
                patch.append(_animation(spec, Cell(PATCH_VARIANT, d), "  "))
            else:
                # Not an oversight: Animation4Way needs all four keys, and
                # vanilla puts an empty sprite on the facings with no patch.
                patch.append(f"  {d} = util.empty_sprite(),")
        patch.append("}")
        parts.append("\n".join(patch))
    return "\n\n".join(parts)

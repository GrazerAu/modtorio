"""The resource render class: a placed ore's 8x8 sheet, rendered cell by cell from one master.

A build declares `RESOURCE = ResourceSpec(...)`: its id, mod, source and the colours its packing
uses (the ground it sits on, the shadow umber, the grit palette and an optional accent mineral).
The camera, the cell size, the sheet layout and the Lua are the engine's.

## Sheet axes (Factorio 2.1.25 `ResourceEntityPrototype.stages`)

`stages` is an `AnimationVariations` with `sheet = AnimationSheet`. Its prototype docs say
`frame_count` is the frames per row and `variation_count` the number of rows. For a resource
the rows are the richness stages, so **Factorio's `variation_count` counts stage rows**, not the
natural variations:

- rows (Y) are richness stages `st`: row 0 is the richest, row 7 the poorest (`variation_count`);
- columns (X) are the natural variations `vr` of one stage (`frame_count`).

Every cell pastes at `(vr * cell_px, st * cell_px)`. `stage_counts` (which amount each row starts
at) is the consumer prototype's, not the sheet's.

## Pixels

A cell covers 2 x 2 tiles. Blender renders each cell at 256 px (128 px a tile) into a 2048 px
master; the shipped sheet is the master at half size, 1024 px, `size = 128` and `scale = 0.5`
(64 px a tile), with no `hr_version`.

## Packing (system Python)

`pack` lifts the steps a hand-tuned ore packer proved, parameterized by the spec:

1. `fit_margin` slides, or if it must shrinks, a cell's opaque part inside an 8 px clear margin;
2. `warm_shadows` turns the shadow catcher's black into the spec's `shadow_rgb`;
3. `soft_knee` compresses the hottest sun flashes so a white face does not repeat on every tile;
4. `settle_row` slides each cell of a dense row inside its margin so a packed patch shows the
   same brightness, accent and cover across a tile (`forge.ore_metrics` packed ripple);
5. `grit_skirt` adds a soft skirt of dust and grit round each deposit's foot, stronger on the
   dense rows (`row_grit`), from the spec's grit palette;
6. the 3 px outer border of each master cell is cleared, and each cell is downsampled 2048 -> 1024
   with Lanczos and a light unsharp mask, its 1 px border cleared to alpha 0.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from math import cos, isfinite, radians
from typing import Any

from .sources import BlendSource, ProceduralSource

STAGES = 8
"""Richness stages: the sheet's ROWS, Factorio's `variation_count`."""
VARIATIONS = 8
"""Natural variations of one stage: the sheet's COLUMNS, Factorio's `frame_count`."""
CELL_TILES = 2.0
"""A cell's width and height in tiles."""
MASTER_CELL_PX = 256
CELL_PX = 128
"""A shipped cell's side, the Lua's `size`."""
SCALE = 0.5
MASTER_PX = MASTER_CELL_PX * VARIATIONS
SHEET_PX = CELL_PX * VARIATIONS
TILT_DEG = 45.0
CELL_PITCH = (4.0, 5.0)
"""Template spacing of the cell origins in metres, across (variations) and back (stages)."""
PROOF_PX = 384
PROOF_MIN_TILES = 0.75
EDGE = 4
"""Pixels of a 256 px cell kept clear when a dense row's cells settle."""
MASTER_BORDER = 3
PRIORITY = "extra-high"

CLUSTERS = "Clusters"
"""The collection of hero pieces the `resource-geometry` proof renders, one per child collection
(or per object when it has none)."""
GRID = "Grid"
ORIGIN = "cell_origin"
"""The name every cell's origin empty starts with (`cell_origin.s<st>v<vr>`)."""

RIG_KEYWORDS = ("tilt_deg", "cell_px", "cell_tiles", "scale", "master_px", "sheet_px")
"""The camera and sheet values a resource build never sets."""

DESERT_SAND = (176, 132, 88)
"""`forge.ore_metrics.DESERT_SAND`, kept here so Blender's Python, which has no Pillow, can
import the spec."""
LUMA = (0.2126, 0.7152, 0.0722)
DEFAULT_SHADOW = (30, 19, 11)
DEFAULT_GRIT_BASE = (60, 44, 28)
ROW_GRIT = (0.45, 0.43, 0.42, 0.40, 0.38, 0.36, 0.33, 0.30)

PACK_FINDINGS = 1
PACK_ABORT = 2


@dataclass(frozen=True)
class GritColour:
    """One grit colour: `share` of the skirt's 2 px picks, after the colours before it, where the
    deposit's proximity is above `near` (0 is anywhere in the skirt)."""

    rgb: tuple[int, int, int]
    share: float
    near: float = 0.0


DEFAULT_GRIT = (GritColour((28, 22, 17), 0.30), GritColour((92, 66, 38), 0.22))
"""Dark umber and brown over the base umber: a desert patch's dust."""


@dataclass(frozen=True)
class AccentBand:
    """An accent mineral by colour: a hue band in degrees, a minimum saturation and a minimum
    brightest channel of 255 (`forge.ore_metrics.hsv_band`)."""

    hue_deg: tuple[float, float]
    sat_min: float = 0.45
    val_min: float = 110.0

    def mask(self):
        from .ore_metrics import hsv_band

        return hsv_band(self.hue_deg, self.sat_min, self.val_min)


@dataclass(frozen=True)
class ResourceSpec:
    """What a resource build declares. Everything else is derived (`geometry`)."""

    id: str
    mod: str | None = None
    source: BlendSource | ProceduralSource | None = None
    ground_rgb: tuple[int, int, int] = DESERT_SAND
    """The ground the patch is drawn on: previews, and the ripple the dense rows settle on."""
    shadow_rgb: tuple[int, int, int] = DEFAULT_SHADOW
    grit_base: tuple[int, int, int] = DEFAULT_GRIT_BASE
    grit: tuple[GritColour, ...] = DEFAULT_GRIT
    accent: AccentBand | None = None
    row_grit: tuple[float, ...] = ROW_GRIT
    settle_rows: tuple[int, ...] = (0, 1, 2, 3)
    settle_ground: float | None = None
    """Ground brightness, 0 to 1, the dense rows settle on; None reads `ground_rgb`'s."""
    knee: float = 188.0
    knee_slope: float = 0.45
    fit_pad: int = 8
    model_height: float = 0.5
    source_lighting: str = "forge"
    filename: str | None = None
    """The sheet's Lua path; None is `__<mod>__/graphics/entity/<id>/<id>.png`."""


@dataclass(frozen=True)
class ResourceGeometry:
    """What `forge-render` derives for a resource sheet; a build sets none of it."""

    stages: int
    variations: int
    cell_tiles: float
    master_cell_px: int
    cell_px: int
    master_px: int
    sheet_px: int
    scale: float
    tilt_deg: float
    proof_px: int


def geometry(spec: ResourceSpec | None = None) -> ResourceGeometry:
    return ResourceGeometry(STAGES, VARIATIONS, CELL_TILES, MASTER_CELL_PX, CELL_PX, MASTER_PX,
                            SHEET_PX, SCALE, TILT_DEG, PROOF_PX)


def cells() -> list[tuple[int, int]]:
    """Every `(st, vr)`, stage rows first."""
    return [(st, vr) for st in range(STAGES) for vr in range(VARIATIONS)]


def cell_name(st: int, vr: int) -> str:
    return f"Cell_s{st}v{vr}"


def origin_name(st: int, vr: int) -> str:
    return f"{ORIGIN}.s{st}v{vr}"


def cell_file(st: int, vr: int) -> str:
    return f"s{st}v{vr}.png"


def cell_origin(st: int, vr: int) -> tuple[float, float, float]:
    """The template's origin of cell `(st, vr)`: variations run east, richer stages north."""
    return ((vr - (VARIATIONS - 1) / 2) * CELL_PITCH[0],
            ((STAGES - 1) / 2 - st) * CELL_PITCH[1], 0.0)


def cell_box(st: int, vr: int, px: int = CELL_PX) -> tuple[int, int, int, int]:
    """Where cell `(st, vr)` sits on a sheet of `px` cells: column `vr`, row `st`."""
    return (vr * px, st * px, (vr + 1) * px, (st + 1) * px)


def view_vectors(tilt_deg: float = TILT_DEG):
    """The camera's view direction and up axis for a tilt, as rig.camera sets them."""
    from math import sin

    t = radians(tilt_deg)
    return (0.0, sin(t), -cos(t)), (0.0, cos(t), sin(t))


OUT_DIR = "resource"
CELLS_DIR = "cells"
PROOF_DIR = "proof"


def output_dir(out, spec: ResourceSpec):
    """`<out>/<id>/resource/`: the cells, the proof, the sheets, the Lua and the receipt."""
    from pathlib import Path

    return Path(out) / spec.id / OUT_DIR


def mod_folder(spec: ResourceSpec) -> str:
    name = spec.mod.strip("_") if isinstance(spec.mod, str) else ""
    if not name:
        raise ValueError(f"{spec.id}: the resource names no mod for its Lua path; set "
                         "mod=\"<mod-name>\" on its ResourceSpec")
    return f"__{name}__"


def game_path(spec: ResourceSpec) -> str:
    return spec.filename or f"{mod_folder(spec)}/graphics/entity/{spec.id}/{spec.id}.png"


def lua(spec: ResourceSpec) -> str:
    """The prototype's `stages`: one `AnimationVariations` sheet (Factorio 2.1.25), with no
    `hr_version`. `variation_count` counts the richness-stage rows and `frame_count` the
    variations across a row."""
    return ("-- rows: richness stages, richest first (variation_count); "
            "columns: variations (frame_count)\n"
            "stages = {\n"
            "  sheet = {\n"
            f'    filename = "{game_path(spec)}",\n'
            f'    priority = "{PRIORITY}",\n'
            f"    size = {CELL_PX},\n"
            f"    frame_count = {VARIATIONS},\n"
            f"    variation_count = {STAGES},\n"
            f"    scale = {SCALE:g}\n"
            "  }\n"
            "},\n")


def _rgb(value) -> bool:
    return (isinstance(value, tuple) and len(value) == 3
            and all(isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 255
                    for c in value))


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def problems(spec) -> list[str]:
    """Why `spec` cannot render or pack. Empty means it can."""
    if not isinstance(spec, ResourceSpec):
        return [f"RESOURCE must be a ResourceSpec, not {type(spec).__name__}"]
    out = []
    if not isinstance(spec.id, str) or not spec.id or spec.id != spec.id.strip() or "/" in spec.id:
        out.append(f"resource id {spec.id!r} must be a non-empty name without spaces or slashes")
    if not isinstance(spec.source, (BlendSource, ProceduralSource)):
        out.append("source must be one BlendSource or ProceduralSource")
    for name in ("ground_rgb", "shadow_rgb", "grit_base"):
        if not _rgb(getattr(spec, name)):
            out.append(f"{name} {getattr(spec, name)!r} must be an (R, G, B) tuple of 0 to 255")
    if not isinstance(spec.grit, tuple) or not all(isinstance(g, GritColour) for g in spec.grit):
        out.append("grit must be a tuple of GritColour")
    else:
        for g in spec.grit:
            if not _rgb(g.rgb) or not _number(g.share) or not 0 <= g.share <= 1 \
                    or not _number(g.near) or not 0 <= g.near <= 1:
                out.append(f"grit colour {g!r} needs an RGB, a share and a near from 0 to 1")
        if sum(g.share for g in spec.grit if _number(g.share)) > 1 + 1e-9:
            out.append("grit shares add to more than 1")
    if spec.accent is not None and not (
            isinstance(spec.accent, AccentBand) and len(spec.accent.hue_deg) == 2
            and all(_number(h) for h in spec.accent.hue_deg)
            and _number(spec.accent.sat_min) and _number(spec.accent.val_min)):
        out.append("accent must be an AccentBand((low, high) hue degrees, sat_min, val_min)")
    if (not isinstance(spec.row_grit, tuple) or len(spec.row_grit) != STAGES
            or not all(_number(g) and 0 <= g <= 1 for g in spec.row_grit)):
        out.append(f"row_grit must be {STAGES} strengths from 0 to 1, one per stage row")
    if (not isinstance(spec.settle_rows, tuple)
            or not all(isinstance(r, int) and 0 <= r < STAGES for r in spec.settle_rows)):
        out.append(f"settle_rows must be stage rows from 0 to {STAGES - 1}")
    if spec.settle_ground is not None and not (_number(spec.settle_ground)
                                               and 0 <= spec.settle_ground <= 1):
        out.append("settle_ground must be a brightness from 0 to 1")
    if not _number(spec.knee) or not 0 < spec.knee <= 255:
        out.append("knee must be a luminance above 0 and up to 255")
    if not _number(spec.knee_slope) or not 0 <= spec.knee_slope <= 1:
        out.append("knee_slope must be from 0 to 1")
    if not isinstance(spec.fit_pad, int) or not 0 <= spec.fit_pad < MASTER_CELL_PX // 4:
        out.append(f"fit_pad must be whole pixels from 0 to {MASTER_CELL_PX // 4 - 1}")
    if not _number(spec.model_height) or spec.model_height <= 0:
        out.append("model_height must be a positive height in tiles")
    if spec.source_lighting not in ("forge", "preserve"):
        out.append("source_lighting must be 'forge' or 'preserve'")
    if spec.filename is not None and (not isinstance(spec.filename, str) or not spec.filename):
        out.append("filename must be a Lua path or None")
    return out


def entity_spec(spec: ResourceSpec):
    """The 2 x 2 tile `EntitySpec` the cell render's rig (`forge.bl.rig.apply`) lights and frames
    each cell with; the camera then moves cell to cell."""
    from .contract import EntitySpec

    return EntitySpec(id=spec.id, tiles=(int(CELL_TILES), int(CELL_TILES)),
                      model_height=spec.model_height, source=spec.source,
                      source_lighting=spec.source_lighting)


def describe(spec: ResourceSpec) -> str:
    g = geometry(spec)
    return (f"{spec.id}: {g.stages} richness-stage rows x {g.variations} variation columns, "
            f"{g.cell_tiles:g} x {g.cell_tiles:g} tiles a cell; master {g.master_px} px "
            f"({g.master_cell_px} px cells), sheet {g.sheet_px} px (size {g.cell_px}, "
            f"scale {g.scale:g}); tilt {g.tilt_deg:g} deg")


def spec_record(spec: ResourceSpec) -> dict[str, Any]:
    out = {}
    for f in fields(spec):
        value = getattr(spec, f.name)
        if f.name == "source":
            value = type(value).__name__ if value is not None else None
        elif f.name == "grit":
            value = [{"rgb": list(g.rgb), "share": g.share, "near": g.near} for g in value]
        elif f.name == "accent" and value is not None:
            value = {"hue_deg": list(value.hue_deg), "sat_min": value.sat_min,
                     "val_min": value.val_min}
        elif isinstance(value, tuple):
            value = list(value)
        out[f.name] = value
    return out


# ------------------------------------------------------------------------------------- packing
# System Python only: numpy and Pillow are imported where used, so Blender's Python can import
# this module for the spec and the layout.

def _np():
    import numpy as np

    return np


def warm_shadows(a, shadow_rgb=DEFAULT_SHADOW):
    """The shadow catcher's black, warmed to `shadow_rgb` and eased to at most 190 alpha."""
    np = _np()
    a = a.astype(np.float32)
    lum = a[..., :3].mean(-1)
    al = a[..., 3]
    sh = (al > 1) & (al < 235) & (lum < 24)
    a[sh, 0], a[sh, 1], a[sh, 2] = shadow_rgb
    a[sh, 3] = np.clip(a[sh, 3] * 0.85, 0, 190)
    return a


def fit_margin(a, pad=8):
    """Slide the cell's opaque part inside a `pad` px margin, shrinking it only if it cannot fit."""
    np = _np()
    from PIL import Image

    ys, xs = np.nonzero(a[..., 3] > 30)
    if len(xs) == 0:
        return a
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    n = a.shape[0]
    dx = max(0, pad - x0) - max(0, x1 - (n - pad))
    dy = max(0, pad - y0) - max(0, y1 - (n - pad))
    if dx == 0 and dy == 0:
        return a
    if (x1 - x0) <= n - 2 * pad and (y1 - y0) <= n - 2 * pad:
        return np.roll(np.roll(a, dy, 0), dx, 1)
    k = min((n - 2 * pad) / (x1 - x0), (n - 2 * pad) / (y1 - y0))
    im = Image.fromarray(a.astype(np.uint8)).crop((x0, y0, x1, y1))
    im = im.resize((int((x1 - x0) * k), int((y1 - y0) * k)), Image.LANCZOS)
    out = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    out.paste(im, ((n - im.width) // 2, (n - im.height) // 2))
    return np.asarray(out).astype(np.float32)


def soft_knee(a, knee=188.0, slope=0.45):
    """Compress luminance above `knee` to `slope`, so a sun flash does not repeat on every tile."""
    rgb = a[..., :3]
    lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
    hot = lum > knee
    k = _np().ones_like(lum)
    k[hot] = (knee + (lum[hot] - knee) * slope) / lum[hot]
    a[..., :3] = rgb * k[..., None]
    return a


def grit_skirt(a, row, seed, strength, base=DEFAULT_GRIT_BASE, palette=DEFAULT_GRIT):
    """A soft skirt of dust and grit round the deposit's foot, `strength` 0 to 1, from the base
    colour and the `palette` (`GritColour`), never over the deposit itself."""
    np = _np()
    from PIL import Image, ImageFilter

    h, w = a.shape[:2]
    fa = a[..., 3] / 255.0
    rock = fa > 0.85
    if not rock.any():
        return a
    rng = np.random.default_rng(seed)
    m = Image.fromarray((rock * 255).astype(np.uint8))
    tight = np.asarray(m.filter(ImageFilter.GaussianBlur(max(5, 11 - row * 0.5))), np.float32) / 255
    wide = np.asarray(m.filter(ImageFilter.GaussianBlur(max(9, 18 - row))), np.float32) / 255
    tight_se = np.roll(np.roll(tight, 3, 0), 6, 1)
    prox = np.clip(0.5 * tight + 0.5 * tight_se + 0.5 * wide, 0, 1)

    def clumps(div):
        c = rng.random((h // div, w // div)).astype(np.float32)
        return np.asarray(Image.fromarray((c * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC),
                          np.float32) / 255

    clump = 0.55 * clumps(16) + 0.45 * clumps(6)
    yy, xx = np.mgrid[0:h, 0:w]
    edge = np.minimum(np.minimum(xx, w - 1 - xx), np.minimum(yy, h - 1 - yy))
    fade = np.clip((edge - 8.0) / 14.0, 0, 1)
    env = np.clip(prox ** 1.05 * (0.4 + 1.05 * clump) * fade * strength, 0, 1)
    g2 = np.repeat(np.repeat(rng.random((h // 2, w // 2)), 2, 0), 2, 1)
    g1 = rng.random((h, w))
    dots = np.where(g2 < env * 0.50, rng.uniform(0.25, 0.68, (h, w)), 0.0)
    dots2 = np.where(g1 < env * 0.40, rng.uniform(0.15, 0.5, (h, w)), 0.0)
    stain = np.clip((0.5 * tight + 0.5 * tight_se - 0.15) * 0.38 * (0.45 + 0.75 * clump) * fade,
                    0, 0.26)
    sk = np.clip(1 - (1 - stain) * (1 - dots) * (1 - dots2), 0, 0.72)
    sk = np.where(rock, 0, sk)
    pick = np.repeat(np.repeat(rng.random((h // 2, w // 2)), 2, 0), 2, 1)
    rgb = np.zeros((h, w, 3), np.float32)
    rgb[:] = base
    at = 0.0
    for colour in palette:
        band = (pick >= at) & (pick < at + colour.share)
        if colour.near > 0:
            band &= prox > colour.near
        rgb[band] = colour.rgb
        at += colour.share
    rgb = np.clip(rgb * rng.uniform(0.82, 1.15, (h, w, 1)), 8, 160)
    oa = fa + sk * (1 - fa)
    safe = np.maximum(oa, 1e-5)[..., None]
    orgb = (a[..., :3] * fa[..., None] + rgb * sk[..., None] * (1 - fa[..., None])) / safe
    return np.dstack([orgb, oa * 255])


def ripple_score(r) -> float:
    return sum(r["lum"]) + 0.5 * sum(r["accent"]) + 4.0 * sum(r["bare"])


def ground_level(spec: ResourceSpec) -> float:
    """The brightness, 0 to 1, the dense rows settle on."""
    if spec.settle_ground is not None:
        return float(spec.settle_ground)
    return float(sum(c * w for c, w in zip(spec.ground_rgb, LUMA)) / 255.0)


def settle_row(cells_, st, spec: ResourceSpec, log=None):
    """Slide each cell of dense row `st` inside its clear margin so that a patch packed with the
    row shows the same brightness, accent and cover at every point of a tile, scored on the
    expected packed tile (`forge.ore_metrics`). Moves `cells_` in place. Returns the row's
    visibility map and its record."""
    from . import ore_metrics

    np = _np()
    is_accent = spec.accent.mask() if spec.accent is not None else None
    ground = ground_level(spec)
    keys = [(st, v) for v in range(VARIATIONS)]
    ch = {k: ore_metrics.channels(cells_[k], is_accent) for k in keys}
    room = {}
    for k in keys:
        ys, xs = np.nonzero(cells_[k][..., 3] > 8)
        n = cells_[k].shape[0]
        if len(xs) == 0:
            room[k] = (0, 0, 0, 0)
            continue
        room[k] = (-(xs.min() - EDGE), n - EDGE - 1 - xs.max(), -(ys.min() - EDGE),
                   n - EDGE - 1 - ys.max())
    shift = {k: (0, 0) for k in keys}
    rolled = dict(ch)
    total = sum(rolled.values())

    def score(tot):
        return ripple_score(ore_metrics.tile_ripple(ore_metrics.expected_tile(tot / len(keys), ground)))

    before = ore_metrics.tile_ripple(ore_metrics.expected_tile(total / len(keys), ground))
    for _ in range(3):
        for k in keys:
            x0, x1, y0, y1 = room[k]
            rest = total - rolled[k]
            best = (score(total), shift[k], rolled[k])
            for dx in range(max(x0, -40), min(x1, 40) + 1, 4):
                for dy in range(max(y0, -24), min(y1, 24) + 1, 4):
                    r = np.roll(np.roll(ch[k], dy, 1), dx, 2)
                    s = score(rest + r)
                    if s < best[0] - 1e-6:
                        best = (s, (dx, dy), r)
            shift[k], rolled[k] = best[1], best[2]
            total = rest + rolled[k]
    for k in keys:
        dx, dy = shift[k]
        cells_[k] = np.roll(np.roll(cells_[k], dy, 0), dx, 1)
    after = ore_metrics.tile_ripple(ore_metrics.expected_tile(total / len(keys), ground))

    def swing(r):
        return {n: [round(float(r[n][0]), 4), round(float(r[n][1]), 4)] for n in r}

    record = {"row": st, "before": swing(before), "after": swing(after),
              "shifts": [list(shift[k]) for k in keys]}
    if log is not None:
        log(f"settle row {st}: column/row swing "
            + "  ".join(f"{n} {before[n][0]:.2f}/{before[n][1]:.2f}->{after[n][0]:.2f}/{after[n][1]:.2f}"
                        for n in before))
    return ore_metrics.visibility(total[2] / len(keys)), record


def prepare_cell(a, spec: ResourceSpec):
    """A rendered 256 px cell, fitted, shadow-warmed and knee-compressed."""
    return soft_knee(warm_shadows(fit_margin(a, spec.fit_pad), spec.shadow_rgb),
                     spec.knee, spec.knee_slope)


def downsample(cell):
    """A finished 256 px master cell at 128 px: Lanczos, a light unsharp mask on RGB, the 1 px
    border cleared and fully clear pixels black."""
    np = _np()
    from PIL import Image, ImageFilter

    small = cell.resize((CELL_PX, CELL_PX), Image.LANCZOS)
    rgb = small.convert("RGB").filter(ImageFilter.UnsharpMask(radius=0.7, percent=40, threshold=3))
    small = Image.merge("RGBA", (*rgb.split(), small.getchannel("A")))
    sa = np.asarray(small).copy()
    sa[0, :, 3] = sa[-1, :, 3] = sa[:, 0, 3] = sa[:, -1, 3] = 0
    sa[sa[..., 3] == 0, :3] = 0
    return Image.fromarray(sa)


def grit_seed(st: int, vr: int) -> int:
    return 7000 + st * 41 + vr * 13


def pack(rendered: dict, spec: ResourceSpec, log=None) -> dict:
    """Pack 64 rendered 256 px cells, `{(st, vr): float RGBA array}`, into the 2048 px master
    and the 1024 px sheet: column `vr`, row `st`. Returns the images, the dense rows' visibility
    maps and the settle records."""
    np = _np()
    from PIL import Image

    missing = [k for k in cells() if k not in rendered]
    if missing:
        raise ValueError(f"missing rendered cells {[cell_file(*k) for k in missing]}")
    master = Image.new("RGBA", (MASTER_PX, MASTER_PX), (0, 0, 0, 0))
    sheet = Image.new("RGBA", (SHEET_PX, SHEET_PX), (0, 0, 0, 0))
    work = {k: prepare_cell(np.asarray(rendered[k], np.float32), spec) for k in cells()}
    visibility, settled = {}, []
    for st in sorted(set(spec.settle_rows)):
        visibility[st], record = settle_row(work, st, spec, log)
        settled.append(record)
    for st, vr in cells():
        a = grit_skirt(work[(st, vr)], st, grit_seed(st, vr), spec.row_grit[st], spec.grit_base,
                       spec.grit)
        b = MASTER_BORDER
        a[:b, :, 3] = a[-b:, :, 3] = 0
        a[:, :b, 3] = a[:, -b:, 3] = 0
        cell = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        master.paste(cell, cell_box(st, vr, MASTER_CELL_PX)[:2])
        sheet.paste(downsample(cell), cell_box(st, vr, CELL_PX)[:2])
    return {"master": master, "sheet": sheet, "visibility": visibility, "settled": settled}


def visibility_grid(vis, n: int = 32) -> list:
    """A visibility map as an `n` x `n` grid of block means, rows top to bottom."""
    np = _np()
    return np.round(vis.reshape(n, vis.shape[0] // n, n, vis.shape[1] // n).mean((1, 3)), 2).tolist()


def on_ground(sheet, rgb) -> Any:
    from PIL import Image

    bg = Image.new("RGBA", sheet.size, (*rgb, 255))
    bg.alpha_composite(sheet)
    return bg.convert("RGB")


def metrics(sheet, spec: ResourceSpec) -> dict:
    """The ore-patch sheet metrics of a packed sheet (`forge.ore_metrics`)."""
    from . import ore_metrics

    is_accent = spec.accent.mask() if spec.accent is not None else None
    mean, p5, p95 = ore_metrics.luminance(sheet)
    out = {"rows": ore_metrics.rows(sheet), "border_alpha": ore_metrics.border_alpha(sheet),
           "stage0_luminance": {"mean": mean, "p5": p5, "p95": p95},
           "ripple": ore_metrics.report(sheet, rows=tuple(sorted(set(spec.settle_rows))) or (0,),
                                        ground=spec.ground_rgb, is_accent=is_accent)}
    if is_accent is not None:
        share, columns = ore_metrics.accent_share(sheet, is_accent)
        out["accent"] = {"stage0_share": share, "columns": columns}
    return out


def check(sheet) -> list[str]:
    """The sheet's shape findings: its size, an empty cell and a cell border above alpha 0."""
    np = _np()
    from . import ore_metrics

    out = []
    if sheet.size != (SHEET_PX, SHEET_PX):
        out.append(f"sheet is {sheet.size[0]}x{sheet.size[1]}, not {SHEET_PX}x{SHEET_PX}")
        return out
    a = np.asarray(sheet)[..., 3]
    empty = [cell_file(st, vr) for st, vr in cells()
             if not (a[st * CELL_PX:(st + 1) * CELL_PX, vr * CELL_PX:(vr + 1) * CELL_PX] > 0).any()]
    if empty:
        out.append(f"empty cells {empty}")
    border = ore_metrics.border_alpha(sheet)
    if border:
        out.append(f"a cell's outer 1 px border reaches alpha {border}, not 0")
    return out


def proof_inset_px(width_tiles: float) -> int:
    """A proof piece's side on screen at zoom 2 (64 px a tile)."""
    return max(8, round(width_tiles * 64))


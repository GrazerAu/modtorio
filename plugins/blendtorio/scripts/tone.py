"""Measure a rendered sprite against its consumer's tonal band.

    python scripts/tone.py out/my-building/base/0000.png 4
    python scripts/tone.py out/my-belt/base/0000.png --class belt
    python scripts/tone.py my-building          # a build id works too

**The band comes from `forge.style`, not from this file.** Each project's
`<content>/<project>/style.json` is the single owner (BRIEF s4.2); the numbers used to live here AND in prose, and
that duplication had already produced a documented disagreement -- see the p95
retraction below.

An asset may declare a user-approved height criterion in its `review.json`.
That contract replaces only the height band and must be bound into the review
target with this reader, the gate and the unchanged style owner.

A band may cap the art above the footprint's north edge, where it covers the
inserters and belts on the row behind. `overhang_tile_rows` is the opaque area
above the edge over the footprint's width, in tile rows. `overhang_span` is the
widest opaque row more than `SPAN_CLEARANCE` tiles above the edge, over the
footprint's width: a full-width roof or wall that crosses the edge reads near
1.0, a pennant or a tree crown near its own width. The edge comes from the
`wiring.lua` the render wrote beside the frame: its shift and scale place the
footprint. Both ceilings bind whether or not the band also carries the advisory
height ratio.

**Which band depends on the consumer AND the asset class.** Until the owner
existed this script measured everything against one project's *building*
band, and a belt has its own: a p95 **ceiling** of 130 where the
building band wants a floor of 185, because a belt is a background surface that
transported items must read against. Applying the building band to a belt row
therefore fails it on p95 for having done the right thing, and passes its
saturation against a range nearly twice as wide as the one it should meet.

The consumer comes from the build id prefix (each profile's `build_prefix`), or from that
consumer's `extra_builds` list; pass `--class` for a belt or a structure. An
unrecognised build is an error, never a default profile.

Opaque pixels only. A sprite is mostly transparent, and averaging the alpha=0
region drags every statistic toward black -- which is how a building can look
correct here and read as washed out beside a vanilla neighbour.

**Measure the frame at rest.** Forge passes the gate the building as the game draws it at rest:
the base with the mechanism over it (`forge.sheet.resting_frame`, written to
`<root>/resting/<index>.png`), or the base frame for a build with no mechanism pass. A base
frame alone left out whatever the mechanism adds above or over the body, a tree's whole crown
among them. A band's `parts` each name a pass, and each part's rows read that pass's frame
beside the measured one (`FRAME_FOLDERS`): the flora band reads the trunk on the base frame and
the leaves on the mechanism frame. Every part row is advisory.

The band rows are not opinions; they were sampled off vanilla base sprites
with `measure` below (`scripts/vanilla_band.py` for a `building` band). See
STYLE 6a for the derivation and for what each miss actually means.

`hot_saturated` is the share of lit pixels that are both bright and strongly
coloured (HSV value over 0.75 and HSV saturation over 0.6). A sprite can sit
inside median, p5, p95 and mean saturation while a large area reads as glossy
orange paint; vanilla keeps that share small, so the band caps it. A band that
has no measured ceiling for it reports the share without judging it.

**The luma and saturation rows and the band's height_over_footprint are advisory**
(`forge.gates.ADVISORY`): they print, they are labelled, and they never fail the run. A miss goes
in the review package with its cause; it is never by itself a reason to retune an albedo, the
sun, the grade or a proportion. Pushing albedo and lighting until p95 and the height ratio
passed is what damaged a kiln's art. `hot_saturated`, the overhang ceiling and a
declared height criterion still judge.

**p95 is not a property of form.** This docstring used to claim it was -- that
the top of the band needs one large *curved* metallic surface catching the key,
and that a faceted building can therefore be correct sitting below the band.
That claim is **retracted**, not refined: it was written off a single building
that simply had no large light-valued material in it. Replacing an 18%
red-brown brick plinth with a 26% warm sandstone wall took the crusher from
163.7 to 195.7 with no change to the rig and no curved surface anywhere, and
the crusher measures **201.3** today while still being faceted throughout. When
the game-size image shows the fault a p95 miss points at, it is a material to
find, not a form to accept.

Do not chase it by pushing every albedo either -- that takes the median out of
band long before it moves p95. **Locate the blown pixels first:** threshold at
p95 and bin the survivors over a coarse grid of the content bbox, which names
the surface in one run. See LEARNINGS, 2026-07-30.

A band may also carry `brightness`, `contrast`, `richness` and `edge` rows (`EXTRA_ROWS`), each
advisory and printed only where the band has it; the flora band does. Without an `edge` row the
edge line is reported, not banded: the vanilla buildings' spread is wider than the change it was
meant to catch (skills/forge/references/render-compositing.md).

`off_palette` is the share of the lit pixels over `OFF_PALETTE_SATURATION` whose hue lies more
than `OFF_PALETTE_DEG` from the hue of every colour in the project's `style.json` palette, with
the largest connected region of them (`off_palette`). It is reported, never judged, and never
becomes a gate, for the reason above: a library variant the palette does not list, such as a
green reed mat, reads off palette and is still the owner's colour. A profile with no palette prints
no such row.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from forge import paths  # noqa: E402
from forge import gates, richness, style  # noqa: E402
from forge.finish import srgb  # noqa: E402
from forge.sheet import RESTING  # noqa: E402

# Rec. 709 luma, matching how the eye weights the channels.
LUMA = np.array([0.2126, 0.7152, 0.0722])
# A pixel counts toward `hot_saturated` above both HSV thresholds (value as max channel / 255).
HOT_VALUE = 0.75
HOT_SATURATION = 0.6
# Decimals the `hot_saturated` share and its ceiling print at, as `vanilla_band.py` prints the rows.
HOT_PLACES = 4
# Rows measured against a band, in print order. `hot_saturated` is judged only where the band has it.
BAND_ROWS = ("median", "p5", "p95", "saturation", "hot_saturated")
# Band rows reported as diagnostics: labelled advisory and kept out of the verdict. The band's
# height_over_footprint row is advisory too; a declared height criterion is not.
ADVISORY_ROWS = ("median", "p5", "p95", "saturation")
EXTRA_ROWS = ("brightness", "contrast", "richness", "edge")
"""Advisory rows a band may carry beside `BAND_ROWS`, printed only where it does (`rows`)."""
PART_ROWS = (*ADVISORY_ROWS, *EXTRA_ROWS)
"""The rows a band part may carry, each advisory."""
FRAME_FOLDERS = ("base", RESTING)
"""The folders under a frame root that hold a frame the gate measures: the base pass, and the
building at rest (`forge.sheet.resting_frame`)."""
ADVISORY_NOTE = (f"rows marked ({gates.ADVISORY}) are diagnostics: a miss goes in the review "
                 "package, and is not by itself a reason to retune materials or lighting")
# The edge metric counts only pixels this opaque, so a silhouette's soft fringe does not read as
# detail (docs/evidence/contact-chamber-composite-2026-10-09/scripts/mstats.py).
EDGE_ALPHA = 200
OFF_PALETTE_SATURATION = 0.25
"""HSV saturation a lit pixel, or a palette colour, must pass to carry a hue for `off_palette`.
Under it an 8-bit hue is noise: a pixel of value 48 at 0.25 has a chroma of 12 levels, so one
level turns its hue 5 degrees, a quarter of `OFF_PALETTE_DEG`. On an accepted temple at 10
degrees the share fell from 0.094 at saturation 0.15 to 0.031 at 0.20: two thirds of the
pixels it had called off palette were near grey. A palette colour under it, such as a faintly blue lead, would excuse every blue."""
OFF_PALETTE_DEG = 20.0
"""Hue distance from every palette hue beyond which a pixel is off palette. On three accepted
packets of one project, a mud granary and a crucible furnace held 99% of their judged pixels
within 10.5 and 13.1 degrees of a palette hue and read 0.000 and 0.0025 off at 20 degrees (0.044
for the furnace at 10), while a temple's green and blue paint read 0.016. At 25 and 30 degrees
the temple read 0.012, and past 20.3 the 40.6-degree gap between its palette's faience and blue
closes, so no hue between them could read off."""


def measure(path: Path) -> dict[str, float]:
    im = Image.open(path).convert("RGBA")
    a = np.asarray(im).astype(np.float64)
    rgb, alpha = a[..., :3], a[..., 3]

    opaque = alpha > 8
    if not opaque.any():
        raise SystemExit(f"{path}: no opaque pixels")
    px = rgb[opaque]

    lum = px @ LUMA
    mx, mn = px.max(axis=1), px.min(axis=1)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-9), 0.0)
    # Mean over *coloured* pixels. Including the near-black shadow side
    # pulls saturation down for a reason that has nothing to do with the
    # palette, and vanilla's figures are not computed that way.
    lit = lum > 12
    hot = (mx / 255.0 > HOT_VALUE) & (sat > HOT_SATURATION)

    return {
        "median": float(np.median(lum)),
        "p5": float(np.percentile(lum, 5)),
        "p95": float(np.percentile(lum, 95)),
        # HSV value, the brightest channel, in levels: luma reads a saturated red or orange
        # leaf far darker than it looks.
        "brightness": float(np.median(mx)),
        "saturation": float(sat[lit].mean()),
        # Over the same lit pixels as saturation, so the share is not diluted by shadow.
        "hot_saturated": float(hot[lit].mean()),
        "pixels": int(opaque.sum()),
        "height_px": int(opaque.any(axis=1).sum()),
        "width_px": int(opaque.any(axis=0).sum()),
    }


def laplacian(im: Image.Image) -> float:
    """Mean absolute 4-neighbour Laplacian of luminance, in 0-255 levels, over the interior
    pixels above `EDGE_ALPHA`. NaN when there are none."""
    a = np.asarray(im.convert("RGBA")).astype(np.float64)
    lum = a[..., :3] @ LUMA
    lap = np.abs(4 * lum[1:-1, 1:-1] - lum[:-2, 1:-1] - lum[2:, 1:-1]
                 - lum[1:-1, :-2] - lum[1:-1, 2:])
    mask = a[1:-1, 1:-1, 3] > EDGE_ALPHA
    return float(lap[mask].mean()) if mask.any() else math.nan


def edge(path: Path, px_per_tile: float) -> dict[str, float]:
    """Edge contrast at the frame's own density and at game size, the shipped pixels per tile.

    The game-size frame is a Lanczos resample by shipped / rendered pixels per tile, so a
    render at any density and a 64 px/tile vanilla sprite are compared at the same 32."""
    shipped = float(style.fundamentals()["shipped_px_per_tile"])
    with Image.open(path) as source:
        im = source.convert("RGBA")
    factor = shipped / float(px_per_tile)
    size = (max(1, int(im.width * factor)), max(1, int(im.height * factor)))
    game = im if size == im.size else im.resize(size, Image.LANCZOS)
    return {"edge": laplacian(im), "edge_game": laplacian(game),
            "px_per_tile": float(px_per_tile), "game_px_per_tile": shipped}


CONTRAST_RUN_PX = 6
"""A run along an image row shorter than this, at `richness.PX_PER_TILE`, is a twig or a leaf's
edge, too narrow to show a lit and a shaded side."""


def lit_shade(rgba: np.ndarray, min_run: int = CONTRAST_RUN_PX) -> float | None:
    """The lit side's median luma over the shaded side's: in every run of pixels over alpha 127
    along an image row at least `min_run` px long, the west third against the east third. Forge's
    sun and the light in vanilla's sprites both come from the west. A form the light models, such
    as a lit and shaded trunk, reads well over 1; texture or flat colour with no lit side reads
    near 1 however wide its p5 to p95 spread. None when no run is that long."""
    a = np.asarray(rgba, dtype=np.float64)
    inside = a[..., 3] > 127
    luma = a[..., :3] @ LUMA
    lit, shade = [], []
    for y in np.flatnonzero(inside.any(axis=1)):
        steps = np.diff(np.concatenate(([0], inside[y].astype(np.int8), [0])))
        for start, stop in zip(np.flatnonzero(steps == 1), np.flatnonzero(steps == -1)):
            if stop - start < min_run:
                continue
            third = (stop - start) // 3
            lit.append(luma[y, start:start + third])
            shade.append(luma[y, stop - third:stop])
    if not lit:
        return None
    return float(np.median(np.concatenate(lit)) / max(float(np.median(np.concatenate(shade))), 1.0))


def rows(path: Path, px_per_tile: float) -> dict:
    """Every row a band can carry, of the frame at `path` rendered at `px_per_tile`: `measure`'s;
    `contrast` (`lit_shade`) and `richness`, the mean luma gradient inside the outline
    (`forge.richness.detail_gradient`), both read at `richness.PX_PER_TILE`; and `edge`, the
    Laplacian at game size (`edge`), with `edge_frame` at the frame's own density."""
    with Image.open(path) as source:
        normal = richness.normalised(source, px_per_tile)
    gradient = richness.detail_gradient(normal)
    e = edge(path, px_per_tile)
    return {**measure(path), "contrast": lit_shade(normal),
            "richness": None if gradient is None else gradient["grad_mean"],
            "edge": e["edge_game"], "edge_frame": e["edge"],
            "px_per_tile": e["px_per_tile"], "game_px_per_tile": e["game_px_per_tile"]}


def hue(rgb: np.ndarray) -> np.ndarray:
    """HSV hue in degrees, 0 to 360, along the last axis of `rgb`; 0 where it has no chroma."""
    mx, mn = rgb.max(axis=-1), rgb.min(axis=-1)
    chroma = np.maximum(mx - mn, 1e-9)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    sector = np.where(mx == r, ((g - b) / chroma) % 6,
                      np.where(mx == g, (b - r) / chroma + 2, (r - g) / chroma + 4))
    return np.where(mx > mn, sector * 60.0, 0.0)


def palette_hues(consumer: str) -> np.ndarray | None:
    """The hue of each colour in consumer `consumer`'s palette, encoded as the 8-bit sRGB a frame
    holds, that is saturated over `OFF_PALETTE_SATURATION`: a greyer colour has no hue to match.
    None for a profile with no palette."""
    colours = [entry["linear_rgb"] for entry in
               style.entries(style.consumer(consumer).get("palette", {})).values()]
    if not colours:
        return None
    rgb = srgb(np.asarray(colours, dtype=np.float64))
    mx = rgb.max(axis=1)
    saturation = (mx - rgb.min(axis=1)) / np.maximum(mx, 1e-9)
    return hue(rgb[saturation > OFF_PALETTE_SATURATION])


def largest_region(mask: np.ndarray) -> np.ndarray | None:
    """The largest 8-connected region of `mask`, as a mask, or None when `mask` is empty. Runs
    along each row are joined to the runs they touch in the row above (union-find)."""
    runs: list[tuple[int, int, int]] = []
    parent: list[int] = []

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    above: list[int] = []
    for y in range(mask.shape[0]):
        steps = np.diff(np.concatenate(([0], mask[y].astype(np.int8), [0])))
        here = []
        for start, stop in zip(np.flatnonzero(steps == 1), np.flatnonzero(steps == -1)):
            index = len(runs)
            runs.append((y, int(start), int(stop)))
            parent.append(index)
            for other in above:
                _, first, end = runs[other]
                if first <= stop and start <= end:
                    parent[root(other)] = root(index)
            here.append(index)
        above = here
    if not runs:
        return None
    sizes: dict[int, int] = {}
    for index, (_, start, stop) in enumerate(runs):
        key = root(index)
        sizes[key] = sizes.get(key, 0) + stop - start
    biggest = max(sizes, key=lambda key: (sizes[key], -key))
    region = np.zeros(mask.shape, dtype=bool)
    for index, (y, start, stop) in enumerate(runs):
        if root(index) == biggest:
            region[y, start:stop] = True
    return region


def off_palette(path: Path, hues: np.ndarray) -> dict:
    """The lit pixels (luma over 12, as `measure`) over `OFF_PALETTE_SATURATION`, the share of
    them whose hue lies over `OFF_PALETTE_DEG` from every one of `hues`, and the largest
    8-connected region of those: its pixel count, its x and y extents in frame pixels and its
    mean hue. `region` is None when no pixel is off palette."""
    with Image.open(path) as source:
        a = np.asarray(source.convert("RGBA"), dtype=np.float64)
    rgb = a[..., :3]
    mx = rgb.max(axis=2)
    saturation = np.where(mx > 0, (mx - rgb.min(axis=2)) / np.maximum(mx, 1e-9), 0.0)
    judged = (a[..., 3] > 8) & (rgb @ LUMA > 12) & (saturation > OFF_PALETTE_SATURATION)
    angle = hue(rgb)
    off = np.zeros(judged.shape, dtype=bool)
    if hues.size:
        gap = np.abs((angle[judged][:, None] - hues[None, :] + 180.0) % 360.0 - 180.0)
        off[judged] = gap.min(axis=1) > OFF_PALETTE_DEG
    else:
        off = judged
    count = int(judged.sum())
    result = {"pixels": count, "share": float(off.sum() / count) if count else None,
              "region": None}
    region = largest_region(off)
    if region is not None:
        ys, xs = np.nonzero(region)
        turn = np.radians(angle[region])
        mean = math.degrees(math.atan2(np.sin(turn).mean(), np.cos(turn).mean())) % 360.0
        result["region"] = {"pixels": int(region.sum()), "x": (int(xs.min()), int(xs.max())),
                            "y": (int(ys.min()), int(ys.max())), "hue": mean}
    return result


def _off_palette_rows(path: Path, consumer: str) -> None:
    """Print `off_palette` for consumer `consumer`'s palette, labelled advisory; nothing for a
    profile with no palette. It never changes the verdict."""
    hues = palette_hues(consumer)
    if hues is None:
        return
    m = off_palette(path, hues)
    rule = (f"of {m['pixels']:,} lit px over saturation {OFF_PALETTE_SATURATION:g}, "
            f"hue over {OFF_PALETTE_DEG:g} deg from the palette")
    if m["share"] is None:
        print(f"  {'off_palette':13s} {'--':>9s}  no lit px over saturation "
              f"{OFF_PALETTE_SATURATION:g}; reported ({gates.ADVISORY})")
        return
    print(f"  {'off_palette':13s} {m['share']:9.{HOT_PLACES}f}  {rule}; "
          f"reported ({gates.ADVISORY})")
    region = m["region"]
    if region:
        print(f"  {'':13s} {'':9s}  largest region {region['pixels']:,} px at "
              f"x {region['x'][0]}-{region['x'][1]}, y {region['y'][0]}-{region['y'][1]}, "
              f"hue {region['hue']:.0f} deg")


def _fmt_bound(value: float | None, low: bool, places: int = 2) -> str:
    if value is None:
        return "    -inf" if low else "    +inf"
    return f"{value:8.{places}f}"


def _in_band(value: float, bounds) -> bool:
    lo, hi = bounds
    return (lo is None or value >= lo) and (hi is None or value <= hi)


def _verdict(good: bool, advisory: bool) -> str:
    """A row's verdict word; an advisory row says so, so a reader does not take a miss for a
    failed check."""
    word = "ok" if good else "MISS"
    return f"{word} ({gates.ADVISORY})" if advisory else word


ROW_FORMAT = {"saturation": "9.3f", "contrast": "9.2f"}
"""How an advisory row's value prints; the others print at one decimal."""


def _advisory_row(label: str, key: str, value: float | None, bounds, width: int = 13) -> str:
    """One advisory row: its value, its band and its verdict, or `--` where the frame gave the
    row nothing to read (`rows`)."""
    target = f"{_fmt_bound(bounds[0], True)} -{_fmt_bound(bounds[1], False)}"
    if value is None or math.isnan(value):
        return f"  {label:{width}s} {'--':>9s}  {target}  not read"
    return (f"  {label:{width}s} {format(value, ROW_FORMAT.get(key, '9.1f'))}  {target}  "
            f"{_verdict(_in_band(value, bounds), True)}")


def _part_rows(path: Path, parts: dict, px_per_tile: float) -> None:
    """Print each band part's rows, read on the frame of the part's `pass` beside `path`
    (`FRAME_FOLDERS`), or why the part was not measured. Every part row is advisory."""
    for name, part in style.entries(parts).items():
        frame = (path.parent.parent / part["pass"] / path.name
                 if path.parent.name in FRAME_FOLDERS else None)
        if frame is None or not frame.is_file():
            print(f"  {name}: not measured, no {part['pass']} frame beside this frame")
            continue
        with Image.open(frame) as image:
            seen = bool((np.asarray(image.convert("RGBA"))[..., 3] > 8).any())
        if not seen:
            print(f"  {name}: not measured, {part['pass']}/{frame.name} has no opaque pixels")
            continue
        m = rows(frame, px_per_tile)
        print(f"  {name}: {part['pass']}/{frame.name}")
        for key in PART_ROWS:
            if part.get(key):
                print(_advisory_row(f"{name} {key}", key, m[key], part[key], width=17))


def rendered_px_per_tile(path: Path) -> float | None:
    """The density the frame was actually rendered at, from its own wiring.

    A build declares its `Projection.ppt`; the render stage writes the derived
    `scale` into `out/<id>/wiring.lua` beside the frames. `scale` is
    TILE_PX / ppt, so ppt = TILE_PX / scale. None when no wiring sits beside
    the frame, and the caller falls back to the profile's shared constant --
    which is 2x wrong for a build that declares 128 rather than the standard 64.

    A `directions` build nests one level deeper --
    `out/<id>/<direction>/base/0000.png` instead of `out/<id>/base/0000.png`
    -- so the search climbs a third level too; every direction's sheet shares
    one `scale`, so whichever `wiring.lua` is found first is correct for all.
    """
    import re
    for folder in (path.parent, path.parent.parent, path.parent.parent.parent):
        wiring = folder / "wiring.lua"
        if wiring.exists():
            m = re.search(r"scale\s*=\s*([0-9.]+)", wiring.read_text(encoding="utf-8"))
            if m and float(m.group(1)) > 0:
                return 32.0 / float(m.group(1))
    return None


def overhang_rows(opaque: np.ndarray, north: float, width_px: float, ppt: float) -> float:
    """Mean height of the art above the footprint's north edge, in tile rows: the opaque area
    above frame row `north` over the footprint's width `width_px`. An area, not a peak, so one
    tall stack over a low building reads as the small overhang it is."""
    whole = max(0, min(int(math.floor(north)), opaque.shape[0]))
    area = float(opaque[:whole].sum())
    if whole < opaque.shape[0] and north > whole:
        area += (north - whole) * float(opaque[whole].sum())
    return area / width_px / ppt


SPAN_CLEARANCE = 0.125
"""Tiles above the north edge before a row counts toward `overhang_span`: the eave of a wall
built on the edge, and the edge's own antialiasing, are not an overhang."""


def overhang_span(opaque: np.ndarray, north: float, width_px: float, ppt: float,
                  clearance: float = SPAN_CLEARANCE) -> float:
    """The widest opaque row more than `clearance` tiles above the footprint's north edge, over
    the footprint's width. A mesh as wide as the building that rises past the edge reads near
    1.0; a narrow pennant, mast or tree crown reads near its own share of the width."""
    cut = min(int(math.floor(north - clearance * ppt)), opaque.shape[0])
    if cut <= 0:
        return 0.0
    return float(opaque[:cut].sum(axis=1).max()) / width_px


def footprint_placement(path: Path) -> dict | None:
    """Where a measured frame's footprint lies, from the wiring.lua the render wrote beside it.

    The header names the spec's footprint, turned for a direction's frame
    (`<direction>/base/0000.png`, or `<direction>/resting/0000.png`); the body layer drawn from
    a frame of this size gives the scale and shift. A direction's layers are those in its own
    `<direction> = { ... }` table, whose files another direction can own (`view_pictures`); wiring
    with no such table is matched on file name. The footprint's centre sits `shift` from the
    frame's centre and its north edge half the footprint's depth above that, on the game's square
    tile grid. None when no wiring places this frame.
    """
    import re
    from forge.contract import DIRECTION_YAW, TILE_PX, yaw_for
    from forge.views import effective_footprint

    with Image.open(path) as frame:
        width, height = frame.size
    direction = path.parent.parent.name if path.parent.name in FRAME_FOLDERS else None
    direction = direction if direction in DIRECTION_YAW else None
    for folder in (path.parent, path.parent.parent, path.parent.parent.parent):
        wiring = folder / "wiring.lua"
        if wiring.exists():
            break
    else:
        return None
    text = wiring.read_text(encoding="utf-8")
    header = re.search(r"^--\s+(\d+)x(\d+) tiles", text, re.M)
    if not header:
        return None
    spec_tiles = (int(header.group(1)), int(header.group(2)))
    tiles = effective_footprint(spec_tiles, yaw_for(direction)) if direction else spec_tiles
    own = "".join(m.group(2) for m in re.finditer(
        rf"^([ \t]*){direction}\s*=\s*\{{[ \t]*\n(.*?)^\1\}}", text, re.M | re.S)) if direction else ""
    for block in re.findall(r"\{\s*filename\s*=.*?\n\s*\},", own or text, re.S):
        name = re.search(r'filename\s*=\s*"[^"]*/([^/"]+)"', block).group(1)
        size = re.search(r"width\s*=\s*(\d+),\s*height\s*=\s*(\d+)", block)
        scale = re.search(r"scale\s*=\s*([0-9.]+)", block)
        shift = re.search(r"by_pixel\(\s*([-0-9.]+),\s*([-0-9.]+)\)", block)
        if ("draw_as_shadow" in block or not name.startswith("animation")
                # a split pass draws its full frame as `<stem>-static.png` (forge.sheet)
                or (direction and not own and not re.search(rf"-{direction}(?:-static)?\.png$", name))
                or not (size and scale and shift)
                or (int(size.group(1)), int(size.group(2))) != (width, height)):
            continue
        ppt = TILE_PX / float(scale.group(1))
        centre = height / 2 - float(shift.group(2)) / TILE_PX * ppt
        return {"spec_tiles": spec_tiles, "tiles": tiles, "ppt": ppt,
                "north": centre - tiles[1] / 2 * ppt, "wiring": wiring}
    return None


def _height_owner(path: Path, build: str | None) -> tuple[str, Path] | None:
    # A fixed base frame belongs to its immediate render folder. Looking
    # through every ancestor can borrow another asset's criterion from a
    # workspace or temporary directory enclosing an unrelated render.
    if build is None:
        folder = path.parent.parent if path.parent.name in FRAME_FOLDERS else path.parent
        build = folder.name.replace("-", "_")
        if not build.isidentifier():
            return None
    criterion = gates.declared_height_criterion(build)
    return (build, criterion) if criterion is not None else None


def _positive(value, name: str) -> float:
    try:
        number = float(value) if not isinstance(value, bool) and isinstance(value, (int, float)) else math.nan
    except OverflowError:
        number = math.inf
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"height criterion: {name} must be finite and positive")
    return number


def height_criterion(path: Path, *, build: str | None, consumer: str,
                     asset_class: str, tiles: int | None, ppt: float | None,
                     declared_path: Path | None = None) -> tuple[Path, dict] | None:
    """Validate the asset height constraint without changing its tonal band."""
    owner = _height_owner(path, build)
    if owner is None:
        if declared_path is not None:
            raise ValueError("height criterion is not declared by this build's review.json")
        return None
    build, criterion_path = owner
    if declared_path is not None and declared_path.resolve() != criterion_path:
        raise ValueError("height criterion does not match the build's declared criterion")
    data = json.loads(criterion_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != "forge-asset-height-criterion-v1":
        raise ValueError(f"{criterion_path}: invalid height criterion schema")
    expected = {"build": build, "asset_id": build.replace("_", "-"),
                "consumer": consumer, "asset_class": asset_class,
                "metric": "occupied_alpha_rows_over_footprint"}
    if style.consumer_of_build(build) != consumer:
        raise ValueError("height criterion consumer does not own this build")
    for key, value in expected.items():
        if data.get(key) != value:
            raise ValueError(f"{criterion_path}: height criterion {key} does not match {value!r}")
    try:
        projection, baseline, tolerance = data["projection"], data["baseline"], data["tolerance"]
        footprint = _positive(projection["footprint_tiles"], "footprint_tiles")
        density = _positive(projection["pixels_per_tile"], "pixels_per_tile")
        tilt = _positive(projection["tilt_degrees"], "tilt_degrees")
        if projection["camera"] != "orthographic" or projection["view"] != "fixed" or tilt >= 90:
            raise ValueError("height criterion requires its declared fixed orthographic camera")
        if tiles != footprint:
            raise ValueError("height criterion footprint does not match the measured frame")
        actual_density = rendered_px_per_tile(path)
        if actual_density is None or not math.isclose(actual_density, density, rel_tol=0, abs_tol=1e-9):
            raise ValueError("height criterion density does not match the frame's wiring.lua")
        if ppt is not None and _positive(ppt, "--ppt") != density:
            raise ValueError("height criterion density does not match --ppt")
        rows = _positive(baseline["occupied_alpha_rows"], "occupied_alpha_rows")
        each_edge = _positive(tolerance["rows_each_edge"], "rows_each_edge")
        if not rows.is_integer() or not each_edge.is_integer() or baseline["alpha_threshold"] != 8:
            raise ValueError("height criterion requires integer raster rows and alpha > 8")
        ratio = _positive(baseline["height_over_footprint"], "baseline height_over_footprint")
        bounds = data["height_over_footprint"]
        if not isinstance(bounds, list) or len(bounds) != 2:
            raise ValueError("height criterion requires two finite ordered bounds")
        lo, hi = (_positive(v, "height_over_footprint bound") for v in bounds)
        denominator = footprint * density
        expected_bounds = ((rows - 2 * each_edge) / denominator, (rows + 2 * each_edge) / denominator)
        if lo >= hi or not all(math.isclose(v, e, rel_tol=0, abs_tol=1e-12)
                               for v, e in zip((lo, hi, ratio), (*expected_bounds, rows / denominator))):
            raise ValueError("height criterion bounds must preserve the baseline within its raster-edge tolerance")
        for key in ("source", "frame"):
            if not isinstance(baseline[key], str) or not baseline[key]:
                raise ValueError(f"height criterion requires baseline {key}")
            sha = baseline[f"{key}_sha256"]
            if not isinstance(sha, str) or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha.lower()):
                raise ValueError(f"height criterion requires baseline {key}_sha256")
        for key in ("authorization", "rationale"):
            if not isinstance(data["approval"][key], str) or not data["approval"][key]:
                raise ValueError(f"height criterion requires approval {key}")
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{criterion_path}: incomplete or malformed height criterion: {exc}") from None
    return criterion_path, data


def report(path: Path, tiles: int | None = None, *, consumer: str,
           asset_class: str = "building", ppt: float | None = None,
           build: str | None = None, declared_height_path: Path | None = None) -> bool:
    """Measure and print against the owner's band. True if every judged check passed; the
    advisory rows (`ADVISORY_ROWS` and the band's height_over_footprint) print without a verdict.

    A `None` bound is an open end, not a missing number -- a belt
    band's p95 is a CEILING, and printing it as a two-sided range would invent a
    floor nobody measured.

    The band's `EXTRA_ROWS`, its `parts` (`_part_rows`) and the profile's `off_palette` print
    advisory beside them.
    """
    px_per_tile = (ppt or rendered_px_per_tile(path)
                   or style.fundamentals()["render_px_per_tile"])
    m = rows(path, px_per_tile)
    bands = style.band(consumer, asset_class)
    profile = style.consumer(consumer)
    criterion = height_criterion(path, build=build, consumer=consumer,
                                 asset_class=asset_class, tiles=tiles, ppt=ppt,
                                 declared_path=declared_height_path)
    print(f"{path}")
    print(f"  {profile['display_name']} / {asset_class}   "
          f"(<content>/{consumer}/style.json v{profile['version']}, "
          f"{style.profile_hash(consumer)})")
    print(f"  {m['pixels']:,} opaque px, content {m['width_px']} x "
          f"{m['height_px']} px")
    if criterion:
        criterion_path, data = criterion
        baseline = data["baseline"]
        print(f"  height criterion: {criterion_path} "
              f"(sha256 {hashlib.sha256(criterion_path.read_bytes()).hexdigest()})")
        print(f"  preserved-scale baseline: {baseline['occupied_alpha_rows']} rows, "
              f"ratio {baseline['height_over_footprint']:.6f}; "
              f"{data['projection']['pixels_per_tile']} px/tile, "
              f"{data['projection']['footprint_tiles']} tiles, "
              f"{data['projection']['tilt_degrees']} degree fixed orthographic camera")
        print(f"  baseline source: {baseline['source']} (sha256 {baseline['source_sha256']})")
    ok = True
    print(f"  {ADVISORY_NOTE}")
    print(f"  {'':13s} {'measured':>9s}  {'target':>19s}")
    for key in BAND_ROWS:
        v = m[key]
        # The share prints at the precision of its bound, so a share just over a whole-percent
        # ceiling does not round onto it and read as a pass.
        places = HOT_PLACES if key == "hot_saturated" else 2
        fmt = (f"{v:9.{HOT_PLACES}f}" if key == "hot_saturated"
               else f"{v:9.3f}" if key == "saturation" else f"{v:9.1f}")
        if key == "hot_saturated" and bands.get(key) is None:
            # Only a band sampled with this metric carries the ceiling; the others are not judged on it.
            print(f"  {key:13s} {fmt}  reported, no band for this class")
            continue
        bounds = bands[key]
        good = _in_band(v, bounds)
        advisory = key in ADVISORY_ROWS
        ok &= good or advisory
        print(f"  {key:13s} {fmt}  {_fmt_bound(bounds[0], True, places)} -"
              f"{_fmt_bound(bounds[1], False, places)}  {_verdict(good, advisory)}")
    for key in EXTRA_ROWS:
        if bands.get(key):
            print(_advisory_row(key, key, m[key], bands[key]))
    if not bands.get("edge"):
        print(f"  {'edge':13s} {m['edge_frame']:9.1f}  at {m['px_per_tile']:g} px/tile; "
              f"{m['edge']:.1f} at {m['game_px_per_tile']:g} px/tile, game size; reported, no band")
    _off_palette_rows(path, consumer)
    if bands.get("parts"):
        _part_rows(path, bands["parts"], px_per_tile)
    ratio_band = criterion[1]["height_over_footprint"] if criterion else bands.get("height_over_footprint")
    ceilings = {} if criterion else {key: bands[key] for key in ("overhang_tile_rows", "overhang_span")
                                       if bands.get(key)}
    if tiles and ceilings:
        place = footprint_placement(path)
        if place is None:
            ok = False
            print(f"  {'overhang':13s} {'--':>9s}  cannot place the footprint: no wiring.lua layer "
                  f"beside the frame draws a {Image.open(path).size} frame  MISS")
        else:
            if place["spec_tiles"][0] != tiles:
                raise ValueError(f"footprint {tiles} does not match {place['wiring']}'s "
                                 f"{place['spec_tiles'][0]}x{place['spec_tiles'][1]} tiles")
            opaque = np.asarray(Image.open(path).convert("RGBA"))[..., 3] > 8
            args = (opaque, place["north"], place["tiles"][0] * place["ppt"], place["ppt"])
            for key, label, measure_fn in (("overhang_tile_rows", "overhang rows", overhang_rows),
                                           ("overhang_span", "overhang span", overhang_span)):
                if key not in ceilings:
                    continue
                value = measure_fn(*args)
                # The ceiling is exclusive: art under it needs no review.
                good = value < ceilings[key][1]
                ok &= good
                print(f"  {label:13s} {value:9.3f}  {'under ' + format(ceilings[key][1], '.2f'):>19s}  "
                      f"{'ok' if good else 'MISS'}")
    if tiles and ratio_band:
        ratio = m["height_px"] / (tiles * float(px_per_tile))
        good = _in_band(ratio, ratio_band)
        # The consumer band's height row is advisory; a declared, approved criterion judges.
        ok &= good or not criterion
        if criterion:
            print(f"  {'height/foot':13s} {ratio:9.6f}  "
                  f"{ratio_band[0]:8.6f} - {ratio_band[1]:8.6f}  {'ok' if good else 'MISS'}")
        else:
            print(f"  {'height/foot':13s} {ratio:9.3f}  "
                  f"{_fmt_bound(ratio_band[0], True)} -"
                  f"{_fmt_bound(ratio_band[1], False)}  {_verdict(good, True)}")
    elif tiles and not ceilings:
        note = bands.get("height_over_footprint_note", "not measured")
        print(f"  {'height/foot':13s} {'--':>9s}  not checked: {note}")
    return ok


def _consumer_from(arg: str, path: Path) -> str:
    """Which consumer profile to judge against, from the build id.

    Tries the argument, then each path component, so both a build id and a
    rendered path resolve. Output folders use hyphens (`out/my-belt/`)
    where build ids use underscores, so both spellings are tried.
    """
    candidates = [arg, arg.replace("-", "_")]
    for part in path.parts:
        candidates += [part, part.replace("-", "_")]
    not_art = None
    for candidate in candidates:
        try:
            return style.consumer_of_build(candidate)
        except style.NotAnAsset as exc:
            # Keep it, but keep looking: `out/calib-tank/...` is not art, while
            # a path that merely passes through such a directory might be.
            not_art = not_art or exc
        except KeyError:
            continue
    if not_art is not None:
        raise SystemExit(
            f"{not_art.args[0]}\nThere is no band to measure it against, and "
            f"giving it one so this command stops complaining would be measuring "
            f"something that was never meant to pass.")
    raise SystemExit(
        f"cannot tell which consumer {arg!r} belongs to, so there is no band to "
        f"measure against. Pass --consumer explicitly, or add the build to its "
        f"consumer's `extra_builds` in <content>/<project>/style.json. Guessing one is "
        f"how a belt gets judged against another project's building targets.")


def main() -> None:
    ap = argparse.ArgumentParser(prog="tone", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="path to a rendered PNG, or a build id")
    ap.add_argument("tiles", nargs="?", type=int, default=None,
                    help="footprint IN TILES -- pass the wrong one and only "
                         "height/foot is wrong, silently and by that factor")
    ap.add_argument("--consumer", default=None,
                    help="override the profile (default: from the build id)")
    ap.add_argument("--build", default=None,
                    help="build authority for an asset-specific height criterion")
    ap.add_argument("--height-criterion", type=Path, default=None,
                    help="the exact height criterion declared by this build's review.json")
    # NO `choices=` here. `forge.style` owns which classes exist and its
    # `band()` already raises naming the ones a consumer actually has -- a list
    # restated here goes stale in the direction that hurts, refusing a class
    # the data defines. It already had: this argument offered `structure`,
    # which no profile carried, while refusing `vessel`, which one
    # did.
    ap.add_argument("--ppt", type=float, default=None,
                    help="rendered pixels per tile; default reads the scale "
                         "from the wiring.lua beside the frame, else the "
                         "profile's render_px_per_tile")
    ap.add_argument("--class", dest="asset_class", default="building",
                    metavar="CLASS",
                    help="asset class the band is read from; forge.style names "
                         "the ones each consumer defines")
    args = ap.parse_args()

    path = Path(args.target)
    if not path.exists():
        for cand in ("preview.png", "base/0000.png"):
            candidate = paths.out_dir() / args.target / cand
            if candidate.exists():
                path = candidate
                break
        else:
            raise SystemExit(f"no render found for {args.target!r}")

    consumer = args.consumer or _consumer_from(args.target, path)
    try:
        ok = report(path, args.tiles, consumer=consumer,
                    asset_class=args.asset_class, ppt=args.ppt, build=args.build,
                    declared_height_path=args.height_criterion)
    except (KeyError, ValueError, OSError) as exc:
        # Invalid style or asset criterion data is a failed CLI check.
        raise SystemExit(str(exc).strip('"')) from None

    reference = style.vanilla_reference(consumer, args.asset_class)
    if reference:
        print("\n  vanilla, for reference (what the band was sampled from)")
        for row in reference:
            hot = row.get("hot_saturated")
            label = f"{row['entity']} {row['part']}" if "part" in row else row["entity"]
            print(f"    {label:22s} {row['median']:5.1f} "
                  f"{row['p5']:5.1f} {row['p95']:6.1f} {row['saturation']:7.3f} "
                  f"{'--' if hot is None else f'{hot:.4f}':>7s}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

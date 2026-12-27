"""Re-sample a project's tone bands and tree-shape limits from vanilla sprites.

    python scripts/vanilla_band.py
    python scripts/vanilla_band.py [--data <Factorio data dir>] [--class building|item|wall|flora|tree]

Frame 0 of each crafting machine's main body sprite, measured with
`tone.measure`, the same method `tone.py` applies to a rendered build. The
band is the envelope of the rows rounded outward to 5 luma and 0.05
saturation, and the `hot_saturated` ceiling is the largest row rounded up to
the next whole percent, so the band is never re-fitted to the asset being
worked on. Machines whose body is split over several layers, such as the
centrifuge, are left out: one layer of them is not the machine.

Each row also carries `overhang_tile_rows`, the measure `tone.py` caps a
build's height with: the art above the footprint's north edge by area, placed
from the machine's tiles and its prototype's shift.

`--class item` measures the 64 px mip of each icon in `ITEMS` the same way, the mip an item
strip (`forge.item`) carries at x 0, so a modelled item's icon is judged at the size it ships.

`--class wall` reads the first straight and single wall frames. `--class flora` measures the
trunk and full crown together on variation a of each tree type, without the ground shadow.

`--class tree` measures every standing vanilla tree variation with `forge.tree_shape.layers`, the
measure of the `tree-shape` gate, and prints each measure's 10th percentile, median and 90th
percentile and the limit they give. Copy them into `VANILLA` and `CHECKS` there when a game update
changes them.
"""
from __future__ import annotations

import argparse
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import paths, tree_shape  # noqa: E402
from forge.style import envelope  # noqa: E402,F401  the band rule; tests import it from here
from forge.style_scaffold import starter_band  # noqa: E402
from tone import measure, overhang_rows  # noqa: E402


# (entity, sprite under the data directory, frame width, frame height, footprint tiles, shift y in
# game px from the prototype's util.by_pixel). Every sprite is drawn at scale 0.5, 64 px per tile.
MACHINES = (
    ("stone-furnace", "base/graphics/entity/stone-furnace/stone-furnace.png", 151, 146, 2, 6),
    ("steel-furnace", "base/graphics/entity/steel-furnace/steel-furnace.png", 171, 174, 2, 2),
    ("electric-furnace", "base/graphics/entity/electric-furnace/electric-furnace.png", 239, 219, 3, 5.75),
    ("assembling-machine-1", "base/graphics/entity/assembling-machine-1/assembling-machine-1.png", 214, 226, 3, 2),
    ("assembling-machine-2", "base/graphics/entity/assembling-machine-2/assembling-machine-2.png", 214, 218, 3, 4),
    ("assembling-machine-3", "base/graphics/entity/assembling-machine-3/assembling-machine-3.png", 214, 237, 3,
     -0.75),
    ("oil-refinery", "base/graphics/entity/oil-refinery/oil-refinery.png", 386, 430, 5, -7.5),
    ("chemical-plant", "base/graphics/entity/chemical-plant/chemical-plant.png", 220, 292, 3, -9),
    ("foundry", "space-age/graphics/entity/foundry/foundry-main-1.png", 376, 398, 5, -6),
)
PPT = 64.0
GAME_PX = 32.0

ITEMS = (
    ("wooden-chest", "base/graphics/icons/wooden-chest.png"),
    ("iron-chest", "base/graphics/icons/iron-chest.png"),
    ("pipe", "base/graphics/icons/pipe.png"),
    ("barrel", "base/graphics/icons/fluid/barreling/empty-barrel.png"),
    ("iron-gear-wheel", "base/graphics/icons/iron-gear-wheel.png"),
    ("engine-unit", "base/graphics/icons/engine-unit.png"),
    ("burner-inserter", "base/graphics/icons/burner-inserter.png"),
    ("stone-furnace", "base/graphics/icons/stone-furnace.png"),
    ("repair-pack", "base/graphics/icons/repair-pack.png"),
    ("battery", "base/graphics/icons/battery.png"),
)
"""(item, icon under the data directory). Each is a 120x64 mip strip; the band reads its 64 px
mip. Solid modelled items. Left out, as split machines are from the building band: icons of
thin frames, such as the small electric pole, whose median is the background showing through,
and of lamps, whose lens is the light and not a material."""
ICON_PX = 64
WALLS = ("single", "vertical", "horizontal")


def _tone(frame: Image.Image, crop: Path) -> dict:
    frame.save(crop)
    row = measure(crop)
    return {key: round(row[key], places) for key, places in
            (("median", 1), ("p5", 1), ("p95", 1), ("saturation", 3), ("hot_saturated", 4))}


def wall_rows(data: Path) -> list[dict]:
    """The first 64 px column of each stone wall's base sheet holds one full variation."""
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for kind in WALLS:
            with Image.open(data / "base/graphics/entity/wall" / f"wall-{kind}.png") as sheet:
                frame = sheet.convert("RGBA").crop((0, 0, int(PPT), sheet.height))
            out.append({"entity": f"wall-{kind}", **_tone(frame, Path(tmp) / "wall.png")})
    return out


def rows(data: Path) -> list[dict]:
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for entity, sprite, w, h, tiles, shift_y in MACHINES:
            crop = Path(tmp) / f"{entity}.png"
            with Image.open(data / sprite) as sheet:
                frame = sheet.crop((0, 0, w, h))
            frame.save(crop)
            opaque = np.asarray(frame.convert("RGBA"))[..., 3] > 8
            north = h / 2 - shift_y / GAME_PX * PPT - tiles / 2 * PPT
            out.append({"entity": entity, **measure(crop),
                        "overhang_tile_rows": round(overhang_rows(opaque, north, tiles * PPT, PPT), 3)})
    return out


def item_rows(data: Path) -> list[dict]:
    """Each `ITEMS` icon's 64 px mip, measured with `tone.measure`."""
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for item, icon in ITEMS:
            with Image.open(data / icon) as strip:
                frame = strip.convert("RGBA").crop((0, 0, ICON_PX, ICON_PX))
            out.append({"item": item, **_tone(frame, Path(tmp) / "item.png")})
    return out


TREES = "base/prototypes/entity/trees.lua"
TREE_ART = "base/graphics/entity/tree"
_TREE_TYPE = re.compile(r"^  \{ -- tree-(\d+)$", re.M)
_TREE_VARIATION = re.compile(r"^    \{ -- (\w)$", re.M)
_TREE_LAYER = re.compile(r"(trunk|leaves|shadow) =\s*\{\s*width = (\d+),\s*height = (\d+),\s*"
                         r"shift = util\.by_pixel\(([^)]*)\),\s*scale = 0\.5\s*\}")
FALLEN = frozenset(f"{number}-{letter}" for number in ("01", "02", "04", "05", "07", "08")
                   for letter in "kl")
"""The variations drawn lying on the ground, seen on their sprites: the table does not mark them."""


def _blocks(text: str, opening: re.Pattern) -> list[tuple[str, str]]:
    """Each commented table `opening` starts, by its name, up to the next one."""
    starts = list(opening.finditer(text))
    ends = [match.start() for match in starts[1:]] + [len(text)]
    return [(match[1], text[match.end():end]) for match, end in zip(starts, ends)]


def _trees(data: Path):
    """Yield each standing tree's layer sizes and shifts in sprite pixels."""
    text = (data / TREES).read_text(encoding="utf-8")
    text = text[text.index("local tree_types"):text.index("\nfunction tree_01_reflection")]
    for number, kind in _blocks(text, _TREE_TYPE):
        for letter, body in _blocks(kind, _TREE_VARIATION):
            if f"{number}-{letter}" in FALLEN:
                continue
            layers = {}
            for name, w, h, shift in _TREE_LAYER.findall(body):
                x, y = (float(value) * PPT / GAME_PX for value in shift.split(","))
                layers[name] = (int(w), int(h), round(x - int(w) / 2), round(y - int(h) / 2))
            if set(layers) != {"trunk", "leaves", "shadow"}:
                raise ValueError(f"tree-{number}-{letter}: missing layer in {TREES}")
            yield number, letter, layers


def _tree_frame(data, number, letter, name, w, h):
    path = data / TREE_ART / number / f"tree-{number}-{letter}-{name}.png"
    with Image.open(path) as sheet:
        return sheet.convert("RGBA").crop((0, 0, w, h))


def flora_rows(data: Path) -> list[dict]:
    """Sample one full-leaf frame per kind with the two layers at their prototype shifts."""
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for number, letter, layers in _trees(data):
            if letter != "a":
                continue
            parts = {name: layers[name] for name in ("trunk", "leaves")}
            left = min(x for w, h, x, y in parts.values())
            top = min(y for w, h, x, y in parts.values())
            width = max(x + w for w, h, x, y in parts.values()) - left
            height = max(y + h for w, h, x, y in parts.values()) - top
            frame = Image.new("RGBA", (width, height))
            for name, (w, h, x, y) in parts.items():
                frame.alpha_composite(_tree_frame(data, number, letter, name, w, h), (x - left, y - top))
            out.append({"entity": f"tree-{number}-{letter}", **_tone(frame, Path(tmp) / "tree.png")})
    return out


def tree_rows(data: Path) -> list[dict]:
    """`tree_shape.layers` of each standing variation, of any height, in the base game's
    `tree_types` table, on its frame with every leaf. The table gives each layer's frame size; the
    sheets hold 64 px a tile. The coloured trees reuse these sprites, and the dead trees have no
    leaves."""
    out = []
    for number, letter, layers in _trees(data):
        alpha = {name: np.asarray(_tree_frame(data, number, letter, name, w, h).getchannel("A"))
                 for name, (w, h, x, y) in layers.items()}
        out.append({"entity": f"tree-{number}", "variation": letter,
                    **tree_shape.layers(alpha["trunk"], alpha["leaves"], alpha["shadow"], PPT)})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=None,
                    help="the Factorio data directory; default: the configured one (forge.paths)")
    samplers = {"item": item_rows, "wall": wall_rows, "flora": flora_rows}
    ap.add_argument("--class", dest="asset_class", choices=("building", *samplers, "tree"),
                    default="building")
    args = ap.parse_args()
    if args.asset_class in samplers:
        measured = samplers[args.asset_class](args.data or paths.factorio_data())
        for row in measured:
            label = row.get("item") or row["entity"]
            print(f"{label:22s} median {row['median']:5.1f}  p5 {row['p5']:5.1f}  "
                  f"p95 {row['p95']:6.1f}  saturation {row['saturation']:.3f}  "
                  f"hot_saturated {row['hot_saturated']:.4f}")
        band = starter_band(args.asset_class, measured)
        print("band  " + "  ".join(f"{k} {v}" for k, v in band.items()))
        return
    if args.asset_class == "tree":
        measured = tree_rows(args.data or paths.factorio_data())
        for row in measured:
            trunk = "too low" if row["trunk_tiles"] is None else f"{row['trunk_tiles']:.2f}"
            print(f"{row['entity']}-{row['variation']}  crown {row['crown_tiles']:.2f}  "
                  f"depth {row['depth']:.2f}  trunk {trunk}")
        for key, found in tree_shape.derive(measured).items():
            low, middle, high = found["range"]
            print(f"{key} over {len(measured)} trees: p10 {low:.2f}  median {middle:.2f}  "
                  f"p90 {high:.2f}  limit {found['limit']:.2f}")
        return
    measured = rows(args.data or paths.factorio_data())
    for row in measured:
        print(f"{row['entity']:22s} median {row['median']:5.1f}  p5 {row['p5']:5.1f}  "
              f"p95 {row['p95']:6.1f}  saturation {row['saturation']:.3f}  "
              f"hot_saturated {row['hot_saturated']:.4f}  overhang {row['overhang_tile_rows']:.3f}")
    print("band  " + "  ".join(f"{k} {v}" for k, v in envelope(measured).items()))


if __name__ == "__main__":
    main()

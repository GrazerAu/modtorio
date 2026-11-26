"""Re-sample a project's `building` or `item` band off vanilla.

    python scripts/vanilla_band.py
    python scripts/vanilla_band.py [--data <Factorio data dir>] [--class building|item]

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
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import paths  # noqa: E402
from forge.style import envelope  # noqa: E402,F401  the band rule; tests import it from here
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
            crop = Path(tmp) / f"{item}.png"
            with Image.open(data / icon) as strip:
                strip.convert("RGBA").crop((0, 0, ICON_PX, ICON_PX)).save(crop)
            row = measure(crop)
            out.append({"item": item, **{k: round(row[k], 4 if k == "hot_saturated" else 3
                                                    if k == "saturation" else 1)
                                         for k in ("median", "p5", "p95", "saturation",
                                                   "hot_saturated")}})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=Path, default=None,
                    help="the Factorio data directory; default: the configured one (forge.paths)")
    ap.add_argument("--class", dest="asset_class", choices=("building", "item"),
                    default="building")
    args = ap.parse_args()
    if args.asset_class == "item":
        measured = item_rows(args.data or paths.factorio_data())
        for row in measured:
            print(f"{row['item']:22s} median {row['median']:5.1f}  p5 {row['p5']:5.1f}  "
                  f"p95 {row['p95']:6.1f}  saturation {row['saturation']:.3f}  "
                  f"hot_saturated {row['hot_saturated']:.4f}")
        print("band  " + "  ".join(f"{k} {v}" for k, v in envelope(measured).items()))
        return
    measured = rows(args.data or paths.factorio_data())
    for row in measured:
        print(f"{row['entity']:22s} median {row['median']:5.1f}  p5 {row['p5']:5.1f}  "
              f"p95 {row['p95']:6.1f}  saturation {row['saturation']:.3f}  "
              f"hot_saturated {row['hot_saturated']:.4f}  overhang {row['overhang_tile_rows']:.3f}")
    print("band  " + "  ".join(f"{k} {v}" for k, v in envelope(measured).items()))


if __name__ == "__main__":
    main()

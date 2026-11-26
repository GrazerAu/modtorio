"""Row-by-row sprite map: a belt sheet against vanilla's transport belt.

The twenty rows of a `belt_animation_set` are positional -- nothing in the sheet
names them -- so the only way to verify a set is complete and in the right order
is to put frame 0 of every row beside the vanilla row that carries the same
index. A curve in the wrong quadrant or a start swapped with an end looks
entirely plausible on its own.

    python scripts/belt_vs_vanilla.py my_belt --out out/my-belt/vs_vanilla.png
"""
from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import entities, paths  # noqa: E402
from forge import belt as beltmod  # noqa: E402

VANILLA = "base/graphics/entity/transport-belt/transport-belt.png"

# What each row is FOR, so the map is readable without the reference open.
ROLE = {
    "east": "straight", "west": "straight", "north": "straight",
    "south": "straight",
}


def _role(d: str) -> str:
    if d in ROLE:
        return "straight"
    if "_to_" in d:
        return "curve"
    return "start" if d.startswith("starting") else "end"


def cell(sheet: Image.Image, row: int, frame: int, cols: int, rows: int) -> Image.Image:
    w, h = sheet.width // cols, sheet.height // rows
    return sheet.crop((frame * w, row * h, (frame + 1) * w, (row + 1) * h))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("build")
    ap.add_argument("--frame", type=int, default=0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--cell", type=int, default=128, help="px per cell in the map")
    args = ap.parse_args()

    mod = entities.load(args.build)
    bspec = mod.BELT
    g = beltmod.geometry(bspec)

    ours = Image.open(paths.out_dir(bspec.id) / f"{bspec.id}.png").convert("RGBA")
    van = Image.open(paths.factorio_data() / VANILLA).convert("RGBA")

    n = beltmod.DIRECTION_COUNT
    c = args.cell
    label_w = 190
    pad = 8
    W = label_w + (c + pad) * 2 + pad
    H = pad + n * (c + pad) + 34
    out = Image.new("RGBA", (W, H), (40, 46, 56, 255))
    d = ImageDraw.Draw(out)

    d.text((pad, 10), "row  direction / role", fill=(220, 220, 220, 255))
    d.text((label_w + pad, 10), "vanilla", fill=(220, 220, 220, 255))
    d.text((label_w + pad * 2 + c, 10), bspec.id, fill=(220, 220, 220, 255))

    for r, name in enumerate(beltmod.BELT_DIRECTIONS):
        y = 34 + r * (c + pad)
        band = (52, 60, 72, 255) if r % 2 else (44, 51, 62, 255)
        d.rectangle([0, y - pad // 2, W, y + c + pad // 2], fill=band)
        d.text((pad, y + c // 2 - 14), f"{r + 1:>2}  {name}", fill=(235, 235, 235, 255))
        d.text((pad, y + c // 2 + 2), f"     {_role(name)}", fill=(150, 165, 185, 255))

        v = cell(van, r, args.frame, 16, n).resize((c, c), Image.LANCZOS)
        o = cell(ours, r, args.frame, g.columns, g.rows).resize((c, c), Image.LANCZOS)
        out.alpha_composite(v, (label_w + pad, y))
        out.alpha_composite(o, (label_w + pad * 2 + c, y))

    dest = Path(args.out or (paths.out_dir(bspec.id) / "vs_vanilla.png"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.save(dest)
    print(f"{dest}  {out.width}x{out.height}  frame {args.frame}")


if __name__ == "__main__":
    main()

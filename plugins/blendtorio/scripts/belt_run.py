"""Composite a belt row into a multi-tile run, the way Factorio draws it.

    python scripts/belt_run.py my_belt east
    python scripts/belt_run.py my_belt east --tiles 5 --frame 0

`references/class-belts-structures.md` says to judge a repeat on the multi-tile run and never on
one tile, because a 0.5-tile flow period is only legible as a repeat once you can
see several of them. This is the tool that makes that possible before the sheet
is in game.

What it does is exactly what the engine does: draw the same frame once per tile,
each offset by one tile along the flow direction, and alpha-composite. Every belt
of one prototype is on the same frame on the same tick (`forge.belt`, phase
lock), so a run genuinely is one image stamped down a line -- and any mismatch at
the tile boundary shows here and nowhere else.

The offset is one tile, and it is the SAME number of pixels on both axes: the
engine's tile grid is square on screen, so a north-south run steps `ppt` px just
as an east-west run does. It stepped `ppt * cos 45` here until 2026-08-05, which
made this gate agree with a sheet that gapped by 29% in game -- see
`forge.belt.ground_stretch`.

Two panels: 1:1 source pixels, and the same run at shipped size (`scale`), which
is the only one that says whether the seam is visible to a player.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge import belt as beltmod  # noqa: E402
from forge.sheet import clip_belt_to_band  # noqa: E402


def compose(bspec, outdir: Path, direction: str, tiles: int, frame: int,
            with_shadow: bool = True) -> Image.Image:
    g = beltmod.geometry(bspec)
    ddir = outdir / bspec.id / "belt" / direction
    # Raw frames carry the seam-edge extension; clip to the tile band exactly
    # as pack_belt does, or this gate judges content that never ships.
    cell = Image.fromarray(clip_belt_to_band(
        np.array(Image.open(ddir / "base" / f"{frame:04d}.png").convert("RGBA")),
        bspec, direction), "RGBA")
    if with_shadow:
        sh = Image.open(ddir / "shadow" / "0000.png").convert("RGBA")
        # Shadow first, then the art over it -- the same order pack_belt uses.
        merged = Image.new("RGBA", cell.size, (0, 0, 0, 0))
        merged.alpha_composite(sh)
        merged.alpha_composite(cell)
        cell = merged

    # Flow direction on the camera plane, in tiles per tile of belt. Square:
    # the engine does not foreshorten placement.
    du, dv = {
        "east": (1.0, 0.0), "west": (-1.0, 0.0),
        "north": (0.0, -1.0), "south": (0.0, 1.0),
    }[direction]
    px = g.frame_px / bspec.frame_tiles          # source px per tile

    span_u = abs(du) * px * (tiles - 1)
    span_v = abs(dv) * px * (tiles - 1)
    board = Image.new("RGBA",
                      (int(g.frame_px + span_u), int(g.frame_px + span_v)),
                      (0, 0, 0, 0))
    for i in range(tiles):
        # Draw far-to-near so nearer tiles overlap farther ones, as the engine's
        # render order does.
        k = (tiles - 1 - i) if dv < 0 else i
        x = (k - (tiles - 1) / 2) * du * px + span_u / 2
        y = (k - (tiles - 1) / 2) * dv * px + span_v / 2
        board.alpha_composite(_at_subpixel(cell, board.size, x, y))
    return board


def _at_subpixel(cell: Image.Image, size, x: float, y: float) -> Image.Image:
    """Place `cell` at a fractional offset, filtered rather than rounded.

    Kept even though the square step is now a whole number of pixels: a
    fractional `--tiles` origin, an odd frame size or a later change to `ppt`
    all reintroduce a fractional offset, and rounding one puts up to half a
    pixel of mismatch at every tile boundary. Half a pixel of mismatch draws a
    visible line -- the first cut of this gate reported a seam across the water
    on every north run when there was none in the sheet.

    Factorio places sprites at sub-pixel positions and lets the GPU filter them,
    so bilinear here is what the player actually sees.
    """
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    layer.paste(cell, (0, 0))
    # AFFINE's matrix maps output coords back to input, hence the negated shift.
    return layer.transform(size, Image.AFFINE, (1, 0, -x, 0, 1, -y),
                           resample=Image.BILINEAR)


def main() -> int:
    p = argparse.ArgumentParser(prog="belt_run")
    p.add_argument("build")
    p.add_argument("direction", nargs="?", default="east")
    p.add_argument("--tiles", type=int, default=5)
    p.add_argument("--frame", type=int, default=0)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    mod = entities.load(a.build)
    bspec = mod.BELT
    g = beltmod.geometry(bspec)
    outdir = paths.out_dir()

    run = compose(bspec, outdir, a.direction, a.tiles, a.frame)
    small = run.resize((max(1, int(run.width * g.scale)),
                        max(1, int(run.height * g.scale))), Image.LANCZOS)
    # Nearest-upscale the shipped version so both panels are the same size and a
    # seam can be compared like for like. Reviewing only the 1:1 panel is how
    # invisible detail gets polished while the read that ships goes unchecked.
    small = small.resize(run.size, Image.NEAREST)

    bg = (46, 54, 64, 255)
    board = Image.new("RGBA", (run.width * 2 + 48, run.height + 32), bg)
    board.alpha_composite(run, (16, 16))
    board.alpha_composite(small, (run.width + 32, 16))

    path = Path(a.out) if a.out else (
        outdir / bspec.id / f"run_{a.direction}_f{a.frame:02d}.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    board.convert("RGB").save(path)
    print(f"[belt_run] {a.tiles} tiles of {a.direction}, frame {a.frame}: "
          f"1:1 | shipped (scale {g.scale}) -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

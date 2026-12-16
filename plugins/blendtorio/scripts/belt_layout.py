"""Lay shipped belt cells out on the tile grid, the way the engine draws them.

    python scripts/belt_layout.py my_belt L
    python scripts/belt_layout.py my_belt --all --frame 0

`scripts/belt_run.py` composites one row down a straight run. That catches a
seam between two copies of the *same* cell and nothing else. The thing a curve
or an end can get wrong is the handoff to a **different** row, which only shows
when the rows are laid out together -- a curve that closes its own seam but not
the straight's looks perfect in isolation, which is the failure the design brief
calls load-bearing.

Placement is the engine's tile grid, which is SQUARE on screen: one tile east is
`ppt` source pixels right and one tile north is `ppt` pixels **up**, the same
number. It used `ppt * cos(tilt)` up until 2026-08-05, which is why every layout
this gate ever drew agreed with a sheet that left 0.4 tiles of bare ground
between tiles of a north-south run in game -- see `forge.belt.ground_stretch`.

Cells are drawn far-to-near (north first) so nearer tiles overlap farther ones,
as the engine's render order does, and at sub-pixel offsets so a later change to
`ppt` or the frame size cannot quietly reintroduce a rounded placement.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge import belt as beltmod  # noqa: E402

# (direction, tile x east, tile y north). Each layout is a run that actually
# joins up, so every internal boundary is a real handoff.
#
# **Getting the corner row right is the easy thing to get wrong here**, and a
# wrong one looks like broken art rather than a broken layout. A row is named
# for the edges it connects: if flow arrives from the tile to the WEST, it
# enters through this tile's west edge, so a turn to the north is
# `west_to_north` -- not `east_to_north`, which is the corner one tile further
# on taking flow the other way. The first cut of this file had exactly that
# wrong and produced a page of floating, disconnected canal.
#
# The two rings are the real test: a closed loop has no free ends, uses four
# curves each, and between them they cover all eight.
LAYOUTS: dict[str, list[tuple[str, int, int]]] = {
    # Clockwise: east along the top, south down the right, west along the
    # bottom, north up the left.
    "ring_cw": [
        ("south_to_east", -1, 1), ("east", 0, 1), ("west_to_south", 1, 1),
        ("south", 1, 0), ("north_to_west", 1, -1), ("west", 0, -1),
        ("east_to_north", -1, -1), ("north", -1, 0),
    ],
    # Anticlockwise, which uses the other four curves.
    "ring_ccw": [
        ("east_to_south", -1, 1), ("west", 0, 1), ("south_to_west", 1, 1),
        ("north", 1, 0), ("west_to_north", 1, -1), ("east", 0, -1),
        ("north_to_east", -1, -1), ("south", -1, 0),
    ],
    # A capped run: start, two tiles, end. This is the one that shows whether an
    # end reads as a closed canal or as a hole.
    #
    # **The patches are not tiles of their own, and BOTH sit outside the run.**
    # They are drawn on the endings render layer over the tile grid: the START
    # patch one tile BEFORE the run's first and the END patch one tile past its
    # last -- which is what makes two placed canals draw four tiles wide.
    # `D` names the side of the run, not the flow, so an east-flowing run takes
    # `starting_west` (to its west) and `ending_east`. Layer 1 entries are drawn
    # after everything on layer 0, whatever their position, because the endings
    # layer is above the belt layer entirely.
    "ends": [("east", -1, 0), ("east", 0, 0),
             ("starting_west", -2, 0, 1), ("ending_east", 1, 0, 1)],
    "ends_ns": [("north", 0, 0), ("north", 0, 1),
                ("starting_south", 0, -1, 1), ("ending_north", 0, 2, 1)],
    # A TEE -- a side line merging into a main line.
    #
    # There is no tee row. `belt_animation_set` is four straights, eight curves
    # and eight starts/ends, and none of them is a junction.
    #
    # But a side-loading belt DOES draw its `ending_*` patch, from a straight or
    # a curve -- verified in game on 2026-08-05 (two straights, from north and
    # south) and 2026-12-02 (a `west_to_north` curve), each patch plainly visible
    # overlapping the main line. So the joining tile draws its own row AND an
    # ending patch over the main line's flank, and that patch is the only art a
    # tee will ever have. Every layout here draws it; without it the tee shows
    # the strip of ground the patch covers and no mouth.
    #
    # There are FOUR of these and they are not the same picture. The joining
    # tile is nearer than the main line when the side line arrives from the
    # south and FARTHER when it arrives from the north, so in one case it
    # paints over the main line's flank and in the other the main line paints
    # over it. Testing only the near case hides half the problem.
    "tee": [("east", -1, 0), ("east", 0, 0), ("east", 1, 0),
            ("north", 0, -2), ("north", 0, -1),
            ("ending_north", 0, 0, 1)],
    "tee_from_north": [("east", -1, 0), ("east", 0, 0), ("east", 1, 0),
                       ("south", 0, 2), ("south", 0, 1),
                       ("ending_south", 0, 0, 1)],
    "tee_from_west": [("north", 0, -1), ("north", 0, 0), ("north", 0, 1),
                      ("east", -2, 0), ("east", -1, 0),
                      ("ending_east", 0, 0, 1)],
    "tee_from_east": [("north", 0, -1), ("north", 0, 0), ("north", 0, 1),
                      ("west", 2, 0), ("west", 1, 0),
                      ("ending_west", 0, 0, 1)],
    # The same merge arriving on a curve: the side line runs east one tile south
    # of the main line and turns north into it. The joining tile is a plain
    # `west_to_north` -- again, no junction art exists.
    "tee_curve": [("east", -1, 0), ("east", 0, 0), ("east", 1, 0),
                  ("east", -2, -1), ("east", -1, -1),
                  ("west_to_north", 0, -1),
                  ("ending_north", 0, 0, 1)],
}


def _extent(tiles) -> tuple[int, int, int, int]:
    xs = [t[1] for t in tiles]
    ys = [t[2] for t in tiles]
    return min(xs), max(xs), min(ys), max(ys)


def _packed(names: list[str], gutter: int = 3, per_row: int = 3) -> list[tuple]:
    """Several layouts side by side in ONE tile field, left to right.

    A stacked board of separate images shows each configuration; a single field
    shows them at the same scale on the same grid, which is what a mock-up is
    for. Packing is derived from each layout's own extent rather than written
    out by hand, so adding a layout above puts it in the mock-up correctly and
    no coordinate here can drift out of step with one there.

    The gutter is in TILES and has to be at least 3: a patch is drawn on the
    tile outside the run at BOTH ends, so a layout's art reaches one tile beyond
    its own extent on each side and a 2-tile gap would let two configurations
    touch.
    """
    out: list[tuple] = []
    cursor = top = 0
    for i in range(0, len(names), per_row):
        row = names[i:i + per_row]
        cursor = 0
        depth = 0
        for name in row:
            tiles = LAYOUTS[name]
            x0, x1, y0, y1 = _extent(tiles)
            dx = cursor - x0
            # Top-aligned within the row, so it reads as one band rather than
            # a staircase.
            dy = top - y1
            for t in tiles:
                out.append((t[0], t[1] + dx, t[2] + dy) + tuple(t[3:]))
            cursor += (x1 - x0) + 1 + gutter
            depth = max(depth, y1 - y0 + 1)
        top -= depth + gutter
    return out


# Every configuration the set can be built into, in one field: the two rings
# (which between them use all eight curves), a capped run east-west and
# north-south (which are different pictures -- see `ground_stretch`), and a tee
# arriving from each side. This is the picture to look at when the question is
# "do the pieces work together", and `--gif` animates it.
# The tee as the engine actually draws it. `tee` deliberately omits the side
# line's start patch, because a gate wants the pessimistic case -- and without
# it the first tile of that line is an uncapped straight showing its own unlit
# interior, which is a real 1,153 near-black pixels of open tube mouth. In game
# a line always draws its start patch, so a MOCK-UP that left it out would be
# showing a configuration that never occurs. The side line flows north from
# (0,-2), so its start patch is `starting_south` on the tile below it.
LAYOUTS["tee_full"] = LAYOUTS["tee"] + [("starting_south", 0, -3, 1)]

MOCKUP = ["ring_cw", "ends", "tee_full", "ends_ns", "ring_ccw", "tee_curve"]
LAYOUTS["mockup"] = _packed(MOCKUP)


def compose(bspec, outdir: Path, tiles, frame: int, shadow: bool = True):
    g = beltmod.geometry(bspec)
    px = g.frame_px / bspec.frame_tiles                 # source px per tile, both axes

    # Cells come out of the PACKED SHEET, not the raw frames, so this judges
    # what actually ships -- including whatever pack_belt did to the shadow.
    # Composing from frames instead once hid a shadow that was clipped at pack
    # time, which is the opposite of what a gate is for.
    sheet = Image.open(outdir / bspec.id / f"{bspec.id}.png").convert("RGBA")

    def cell(direction: str) -> Image.Image:
        if not shadow:
            # Raw art only, to tell a shadow artefact from a geometry one --
            # but still clipped to the tile band, exactly as pack_belt clips
            # it, because the raw frame carries the seam-edge extension.
            import numpy as np

            from forge.sheet import clip_belt_frame

            def raw(d: str):
                return np.array(Image.open(outdir / bspec.id / "belt" / d / "base"
                                           / f"{frame:04d}.png").convert("RGBA"))
            run = direction[len("ending_"):] if direction.startswith("ending_") else None
            return Image.fromarray(clip_belt_frame(
                raw(direction), bspec, direction, raw(run) if run else None), "RGBA")
        row = beltmod.row_of(direction)
        return sheet.crop((frame * g.frame_px, row * g.frame_px,
                           (frame + 1) * g.frame_px, (row + 1) * g.frame_px))

    # Screen offset of each tile, in source px. North is up, so it subtracts.
    # A 4th element is the render layer: 0 the belt, 1 the endings above it.
    placed = [(t[0], t[1] * px, -t[2] * px, t[2], t[3] if len(t) > 3 else 0)
              for t in tiles]
    xs = [p[1] for p in placed]
    ys = [p[2] for p in placed]
    pad = g.frame_px
    w = int(max(xs) - min(xs)) + pad
    h = int(max(ys) - min(ys)) + pad
    board = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    # Far to near within a layer, and the endings layer over all of it.
    for d, x, y, ty, _layer in sorted(placed, key=lambda p: (p[4], -p[3])):
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        layer.paste(cell(d), (0, 0))
        ox = x - min(xs) + (pad - g.frame_px) / 2
        oy = y - min(ys) + (pad - g.frame_px) / 2
        board.alpha_composite(
            layer.transform((w, h), Image.AFFINE, (1, 0, -ox, 0, 1, -oy),
                            resample=Image.BILINEAR))
    return board


# Milliseconds per animation frame in the GIF.
#
# **Derived, not chosen, and it is 20 rather than 17 only because GIF says so.**
# The cycle carries the art one full spatial period, which for this asset is
# 0.5 tile (`periods_per_tile = 2`), and a basic yellow belt runs 0.03125 tiles
# per tick at 60 ticks per second = 1.875 tiles/s. So the cycle is 0.267 s over
# 16 frames = 16.7 ms each. GIF stores delays in hundredths of a second, so the
# nearest legal value is 20 ms and the mock-up runs **20% slow**. Nothing to fix
# -- it is the container -- but do not read a speed off the GIF.
GIF_MS = 20


def _gif(bspec, outdir: Path, names: list[str], a) -> int:
    """The whole cycle, at shipped size, as one animated board.

    Shipped size and not 1:1: a mock-up answers "does the factory read", and
    the sprite the factory draws is the downscaled one. `--zoom` then puts it
    back up by an INTEGER factor with nearest neighbour, so it is legible on a
    screen without inventing a single pixel the asset does not ship.
    """
    g = beltmod.geometry(bspec)
    pad = 18
    boards = []
    for frame in range(bspec.frames):
        panels = []
        for name in names:
            big = compose(bspec, outdir, LAYOUTS[name], frame,
                          shadow=not a.no_shadow)
            small = big.resize((max(1, int(big.width * g.scale)),
                                max(1, int(big.height * g.scale))),
                               Image.LANCZOS)
            if a.zoom > 1:
                small = small.resize((small.width * a.zoom,
                                      small.height * a.zoom), Image.NEAREST)
            panels.append(small)
        w = max(p.width for p in panels) + pad * 2
        h = sum(p.height for p in panels) + pad * (len(panels) + 1)
        board = Image.new("RGBA", (w, h), (46, 54, 64, 255))
        y = pad
        for p in panels:
            board.alpha_composite(p, (pad, y))
            y += p.height + pad
        boards.append(board.convert("RGB"))

    # ONE palette for the whole loop. Quantising each frame on its own picks a
    # slightly different 256 colours per frame, and the water -- which is most
    # of what moves -- then shimmers between palettes rather than flowing.
    pal = boards[0].quantize(colors=255, method=Image.MEDIANCUT)
    frames = [b.quantize(palette=pal, dither=Image.FLOYDSTEINBERG)
              for b in boards]
    path = Path(a.out) if a.out else (
        outdir / bspec.id / f"layout_{names[0] if len(names) == 1 else 'all'}.gif")
    path.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(path, save_all=True, append_images=frames[1:],
                   duration=GIF_MS, loop=0, optimize=False)
    print(f"[belt_layout] {', '.join(names)}, {bspec.frames} frames at "
          f"{GIF_MS} ms, shipped size x{a.zoom} -> {path}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="belt_layout")
    p.add_argument("build")
    p.add_argument("layout", nargs="?", default="ring_cw", choices=sorted(LAYOUTS))
    p.add_argument("--all", action="store_true", help="every layout, stacked")
    p.add_argument("--frame", type=int, default=0)
    p.add_argument("--no-shadow", action="store_true",
                   help="drop the baked shadow, to tell a shadow artefact from "
                        "a geometry one")
    p.add_argument("--out", default=None)
    p.add_argument("--gif", action="store_true",
                   help="animate every frame of the cycle instead of one still")
    p.add_argument("--zoom", type=int, default=1,
                   help="integer upscale of the shipped-size panel, nearest "
                        "neighbour, so the GIF is legible without inventing "
                        "detail the sprite does not have")
    a = p.parse_args()

    mod = entities.load(a.build)
    bspec = mod.BELT
    g = beltmod.geometry(bspec)
    outdir = paths.out_dir()

    names = sorted(LAYOUTS) if a.all else [a.layout]
    if a.gif:
        return _gif(bspec, outdir, names, a)

    panels = []
    for name in names:
        big = compose(bspec, outdir, LAYOUTS[name], a.frame,
                      shadow=not a.no_shadow)
        small = big.resize((max(1, int(big.width * g.scale)),
                            max(1, int(big.height * g.scale))), Image.LANCZOS)
        # Game size beside 1:1. Reviewing only the upscale is how detail that
        # never ships gets polished while the read that does goes unchecked.
        panels.append((name, big, small.resize(big.size, Image.NEAREST)))

    pad = 18
    w = max(b.width * 2 for _, b, _ in panels) + pad * 3
    h = sum(b.height for _, b, _ in panels) + pad * (len(panels) + 1)
    board = Image.new("RGBA", (w, h), (46, 54, 64, 255))
    y = pad
    for _, big, small in panels:
        board.alpha_composite(big, (pad, y))
        board.alpha_composite(small, (pad * 2 + big.width, y))
        y += big.height + pad

    path = Path(a.out) if a.out else (
        outdir / bspec.id / f"layout_{'all' if a.all else a.layout}.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    board.convert("RGB").save(path)
    print(f"[belt_layout] {', '.join(names)} at frame {a.frame}: "
          f"1:1 | shipped -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

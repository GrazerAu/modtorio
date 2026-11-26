"""A structure's cells side by side, and in its real situation over the companion belt.

    python scripts/structure_situ.py my_splitter --cells
    python scripts/structure_situ.py my_underground --cells --rows direction_out,direction_in
    python scripts/structure_situ.py my_underground --belt my_belt --facing north
    python scripts/structure_situ.py my_splitter --belt my_belt --facing north --facing east

`--cells` is the first half of the structure review: every cell of the packed
structure, all four facings side by side, written as `rows_1x.png` and
`rows_ship.png`. It is where a mouth on the wrong end, a chevron pointing
upstream or a roof that has stopped covering a lane is visible. A sprite4way
sheet is cropped by (variant row, direction column) out of
`structure.cell_origin`, never by counting; an animation4way keeps one PNG per
facing at its own frame size, so the board is laid out on the largest cell and
every cell is centred in its slot, which is honest because every frame is
centred on the entity origin. **Judge the shipped board**; the 1x is for
finding out why.

The in-situ composite is the other half. Alignment is free -- belt frames and structure cells are both centred on the
tile origin -- so this is the view that says whether the entity actually meets
the run it is spliced into, at the seam, at the size it ships.

Two layouts, chosen by the sheet shape, because the two entities *are*
different situations:

  hop        sprite4way / underground belt: run, entry piece, a buried span of
             bare ground, exit piece, run.
  junction   animation4way / splitter: **one line in, two out** -- a run on one
             upstream lane, the divider, and a run on each downstream lane.
             With `--items` a bright disc is stamped on the FAR lane between
             the base and the patch, which is the only way to see whether the
             `structure_patch` is doing its job: if the patch covers the roof
             correctly the disc disappears behind it, and if the patch is
             missing or too short the disc floats over the roof.

**Stamp the belt's clipped base only.** A belt row's shadow frame is two tiles
wide and unclipped, so stamping it once per tile lays dark bands across the
neighbours -- an artifact of the composite, not of the sheet.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge import structure as structmod  # noqa: E402
from forge.sheet import clip_belt_to_band, structure_cell_image  # noqa: E402

GROUND = (86, 92, 74, 255)
BG = (46, 46, 46, 255)
INK = (232, 232, 232, 255)
PAD = 6
LABEL = 22

# Tile-space unit vectors per facing, in the same convention the geometry uses:
# canonical +y is the direction the entity faces, canonical +x is across it to
# the entity's right. `structure.yaw_for` is the rotation; these are its columns.
FLOW = {"north": (0, 1), "east": (1, 0), "south": (0, -1), "west": (-1, 0)}
ACROSS = {"north": (1, 0), "east": (0, -1), "south": (-1, 0), "west": (0, 1)}


def _belt_tile(bspec, direction: str, outdir: Path) -> Image.Image:
    ddir = outdir / bspec.id / "belt" / direction / "base" / "0000.png"
    arr = np.array(Image.open(ddir).convert("RGBA"))
    return Image.fromarray(clip_belt_to_band(arr, bspec, direction), "RGBA")


def _plan(spec, facing: str, reach: int):
    """(tile_x, tile_y, what) for every stamp, in tiles from the entity origin.

    `what` is "belt" or a structure variant. The lanes come from the spec, so a
    1x1 culvert lays one line and a 2x1 divider lays three.
    """
    fx, fy = FLOW[facing]
    ax, ay = ACROSS[facing]
    plan = []

    def at(k: float, lane: float):
        return (fx * k + ax * lane, fy * k + ay * lane)

    if spec.kind == "sprite4way":
        # run, exit piece, buried span, entry piece, run -- downstream first.
        for k in range(2, 2 + reach):
            plan.append((*at(k, 0.0), "belt"))
        plan.append((*at(1, 0.0), "direction_out"))
        plan.append((*at(-1, 0.0), "direction_in"))
        for k in range(-1 - reach, -1):
            plan.append((*at(k, 0.0), "belt"))
        return plan

    # One line in on the first lane, two out -- and the entity's OWN two tiles
    # carry the canal too: a splitter's belt animation draws on them, so
    # leaving k = 0 empty puts a dry gap under the gatehouse that the game
    # never shows.
    for lane in spec.lanes:
        plan.append((*at(0, lane), "belt"))
    for k in range(1, 1 + reach):
        for lane in spec.lanes:
            plan.append((*at(k, lane), "belt"))
    for k in range(-reach, 0):
        plan.append((*at(k, spec.lanes[0]), "belt"))
    plan.append((0.0, 0.0, structmod.SPLITTER_VARIANT))
    return plan


def compose(spec, bspec, facing: str, outdir: Path, *, reach: int = 3,
            items: bool = True) -> Image.Image:
    ppt = bspec.ppt
    span = (reach + 3) * 2
    w = h = span * ppt
    board = Image.new("RGBA", (w, h), GROUND)

    grid = np.array(board)
    cx, cy = w // 2, h // 2
    for x in range(cx % ppt, w, ppt):
        grid[:, x] = (grid[:, x] * 0.90).astype(np.uint8)
    for y in range(cy % ppt, h, ppt):
        grid[y, :] = (grid[y, :] * 0.90).astype(np.uint8)
    board = Image.fromarray(grid)

    def place(img, tx, ty):
        board.alpha_composite(img, (round(cx + tx * ppt - img.width / 2),
                                    round(cy - ty * ppt - img.height / 2)))

    belt = _belt_tile(bspec, facing, outdir)

    def art(variant):
        return structure_cell_image(spec, str(outdir),
                                    structmod.Cell(variant, facing))

    # Far tiles first, so nearer ones overlap the way the engine draws them.
    for tx, ty, what in sorted(_plan(spec, facing, reach), key=lambda p: -p[1]):
        place(belt if what == "belt" else art(what), tx, ty)

    if items and spec.has_patch(facing):
        # **One item proxy per lane, drawn between the base and the patch --
        # which is exactly the engine's order.** The composite then proves
        # itself: the FAR lane's disc must vanish behind the roof and the NEAR
        # lane's must stay visible in front of the gates. One disc alone cannot
        # tell "the patch hid it" from "the composite never drew it".
        ax, ay = ACROSS[facing]
        r = ppt // 6
        d = ImageDraw.Draw(board)
        for lane in spec.lanes:
            px = round(cx + ax * lane * ppt)
            py = round(cy - ay * lane * ppt)
            d.ellipse((px - r, py - r, px + r, py + r),
                      fill=(236, 92, 64, 255), outline=(28, 16, 12, 255), width=2)
        place(art(structmod.PATCH_VARIANT), 0.0, 0.0)

    return board


def cell_grid(spec, rows: str | None = None):
    """The cells to show, as a grid of rows x facings, plus each row's label."""
    if spec.kind == "sprite4way":
        want = ([v.strip() for v in rows.split(",")] if rows
                else list(spec.variants))
        return [(v, [structmod.Cell(v, d) for d in spec.directions])
                for v in want]
    grid = [(structmod.SPLITTER_VARIANT,
             [structmod.Cell(structmod.SPLITTER_VARIANT, d)
              for d in spec.directions])]
    if spec.patch_tiles:
        grid.append((structmod.PATCH_VARIANT,
                     [structmod.Cell(structmod.PATCH_VARIANT, d)
                      if spec.has_patch(d) else None
                      for d in spec.directions]))
    return grid


def cell_board(spec, images, grid, scale: float) -> Image.Image:
    """`images` maps a cell name to its art; a `None` cell leaves its slot empty."""
    cw = max(spec.cell_px(c)[0] for c in spec.cells())
    ch = max(spec.cell_px(c)[1] for c in spec.cells())
    w, h = max(1, round(cw * scale)), max(1, round(ch * scale))
    cols = len(spec.directions)
    im = Image.new("RGBA",
                   (w * cols + PAD * 2, h * len(grid) + LABEL + PAD * 2), BG)
    for r, (_, row) in enumerate(grid):
        for c, cell in enumerate(row):
            if cell is None:
                continue
            art = images[cell.name]
            if scale != 1.0:
                art = art.resize((max(1, round(art.width * scale)),
                                  max(1, round(art.height * scale))),
                                 Image.LANCZOS)
            im.alpha_composite(art, (PAD + c * w + (w - art.width) // 2,
                                     LABEL + PAD + r * h + (h - art.height) // 2))
    d = ImageDraw.Draw(im)
    for c, name in enumerate(spec.directions):
        d.text((PAD + c * w + 4, 5), name, fill=INK)
    for r, (label, _) in enumerate(grid):
        d.text((PAD + 4, LABEL + PAD + r * h + 2), label, fill=INK)
    return im


def write_cells(spec, outdir: Path, dest: Path, rows: str | None, zoom: int) -> None:
    images = {cell.name: structure_cell_image(spec, str(outdir), cell)
              for cell in spec.cells()}
    grid = cell_grid(spec, rows)
    for tag, scale in (("1x", 1.0), ("ship", spec.scale)):
        im = cell_board(spec, images, grid, scale)
        if tag == "ship" and zoom > 1:
            im = im.resize((im.width * zoom, im.height * zoom), Image.NEAREST)
        path = dest / f"rows_{tag}.png"
        im.convert("RGB").save(path)
        print(f"[rows] {path}  {im.size[0]}x{im.size[1]}")


def main() -> int:
    p = argparse.ArgumentParser(prog="structure_situ")
    p.add_argument("build", help="build id, or its module-style name")
    p.add_argument("--belt", default=None,
                   help="the companion belt build whose frames form the run (required without --cells)")
    p.add_argument("--cells", action="store_true",
                   help="write the cell boards rows_1x.png and rows_ship.png instead")
    p.add_argument("--rows", default=None,
                   help="with --cells on a sprite4way: which variant rows, comma separated")
    p.add_argument("--facing", action="append", default=None)
    p.add_argument("--reach", type=int, default=3, help="tiles of run each way")
    p.add_argument("--no-items", action="store_true")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--dest", default=None)
    p.add_argument("--zoom", type=int, default=3)
    a = p.parse_args()

    spec = entities.load(a.build).STRUCTURE
    outdir = Path(a.out)
    dest = Path(a.dest) if a.dest else outdir / spec.id
    dest.mkdir(parents=True, exist_ok=True)
    if a.cells:
        write_cells(spec, outdir, dest, a.rows, a.zoom)
        return 0
    if not a.belt:
        p.error("the in-situ composite needs --belt <the companion belt build>")
    bspec = entities.load(a.belt).BELT
    name = "hop" if spec.kind == "sprite4way" else "junction"

    for facing in (a.facing or ["north"]):
        im = compose(spec, bspec, facing, outdir, reach=a.reach,
                     items=not a.no_items)
        path = dest / f"{name}_{facing}_1x.png"
        im.convert("RGB").save(path)
        ship = im.resize((round(im.width * spec.scale),
                          round(im.height * spec.scale)), Image.LANCZOS)
        if a.zoom > 1:
            ship = ship.resize((ship.width * a.zoom, ship.height * a.zoom),
                               Image.NEAREST)
        ship_path = dest / f"{name}_{facing}_ship.png"
        ship.convert("RGB").save(ship_path)
        print(f"[situ] {path}  {im.size[0]}x{im.size[1]}")
        print(f"[situ] {ship_path}  {ship.size[0]}x{ship.size[1]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

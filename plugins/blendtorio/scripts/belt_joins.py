"""Check that a packed belt sheet's tiles join where the engine draws them side by side.

    python scripts/belt_joins.py my_belt
    python scripts/belt_joins.py my_belt --sheet path/to/other.png

Reads the packed sheet and nothing else: not the raw frames, not the packer's clip. A seam
fault is a wrong belief about what the neighbouring tile draws, and a check that calls the
packer's code holds the same belief (`references/class-belts-structures.md`, "A gate that shares the
artefact's own assumption is not a gate"). Two such faults shipped in one canal
(`docs/history/learnings/belts.md`, 2026-12-01 and 2026-12-02).

It composes the 36 pairs of straight and curve tiles that join along a run, and the 24 pairs a
`starting_*` or `ending_*` row makes with each run tile it is drawn beside, one tile apart. A
tile step is `ppt` px on both axes because the engine's tile grid is square on screen. An
east-west pair is transposed so that every seam is read as a row. Side-loads, tees and the
structures a belt meets are not composed, so they are judged in game
(`references/class-belts-structures.md`). Two measures:

1. **Uncovered pixels.** A pixel within 3/8 of a tile of the seam that neither tile covers,
   where the first tile covers a pixel above it and the second one below it in that column and
   window. Covered means alpha of at least `COVERED`, which the baked shadow stays below, so a
   shadow over the ground does not hide a hole. A pixel one tile covers on both sides of, on
   its own side of the seam, is that tile's art and is left out. The rest are grouped into
   4-connected patches. A patch no more than `blemish(ppt)` px across either way is a notch in
   the rim or the fringe where two anti-aliased edges meet, as vanilla's joins have, and is left
   out. Every other patch is ground showing through the join and fails on every build, start
   and end pairs included, because a run that stops short of its seam leaves a strip of ground
   that the end row must cover.
2. **Join step.** For each straight and curve pair, the colour step across the seam row against
   the steps across the rows either side, over every frame, each with `STEP_FLOOR` added. A
   matched join reads near 1. It fails above the build's `BeltSpec.join_step_max`. A textured
   bank reads higher than a plain one, so each build declares its own ceiling from its measured
   joins. A build that declares none prints NO_JOIN_CEILING and is not held to a step. Under a
   ceiling, a run pair with too few seam columns to measure fails as UNMEASURED. Start and end
   pairs are not stepped, because their art differs from the run's by design.

Prints every pair's figures. Exit 1 on an uncovered patch, a step over the ceiling or an
unmeasured run pair under a ceiling.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import belt as beltmod  # noqa: E402

COVERED = 200
"""Alpha, of 255, at which a pixel is drawn rather than shadow or a fringe. The packer bakes
shadow at `forge.sheet.ENGINE_SHADOW_STRENGTH` (145 of 255)."""
STEP_FLOOR = 1.0
"""Colour units, of 255, added to the seam step and to the steps beside it. Plain art, whose
rows barely differ, then reads near 1 rather than dividing by almost nothing."""
GROUND = np.array([196.0, 160.0, 104.0])
"""The colour a pair is composed over: sand, so a hole reads as the ground does in game."""

_EXITS = {"north": ("north", "east_to_north", "west_to_north"),
          "south": ("south", "east_to_south", "west_to_south"),
          "east": ("east", "north_to_east", "south_to_east"),
          "west": ("west", "north_to_west", "south_to_west")}
"""The run tiles that leave through each edge."""
_ENTRIES = {"north": ("south", "north_to_east", "north_to_west"),
            "south": ("north", "south_to_east", "south_to_west"),
            "west": ("east", "west_to_north", "west_to_south"),
            "east": ("west", "east_to_north", "east_to_south")}
"""The run tiles that enter through each edge."""


def blemish(ppt: int) -> int:
    """The largest patch, in px across either way, left out as a blemish: a notch in the rim or
    the fringe where two anti-aliased edges meet. Vanilla's are up to 5 px at 64 px per tile.
    An eighth of a tile is 4 px on screen at zoom 1."""
    return max(1, round(ppt / 8))


def run_pairs() -> list[tuple[str, str, str]]:
    """(first, second, axis) for every straight or curve pair that can meet: `first` is the
    northern or western tile, and `axis` is "NS" or "EW". 36 pairs."""
    return ([(a, b, "NS") for a in _EXITS["south"] for b in _ENTRIES["north"]]
            + [(a, b, "NS") for a in _ENTRIES["south"] for b in _EXITS["north"]]
            + [(a, b, "EW") for a in _EXITS["east"] for b in _ENTRIES["west"]]
            + [(a, b, "EW") for a in _ENTRIES["east"] for b in _EXITS["west"]])


def patch_pairs() -> list[tuple[str, str, str]]:
    """(first, second, axis) for every start or end row beside a run tile it is drawn against.

    `ending_D` lies one tile past a run's last tile, in direction D. `starting_D` lies one tile
    from a run's first tile in direction D, the run flowing away from it. 24 pairs."""
    pairs = []
    for t in _EXITS["north"]:
        pairs.append(("ending_north", t, "NS"))
    for t in _EXITS["south"]:
        pairs.append((t, "ending_south", "NS"))
    for t in _EXITS["east"]:
        pairs.append((t, "ending_east", "EW"))
    for t in _EXITS["west"]:
        pairs.append(("ending_west", t, "EW"))
    for t in _ENTRIES["north"]:
        pairs.append(("starting_north", t, "NS"))
    for t in _ENTRIES["south"]:
        pairs.append((t, "starting_south", "NS"))
    for t in _ENTRIES["west"]:
        pairs.append(("starting_west", t, "EW"))
    for t in _ENTRIES["east"]:
        pairs.append((t, "starting_east", "EW"))
    return pairs


class Sheet:
    """A packed `belt_animation_set` sheet, read as cells."""

    def __init__(self, pixels: np.ndarray, frame_px: int, ppt: int):
        rows = len(beltmod.BELT_DIRECTIONS)
        if pixels.shape[0] != frame_px * rows or pixels.shape[1] % frame_px:
            raise SystemExit(f"[belt_joins] sheet is {pixels.shape[1]}x{pixels.shape[0]} px; "
                             f"{rows} rows of {frame_px} px expected, each a whole number of "
                             f"{frame_px} px frames wide")
        self.px = pixels.astype(np.float64)
        self.frame_px, self.ppt = frame_px, ppt
        self.frames = pixels.shape[1] // frame_px

    def cell(self, direction: str, frame: int, axis: str) -> np.ndarray:
        row = beltmod.row_of(direction)
        f = self.frame_px
        out = self.px[row * f:(row + 1) * f, frame * f:(frame + 1) * f]
        return out.transpose(1, 0, 2) if axis == "EW" else out

    def placed(self, first: str, second: str, axis: str, frame: int):
        """The two cells' RGBA on one canvas, `second` one tile below `first`."""
        f, t = self.frame_px, self.ppt
        a = np.zeros((f + t, f, 4))
        b = np.zeros((f + t, f, 4))
        a[:f] = self.cell(first, frame, axis)
        b[t:] = self.cell(second, frame, axis)
        return a, b

    def seam(self) -> tuple[int, int]:
        """The canvas row of the tile edge the pair shares, and the rows either side of it read."""
        return (self.frame_px + self.ppt) // 2, (3 * self.ppt) // 8


CORNER_PX = 2
"""Columns at each side of the tile left out of the uncovered count. A tile's corner pixels are
shared with the tiles beside the pair, which the pair does not draw."""


def _own_columns(sheet: Sheet) -> np.ndarray:
    """The columns across the pair's own tiles, less `CORNER_PX` at each side. Columns past them
    belong to the tiles beside the pair: a sunk curve's mouth stops short of its side edge, and
    the tile beside it draws there."""
    centre = np.arange(sheet.frame_px) + 0.5 - sheet.frame_px / 2
    return np.abs(centre) < sheet.ppt / 2 - CORNER_PX


def _union_alpha(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Alpha of the two layers drawn over each other, as the engine composites them."""
    return 255 - (255 - a[..., 3]) * (255 - b[..., 3]) / 255


def _holes(sheet: Sheet, a: np.ndarray, b: np.ndarray, union: np.ndarray) -> np.ndarray:
    """Pixels near the seam that neither tile covers, where the first tile covers a pixel above
    and the second a pixel below in the same column, both within the seam window.

    A pixel that one tile covers on both sides of, on its own side of the seam, is a gap in that
    tile's own art, such as the gaps between vanilla's rim plates, and is left out. A pixel with
    only the other tile's art past it is the join's, whatever the first tile draws further down."""
    edge, window = sheet.seam()
    rows = np.arange(a.shape[0])[:, None]
    near = np.abs(rows - edge) <= window
    ca, cb = (a[..., 3] >= COVERED) & near, (b[..., 3] >= COVERED) & near
    above = np.logical_or.accumulate(ca, axis=0)
    below = np.logical_or.accumulate(cb[::-1], axis=0)[::-1]
    first_side, second_side = rows < edge, rows >= edge
    inside_first = first_side & np.logical_or.accumulate((ca & first_side)[::-1], axis=0)[::-1]
    inside_second = second_side & np.logical_or.accumulate(cb & second_side, axis=0)
    return (near & _own_columns(sheet)[None, :] & (union < COVERED) & above & below
            & ~inside_first & ~inside_second)


def _patches(mask: np.ndarray):
    """The 4-connected patches of a mask, each as (rows, columns) arrays."""
    seen = np.zeros_like(mask)
    height, width = mask.shape
    for r, c in zip(*np.nonzero(mask)):
        if seen[r, c]:
            continue
        seen[r, c] = True
        stack, found = [(r, c)], []
        while stack:
            y, x = stack.pop()
            found.append((y, x))
            for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                if 0 <= yy < height and 0 <= xx < width and mask[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = True
                    stack.append((yy, xx))
        ys, xs = zip(*found)
        yield np.array(ys), np.array(xs)


def uncovered(sheet: Sheet, first: str, second: str, axis: str) -> int:
    """Pixels, over every frame, of the hole patches the join leaves, less each patch no more
    than `blemish` px across either way."""
    total, most = 0, blemish(sheet.ppt)
    for frame in range(sheet.frames):
        a, b = sheet.placed(first, second, axis, frame)
        holes = _holes(sheet, a, b, _union_alpha(a, b))
        for ys, xs in _patches(holes):
            if np.ptp(ys) < most and np.ptp(xs) < most:
                continue
            total += len(ys)
    return total


def join_step(sheet: Sheet, first: str, second: str, axis: str) -> float | None:
    """The colour step across the seam row against the steps beside it, over every frame.

    In each frame and column, the seam row is the first `second` covers, kept where `first`
    covers the row above it and it lies within the seam window. A frame with fewer than a quarter
    tile of such columns is not read. None when no frame is."""
    edge, window = sheet.seam()
    least = max(1, sheet.ppt // 4)
    steps, refs = [], []
    for frame in range(sheet.frames):
        a, b = sheet.placed(first, second, axis, frame)
        ca, cb = a[..., 3] >= COVERED, b[..., 3] >= COVERED
        seam = cb.argmax(axis=0)
        cols = np.nonzero(cb.any(axis=0) & (np.abs(seam - edge) <= window))[0]
        cols = cols[ca[seam[cols] - 1, cols]]
        if len(cols) < least:
            continue
        rows = seam[cols]
        image = np.broadcast_to(GROUND, a.shape[:2] + (3,)).copy()
        for layer in (a, b):
            alpha = layer[..., 3:4] / 255.0
            image = layer[..., :3] * alpha + image * (1 - alpha)
        d = lambda r0, r1: np.abs(image[r0, cols] - image[r1, cols]).mean(axis=-1)
        steps.append(d(rows - 1, rows).mean())
        refs.append(((d(rows - 2, rows - 1) + d(rows, rows + 1)) / 2).mean())
    if not steps:
        return None
    return float((np.mean(steps) + STEP_FLOOR) / (np.mean(refs) + STEP_FLOOR))


def check(sheet: Sheet, ceiling: float | None) -> tuple[int, list[str]]:
    """Exit code and report lines."""
    failed = False
    lines = [f"{'pair':<34} {'axis':<4} {'uncovered':>9} {'step':>6}  verdict"]
    steps = []
    for first, second, axis in run_pairs() + patch_pairs():
        hole = uncovered(sheet, first, second, axis)
        is_run = not first.startswith(("ending_", "starting_")) and \
            not second.startswith(("ending_", "starting_"))
        step = join_step(sheet, first, second, axis) if is_run else None
        verdict = []
        if hole:
            verdict.append("UNCOVERED")
        if step is not None:
            steps.append(step)
            if ceiling is not None and step > ceiling:
                verdict.append(f"STEP over {ceiling:.2f}")
        elif is_run and ceiling is not None:
            verdict.append("UNMEASURED")
        failed |= bool(verdict)
        shown = f"{step:6.2f}" if step is not None else f"{'--':>6}"
        lines.append(f"{first + ' | ' + second:<34} {axis:<4} {hole:>9} {shown}  "
                     f"{' and '.join(verdict) or 'ok'}")
    worst = max(steps) if steps else None
    if ceiling is None:
        lines.append(f"NO_JOIN_CEILING: worst run join step {worst:.2f} is not enforced; "
                     f"declare BeltSpec.join_step_max from the build's measured joins"
                     if worst is not None else "NO_JOIN_CEILING")
    else:
        lines.append(f"worst run join step {worst:.2f} against a ceiling of {ceiling:.2f}"
                     if worst is not None else f"no run join measured against {ceiling:.2f}")
    return (1 if failed else 0), lines


def main() -> int:
    p = argparse.ArgumentParser(prog="belt_joins", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("build")
    p.add_argument("--sheet", default=None,
                   help="a packed sheet to read instead of the build's own")
    a = p.parse_args()

    from forge import entities, paths
    bspec = entities.load(a.build).BELT
    path = Path(a.sheet) if a.sheet else paths.out_dir() / bspec.id / f"{bspec.id}.png"
    if not path.is_file():
        print(f"[belt_joins] no packed sheet at {path}; run `scripts/pack_belt.py {a.build}`")
        return 1
    frame_px = beltmod.geometry(bspec).frame_px
    sheet = Sheet(np.asarray(Image.open(path).convert("RGBA")), frame_px, bspec.ppt)
    code, lines = check(sheet, bspec.join_step_max)
    print(f"[belt_joins] {path}")
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

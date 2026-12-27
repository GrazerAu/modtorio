"""Split an animated pass into one held frame and animated tiles.

Runs in system Python with numpy. A building whose moving parts cover a small
share of its frame pays for every pixel on every frame when it ships as one
sheet. Factorio loads a layer of `frame_count = 1, repeat_count = n` once, and
loads a `frame_sequence` frame once however often it is referenced (2.1.23
`AnimationFrameSequence`). So the pass ships as:

  static  frame 0 with the moving pixels cleared, held for the whole cycle, or
          None when nothing in it would draw;
  tiles   disjoint rectangles over the moving pixels, each carrying only its
          unique frames, drawn over the static layer. A frame within `DEDUPE`
          levels of a kept one, as the engine draws them, replays the kept one.
          `tile_rects` cuts the tiles so that parts moving at different times
          land in different tiles. A build that names its moving groups gets one
          tile per group instead, which no cut runs through (`grouped`).

A pixel moves when any frame differs from frame 0 by more than `strong` in any
channel, or by more than `floor` within `near` pixels of such a change. A faint
change far from any moving part, such as relighting from a turning glow, is
held at frame 0; the stats report how much was held and by how much.

Normal-blend passes give each tile a `band` of static pixels round its moving
pixels, drawn by both layers. Bilinear sampling across a hole in one layer and
a matching edge in the other leaves a translucent seam under straight `over`;
drawing the opaque band twice is exact, and the band's translucent pixels go
to the tile alone. Additive passes need no band: the sum of two filtered,
disjoint layers equals the filtered sum.
"""

from __future__ import annotations

import numpy as np

STRONG, FLOOR, NEAR = 12, 2, 4      # channel levels and pixels, as above
BAND = 2                            # normal-blend overlap in pixels
GRID = 8                            # tile grid; every tile edge is a multiple
# Pixel-frames one extra layer is worth, about 0.4 MiB of colour. The engine draws every layer on
# every frame, so a cut that saves less keeps its parts in one tile.
TILE_COST = 64 * 64 * 64
MAX_TILES = 32
# A tile replays a kept frame for any frame within this many levels of it in every channel,
# compared as the engine draws them: premultiplied for a normal-blend pass.
DEDUPE = 4
# Light an additive pass never lifts past this many levels on any frame is dropped. It cannot be
# seen, and it spreads round a glow over many times the glow's own area.
UNSEEN = 1


def dilate(mask: np.ndarray, steps: int) -> np.ndarray:
    """Grow a boolean mask by `steps` pixels, 8-connected."""
    out = mask.copy()
    for _ in range(steps):
        grown = out.copy()
        grown[1:, :] |= out[:-1, :]
        grown[:-1, :] |= out[1:, :]
        grown[:, 1:] |= out[:, :-1]
        grown[:, :-1] |= out[:, 1:]
        grown[1:, 1:] |= out[:-1, :-1]
        grown[1:, :-1] |= out[:-1, 1:]
        grown[:-1, 1:] |= out[1:, :-1]
        grown[:-1, :-1] |= out[1:, 1:]
        out = grown
    return out


def moving_mask(frames: np.ndarray, *, strong: int = STRONG, floor: int = FLOOR,
                near: int = NEAR) -> tuple[np.ndarray, np.ndarray]:
    """(moving pixels grown by one, each pixel's largest change from frame 0)."""
    delta = np.zeros(frames.shape[1:3], np.int16)
    first = frames[0].astype(np.int16)
    for frame in frames[1:]:
        np.maximum(delta, np.abs(frame.astype(np.int16) - first).max(axis=2), out=delta)
    seed = delta > strong
    core = seed | (dilate(seed, near) & (delta > floor))
    return dilate(core, 1), delta


def _area(r):
    return (r[2] - r[0]) * (r[3] - r[1])


def _union(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _comparable(frames: np.ndarray, additive: bool) -> np.ndarray:
    """Frames as the engine draws them, for deduplication: premultiplied for a normal-blend
    pass, so colour under zero alpha never keeps a frame."""
    if additive:
        return frames.astype(np.int16)
    return np.rint(_premultiplied(frames)).astype(np.int16)


def cell_distances(frames: np.ndarray, mask: np.ndarray, grid: int = GRID) -> np.ndarray:
    """Per `grid` cell, the frame-by-frame distance matrix of its masked pixels: the largest
    channel difference, as `_unique` measures it. A rectangle's matrix is the elementwise
    maximum over its cells, so a tile's unique frames are counted exactly without its crop.
    Shape (cells down, cells across, frames, frames)."""
    n, h, w, _ = frames.shape
    rows, cols = -(-h // grid), -(-w // grid)
    out = np.zeros((rows, cols, n, n), np.uint8)
    for cy in range(rows):
        for cx in range(cols):
            y0, x0 = cy * grid, cx * grid
            m = mask[y0:y0 + grid, x0:x0 + grid]
            if not m.any():
                continue
            px = frames[:, y0:y0 + grid, x0:x0 + grid][:, m].reshape(n, -1)
            for k in range(n):
                out[cy, cx, k] = np.abs(px - px[k]).max(axis=1)
    return out


def _count(dist: np.ndarray, tol: int) -> int:
    """How many frames `_unique` keeps, from the tile's distance matrix."""
    keep: list[int] = []
    for k in range(dist.shape[0]):
        if not keep or not (dist[k, keep] <= tol).any():
            keep.append(k)
    return len(keep)


def tile_rects(mask: np.ndarray, dist: np.ndarray, *, tol: int = DEDUPE, grid: int = GRID,
               tile_cost: int = TILE_COST, max_tiles: int = MAX_TILES):
    """Disjoint grid-aligned rectangles covering `mask`, priced by area x unique frames.

    Top-down: start from the mask's bounding box and keep making the one straight cut, on the
    grid and across any tile, that saves the most pixel-frames, while it saves more than one
    layer is worth and the count is under `max_tiles`. Each part shrinks to its masked cells.
    Pricing unique frames, not area alone, separates parts that move at different times, such
    as an arm that loads and a sled that hauls, so each tile stores only its own motion.
    """
    rows, cols = dist.shape[:2]
    cells = np.zeros((rows, cols), bool)
    for cy in range(rows):
        for cx in range(cols):
            cells[cy, cx] = mask[cy * grid:(cy + 1) * grid, cx * grid:(cx + 1) * grid].any()

    def shrink(r):
        """Rectangle in cell units trimmed to its masked cells, or None."""
        c0, r0, c1, r1 = r
        sub = cells[r0:r1, c0:c1]
        if not sub.any():
            return None
        ys, xs = np.nonzero(sub)
        return c0 + xs.min(), r0 + ys.min(), c0 + xs.max() + 1, r0 + ys.max() + 1

    def pixels(r):
        c0, r0, c1, r1 = r
        return (min(c1 * grid, mask.shape[1]) - c0 * grid) * (min(r1 * grid, mask.shape[0]) - r0 * grid)

    price: dict = {}

    def cost(r):
        if r not in price:
            c0, r0, c1, r1 = r
            price[r] = pixels(r) * _count(dist[r0:r1, c0:c1].max(axis=(0, 1)), tol)
        return price[r]

    cuts: dict = {}

    def best_cut(r):
        if r in cuts:
            return cuts[r]
        c0, r0, c1, r1 = r
        best = None
        block = dist[r0:r1, c0:c1]
        for axis, span in ((1, c1 - c0), (0, r1 - r0)):
            if span < 2:
                continue
            lines = block.max(axis=1 - axis)               # one matrix per column or row
            head = np.maximum.accumulate(lines, axis=0)
            tail = np.maximum.accumulate(lines[::-1], axis=0)[::-1]
            for at in range(1, span):
                a = (c0, r0, c0 + at, r1) if axis == 1 else (c0, r0, c1, r0 + at)
                b = (c0 + at, r0, c1, r1) if axis == 1 else (c0, r0 + at, c1, r1)
                a, b = shrink(a), shrink(b)
                if a is None or b is None:
                    continue
                total = (pixels(a) * _count(head[at - 1], tol) + pixels(b) * _count(tail[at], tol))
                if best is None or total < best[0]:
                    best = (total, a, b)
        cuts[r] = best
        return best

    whole = shrink((0, 0, cols, rows))
    live = [] if whole is None else [whole]
    while len(live) < max_tiles:
        options = [(cost(r) - cut[0], i, cut) for i, r in enumerate(live) if (cut := best_cut(r))]
        if not options:
            break
        saving, i, (_, a, b) = max(options, key=lambda o: o[0])
        if saving <= tile_cost:
            break
        live[i:i + 1] = [a, b]
    out = [(int(c0) * grid, int(r0) * grid, min(int(c1) * grid, mask.shape[1]),
            min(int(r1) * grid, mask.shape[0])) for c0, r0, c1, r1 in live]
    return sorted(out, key=lambda r: (r[1], r[0]))


def _unique(crops: np.ndarray, tol: int) -> tuple[list[int], list[int]]:
    """Indices of the unique frames and the 1-based sequence that replays them."""
    keep: list[int] = []
    sequence: list[int] = []
    for k, crop in enumerate(crops):
        for n, u in enumerate(keep):
            if np.abs(crop.astype(np.int16) - crops[u].astype(np.int16)).max() <= tol:
                sequence.append(n + 1)
                break
        else:
            keep.append(k)
            sequence.append(len(keep))
    return keep, sequence


def _over(top: np.ndarray, bottom: np.ndarray) -> np.ndarray:
    ta = top[..., 3:4].astype(np.float32) / 255
    ba = bottom[..., 3:4].astype(np.float32) / 255
    a = ta + ba * (1 - ta)
    rgb = (top[..., :3] * ta + bottom[..., :3] * ba * (1 - ta)) / np.maximum(a, 1e-6)
    return np.concatenate([rgb, a * 255], axis=-1)


def _premultiplied(px: np.ndarray) -> np.ndarray:
    """What the engine draws: it premultiplies sprites on load (2.1.23 `BlendMode`), so colour
    under zero alpha never shows."""
    px = px.astype(np.float32)
    return np.concatenate([px[..., :3] * px[..., 3:4] / 255, px[..., 3:4]], axis=-1)


def grouped(core: np.ndarray, groups, *, band: int, grid: int = GRID):
    """`(one mask per group, the moving pixels outside every box)`.

    Each `grid` cell belongs to the first group whose box touches it, so groups never overlap and
    a box edge never leaves a sliver. A mask is the group's moving pixels plus the `band` of still
    pixels round them, never another layer's movement, which a short cycle would replay out of
    step. An earlier group keeps a shared still pixel, since two layers of one translucent pixel
    would darken it.
    """
    h, w = core.shape
    owner = np.full((h, w), -1)
    for i, (_, (x0, y0, x1, y1), _) in reversed(list(enumerate(groups))):
        owner[max(0, y0 // grid * grid):max(0, -(-y1 // grid) * grid),
              max(0, x0 // grid * grid):max(0, -(-x1 // grid) * grid)] = i
    masks, drawn = [], np.zeros((h, w), bool)
    for i in range(len(groups)):
        mask = dilate(core & (owner == i), band) & ((owner == i) | ((owner < 0) & ~core)) & ~drawn
        drawn |= mask
        masks.append(mask)
    return masks, core & (owner < 0)


def cycle_errors(seen: np.ndarray, mask: np.ndarray, strong: int = STRONG) -> dict[int, dict]:
    """For each shorter cycle that divides the loop, the pixels over `strong` levels and the
    largest change on the worst frame when the group replays its first pictures."""
    n = len(seen)
    px = seen[:, mask]
    found = {}
    for cycle in (c for c in range(2, n) if n % c == 0):
        change = np.abs(px - px[np.arange(n) % cycle]).max(axis=2)
        found[cycle] = {"pixels": int((change > strong).sum(axis=1).max()),
                        "peak": int(change.max(initial=0))}
    return found


def split(frames: list[np.ndarray] | np.ndarray, *, additive: bool,
          strong: int = STRONG, floor: int = FLOOR, near: int = NEAR,
          groups=(), rest: str = "cut") -> dict:
    """The static frame, the tiles and the reconstruction error of one pass.

    `groups` is `(name, (x0, y0, x1, y1) in pixels, cycle or None)` rows, each shipped as one
    tile. A group with a `cycle` stores that many pictures and replays them. `rest` says what the
    moving pixels outside every box do: `cut` tiles them as an ungrouped pass is, `hold` keeps
    them at frame 0.
    """
    frames = np.asarray(frames)
    if rest not in ("cut", "hold"):
        raise ValueError(f"rest is 'cut' or 'hold', not {rest!r}")
    for name, _, cycle in groups:
        if cycle is not None and (cycle < 2 or len(frames) % cycle):
            raise ValueError(f"group {name!r}: a cycle of {cycle} does not divide "
                             f"{len(frames)} frames")
    if additive:
        light = frames[..., :3].max(axis=3).astype(np.float32) * frames[..., 3] / 255
        frames = np.where((light.max(axis=0) > UNSEEN)[None, ..., None], frames, 0).astype(np.uint8)
    n, h, w, _ = frames.shape
    # Even dimensions keep every tile edge on a whole screen pixel at scale 0.5.
    H, W = h + h % 2, w + w % 2
    if (H, W) != (h, w):
        frames = np.pad(frames, ((0, 0), (0, H - h), (0, W - w), (0, 0)))
    core, delta = moving_mask(frames, strong=strong, floor=floor, near=near)
    band = 0 if additive else BAND
    tiles, seen = [], _comparable(frames, additive)

    def add(own, rect, cycle=None, extra={}):
        x0, y0, x1, y1 = rect
        mask = own[y0:y1, x0:x1]
        crops = np.where(mask[None, ..., None], frames[:, y0:y1, x0:x1], 0)
        drawn = np.where(mask[None, ..., None], seen[:, y0:y1, x0:x1], 0)
        keep, sequence = _unique(drawn[:cycle], DEDUPE)
        tiles.append({"rect": rect, "frames": [crops[k] for k in keep],
                      "sequence": sequence * (n // (cycle or n)), **extra})

    masks, outside = grouped(core, groups, band=band)
    loose = dilate(outside, band)
    for mask in masks:
        loose &= ~mask
    if rest == "hold":
        loose[:] = False
    if loose.any():
        for x0, y0, x1, y1 in tile_rects(loose, cell_distances(seen, loose)):
            add(loose, (x0, y0, min(x1, W), min(y1, H)))
    for (name, _, cycle), mask in zip(groups, masks):
        if not mask.any():
            continue
        ys, xs = np.nonzero(mask)
        rect = (int(xs.min()) // 2 * 2, int(ys.min()) // 2 * 2,
                (int(xs.max()) + 2) // 2 * 2, (int(ys.max()) + 2) // 2 * 2)
        add(mask, rect, cycle, {"name": name, "cycle": cycle or n,
                                "errors": cycle_errors(seen, mask, strong)})
    own = np.logical_or.reduce([loose, *masks])
    static = frames[0].copy()
    cleared = core & own
    if not additive:
        cleared |= own & (static[..., 3] < 255)
        if groups:
            # Movement that carries on past a layer's edge leaves no still pixels for the band, so
            # the held frame shows through there in place of a gap.
            edge = np.zeros_like(core)
            for mask in (*masks, loose):
                edge |= mask & dilate(core & ~mask, BAND)
            cleared &= ~(edge & (frames[..., 3] == 255).all(axis=0))
    static[cleared] = 0
    # An overlay whose every drawn pixel moves, such as steam, holds nothing, so it ships no
    # static layer: the engine would draw nothing from it.
    drawn = static.any(axis=2) if additive else static[..., 3] > 0
    if tiles and not drawn.any():
        static = None
    # Rebuild every frame the way the engine draws it and compare.
    error = np.zeros((H, W), np.float32)
    for k in range(n):
        recon = (np.zeros((H, W, 4), np.float32) if static is None
                 else static.astype(np.float32))
        for t in tiles:
            x0, y0, x1, y1 = t["rect"]
            crop = t["frames"][t["sequence"][k] - 1].astype(np.float32)
            under = recon[y0:y1, x0:x1]
            recon[y0:y1, x0:x1] = np.minimum(under + crop, 255) if additive else _over(crop, under)
        if additive:
            diff = np.abs(recon - frames[k])
        else:
            diff = np.abs(_premultiplied(recon) - _premultiplied(frames[k]))
        np.maximum(error, diff.max(axis=2), out=error)
    shipped = (0 if static is None else H * W) + sum(_area(t["rect"]) * len(t["frames"]) for t in tiles)
    held = core & ~own
    return {
        "held": held,
        "empty": [name for (name, _, _), mask in zip(groups, masks) if not mask.any()],
        "size": (W, H),
        "static": static,
        "tiles": tiles,
        "stats": {
            "moving_share": round(float(core.mean()), 4),
            "held_share": round(float(((delta > floor) & ~core).mean()), 4),
            "held_max": int(delta[~core].max()) if (~core).any() else 0,
            "held_moving": {"pixels": int((held & (delta > strong)).sum()),
                            "peak": int(delta[held].max(initial=0))},
            "error_max": round(float(error.max()), 2),
            "error_over_floor_share": round(float((error > floor + 0.5).mean()), 5),
            "pixel_frames": int(shipped),
            "unsplit_pixel_frames": int(h * w * n),
        },
    }

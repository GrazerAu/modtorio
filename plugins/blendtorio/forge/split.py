"""Split an animated pass into one held frame and animated tiles.

Runs in system Python with numpy. A building whose moving parts cover a small
share of its frame pays for every pixel on every frame when it ships as one
sheet. Factorio loads a layer of `frame_count = 1, repeat_count = n` once, and
loads a `frame_sequence` frame once however often it is referenced (2.1.23
`AnimationFrameSequence`). So the pass ships as:

  static  frame 0 with the moving pixels cleared, held for the whole cycle, or
          None when nothing in it would draw;
  tiles   disjoint rectangles over the moving pixels, each carrying only its
          unique frames, drawn over the static layer.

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
TILE_COST = 32 * 32 * 64            # pixel-frames one extra layer is worth
MAX_TILES = 32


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


def _grid_runs(mask: np.ndarray, grid: int) -> list[tuple[int, int, int, int]]:
    """Grid cells holding any masked pixel, merged into row runs stacked down."""
    h, w = mask.shape
    bh, bw = -(-h // grid), -(-w // grid)
    pad = np.zeros((bh * grid, bw * grid), bool)
    pad[:h, :w] = mask
    cells = pad.reshape(bh, grid, bw, grid).any(axis=(1, 3))
    open_runs: dict[tuple[int, int], int] = {}
    out = []
    for r in range(bh + 1):
        runs = set()
        if r < bh:
            c = 0
            while c < bw:
                if cells[r, c]:
                    s = c
                    while c < bw and cells[r, c]:
                        c += 1
                    runs.add((s, c))
                c += 1
        for span in [s for s in open_runs if s not in runs]:
            out.append((span[0], open_runs.pop(span), span[1], r))
        for span in runs:
            open_runs.setdefault(span, r)
    return [(x0 * grid, y0 * grid, x1 * grid, y1 * grid) for x0, y0, x1, y1 in out]


def tile_rects(mask: np.ndarray, frames: int, *, grid: int = GRID,
               tile_cost: int = TILE_COST, max_tiles: int = MAX_TILES):
    """Disjoint grid-aligned rectangles covering `mask`.

    Greedy: merge the pair whose union adds the least area, absorbing any
    rectangle the union overlaps, while that area costs no more pixel-frames
    than one layer is worth or the count is over `max_tiles`.
    """
    rects = _grid_runs(mask, grid)
    while len(rects) > 1:
        best = None
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                u, absorbed = _union(rects[i], rects[j]), {i, j}
                grew = True
                while grew:
                    grew = False
                    for k, r in enumerate(rects):
                        if k not in absorbed and _overlaps(u, r):
                            u, grew = _union(u, r), True
                            absorbed.add(k)
                cost = _area(u) - sum(_area(rects[k]) for k in absorbed)
                if best is None or cost < best[0]:
                    best = (cost, absorbed, u)
        cost, absorbed, u = best
        if cost * frames > tile_cost and len(rects) <= max_tiles:
            break
        rects = [r for k, r in enumerate(rects) if k not in absorbed] + [u]
    return sorted(rects, key=lambda r: (r[1], r[0]))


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


def split(frames: list[np.ndarray] | np.ndarray, *, additive: bool,
          strong: int = STRONG, floor: int = FLOOR, near: int = NEAR) -> dict:
    """The static frame, the tiles and the reconstruction error of one pass."""
    frames = np.asarray(frames)
    n, h, w, _ = frames.shape
    # Even dimensions keep every tile edge on a whole screen pixel at scale 0.5.
    H, W = h + h % 2, w + w % 2
    if (H, W) != (h, w):
        frames = np.pad(frames, ((0, 0), (0, H - h), (0, W - w), (0, 0)))
    core, delta = moving_mask(frames, strong=strong, floor=floor, near=near)
    own = core if additive else dilate(core, BAND)
    static = frames[0].copy()
    cleared = core if additive else core | (own & (static[..., 3] < 255))
    static[cleared] = 0
    tiles = []
    for x0, y0, x1, y1 in tile_rects(own, n):
        x1, y1 = min(x1, W), min(y1, H)
        crops = frames[:, y0:y1, x0:x1].copy()
        crops[:, ~own[y0:y1, x0:x1]] = 0
        keep, sequence = _unique(crops, floor)
        tiles.append({"rect": (x0, y0, x1, y1), "frames": [crops[k] for k in keep],
                      "sequence": sequence})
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
    return {
        "size": (W, H),
        "static": static,
        "tiles": tiles,
        "stats": {
            "moving_share": round(float(core.mean()), 4),
            "held_share": round(float(((delta > floor) & ~core).mean()), 4),
            "held_max": int(delta[~core].max()) if (~core).any() else 0,
            "error_max": round(float(error.max()), 2),
            "error_over_floor_share": round(float((error > floor + 0.5).mean()), 5),
            "pixel_frames": int(shipped),
            "unsplit_pixel_frames": int(h * w * n),
        },
    }

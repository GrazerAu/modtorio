"""The shadow a split-out mechanism casts on its held body, as black in the mechanism layer.

A build that ships its moving parts as a layer over one held body frame (`pass_frames`) loses the
shadow they throw on the body. `EntitySpec.carried_shadow` renders the raw pass `RECEIVED`: the
body on every mechanism frame, the mechanism's members unseen but casting. Pack takes each frame's
darkening against the held body, cleans it here, and lays it as black under the frame's moving
parts. Under the engine's normal blend (`Result = Active_RGB + Background_RGB * (1 - Active_Alpha)`)
black at alpha `s` scales what lies below by `1 - s`.

Cleaning keeps thin shadows. A patch is judged over screen and time, as one component of the loop,
so a rope's shadow of a few pixels a frame survives; and a pixel holds its value only while it
changes by `hold` or less, so render noise does not store a frame the split could share.
"""
from __future__ import annotations

import numpy as np

LUMA = np.array([0.2126, 0.7152, 0.0722])


def darkening(received: np.ndarray, held: np.ndarray) -> np.ndarray:
    """Alpha of black that turns `held` into `received` (RGBA uint8), where `held` is opaque body.
    Brightening is dropped, and so is a body under 8 codes, where one code of render noise is a
    large share of the colour."""
    lr, lh = received[..., :3] / 255.0 @ LUMA, held[..., :3] / 255.0 @ LUMA
    body = (held[..., 3] > 252) & (lh > 8 / 255)
    return np.clip(np.where(body, 1.0 - lr / np.maximum(lh, 1e-3), 0.0), 0.0, 1.0).astype(np.float32)


def _runs(mask: np.ndarray):
    """Per-row runs of `mask` (frames, rows, columns): row index, first and one-past-last column."""
    n, h, w = mask.shape
    flat = np.zeros((n * h, w + 2), bool)
    flat[:, 1:-1] = mask.reshape(n * h, w)
    edges = np.flatnonzero(flat.ravel()[1:] != flat.ravel()[:-1]) + 1
    # every row begins and ends False, so edges alternate start and end within a row
    starts, ends = edges[::2], edges[1::2]
    row = starts // (w + 2)
    return row, starts - row * (w + 2) - 1, ends - row * (w + 2) - 1


def _components(mask: np.ndarray):
    """The runs of `mask` and the component each belongs to, in 26-connectivity; the loop's last
    frame adjoins its first."""
    n, h, w = mask.shape
    row, a, b = _runs(mask)
    count = len(row)
    frame, y = row // h, row % h
    first = np.searchsorted(row, np.arange(n * h + 1))
    pairs = []
    for dt, dy in ((0, 1), (1, -1), (1, 0), (1, 1)):
        oy = y + dy
        inside = np.flatnonzero((oy >= 0) & (oy < h))
        other = ((frame[inside] + dt) % n) * h + oy[inside]
        # Runs of one row are sorted and disjoint: those touching [a-1, b+1) are contiguous.
        offset = row.astype(np.int64) * (w + 4)
        lo = np.searchsorted(offset + b, other.astype(np.int64) * (w + 4) + a[inside], "left")
        hi = np.searchsorted(offset + a, other.astype(np.int64) * (w + 4) + b[inside], "right")
        lo = np.maximum(lo, first[other])
        hi = np.minimum(hi, first[other + 1])
        size = np.maximum(hi - lo, 0)
        mine = np.repeat(inside, size)
        start = np.repeat(lo - np.concatenate([[0], np.cumsum(size)[:-1]]), size)
        pairs.append(np.stack([mine, start + np.arange(size.sum())]))
    u, v = np.concatenate(pairs, axis=1) if pairs else np.zeros((2, 0), int)
    label = np.arange(count)
    while True:
        low = np.minimum(label[u], label[v])
        new = label.copy()
        np.minimum.at(new, label[u], low)
        np.minimum.at(new, label[v], low)
        new = new[new]
        while True:
            jump = new[new]
            if np.array_equal(jump, new):
                break
            new = jump
        if np.array_equal(new, label):
            return row, a, b, label
        label = new


def clean(s: np.ndarray, seed: float, grow: float, voxels: int, hold: float) -> np.ndarray:
    """The cast shadow in `s` (frames, rows, columns): components at or above `grow` that hold at
    least `voxels` pixels at or above `seed` over the loop, each pixel steady within `hold`."""
    n, h, w = s.shape
    row, a, b, label = _components(s >= grow)
    strong = np.concatenate([np.zeros((n * h, 1), np.int32),
                             np.cumsum((s >= seed).reshape(n * h, w), axis=1, dtype=np.int32)], axis=1)
    per_run = strong[row, b] - strong[row, a]
    total = np.bincount(label, per_run, minlength=len(row)) if len(row) else np.zeros(0)
    edge = np.zeros((n * h, w + 1), np.int8)
    kept = total[label] >= voxels if len(row) else np.zeros(0, bool)
    np.add.at(edge, (row[kept], a[kept]), 1)
    np.add.at(edge, (row[kept], b[kept]), -1)
    keep = np.cumsum(edge, axis=1, dtype=np.int8)[:, :w].reshape(n, h, w) > 0
    out = np.where(keep, s, 0.0)
    prev = out[-1].copy()
    source = out
    out = np.empty_like(source)
    for _ in range(8):  # each lap starts where the last ended, until the loop closes
        seam = prev
        for i in range(n):
            prev = np.where(np.abs(source[i] - prev) <= hold, prev, source[i])
            out[i] = prev
        if np.array_equal(prev, seam):
            break
    return out


def merge(mechanism: np.ndarray, s: np.ndarray) -> np.ndarray:
    """One mechanism frame (straight-alpha RGBA uint8) over black at alpha `s`."""
    m = mechanism / 255.0
    a = m[..., 3]
    alpha = a + s * (1.0 - a)
    rgb = m[..., :3] * a[..., None] / np.maximum(alpha, 1e-6)[..., None]
    out = np.concatenate([rgb, alpha[..., None]], axis=-1)
    return np.round(out * 255).astype(np.uint8)

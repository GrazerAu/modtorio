"""Where a heavy copper pipe comes to rest between two fixed ends, for `forge.bl.kit.riveted_pipe`. Numpy only.

The pipe is pulled tight past the points it must go round, then let go with a little spare length. It drops until something
carries it and lies against what it goes round. It bends freely up to its least radius and is made stiffer only where a bend is
sharper than that, so the rest of it still sags. Lengths are in tiles."""
from __future__ import annotations

import numpy as np

STEP = 0.035                   # between two points of a pipe 0.20 across or more; a thinner one takes shorter steps
DROP = 0.010                   # how far gravity moves a free point in one step
LIMP = 1.15                    # the pipe's own stiffness: the bend, over the least radius, that its weight alone gives it
KNOTS = 64                     # places along the pipe where it can be stiffened
ROUNDS, FIRST, STEPS = 16, 500, 160
PAID_OUT = 200, 30             # steps over which the first round, and each later one, gives the pipe its spare length
FAR = 5                        # a way this many times longer than the one the caller drew is no way at all
STILL = 6e-4                   # a pipe that moves less than this in a step has come to rest


def _length(p):
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def _spread(p, n):
    """`n` points at even distances along `p`."""
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    x = np.linspace(0, s[-1], n)
    return np.stack([np.interp(x, s, p[:, i]) for i in range(3)], 1)


def _sharpness(p, over):
    """One over the bend radius at each point, averaged over the length `over`."""
    d = np.diff(p, axis=0)
    w = np.linalg.norm(d, axis=1)
    d /= w[:, None]
    c = np.r_[0, np.linalg.norm(np.diff(d, axis=0), axis=1) / ((w[1:] + w[:-1]) / 2), 0]
    m = 2 * max(1, int(round(over / w.mean() / 2))) + 1
    return np.convolve(np.pad(c, m // 2, "edge"), np.ones(m) / m, "valid")


def _rod(n, length, stiffness, held):
    """How a stiff rod of `n` points shares out one step's push, as a matrix. Its `held` first and last points do not move."""
    bend = np.zeros((n, n))
    for i in range(1, n - 1):
        bend[i, i - 1:i + 2] = 1, -2, 1
    m = np.eye(n) + bend.T @ ((stiffness / length ** 4)[:, None] * bend)
    ends = [*range(held), *range(n - held, n)]
    m[ends] = np.eye(n)[ends]
    m = np.linalg.inv(m)
    free = m.copy()
    free[ends], free[:, ends] = 0, 0
    return m, free


def _hold(p, length, free, touching, times):
    """`p` with every step at its own length and every point that has sunk into something pushed out of it. Both are solved
    together and move the pipe as a rod, so it neither kinks at its ends nor gives way where it is carried. `touching(p)` gives
    the sunk points: their numbers, which way is out for each, and how deep."""
    at, way, deep = touching(p)
    level = (way * p[at]).sum(1) + deep
    e = free[1:] - free[:-1]
    steps, m = e[:, 1:] - e[:, :-1], len(p) - 1
    for _ in range(times):
        d = np.diff(p, axis=0)
        wrong = ((d * d).sum(1) - length * length) / 2
        inner = (d @ d.T) * steps + np.eye(m) * 1e-10
        while True:
            c = len(at)
            x = np.empty((m + c, m + c))
            x[:m, :m] = inner
            x[:m, m:] = (d @ way.T) * e[:, at]
            x[m:, :m] = x[:m, m:].T
            x[m:, m:] = (way @ way.T) * free[np.ix_(at, at)] + np.eye(c) * 1e-6
            x = np.linalg.solve(x, np.r_[wrong, (way * p[at]).sum(1) - level])
            held_down = x[m:] > 0                                               # a thing carries the pipe and never holds it down
            if not held_down.any():
                break
            at, way, level = at[~held_down], way[~held_down], level[~held_down]
        push = np.zeros_like(p)
        push[1:] += x[:m, None] * d
        push[:-1] -= x[:m, None] * d
        np.add.at(push, at, x[m:, None] * way)
        p = p - free @ push
    return p


def settle(start, out, end, into, *, gap, bend_r, over, stub, nearest=None, via=(), slack=0.06, floor=None, step=STEP):
    """The centreline of a pipe at rest, as evenly spaced points from `start` to `end`, and its sharpest bend, as `bend_r` over
    that bend's radius: over 1 it is sharper than asked. Raises ValueError when it finds no way.

    It leaves `start` along `out` and arrives at `end` along `into`. `nearest(point, reach)` gives the closest (point, outward
    normal, distance) on what stands in its way, or None. The centreline keeps `gap` from that and from the level `floor`.
    `slack` is the spare length over the tightest path, and `stub` the straight pipe at each end."""
    start, end = np.array(start, float), np.array(end, float)
    out, into = (np.array(v, float) / np.linalg.norm(v) for v in (out, into))

    def ends(p, length):
        for i in range(int(stub / length) + 2):
            p[i], p[-1 - i] = start + out * length * i, end - into * length * i
        return p

    def clear(p):
        for at, way, deep in zip(*touching(p)):
            p[at] += way * deep

    def touching(p):
        """The points of `p` closer than `gap` to a thing or the ground: their numbers, the way out and how deep."""
        rows, held = [], max(int(stub / np.linalg.norm(p[1] - p[0])) + 2, int(1.25 * gap / np.linalg.norm(p[1] - p[0])) + 1)
        for i in range(held, len(p) - held):
            hit = nearest(p[i], 2 * gap) if nearest else None
            if hit is not None:
                q, n, far = hit
                away = p[i] - q
                inside = away @ n < 0
                if inside or far < gap:
                    rows.append((i, n if inside or far < 1e-5 else away / far, gap + far if inside else gap - far))
            if floor is not None and p[i][2] < floor + gap:
                rows.append((i, (0.0, 0.0, 1.0), floor + gap - p[i][2]))
        return (np.array([r[0] for r in rows], int), np.array([r[1] for r in rows], float).reshape(-1, 3), np.array([r[2] for r in rows], float))

    p = np.array([start, start + out * (stub + 0.02), *(np.array(v, float) for v in via), end - into * (stub + 0.02), end])
    longest = FAR * _length(p)
    for k in range(500):                                                        # pull it tight
        if not _length(p) < longest:
            raise ValueError("it finds no way through")
        n = max(24, int(round(_length(p) / step)) + 1)
        p = ends(_spread(p, n), _length(p) / (n - 1))
        p[1:-1] += 0.45 * (p[:-2] + p[2:] - 2 * p[1:-1])
        if k % 2:
            clear(p)
    length = _length(p) * (1 + slack)
    stiff, knots = np.full(KNOTS, (LIMP * bend_r) ** 3), np.linspace(0, 1, KNOTS)
    best = None
    for go in range(ROUNDS):                                                    # let it go
        n = int(round(length / step)) + 1
        each, held, at = length / (n - 1), int(stub / (length / (n - 1))) + 2, np.linspace(0, 1, n)
        p = _spread(p, n)
        was, out_by = _length(p) / (n - 1), PAID_OUT[go > 0]
        rod, free = _rod(n, each, DROP * np.interp(at, knots, stiff), held)
        for k in range(STEPS if go else FIRST):
            now = was + (each - was) * min(1, (k + 1) / out_by) ** 2            # all at once it would jump through what is below it
            before, p = p, ends(p.copy(), now)
            p[held:n - held, 2] -= DROP
            p = _hold(rod @ p, now, free, touching, 2)
            if k > out_by + 30 and np.abs(p - before).max() < STILL:
                break
        sharp = _sharpness(p, over) * bend_r
        if best is None or sharp.max() < best[0]:
            best = float(sharp.max()), p
        if best[0] <= 1.06:
            break
        stiff *= np.clip(np.interp(knots, at, sharp), 0.97, 1.6) ** 1.6         # stiffer at the sharp bend alone
        length *= 1.003
    return best[1], best[0]


def _along(p):
    """The last point of `p` that still lies on the straight line its first step starts."""
    d = (p[1] - p[0]) / np.linalg.norm(p[1] - p[0])
    off = p - p[0]
    away = np.nonzero(np.linalg.norm(off - np.outer(off @ d, d), axis=1) > 0.003)[0]
    return int(away[0]) - 1 if len(away) else len(p) - 1


def joints(p, *, turn, piece):
    """Where to cut the settled pipe `p`: a piece is `piece` long where it runs straight and shorter where it turns, so that no
    joint turns it by much more than `turn` radians. The first and the last piece lie dead straight, along their ports."""
    n, first, last = len(p), _along(p), _along(p[::-1])
    parts = [p[:first + 1], p[first:n - last], p[n - 1 - last:]] if first + last < n - 1 else [p]
    cuts = []
    for part, bends in zip(parts, (False, True, False) if len(parts) == 3 else (False,)):
        d = np.diff(part, axis=0)
        w = np.linalg.norm(d, axis=1)
        d /= w[:, None]
        bend = np.r_[0, np.arccos(np.clip((d[1:] * d[:-1]).sum(1), -1, 1)), 0] if bends else np.zeros(len(part))
        need, far = np.r_[0, np.cumsum(np.maximum(w / piece, (bend[1:] + bend[:-1]) / 2 / turn))], np.r_[0, np.cumsum(w)]
        x = np.interp(np.linspace(0, need[-1], max(1, int(np.ceil(need[-1] - 0.05))) + 1), need, far)
        cuts.append(np.stack([np.interp(x, far, part[:, i]) for i in range(3)], 1))
    for q, way in ((cuts[0], p[1] - p[0]), (cuts[-1], p[-2] - p[-1])) if len(parts) == 3 else ():
        way = way / np.linalg.norm(way)
        at = p[0] if q is cuts[0] else p[-1]
        q[:] = at + np.outer((q - at) @ way, way)
    if len(parts) == 3:
        cuts[1][0], cuts[1][-1] = cuts[0][-1], cuts[2][0]
    return np.concatenate([cuts[0], *(c[1:] for c in cuts[1:])])

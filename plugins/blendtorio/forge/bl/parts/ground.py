"""Ground: what lies loose on the ground beside a building.

A deposit is a **detachable object** in `skills/forge-model/SKILL.md`'s sense: a smear of fines
under a ladder or a mound of spill at a bin's foot reads no datum of the building beside it,
only where it lies. Its first consumer is a stone crusher's pass 06, whose ladder smear and
bay-foot mound are both `deposit`.

**Its edge never runs straight.** The outline is an ellipse pushed out by a few low lobes, so
the plan edge wanders, and the deposit is fitted inside the footprint (`limit`) rather than
clamped to it: a clamped vertex lies on the footprint's edge, and a row of them is a ruled line
at game size. A flat smear's own edge is then dissolved by its material, from the `cover`
attribute, so it feathers into the ground under it instead of stopping on its outline.

The outline arithmetic (`deposit_rings`) is pure Python, so `tests/test_ground.py` checks it in
system Python; `deposit` imports `bmesh` inside its body, as `masonry`'s geometry does.
"""

from __future__ import annotations

import random
from math import cos, sin, tau


def _smooth(e0: float, e1: float, x: float) -> float:
    t = min(max((x - e0) / (e1 - e0), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)


def deposit_rings(centre, ax_u, ax_v, half_u: float, half_v: float, *, lobes=(), seed: int = 0,
                  rings: int = 6, ring_n: int = 36, height=None, lift: float = 0.003):
    """The hub and `rings` rings of `ring_n` points of a deposit, outermost last, as
    `[(x, y, z, inset)]` in the order `deposit` makes its vertices. `inset` is each point's
    distance in from the outline, along its own spoke. `centre`, `ax_u` and `ax_v` are plan
    points and unit directions (only x and y are read); the outline is the ellipse of half-axes
    `half_u` along `ax_u` and `half_v` along `ax_v`, its radius scaled by
    `1 + sum(amplitude * sin(frequency * angle + phase))` over `lobes` [(amplitude, frequency)],
    the phases drawn from `seed`. Flat at `lift` above the ground, or a dome `height(f)` high at
    fraction `f` of the way out."""
    rnd = random.Random(seed)
    phase = [rnd.uniform(0.0, tau) for _ in lobes]
    z = (lambda f: lift) if height is None else height
    cx, cy = centre[0], centre[1]
    pts = [(cx, cy, z(0.0), min(half_u, half_v))]
    for i in range(1, rings + 1):
        f = i / rings
        for k in range(ring_n):
            a = tau * k / ring_n
            lobe = 1.0 + sum(amp * sin(n * a + ph) for (amp, n), ph in zip(lobes, phase))
            dx = (ax_u[0] * (half_u * cos(a)) + ax_v[0] * (half_v * sin(a))) * lobe
            dy = (ax_u[1] * (half_u * cos(a)) + ax_v[1] * (half_v * sin(a))) * lobe
            pts.append((cx + dx * f, cy + dy * f, z(f), (dx * dx + dy * dy) ** 0.5 * (1.0 - f)))
    return pts


def overreach(pts, limit: float) -> float:
    """How far the furthest point of `pts` lies outside the square of half-side `limit` about
    the origin, or 0 inside it."""
    return max(0.0, max(max(abs(p[0]), abs(p[1])) for p in pts) - limit)


def deposit(centre, ax_u, ax_v, half_u: float, half_v: float, *, lobes=(), seed: int = 0,
            rings: int = 6, ring_n: int = 36, height=None, lift: float = 0.003, cover: str | None = None,
            feather: float = 0.08, limit: float | None = None):
    """Loose stuff lying on the ground (spilled fines, dust, ash, product or spoil) as a new
    bmesh the caller emits with `bm.emit`: a lobed flat smear, or with `height` a low mound or
    heap. Outlined as `deposit_rings` says, its hub fanned to the first ring and each ring bridged
    to the next by quads.

    `cover` names a point attribute written 0 on the outline and rising to 1 `feather` in, for
    the material to dissolve the edge by (alpha, or a mix into the ground's colour) and break
    with noise. `limit` is the footprint's half-side about the origin: a deposit reaching past
    it is refused, never clamped, so size or move it to fit."""
    import bmesh

    pts = deposit_rings(centre, ax_u, ax_v, half_u, half_v, lobes=lobes, seed=seed, rings=rings,
                        ring_n=ring_n, height=height, lift=lift)
    if limit is not None and overreach(pts, limit) > 0.0:
        raise ValueError(f"the deposit crosses the footprint by {overreach(pts, limit):.3f}")
    b = bmesh.new()
    layer = b.verts.layers.float.new(cover) if cover else None
    vs = []
    for x, y, zz, inset in pts:
        v = b.verts.new((x, y, zz))
        if layer is not None:
            v[layer] = _smooth(0.0, feather, inset)
        vs.append(v)
    hub = vs[0]
    for i in range(rings):
        ring = vs[1 + i * ring_n:1 + (i + 1) * ring_n]
        if i == 0:
            for k in range(ring_n):
                b.faces.new((hub, ring[k], ring[(k + 1) % ring_n]))
        else:
            prev = vs[1 + (i - 1) * ring_n:1 + i * ring_n]
            for k in range(ring_n):
                k1 = (k + 1) % ring_n
                b.faces.new((prev[k], ring[k], ring[k1], prev[k1]))
    return b

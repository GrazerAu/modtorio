"""UV parameterisation for photo (image) PBR -- the arithmetic half.

Pure Python, **no bpy and no mathutils**, for the reason `forge.contract` and
`forge.gear` are: Blender's interpreter owns the mesh, system Python owns the
test suite, and a UV rule nobody can test is a rule that drifts. `forge/bl/bm.py`
holds the bmesh plumbing and calls in here for every number.

Two parameterisations live here, one per mechanism in
`skills/forge/references/model-materials.md`:

* `sweep_uvs` + `ring_cap_uv` -- a lofted tube on a **curving** path
  (`bm.loft_shells(uv_scale=...)`);
* `member_axes` + `member_face_uv` -- a **straight** member (`bm.uv_member`).

Both work in world arclength/units and bake the scale into the UVs, so the
material reads the mesh's UV layer flat and one shared material serves every
member.
"""

from __future__ import annotations

from math import sqrt

Point = "tuple[float, float, float]"


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(a):
    return sqrt(_dot(a, a))


def _unit(a, fallback=(1.0, 0.0, 0.0)):
    n = _length(a)
    if n < 1e-12:
        return fallback
    return (a[0] / n, a[1] / n, a[2] / n)


# ---------------------------------------------------------------------------
# A swept member -- rings along a curving path
# ---------------------------------------------------------------------------


def sweep_uvs(rings, *, closed: bool = True):
    """`(upos, vpos)` for a stack of equal-length rings, in world arclength.

    `rings` is the sweep's own ring stack, in order along the sweep; every ring
    has the same point count `n`. The return is per ring:

    * `vpos[i]` -- ONE v per ring: **v runs along the sweep**, as the
      cumulative arclength through the ring CENTROIDS. It is uniform on a
      straight sweep and only approximately uniform on a bend, because there
      the outer longitudinal edges are longer than the centreline and the inner
      ones shorter: measured on the skiff's hull, 0.580 to 0.876 repeats per
      tile against an authored 0.700 (0.83x to 1.25x). Say that rather than
      claim uniformity -- and **do not "fix" it by giving each longitudinal
      edge chain its own arclength**. That was built and measured: it makes
      every edge exactly 0.700, and in exchange the rings stop being iso-v
      lines, so a tapering ring's u drift multiplies the new v shear and the UV
      **area** ratio on the same hull runs 0.013 to 1.229 against a nominal
      0.490 (a 97x spread, against 1.53x here). Smearing a face to a fiftieth
      of its texture area is a worse defect than 1.25x density, so the ring
      stays flat in UV.
    * `upos[i][k]` -- **u runs around the ring**. On a `closed` ring it is
      *folded*: it climbs the arclength to the far side of the ring and comes
      back down to zero, so `upos[i][0] == upos[i][n] == 0` and the two faces
      that meet at the closing edge sample the SAME image column. Plain
      cumulative arclength does not: it leaves `perimeter * scale` against
      `0`, which is a visible discontinuity unless the scaled perimeter happens
      to be a whole number of repeats (measured at 0.493 repeats on a skiff
      waist bundle -- half an image out).

      `upos[i]` has `n + 1` entries when `closed`, the last being the wrap back
      to vertex 0; `n` entries when not, where there is no closing edge and u is
      plain cumulative arclength.

    **What the fold costs, and why it is preferred to quantising.** The image is
    mirrored across the two lines where u turns round -- invisible on a stalk,
    grain or lay map, whose subject runs along v -- and the two halves' u
    densities differ by the ratio of the two half-perimeters, which is exactly
    1 on a regular ring and small on an irregular one. The alternative fix,
    snapping each ring's scaled perimeter to a whole number of repeats, keeps
    the image unmirrored but takes the density with it: measured on the skiff,
    a bundle's girth carries 0.493 repeats at the authored scale, so the
    nearest legal value is 1 and u density would go from 0.70 to 1.42 repeats
    per tile at the waist and 7.3 at the horn tips -- a 10x breach of the
    corpus's own frequency ceiling. Uniform density is worth two mirror lines.
    """
    rings = [list(r) for r in rings]
    if len(rings) < 2:
        raise ValueError("a sweep needs at least two rings")
    n = len(rings[0])
    if any(len(r) != n for r in rings):
        raise ValueError("every ring must have the same number of points")
    if n < 2:
        raise ValueError("a ring needs at least two points")

    vpos = [[0.0] * n]
    for a, b in zip(rings, rings[1:]):
        prev = vpos[-1]
        vpos.append([prev[k] + _length(_sub(b[k], a[k])) for k in range(n)])

    upos = [_ring_u(r, closed=closed) for r in rings]
    return upos, vpos


def _ring_u(ring, *, closed: bool):
    n = len(ring)
    span = n if closed else n - 1
    cu = [0.0]
    for k in range(span):
        cu.append(cu[-1] + _length(_sub(ring[(k + 1) % n], ring[k])))
    if not closed:
        return cu
    total = cu[-1]
    if total < 1e-12:
        return [0.0] * (n + 1)
    # Fold at the vertex nearest the far side, never at an end: a fold ON
    # vertex 0 or vertex n would collapse one half of the ring to zero width.
    mid = min(range(1, n), key=lambda k: abs(cu[k] - 0.5 * total))
    head, tail = cu[mid], total - cu[mid]
    if tail < 1e-12:
        return cu[:mid + 1] + [head] * (n - mid)
    return [cu[k] if k <= mid else head * (total - cu[k]) / tail
            for k in range(n + 1)]


def ring_cap_uv(ring):
    """`[(u, v), ...]` for one end cap: the ring's own points in its own plane.

    Honest end grain, as `member_face_uv` gives a squared member's cap. The
    plane comes from **Newell's normal**, which is robust for the slightly
    non-planar end ring a tapered sweep produces, and the first axis is the
    direction of the ring's own first point, so a cap is oriented by the sweep
    rather than by the world.
    """
    pts = [tuple(float(c) for c in p) for p in ring]
    n = len(pts)
    centre = (sum(p[0] for p in pts) / n,
              sum(p[1] for p in pts) / n,
              sum(p[2] for p in pts) / n)
    nx = ny = nz = 0.0
    for p, q in zip(pts, pts[1:] + pts[:1]):
        nx += (p[1] - q[1]) * (p[2] + q[2])
        ny += (p[2] - q[2]) * (p[0] + q[0])
        nz += (p[0] - q[0]) * (p[1] + q[1])
    nrm = _unit((nx, ny, nz), fallback=(0.0, 0.0, 1.0))
    e1 = _sub(pts[0], centre)
    e1 = _sub(e1, tuple(nrm[i] * _dot(e1, nrm) for i in range(3)))
    e1 = _unit(e1)
    e2 = _cross(nrm, e1)
    return [(_dot(_sub(p, centre), e1), _dot(_sub(p, centre), e2)) for p in pts]


# ---------------------------------------------------------------------------
# A straight member
# ---------------------------------------------------------------------------


def member_axes(axis):
    """`(a, b, c)`: the member's long axis and two cross-axes, orthonormal.

    `axis` is **measured per member, never assumed** -- the noria spoke lesson,
    in image space. The `up` reference swaps away from z for a near-vertical
    member, which is the one case where the cross product degenerates.
    """
    a = _unit(axis)
    up = (0.0, 0.0, 1.0)
    if abs(_dot(a, up)) > 0.9:
        up = (1.0, 0.0, 0.0)
    b = _unit(_cross(a, up))
    c = _unit(_cross(a, b))
    return a, b, c


def member_face_uv(pos, normal, axes, *, scale: float = 1.0, grain: str = "v"):
    """`(u, v)` for one vertex of one face of a straight member.

    Side faces get the grain along the member (`v = p.a` by default) and `u`
    from whichever cross-axis lies in the face plane. End caps -- `|n.a| > 0.7`
    -- get `u, v = p.b, p.c`, which is honest end grain rather than a smeared
    continuation of the side.
    """
    a, b, c = axes
    perp = b if abs(_dot(normal, b)) < abs(_dot(normal, c)) else c
    if abs(_dot(normal, a)) > 0.7:
        return _dot(pos, b) * scale, _dot(pos, c) * scale
    if grain == "v":
        return _dot(pos, perp) * scale, _dot(pos, a) * scale
    return _dot(pos, a) * scale, _dot(pos, perp) * scale

"""Pipework: a swept pipe run made up as riveted lengths.

A long copper or iron run was never one piece. It was rolled sheet in lengths
of a metre or so, each closed by a riveted seam and lapped into the next under
a riveted collar. Built as one smooth sweep, it reads as plastic tube at any
size. `riveted_run` splits an existing sweep into lengths and dresses the
joints. Each length stays a separate closed solid so it can carry its own tone
and its own top edge for runoff.

The module is split like `masonry`:

* the arithmetic (`sweep_stations`, `arc_lengths`, `joint_size`, `lap_ring`,
  `occupied`, `project`, `plan_cuts`) is pure Python and imports nothing, so `tests/test_pipework.py`
  checks it without Blender;
* the geometry imports `bmesh`, `mathutils` and `..bm` inside the functions.

`riveted_run` takes `tag=(material, form)`, normally `("copper", "pipe")`. Under active
construction rules it sizes the collar and the rivet ring from them and refuses a pipe whose form
allows no rivets: a lead run joins by wiped joints (`leadwork`), never rivets (K7).
"""

from __future__ import annotations

from bisect import bisect_right
from math import ceil, cos, pi, radians, sin, sqrt, tau
from zlib import crc32


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _mul(a, k):
    return tuple(x * k for x in a)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(a):
    return sqrt(_dot(a, a))


def _unit(a):
    return _mul(a, 1.0 / _length(a))


def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _mean(points):
    return _mul(tuple(map(sum, zip(*points))), 1.0 / len(points))


# ---------------------------------------------------------------- arithmetic

def sweep_stations(coords, sides: int, *, tol: float = 1e-3):
    """Stations of a pipe written ring by ring.

    `coords` holds, for each station along the run, `sides` outer points and
    then `sides` inner points: the layout the retort's `pipe()` writes. Returns
    `[(centre, outer_ring, inner_ring)]` in run order. Raises ValueError for
    any other vertex order, such as a booleaned or remeshed pipe, rather than
    guessing a centreline.
    """
    stride = 2 * sides
    if len(coords) < 2 * stride or len(coords) % stride:
        raise ValueError(f"{len(coords)} vertices is not a whole number of "
                         f"{sides}-sided stations")
    stations = []
    for k in range(0, len(coords), stride):
        outer = [tuple(c) for c in coords[k:k + sides]]
        inner = [tuple(c) for c in coords[k + sides:k + stride]]
        centre = _mean(outer)
        if _length(_sub(_mean(inner), centre)) > tol:
            raise ValueError(f"station {k // stride}: rings are not concentric")
        radii = []
        for ring in (outer, inner):
            r = [_length(_sub(p, centre)) for p in ring]
            if max(r) - min(r) > tol:
                raise ValueError(f"station {k // stride} is not a ring")
            radii.append(sum(r) / sides)
        if radii[1] >= radii[0]:
            raise ValueError(f"station {k // stride}: inner ring is not inside")
        stations.append((centre, outer, inner))
    return stations


def arc_lengths(centres):
    """Cumulative distance along a polyline, one value per point."""
    s = [0.0]
    for a, b in zip(centres, centres[1:]):
        s.append(s[-1] + _length(_sub(b, a)))
    return s


def joint_size(r_outer: float) -> dict:
    """Collar, rivet and lap seam sizes for a pipe of outer radius `r_outer`.

    Sized to read at 32 px per tile: a 0.2 m pipe gets a collar about 7 cm
    wide and 1.5 cm proud, and a seam overlap 7 cm wide whose edge stands
    5 mm proud. Rivet heads are 0.3 of their diameter high.
    """
    rivet_r = 0.008 + 0.03 * r_outer
    return {
        "width": 0.05 + 0.12 * r_outer,
        "proud": max(0.010, 0.07 * r_outer),
        "rivets": 8 if r_outer < 0.15 else 10,
        "rivet_r": rivet_r,
        "pitch": 0.10 + 0.15 * r_outer,
        "lap_width": 5.0 * rivet_r,
        "lap_rise": max(0.004, 0.025 * r_outer),
    }


def _lap_height(u):
    """Smoothstep: the overlap eases onto the pipe with no crease."""
    return u * u * (3.0 - 2.0 * u)


def lap_ring(r: float, rise: float, width: float, sides: int):
    """Outer ring of a length rolled with a lap seam, as `(angle, radius)`.

    Angle 0 is the seam. The sheet's outer edge lies over its inner edge for
    `width` metres of arc: it stands `rise` proud at the seam and eases down
    onto the pipe across the overlap. The ring runs once round, from the top
    of that edge to the foot of the step just short of a full turn, so the
    face closing the ring is the step itself.
    """
    lap = width / r
    step = tau / sides
    ring = [(lap * k / 4, r + rise * _lap_height(1.0 - k / 4)) for k in range(5)]
    ring += [(step * j, r) for j in range(1, sides) if step * j > lap + step / 4]
    ring.append((tau - 0.5 * rise / r, r))
    return ring


def occupied(centres, boxes, reach: float, *, step: float = 0.02):
    """Arc-length intervals of a run whose cross-section meets a box.

    `boxes` are axis-aligned `((min xyz), (max xyz))` bounds of clamps,
    supports and brackets: places a collar must not land. Each box is measured
    in the run's own frame. The cross-section at a point meets it when the box
    spans that point along the run and comes within `reach` of the centre
    across it, so a clamp reserves its own width along the run, not `reach`.
    """
    s = arc_lengths(centres)
    out = []
    for lo, hi in boxes:
        corners = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
                   for z in (lo[2], hi[2])]
        hits = []
        for a, b, sa, sb in zip(centres, centres[1:], s, s[1:]):
            t = _unit(_sub(b, a))
            u = _radial(t, (0.0, 0.0, 1.0))
            v = _cross(t, u)
            n = max(1, ceil((sb - sa) / step))
            for i in range(n + 1):
                p = _lerp(a, b, i / n)
                rel = [_sub(c, p) for c in corners]
                along = [_dot(r, t) for r in rel]
                if not min(along) <= 0.0 <= max(along):
                    continue
                gap = [max(min(q) - 0.0, 0.0 - max(q), 0.0)
                       for q in ([_dot(r, u) for r in rel], [_dot(r, v) for r in rel])]
                if _length(gap) <= reach:
                    hits.append(sa + (sb - sa) * i / n)
        if hits:
            out.append((min(hits), max(hits)))
    return out


def project(centres, point):
    """Arc length of the point on a polyline nearest `point`."""
    s = arc_lengths(centres)
    best = None
    for a, b, sa, sb in zip(centres, centres[1:], s, s[1:]):
        ab = _sub(b, a)
        f = min(max(_dot(_sub(point, a), ab) / _dot(ab, ab), 0.0), 1.0)
        d = _length(_sub(point, _lerp(a, b, f)))
        if best is None or d < best[0]:
            best = (d, sa + (sb - sa) * f)
    return best[1]


def plan_cuts(centres, *, target: float = 1.35, clear: float = 0.07,
              end_clear: float = 0.35, min_length: float = 0.6, avoid=(),
              fixed=(), settle: float = 0.2):
    """Arc lengths at which to split a run into lengths near `target` metres.

    A cut lands inside one straight span (two consecutive stations), at least
    `clear` from either end of it, so a collar never sits on a bend. It stays
    `end_clear` from the run's ends, where flanges sit, and `clear` outside
    every `avoid` interval. `fixed` are arc lengths where a fitting already
    joins two lengths, such as a flanged union: the run is divided evenly
    between them, and they are not returned.

    Each cut is the free point nearest its even division, settled up to
    `settle` into its free stretch so a collar does not crowd a clamp. A cut
    that would leave a length shorter than `min_length` is dropped.
    """
    s = arc_lengths(centres)
    total = s[-1]
    allowed = []
    for a, b in zip(s, s[1:]):
        lo, hi = max(a + clear, end_clear), min(b - clear, total - end_clear)
        if hi > lo:
            allowed.append((lo, hi))
    for a0, a1 in avoid:
        a0, a1 = a0 - clear, a1 + clear
        kept = []
        for lo, hi in allowed:
            if a1 <= lo or a0 >= hi:
                kept.append((lo, hi))
                continue
            if a0 > lo:
                kept.append((lo, a0))
            if a1 < hi:
                kept.append((a1, hi))
        allowed = kept
    cuts = []
    bounds = [0.0, *sorted(fixed), total]
    for start, stop in zip(bounds, bounds[1:]):
        n = max(1, round((stop - start) / target))
        last = start
        for k in range(1, n):
            ideal = start + (stop - start) * k / n
            snapped = []
            for lo, hi in allowed:
                m = min(settle, (hi - lo) / 2)
                snapped.append(min(max(ideal, lo + m), hi - m))
            if not snapped:
                break
            x = min(snapped, key=lambda v: abs(v - ideal))
            if x - last < min_length or stop - x < min_length:
                continue
            cuts.append(x)
            last = x
    return cuts


def _jitter(key: str) -> float:
    """Deterministic value in [-1, 1]; never `random`, so a rebuild matches."""
    return crc32(key.encode()) / 0xFFFFFFFF * 2.0 - 1.0


def _span(s, x):
    k = min(max(bisect_right(s, x) - 1, 0), len(s) - 2)
    return k, (x - s[k]) / (s[k + 1] - s[k])


def _station_tangents(centres):
    """Central-difference tangents: the direction each written ring faces."""
    last = len(centres) - 1
    return [_unit(_sub(centres[min(i + 1, last)], centres[max(i - 1, 0)]))
            for i in range(len(centres))]


def _radial(t, toward):
    """Unit direction across tangent `t` nearest `toward`."""
    for ref in (toward, (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)):
        p = _sub(ref, _mul(t, _dot(ref, t)))
        if _length(p) > 0.2 * _length(ref):
            return _unit(p)
    raise ValueError("no direction across the pipe")


# ---------------------------------------------------------------- geometry

def _frame(origin, z, x):
    from mathutils import Matrix, Vector

    z, x = Vector(z).normalized(), Vector(x).normalized()
    y = z.cross(x)
    m = Matrix.Identity(4)
    for col, axis in enumerate((x, y, z)):
        for row in range(3):
            m[row][col] = axis[row]
    m.translation = Vector(origin)
    return m


def _tag(faces, layer, value):
    for f in faces:
        f[layer] = value


def riveted_run(ob, *, sides: int = 24, target: float = 1.35,
                toward=(0.0, -1.0, 1.0), obstacles=(), unions=(),
                name: str | None = None, collection=None, tag=None):
    """Split pipe object `ob` into riveted lengths with collared joints.

    `ob` must be a ring-by-ring sweep (`sweep_stations`); it is left alone for
    the caller to retire. Cuts follow `plan_cuts`, kept off `obstacles`
    (world-space boxes, see `occupied`). `unions` are world points of fittings
    that already join two lengths, such as a flanged union: the run splits
    there too, without a collar. Returns `(lengths, joints, cuts)`:

    * `lengths`: one closed solid per length in run order, named
      `<name> length <n>`, rolled with a lap seam (`lap_ring`) on the side
      facing world direction `toward`, staggered per length, with `ob`'s
      transform and custom
      properties `pipe_start`, `pipe_end` (world centreline ends),
      `pipe_outer_radius` and `pipe_inner_radius`;
    * `joints`: one assembly mesh, `<name> joints`, holding a lapped collar and
      a rivet ring at every cut, and a rivet row down each length's seam. Its
      INT face attribute `pipe_length` is 0 on collar hardware and n on the
      seam rivets of length n, so a material can match them to their length;
    * `cuts`: `(world centre, world tangent)` of each collared joint.

    The lengths and the joints are tagged (`tags`): the joints as one rivet fastener
    with their ring count, collar width and the pipe radius.
    """
    import bmesh
    from mathutils import Vector

    from .. import bm
    from . import tags

    name = name or ob.name
    world = ob.matrix_world
    stations = sweep_stations([v.co[:] for v in ob.data.vertices], sides)
    centres = [c for c, _, _ in stations]
    s = arc_lengths(centres)
    total = s[-1]
    r_outer = _length(_sub(stations[0][1][0], centres[0]))
    r_inner = _length(_sub(stations[0][2][0], centres[0]))
    size = joint_size(r_outer)
    host = {"host_r": r_outer}
    size["rivets"] = int(tags.size(tag, "rivet_count", None, size["rivets"], dims=host))
    size["width"] = tags.size(tag, "collar_w", None, size["width"], dims=host)
    joint_dims = {"rivet_count": size["rivets"], "collar_w": size["width"],
                  "rivet_r": size["rivet_r"], "rivet_h": 0.6 * size["rivet_r"], **host}
    tags.enforce(tags.record(f"{name} joints", tag, role="joint", kind="rivet", dims=joint_dims))
    avoid = occupied([tuple(world @ Vector(c)) for c in centres], obstacles,
                     r_outer + 0.05)
    inverse = world.inverted()
    fixed = sorted(project(centres, tuple(inverse @ Vector(p))) for p in unions)
    cuts = plan_cuts(centres, target=target, clear=size["width"] / 2 + 0.03,
                     avoid=avoid, fixed=fixed)
    bounds = [0.0, *sorted(cuts + fixed), total]
    tangents = _station_tangents(centres)
    toward = tuple(world.to_3x3().inverted() @ Vector(toward))

    def rings_at(x):
        k, f = _span(s, x)
        return tuple([_lerp(a, b, f) for a, b in zip(stations[k][i], stations[k + 1][i])]
                     for i in (1, 2))

    lap = lap_ring(r_outer, size["lap_rise"], size["lap_width"], sides)
    turns = [radians(25.0) * _jitter(f"{name}:{n}") for n in range(1, len(bounds))]

    def seam_at(t, turn):
        d = _radial(t, toward)
        return _add(_mul(d, cos(turn)), _mul(_cross(t, d), sin(turn)))

    def rolled(ring, t, turn):
        # The written ring fixes the centre and plane; the seam fixes where
        # round it the vertices go.
        c = _mean(ring)
        normal = _unit(_cross(_sub(ring[0], c), _sub(ring[sides // 4], c)))
        if _dot(normal, t) < 0.0:
            normal = _mul(normal, -1.0)
        d = seam_at(normal, turn)
        e = _cross(normal, d)
        return tuple([_add(c, _add(_mul(d, rho * cos(phi)), _mul(e, rho * sin(phi))))
                      for phi, rho in radii]
                     for radii in (lap, [(phi, r_inner) for phi, _ in lap]))

    def axis_at(x, chord=False):
        k, f = _span(s, x)
        if chord:
            t = _unit(_sub(centres[k + 1], centres[k]))
        else:
            t = _unit(_lerp(tangents[k], tangents[k + 1], f))
        return _lerp(centres[k], centres[k + 1], f), t

    lengths = []
    for n, (x0, x1) in enumerate(zip(bounds, bounds[1:]), 1):
        inside = [k for k, sk in enumerate(s) if x0 + 1e-6 < sk < x1 - 1e-6]
        turn = turns[n - 1]
        rings = [rolled(rings_at(x0)[0], axis_at(x0)[1], turn),
                 *(rolled(stations[k][1], tangents[k], turn) for k in inside),
                 rolled(rings_at(x1)[0], axis_at(x1)[1], turn)]
        msh = bmesh.new()
        outer = [[msh.verts.new(p) for p in o] for o, _ in rings]
        inner = [[msh.verts.new(p) for p in i] for _, i in rings]
        m = len(lap)
        for layer in (outer, inner):
            for a, b in zip(layer, layer[1:]):
                for j in range(m):
                    i = (j + 1) % m
                    msh.faces.new((a[j], a[i], b[i], b[j]))
        for end in (0, -1):
            for j in range(m):
                i = (j + 1) % m
                msh.faces.new((outer[end][j], outer[end][i], inner[end][i],
                               inner[end][j]))
        bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
        part = bm.emit(msh, f"{name} length {n}", collection)
        part.matrix_world = world
        # Smooth throughout, the seam step included: a sharp step catches the
        # key light in one bright line and reads as trim, not a lap.
        for poly in part.data.polygons:
            poly.use_smooth = True
        for key, x in (("pipe_start", x0), ("pipe_end", x1)):
            part[key] = tuple(world @ Vector(axis_at(x)[0]))
        part["pipe_outer_radius"], part["pipe_inner_radius"] = r_outer, r_inner
        lengths.append(part)

    msh = bmesh.new()
    tag = msh.faces.layers.int.new("pipe_length")
    facet = cos(pi / sides)
    proud = r_outer + size["proud"]
    chamfer = min(size["proud"] * 0.45, size["width"] * 0.15)
    half = size["width"] / 2
    collar = [(r_outer * facet - 0.003, -half), (proud - chamfer, -half),
              (proud, chamfer - half), (proud, half - chamfer),
              (proud - chamfer, half), (r_outer * facet - 0.003, half),
              (r_outer * facet - 0.003, -half)]

    def rivet(r, base, d, t):
        h = 0.6 * r
        return bm.revolve_into(msh, [(0.0, h), (r * 0.7, h * 0.92), (r, h * 0.5),
                                     (r, -0.003)],
                               segments=10, matrix=_frame(base, d, t))

    joints_at = []
    for x in cuts:
        c, t = axis_at(x, chord=True)
        u = _radial(t, toward)
        v = _cross(t, u)
        _tag(bm.revolve_into(msh, collar, segments=32, matrix=_frame(c, t, u)),
             tag, 0)
        for i in range(size["rivets"]):
            a = tau * i / size["rivets"]
            d = _add(_mul(u, cos(a)), _mul(v, sin(a)))
            _tag(rivet(size["rivet_r"], _add(c, _mul(d, proud * cos(pi / 32))), d, t),
                 tag, 0)
        joints_at.append((tuple(world @ Vector(c)),
                          tuple((world.to_3x3() @ Vector(t)).normalized())))

    # The seam rivets go through the middle of the overlap. The seam is part
    # of each length's own shell: a strap laid on top is narrower than the
    # worn-edge bevel, so the whole strap polishes and reads as bright trim.
    seat = 0.4 * size["lap_width"] / r_outer
    seat_r = r_outer + size["lap_rise"] * _lap_height(0.6) - 0.001
    for n, (x0, x1) in enumerate(zip(bounds, bounds[1:]), 1):
        a = x0 + (half if x0 in cuts else 0.03)
        b = x1 - (half if x1 in cuts else 0.03)
        count = int((b - a) / size["pitch"])
        for i in range(count):
            c, t = axis_at(a + (b - a) * (i + 0.5) / count)
            d = seam_at(t, turns[n - 1])
            d = _add(_mul(d, cos(seat)), _mul(_cross(t, d), sin(seat)))
            _tag(rivet(size["rivet_r"], _add(c, _mul(d, seat_r)), d, t), tag, n)

    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    joints = bm.emit(msh, f"{name} joints", collection)
    joints.matrix_world = world
    bm.shade_auto(joints, 32.0)
    tags.write(lengths, tag, role="length", dims=host)
    tags.write([joints], tag, role="joint", kind="rivet", dims=joint_dims)
    return lengths, joints, joints_at

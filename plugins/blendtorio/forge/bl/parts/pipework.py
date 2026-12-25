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
from math import ceil, cos, pi, radians, sin, sqrt, tan, tau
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


FLANGE_CHAMFER = 0.03
"""The arris on a flange rim, about one pixel at 32 px per tile."""

TURNS = {"up": (0.0, 0.0, 1.0), "down": (0.0, 0.0, -1.0),
         "left": (0.0, 1.0, 0.0), "right": (0.0, -1.0, 0.0)}
"""Where `flanged_elbow` bends to, in its local frame, where the flow enters along +X."""

BEND_GAP = 0.01
"""Tiles `flanged_elbow` adds to its default bend radius, so its two flanges never touch."""


def flange_size(r_outer: float) -> dict:
    """Flange and bolt sizes for a pipe of outer radius `r_outer`, chunky enough for 32 px.

    The rim stands at least 0.075 proud so its chamfer and bolt heads survive; the ring holds
    8 bolts under r 0.12, else 12, as the cast-iron rules do (`metal.bolt_ring`).
    """
    flange_r = max(1.45 * r_outer, r_outer + 0.075)
    t = max(0.07, 0.35 * r_outer)
    rim = flange_r - r_outer
    return {
        "flange_r": flange_r,
        "flange_t": t,
        "chamfer": min(FLANGE_CHAMFER, 0.4 * t, 0.4 * rim),
        "bolts": 8 if r_outer < 0.12 else 12,
        "bolt_r": max(0.022, 0.3 * rim),
        "bolt_ring": r_outer + 0.5 * rim,
    }


def elbow_centreline(bend_r: float, angle_deg: float, steps: int, turn=(0.0, 0.0, 1.0)):
    """Stations of a bend entering at the origin along +X and turning toward `turn`.

    Returns `[(centre, tangent, inward)]`, where `inward` points from the centreline toward the
    bend's centre. `turn` is a unit vector across X.
    """
    if bend_r <= 0.0 or not 0.0 < angle_deg <= 180.0 or steps < 1:
        raise ValueError(f"no bend of radius {bend_r} through {angle_deg} degrees")
    d = _unit(turn)
    if abs(d[0]) > 1e-9:
        raise ValueError(f"turn {turn!r} must be across the flow, which enters along +X")
    x = (1.0, 0.0, 0.0)
    out = []
    for i in range(steps + 1):
        a = radians(angle_deg) * i / steps
        centre = _add(_mul(x, bend_r * sin(a)), _mul(d, bend_r * (1.0 - cos(a))))
        tangent = _add(_mul(x, cos(a)), _mul(d, sin(a)))
        inward = _add(_mul(x, -sin(a)), _mul(d, cos(a)))
        out.append((centre, tangent, inward))
    return out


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
    length_layer = msh.faces.layers.int.new("pipe_length")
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
             length_layer, 0)
        for i in range(size["rivets"]):
            a = tau * i / size["rivets"]
            d = _add(_mul(u, cos(a)), _mul(v, sin(a)))
            _tag(rivet(size["rivet_r"], _add(c, _mul(d, proud * cos(pi / 32))), d, t),
                 length_layer, 0)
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
            _tag(rivet(size["rivet_r"], _add(c, _mul(d, seat_r)), d, t), length_layer, n)

    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    joints = bm.emit(msh, f"{name} joints", collection)
    joints.matrix_world = world
    bm.shade_auto(joints, 32.0)
    tags.write(lengths, tag, role="length", dims=host)
    tags.write([joints], tag, role="joint", kind="rivet", dims=joint_dims)
    return lengths, joints, joints_at


def _flange_into(msh, size, matrix, r_in):
    """A chamfered flange ring from local z 0 (the joint face) to `flange_t` along +z."""
    from .. import bm

    t, ch, rf = size["flange_t"], size["chamfer"], size["flange_r"]
    return bm.revolve_into(msh, [(r_in, 0.0), (rf - ch, 0.0), (rf, ch), (rf, t - ch),
                                 (rf - ch, t), (r_in, t), (r_in, 0.0)],
                           segments=32, matrix=matrix)


def _bolt_head(r):
    """The domed head's profile, `(radius, height)` from the flange's back face, for bolt radius `r`."""
    h = 0.6 * r
    return [(0.0, h), (r * 0.7, h * 0.92), (r, h * 0.5), (r, -0.004)]


def _least_bend(size, count, angle_deg):
    """The bend radius at which an elbow's flange, with its `count` bolt heads, reaches the plane
    that halves the bend. The other end mirrors it there, so below this the two run together."""
    t = size["flange_t"]
    reach = [(size["flange_r"], t)]          # (toward the bend's centre, along the pipe)
    if count > 0:
        lean = size["bolt_ring"] * cos(pi / count)       # the bolts nearest the bend's centre
        reach += [(lean + x, t + z) for x, z in _bolt_head(size["bolt_r"])]
    slope = tan(radians(angle_deg) / 2.0)
    return max(x + z / slope for x, z in reach)


def _bolts_into(msh, size, matrix, count):
    """`count` domed bolt heads on a flange's back face (local z `flange_t`), pointing +z."""
    from mathutils import Matrix

    from .. import bm

    ring, t = size["bolt_ring"], size["flange_t"]
    for i in range(count):
        a = tau * i / count + pi / count
        place = matrix @ Matrix.Translation((ring * cos(a), ring * sin(a), t))
        bm.revolve_into(msh, _bolt_head(size["bolt_r"]), segments=10, matrix=place)


def _emit(msh, place, name, collection, smooth=True):
    import bmesh

    from .. import bm

    bmesh.ops.transform(msh, matrix=place, verts=msh.verts)
    msh.normal_update()
    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    ob = bm.emit(msh, name, collection)
    if smooth:
        bm.shade_auto(ob, 32.0)
    return ob


def _write_hardware(tags, tag, flange_ob, bolt_obs, size, count, host):
    tags.write([flange_ob], tag, role="flange", dims={"flange_t": size["flange_t"], **host})
    for ob in bolt_obs:
        tags.write([ob], tag, role="fastener", kind="bolt", group=ob.name,
                   dims={"bolt_r": size["bolt_r"], "bolt_count": count, **host})


def flanged_elbow(radius, *, bend_radius=None, angle_deg=90.0, turn="up", wall=None,
                  at=(0.0, 0.0, 0.0), yaw=0.0, matrix=None, sides=24, steps=None,
                  bolts=None, name="Elbow", collection=None, tag=None):
    """A bent pipe of outer `radius` with a bolted flange at each end.

    The flow enters at `at` along +X turned by `yaw` about Z, and bends through `angle_deg` on
    `bend_radius` toward `turn`: "up", "down", "left" or "right". The default is 1.5 x
    `radius`, the tightest a cast bend reads as a bend rather than a kink, or larger where the two
    flanges and their bolt heads need it to clear each other inside the bend with a small gap
    (`BEND_GAP`). A radius you give is taken as it is. `matrix` places the elbow
    anywhere instead of `at` and `yaw`. The body is a hollow swept tube `wall` thick; each flange
    is chamfered at `FLANGE_CHAMFER` and carries a bolt ring on its back face, sized by
    `flange_size`.

    Returns `[body, flanges, inlet_bolts, outlet_bolts]`, built in mesh space. The body carries
    `pipe_start`, `pipe_end`, `pipe_end_dir` and `pipe_outer_radius` so the next run can join it.
    Tagged `length`, `flange` and `fastener` (`tags`), the bolt rings as groups `<name>Bolts0/1`.
    """
    import bmesh
    from mathutils import Matrix, Vector

    from . import tags

    if turn not in TURNS:
        raise ValueError(f"turn is one of {sorted(TURNS)}, not {turn!r}")
    size = flange_size(radius)
    host = {"host_r": radius}
    count = int(tags.size(tag, "bolt_count", bolts, size["bolts"], dims=host))
    size["bolt_r"] = tags.size(tag, "bolt_r", None, size["bolt_r"])
    bend = 1.5 * radius if bend_radius is None else bend_radius
    if bend_radius is None and 0.0 < angle_deg <= 180.0:    # `elbow_centreline` refuses the rest
        bend = max(bend, _least_bend(size, count, angle_deg) + BEND_GAP)
    if bend <= radius:
        raise ValueError(f"bend radius {bend} must exceed the pipe radius {radius}")
    wall = max(0.03, 0.22 * radius) if wall is None else wall
    if not 0.0 < wall < radius:
        raise ValueError(f"wall {wall} must be inside the pipe radius {radius}")
    steps = max(4, int(angle_deg / 7.5)) if steps is None else int(steps)
    place = matrix if matrix is not None else Matrix.Translation(at) @ Matrix.Rotation(yaw, 4, "Z")

    stations = elbow_centreline(bend, angle_deg, steps, TURNS[turn])
    across = _cross((1.0, 0.0, 0.0), _unit(TURNS[turn]))
    msh = bmesh.new()
    layers = []
    for rho in (radius, radius - wall):
        layers.append([[msh.verts.new(_add(c, _add(_mul(u, rho * cos(tau * j / sides)),
                                                   _mul(across, rho * sin(tau * j / sides)))))
                        for j in range(sides)] for c, _, u in stations])
    for rings in layers:
        for a, b in zip(rings, rings[1:]):
            for j in range(sides):
                i = (j + 1) % sides
                msh.faces.new((a[j], a[i], b[i], b[j]))
    for end in (0, -1):
        o, n = layers[0][end], layers[1][end]
        for j in range(sides):
            i = (j + 1) % sides
            msh.faces.new((o[j], o[i], n[i], n[j]))
    body = _emit(msh, place, name, collection, smooth=False)
    for poly in body.data.polygons:
        poly.use_smooth = True

    # Each flange's local +z points into the pipe from its joint face.
    ends = [(stations[0][0], stations[0][1], stations[0][2]),
            (stations[-1][0], _mul(stations[-1][1], -1.0), stations[-1][2])]
    flanges = bmesh.new()
    bolt_obs = []
    for k, (c, inward, u) in enumerate(ends):
        frame = _frame(c, inward, u)
        _flange_into(flanges, size, frame, radius - 0.5 * wall)
        group = f"{name}Bolts{k}"
        tags.enforce_group(group, tag, "bolt", count, dims=host)
        ring = bmesh.new()
        _bolts_into(ring, size, frame, count)
        bolt_obs.append(_emit(ring, place, group, collection))
    flange_ob = _emit(flanges, place, f"{name}Flanges", collection)

    body["pipe_start"] = tuple(place @ Vector(stations[0][0]))
    body["pipe_end"] = tuple(place @ Vector(stations[-1][0]))
    body["pipe_end_dir"] = tuple((place.to_3x3() @ Vector(stations[-1][1])).normalized())
    body["pipe_outer_radius"], body["pipe_inner_radius"] = radius, radius - wall
    tags.write([body], tag, role="length", dims=host)
    _write_hardware(tags, tag, flange_ob, bolt_obs, size, count, host)
    return [body, flange_ob, *bolt_obs]


def manifold(radius, length, *, at=(0.0, 0.0, 0.0), along="X", branches=3, branch_r=None,
             branch_len=None, branch_dir=(0.0, 0.0, 1.0), wall=None, sides=32, bolts=None,
             name="Manifold", collection=None, tag=None):
    """A collector drum of `radius` and `length` with `branches` flanged stubs along one side.

    The drum lies along `along` ("X" or "Y") centred on `at`, closed by shallow dished heads
    with a chamfered knuckle. The stubs leave it along `branch_dir`, which must be across the
    drum, evenly spaced, `branch_r` in radius (default 0.4 x `radius`) and standing
    `branch_len` (default 0.6 x `radius`) clear of the drum. Each stub starts inside the drum so
    nothing abuts, and ends in a flange with a bolt ring on its back face (`flange_size`).

    Returns `[drum, stubs, flanges, *bolt_rings]` built in mesh space, tagged `vessel`,
    `length`, `flange` and `fastener`, the rings as groups `<name>Bolts<i>`.
    """
    import bmesh
    from mathutils import Matrix

    from .. import bm
    from . import tags

    axes = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0)}
    if along not in axes:
        raise ValueError(f"along is 'X' or 'Y', not {along!r}")
    axis, out = axes[along], _unit(branch_dir)
    if abs(_dot(axis, out)) > 1e-6:
        raise ValueError(f"branch_dir {branch_dir!r} must be across the drum's {along} axis")
    branches = int(branches)
    if branches < 1:
        raise ValueError("a manifold needs at least one branch")
    br = 0.4 * radius if branch_r is None else branch_r
    if not 0.0 < br <= 0.8 * radius:
        raise ValueError(f"branch radius {br} must be positive and at most 0.8 x {radius}")
    blen = 0.6 * radius if branch_len is None else branch_len
    size = flange_size(br)
    if length / branches < 2.0 * size["flange_r"] + 0.04:
        raise ValueError(f"{branches} branches of radius {br} crowd a {length} drum; "
                         f"their flanges would touch")
    wall = max(0.03, 0.22 * br) if wall is None else wall
    host = {"host_r": br}
    count = int(tags.size(tag, "bolt_count", bolts, size["bolts"], dims=host))
    size["bolt_r"] = tags.size(tag, "bolt_r", None, size["bolt_r"])
    identity = Matrix.Identity(4)

    c = min(max(FLANGE_CHAMFER, 0.1 * radius), 0.3 * radius)
    d, half = 0.22 * radius, length / 2.0
    msh = bmesh.new()
    bm.revolve_into(msh, [(0.0, -half - d), (0.55 * radius, -half - 0.8 * d),
                          (radius - c, -half), (radius, -half + c), (radius, half - c),
                          (radius - c, half), (0.55 * radius, half + 0.8 * d), (0.0, half + d)],
                    segments=sides, matrix=_frame(at, axis, out))
    drum = _emit(msh, identity, name, collection)

    stubs, flanges = bmesh.new(), bmesh.new()
    z0, z1 = 0.4 * radius, radius + blen
    bolt_obs = []
    for i in range(branches):
        origin = _add(tuple(at), _mul(axis, -half + length * (i + 0.5) / branches))
        bm.revolve_into(stubs, [(br - wall, z1), (br, z1), (br, z0), (br - wall, z0),
                                (br - wall, z1)], segments=24, matrix=_frame(origin, out, axis))
        frame = _frame(_add(origin, _mul(out, z1)), _mul(out, -1.0), axis)
        _flange_into(flanges, size, frame, br - 0.5 * wall)
        group = f"{name}Bolts{i}"
        tags.enforce_group(group, tag, "bolt", count, dims=host)
        ring = bmesh.new()
        _bolts_into(ring, size, frame, count)
        bolt_obs.append(_emit(ring, identity, group, collection))
    stub_ob = _emit(stubs, identity, f"{name}Stubs", collection)
    flange_ob = _emit(flanges, identity, f"{name}Flanges", collection)

    tags.write([drum], tag, role="vessel", dims={"host_r": radius})
    tags.write([stub_ob], tag, role="length", dims=host)
    _write_hardware(tags, tag, flange_ob, bolt_obs, size, count, host)
    return [drum, stub_ob, flange_ob, *bolt_obs]

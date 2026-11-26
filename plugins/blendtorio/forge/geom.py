"""Pure geometry helpers shared by the Blender side and the tests.

No bpy, no bmesh. Anything here can be checked in system Python, which matters:
orientation bugs in ring masonry are invisible in code review and expensive to
spot in a render.
"""

from __future__ import annotations

from math import cos, pi, radians, sin, sqrt, tau


def rotate2(v: tuple[float, float], yaw: float) -> tuple[float, float]:
    """Rotate a 2D vector by yaw, matching how `bm._solid` places vertices."""
    x, y = v
    ca, sa = cos(yaw), sin(yaw)
    return (x * ca - y * sa, x * sa + y * ca)


def ring_yaw(angle: float) -> float:
    """Yaw that puts a block's local +Y along the outward radius at `angle`.

    Getting this wrong reverses every wedge in a ring: the wide face ends up on
    the inside and the narrow face outward, so the joints splay open at the
    visible surface -- exactly the fault voussoirs exist to cure.

    `a + pi/2` is the intuitive guess and it is wrong. It sends local +Y to
    (-cos a, -sin a), which points at the axis. The correct rotation is
    `a - pi/2`:

        local (0, 1) -> (cos a, sin a)      outward  [correct]
        local (1, 0) -> (sin a, -cos a)     tangential
    """
    return angle - pi / 2.0


def outward(angle: float) -> tuple[float, float]:
    """Unit outward radial direction at `angle`."""
    return (cos(angle), sin(angle))


def voussoir_widths(radius: float, depth: float, count: int,
                    joint: float = 0.0) -> tuple[float, float]:
    """Inner and outer face widths for one block of a closed ring.

    A ring of rectangular blocks cannot sit tight: a box centred at radius r has
    its tangential width sized for r, so neighbours collide at the inner face
    and splay at the outer. Only a trapezoid closes a circle, and these are its
    two widths.
    """
    hd = depth / 2.0
    r_in = max(0.02, radius - hd)
    r_out = radius + hd
    return (tau * r_in / count - joint, tau * r_out / count - joint)


def lathe_radius(profile, z: float) -> float:
    """Radius of an `(r, z)` lathe profile at height `z`, linear between stations.

    The same profile `bm.revolve` lathes, read the other way round: a revolved
    wall has to know its own radius at a height the caller never listed, because
    an opening's head and sill land wherever the opening is, not where a profile
    station happens to sit.

    Stations must rise in z. `z` outside the profile is an error rather than a
    clamp: a clamp would silently build the wall's head at the wrong radius and
    the only evidence would be a hole that does not line up with its reveal.
    """
    pts = [(float(r), float(zz)) for r, zz in profile]
    if len(pts) < 2:
        raise ValueError("a lathe profile needs at least two stations")
    if z < pts[0][1] - 1e-9 or z > pts[-1][1] + 1e-9:
        raise ValueError(f"z {z} is outside the profile's {pts[0][1]}..{pts[-1][1]}")
    for (r_a, z_a), (r_b, z_b) in zip(pts, pts[1:]):
        if z <= z_b + 1e-9:
            if z_b - z_a < 1e-9:
                return r_b
            t = (z - z_a) / (z_b - z_a)
            return r_a + t * (r_b - r_a)
    return pts[-1][0]


def outline_bounds(outline) -> tuple[float, float, float, float]:
    """`(u_min, u_max, z_min, z_max)` of a closed `(u, z)` outline."""
    if len(outline) < 3:
        raise ValueError("an outline needs at least three points")
    us = [float(u) for u, _ in outline]
    zs = [float(z) for _, z in outline]
    return (min(us), max(us), min(zs), max(zs))


def outline_limits(outline, u: float, *, tol: float = 1e-9) -> tuple[float, float]:
    """The outline's lower and upper z on the vertical line at `u`.

    This is what lets a wall be partitioned on an ARBITRARY opening's own edges
    rather than on a rectangle's: at every column the panel is cut at, the
    opening contributes exactly one sill height and one head height, and the
    cells between them are the ones never emitted.

    **The outline must be u-monotone -- one interval per column.** A vertical
    line that meets the boundary in two separate intervals describes a shape
    with a waist or a pair of lobes, and the single `(lo, hi)` this returns
    would quietly weld them into one opening twice the intended size. That is
    refused, not approximated.

    **And it must have real jambs at its extremes.** An outline that pinches to
    zero height (a circle, an ellipse) puts two coincident vertices on the cell
    beside it, which is a degenerate face the integrity gate reports and the
    renderer shades as a crease. Give the opening vertical ends -- which is what
    `arch_outline` does, and what a built arch has anyway.
    """
    pts = [(float(a), float(b)) for a, b in outline]
    crossings: list[float] = []
    for (u_a, z_a), (u_b, z_b) in zip(pts, pts[1:] + pts[:1]):
        if abs(u_a - u) <= tol and abs(u_b - u) <= tol:
            crossings.extend((z_a, z_b))          # a jamb, standing at this u
        elif min(u_a, u_b) - tol <= u <= max(u_a, u_b) + tol and abs(u_b - u_a) > tol:
            t = (u - u_a) / (u_b - u_a)
            crossings.append(z_a + t * (z_b - z_a))
    if not crossings:
        raise ValueError(f"the outline does not reach u {u}")
    crossings.sort()
    distinct = [v for i, v in enumerate(crossings)
                if i == 0 or v - crossings[i - 1] > 1e-6]
    if len(distinct) > 2:
        raise ValueError(
            f"the outline is not u-monotone: the line at u {u} crosses it at "
            f"{len(distinct)} heights ({', '.join(f'{v:.4f}' for v in distinct)}), "
            f"so it has a waist or two lobes and cannot be cut as one opening")
    lo, hi = distinct[0], distinct[-1]
    if hi - lo <= 1e-6:
        raise ValueError(
            f"the outline pinches to zero height at u {u}: an opening needs "
            f"vertical jambs at its extremes, or the wall cell beside it comes "
            f"out as a degenerate face")
    return (lo, hi)


def wrapped_outline(outline, u0: float, u1: float, *, closed: bool,
                    tol: float = 1e-9) -> list[tuple[float, float]]:
    """`outline` shifted by a whole turn when that is what lands it on the panel.

    A closed wall's run coordinate is periodic: an opening authored at `-pi/2`
    and a panel written `0..TAU` name the same place, and refusing that pair
    would push modular arithmetic onto every caller for a fact the surface
    already knows. One turn either way is tried, and only a whole turn -- the
    outline keeps its shape.

    An opening that STRADDLES the seam is refused instead, because a span that
    wraps cannot be partitioned into ascending columns: the fix is to rotate the
    panel's `u0` so the seam falls somewhere solid, which is free, rather than
    to split the opening in two and lose the reveal down the middle.
    """
    pts = [(float(u), float(z)) for u, z in outline]
    u_min, u_max, _, _ = outline_bounds(pts)
    if (u0 - tol <= u_min and u_max <= u1 + tol) or not closed:
        return pts
    for shift in (tau, -tau):
        if u0 - tol <= u_min + shift and u_max + shift <= u1 + tol:
            return [(u + shift, z) for u, z in pts]
    raise ValueError(
        f"the opening at u {u_min:.4f}..{u_max:.4f} straddles the closed wall's "
        f"seam at u {u0:.4f}: rotate the panel's u0 so the seam falls somewhere "
        f"solid, rather than splitting the opening across it")


def arch_outline(half_width: float, sill: float, axis: float, *,
                 radius: float = 1.0, centre: float = 0.0,
                 segments: int = 16) -> list[tuple[float, float]]:
    """Closed `(u, z)` section of a round-headed arch: two jambs and a head.

    The opening shape this repo actually builds -- a tap-hole, a firing port, a
    doorway -- and the one a rectangle cannot state. Points run from the right
    sill corner up the right jamb, over the semicircular head and down the left
    jamb, so `outline_limits` reads a strictly positive height at every column
    including the two extremes.

    `half_width` is the bore's half width in TILES, `sill` the threshold and
    `axis` the springing height; the head is a semicircle of `half_width` about
    `axis`. `axis` must stand above `sill` -- level with it the arch is a
    half-round lunette that pinches at both ends, which is the degenerate case
    `outline_limits` refuses.

    **`radius` is what keeps the head round on a curved wall.** A revolved wall
    is parameterised by ANGLE, so an outline authored straight into radians
    comes out as an ellipse whose eccentricity is whatever the wall's radius
    happened to be -- a tell that reads as a squashed arch at sprite size. Pass
    the wall's radius at the springing and the widths convert to angles once,
    here; leave it at 1 for a flat panel, where the run coordinate is already
    tiles. `centre` is the opening's own position in that coordinate.
    """
    if half_width <= 0.0:
        raise ValueError("an arch needs a positive half width")
    if radius <= 0.0:
        raise ValueError("an arch needs a positive reference radius")
    if axis - sill <= 1e-6:
        raise ValueError(
            "the springing sits on the sill, so the arch has no jambs and "
            "pinches to nothing at both ends: raise `axis` above `sill`")
    if segments < 2:
        raise ValueError("an arch head needs at least two segments")
    head = [(half_width * cos(pi * k / segments),
             axis + half_width * sin(pi * k / segments))
            for k in range(segments + 1)]
    pts = [(half_width, sill)] + head + [(-half_width, sill)]
    return [(centre + x / radius, z) for x, z in pts]


def surge_turns(turns: float, frame: int, frames: int, *, bites: int,
                amp: float, harmonics=()) -> float:
    """Revolutions completed by `frame` under a `bites`-per-loop speed surge.

        omega(t) = mean * (1 - amp*cos(tau*bites*t) - SUM Ak*cos(tau*k*t + Pk))
        theta(t) = mean * (t - (amp/(tau*bites))*sin(tau*bites*t)
                             - SUM Ak/(tau*k) * (sin(tau*k*t + Pk) - sin(Pk)))

    **It lives here, in the pure module, because two interpreters need it and
    only one of them has bmesh.** `forge.bl.bm` keyframes with it and a build's
    tests walk it frame by frame -- and the per-frame aliasing check belongs in
    the tests, because the wagon-wheel bound binds at the peak frame rather than
    at the mean. When this was a private function inside `bm`, the test could
    not import it without dragging bmesh into system Python, so the build kept
    its own second copy of the formula and the sheet could quietly disagree with
    the test that cleared it.

    `harmonics` is what makes the pulses IRREGULAR, and the trick is that `k`
    must NOT divide by `bites`: a component at `bites` or a multiple repeats
    every bite, which is a deeper surge rather than an uneven one.

    Closure is exact and unconditional. Each harmonic contributes
    `sin(tau*k + Pk) - sin(Pk)`, identically zero for integer `k`, so
    `theta(frames) == turns` to machine precision at any amplitude and phase.
    """
    t = frame / float(frames)
    v = t - (amp / (tau * bites)) * sin(tau * bites * t)
    for k, a, ph in harmonics:
        v -= a / (tau * k) * (sin(tau * k * t + ph) - sin(ph))
    return turns * v


# ---------------------------------------------------------------- perimeter walls

def perimeter_stations(outline, *, closed: bool = True) -> list[float]:
    """Run coordinate `s` at each outline vertex, from 0 at the first.

    A closed outline gets one more station than it has points: the last is the
    perimeter and names the first point again.
    """
    pts = [(float(x), float(y)) for x, y in outline]
    n = len(pts)
    s = [0.0]
    for i in range(n if closed else n - 1):
        (ax, ay), (bx, by) = pts[i], pts[(i + 1) % n]
        s.append(s[-1] + ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5)
    return s


def _merge(values, tol):
    out = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def perimeter_solid(outline, spans, openings=(), *, thickness: float, batter=0.0,
                    outset: float = 0.0, z0: float = 0.0, closed: bool = True,
                    tol: float = 1e-7):
    """One battered wall round a plan outline, as vertices and quads.

    **A building's walls are ONE solid, not a slab per side.** Separate slabs
    cannot meet at a battered corner: each leans along its own normal, so one
    slab's end stands proud of the other's face by `batter * z`, and a stepped
    parapet built as a slab per height laps or gaps at every step. Here every
    face is a cell of one partition of the developed wall, so corners, steps
    and reveals are shared edges of one closed surface.

    `outline` is the outer face's plan at `z0`, `(x, y)` points with the
    building on the LEFT of travel (anticlockwise when closed). The run
    coordinate `s` measures along it from the first point
    (`perimeter_stations`). An open outline is a wall with two plumb ends.

    `spans` is `((s0, s1, z_lo, z_hi), ...)`: where the wall stands and between
    which heights, non-overlapping, within `0..perimeter`. A parapet step is two
    spans meeting at one `s`; the taller one's end there is plumb and square to
    the run. A coping is a second call on the same outline: spans from the wall
    top up, a wider `thickness` and an `outset`.

    `openings` is `((s_centre, width, z_lo, z_hi), ...)`, each inside one side
    and inside the wall, which may step above it. Jambs, steps and every other grid line keep their `s`,
    so they stay plumb rather than walking with the batter.

    `batter` is a run per height, one number or one per side (side `k` runs
    from point `k` to point `k + 1`). Side `k`'s outer face at height `z` is its
    plan line moved inward by `batter[k] * (z - z0) - outset`, the inner face a
    further `thickness`. A corner vertex solves both sides' planes, so the two
    faces meet on one edge whatever their batters.

    Returns `(vertices, faces)`: `(x, y, z)` points and outward-wound quads of
    one closed surface.

    Refused rather than approximated: an opening across a corner or outside a
    span, overlapping spans, collinear sides with different batters, and a grid
    line so near a corner that the corner's mitre sweeps past it.
    """
    pts = [(float(x), float(y)) for x, y in outline]
    n = len(pts)
    if n < (3 if closed else 2):
        raise ValueError("a perimeter needs three points closed, two open")
    if thickness <= 0:
        raise ValueError("thickness must be positive")
    st = perimeter_stations(pts, closed=closed)
    total, nsides = st[-1], len(st) - 1
    sides = []
    for k in range(nsides):
        (ax, ay), (bx, by) = pts[k], pts[(k + 1) % n]
        length = st[k + 1] - st[k]
        if length <= tol:
            raise ValueError(f"side {k} has no length")
        ex, ey = (bx - ax) / length, (by - ay) / length
        sides.append(((ax, ay), (ex, ey), (-ey, ex)))
    bat = [float(batter)] * nsides if isinstance(batter, (int, float)) else [float(b) for b in batter]
    if len(bat) != nsides:
        raise ValueError(f"batter needs one value or {nsides}, one per side")

    def depth(k, z, inner):
        return bat[k] * (z - z0) - outset + (thickness if inner else 0.0)

    def corner_sides(c):
        """The two sides meeting at station c, or None at an open end."""
        if not closed and (c == 0 or c == nsides):
            return None
        return (c - 1) % nsides, c % nsides

    def corner_point(c, z, inner):
        a, b = corner_sides(c)
        na, nb = sides[a][2], sides[b][2]
        da, db = depth(a, z, inner), depth(b, z, inner)
        det = na[0] * nb[1] - na[1] * nb[0]
        if abs(det) <= 1e-9:
            if na[0] * nb[0] + na[1] * nb[1] < 0:
                raise ValueError(f"the outline doubles back on itself at point {c % n}")
            if abs(bat[a] - bat[b]) > tol:
                raise ValueError(f"collinear sides {a} and {b} at point {c % n} need one batter")
            ox, oy = na[0] * da, na[1] * da
        else:
            ox = (da * nb[1] - db * na[1]) / det
            oy = (na[0] * db - nb[0] * da) / det
        x, y = pts[c % n]
        return (x + ox, y + oy, z)

    spans = [tuple(map(float, sp)) for sp in spans]
    if not spans:
        raise ValueError("a perimeter needs at least one span")
    for s0, s1, lo, hi in spans:
        if not (-tol <= s0 < s1 <= total + tol and lo < hi):
            raise ValueError(f"span {s0:.4f}..{s1:.4f} at z {lo:.4f}..{hi:.4f} is empty or off the run")
    order = sorted(spans)
    for a, b in zip(order, order[1:]):
        if b[0] < a[1] - tol:
            raise ValueError(f"spans {a[0]:.4f}..{a[1]:.4f} and {b[0]:.4f}..{b[1]:.4f} overlap")
    holes = [tuple(map(float, o)) for o in openings]
    for sc, w, lo, hi in holes:
        a, b = sc - w / 2, sc + w / 2
        if any(a - tol < s < b + tol for s in st[1:-1]) or (closed and (a < tol or b > total - tol)):
            raise ValueError(f"the opening at s {sc:.4f} crosses a corner: split it, or move it along its side")
        cuts = _merge([a, b] + [v for s0, s1, _, _ in spans for v in (s0, s1) if a < v < b], tol)
        for p, q in zip(cuts, cuts[1:]):
            m = 0.5 * (p + q)
            if not any(s0 < m < s1 and lo0 - tol <= lo and hi <= hi0 + tol for s0, s1, lo0, hi0 in spans):
                raise ValueError(f"the opening at s {sc:.4f} is not inside the wall")

    ss = _merge(st[:-1] + ([] if closed else [total])
                + [v for s0, s1, _, _ in spans for v in (s0, s1)]
                + [v for sc, w, _, _ in holes for v in (sc - w / 2, sc + w / 2)], tol)
    if closed:
        ss = [s for s in ss if s < total - tol]
    zs = _merge([v for _, _, lo, hi in spans for v in (lo, hi)]
                + [v for _, _, lo, hi in holes for v in (lo, hi)], tol)

    def side_of(s):
        for k in range(nsides):
            if st[k] - tol <= s <= st[k + 1] + tol:
                return k
        raise ValueError(f"s {s:.4f} is off the run")

    def at_corner(s):
        for c in range(nsides + 1):
            if abs(s - st[c]) <= tol and corner_sides(c) is not None:
                return c
        return None

    # A grid line inside a side must stay clear of the corner points it would cross.
    for s in ss:
        if at_corner(s) is not None:
            continue
        k = side_of(s)
        (ax, ay), (ex, ey), _ = sides[k]
        u = s - st[k]
        for c, start in ((k, True), (k + 1, False)):
            if corner_sides(c) is None:
                continue
            for z in (zs[0], zs[-1]):
                for inner in (False, True):
                    px, py, _ = corner_point(c, z, inner)
                    uc = (px - ax) * ex + (py - ay) * ey
                    if (start and u <= uc + tol) or (not start and u >= uc - tol):
                        raise ValueError(f"the grid line at s {s:.4f} meets the mitre of the corner at "
                                         f"s {st[c]:.4f}: move the step or opening along its side")

    def point(s, z, inner):
        c = at_corner(s)
        if c is not None:
            return corner_point(c, z, inner)
        k = side_of(s)
        (ax, ay), (ex, ey), (nx, ny) = sides[k]
        u, d = s - st[k], depth(k, z, inner)
        return (ax + ex * u + nx * d, ay + ey * u + ny * d, z)

    def solid(sm, zm):
        if any(sc - w / 2 < sm < sc + w / 2 and lo < zm < hi for sc, w, lo, hi in holes):
            return False
        return any(s0 < sm < s1 and lo < zm < hi for s0, s1, lo, hi in spans)

    ns = len(ss)
    ncols = ns if closed else ns - 1
    right = [ss[i + 1] if i + 1 < ns else total for i in range(ncols)]
    full = {(i, j) for i in range(ncols) for j in range(len(zs) - 1)
            if solid(0.5 * (ss[i] + right[i]), 0.5 * (zs[j] + zs[j + 1]))}

    verts, index = [], {}

    def vid(i, j, inner):
        key = (i % ns if closed else i, j, inner)
        if key not in index:
            index[key] = len(verts)
            verts.append(point(ss[key[0]], zs[j], inner))
        return index[key]

    def filled(i, j):
        if closed:
            i %= ncols
        return 0 <= i < ncols and (i, j) in full

    faces = []
    for i, j in sorted(full):
        o = {(a, b): vid(i + a, j + b, False) for a in (0, 1) for b in (0, 1)}
        q = {(a, b): vid(i + a, j + b, True) for a in (0, 1) for b in (0, 1)}
        faces.append((o[0, 0], o[1, 0], o[1, 1], o[0, 1]))
        faces.append((q[0, 0], q[0, 1], q[1, 1], q[1, 0]))
        if not filled(i, j - 1):
            faces.append((o[1, 0], o[0, 0], q[0, 0], q[1, 0]))
        if not filled(i, j + 1):
            faces.append((o[0, 1], o[1, 1], q[1, 1], q[0, 1]))
        if not filled(i + 1, j):
            faces.append((o[1, 1], o[1, 0], q[1, 0], q[1, 1]))
        if not filled(i - 1, j):
            faces.append((o[0, 0], o[0, 1], q[0, 1], q[0, 0]))
    return verts, faces


# ---- closed solids as (verts, faces) ------------------------------------------------------------
# Each returns plain vertex tuples and index faces, wound outward, for `bm.emit`-style mesh
# building or a test. Rings run anticlockwise seen from above (or round the axis, for
# `cylinder_between`), which is what makes the bottom cap face down and the sides face out.

def ring_solid(bottom, top):
    """A closed solid between two rings of equal length: `bottom`'s cap faces down, `top`'s up, and
    a quad joins each pair of neighbouring points. Both rings anticlockwise from above."""
    n = len(bottom)
    if len(top) != n or n < 3:
        raise ValueError(f"ring_solid needs two rings of one length, at least 3: {n} and {len(top)}")
    verts = list(bottom) + list(top)
    faces = [tuple(range(n - 1, -1, -1)), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    return verts, faces


def loft_solid(rings):
    """A closed solid through two or more rings of one length, bottom to top: the first ring's
    cap faces down, the last's up, and quads join each ring to the next."""
    n = len(rings[0])
    if len(rings) < 2 or n < 3 or any(len(r) != n for r in rings):
        raise ValueError("loft_solid needs two or more rings of one length, at least 3")
    verts = [p for r in rings for p in r]
    faces = [tuple(range(n - 1, -1, -1)), tuple(range((len(rings) - 1) * n, len(rings) * n))]
    for k in range(len(rings) - 1):
        a, b = k * n, (k + 1) * n
        for i in range(n):
            j = (i + 1) % n
            faces.append((a + i, a + j, b + j, b + i))
    return verts, faces


def polygon_ring(cx, cy, r, n, z, *, turn=0.0, phase=None):
    """A regular `n`-gon's corners at height `z` round (`cx`, `cy`), anticlockwise, the polygon
    turned `turn` degrees. With `phase` (radians) the first corner stands at `phase` and `r` is the
    corner radius. Without it the first side faces the +x axis (`phase` pi/n), and for a square
    or an octagon `r` is the half width across flats, so `r` 1 gives a square two wide; for any
    other `n` it stays the corner radius."""
    if phase is None:
        phase = pi / n
        r = r / cos(pi / n) if n in (4, 8) else r
    t = radians(turn)
    return [(cx + r * cos(phase + t + 2 * pi * i / n),
             cy + r * sin(phase + t + 2 * pi * i / n), z) for i in range(n)]


def frustum(cx, cy, r0, r1, z0, z1, n=24, turn=0.0):
    """A closed `n`-sided frustum (or prism, with `r0` equal to `r1`) from `z0` to `z1`, its radii
    as `polygon_ring` reads them."""
    return ring_solid(polygon_ring(cx, cy, r0, n, z0, turn=turn), polygon_ring(cx, cy, r1, n, z1, turn=turn))


def cylinder_between(p0, p1, r, n=8):
    """A closed `n`-sided cylinder of radius `r` from point `p0` to point `p1`, at any slope: a
    pole, a rail, a lashing bar."""
    d = [b - a for a, b in zip(p0, p1)]
    length = sqrt(sum(c * c for c in d))
    if length == 0.0:
        raise ValueError("cylinder_between needs two distinct points")
    axis = [c / length for c in d]
    ref = (0.0, 0.0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = _cross(axis, ref)
    lu = sqrt(sum(c * c for c in u))
    u = [c / lu for c in u]
    v = _cross(axis, u)

    def ring(o):
        return [tuple(o[k] + r * (cos(2 * pi * i / n) * u[k] + sin(2 * pi * i / n) * v[k]) for k in range(3))
                for i in range(n)]
    return ring_solid(ring(p0), ring(p1))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def dome(cx, cy, r, z0, h, n=20, rings=6, *, drum=0.0):
    """A closed dome of radius `r` and rise `h` from `z0`, on a straight drum `drum` tall: a
    quarter circle in `rings` steps closing on one apex point, its underside capped."""
    rr = [polygon_ring(cx, cy, r, n, z0, phase=0.0)]
    if drum:
        rr.append(polygon_ring(cx, cy, r, n, z0 + drum, phase=0.0))
    for k in range(1, rings):
        a = (pi / 2) * k / rings
        rr.append(polygon_ring(cx, cy, r * cos(a), n, z0 + drum + h * sin(a), phase=0.0))
    verts, faces = loft_solid(rr)
    apex = len(verts)
    verts.append((cx, cy, z0 + drum + h))
    m = len(rr) - 1
    top = [m * n + i for i in range(n)]
    faces = [f for f in faces if tuple(f) != tuple(range(m * n, (m + 1) * n))]
    for i in range(n):
        faces.append((top[i], top[(i + 1) % n], apex))
    return verts, faces


def cone(cx, cy, r, z_rim, z_apex, n=16, *, thick=0.02):
    """A thin closed cone, a parasol's canopy or a conical roof: its rim of radius `r` at
    `z_rim`, its apex at `z_apex`, and an underside `thick` below, its rim drawn in to 0.96 of
    `r` and its apex a further 0.02 down."""
    rim = polygon_ring(cx, cy, r, n, z_rim, phase=0.0)
    under = polygon_ring(cx, cy, r * 0.96, n, z_rim - thick, phase=0.0)
    verts = rim + under + [(cx, cy, z_apex), (cx, cy, z_apex - thick - 0.02)]
    a, b = 2 * n, 2 * n + 1
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, a))
        faces.append((n + j, n + i, b))
        faces.append((i, n + i, n + j, j))
    return verts, faces

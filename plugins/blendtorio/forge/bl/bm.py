"""bmesh generators. Every vertex is placed by hand.

Technique follows the approach that produced the reference clockwork scene in
docs/reference-notes.md, and it is deliberate:

  * bmesh, never bpy.ops. Operators depend on context, selection and mode,
    which is exactly what breaks when Blender is driven from a script or over
    MCP. Nothing here needs an active object.
  * No booleans. Overlap solids instead of drilling holes through them. A
    skeleton plate is a union of straps, not a plate with cutters -- booleans
    over many cutters are fragile and make a rebuild flaky.
  * No auto-smooth operator. Sharp edges are set directly by measuring face
    angles (see `shade_auto`), which sidesteps the operator/context problem
    again.

Anything that spins gets its origin ON its axis of rotation, so animating it
later is a rotation driver and nothing else.
"""

from __future__ import annotations

import zlib
from math import atan2, cos, floor, pi, radians, sin, sqrt, tau

import bmesh
import bpy
from mathutils import Matrix, Vector

from forge import texturing

TAU = tau


# ---------------------------------------------------------------- scaffolding

def emit(bm: bmesh.types.BMesh, name: str, collection: str | None = None):
    """Turn a bmesh into a real object, then free the bmesh."""
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.update()
    ob = bpy.data.objects.new(name, me)
    target = _collection(collection) if collection else bpy.context.scene.collection
    target.objects.link(ob)
    return ob


def _collection(name: str) -> bpy.types.Collection:
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
    return col


def shade_auto(ob: bpy.types.Object, angle_deg: float = 32.0) -> None:
    """Mark edges sharp by face angle, then shade smooth.

    Does the job of the auto-smooth operator without touching the operator
    system: measure the angle between the two faces an edge joins, and mark it
    sharp if it exceeds the threshold.
    """
    me = ob.data
    threshold = angle_deg * pi / 180.0
    for poly in me.polygons:
        poly.use_smooth = True
    me.update()
    bm = bmesh.new()
    bm.from_mesh(me)
    for e in bm.edges:
        if len(e.link_faces) == 2:
            e.smooth = e.calc_face_angle(0.0) < threshold
        else:
            e.smooth = False
    bm.to_mesh(me)
    bm.free()
    me.update()


def set_material(ob: bpy.types.Object, mat) -> None:
    ob.data.materials.clear()
    ob.data.materials.append(mat)


# ------------------------------------------------------------------- generators

def box(w: float, d: float, h: float, *, centre=(0.0, 0.0, 0.0), name="Box",
        collection=None, bevel: float = 0.0, bevel_segments: int = 2,
        bevel_profile: float = 0.6, yaw: float = 0.0):
    """Box sitting on z = centre.z, extending up by h.

    `yaw` rotates about the box's own centre **in mesh space**, leaving the
    object origin at the world origin. That matters: procedural materials read
    Object coordinates, so an object rotated by its transform would carry its
    texture around with it and every rotated block would sample the same patch.
    Baking the rotation into the vertices keeps object space aligned with world
    space, so the stone pattern stays continuous across the whole building.
    """
    bm = bmesh.new()
    cx, cy, cz = centre
    hw, hd = w / 2.0, d / 2.0
    ca, sa = cos(yaw), sin(yaw)

    def p(dx, dy, z):
        return (cx + dx * ca - dy * sa, cy + dx * sa + dy * ca, z)

    verts = [
        bm.verts.new(p(-hw, -hd, cz)),
        bm.verts.new(p(hw, -hd, cz)),
        bm.verts.new(p(hw, hd, cz)),
        bm.verts.new(p(-hw, hd, cz)),
        bm.verts.new(p(-hw, -hd, cz + h)),
        bm.verts.new(p(hw, -hd, cz + h)),
        bm.verts.new(p(hw, hd, cz + h)),
        bm.verts.new(p(-hw, hd, cz + h)),
    ]
    for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
              (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        bm.faces.new([verts[i] for i in f])
    bm.normal_update()
    if bevel > 0:
        bmesh.ops.bevel(
            bm, geom=list(bm.verts) + list(bm.edges), offset=bevel,
            segments=bevel_segments, profile=bevel_profile, affect="EDGES",
        )
    return emit(bm, name, collection)


def prism(bottom, top, *, name: str = "Prism", collection=None):
    """A six-faced solid from a bottom ring and a top ring of four points each.

    The mass `box` cannot make: a solid whose top face is a different size *and*
    a different height at each corner. A battered mud wall, a sloping roof
    wedge, a corbelled pier and a splayed cutwater are all that shape, and every
    one of them is a straight box in this repo's other generators.

    Points are world coordinates in the order (-u,-v), (+u,-v), (+u,+v),
    (-u,+v); normals are recalculated, so a ring mirrored about an axis still
    comes out outward-facing rather than inside out. Nothing is baked around a
    centre, so Object coordinates stay aligned with world space and a
    procedural material reads continuously across neighbouring masses.
    """
    msh = bmesh.new()
    verts = [msh.verts.new(p) for p in list(bottom) + list(top)]
    for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
              (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        msh.faces.new([verts[i] for i in f])
    msh.normal_update()
    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    return emit(msh, name, collection)


def _lines(lo: float, hi: float, cuts) -> list[float]:
    """Partition bounds `lo`..`hi` cut at every value in `cuts`, deduped.

    The grid lines both wall generators are built on: the panel's own bounds
    plus every opening edge. Deduping is what stops a shared edge between two
    openings -- or an opening edge that lands on a profile station -- from
    making a zero-width column that ships as a degenerate face.
    """
    vals = sorted({lo, hi, *(c for c in cuts if lo < c < hi)})
    return [v for i, v in enumerate(vals) if i == 0 or v - vals[i - 1] > 1e-9]


def opening_wall(u0: float, u1: float, z0: float, z1: float, openings=(), *,
                 thickness: float, plane: str = "x", at: float = 0.0,
                 batter: float = 0.0, sign: float = 1.0,
                 taper_ends: bool = False,
                 name: str = "Wall", collection=None):
    """**ONE mesh**: a rectangular wall with rectangular holes through it.

    A wall with a door in it is one wall, not a left pier plus a right pier plus
    a head plus a sill. Building it as several solids is what this replaces, and
    the three defects it fixes are all things a render shows and a clearance
    gate does not:

    * every internal joint between two overlapping slabs is a seam that a
      displace opens into a visible crack, because the two solids wander
      independently;
    * a procedural material reads per-object, so a facade in twelve pieces is
      twelve slightly different walls;
    * twelve objects cost twelve draw items and twelve modifier stacks for one
      surface.

    **No boolean is involved.** The panel is partitioned into a grid by the
    openings' own edges and the cells that fall inside an opening are simply not
    emitted, which is exact rather than approximate and cannot fail the way a
    boolean on displaced geometry does. The face region is then extruded through
    `thickness`, so the REVEALS come out of the same operation -- every hole
    gets its jambs, head and sill for free, and they are continuous with the
    wall instead of being a separate plug lapped into it.

    `openings` is `((u_centre, width, z_bottom, z_top), ...)` in the wall's own
    run coordinate. `plane` names the axis the wall RUNS along, so "x" is a wall
    whose faces are planes of constant y; `at` is the near face and `thickness`
    goes to +y from it. `batter` is a tangent, not an angle: every vertex is
    sheared by `sign * batter * (z - z0)` in the depth axis, which leans the
    wall while keeping its thickness -- the constant-section lean a mud wall
    has, and the thing `battered`'s default lean pair gets wrong.
    """
    if plane not in ("x", "y"):
        raise ValueError("plane must be 'x' or 'y'")

    us = _lines(u0, u1, [e for uc, w, _, _ in openings
                         for e in (uc - w / 2.0, uc + w / 2.0)])
    zs = _lines(z0, z1, [e for _, _, a, b in openings for e in (a, b)])

    def _is_hole(uc, zc):
        return any(o_uc - o_w / 2.0 < uc < o_uc + o_w / 2.0 and o_a < zc < o_b
                   for o_uc, o_w, o_a, o_b in openings)

    def _p(u, z, i=None):
        d = at + sign * batter * (z - z0)
        # `taper_ends` leans the two END faces as well, which is what turns a
        # wall panel into a battered MASS. Only the extreme grid lines move: a
        # proportional scale would drag the openings inward with them, and an
        # opening that walks up the wall is a worse error than an end face that
        # leans while its neighbours stay put.
        if taper_ends and i is not None:
            if i == 0:
                u += batter * (z - z0)
            elif i == len(us) - 1:
                u -= batter * (z - z0)
        return (u, d, z) if plane == "x" else (d, u, z)

    msh = bmesh.new()
    grid = {}
    for i, u in enumerate(us):
        for j, z in enumerate(zs):
            grid[(i, j)] = msh.verts.new(_p(u, z, i))

    faces = []
    for i in range(len(us) - 1):
        for j in range(len(zs) - 1):
            if _is_hole(0.5 * (us[i] + us[i + 1]), 0.5 * (zs[j] + zs[j + 1])):
                continue
            faces.append(msh.faces.new([grid[(i, j)], grid[(i + 1, j)],
                                        grid[(i + 1, j + 1)], grid[(i, j + 1)]]))

    if not faces:
        raise ValueError(f"{name}: the openings have consumed the whole wall")

    # Extrude the region through the wall. `extrude_face_region` walks the
    # boundary of the region -- which includes the rim of every hole -- so the
    # reveals arrive with it and the result closes into one manifold solid.
    ret = bmesh.ops.extrude_face_region(msh, geom=faces)
    moved = [e for e in ret["geom"] if isinstance(e, bmesh.types.BMVert)]
    off = (0.0, thickness, 0.0) if plane == "x" else (thickness, 0.0, 0.0)
    bmesh.ops.translate(msh, verts=moved, vec=off)

    # **A MASS leans on all four faces; a WALL leans on one pair.** The shear in
    # `_p` is baked into the near face and carried to the far face by the
    # translate, which is exactly right for a wall of constant thickness -- both
    # faces lean the same way and the section stays `thickness` at every height.
    # A solid block is the other case: its far face has to lean the OPPOSITE
    # way, or the batter that pulls the front in pushes the back out and the
    # mass grows a lean-to. `taper_ends` is the flag for "this is a mass", so
    # the far face is un-sheared and re-sheared here.
    if taper_ends and batter:
        ax = 1 if plane == "x" else 0
        for v in moved:
            v.co[ax] -= 2.0 * sign * batter * (v.co.z - z0)

    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    return emit(msh, name, collection)


def perimeter_wall(outline, spans, openings=(), *, thickness: float, batter=0.0,
                   outset: float = 0.0, z0: float = 0.0, closed: bool = True,
                   name: str = "Wall", collection=None):
    """**ONE mesh** for every wall of a building: a battered shell round a plan outline.

    `opening_wall` is one straight run. A building built from runs gets one
    solid per side and per parapet height, and battered runs cannot share a
    corner, so they lap and clip. This is the whole perimeter as one closed
    surface: mitred battered corners, parapet steps along the run, openings on
    any side and their reveals, from `forge.geom.perimeter_solid`, whose
    docstring defines the arguments. The coping is a second call on the same
    outline with the spans above the wall top, a wider `thickness` and an
    `outset`.
    """
    from forge.geom import perimeter_solid

    verts, faces = perimeter_solid(outline, spans, openings, thickness=thickness,
                                   batter=batter, outset=outset, z0=z0, closed=closed)
    msh = bmesh.new()
    vs = [msh.verts.new(p) for p in verts]
    for f in faces:
        msh.faces.new([vs[k] for k in f])
    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    return emit(msh, name, collection)


def revolved_opening_wall(profile, openings=(), *, thickness: float,
                          u0: float = 0.0, u1: float = TAU, segments: int = 48,
                          name: str = "Wall", collection=None):
    """**ONE mesh**: a revolved wall with ARBITRARY holes through it.

    `opening_wall`'s two limits, both lifted. That one partitions a FLAT panel
    into a grid of RECTANGLES; a kiln's tap-hole is an arch through a cone, and
    is wrong on both axes. This is the same partition-and-extrude idea on a
    lathe profile: the surface is built already partitioned on the opening's own
    outline, the cells inside it are never emitted, and the face region is
    extruded through `thickness`, so the jambs, soffit and sill arrive from the
    same operation and the result is one manifold solid.

    **No boolean, and no `bpy.ops`.** The alternative -- a cutter prism and an
    applied DIFFERENCE -- is the construction this exists to displace: the
    static audit rejects `bpy.ops` in a build module outright
    (`forge/build_audit.py`'s `BYPASS_DATA_API`), and a boolean over displaced
    brick is approximate where this is exact.

    `profile` is the `(r, z)` lathe profile `revolve` takes, rising in z, and it
    describes the wall's INNER surface; `thickness` is added RADIALLY, which is
    how a brick wall is actually laid -- horizontal beds of a constant depth,
    not a shell offset along the cone's normal. A negative `thickness` builds
    the wall inward from a given outer face.

    `openings` is a sequence of closed `(u, z)` outlines in the wall's own
    surface coordinates: **`u` is an ANGLE in radians**, `z` is height in tiles.
    `forge.geom.arch_outline` authors the common one and converts tile widths to
    angles against the wall's radius, so the head stays round rather than
    becoming an ellipse. `u0`..`u1` is the panel's angular span; a full `TAU`
    closes the ring and reuses the seam column, the way `revolve` stitches a
    closed section rather than leaving two coincident rings.

    Four things are refused rather than approximated, because each ships as
    geometry that looks plausible and measures wrong:

    * an outline that is not u-monotone, or that pinches to zero height at its
      extremes -- `forge.geom.outline_limits` owns both messages;
    * an opening that runs outside the panel, which would leave the wall open
      along its own edge;
    * a profile station strictly inside an opening's height band, which would
      put a row of vertices inside the hole and leave T-junctions down the rim;
    * two openings overlapping in `u`, where one column would owe two different
      sills.
    """
    from ..geom import (lathe_radius, outline_bounds, outline_limits,
                        wrapped_outline)

    pts = [(float(r), float(z)) for r, z in profile]
    if len(pts) < 2:
        raise ValueError(f"{name}: a revolved wall needs at least two stations")
    if any(b[1] - a[1] <= 1e-9 for a, b in zip(pts, pts[1:])):
        raise ValueError(f"{name}: the profile's stations must rise in z")
    if segments < 3:
        raise ValueError(f"{name}: a revolved wall needs at least 3 segments")
    if u1 - u0 <= 1e-9:
        raise ValueError(f"{name}: the wall spans no angle")
    if abs(thickness) < 1e-9:
        raise ValueError(f"{name}: a wall with no thickness has no reveals")
    z0, z1 = pts[0][1], pts[-1][1]

    # A closed ring's u is periodic, so an opening authored round the other way
    # is the same opening. `wrapped_outline` shifts it by a whole turn and
    # refuses one that straddles the seam, which no column order can express.
    closed = abs((u1 - u0) - TAU) < 1e-9
    outlines = [wrapped_outline(o, u0, u1, closed=closed) for o in openings]
    spans = []
    for k, outline in enumerate(outlines):
        u_min, u_max, z_lo, z_hi = outline_bounds(outline)
        if (u_min < u0 - 1e-9 or u_max > u1 + 1e-9
                or z_lo < z0 - 1e-9 or z_hi > z1 + 1e-9):
            raise ValueError(
                f"{name}: opening {k} spans u {u_min:.4f}..{u_max:.4f}, z "
                f"{z_lo:.4f}..{z_hi:.4f}, which leaves the panel's u "
                f"{u0:.4f}..{u1:.4f}, z {z0:.4f}..{z1:.4f} -- it would cut the "
                f"wall's own edge away rather than make a hole in it")
        trapped = [z for _, z in pts if z_lo + 1e-9 < z < z_hi - 1e-9]
        if trapped:
            raise ValueError(
                f"{name}: profile station(s) at z {trapped} sit inside opening "
                f"{k}'s band {z_lo:.4f}..{z_hi:.4f}; that row of vertices would "
                f"land inside the hole and leave T-junctions down its rim. "
                f"Split the wall at the opening, or drop the station")
        for j, (o_min, o_max, _, _) in enumerate(spans):
            if u_min < o_max - 1e-9 and o_min < u_max + 1e-9:
                raise ValueError(
                    f"{name}: openings {j} and {k} overlap in u, so one column "
                    f"owes two different sills")
        spans.append((u_min, u_max, z_lo, z_hi))

    # Rows are the profile's own stations plus every opening's sill and crown;
    # columns are the revolve's segments plus every outline vertex, so the
    # outline is reproduced exactly rather than sampled onto a grid.
    zs = _lines(z0, z1, [z for _, z in pts]
                + [e for _, _, lo, hi in spans for e in (lo, hi)])
    us = _lines(u0, u1,
                [u0 + (u1 - u0) * i / segments for i in range(1, segments)]
                + [u for outline in outlines for u, _ in outline])
    if closed:
        us = us[:-1]        # u1 IS u0 once round; reuse the seam column

    def _height(u: float, z: float) -> float:
        """The z a column carries at a row: the opening's own edge inside its
        span, the panel's flat row everywhere else. This is the whole trick --
        the rows bounding an opening BEND onto its outline, so the arch's curve
        is a real mesh edge and the cells above and beside it stay quads."""
        for (u_min, u_max, z_lo, z_hi), outline in zip(spans, outlines):
            if u_min - 1e-9 <= u <= u_max + 1e-9:
                lo, hi = outline_limits(outline, min(max(u, u_min), u_max))
                if abs(z - z_lo) < 1e-9:
                    return lo
                if abs(z - z_hi) < 1e-9:
                    return hi
        return z

    msh = bmesh.new()
    grid = {}
    for i, u in enumerate(us):
        cu, su = cos(u), sin(u)
        for j, z in enumerate(zs):
            zz = _height(u, z)
            r = lathe_radius(pts, zz)
            grid[(i, j)] = msh.verts.new((r * cu, r * su, zz))

    faces = []
    cells = len(us) if closed else len(us) - 1
    for i in range(cells):
        i2 = (i + 1) % len(us)
        ua, ub = us[i], (us[i + 1] if i + 1 < len(us) else u1)
        for j in range(len(zs) - 1):
            if any(u_min - 1e-9 <= ua and ub <= u_max + 1e-9
                   and abs(zs[j] - z_lo) < 1e-9 and abs(zs[j + 1] - z_hi) < 1e-9
                   for u_min, u_max, z_lo, z_hi in spans):
                continue
            faces.append(msh.faces.new([grid[(i, j)], grid[(i2, j)],
                                        grid[(i2, j + 1)], grid[(i, j + 1)]]))

    if not faces:
        raise ValueError(f"{name}: the openings have consumed the whole wall")

    # `extrude_face_region` walks the region's boundary -- which is the top and
    # bottom rings, the two ends if the wall is a sector, and the rim of every
    # hole -- so the reveals arrive with it and the shell closes into one solid.
    ret = bmesh.ops.extrude_face_region(msh, geom=faces)
    for v in ret["geom"]:
        if not isinstance(v, bmesh.types.BMVert):
            continue
        # Radially, from the vertex's OWN position: the offset depends on
        # nothing but its coordinates, so the result cannot depend on the order
        # bmesh happened to return the extruded geometry in. That order is not
        # promised, and the clean-source digest compares two fresh builds.
        r = sqrt(v.co.x * v.co.x + v.co.y * v.co.y)
        if r < 1e-9:
            raise ValueError(f"{name}: a wall vertex sits on the axis")
        s = (r + thickness) / r
        v.co.x *= s
        v.co.y *= s

    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    return emit(msh, name, collection)


def loft_rings(rings, *, closed: bool = True, caps: bool = True,
               name: str = "Loft", collection=None):
    """`prism` for rings of any length: bridge N rings of equal vertex count.

    `prism` is fixed at four points a ring, which is every battered wall and
    roof wedge in the repo and none of the shapes that carry a *profile*. A
    canal's frozen cross-section is fourteen stations; extruding it a short way
    is the only way a structure can continue the canal's own rim into its
    piers instead of stopping against a flat face
    (`references/class-belts-structures.md` -- the wing-wall stub).

    `rings` is a sequence of equal-length point sequences, given in order along
    the sweep. `closed` bridges the last point of a ring back to its first, so
    a closed profile makes a tube; `caps` fills the first and last rings, which
    a solid section wants and an open shell does not.

    Points are world coordinates and nothing is baked around a centre, so
    Object coordinates stay aligned with world space and a procedural material
    reads continuously from the stub into the mass beside it.
    """
    return loft_shells([rings], closed=closed, caps=caps, name=name,
                       collection=collection)


def _ring_cap_uv(ring, verts, us, vs):
    """UVs for one end cap: the ring's own points in the ring's own plane."""
    return {v: (u * us, w * vs)
            for v, (u, w) in zip(verts, texturing.ring_cap_uv(ring))}


def loft_shells(groups, *, closed: bool = True, caps: bool = True,
                uv_scale=None, uv_name: str = "Grain",
                name: str = "Loft", collection=None):
    """`loft_rings` for SEVERAL swept solids emitted as **one mesh**.

    Rings are bridged within a group and never between groups, so N groups give
    N disjoint shells in one object. That is the combination a lapped assembly
    needs and neither sibling can give: courses of thatch, a run of roof tiles,
    a stack of pipes -- overlapping solids (no boolean, per the house rules)
    that still have to be ONE object, because a procedural material samples per
    object and N separately emitted courses render as N slightly different
    reeds.

    Passing every ring to `loft_rings` instead is the trap this exists to
    remove: it bridges the last ring of one course to the first ring of the
    next, which welds the lot into a single shell and hangs a spurious sheet
    across the sweep.

    ## `uv_scale` -- grain that follows a CURVING member

    `uv_scale=(u, v)` (or one float for both) writes a UV layer as the shells
    are built: **`v` runs along the sweep and `u` around the circumference**,
    both in *world arclength* multiplied by the scale, so the number is
    "texture repeats per tile". This is the third mechanism in
    `references/model-materials.md`, which is the ONE place that states what the
    parameterisation does and does not promise -- exactly what is uniform,
    where the closing seam goes and what the fold costs. Do not restate it
    here or in the recipe; `forge/texturing.py` owns the arithmetic and its
    docstrings own the measurements.

    End caps get the ring's own plane -- honest end grain, as `uv_member` gives
    a squared member's cap.

    UVs are assigned AFTER `recalc_face_normals`, by vertex within each face,
    because recalculation may reverse a face's loop cycle.
    """
    groups = [[list(r) for r in g] for g in groups]
    if not groups:
        raise ValueError("loft_shells needs at least one group of rings")

    if uv_scale is None:
        us = vs = None
    else:
        us, vs = (uv_scale if isinstance(uv_scale, (tuple, list))
                  else (uv_scale, uv_scale))

    msh = bmesh.new()
    pending = []
    for rings in groups:
        if len(rings) < 2:
            raise ValueError("every group needs at least two rings")
        n = len(rings[0])
        if any(len(r) != n for r in rings):
            raise ValueError("every ring in a group must have the same "
                             "number of points")
        verts = [[msh.verts.new(p) for p in ring] for ring in rings]
        span = n if closed else n - 1

        if uv_scale is not None:
            upos, vpos = texturing.sweep_uvs(rings, closed=closed)

        for gi, (a, b) in enumerate(zip(verts, verts[1:])):
            for i in range(span):
                j = (i + 1) % n
                f = msh.faces.new([a[i], a[j], b[j], b[i]])
                if uv_scale is not None:
                    pending.append((f, {
                        a[i]: (upos[gi][i] * us, vpos[gi][i] * vs),
                        a[j]: (upos[gi][i + 1] * us, vpos[gi][j] * vs),
                        b[j]: (upos[gi + 1][i + 1] * us, vpos[gi + 1][j] * vs),
                        b[i]: (upos[gi + 1][i] * us, vpos[gi + 1][i] * vs),
                    }))
        if caps and closed:
            for idx in (0, -1):
                f = msh.faces.new(list(verts[idx]))
                if uv_scale is not None:
                    pending.append(
                        (f, _ring_cap_uv(rings[idx], verts[idx], us, vs)))
    msh.normal_update()
    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    if uv_scale is not None:
        layer = msh.loops.layers.uv.new(uv_name)
        for face, table in pending:
            for lp in face.loops:
                lp[layer].uv = table[lp.vert]
    return emit(msh, name, collection)


def uv_member(ob, axis, *, scale: float = 1.0, grain: str = "v",
              name: str = "Grain"):
    """Write per-member UVs on a STRAIGHT member, from its own frame.

    Promoted from an overseer's post build (revs 3.4-3.5) on its second
    consumer, per `skills/forge-model/SKILL.md`.

    The mechanism for every direction-critical squared surface: squared timber,
    planking, anything with grain. Box projection cannot do this job -- it
    picks its plane from the face normal before any Mapping node runs, so
    rotating coordinates to lay image grain along a member smears every face
    normal to the rotated axis.

    * `axis` is the member's long axis and is **measured per member, never
      assumed** -- the noria spoke lesson, in image space.
    * side faces get `v = p.a` (grain along the member) and `u = p.perp`, where
      `perp` is whichever cross-axis lies in the face plane;
    * end caps (`|n.a| > 0.7`) get `u, v = p.b, p.c` -- honest end grain.

    Scale is baked into the UVs, so the material reads `TexCoord.UV` flat and
    ONE shared material serves every member: the orientation lives in the mesh,
    not in the shader. For a member whose path CURVES, this straight-axis frame
    is wrong -- use `loft_shells(uv_scale=...)`.
    """
    axes = texturing.member_axes(axis)
    me = ob.data
    layer = me.uv_layers.new(name=name)
    me.uv_layers.active = layer
    for poly in me.polygons:
        nrm = tuple(poly.normal)
        for li in range(poly.loop_start, poly.loop_start + poly.loop_total):
            pos = tuple(me.vertices[me.loops[li].vertex_index].co)
            layer.data[li].uv = texturing.member_face_uv(
                pos, nrm, axes, scale=scale, grain=grain)
    return ob


def log_row(stations, *, axis: str = "y", segments: int = 10,
            name: str = "Logs", collection=None):
    """A row of round logs lying along one horizontal axis, as **ONE mesh**.

    Rafter tails, joist ends, a stack of poles, a corduroy deck: anything that
    is the same round member repeated along a wall. It is one mesh rather than N
    cylinders for the reason `opening_wall` is one mesh -- a procedural material
    samples per OBJECT, so fifteen separately emitted logs render as fifteen
    slightly different timbers, and each one costs its own modifier stack and
    its own line in a clearance allow-list.

    `mod.array` cannot do this job either: an array repeats one solid at one
    offset, and what makes a row of sawn beam ends read as beam ends rather than
    as dentils is that every log is a different length, radius and height. That
    variation is the caller's, given per station.

    `stations` is `((cross, height, a, b, radius), ...)`: `cross` is the
    position on the horizontal axis the row runs along, `height` the log's axis
    in z, and `a`..`b` the span the log occupies along `axis`. Ends are capped
    flat, which is what a sawn log end is.

    Nothing is baked around a centre, so Object coordinates stay world-aligned
    and the material reads continuously from log to log.
    """
    if axis not in ("x", "y"):
        raise ValueError("axis must be 'x' or 'y'")
    if segments < 3:
        raise ValueError("a log needs at least three segments round it")

    msh = bmesh.new()
    made = 0
    for cross, height, a, b, r in stations:
        if abs(b - a) < 1e-9 or r <= 0.0:
            continue
        rings = []
        for u in (a, b):
            ring = []
            for i in range(segments):
                t = TAU * i / segments
                # The circle stands in the plane square to the run, so a log
                # along y is round in x/z and a log along x is round in y/z.
                off, dz = r * cos(t), r * sin(t)
                p = ((cross + off, u, height + dz) if axis == "y"
                     else (u, cross + off, height + dz))
                ring.append(msh.verts.new(p))
            rings.append(ring)
        lo, hi = rings
        for i in range(segments):
            j = (i + 1) % segments
            msh.faces.new((lo[i], lo[j], hi[j], hi[i]))
        msh.faces.new(list(lo))
        msh.faces.new(list(reversed(hi)))
        made += 1

    if not made:
        raise ValueError(f"{name}: no log had both a length and a radius")

    msh.normal_update()
    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    return emit(msh, name, collection)


def _hash(i: int, salt: float = 0.0) -> float:
    """Deterministic [0,1). Never `random` -- a re-render must reproduce the
    same stone, or the wall crawls between animation frames."""
    x = sin(i * 12.9898 + salt * 78.233) * 43758.5453
    return x - floor(x)


def _corners(hw, hd, h, *, hw_top=None, hd_top=None):
    """Eight corner offsets, allowing a different top section (taper/wedge)."""
    hw_t = hw if hw_top is None else hw_top
    hd_t = hd if hd_top is None else hd_top
    return [
        (-hw, -hd, 0.0), (hw, -hd, 0.0), (hw, hd, 0.0), (-hw, hd, 0.0),
        (-hw_t, -hd_t, h), (hw_t, -hd_t, h), (hw_t, hd_t, h), (-hw_t, hd_t, h),
    ]


def _rough(pts, seed: int, rough: float, chips: int, chip_depth: float):
    """Displace corners, then bite `chips` of them in hard.

    Two different effects and both are needed. The small displacement makes
    every face slightly non-planar so the light breaks across it instead of
    reading as one flat plane; the hard bite on one or two corners is what
    reads as a *chipped* stone rather than a slightly wonky one.
    """
    out = []
    for k, (x, y, z) in enumerate(pts):
        j = rough
        out.append([
            x + (_hash(seed * 8 + k, 1.0) - 0.5) * 2 * j,
            y + (_hash(seed * 8 + k, 2.0) - 0.5) * 2 * j,
            z + (_hash(seed * 8 + k, 3.0) - 0.5) * 2 * j * 0.6,
        ])
    for c in range(chips):
        k = int(_hash(seed, 4.0 + c) * 8) % 8
        # Pull the corner toward the block's centre. A knocked-off arris, not a
        # dent: the corner retreats along all three axes at once.
        for axis in range(3):
            out[k][axis] *= 1.0 - chip_depth
    return [tuple(p) for p in out]


def _solid(pts, centre, yaw, bevel, segments, profile, name, collection):
    bmsh = bmesh.new()
    cx, cy, cz = centre
    ca, sa = cos(yaw), sin(yaw)
    verts = []
    for dx, dy, dz in pts:
        verts.append(bmsh.verts.new(
            (cx + dx * ca - dy * sa, cy + dx * sa + dy * ca, cz + dz)
        ))
    for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
              (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        bmsh.faces.new([verts[i] for i in f])
    bmsh.normal_update()
    if bevel > 0:
        bmesh.ops.bevel(bmsh, geom=list(bmsh.verts) + list(bmsh.edges),
                        offset=bevel, segments=segments, profile=profile,
                        affect="EDGES")
    bmesh.ops.recalc_face_normals(bmsh, faces=bmsh.faces)
    return emit(bmsh, name, collection)


def brick(w: float, d: float, h: float, *, centre=(0.0, 0.0, 0.0), yaw=0.0,
          round: float = 0.022, seed: int = 0, rough: float = 0.012,
          chips: int = 1, chip_depth: float = 0.16, taper: float = 0.0,
          name="Brick", collection=None):
    """A hand-cut stone block: irregular faces, worn arrises, chipped corners.

    A *solid*, never a rectangle with a texture on it. Three things do the work
    and all three are needed:

    * **Rounded arrises** catch the key as a bright rim and drop a soft shadow
      into the joint below. This is what separates courses at 64 px.
    * **Corner displacement** (`rough`) makes faces slightly non-planar, so the
      light breaks across them instead of reading as one flat plane.
    * **Chipped corners** (`chips`) bite one or two arrises off entirely. This
      is the difference between a block that looks quarried and one that looks
      extruded.

    Every block gets its own `seed`, so no two are identical. That beats a set
    of hand-made variants, which repeat visibly once a wall has 200 blocks in
    it.

    `taper` narrows the top, for blocks that have to sit on a slope.
    """
    hw, hd = w / 2.0, d / 2.0
    pts = _corners(hw, hd, h,
                   hw_top=hw * (1.0 - taper), hd_top=hd * (1.0 - taper))
    pts = _rough(pts, seed, rough, chips, chip_depth)
    return _solid(pts, centre, yaw, round, 3, 0.72, name, collection)


def voussoir(w_inner: float, w_outer: float, d: float, h: float, *,
             centre=(0.0, 0.0, 0.0), yaw=0.0, round: float = 0.022,
             seed: int = 0, rough: float = 0.012, chips: int = 1,
             chip_depth: float = 0.16, taper: float = 0.0,
             name="Voussoir", collection=None):
    """A wedge block: narrower on its inner face than its outer.

    **Ring masonry has to be wedges.** A rectangular block centred at radius r
    has its tangential width sized for r, so in a ring its neighbours collide at
    the inner face and splay open at the outer one. No amount of tightening the
    joint fixes that -- it is a shape problem, not a spacing problem. Only a
    trapezoid closes a circle.

    Local axes: +x tangential, +y radial outward, +z up.
    """
    hd = d / 2.0
    hi, ho = w_inner / 2.0, w_outer / 2.0
    ht = 1.0 - taper
    pts = [
        (-hi, -hd, 0.0), (hi, -hd, 0.0), (ho, hd, 0.0), (-ho, hd, 0.0),
        (-hi * ht, -hd, h), (hi * ht, -hd, h),
        (ho * ht, hd, h), (-ho * ht, hd, h),
    ]
    pts = _rough(pts, seed, rough, chips, chip_depth)
    return _solid(pts, centre, yaw, round, 3, 0.72, name, collection)


def _rock_rnd(seed: int, k: int) -> float:
    """Deterministic [0,1) for draw `k` of stone `seed`. CRC32, not `_hash`.

    A rock makes ~60 draws off one seed -- a dozen cloud directions with three
    draws each, plus four per cleave plane, plus the tumble -- and the module's
    sin-based `_hash` decorrelates poorly once its argument gets large: draws
    that should be independent start tracking each other, and the cloud comes
    back with its jitter combed in one direction. CRC32 over the formatted pair
    is flat over the whole index range and costs nothing.

    Never `random`: a re-render must reproduce the same stone, or the charge
    crawls between the 36 frames of the animation loop.
    """
    return zlib.crc32(b"rock:%d:%d" % (seed, k)) / 4294967296.0


def _rock_cloud(n: int, *, seed: int, axes, rough: float):
    """`n` quasi-uniform points on a jittered ellipsoid.

    A **Fibonacci spiral** (golden angle `pi * (3 - sqrt 5)`) rather than a
    random cloud: a random cloud of a dozen points always puts three of them
    nearly in a line somewhere, and the hull answers that with a sliver face
    that shades as a crease. The spiral spreads them by construction.

    But an *unjittered* spiral hulls to a near-regular solid -- every face the
    same size, which reads as a die rather than a stone. So each direction is
    kicked off the spiral and each radius is pulled in by up to `rough`. That
    is what makes the facets unequal before a single plane is cut.
    """
    ga = pi * (3.0 - sqrt(5.0))
    ax, ay, az = axes
    out = []
    for i in range(n):
        # Band centre, then jitter *within* the band: staying inside it keeps
        # the latitudes from crossing, which is what would recreate the
        # three-in-a-line sliver the spiral exists to avoid.
        zc = 1.0 - 2.0 * (i + 0.5) / n
        zc += (_rock_rnd(seed, i * 3) - 0.5) * (1.6 / n)
        zc = max(-0.999, min(0.999, zc))
        ang = ga * i + (_rock_rnd(seed, i * 3 + 1) - 0.5) * 1.2
        s = sqrt(1.0 - zc * zc)
        rad = 1.0 - rough * _rock_rnd(seed, i * 3 + 2)
        out.append([ax * rad * s * cos(ang),
                    ay * rad * s * sin(ang),
                    az * rad * zc])
    return out


def _rock_cleave(pts, *, seed: int, cuts: int, bite: float):
    """Clamp the cloud against `cuts` random half-spaces, **projecting** every
    point outside a plane onto it.

    This is the whole reason the rock is faceted rather than lumpy. Projecting
    several points onto one plane makes them *exactly* coplanar, so the hull
    grows one large planar face there instead of a fan of slightly different
    triangles -- a conchoidal fracture scar, which is how crushed rock actually
    breaks: big flat faces meeting at sharp arrises.

    Measured, and the reason this is a plane cut and not a pulled point: the
    way `brick` chips a corner -- drag one vertex toward the centre -- does not
    work on a hull. Over 8 seeds a point pulled 42% of the way in left the hull
    only 38% of the time, because on a 12-point hull a vertex's neighbours sit
    60-70 degrees away rather than the 90 they sit at on a box, so it stays
    convex and nothing visible happens. A chip on a hull has to be a plane cut.

    `bite` scales how deep a plane may sit, as a fraction of half the cloud's
    extent along that plane's normal.
    """
    out = [list(p) for p in pts]
    for c in range(cuts):
        # Normal drawn as a direction on the sphere, not per-axis, so the cuts
        # are not biased toward the diagonals.
        zc = _rock_rnd(seed, 900 + c * 4) * 2.0 - 1.0
        ang = _rock_rnd(seed, 900 + c * 4 + 1) * TAU
        s = sqrt(max(0.0, 1.0 - zc * zc))
        nx, ny, nz = s * cos(ang), s * sin(ang), zc
        proj = [p[0] * nx + p[1] * ny + p[2] * nz for p in out]
        hi, lo = max(proj), min(proj)
        depth = bite * _rock_rnd(seed, 900 + c * 4 + 2) * (hi - lo) * 0.5
        level = hi - depth
        for k, d in enumerate(proj):
            if d > level:
                over = d - level
                out[k][0] -= over * nx
                out[k][1] -= over * ny
                out[k][2] -= over * nz
    return out


def rock(size: float, *, centre=(0.0, 0.0, 0.0), yaw: float = 0.0,
         seed: int = 0, points: int = 0, aspect=(1.0, 0.78, 0.60),
         rough: float = 0.22, cuts: int = 5, bite: float = 0.60,
         facet_deg: float = 10.0, round: float = 0.012, tumble: float = 0.5,
         name="Rock", collection=None):
    """One piece of broken rock, as a **cleaved convex hull**.

    For crushed feed and product: what falls into a hopper, sits on a grizzly,
    rides a belt, or piles under a jaw. `size` is the nominal long axis in
    tiles, and `aspect` flattens the other two -- rock that has been through
    rolls is not round.

    **Why a hull.** Rock breaks conchoidally: large flat scars meeting at sharp
    arrises. A convex hull gives exactly that by construction -- every face is
    planar and every edge is a genuine crease. A noised icosphere gives
    lumpy-organic instead, which at 13 px reads as a potato. And `brick` cannot
    be talked into it at any parameter setting: it is 8 box corners jittered,
    so it keeps box topology and a box silhouette however hard it is chipped.

    The pipeline, and every stage earns its place:

    * `_rock_cloud` -- jittered Fibonacci spiral, so no slivers and no die.
    * `_rock_cleave` -- plane cuts that *project* points, which is what makes
      several of them exactly coplanar and grows the big fracture scars.
    * `convex_hull`, then its `geom_interior`/`geom_unused`/`geom_holes` are
      **deleted**. A hull swallows one or two cloud points; left behind they
      ship as stray loose verts, and the packer never notices -- they cost
      nothing on screen and turn up later in every BVH and KD-tree check.
    * `dissolve_limit` at `facet_deg` -- merges the triangles the cleave has
      already made coplanar. Skip it and a 12-point rock ships ~18 triangles
      that shade as a curve rather than ~14 facets that shade as fracture.
    * a one-segment `bevel` at `round`, so the arrises catch the key as a rim
      instead of going to a mathematically sharp line that renders as nothing.

    `points=0` derives the count from `size`: 8 at a 4 px fine, 14 at a 13 px
    feed lump. Capped at 18 because past that the facets fall under a shipped
    pixel, every one of them averages with its neighbours, and the rock greys
    out into a blob -- more geometry buying less shape.

    **A hull INSCRIBES its ellipsoid, so `size` is not the bounding box.**
    Measured over 24 seeds at the defaults: the untumbled extents come out at
    0.69 / 0.72 / 0.73 of `size * aspect`, and with the default tumble the
    world-axis box is 0.65 / 0.53 / 0.49 of `size`. Size lumps against a slot
    width with that in hand -- asking for `size = gap` gives a stone that
    rattles through with a third of the gap to spare.

    Placement is baked into the vertices (a seeded tumble about X and Y, then
    `yaw` about Z, then `centre`), never set on `ob.location`, for `box`'s
    reason: procedural materials read Object coordinates, so a stone moved by
    its transform would carry its own grain around with it and a whole pile
    would sample one identical patch.
    """
    n = points if points > 0 else max(8, min(18, int(6 + 20.0 * size)))
    half = size / 2.0
    axes = (half * aspect[0], half * aspect[1], half * aspect[2])

    pts = _rock_cloud(n, seed=seed, axes=axes, rough=rough)
    pts = _rock_cleave(pts, seed=seed, cuts=cuts, bite=bite)

    bm = bmesh.new()
    for x, y, z in pts:
        bm.verts.new((x, y, z))
    bm.verts.ensure_lookup_table()
    res = bmesh.ops.convex_hull(bm, input=bm.verts)
    waste = set(res.get("geom_interior", []))
    waste |= set(res.get("geom_unused", []))
    waste |= set(res.get("geom_holes", []))
    if waste:
        bmesh.ops.delete(bm, geom=list(waste), context="VERTS")

    bmesh.ops.dissolve_limit(bm, angle_limit=radians(facet_deg),
                             verts=list(bm.verts), edges=list(bm.edges))
    if round > 0:
        bmesh.ops.bevel(bm, geom=list(bm.verts) + list(bm.edges), offset=round,
                        segments=1, profile=0.5, affect="EDGES")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    tx = (_rock_rnd(seed, 800) - 0.5) * 2.0 * tumble
    ty = (_rock_rnd(seed, 801) - 0.5) * 2.0 * tumble
    mat = (Matrix.Translation(Vector(centre))
           @ Matrix.Rotation(yaw, 4, "Z")
           @ Matrix.Rotation(ty, 4, "Y")
           @ Matrix.Rotation(tx, 4, "X"))
    bmesh.ops.transform(bm, matrix=mat, verts=list(bm.verts))
    return emit(bm, name, collection)


def brick_run(x0: float, x1: float, y: float, depth: float, z: float, h: float,
              *, count: int, joint: float = 0.004, jitter=None,
              round: float = 0.022, seed0: int = 0, rough: float = 0.012,
              chips: int = 1, name="Brick", collection=None):
    """A straight course of individual bricks laid tight between x0 and x1.

    **The bevel IS the joint.** `bmesh` bevel insets the solid, so two blocks
    sized to their full slot already meet face-to-face with a V-groove between
    them that reads as mortar. Subtracting an explicit gap on top of that is
    what produced the ~10 px of daylight per joint in the first attempt --
    blocks sitting loose like a Jenga tower rather than laid.

    So `joint` is a hairline, and per-block variation goes into depth and
    height, never into width. Width belongs to the course.
    """
    out = []
    span = x1 - x0
    unit = span / count
    for i in range(count):
        j = jitter(i) if jitter else 0.5
        dd = depth * (0.90 + 0.20 * j)
        hh = h * (0.93 + 0.12 * ((i * 7 + 3) % 5) / 4.0)
        cx = x0 + unit * (i + 0.5)
        out.append(brick(unit - joint, dd, hh, centre=(cx, y, z), round=round,
                         seed=seed0 + i * 13, rough=rough, chips=chips,
                         name=f"{name}{i}", collection=collection))
    return out


def brick_ring(radius: float, z: float, h: float, *, count: int, depth: float,
               joint: float = 0.004, phase: float = 0.0, jitter=None,
               round: float = 0.022, tilt: float = 0.0, seed0: int = 0,
               rough: float = 0.012, chips: int = 1, reach: float = 0.0,
               name="Ring", collection=None):
    """A circular course of **wedge** blocks, each turned to face outward.

    Laid as voussoirs, not boxes: the inner face is narrower than the outer, so
    the ring actually closes. Boxes in a ring collide inside and splay outside
    however tight you set the joint -- a shape problem, not a spacing one.

    `tilt` leans each block inward so a corbelled dome's blocks sit on the slope
    rather than stepping as flat plates.
    """
    from ..geom import ring_yaw, voussoir_widths

    out = []
    step = TAU / count
    w_in, w_out = voussoir_widths(radius, depth, count, joint)
    for i in range(count):
        a = phase + i * step
        j = jitter(i) if jitter else 0.5
        hh = h * (0.93 + 0.12 * j)
        # Push each block in or out along its own radius. Without this every
        # block in a course reaches exactly the same distance and the dome reads
        # as scales -- a regular pattern is the tell that it was placed by a
        # loop rather than laid by a person.
        r = radius + (j - 0.5) * 2.0 * reach
        cx, cy = r * cos(a), r * sin(a)
        # ring_yaw, NOT a + pi/2. The intuitive guess sends the block's local +Y
        # at the axis, which flips every wedge -- wide face inward, narrow face
        # out -- and splays the joints open on the visible surface.
        ob = voussoir(w_in, w_out, depth, hh, centre=(cx, cy, z),
                      yaw=ring_yaw(a), round=round, seed=seed0 + i * 17,
                      rough=rough, chips=chips,
                      name=f"{name}{i}", collection=collection)
        if tilt:
            _lean(ob, a, tilt, cx, cy, z + hh / 2.0)
        out.append(ob)
    return out


def _lean(ob, angle: float, tilt: float, cx: float, cy: float, cz: float) -> None:
    """Tilt a ring brick inward about its own base, in mesh space."""
    me = ob.data
    ca, sa = cos(angle), sin(angle)
    ct, st = cos(tilt), sin(tilt)
    for v in me.vertices:
        # into the brick's local radial/vertical plane
        dx, dy, dz = v.co.x - cx, v.co.y - cy, v.co.z - cz
        r = dx * ca + dy * sa
        t = -dx * sa + dy * ca
        r2 = r * ct - dz * st
        z2 = r * st + dz * ct
        v.co.x = cx + r2 * ca - t * sa
        v.co.y = cy + r2 * sa + t * ca
        v.co.z = cz + z2
    me.update()


def revolve(profile, *, segments: int = 48, name="Revolve", collection=None,
            close_bottom: bool = True, close_top: bool = True):
    """Lathe an (r, z) profile around the Z axis.

    Everything turned on a lathe comes from here: cylinders, rims, bezels,
    knobs, chimney courses, flanges, hub caps.
    """
    bm = bmesh.new()
    revolve_into(bm, profile, segments=segments, close_bottom=close_bottom,
                 close_top=close_top)
    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return emit(bm, name, collection)


def revolve_into(bm: bmesh.types.BMesh, profile, *, segments: int = 48,
                 matrix=None, close_bottom: bool = True,
                 close_top: bool = True):
    """`revolve` into an existing bmesh, its Z axis placed by `matrix`.

    For turned hardware that must share one mesh: a ring of rivets round a
    collar, collars along a pipe run. Returns the new faces; the caller
    recalculates normals once the mesh is complete.
    """
    pts = [(float(r), float(z)) for r, z in profile]
    if len(pts) < 2:
        raise ValueError("revolve needs at least two profile points")

    # A profile whose last point repeats its first is a CLOSED section: a tube
    # wall, a drum, a rim. Building a second ring of vertices at that point leaves
    # two *coincident* boundary rings and 2 * segments non-manifold edges -- the
    # shell has a seam down it. It renders as a hairline, and it makes bevel,
    # solidify and normal recalculation all quietly do the wrong thing along that
    # line. Measured on this build before the fix: `bm.tube` accounted for 128
    # non-manifold edges across two objects and the crusher's barrel drum for 90.
    # Reuse the first ring instead, and a closed section then has no ends to cap.
    closed = (len(pts) > 2
              and abs(pts[0][0] - pts[-1][0]) < 1e-9
              and abs(pts[0][1] - pts[-1][1]) < 1e-9)
    if closed:
        pts = pts[:-1]
        close_bottom = close_top = False

    place = Matrix.Identity(4) if matrix is None else matrix
    rings = []
    for r, z in pts:
        if abs(r) < 1e-9:
            rings.append([bm.verts.new(place @ Vector((0.0, 0.0, z)))])
        else:
            rings.append([
                bm.verts.new(place @ Vector((r * cos(TAU * i / segments),
                                             r * sin(TAU * i / segments), z)))
                for i in range(segments)
            ])

    faces = []
    band = rings + [rings[0]] if closed else rings
    for lower, upper in zip(band, band[1:]):
        if len(lower) == 1 and len(upper) == 1:
            continue
        if len(lower) == 1:
            for i in range(segments):
                faces.append(bm.faces.new(
                    (lower[0], upper[i], upper[(i + 1) % segments])))
        elif len(upper) == 1:
            for i in range(segments):
                faces.append(bm.faces.new(
                    (lower[i], lower[(i + 1) % segments], upper[0])))
        else:
            for i in range(segments):
                j = (i + 1) % segments
                faces.append(bm.faces.new((lower[i], lower[j], upper[j], upper[i])))

    if close_bottom and len(rings[0]) > 1:
        faces.append(bm.faces.new(list(reversed(rings[0]))))
    if close_top and len(rings[-1]) > 1:
        faces.append(bm.faces.new(rings[-1]))
    return faces


def cylinder(r: float, h: float, *, z: float = 0.0, segments: int = 48,
             name="Cylinder", collection=None):
    return revolve([(r, z), (r, z + h)], segments=segments, name=name,
                   collection=collection)


def tube(r_outer: float, r_inner: float, h: float, *, z: float = 0.0,
         segments: int = 48, name="Tube", collection=None):
    """Open-ended annulus -- a chimney, a pipe stub, a rim."""
    return revolve(
        [(r_inner, z + h), (r_outer, z + h), (r_outer, z), (r_inner, z),
         (r_inner, z + h)],
        segments=segments, name=name, collection=collection,
        close_bottom=False, close_top=False,
    )


def arc_band(r_inner: float, r_outer: float, depth: float, *,
             start_deg: float = 0.0, end_deg: float = 180.0, segments: int = 24,
             centre=(0.0, 0.0, 0.0), name="Arc", collection=None):
    """Annular sector standing in the XZ plane, extruded along Y.

    A brick arch over a firebox opening. Built as a band rather than by cutting
    a hole in a wall, which is the no-booleans rule: the wall is a left pier, a
    right pier and this arch, overlapping.
    """
    cx, cy, cz = centre
    a0, a1 = start_deg * pi / 180.0, end_deg * pi / 180.0
    bm = bmesh.new()

    front, back = [], []
    for i in range(segments + 1):
        a = a0 + (a1 - a0) * i / segments
        ci, si = cos(a), sin(a)
        front.append((
            bm.verts.new((cx + r_inner * ci, cy, cz + r_inner * si)),
            bm.verts.new((cx + r_outer * ci, cy, cz + r_outer * si)),
        ))
        back.append((
            bm.verts.new((cx + r_inner * ci, cy + depth, cz + r_inner * si)),
            bm.verts.new((cx + r_outer * ci, cy + depth, cz + r_outer * si)),
        ))

    for i in range(segments):
        fi, fj = front[i], front[i + 1]
        bi, bj = back[i], back[i + 1]
        bm.faces.new((fi[0], fi[1], fj[1], fj[0]))      # front face
        bm.faces.new((bi[0], bj[0], bj[1], bi[1]))      # back face
        bm.faces.new((fi[1], bi[1], bj[1], fj[1]))      # outer rim
        bm.faces.new((fi[0], fj[0], bj[0], bi[0]))      # inner rim (the soffit)

    for cap, flip in ((0, False), (segments, True)):
        f, b = front[cap], back[cap]
        quad = (f[0], f[1], b[1], b[0])
        bm.faces.new(quad[::-1] if flip else quad)

    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return emit(bm, name, collection)


def spur_gear(*, teeth: int, module: float, width: float, z: float = 0.0,
              phase: float = 0.0, bore: float = 0.0, hub_r: float = 0.0,
              hub_h: float = 0.0, spokes: int = 0, spoke_w: float = 0.0,
              pressure_deg: float = 20.0, addendum: float = 1.0,
              dedendum: float = 1.25, backlash: float | None = None,
              flank_steps: int = 6, twist_deg: float = 0.0, slices: int = 0,
              name="Gear", collection=None):
    """A **true involute** spur or helical gear. Profile math: `forge.gear`.

    Built in XY about +Z, extruded from `z` to `z + width`, origin on the
    rotation axis so animating is one driver. Tooth *centres* land on
    `phase + i*step`, the convention `cooperage.meshing_phase` assumes.

    Two gears of the same `module` and `pressure_deg` mesh at a centre distance
    of `r_pitch1 + r_pitch2` and nothing else needs checking -- an involute pair
    is **conjugate**, which is the entire reason the involute exists. The old
    generator here made straight-flanked trapezoids, which are not conjugate,
    which is why the crusher's clearance had to be found by sweeping a BVH
    overlap test and still came out three times the calculated value. Read the
    header of `forge/gear.py` before changing any of this.

    Shape knobs, and what they are for:

    * `backlash` is a **linear** clearance at the pitch circle, in tiles.
      Default `0.08 * module`. Spend it: the bevel modifier grows a tooth, and
      LEARNINGS has the case where 0.62 px of backlash carrying 3.6 px of
      modifier growth put the flanks inside each other for a whole loop.
    * `addendum` / `dedendum` in modules. Shortening the addendum is the honest
      way to get a **stubby** tooth: full depth on a 12-tooth wheel tapers to a
      0.9 shipped px tip, where `addendum=0.80` leaves 2.0 shipped px. It also
      relaxes the undercut limit, so it is what makes a low tooth count legal.
    * `pressure_deg` sets the undercut limit at `2*addendum/sin^2(alpha)`.
      Below it `forge.gear` **raises** rather than shipping interfering flanks.
    * `twist_deg` + `slices` make it **helical**: the profile rotates linearly
      up the extrusion. A pair meshes at every section if the two have opposite
      hands (equal and opposite `twist_deg`), because the section phases sum to
      a constant. This is how a long roll avoids projecting its whole length as
      one straight vertical ridge -- see LEARNINGS on the picket fence.
    * `spokes` spaces bars that run right across the wheel, so an even N gives N
      arms and an odd N gives 2N arms.

    The cap is a **one-to-one quad strip** onto an inner ring at the same polar
    angles. The old bridge indexed the inner ring with `int(i*seg/n)`, which
    repeated and skipped vertices and left degenerate faces all round the web:
    those were the shading artifacts on every gear in this project.
    """
    from forge.gear import Gear, outline

    if teeth < 5:
        raise ValueError("spur_gear needs at least 5 teeth")
    g = Gear(teeth=teeth, module=module, pressure_deg=pressure_deg,
             addendum=addendum, dedendum=dedendum,
             backlash=0.08 * module if backlash is None else backlash)
    pts = outline(g, phase=phase, flank_steps=flank_steps)
    n = len(pts)

    r_inner = max(bore, g.r_root * 0.55) if bore else g.r_root * 0.55
    # One web vertex per outline vertex, at **uniform** angular spacing, so the
    # cap is a one-to-one quad strip. Uniform rather than angle-matched: the
    # outline carries two vertices at the same polar angle where the radial flank
    # foot meets the base circle, and matching those would put two coincident
    # vertices in one quad -- the exact degeneracy this rewrite exists to remove.
    # Both rings are monotonic in angle, so every quad is a simple planar
    # trapezoid however sheared it gets, and the annulus is covered exactly once.
    a0 = atan2(pts[0][1], pts[0][0])
    inner = [(r_inner * cos(a0 + TAU * i / n), r_inner * sin(a0 + TAU * i / n))
             for i in range(n)]

    n_slices = max(1, slices) if twist_deg else 1
    twist = twist_deg * pi / 180.0

    bm = bmesh.new()
    rings, webs = [], []
    for k in range(n_slices + 1):
        t = k / n_slices
        a = twist * t
        ca, sa = cos(a), sin(a)
        zz = z + width * t
        rings.append([bm.verts.new((x * ca - y * sa, x * sa + y * ca, zz))
                      for x, y in pts])
        # The web only needs the two end rings unless it is being walled in for
        # a spoked wheel. Building one per slice regardless left 4140 **loose
        # vertices** in a 16-slice helical roller -- harmless to the render, but
        # 44% of the part's vertex count, and they land in every KD-tree and BVH
        # check downstream.
        if spokes > 0 or k in (0, n_slices):
            webs.append([bm.verts.new((x * ca - y * sa, x * sa + y * ca, zz))
                         for x, y in inner])

    # Tooth flanks, root lands and tip lands: one quad per outline edge per
    # slice. A helical flank approximated by chords lies *inside* the true
    # helicoid, so faceting can only add clearance, never take it away.
    for k in range(n_slices):
        lo, hi = rings[k], rings[k + 1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((lo[i], lo[j], hi[j], hi[i]))

    def _cap(outer, web, flip):
        for i in range(n):
            j = (i + 1) % n
            quad = (outer[i], outer[j], web[j], web[i])
            bm.faces.new(quad[::-1] if flip else quad)

    _cap(rings[0], webs[0], False)
    _cap(rings[-1], webs[-1], True)

    if spokes > 0:
        # Open web: keep the bore hollow and add radial straps. Overlap, never
        # boolean.
        for k in range(n_slices):
            lo, hi = webs[k], webs[k + 1]
            for i in range(n):
                j = (i + 1) % n
                bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    elif bore > 0.0:
        # **`bore` bores.** It used to only shrink the web ring and then cap it
        # with a solid disc, so `spur_gear(bore=0.43)` returned a solid gear and
        # the only way to get a hole was to ask for spokes -- which then draw
        # straps across it. That cost a render: the crusher's spring barrel was
        # built as a bored rim with the mainspring visible through it, and came
        # back as a blank brass disc.
        #
        # One wall from the front web ring to the back one. `webs` holds only the
        # two end rings when there are no spokes, so it is indexed rather than
        # walked -- and a twisted pair just makes the wall a helicoid, which is
        # correct for a helical gear with a hole in it.
        lo, hi = webs[0], webs[-1]
        for i in range(n):
            j = (i + 1) % n
            bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    else:
        bm.faces.new(list(reversed(webs[0])))
        bm.faces.new(webs[-1])

    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = emit(bm, name, collection)

    if hub_r > 0 and hub_h > 0:
        hub = cylinder(hub_r, hub_h, z=z, segments=32, name=name + "_Hub",
                       collection=collection)
        hub.parent = ob
    if spokes > 0:
        # Default is a fraction of the bore, which is right for a small gear
        # and wrong for a 1 m wheel -- there it gives fat blades that read as
        # a turbine. Pass `spoke_w` to set it absolutely.
        strap_w = spoke_w if spoke_w > 0 else r_inner * 0.28
        # The second half of an even count would lie on the first half's bars.
        for i in range(spokes if spokes % 2 else spokes // 2):
            a = phase + TAU * i / spokes
            strap = box(r_inner * 2.0, strap_w, width, centre=(0, 0, z),
                        name=f"{name}_Spoke{i}", collection=collection)
            strap.rotation_euler = (0.0, 0.0, a)
            strap.parent = ob
    return ob


def rivet(r: float = 0.02, h: float = 0.012, *, at=(0.0, 0.0, 0.0), axis="Z",
          segments: int = 12, name="Rivet", collection=None):
    """Domed rivet head. Cheap: 12 segments is plenty at 64 px per tile."""
    ob = revolve(
        [(0.0, h), (r * 0.7, h * 0.92), (r, h * 0.5), (r, 0.0)],
        segments=segments, name=name, collection=collection,
    )
    ob.location = at
    if axis == "Y":
        ob.rotation_euler = (pi / 2.0, 0.0, 0.0)
    elif axis == "X":
        ob.rotation_euler = (0.0, pi / 2.0, 0.0)
    return ob


def rivet_line(count: int, start, end, *, r: float = 0.02, h: float = 0.012,
               axis="Z", collection=None, name="Rivets"):
    """Evenly spaced rivets between two points. Returns the list of objects."""
    a, b = Vector(start), Vector(end)
    out = []
    for i in range(count):
        t = 0.0 if count == 1 else i / (count - 1)
        out.append(rivet(r, h, at=tuple(a.lerp(b, t)), axis=axis,
                         name=f"{name}{i}", collection=collection))
    return out


def transport_frames(points):
    """Twist-free `(u, v)` frames along a path, by **parallel transport**.

    `loft`'s own frames, exposed. Extracted rather than copied because a sweep
    that has to land in ONE mesh with its siblings cannot call `loft` at all --
    `loft` emits an object per call, and the repeat-and-instance rule wants N
    tapered members as one object, which is `loft_shells` over explicit rings.
    Building those rings needs exactly this frame and nothing else, and the
    alternative (a build-local copy of the transport loop) is the duplicated
    maths that drifts from the primitive it was copied out of.

    Returns one `(u, v)` pair per point: an orthonormal basis of the plane
    perpendicular to the local tangent, rotated minimally from its predecessor.
    Parallel transport is what avoids the twist a naive Frenet frame introduces
    at an inflection -- a reed hull's sheer has one at each end.
    """
    pts = [Vector(p) for p in points]
    if len(pts) < 2:
        raise ValueError("transport_frames needs at least two points")

    tangents = []
    for i, _ in enumerate(pts):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == len(pts) - 1:
            t = pts[-1] - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        tangents.append(t.normalized())

    ref = Vector((0.0, 0.0, 1.0))
    if abs(tangents[0].dot(ref)) > 0.95:
        ref = Vector((1.0, 0.0, 0.0))
    normal = (ref - tangents[0] * ref.dot(tangents[0])).normalized()

    frames = []
    for i, t in enumerate(tangents):
        if i > 0:
            prev = tangents[i - 1]
            axis = prev.cross(t)
            if axis.length > 1e-9:
                angle = prev.angle(t)
                normal = normal.copy()
                normal.rotate(
                    __import__("mathutils").Quaternion(axis.normalized(), angle)
                )
            normal = (normal - t * normal.dot(t)).normalized()
        frames.append((normal.copy(), t.cross(normal).normalized()))
    return frames


def loft(points, radii, *, segments: int = 16, name="Loft", collection=None):
    """Sweep a circle along a path using parallel-transport frames.

    Parallel transport avoids the twist you get from naive Frenet frames on a
    curve with an inflection. Pipes, horns, flues, spring ribbons.

    ONE object per call. For N swept members that have to share an object --
    which is what the repeat-and-instance rule asks of a run of reed bundles or
    a stack of pipes -- build the rings from `transport_frames` and hand the
    groups to `loft_shells`.
    """
    pts = [Vector(p) for p in points]
    if len(pts) < 2:
        raise ValueError("loft needs at least two points")
    if len(radii) != len(pts):
        raise ValueError("loft needs one radius per point")

    frames = transport_frames(pts)

    bm = bmesh.new()
    rings = []
    for p, r, (u, v) in zip(pts, radii, frames):
        rings.append([
            bm.verts.new(p + (u * cos(TAU * i / segments)
                              + v * sin(TAU * i / segments)) * r)
            for i in range(segments)
        ])
    for lower, upper in zip(rings, rings[1:]):
        for i in range(segments):
            j = (i + 1) % segments
            bm.faces.new((lower[i], lower[j], upper[j], upper[i]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return emit(bm, name, collection)


def attach(child: bpy.types.Object, parent: bpy.types.Object) -> None:
    """Parent `child` to `parent` **without moving it**.

    Plain `child.parent = p` re-reads the child's existing transform as being
    in the parent's space, so anything built at world coordinates and then
    parented gets the parent's location and rotation applied a second time and
    flies off. Setting the parent inverse is what "Keep Transform" does in the
    UI.

    `matrix_basis` rather than `matrix_world` on purpose: it is derived
    straight from loc/rot/scale, so this is exact without a depsgraph update,
    which a headless build has no cheap way to force.
    """
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_basis.inverted()


# The surge profile itself lives in `forge.geom`, which is pure -- a build's
# tests have to walk it and system Python has no bmesh. Re-exported here so the
# call sites in this module read naturally.
from ..geom import surge_turns  # noqa: E402,F401


def spin_driver(ob: bpy.types.Object, *, turns: float, frames: int,
                axis: str = "Z", phase: float = 0.0, bites: int = 0,
                amp: float = 0.0, harmonics=()) -> None:
    """Keyframe a full-cycle rotation that loops seamlessly.

    `turns` is revolutions across the whole sheet. For a gear, pass
    turns = 1 / teeth * n so the last frame lands exactly one tooth short of
    the first -- frame 0 and frame `frames` are then identical and the loop is
    invisible.

    `bites` and `amp` make the rotation **uneven**: a machine that gathers
    speed between bites and gives it back into one. Two keys become one per
    frame, following `surge_turns`, and the curve gets a CYCLES modifier in
    REPEAT_OFFSET mode -- without it, `--stage clearance` extrapolates past
    the last key at whatever rate the loop happened to end on and sweeps the
    relative-engagement cycle at the wrong speed, which is a gate that passes
    for the wrong reason.

    **Give every geared part the same `bites` and `amp`.** They are one rigid
    train; a flywheel that surges while the rolls run metronomically is a
    worse lie than no variation at all.
    """
    idx = "XYZ".index(axis)
    ob.rotation_mode = "XYZ"
    start = list(ob.rotation_euler)
    start[idx] = phase
    ob.rotation_euler = start
    if bites and amp:
        keys = range(frames + 1)
    else:
        keys = (0, frames)
    for f in keys:
        rot = list(start)
        rot[idx] = phase + TAU * (surge_turns(turns, f, frames, bites=bites,
                                              amp=amp, harmonics=harmonics)
                                  if bites and amp else turns * f / frames)
        ob.rotation_euler = rot
        ob.keyframe_insert("rotation_euler", index=idx, frame=f)
    from .anim import fcurves

    for fc in fcurves(ob.animation_data.action):
        if fc.data_path == "rotation_euler" and fc.array_index == idx:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
            if bites and amp and not fc.modifiers:
                cyc = fc.modifiers.new(type="CYCLES")
                cyc.mode_before = "REPEAT_OFFSET"
                cyc.mode_after = "REPEAT_OFFSET"


def key_channel(ob: bpy.types.Object, data_path: str, index: int,
                values, *, cyclic: bool = True) -> None:
    """Keyframe one transform channel from a per-frame list of values.

    `spin_driver` covers the part that turns at a constant rate all loop.
    This covers everything that does not: a bearing that **slides** out on a
    bite and comes back, the crank it drives, the spring it compresses. One
    value per frame, frame `i` taking `values[i]`, so the profile is computed
    in the build's pure-Python `layout` -- where a test can walk it -- rather
    than shaped here.

    `values[0]` and `values[-1]` must be equal for the loop to close, and the
    caller is what has to guarantee it: this asserts rather than wrapping,
    because silently closing a curve that the arithmetic did not close hides
    exactly the defect the check exists to find.

    LINEAR keys plus a CYCLES modifier, for the same reason `spin_driver` has
    one -- `--stage clearance` reads past the last key and would otherwise
    extrapolate the motion off the end of the stroke.
    """
    if len(values) < 2:
        raise ValueError("key_channel needs at least two frames")
    if abs(values[0] - values[-1]) > 1e-9:
        raise ValueError(
            f"{ob.name}.{data_path}[{index}] starts at {values[0]} and ends at "
            f"{values[-1]}, so the sheet's last frame does not match its first "
            f"and the loop shows a jump")
    for f, v in enumerate(values):
        cur = list(getattr(ob, data_path))
        cur[index] = v
        setattr(ob, data_path, cur)
        ob.keyframe_insert(data_path, index=index, frame=f)
    from .anim import fcurves

    for fc in fcurves(ob.animation_data.action):
        if fc.data_path == data_path and fc.array_index == index:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
            if cyclic and not fc.modifiers:
                cyc = fc.modifiers.new(type="CYCLES")
                cyc.mode_before = "REPEAT_OFFSET"
                cyc.mode_after = "REPEAT_OFFSET"


def gear_turns(teeth: int, teeth_per_cycle: int = 1) -> float:
    """Revolutions that advance a gear by a whole number of teeth."""
    return teeth_per_cycle / teeth

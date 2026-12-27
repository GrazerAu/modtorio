"""Industrial fittings for Blender. Sizes are in tiles, angles in radians unless named otherwise.

Use `flange_sizes` for thin bolted sheet-pipe joints along a run. The heavier cast
elbow in `forge.bl.parts.pipework.flange_size` follows the cast-iron construction rules.
Use `forge.connections.fitting` at a fluid port.

Each builder accepts a keyword-only `materials` callable taking a class and variant
(and `moving=True` for moving parts). It defaults to `forge.bl.core_materials.material`.
Explicit part materials and an existing host finish take precedence. Size and timing
helpers can be imported under system Python.
"""
from __future__ import annotations

from bisect import bisect_left
from fractions import Fraction
from functools import wraps
from math import acos, asin, atan2, ceil, cos, gcd, hypot, isfinite, lcm, pi, radians, sin, sqrt, tan, tau

import numpy as np

from forge import construction, pipe_settle

PUBLIC = (
    "riveted_seam", "flange_sizes", "bolted_flange", "wheel_sizes", "handwheel",
    "bolted_strap", "bend_sizes", "seam_end_on_bend", "riveted_bend", "riveted_pipe",
    "gear_sizes", "open_gear", "loop_turns", "pegged_bevel_pair", "laced_belt",
    "belt_travel", "plinth_sizes", "cast_plinth", "valve_sizes", "globe_valve",
    "saddle_sizes", "timber_saddle", "sight_glass",
)

# Riveted seam. Lengths off the reference condensate pipe, radius 0.205.
HEAD_R = 0.019                 # the standard rivet head, 0.038 across, along a drum and round it. No caller changes it
HEAD_H = 0.9                   # head height over head radius
SEAM_PITCH = 0.155             # least spacing along the seam; the heads spread to fill the run
SEAM_GAUGE = 0.045             # each row's distance from the joint line
JOINT_PITCH = tau * 0.205 / 14
JOINT_GAUGE = 0.032
HEAD_CLEAR = 2.5 * HEAD_R      # least distance between the head centres of two seams: half a head's radius shows between them
JOINT_LEAST = 2 * JOINT_GAUGE + HEAD_CLEAR     # 0.1115, least distance between two seams round one drum
LINE_R, JOINT_LINE_R = 0.0035, 0.0028

# Riveted bend. The standard bend is 2.2 pipe radii in four pieces.
BEND_RATIO = 2.2
BEND_TURN = pi / 6             # most that one seam turns the pipe
BEND_ROWS = (JOINT_GAUGE,)     # each row's distance past the joint line, toward the second pipe. One row, a lapped joint
LAP_LEAST = JOINT_GAUGE + 1.5 * HEAD_R + JOINT_LINE_R      # 0.0633, one seam to the next: half a head's radius shows past the row
HEAD_BESIDE = HEAD_R + 2 * LINE_R                          # 0.026, least distance from a head's centre to a long seam's line
BEND_THIN = 0.0445             # least pipe radius where a long seam passes between the heads of a row of five
BEND_TIGHT = 1.2               # least bend radius over the pipe's

# Riveted pipe that finds its own way. Reference sizes, pipes 0.29 and 0.17 across.
PIPE_BEND = 2.1                # bend radius over the pipe's, or more on a thin pipe
PIPE_TURN = radians(27)        # what a joint in a bend turns the pipe
PIPE_JOINT = radians(40)       # most that one joint may turn it
PIPE_SHARP = 1.3               # most that a bend may be sharper than the radius asked for
PIPE_PIECE, PIPE_PIECES = 2.6, (0.18, 0.29)    # a straight piece's length over the pipe's radius, and its limits
PIPE_LAP = 0.007               # how far each piece stands over the next at a joint
PIPE_SKIN = 0.018              # from the sheet to what the pipe rests on: the lap and a rivet head
PIPE_SINK = 0.010              # most that a flat piece may cut into the edge or the round it lies against: under a pixel
STRUCK_H, STRUCK_FACE, STRUCK_SIDES = 0.38, 0.70, 9    # a hammered head's height and its struck face, over its radius
COLLAR_WIDE, COLLAR_THICK = (0.050, 0.062), 0.013      # of the collar on a wall, for a pipe under 0.20 across and for others

# Flange. Ratios off the reference port: 0.305 pipe, 0.398 flange, 0.047 plate, nuts 0.026 x 0.045.
NUT_R, NUT_MIN = 0.026 / 0.305, 0.018
COLLAR, PLATE, NUT_H = 0.093 / 0.026, 0.047 / 0.026, 0.045 / 0.026     # over the nut radius

# Gears. The bevel wheel is the reference, 0.72 across, as (distance along its shaft from the crossing, radius). A tooth's
# third number is half its thickness. Its inner end is the outer one drawn in toward the crossing, 1.62 times smaller.
GEAR_WINDOW = 0.045            # least opening between two arms, three pixels at 64 to the tile
GEAR_MODULE = 0.01             # least module: under it a tooth is thinner than a pixel
BEVEL_RIM = ((0.232, 0.179), (0.258, 0.135), (0.335, 0.135), (0.362, 0.176), (0.400, 0.186), (0.400, 0.273), (0.371, 0.278))
BEVEL_NAVE = ((0.178, 0.086), (0.178, 0.113), (0.207, 0.125), (0.390, 0.125), (0.423, 0.108), (0.423, 0.086))
BEVEL_TOOTH = ((0.3776, 0.2677, 0.0440), (0.3550, 0.2964, 0.0488), (0.3488, 0.3037, 0.0486), (0.3425, 0.3110, 0.0471),
               (0.3360, 0.3182, 0.0449), (0.3294, 0.3255, 0.0419), (0.3227, 0.3326, 0.0384), (0.3158, 0.3395, 0.0342),
               (0.3088, 0.3464, 0.0295), (0.3017, 0.3530, 0.0243), (0.2945, 0.3594, 0.0187))

# The strap and its fasteners have separate construction rules.
STRAP_TAG, BOLT_TAG = ("iron-pale", "plate"), ("iron-pale", "cast")
HEAD_MARGIN = 1.25             # least strap width over the bolt head's diameter

# Belt
BELT_STEP = radians(7.5)       # most that one flat of the belt turns round its wheel

# Plinth, valve, saddle and sight glass
WINDOW_LEAST = 0.045           # least gap that shows: three pixels at 64 to the tile
PLINTH_HIGH, PLINTH_OUT = 0.275, 0.05
PLINTH_PITCH = tau * 0.47 / 16                  # between bolts: sixteen under a vessel 0.88 across
PLINTH_LEAST = 0.055           # least vessel radius: six heads 0.04 across then stand three pixels apart
VALVE_LEAST = 0.07             # least pipe radius whose bonnet stands higher than the flanges
VALVE_CLEAR = 0.01875          # from the round body to a flange's back: 0.38 of pipe in all where the pipe is 0.20 across
GLASS_LEAST = 0.38             # least tank radius: the frame's sides then stand 0.052 further off the wall than its middle


# ------------------------------------------------------------------------------ shared
def _vec(v):
    from mathutils import Vector
    return Vector(tuple(float(x) for x in v))


def _frame(at, z, x=None):
    """A matrix at `at` with Z along `z` and X along `x`, or level when `x` is not given."""
    from mathutils import Matrix
    z = _vec(z).normalized()
    if x is None:
        up = _vec((0, 1, 0)) if abs(z.z) > 0.98 else _vec((0, 0, 1))
        x = up.cross(z)
    x = _vec(x)
    x = (x - z * x.dot(z)).normalized()
    m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = _vec(at)
    return m


def _takes_back(build):
    """`build`, made to remove the objects and meshes it added when it raises. Materials and collections stay."""
    @wraps(build)
    def call(*args, **kwargs):
        import bpy
        objects, meshes = set(bpy.data.objects), set(bpy.data.meshes)
        try:
            return build(*args, **kwargs)
        except BaseException:
            for ob in set(bpy.data.objects) - objects:
                bpy.data.objects.remove(ob)
            for me in set(bpy.data.meshes) - meshes:
                bpy.data.meshes.remove(me)
            raise
    return call


def _emit(bm, name, material, collection, host=None, smooth=50.0):
    """The finished object of `bm`: outward normals, sharp edges past `smooth` degrees, one material, and the space and wear
    of `host` when there is one."""
    import bmesh
    from forge import connections
    from forge.bl import bm as fbm
    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = fbm.emit(bm, name, collection)
    fbm.shade_auto(ob, smooth)
    fbm.set_material(ob, material)
    return connections.adopt(ob, host) if host is not None else ob


def _resolve(resolver, cls, variant, *, moving=False):
    if resolver is None:
        from forge.bl.core_materials import material as resolver
    if moving:
        return resolver(cls, variant, moving=True)
    return resolver(cls, variant)


def _finish(resolver, material, host, cls, variant):
    if material is not None:
        return material
    slots = [s.material for s in host.material_slots if s.material] if host is not None else []
    return slots[0] if slots else _resolve(resolver, cls, variant)


def _heads(bm, places, r, h, *, sides, dome):
    """Add fastener heads to `bm`: `places` holds (point, outward) pairs, each point on the face the head sits on."""
    from forge.bl import bm as fbm
    profile = [(0, -0.004), (r, -0.004), (r, h * 0.45), (r * 0.7, h * 0.9), (0, h)] if dome else \
        [(0, -0.004), (r, -0.004), (r, h * 0.8), (r * 0.82, h), (0, h)]
    for p, n in places:
        fbm.revolve_into(bm, profile, segments=sides, matrix=_frame(p, n))
    return bm


def _struck(bm, places, r):
    """Add hammered rivet heads to `bm`: low, spread a little unevenly, each top struck flat at its own small angle. `places`
    is as for `_heads`. The same places always give the same heads."""
    dice, k = np.random.default_rng(len(places)), STRUCK_SIDES
    for p, n in places:
        place, h = _frame(p, n), r * STRUCK_H * dice.uniform(0.88, 1.12)
        turn, lean, tip = dice.uniform(0, tau), dice.uniform(0, tau), dice.uniform(0.06, 0.16)
        wide, off, rings = 1 + dice.uniform(-0.09, 0.09, k), dice.uniform(0, 0.12) * r, []
        for share, z, struck in ((1.0, -0.004, 0), (1.04, h * 0.22, 0), (0.92, h * 0.80, 0.4), (STRUCK_FACE, h, 1)):
            rings.append([bm.verts.new(place @ _vec((r * share * wide[j] * cos(a) + struck * off * cos(lean),
                                                     r * share * wide[j] * sin(a) + struck * off * sin(lean),
                                                     z + struck * r * share * tip * cos(a - lean))))
                          for j, a in enumerate(turn + tau * i / k for i in range(k))])
        for a, b in zip(rings, rings[1:]):
            for j in range(k):
                bm.faces.new((a[j], a[(j + 1) % k], b[(j + 1) % k], b[j]))
        bm.faces.new(rings[0][::-1])
        bm.faces.new(rings[-1])
    return bm


def _wires(bm, runs, sides=8):
    """Add round wires to `bm`: `runs` holds (points, radius, closed)."""
    for pts, r, closed in runs:
        n, rings = len(pts), []
        for i, p in enumerate(pts):
            a = pts[i - 1] if closed or i else p
            b = pts[(i + 1) % n] if closed or i < n - 1 else p
            f = _frame(p, b - a)
            rings.append([bm.verts.new(f @ _vec((r * cos(tau * k / sides), r * sin(tau * k / sides), 0)))
                          for k in range(sides)])
        for a, b in zip(rings, rings[1:] + (rings[:1] if closed else [])):
            k0 = min(range(sides), key=lambda k: (b[k].co - a[0].co).length)   # the frame turns over at the vertical
            for k in range(sides):
                bm.faces.new((a[k], a[(k + 1) % sides], b[(k0 + k + 1) % sides], b[(k0 + k) % sides]))
        if not closed:
            bm.faces.new(rings[0][::-1])
            bm.faces.new(rings[-1])
    return bm


# ------------------------------------------------------------------------------ riveted seam
def _meets(name, which, crossing, point, inward):
    """Refuse a seam whose end `point` is off the joint line of `crossing`, another seam's [rivets, joint lines], or whose own
    line, running `inward` from there, passes through one of its rivets."""
    try:
        heads, lines = (np.array([tuple(ob.matrix_world @ v.co) for v in ob.data.vertices]) for ob in crossing)
        a, b = (lines[[e.vertices[k] for e in crossing[1].data.edges]] for k in (0, 1))
    except (AttributeError, TypeError, ValueError):
        raise ValueError(f"{name}: say what the {which} of the seam meets: \"edge\", \"seam\" with a joint listed there, or the "
                         f"[rivets, joint lines] of the seam it runs into; found {crossing!r}") from None
    p, d = np.array(tuple(point)), np.array(tuple(inward))
    ab = b - a                                       # to the wire's edges: its points may stand 0.05 apart
    f = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    gap = np.linalg.norm(a + f[:, None] * ab - p, axis=1).min()
    if gap > 0.01:
        raise ValueError(f"{name}: the {which} of the seam stops {gap:.3f} from the seam it should run into")
    q = heads - p
    run = np.clip(q @ d, 0, 2 * JOINT_GAUGE)
    if np.linalg.norm(q - run[:, None] * d, axis=1).min() < 2 * LINE_R:
        raise ValueError(f"{name}: at its {which} the seam runs through a rivet of the seam it meets; turn `side` a little")


def _sheet_edge(name, which, host, point, normal, outward, radius):
    """Refuse an "edge" end at axis `point` where the mesh of `host` has no sheet at `radius`, or where its sheet carries on
    `outward` past the end. Modifiers are not read."""
    from mathutils.bvhtree import BVHTree
    tree = BVHTree.FromPolygons([host.matrix_world @ v.co for v in host.data.vertices],
                                    [tuple(f.vertices) for f in host.data.polygons])

    def height(step):
        foot = point + outward * step
        hit = tree.ray_cast(foot + normal * (radius + 0.05), -normal, radius + 0.05)[0]
        return None if hit is None else (hit - foot).dot(normal)
    inside, beyond = height(-0.01), height(0.02)
    if inside is None or abs(inside - radius) > 0.01:
        raise ValueError(f"{name}: {host.name} has no sheet of radius {radius:.3f} under the {which} of the seam")
    if beyond is not None and abs(beyond - inside) < 0.004:
        raise ValueError(f"{name}: the {which} of the seam is not at an edge, the sheet of {host.name} carries on past it; run "
                         "`path` to the edge, or list a joint there and call the end a \"seam\"")


@_takes_back
def riveted_seam(name, path, radius, *, side=None, ends=None, joints=(), host=None, material=None, collection=None, materials=None):
    """The riveted seams of one copper drum or pipe: two rows of domed heads with a fine joint line between them.

    `path` is the drum's centreline, two or more points; sample a bend closely. `side` points from the axis toward the
    seam along the drum, and leaving it out leaves that seam out. The game camera sees (0, -1, 1) best. `joints` holds the
    distances along `path` where a sheet ends, each given a seam right round. Two joints stand at least 0.112 apart, so that
    their rows clear each other. That is checked between the joints of this call and the seams `ends` names, not against a
    seam another call drew that `ends` leaves out.

    A seam along the drum never stops in open sheet. `path` is its full run: the joint line reaches both
    ends, and the last head sits half a rivet step from an edge. `ends` says what the (start, finish) meet, and is needed
    with `side`. Each is one of:

    - "edge": the edge of the sheet. With a mesh `host` this is checked: the host must have its sheet under the end, and
      0.02 past it the sheet must be gone or have turned away by 0.004. A smooth domed end is no edge, so give it a "seam".
      Without a host, or with one that is not a mesh, nothing is checked and no warning is given: it is the caller's word.
    - "seam": a seam round the drum that this call draws. `joints` must list that end, 0 or the path's length.
    - the [rivets, joint lines] another call returned: a seam already built. The end must lie on its joint line, and this
      seam must pass between its rivets. To stagger two courses, turn `side` by a whole number of its rivet steps. The
      end may stand 0.01 off that line and no more, so a course let into the next may differ from it by 0.01 in radius.

    Any other end is a ValueError. Only the two ends are checked. A seam that crosses a window, or a gap between two sheets,
    is accepted and hangs in the air there, so give each sheet its own call.

    When the host check refuses an end that looks right:

    - A rim standing 0.02 or more proud at the end hides the sheet. End `path` at the rim's inner face.
    - A host just moved or parented still has its old place. Call `bpy.context.view_layer.update()` first.
    - On a drum of few flat sides the middle of a flat lies inside `radius`. More than 0.01 inside is refused, as on twelve
      sides at 0.40. Turn `side` to a corner, or give the drum more sides.

    Heads keep clear of every seam they cross or meet. Every head is 0.038 across, and the spacing is fixed: a longer seam or
    a larger drum takes more heads.

    The heads take the first material of `host`, the drum's object, with its space and wear. Without a host they are
    `copper.rubbed`. Returns [heads, lines]. `heads["fastener_count"]` is the count, and `heads["forge_seam_ends"]` what the
    ends meet, for a reviewer to hold against the picture."""
    import bmesh
    path = [_vec(p) for p in path]
    runs = [0.0]
    for a, b in zip(path, path[1:]):
        runs.append(runs[-1] + (b - a).length)
    total, places, joint_places, wires = runs[-1], [], [], []
    if len(set(runs)) != len(path) or len(path) < 2:
        raise ValueError(f"{name}: a centreline needs two or more different points")
    if any(not -1e-4 <= s <= total + 1e-4 for s in joints):
        raise ValueError(f"{name}: joints lie outside the centreline's length {total:.3f}")
    joints = [min(max(s, 0.0), total) for s in joints]
    if side is None and not joints:
        raise ValueError(f"{name}: give a side, joints or both")
    legs = [(b - a).normalized() for a, b in zip(path, path[1:])]
    at_point = [(legs[max(i - 1, 0)] + legs[min(i, len(legs) - 1)]).normalized() for i in range(len(path))]

    def at(s):
        i = min(max(1, bisect_left(runs, s)), len(runs) - 1)
        f = (s - runs[i - 1]) / (runs[i] - runs[i - 1])
        return path[i - 1].lerp(path[i], f), at_point[i - 1].lerp(at_point[i], f).normalized()

    def square(t):
        """The seam's side at tangent `t`, and the direction across the seam."""
        n = _vec(side) if side is not None else _frame((0, 0, 0), t).col[0].to_3d()
        n = n - t * n.dot(t)
        if n.length < 1e-3:
            raise ValueError(f"{name}: side {tuple(side)} runs along the drum")
        n.normalize()
        return n, t.cross(n)

    if side is not None:
        if ends is None or isinstance(ends, str) or len(ends) != 2:
            raise ValueError(f"{name}: say what the start and the finish of the seam meet, as ends=(start, finish)")
        ends = ["edge" if isinstance(e, str) and e == "edge" else e for e in ends]
        clear = JOINT_GAUGE + HEAD_CLEAR
        for which, end, s, sign in (("start", ends[0], 0.0, 1), ("finish", ends[1], total, -1)):
            listed = any(abs(j - s) < 1e-4 for j in joints)
            if end == "edge":
                if listed:
                    raise ValueError(f"{name}: a joint stands at the {which}, so that end meets a \"seam\", not an \"edge\"")
                if host is not None and host.type == "MESH":
                    p, t = at(s)
                    _sheet_edge(name, which, host, p, square(t)[0], t * -sign, radius)
            elif end == "seam":
                if not listed:
                    raise ValueError(f"{name}: the {which} is to meet a seam, but no joint is listed at {s:.3f}")
            else:
                p, t = at(s)
                _meets(name, which, end, p + square(t)[0] * (radius + 0.001), t * sign)
        inner = sorted(s for s in joints if 1e-4 < s < total - 1e-4)
        starts = [0.0 if ends[0] == "edge" else clear] + [s + clear for s in inner]
        stops = [s - clear for s in inner] + [total if ends[1] == "edge" else total - clear]
        for s0, s1 in zip(starts, stops):
            if s1 - s0 < 2 * HEAD_R:
                continue
            count = max(1, int((s1 - s0) / SEAM_PITCH))
            for j in range(count):
                p, t = at(s0 + (s1 - s0) * (j + 0.5) / count)
                n, across = square(t)
                for a in (-SEAM_GAUGE / radius, SEAM_GAUGE / radius):
                    d = n * cos(a) + across * sin(a)
                    places.append((p + d * (radius - 0.005), d))
        if not places:
            raise ValueError(f"{name}: a seam {total:.3f} long has no room for a rivet")
        count, wire = max(8, int(total / 0.045)), []
        for j in range(count):
            p, t = at(total * j / (count - 1))
            wire.append(p + square(t)[0] * (radius + 0.001))
        wires.append((wire, LINE_R, False))
    met = [s for s, end in zip((0.0, total), ends or ()) if side is not None and end not in ("edge", "seam")]
    rounds = sorted([*joints, *met])                 # `met`: the seams this one runs into, which another call drew
    for s0, s1 in zip(rounds, rounds[1:]):
        if s1 - s0 < JOINT_LEAST - 1e-6:
            raise ValueError(f"{name}: the seams round the drum at {s0:.3f} and {s1:.3f} are {s1 - s0:.3f} apart; "
                             f"their rivets need {JOINT_LEAST:.4f}")
    for s in joints:
        p, t = at(s)
        u, v = square(t)
        count = max(6, round(tau * radius / JOINT_PITCH))
        for off in (-JOINT_GAUGE, JOINT_GAUGE):
            for j in range(count):                   # half a pitch off `side`, so the seam along the drum passes between
                a = tau * (j + 0.5) / count
                d = u * cos(a) + v * sin(a)
                joint_places.append((p + t * off + d * (radius - 0.003), d))
        ring = max(48, round(tau * radius / 0.027))
        wires.append(([p + (u * cos(tau * j / ring) + v * sin(tau * j / ring)) * (radius + 0.001) for j in range(ring)],
                      JOINT_LINE_R, True))
    finish = _finish(materials, material, host, "copper", "rubbed")
    bm = _heads(bmesh.new(), places + joint_places, HEAD_R, HEAD_R * HEAD_H, sides=10, dome=True)
    heads = _emit(bm, f"{name} rivets", finish, collection, host)
    heads["fastener_count"] = len(places) + len(joint_places)
    if side is not None:
        heads["forge_seam_ends"] = ", ".join("edge" if end == "edge" else "seam" for end in ends)
    return [heads, _emit(_wires(bmesh.new(), wires), f"{name} joint lines", finish, collection, host, smooth=180.0)]


# ------------------------------------------------------------------------------ flange
def flange_sizes(pipe_r):
    """The flange for a pipe of outer radius `pipe_r`: nut radius and height, plate radius and thickness, nut count.

    These proportions hold down to a pipe radius of 0.211. Below it the nut stays at radius 0.018, about 2.3 pixels
    across at 64 to the tile, because a smaller one is lost. The collar and plate follow the nut, not the pipe, so the nuts
    always fit, and the count falls from twelve to no fewer than six to keep gaps between them."""
    nut = max(NUT_R * pipe_r, NUT_MIN)
    outer = pipe_r + COLLAR * nut
    circle = (pipe_r + outer) / 2 + 0.004 * nut / 0.026
    count = min(12, max(6, 2 * int(tau * circle / (5 * nut) / 2)))
    return {"nut_r": nut, "nut_h": NUT_H * nut, "outer_r": outer, "thickness": PLATE * nut, "circle_r": circle,
            "count": count}


@_takes_back
def bolted_flange(name, face, outward, pipe_r, *, host=None, material=None, nut_material=None, collection=None, materials=None):
    """A flange on a pipe of outer radius `pipe_r`, its joint face at `face` looking along `outward`, its nuts on the back.

    For a joint along a run make two at one `face`, `outward` reversed. The caller's pipe passes through the plate or ends
    in it. At a fluid port use `forge.connections.fitting`, which draws the game's own flange and hides it from the body
    render. `flange_sizes` gives the sizes and says how small pipes differ.

    The plate takes the pipe's metal from `host`, else `copper.rubbed`. The nuts are `iron.burnished`.
    Returns [plate, nuts]."""
    import bmesh
    from forge.bl import bm as fbm
    s = flange_sizes(pipe_r)
    k = s["nut_r"] / 0.026                           # the eased edges and fillet keep to the plate
    r, R, T = pipe_r, s["outer_r"], s["thickness"]
    ri = r - 0.006 * k
    back = -_vec(outward).normalized()
    f = _frame(face, back)
    bm = bmesh.new()
    fbm.revolve_into(bm, [(ri, 0.0), (R - 0.007 * k, 0.0), (R, 0.007 * k), (R, T - 0.006 * k), (R - 0.006 * k, T),
                          (r + 0.014 * k, T), (r + 0.004 * k, T + 0.016 * k), (ri, T + 0.016 * k), (ri, 0.0)],
                     segments=48, matrix=f)
    plate = _emit(bm, f"{name} plate", _finish(materials, material, host, "copper", "rubbed"), collection, host, smooth=60.0)
    places = []
    for i in range(s["count"]):
        a = tau * (i + 0.5) / s["count"]
        places.append((f @ _vec((s["circle_r"] * cos(a), s["circle_r"] * sin(a), T)), back))
    nuts = _emit(_heads(bmesh.new(), places, s["nut_r"], s["nut_h"], sides=6, dome=False), f"{name} nuts",
                 _finish(materials, nut_material, None, "iron", "burnished"), collection)
    nuts["fastener_count"] = s["count"]
    return [plate, nuts]


# ------------------------------------------------------------------------------ handwheel
def wheel_sizes(diameter):
    """Size the rim, bars and hub from the 0.144 and 0.210 reference diameters.
    A small wheel keeps heavier bars relative to its rim. The hub scales with diameter."""
    t = (diameter - 0.144) / (0.210 - 0.144)

    def through(small, large):
        return max(small * 0.6, small + (large - small) * t)
    return {"rim_w": through(0.017, 0.020), "rim_h": through(0.018, 0.022), "bar_w": through(0.012, 0.016),
            "bar_h": through(0.010, 0.012), "hub_r": 0.020 / 0.210 * diameter, "hub_h": through(0.018, 0.022) + 0.010}


@_takes_back
def handwheel(name, at, axis, *, diameter=0.21, arms=6, hub=None, spin=0.3, stem=0.0, stem_r=None, material=None,
              stem_material=None, collection=None, materials=None):
    """A valve handwheel, its rim's middle at `at` and its stem along `axis`: a flat band rim on straight flat bars.

    A wheel of diameter 0.210 has six arms and a hub. Use four arms for a 0.144 wheel.
    `hub` defaults to true from six arms up. `spin` turns the arms, so that two wheels side by side
    need not match. `stem` draws a round stem from that far behind the wheel to just past its hub. `wheel_sizes` gives the
    sections.

    The wheel is `enamel.oxide_red` and the stem `iron.burnished`. Returns [wheel], or [wheel, stem]."""
    import bmesh
    from forge.bl import bm as fbm
    from mathutils import Matrix
    if arms < 4 or arms % 2:
        raise ValueError(f"{name}: {arms} arms; the bars run right across, so use an even number from four")
    s, R = wheel_sizes(diameter), diameter / 2
    hub = arms >= 6 if hub is None else hub
    f = _frame(at, axis)
    bm = bmesh.new()
    ri, h = R - s["rim_w"], s["rim_h"] / 2
    fbm.revolve_into(bm, [(ri, -h), (R, -h), (R, h), (ri, h), (ri, -h)], segments=max(24, round(28 * R / 0.105)), matrix=f)
    if hub:
        r, h = s["hub_r"], s["hub_h"] / 2
        fbm.revolve_into(bm, [(0, -h), (r, -h), (r, h), (0, h)], segments=12, matrix=f)
    size = Matrix.Diagonal((diameter - s["rim_w"], s["bar_w"], s["bar_h"], 1))
    for k in range(arms // 2):
        bmesh.ops.create_cube(bm, size=1, matrix=f @ Matrix.Rotation(spin + tau * k / arms, 4, "Z") @ size)
    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    sharp = [e for e in bm.edges if len(e.link_faces) == 2 and e.calc_face_angle(0) > 0.7]
    bmesh.ops.bevel(bm, geom=sharp, offset=0.002, segments=2, profile=0.7, affect="EDGES")
    out = [_emit(bm, f"{name} wheel", _finish(materials, material, None, "enamel", "oxide_red"), collection, smooth=25.0)]
    if stem > 0:
        r = stem_r or 0.6 * s["hub_r"]
        bm = bmesh.new()
        fbm.revolve_into(bm, [(0, -stem), (r, -stem), (r, 0.027), (r - 0.003, 0.030), (0, 0.030)], segments=16, matrix=f)
        out.append(_emit(bm, f"{name} stem", _finish(materials, stem_material, None, "iron", "burnished"), collection, smooth=40.0))
    return out


def _level(name, inward):
    t = np.asarray(tuple(inward), float)
    if not np.isfinite(t).all() or abs(t[2]) > 1e-6 or not np.linalg.norm(t):
        raise ValueError(f"{name}: the direction must be level")
    t = t / np.linalg.norm(t)
    return t, np.array((t[1], -t[0], 0.0))


def _strap_sizes(name, w, t, bolt_r):
    """Fit unmodified library defaults within tolerance. Keep all overrides exact."""
    rules = construction.active() or construction.effective()

    def dimension(tag, key, given, label):
        if given is not None:
            return given, False
        rule = ".".join((*tag, key))
        return rules.value(rule, label), rules.origin(rule, label) == construction.LIBRARY

    width, base_w = dimension(STRAP_TAG, "strap_w", w, f"{name} strap")
    thick, _ = dimension(STRAP_TAG, "strap_t", t, f"{name} strap")
    radius, base_r = dimension(BOLT_TAG, "bolt_r", bolt_r, f"{name} bolt")
    needed = 2 * radius * HEAD_MARGIN
    if width < needed and base_w and base_r:
        # Share the relative error equally between the two nominal dimensions.
        delta = (needed - width) / (needed + width)
        if delta <= rules.value("style.tolerance", f"{name} strap"):
            radius *= 1 - delta
            width = 2 * radius * HEAD_MARGIN
    if width < 2 * radius * HEAD_MARGIN - 1e-9:
        raise ValueError(f"{name}: a strap {width:.3f} wide cannot carry heads {2 * radius:.3f} across")
    return width, thick, radius


@_takes_back
def bolted_strap(name, start, end, out, *, w=None, t=None, bolt_r=None, bolts=2, material=None, collection=None, materials=None):
    """A flat iron strap from `start` to `end` on a face that looks along `out`, a domed bolt near each end and any more
    spaced evenly between.

    `start` and `end` are on the face, at the strap's middle. Sizes follow the active construction rules. The default
    strap widens slightly and the bolts shrink within the allowed tolerance to fit. The strap must
    be at least 1.25 times as wide as its bolt heads. Lay it across two solids: on one alone it holds nothing. Round a beam
    use one strap a face, each running to the arris.

    Strap and bolts are `iron.burnished` and carry the engine's construction tags. Returns [strap, bolt, bolt, ...]."""
    from forge.bl import bm as fbm
    from forge.bl.parts import metal, structural
    from mathutils import Matrix
    a, b, n = _vec(start), _vec(end), _vec(out).normalized()
    length = (b - a).length
    if length < 1e-6 or abs((b - a).normalized().dot(n)) > 0.02:
        raise ValueError(f"{name}: the strap must lie flat on its face")
    w, t, r = _strap_sizes(name, w, t, bolt_r)
    inset = max(w / 2, 1.5 * r)
    if bolts < 1 or length < 2 * inset + 2.5 * r * (bolts - 1):
        raise ValueError(f"{name}: {length:.3f} is too short for {bolts} bolts")
    place = _frame(a.lerp(b, 0.5), n, x=b - a)
    made = [metal.strap(length, centre=(0, 0, 0), w=w, t=t, name=f"{name} strap", collection=collection, tag=STRAP_TAG)]
    half = length / 2 - inset
    for i in range(bolts):
        x = 0.0 if bolts == 1 else -half + 2 * half * i / (bolts - 1)
        made.append(structural.bolt((0, 0, 0), r=r, name=f"{name} bolt", collection=collection, tag=BOLT_TAG,
                                    group=f"{name} bolts"))
        made[-1].data.transform(Matrix.Translation((x, 0, t - 0.001)))
    iron = _finish(materials, material, None, "iron", "burnished")
    for ob in made:
        ob.data.transform(place)
        fbm.shade_auto(ob, 25.0 if ob is made[0] else 40.0)     # flat faces stay flat past an eased edge
        fbm.set_material(ob, iron)
    return made


# ------------------------------------------------------------------------------ riveted bend
def bend_sizes(radius, angle=pi / 2, bend_r=None):
    """The riveted bend for a pipe of outer radius `radius` turning through `angle` radians.

    `seams` is the number of mitred seams, one for each 30 degrees or part of it, so a square bend has three and stands in four
    pieces. `turn` is the angle at each. `bend_r` is the bend's radius on the centreline: 2.2 times the pipe's, or more on a
    pipe under 0.20 across, so that each row of rivets clears the next seam on the inside of the bend. `reach` is the least
    distance from the corner, where the two centrelines cross, to the end of the first and the last piece. `mitre` is the
    distance from the corner to the first and the last seam, on the centreline.

    A pipe too thin for five rivets in a row, under 0.089 across, has no seams: it is one smooth bend."""
    if not 0 < radius < 1e3:
        raise ValueError(f"a pipe of radius {radius} cannot be bent")
    if not radians(10) - 1e-3 <= angle <= radians(120) + 1e-3:
        raise ValueError(f"the run turns through {angle * 180 / pi:.1f} degrees; a bend takes a turn of 10 to 120")
    t, tight = tan(angle / 2), BEND_TIGHT * radius
    if radius < BEND_THIN:
        ring = BEND_RATIO * radius if bend_r is None else bend_r
        if not ring >= tight - 1e-6:
            raise ValueError(f"a bend of radius {ring:.3f} pinches a pipe of radius {radius:.3f}; use {tight:.3f} or more")
        return {"seams": 0, "turn": 0.0, "bend_r": ring, "mitre": ring * t, "reach": ring * t}
    seams = max(1, ceil(angle / BEND_TURN - 1e-3))
    half = tan(angle / seams / 2)
    lap = JOINT_LEAST if len(BEND_ROWS) > 1 else LAP_LEAST
    least = max(tight, radius + lap / (2 * half) if seams > 1 else 0.0)     # the middle pieces' length on the inside of the bend
    ring = max(BEND_RATIO * radius, least) if bend_r is None else bend_r
    if not ring >= least - 1e-6:
        raise ValueError(f"a bend of radius {ring:.3f} on a pipe of radius {radius:.3f} is too tight for the pipe or its rivets; "
                         f"use {least:.3f} or more")
    mitre = ring * (t - half) if seams > 1 else 0.0
    return {"seams": seams, "turn": angle / seams, "bend_r": ring, "mitre": mitre, "reach": mitre + radius * half + lap}


def _corner(name, first, second):
    """The directions from a bend's corner along its two pipes, and the angle the run turns through."""
    a, b = np.asarray(tuple(first), float), np.asarray(tuple(second), float)
    u, v = np.linalg.norm(a), np.linalg.norm(b)
    if a.shape != (3,) or b.shape != (3,) or not (isfinite(u) and isfinite(v) and min(u, v) > 1e-9):
        raise ValueError(f"{name}: `first` and `second` need a direction each")
    a, b = a / u, b / v
    angle = pi - acos(float(np.clip(a @ b, -1, 1)))
    if not radians(10) - 1e-3 <= angle <= radians(120) + 1e-3:     # a turn of exactly 10 or 120 passes whatever its rounding
        raise ValueError(f"{name}: the run turns through {angle * 180 / pi:.0f} degrees; `first` and `second` point from the corner "
                         "along the two pipes, and the bend takes a turn of 10 to 120")
    return a, b, angle


def seam_end_on_bend(corner, along, other, radius, side, *, bend_r=None):
    """Where the long seam of a straight pipe must end to stop on a `riveted_bend`: the point on the centreline of the pipe that
    leaves `corner` along `along`, for a seam on `side`. `other` is the direction of the bend's other pipe. The bend's seam is
    cut on the slant, so this point moves with `side`. End the seam's `path` there, and give the bend's [rivets, joint
    lines] as that end:

        bend = kit.riveted_bend("Bend", corner, (-1, 0, 0), (0, 0, 1), 0.15)
        stop = kit.seam_end_on_bend(corner, (-1, 0, 0), (0, 0, 1), 0.15, (0, -1, 1))
        kit.riveted_seam("Run", [far_end, stop], 0.15, side=(0, -1, 1), ends=("edge", bend[1:]))"""
    a, b, angle = _corner("Long seam", along, other)
    s = bend_sizes(radius, angle, bend_r)
    if not s["seams"]:
        raise ValueError(f"Long seam: a pipe of radius {radius:.3f} is too thin for rivets, and its bend has no seam to end on")
    n = np.asarray(tuple(side), float)
    if n.shape != (3,) or not np.isfinite(n).all():
        raise ValueError('Long seam: side needs three finite coordinates')
    n = n - a * n.dot(a)
    if np.linalg.norm(n) < 1e-3:
        raise ValueError(f"Long seam: side {tuple(side)} runs along the pipe")
    n /= np.linalg.norm(n)
    inside = b - a * b.dot(a)
    inside /= np.linalg.norm(inside)
    return np.asarray(tuple(corner), float) + a * (s["mitre"] + radius * tan(s["turn"] / 2) * n.dot(inside))


@_takes_back
def riveted_bend(name, corner, first, second, radius, *, run=None, bend_r=None, side=(0, -1, 1), host=None, material=None,
                 collection=None, materials=None):
    """A copper pipe's bend in straight pieces, four to a square corner, with a riveted seam at each joint and no flanges.

    `corner` is where the two straight centrelines cross. `first` and `second` point from it along the two pipes. Each joint is
    a lap: one fine line, and one row of rivets beside it on the side of `second`. Two rows do not fit a pipe under about 0.35
    across without a wider bend, so every bend has one. `bend_sizes` gives the pieces, the radius and the room needed.

    The first and the last piece lie in line with the straight pipes and are part of them. There is no seam where they meet:
    the straight pipe ends on the bend's own first or last seam. `run` is the distance from the corner to the far end of each,
    one number or two, so a bend can draw its straight pipes too. It defaults to the least, `bend_sizes(...)["reach"]`. A
    pipe drawn by another call starts there, on the same centreline and radius. Its long seam runs on over that piece to
    the bend's seam: `seam_end_on_bend` gives the point. The rows stand half a rivet step off `side`, so a long seam on
    that side passes between the rivets.

    Heads are 0.038 across, as everywhere, about 0.092 apart round the pipe. A thin pipe takes six, closer
    together, or five under 0.104 across, so that a long seam always passes between two of them and any two heads stand 0.0475
    apart. A pipe under 0.089 across is too thin for that: it gets a smooth bend with no seam, and must have no long seam.

    The sheet is `copper.rubbed`, or the first material of `host`, whose space and wear it then takes.
    Returns [pipe, rivets, joint lines], or [pipe] on a pipe too thin for rivets."""
    import bmesh
    a, b, angle = _corner(name, first, second)
    a, b = _vec(a), _vec(b)
    try:
        s = bend_sizes(radius, angle, bend_r)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None
    run = (s["reach"],) * 2 if run is None else (float(run),) * 2 if np.isscalar(run) else tuple(run)
    if len(run) != 2 or not all(np.isfinite(run)) or min(run) < s["reach"] - 1e-6:
        raise ValueError(f"{name}: the pipes end {run} from the corner; the bend itself needs {s['reach']:.3f}")
    at, seams, ring = _vec(corner), s["seams"], s["bend_r"]
    middle = at + (a + b).normalized() * (ring / cos(angle / 2))  # of the bend's circle
    out, on = (at + a * ring * tan(angle / 2) - middle).normalized(), -a
    # corners of the run: on the tangents to that circle, so that the end pieces lie along the straight pipes
    steps, wide = (seams, 1 / cos(angle / seams / 2)) if seams else (24, 1 / cos(angle / 48))
    turns = [angle * (i + 0.5) / steps for i in range(steps)]
    knees = [middle + (out * cos(q) + on * sin(q)) * ring * wide for q in turns]
    path = [at + a * run[0], *knees, at + b * run[1]]
    legs = [(q - p).normalized() for p, q in zip(path, path[1:])]

    def face(i, leg, n, r):
        """The point on corner `i`'s slanting cut in direction `n` from the axis of `leg`, at radius `r`."""
        cut = legs[i - 1] + legs[i]
        return path[i] + n * r - leg * (r * n.dot(cut) / leg.dot(cut))

    def square(leg):
        n = _vec(side)
        n = n - leg * n.dot(leg)
        if n.length < 1e-3:                          # `side` runs along this piece: any direction square to it will do
            n = _frame((0, 0, 0), leg).col[0].to_3d()
        n.normalize()
        return n, leg.cross(n)

    cross = a.cross(b).normalized()                  # one frame for every ring of the sheet, square to the bend's plane
    sides, bm, rings = max(48, 4 * round(tau * radius / 0.08)), bmesh.new(), []
    for i in range(len(path)):
        leg = legs[max(i - 1, 0)]
        inward = leg.cross(cross)
        spokes = [cross * cos(tau * k / sides) + inward * sin(tau * k / sides) for k in range(sides)]
        ends_here = i in (0, len(path) - 1)
        rings.append([bm.verts.new(path[i] + n * radius if ends_here else face(i, leg, n, radius)) for n in spokes])
    for p, q in zip(rings, rings[1:]):
        for k in range(sides):
            bm.faces.new((p[k], p[(k + 1) % sides], q[(k + 1) % sides], q[k]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    finish = _finish(materials, material, host, "copper", "rubbed")
    made = [_emit(bm, f"{name} pipe", finish, collection, host, smooth=20.0 if seams else 50.0)]
    if not seams:
        return made
    places, wires = [], []
    count = max(6, round(tau * radius / JOINT_PITCH))
    while radius * sin(pi / count) < HEAD_BESIDE - 1e-9:    # a long seam's line runs half way between two heads
        count -= 1
    for i in range(1, seams + 1):
        for off in BEND_ROWS:
            leg = legs[i] if off > 0 else legs[i - 1]
            u, v = square(leg)
            for j in range(count):
                n = u * cos(tau * (j + 0.5) / count) + v * sin(tau * (j + 0.5) / count)
                places.append((face(i, leg, n, radius) + leg * off - n * 0.003, n))
        u, v = square(legs[i])
        wires.append(([face(i, legs[i], u * cos(tau * j / sides) + v * sin(tau * j / sides), radius + 0.001) for j in range(sides)],
                      JOINT_LINE_R, True))
    made.append(_emit(_heads(bmesh.new(), places, HEAD_R, HEAD_R * HEAD_H, sides=10, dome=True), f"{name} rivets", finish,
                      collection, host))
    made[-1]["fastener_count"] = len(places)
    made.append(_emit(_wires(bmesh.new(), wires), f"{name} joint lines", finish, collection, host, smooth=180.0))
    return made


# ------------------------------------------------------------------------------ riveted pipe
def _tree(name, *obs):
    """The surfaces of `obs` as the render sees them, modifiers included, in world space."""
    import bpy
    from mathutils.bvhtree import BVHTree
    points, faces, now = [], [], bpy.context.evaluated_depsgraph_get()
    for ob in obs:
        if getattr(ob, "type", None) != "MESH":
            raise TypeError(f"{name}: `around` and `walls` take mesh objects, not {ob!r}")
        if not ob.visible_get():
            raise ValueError(f"{name}: {ob.name} is hidden in the viewport, where Blender does not keep its shape up to date; show it first")
        seen = ob.evaluated_get(now)
        mesh, first = seen.to_mesh(), len(points)
        if not mesh.polygons:
            raise ValueError(f"{name}: {ob.name} has no faces to rest on or enter")
        points += [seen.matrix_world @ v.co for v in mesh.vertices]
        way = -1 if seen.matrix_world.determinant() < 0 else 1            # a mirrored object's faces are wound inside out
        faces += [tuple(first + i for i in p.vertices)[::way] for p in mesh.polygons]
        seen.to_mesh_clear()
    return BVHTree.FromPolygons(points, faces)


def _collar(bm, name, wall, at, into, radius):
    """Add to `bm` the collar of a pipe that enters `wall` at `at` along `into`, following the wall's own curve. Returns the
    places of its rivets, and how far past `at` the pipe must run for its whole end to lie inside the wall."""
    f, wide, sides = _frame(at, into), COLLAR_WIDE[radius >= 0.10], 48
    d, u, v = (f.col[i].to_3d() for i in (2, 0, 1))
    reach = 3 * (radius + wide)

    def off(ok):
        if not ok:
            raise ValueError(f"{name}: the collar, {2 * (radius + wide):.2f} across, runs off the wall or over a step in it at "
                             f"{tuple(round(x, 2) for x in at)}")

    def hit(n, r):
        point, normal, *_ = wall.ray_cast(at + n * r - d * reach, d)
        off(point is not None and abs((point - at).dot(d)) <= reach / 2 and normal.dot(d) <= -0.2)
        return point, normal

    def smooth(p, q):
        """On one face the way from p to q rises off the one's plane as much as it falls to the other's. Over a step it does not.
        Small surface grooves can measure up to 0.026."""
        off(abs((q[0] - p[0]).dot(p[1] + q[1])) / 2 <= 0.035)

    rows, sink, last = [[] for _ in range(6)], 0.0, (hit(u, radius), hit(u, radius + wide))
    for n in [u * cos(tau * j / sides) + v * sin(tau * j / sides) for j in range(sides)]:
        inner, outer = (a, na), (b, nb) = hit(n, radius), hit(n, radius + wide)
        smooth(inner, outer), smooth(last[0], inner), smooth(last[1], outer)
        last = inner, outer
        sink = max(sink, (a - at).dot(d))
        for row, p in zip(rows, (a - n * 0.012 + d * 0.02, b - nb * 0.006, b + nb * COLLAR_THICK, a + n * 0.022 + na * (COLLAR_THICK + 0.002),
                                 a + n * 0.006 - d * 0.045, a - n * 0.012 - d * 0.045)):
            row.append(bm.verts.new(p))
    for p, q in zip(rows, rows[1:] + rows[:1]):
        for j in range(sides):
            bm.faces.new((p[j], p[(j + 1) % sides], q[(j + 1) % sides], q[j]))
    count = max(6, round(tau * (radius + 0.6 * wide) / JOINT_PITCH))
    seats = [hit(u * cos(tau * j / count) + v * sin(tau * j / count), radius + 0.6 * wide) for j in range(count)]
    return [(p + n * (COLLAR_THICK - 0.001), n) for p, n in seats], sink + 0.01


@_takes_back
def riveted_pipe(name, start, out, end, into, radius, *, around=(), via=(), walls=(None, None), slack=0.06, floor=0.0, bend_r=None,
                 side=(0, -1, 1), material=None, collection=None, materials=None):
    """A copper pipe in short riveted pieces that takes the laziest way between two fixed ends. It sags until something carries
    it and lies against what it goes round.

    It leaves `start` along `out` and arrives at `end` along `into`, both the way the pipe runs. `around` lists every object it
    may rest on or must go round, an earlier pipe's own objects too: nothing else stops it. `via` holds points it passes in
    order, only to say which side of a thing to go, such as in front of a drum. The pipe does not pass through them exactly.
    `slack` is the spare length over the tightest way, 0.06 for six percent: more of it sags lower. `floor` is the height of the
    ground, or None for none.

    `walls` names the object that each end enters, or None. That end is then cut inside the wall under a riveted collar that
    follows the wall's curve. A free end is closed square, for a flange or a port.

    Each piece slides over the end of the next with one row of hammered rivets, 0.038 across as everywhere. Pieces are up to
    0.29 long and shorter in a bend, where a joint turns the pipe by about 27 degrees. `bend_r` is the bend radius it aims for
    on the centreline, 2.1 times the pipe's, or more on a pipe under 0.24 across. The rows stand half a rivet step off `side`.

    Raises ValueError when the pipe has no room to bend, bends over 1.3 times as sharply as `bend_r`, crosses itself, cannot keep
    its rivets apart, cuts the ground or is caught in something, and when an object it must mind is hidden in the viewport.
    Then move `via`, change `slack` or give the ends more room. The sheet is `copper.rubbed`. The same call always gives the
    same pipe. Returns [pipe, rivets], or [pipe, rivets, collars] with a wall."""
    import bmesh
    from mathutils.bvhtree import BVHTree
    numbers = np.array([*start, *out, *end, *into, *(x for p in via for x in p), radius, slack, floor or 0.0, bend_r or 1.0], float)
    if not np.isfinite(numbers).all() or not (np.linalg.norm(tuple(out)) > 1e-6 and np.linalg.norm(tuple(into)) > 1e-6):
        raise ValueError(f"{name}: the ends, their directions and the sizes must be plain numbers, and each direction must point somewhere")
    if not BEND_THIN <= radius <= 0.5:
        raise ValueError(f"{name}: a pipe {2 * radius:.3f} across; a riveted one is {2 * BEND_THIN:.3f} to 1 across")
    if not 0 <= slack <= 0.3:
        raise ValueError(f"{name}: slack {slack}; it is a share of the pipe's length, from 0 to 0.3")
    ring = max(PIPE_BEND * radius, radius + LAP_LEAST / PIPE_TURN) if bend_r is None else bend_r
    if not ring >= BEND_TIGHT * radius:
        raise ValueError(f"{name}: a bend of radius {ring:.3f} pinches a pipe of radius {radius:.3f}; use {BEND_TIGHT * radius:.3f} or more")
    start, end, d0, d1 = _vec(start), _vec(end), _vec(out).normalized(), _vec(into).normalized()
    if (end - start).length < 2 * ring:              # less than one easy bend
        raise ValueError(f"{name}: its ends are {(end - start).length:.2f} apart; this pipe needs {2 * ring:.2f} to bend")
    for p, d in ((start, d0), (end, d1)):            # an end may come out of the ground or go into it, not lie in it
        if floor is not None and abs(d.z) <= 0.5 and p.z - radius * sqrt(1 - d.z * d.z) < floor - PIPE_SINK:
            raise ValueError(f"{name}: the pipe cuts the ground at its end {tuple(round(x, 2) for x in p)}; lift that end or pass floor=None")
    things = _tree(name, *around) if len(around) else None

    def nearest(point, reach):
        q, n, _, far = things.find_nearest(_vec(point), reach)
        return None if q is None else (np.array(q), np.array(n), far)

    gap = radius + PIPE_SKIN + ring * (1 - cos(PIPE_TURN / 2))       # a flat piece's middle lies that much inside its bend
    stub = LAP_LEAST + JOINT_GAUGE + radius * tan(PIPE_TURN / 2)     # the first row then clears a collar or a flange on the inside of the bend
    try:
        line, sharp = pipe_settle.settle(start, d0, end, d1, gap=gap, bend_r=ring, over=radius, stub=stub, nearest=nearest if things else None,
                                       via=via, slack=slack, floor=floor, step=pipe_settle.STEP if radius >= 0.10 else 0.025)
    except ValueError as stuck:                      # a solve that breaks down raises one too
        raise ValueError(f"{name}: the pipe does not come to rest ({stuck}); pass `via` points clear of what stands in its way") from stuck
    if sharp > PIPE_SHARP:
        raise ValueError(f"{name}: the pipe would bend to a radius of {ring / sharp:.2f}, where {ring:.2f} is asked for; give the ends more "
                         f"room, move `via` or change `slack`")
    path = [_vec(p) for p in pipe_settle.joints(line, turn=PIPE_TURN, piece=min(max(PIPE_PIECE * radius, PIPE_PIECES[0]), PIPE_PIECES[1]))]
    flanges, seats = bmesh.new(), []
    for wall, i, d in ((walls[0], 0, -d0), (walls[1], -1, d1)):
        if wall is not None:
            places, sink = _collar(flanges, name, _tree(name, wall), path[i].copy(), d, radius)
            path[i] = path[i] + d * sink
            seats += places
    legs = [(q - p).normalized() for p, q in zip(path, path[1:])]
    sharp = max((a.angle(b) for a, b in zip(legs, legs[1:])), default=0.0)
    if sharp > PIPE_JOINT:
        raise ValueError(f"{name}: a joint would turn the pipe by {sharp * 180 / pi:.0f} degrees; it has no room to bend there")
    u = _vec(side)
    u = u - legs[0] * u.dot(legs[0])
    u = u.normalized() if u.length > 1e-3 else _frame((0, 0, 0), legs[0]).col[0].to_3d()
    spokes = [(u, legs[0].cross(u))]
    for a, b in zip(legs, legs[1:]):                 # the same line of the sheet stays on top from piece to piece, so nothing twists
        q = a.rotation_difference(b)
        spokes.append((q @ spokes[-1][0], q @ spokes[-1][1]))

    def face(i, k, n, r):
        """The point on joint `i`'s slanting cut in direction `n` from the axis of piece `k`, at radius `r`."""
        cut = legs[i - 1] + legs[i] if 0 < i < len(path) - 1 else legs[k]
        return path[i] + n * r - legs[k] * (r * n.dot(cut) / legs[k].dot(cut))

    sides, bm, rings = max(48, 4 * round(tau * radius / 0.08)), bmesh.new(), []
    for k, (u, v) in enumerate(spokes):
        ns = [u * cos(tau * j / sides) + v * sin(tau * j / sides) for j in range(sides)]
        rings += [[bm.verts.new(face(k, k, n, radius)) for n in ns],
                  [bm.verts.new(face(k + 1, k, n, radius + PIPE_LAP * (k + 1 < len(legs)))) for n in ns]]
    for p, q in zip(rings, rings[1:]):
        for j in range(sides):
            bm.faces.new((p[j], p[(j + 1) % sides], q[(j + 1) % sides], q[j]))
    bm.faces.new(rings[0][::-1])
    bm.faces.new(rings[-1])
    bm.normal_update()
    skin = BVHTree.FromBMesh(bm)
    bm.faces.ensure_lookup_table()
    if any(not set(bm.faces[a].verts) & set(bm.faces[b].verts) for a, b in skin.overlap(skin)):
        raise ValueError(f"{name}: the pipe crosses itself")
    if things:                                       # what cuts deeper than PIPE_SINK into the sheet cuts a pipe that much thinner
        def thinner(ks):
            points, quads = [], []
            for k in ks:
                first, (u, v) = len(points), spokes[k]
                points += [face(i, k, u * cos(tau * j / 24) + v * sin(tau * j / 24), radius - PIPE_SINK) for i in (k, k + 1) for j in range(24)]
                quads += [(first + j, first + (j + 1) % 24, first + 24 + (j + 1) % 24, first + 24 + j) for j in range(24)]
            return BVHTree.FromPolygons(points, quads), points, quads

        # the first and the last piece may stand in what they enter or leave, and in nothing else
        own = [[ob for ob in around if ob is not wall and _tree(name, ob).find_nearest(p)[3] > radius] for wall, p in ((walls[0], start), (walls[1], end))]
        for ks, there in (([0], own[0]), ([len(legs) - 1], own[1]), (range(1, len(legs) - 1), around)):
            if len(ks) and len(there):
                tube, points, quads = thinner(ks)
                cut = tube.overlap(things if there is around else _tree(name, *there))
                if cut:
                    q = sum((points[i] for i in quads[cut[0][0]]), _vec((0, 0, 0))) / 4
                    raise ValueError(f"{name}: the pipe is caught in something near {tuple(round(x, 2) for x in q)}; pass `via` points clear of it")
    if floor is not None:
        dry = rings[2 if legs[0].z > 0.5 else 0:-2 if legs[-1].z < -0.5 else None]
        low = min((p.co for loop in dry for p in loop), key=lambda c: c.z, default=None)
        if low is not None and low.z < floor - PIPE_SINK:
            raise ValueError(f"{name}: the pipe cuts the ground near {tuple(round(x, 2) for x in low)}; lift its ends or pass floor=None")
    count, places = max(6, round(tau * radius / JOINT_PITCH)), []
    while radius * sin(pi / count) < HEAD_BESIDE - 1e-9:
        count -= 1
    for i in range(1, len(path) - 1):
        u, v = spokes[i - 1]
        for j in range(count):
            n = u * cos(tau * (j + 0.5) / count) + v * sin(tau * (j + 0.5) / count)
            places.append((face(i, i - 1, n, radius + PIPE_LAP) - legs[i - 1] * JOINT_GAUGE - n * 0.003, n))
    middles = np.array([tuple(p) for p, _ in places + seats]).reshape(-1, 3)
    apart = min((np.linalg.norm(middles[i + 1:] - m, axis=1).min() for i, m in enumerate(middles[:-1])), default=9.0)
    if apart < HEAD_CLEAR:
        raise ValueError(f"{name}: two rivets would stand {apart:.3f} apart; the pipe bends too sharply there; change `slack` a little or move `via`")
    finish = _finish(materials, material, None, "copper", "rubbed")
    made = [_emit(bm, f"{name} pipe", finish, collection, smooth=20.0),
            _emit(_struck(bmesh.new(), places + seats, HEAD_R), f"{name} rivets", finish, collection, smooth=25.0)]
    made[1]["fastener_count"] = len(places) + len(seats)
    if seats:
        made.append(_emit(flanges, f"{name} collars", finish, collection, smooth=40.0))
    return made


# ------------------------------------------------------------------------------ gears
def _on_shaft(ob, at, axis, ease):
    """Stand a wheel made about its own X axis on the shaft through `at` along `axis`, with its edges eased. Its X angle is
    then 0, so `bm.spin_driver(ob, axis="X", ...)` turns it on its shaft from the phase it was built at."""
    from mathutils import Euler, Matrix
    x = _vec(axis).normalized()
    turn = Euler((0.0, atan2(-x.z, hypot(x.x, x.y)), atan2(x.y, x.x) if hypot(x.x, x.y) > 1e-6 else 0.0), "XYZ")
    ob.matrix_world = Matrix.Translation(_vec(at)) @ turn.to_matrix().to_4x4()        # so that it reads right before an update
    ob.location, ob.rotation_mode, ob.rotation_euler = _vec(at), "XYZ", turn
    mod = ob.modifiers.new("Eased edges", "BEVEL")
    mod.width, mod.segments, mod.limit_method, mod.angle_limit = ease, 2, "ANGLE", 0.7
    return ob


def _bearing(axis, toward):
    """The angle of world direction `toward` round a wheel on `axis`, in the wheel's own Y and Z, as `_on_shaft` stands it."""
    x = _vec(axis).normalized()
    y = _vec((-x.y, x.x, 0)).normalized() if hypot(x.x, x.y) > 1e-6 else _vec((0, 1, 0))
    d = _vec(toward)
    return atan2(d.dot(x.cross(y)), d.dot(y))


def gear_sizes(teeth, module):
    """Rim, arm and hub sizes for an open gear, and its arm count: a wheel of 24 teeth at module 0.025, which is 0.60
    across at the middle of its teeth. The rim and arms follow the tooth, the hub the wheel.

    `arms` is 6, or 0 where the windows between six arms would be under 0.045 tile, three pixels, either way. Such a wheel is
    solid with a larger boss. At module 0.025 that is under 18 teeth, and at 0.0125 under 24."""
    if int(teeth) != teeth or teeth < 5:
        raise ValueError(f"a gear of {teeth} teeth cannot be cut; use a whole number from 12")
    if not GEAR_MODULE <= module < 1e3:
        raise ValueError(f"module {module} gives teeth thinner than a pixel; the module is the wheel's width at the middle of its "
                         f"teeth over its tooth count, {GEAR_MODULE} or more")
    pitch, root = module * teeth / 2, module * (teeth / 2 - 1.25)
    rim, arm, hub = max(root - 2.75 * module, 0.55 * root), 1.76 * module, 0.2333 * pitch
    window = min(rim - hub, tau * (rim + hub) / 2 / 6 - arm)
    open_ = window >= GEAR_WINDOW
    return {"pitch_r": pitch, "tip_r": pitch + module, "rim_r": rim, "arm_w": arm, "arms": 6 if open_ else 0,
            "hub_r": hub if open_ else 0.373 * pitch, "window": window}


@_takes_back
def open_gear(name, at, axis, *, teeth, module, width=None, arms=None, mate=None, driver=True, pressure_deg=25.0, material=None,
              collection=None, materials=None):
    """A spur gear, its toothed rim's middle at `at` and its shaft along `axis`: a thick rim, six flat arms and a plain hub that
    stands out half the gear's width on the `axis` side. It is the metal gear.

    A wheel is `teeth` times `module` across at the middle of its teeth. `width` defaults to 2.4 modules. Two gears mesh when
    they share `module` and `pressure_deg`, and their shafts are parallel and half the sum of those two diameters apart.
    At 25 degrees a gear needs 12 teeth or more. `mate` sets this gear's teeth in mesh, and is one of:

    - (the other gear's `at`, its teeth): for one pair. Give each gear the other, and one of them `driver=False`. A tooth of the
      driver then points at its partner, and a gap of the partner points back (`forge.gear.meshing_phase`).
    - a gear this function already built: for a train, or a gear that turns two others. Build one gear first, then give each
      later gear the one it meshes with. A gear's phase is set once, so a gear that meets two others is built first or
      between them, never set to both: `a, = open_gear(...)`, `b, = open_gear(..., mate=a)`, `c, = open_gear(..., mate=b)`.
      A gear that closes a ring of gears meshes at its second partner only by luck, and nothing checks it.

    Either way the distance is checked, so a wrong module is refused. With a built gear its module and pressure angle are
    checked too. Without `mate` only a module under 0.01 is refused, and the gear stands at phase 0.

    `arms` is 6, 10 or 14, or 0 for a solid wheel with a boss. Left out it is `gear_sizes`' rule: six, or none on a wheel too
    small for them. The engine draws arms as bars right across the wheel and halves an even number of bars, so 4, 8 and 12
    cannot be made.

    Gears turn, so the finish is `bronze.worn` in its moving form: the still form reads the world, and its wear would slide over
    the teeth. The object's X axis is the shaft and its X angle starts at 0, so turn it with `bm.spin_driver(gear, axis="X",
    turns=...)`. Take the turns from `loop_turns`: a turn by one tooth closes the teeth but not the arms, and the loop jumps.
    The shaft is the model's own. Returns [gear], one object of several closed solids: declare it an assembly for the review."""
    import bmesh
    import bpy
    from forge.bl import bm as fbm
    from forge.gear import check_pair, meshing_phase, meshing_phase_from
    from mathutils import Matrix
    try:
        s = gear_sizes(teeth, module)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None
    teeth = int(teeth)
    if width is not None and not width > 0:
        raise ValueError(f"{name}: a gear {width} wide")
    if arms is None:
        arms = s["arms"]
    elif arms and (arms < 6 or arms % 4 != 2):
        raise ValueError(f"{name}: {arms} arms; use 6, 10 or 14, or 0 for a solid wheel")
    hub, phase = s["hub_r"], 0.0
    if arms:
        hub = max(0.2333 * s["pitch_r"], 0.6 * s["arm_w"] / sin(pi / arms))        # covers the place where the bars cross
        window = min(s["rim_r"] - hub, tau * (s["rim_r"] + hub) / 2 / arms - s["arm_w"])
        if window < GEAR_WINDOW:
            raise ValueError(f"{name}: {arms} arms leave windows {window:.3f} wide in this wheel, under {GEAR_WINDOW}; use fewer, "
                             "or arms=0 for a solid wheel")
    width = 2.4 * module if width is None else width
    if mate is not None:
        built = mate[0] if isinstance(mate, list) and len(mate) == 1 else mate
        if hasattr(built, "matrix_world"):
            if "forge_phase" not in built:
                raise ValueError(f"{name}: its mate {built.name} is not a gear `open_gear` built")
            other, n, along = built.matrix_world.translation, built["forge_teeth"], built.matrix_world.col[0].to_3d().normalized()
            if abs(built["forge_module"] - module) > 1e-6 or abs(built["forge_pressure"] - pressure_deg) > 1e-6:
                raise ValueError(f"{name}: module {module} at {pressure_deg} degrees does not mesh with {built.name}, module "
                                 f"{built['forge_module']} at {built['forge_pressure']}")
            if abs(along.dot(_vec(axis).normalized())) < 1 - 1e-5:
                raise ValueError(f"{name}: its shaft is not parallel to {built.name}'s")
        else:
            try:
                (other, n), along = mate, None
                other = _vec(other)
            except (TypeError, ValueError):
                raise ValueError(f"{name}: give `mate` as (the other gear's middle, its teeth), or a gear already built; found "
                                 f"{mate!r}") from None
        d, want = _vec(other) - _vec(at), module * (teeth + n) / 2
        if abs(d.dot(_vec(axis).normalized())) > 1e-3 or abs(d.length - want) > 1e-3:
            raise ValueError(f"{name}: its mate's middle is {d.length:.4f} away; {teeth} and {n} teeth at module {module} mesh "
                             f"at {want:.4f}, side by side")
        check_pair(teeth, n, module, pressure_deg)
        # `d` runs from this gear to its mate. The engine wants each gear's own bearing to its partner: this gear's is along `d`,
        # and a built mate's is along `-d`.
        if along is None:
            phase = meshing_phase(_bearing(axis, d), teeth, driver=driver)
        else:
            there = [built["forge_phase"], _bearing(along, -d)]
            if along.dot(_vec(axis)) < 0:            # shafts pointing opposite ways turn the same way: the mate's offset adds
                there.reverse()
            phase = meshing_phase_from(*there, n, _bearing(axis, d), teeth)
    wheel = fbm.spur_gear(teeth=teeth, module=module, width=width, z=-width / 2, phase=phase, pressure_deg=pressure_deg,
                          bore=s["rim_r"] if arms else 0.0, spokes=arms // 2, spoke_w=s["arm_w"], hub_r=hub, hub_h=1.5 * width,
                          name=name, collection=collection)
    to_x = Matrix(((0, 0, 1, 0), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))        # the engine's Z becomes the shaft, X
    bm = bmesh.new()
    for part in [wheel, *wheel.children]:
        turn = part.rotation_euler.to_matrix().to_4x4()
        if "_Spoke" in part.name:                    # a hair behind the rim's faces, so that no two faces share a plane
            turn = turn @ Matrix.Diagonal((1, 1, 1 - 0.16 * module / width, 1))
        part.data.transform(to_x @ turn)
        bm.from_mesh(part.data)
    for part in [*wheel.children, wheel]:
        me = part.data
        bpy.data.objects.remove(part)
        bpy.data.meshes.remove(me)
    finish = _resolve(materials, "bronze", "worn", moving=True) if material is None else material
    ob = _on_shaft(_emit(bm, name, finish, collection, smooth=32.0), at, axis, 0.12 * module)
    ob["forge_teeth"], ob["forge_arms"], ob["forge_module"], ob["forge_pressure"], ob["forge_phase"] = teeth, arms, module, pressure_deg, phase
    return [ob]


def loop_turns(*gears):
    """The turns to give each of `gears`, the kit's open gears and bevel wheels, for the shortest animation loop that closes.

    A loop closes when every wheel looks as it did at the start, its arms as well as its teeth. A turn by n teeth closes an
    armed wheel only where n is a multiple of its teeth over the highest number that divides both its teeth and its arms: 4
    teeth on a wheel of 24 with six arms, 10 on one of 20, and 2 on a bevel wheel. A solid gear closes at every tooth. A train
    needs one n that suits all its wheels.

    Give the first gear, then each gear after one it meshes with or shares a shaft with. Returns a list of turns in that order,
    the first positive and each partner's with its own sign and speed, for `bm.spin_driver(gear, axis="X", turns=...)`. To turn
    faster, multiply them all by one whole number, and to turn the other way by -1. A gear that meets none before it, or that
    two before it would turn at different speeds, is a ValueError. It reads the gears where they stand, so call
    `bpy.context.view_layer.update()` first if you moved them.

    The shape closes. The wear on a wheel does not repeat from arm to arm, so it steps at the loop's seam unless the wheel makes
    a full turn."""
    if not gears:
        raise ValueError("loop_turns needs at least one gear")
    placed, speeds = [], []
    for ob in gears:
        ob = ob[0] if isinstance(ob, list) and len(ob) == 1 else ob
        if not hasattr(ob, "matrix_world") or "forge_teeth" not in ob:
            raise ValueError(f"{getattr(ob, 'name', ob)!s} is not a gear of this kit")
        at, axis, found = ob.matrix_world.translation, ob.matrix_world.col[0].to_3d().normalized(), set()
        for (mate, there, other), speed in zip(placed, speeds):
            d, same, ratio = at - there, axis.dot(other), Fraction(mate["forge_teeth"], ob["forge_teeth"])
            across = (d - other * d.dot(other)).length
            if abs(same) > 1 - 1e-5 and across < 1e-3:
                found.add(speed * round(same))       # on one shaft
            elif "forge_module" in ob and "forge_module" in mate:
                reach = ob["forge_module"] * (ob["forge_teeth"] + mate["forge_teeth"]) / 2
                if (abs(same) > 1 - 1e-5 and abs(d.dot(other)) < 1e-3 and abs(across - reach) < 1e-3
                        and abs(ob["forge_module"] - mate["forge_module"]) < 1e-6):
                    found.add(-speed * ratio * round(same))
            elif "forge_module" not in ob and "forge_module" not in mate and d.length < 1e-3 and abs(same) < 1e-3:
                found.add(-speed * ratio)            # a bevel pair, each axis pointing away from the crossing
        if placed and len(found) != 1:
            raise ValueError(f"{ob.name} " + ("is driven at two speeds, so this train locks" if found else
                             "neither meshes with a gear before it nor shares its shaft; check the module and the places"))
        placed.append((ob, at, axis))
        speeds.append(found.pop() if found else Fraction(1))
    # each wheel looks the same after 1 / alike of a turn
    steps = [Fraction(1, gcd(ob["forge_teeth"], ob["forge_arms"])) / abs(v) for (ob, _, _), v in zip(placed, speeds)]
    turn = Fraction(lcm(*(s.numerator for s in steps)), gcd(*(s.denominator for s in steps)))
    return [float(turn * v) for v in speeds]


@_takes_back
def pegged_bevel_pair(name, at, first, second, *, diameter=0.68, made_of="bronze", material=None, collection=None, materials=None):
    """Two equal bevel wheels of twelve set-in teeth, for two shafts that meet at a right angle and turn at one speed.

    `at` is where the two shafts cross. `first` and `second` point from there along each shaft to its wheel, and must be square
    to each other. `diameter` is each wheel's width across its tooth tips. A wheel lies between 0.25 and 0.59 of that width from
    `at` along its own shaft. Stop each shaft inside its nave, for the two cannot both run through the crossing. The bore
    takes a shaft up to 0.23 of the width across. Under 0.40 the teeth are thinner than three pixels, and that is refused.

    The first wheel has a tooth on the line where the two meet, and the second a gap. Turn them by the same angle in opposite
    senses about their own shafts, seen from the crossing, with `bm.spin_driver(wheel, axis="X", turns=...)`. `loop_turns(first,
    second)` gives 1/6 and -1/6, two teeth: one tooth closes the teeth but not the six spokes, and the loop jumps. The wheels do
    not touch at any angle. Each is one object of 26 closed solids, so declare it an assembly for the review. Its origin is at
    `at`, its X axis along its shaft and its X angle 0.

    `made_of` is "bronze" in a metal machine: `bronze.worn`. "timber" is for a new pair in a timber machine: `timber.turning`,
    one wood for the whole wheel, with its grain laid along each piece. Both take the moving form because the wheels turn. Returns
    [first wheel, second wheel]."""
    import bmesh
    from forge import texturing
    from forge.bl import bm as fbm
    from mathutils import Matrix
    a, b = _vec(first).normalized(), _vec(second).normalized()
    if abs(a.dot(b)) > 1e-3:
        raise ValueError(f"{name}: the shafts stand at {a.angle(b) * 180 / pi:.1f} degrees; this pair needs 90")
    if made_of not in ("bronze", "timber"):
        raise ValueError(f"{name}: made_of is \"bronze\" or \"timber\", not {made_of!r}")
    if diameter < 0.40:
        raise ValueError(f"{name}: wheels {diameter:.2f} across have teeth under three pixels thick; use 0.40 or more")
    k = diameter / 0.72                              # the reference wheels are 0.72 across
    grains = {"nave": (1, 0, 0), "dowel": (1, 0, 0)}

    def wheel(label, axis, toward, gap):
        bm = bmesh.new()
        layer = bm.loops.layers.uv.new("Grain")
        base = _bearing(axis, toward) + (pi / 12 if gap else 0.0)

        def lay(kind, before, turn):
            """Write the grain of the piece whose faces were added after `before`."""
            bm.faces.index_update()
            for f in list(bm.faces)[before:]:
                f.normal_update()
                if kind == "rim":                    # bent round the wheel
                    q0 = atan2(*reversed(f.calc_center_median().yz))
                    for lp in f.loops:
                        x, y, z = lp.vert.co
                        q = q0 + (atan2(z, y) - q0 + pi) % tau - pi
                        lp[layer].uv = (x + hypot(y, z), q * 0.23 * k)
                    continue
                inv = turn.inverted()
                axes = texturing.member_axes(grains.get(kind, (0, 1, 0)))
                nrm = tuple(inv.to_3x3() @ f.normal)
                for lp in f.loops:
                    lp[layer].uv = texturing.member_face_uv(tuple(inv @ lp.vert.co), nrm, axes, scale=1.0, grain="v")

        def ring(profile, segments, kind, turn=Matrix.Identity(4), closed=True):
            n = len(bm.faces)
            pts = [(r * k, x * k) for x, r in profile]
            fbm.revolve_into(bm, pts + pts[:1] if closed else pts, segments=segments, matrix=turn @ stand)
            lay(kind, n, turn)

        stand = Matrix(((0, 0, 1, 0), (1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 0, 1)))  # a revolved piece's Z along the shaft, X
        ring(BEVEL_RIM, 48, "rim")
        ring(BEVEL_NAVE, 12, "nave")
        for i in range(12):                          # local Y runs out from the shaft through the tooth
            turn, n = Matrix.Rotation(base + tau * i / 12, 4, "X"), len(bm.faces)
            half = [(x * k, r * k, w * k) for x, r, w in BEVEL_TOOTH]
            loop = half + [(x, r, -w) for x, r, w in reversed(half)]
            near, far = ([bm.verts.new(turn @ (_vec(p) * f)) for p in loop] for f in (1 / 1.62, 1.0))
            for j in range(len(loop)):
                m = (j + 1) % len(loop)
                bm.faces.new((near[j], near[m], far[m], far[j]))
            bm.faces.new(near[::-1])
            bm.faces.new(far)
            lay("tooth", n, turn)
        for i in range(6):
            turn, n = Matrix.Rotation(base + tau * i / 6, 4, "X"), len(bm.faces)
            bmesh.ops.create_cube(bm, size=1, matrix=turn @ Matrix.Translation(_vec((0.3395, 0.1545, 0)) * k)
                                  @ Matrix.Diagonal((0.071 * k, 0.109 * k, 0.068 * k, 1)))
            lay("spoke", n, turn)
            at_peg = turn @ Matrix.Translation(_vec((0, 0.230, 0)) * k)
            ring([(0.391, 0), (0.391, 0.019), (0.414, 0.019), (0.414, 0)], 12, "dowel", at_peg, closed=False)
        if material is not None:
            finish = material
        else:
            pair = ("bronze", "worn") if made_of == "bronze" else ("timber", "turning")
            finish = _resolve(materials, *pair, moving=True)
        ob = _on_shaft(_emit(bm, f"{name} {label} wheel", finish, collection, smooth=32.0), at, axis, 0.004 * k)
        ob["forge_teeth"], ob["forge_arms"] = 12, 6
        return ob

    return [wheel("first", a, b, False), wheel("second", b, a, True)]


@_takes_back
def laced_belt(name, wheels, axis, *, width, thickness=0.03, pitch=0.235, material=None, collection=None, materials=None):
    """An open leather drive belt round two wheels on parallel shafts, laced in a row of light X marks. It is the leather only:
    the wheels are the model's own.

    `wheels` is two wheels, each as (its middle, the radius the belt rides on). Both middles lie in the belt's own plane, square
    to the shafts' `axis`, and the wheels stand clear of each other. `width` is across the belt and `thickness` stands out from
    the radius. A belt never crosses itself and never takes a third wheel.

    `pitch` is the length of one X along the belt. The belt takes the nearest whole number of them, 3 or more, and fits the
    pitch to its length, so the lacing meets itself with no seam. The object's `belt_pitches` and `belt_pitch` say what came
    out. The finish finds the lacing by three Float attributes of the mesh: `belt_run` counts pitches round the loop,
    `belt_across` runs from -1 to 1 over the two wide faces, and `belt_edge` is 1 on the narrow side faces.

    The lacing travels and the belt stands still, so the finish is `leather.belt` in its moving form. Its grain runs along the
    belt because the object's X axis lies across it, along `axis`. The object's origin is midway between the wheels. Give it to
    `belt_travel` to run it. Returns [belt], one closed solid, which the review passes with no declaration."""
    import bmesh
    x = _vec(axis)
    try:
        (first, r1), (second, r2) = wheels
        a, b, r1, r2 = _vec(first), _vec(second), float(r1), float(r2)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: a belt runs over two wheels, each (its middle, the radius the belt rides on); found "
                         f"{wheels!r}") from None
    for what, v in (("a wheel's radius", r1), ("a wheel's radius", r2), ("the width", width), ("the thickness", thickness),
                    ("the pitch", pitch)):
        if not (v > 0 and isfinite(v)):
            raise ValueError(f"{name}: {what} is {v}; it must be more than nothing")
    d = b - a
    if not (isfinite(d.length) and d.length > 1e-6):
        raise ValueError(f"{name}: both wheels stand at one place")
    if not (isfinite(x.length) and x.length > 1e-6):
        raise ValueError(f"{name}: the shafts' axis has no direction")
    off = d.dot(x.normalized())
    if abs(off) > 1e-3:
        raise ValueError(f"{name}: one wheel stands {abs(off):.4f} along the shaft from the other; a belt needs both in one plane")
    d -= x.normalized() * off
    if d.length < abs(r1 - r2) + 1e-6:
        raise ValueError(f"{name}: one wheel lies inside the other, {d.length:.3f} between their middles and radii {r1} and {r2}")
    if d.length < r1 + r2 - 1e-9:
        raise ValueError(f"{name}: the wheels run through each other, {d.length:.3f} between their middles and radii {r1} and {r2}")
    # round the loop by the right hand about X: the first wheel's far side, a run, the second wheel's far side, a run back
    toward, lean = _bearing(axis, d), acos((r1 - r2) / d.length)
    path, gone = [], 0.0                             # (y, z out from the shafts' line, the way out), the length so far
    for at, r, start, turn in ((-d.length / 2, r1, toward + lean, tau - 2 * lean), (d.length / 2, r2, toward - lean, 2 * lean)):
        steps = max(1, ceil(turn / BELT_STEP - 1e-9))
        for i in range(steps + 1):
            q = start + turn * i / steps
            path.append((at * cos(toward), at * sin(toward), r, q, gone))
            gone += turn / steps * (r + thickness / 2) if i < steps else 0.0
        gone += sqrt(d.length ** 2 - (r1 - r2) ** 2)
    count = round(gone / pitch)
    if count < 3:
        raise ValueError(f"{name}: a belt {gone:.3f} long takes {count} lacings of {pitch}; it needs 3 or more")
    bm = bmesh.new()
    run, across, edge = (bm.loops.layers.float.new(k) for k in ("belt_run", "belt_across", "belt_edge"))
    corners = ((-1, 0), (1, 0), (1, 1), (-1, 1))     # side, and inner or outer face
    rings = [[bm.verts.new((side * width / 2, y + (r + out * thickness) * cos(q), z + (r + out * thickness) * sin(q)))
              for side, out in corners] for y, z, r, q, _ in path]
    for i, ring in enumerate(rings):
        after, here = rings[(i + 1) % len(rings)], path[i][4] / gone * count
        there = path[i + 1][4] / gone * count if i + 1 < len(rings) else float(count)
        for j in range(4):
            k = (j + 1) % 4
            face, wide = bm.faces.new((ring[j], ring[k], after[k], after[j])), j % 2 == 0
            for lp, side, at in zip(face.loops, (corners[j][0], corners[k][0], corners[k][0], corners[j][0]),
                                    (here, here, there, there)):
                lp[run], lp[across], lp[edge] = at, float(side) if wide else 0.0, 0.0 if wide else 1.0
    finish = _resolve(materials, "leather", "belt", moving=True) if material is None else material
    ob = _on_shaft(_emit(bm, name, finish, collection), (a + b) / 2, axis, min(0.003, 0.1 * min(width, thickness)))
    ob.modifiers.new("Flat faces", "WEIGHTED_NORMAL").keep_sharp = True
    ob["belt_travel"], ob["belt_pitches"], ob["belt_pitch"] = 0.0, count, gone / count
    return [ob]


def belt_travel(belt, pitches, frames):
    """Run a belt that `laced_belt` built by `pitches` whole lacings in a loop of `frames`, by a driver on its `belt_travel`.

    More than nothing runs it the way `bm.spin_driver(wheel, axis="X", turns=...)` turns a wheel on the same `axis` by positive
    turns, and less runs it the other way. Take the whole number nearest to the wheel's turns times
    `tau * (radius + thickness / 2) / belt["belt_pitch"]`. The lacing closes only on a whole pitch, and the wheel only on a whole
    spoke or turn, so the belt slips a little on the rim. Up to half a pitch a loop is lost that way. Half a pitch or more each frame is refused.
    The lacing repeats every pitch, so it would look still or seem to run backwards. The driver needs no scripts allowed to run. Returns the belt."""
    ob = belt[0] if isinstance(belt, list) and len(belt) == 1 else belt
    name = getattr(ob, "name", ob)
    if not hasattr(ob, "driver_add") or "belt_pitches" not in ob:
        raise ValueError(f"{name!s} is not a belt of this kit")
    if not float(pitches).is_integer() or not pitches:
        raise ValueError(f"{name}: a loop of {pitches} pitches; use a whole number, less than nothing to run the other way")
    if not float(frames).is_integer() or frames < 1:
        raise ValueError(f"{name}: a loop of {frames} frames; use a whole number, 1 or more")
    if 2 * abs(pitches) >= frames:
        raise ValueError(f"{name}: {pitches} pitches in {frames} frames is half a pitch or more each frame, which looks still or "
                         "backwards; use fewer pitches")
    driver = ob.driver_add('["belt_travel"]').driver
    driver.type, driver.expression = "SCRIPTED", f"frame * {int(pitches)} / {int(frames)}"
    return ob


# ------------------------------------------------------------------------------ shared casting helpers
def _least(name, what, value, least, why):
    """`value` as a number, refused when it is under `least` or is no number."""
    value = float(value)
    if not (isfinite(value) and value >= least - 1e-9):
        raise ValueError(f"{name}: {what} is {value:.3f}; {why}")
    return value


def _eased(bm, width, build):
    """Run `build`, which adds one closed solid to `bm`, then round the sharp edges of that solid by `width`."""
    import bmesh
    edges, faces = set(bm.edges), set(bm.faces)
    build()
    bmesh.ops.recalc_face_normals(bm, faces=[f for f in bm.faces if f not in faces])
    bm.normal_update()
    sharp = [e for e in bm.edges if e not in edges and len(e.link_faces) == 2 and e.calc_face_angle(0) > 0.7]
    bmesh.ops.bevel(bm, geom=sharp, offset=width, segments=2, profile=0.5, affect="EDGES", clamp_overlap=True)


def _slab(bm, loops, z0, z1, place, ease):
    """Add a flat casting to `bm`, from z0 to z1 in the space of `place`, its edges rounded by `ease`. The first loop of (x, y)
    points is its outline and the others are holes through it."""
    import bmesh

    def build():
        caps = {z0: [], z1: []}
        for loop in loops:
            rings = {z: [bm.verts.new(place @ _vec((x, y, z))) for x, y in loop] for z in caps}
            for i in range(len(loop)):
                j = (i + 1) % len(loop)
                bm.faces.new((rings[z0][i], rings[z0][j], rings[z1][j], rings[z1][i]))
                for z in caps:
                    caps[z].append(bm.edges.get((rings[z][i], rings[z][j])))
            if len(loops) == 1:
                for ring in rings.values():
                    bm.faces.new(ring)
        if len(loops) > 1:
            for edges in caps.values():
                bmesh.ops.triangle_fill(bm, use_beauty=True, edges=edges)
    _eased(bm, ease, build)


def _lathed(bm, profile, place, ease=0.0, segments=64):
    """Add a turned solid to `bm`, its sharp edges rounded by `ease`."""
    from forge.bl import bm as fbm

    def build():
        fbm.revolve_into(bm, profile, segments=segments, matrix=place)
    _eased(bm, ease, build) if ease else build()


def _rect(x0, x1, y0, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


# ------------------------------------------------------------------------------ plinth
def plinth_sizes(vessel_r):
    """The plinth for a round vessel of outer radius `vessel_r`: its own radius, its height and its bolt count.

    Only the width and the count follow the vessel. The bolts keep the spacing of sixteen under a vessel 0.88 across, and
    there are never fewer than six."""
    r = _least("Plinth", "the vessel's radius", vessel_r, PLINTH_LEAST, "under a vessel 0.11 across the bolts stand less than "
               "three pixels apart")
    return {"outer_r": r + PLINTH_OUT, "height": PLINTH_HIGH, "count": max(6, 2 * round(tau * (r + 0.03) / PLINTH_PITCH / 2))}


@_takes_back
def cast_plinth(name, at, vessel_r, *, material=None, collection=None, materials=None):
    """A one-piece cast plinth under a round upright vessel of outer radius `vessel_r`, with bolts round a stepped shoulder.

    `at` is the middle of its foot on the ground. It is 0.275 high and stands 0.05 out from the vessel, whatever the vessel's
    size, so stand the vessel's foot 0.275 above `at`. The bolt heads are 0.04 across. `plinth_sizes` gives the bolt count.

    The plinth is `iron.cast` and the bolts are `iron.burnished`. Returns [plinth, bolts]."""
    import bmesh
    try:
        s = plinth_sizes(vessel_r)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None
    r, place = s["outer_r"], _frame(at, (0, 0, 1))
    bm = bmesh.new()
    _lathed(bm, [(0, 0), (r, 0), (r, 0.20), (r - 0.012, 0.225), (r - 0.04, 0.24), (r - 0.04, PLINTH_HIGH), (0, PLINTH_HIGH)], place,
            0.012, segments=max(128, 8 * s["count"]))
    ring = _emit(bm, f"{name} plinth", _finish(materials, material, None, "iron", "cast"), collection, smooth=32.0)
    turns = [tau * i / s["count"] for i in range(s["count"])]
    places = [(place @ _vec(((r - 0.02) * cos(a), (r - 0.02) * sin(a), 0.237)), (0, 0, 1)) for a in turns]
    bolts = _emit(_heads(bmesh.new(), places, 0.02, 0.021, sides=6, dome=False), f"{name} bolts",
                  _finish(materials, None, None, "iron", "burnished"), collection, smooth=32.0)
    bolts["fastener_count"] = s["count"]
    return [ring, bolts]


# ------------------------------------------------------------------------------ valve
def valve_sizes(pipe_r):
    """The valve for a pipe of outer radius `pipe_r`: `half`, from its middle to each joint face, where the pipes stop; `body_r`,
    the round body's radius; `top`, the height of its gland over the pipe's centreline; and `wheel`, the handwheel's.

    The body and the bonnet keep their proportion to the pipe. The flanges follow `flange_sizes` and the handwheel is always
    0.21 across, so on a small pipe both look heavier."""
    r = _least("Valve", "the pipe's radius", pipe_r, VALVE_LEAST, "on a pipe under 0.14 across the bonnet sinks out of sight between "
               "the flanges")
    body = 0.222 / 0.16 * r
    return {"half": body + VALVE_CLEAR + flange_sizes(r)["thickness"], "body_r": body, "top": 2.7 * r, "wheel": 2.7 * r + 0.14}


@_takes_back
def globe_valve(name, at, along, pipe_r, *, host=None, material=None, collection=None, materials=None):
    """A valve in a level pipe of outer radius `pipe_r`: a round body with an upright bolted bonnet, the kit's handwheel over it
    and the kit's flanges at both joints.

    `at` is its middle on the pipe's centreline and `along` the pipe's level direction. The bonnet always stands upright, so a
    sloping or upright pipe is refused. The model draws the two pipes. Each stops at a joint face, `valve_sizes(pipe_r)["half"]`
    from `at`: 0.19 on a pipe 0.20 across, so the valve takes 0.38 of that pipe. Both flanges of each joint are drawn here.

    The body, its bonnet and its two flanges are `bronze.worn`. The two flanges on the pipes take the metal, space and wear of
    `host`, the pipe, else `copper.rubbed`. Bolts, nuts and stem are `iron.burnished` and the wheel `enamel.oxide_red`. Returns
    [body, bonnet bolts, wheel, stem], then the [plate, nuts] of the four flanges, those on the pipes last."""
    import bmesh
    try:
        s = valve_sizes(pipe_r)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None
    try:
        t, _ = _level(name, along)
    except ValueError:
        raise ValueError(f"{name}: the pipe must be level, because the valve's bonnet stands upright") from None
    r, half, middle, run = float(pipe_r), s["half"], _vec(at), _vec(t)
    k, place, bronze = r / 0.16, _frame(at, (0, 0, 1)), _finish(materials, material, None, "bronze", "worn")
    bm = bmesh.new()
    _lathed(bm, [(a * k, b * k) for a, b in ((0, -0.30), (0.115, -0.30), (0.115, -0.26), (0.165, -0.21), (0.205, -0.12), (0.222, -0.02),
                                             (0.215, 0.07), (0.185, 0.15), (0.13, 0.21), (0, 0.225))], place)
    _lathed(bm, [(0, -half), (r, -half), (r, half), (0, half)], _frame(at, run))
    _lathed(bm, [(0, 1.125 * r), (0.8125 * r, 1.125 * r), (0.8125 * r, 1.71875 * r), (r, 1.71875 * r), (r, 1.9375 * r), (0, 1.9375 * r)],
            place, 0.04 * r)
    _lathed(bm, [(0, 1.9 * r), (0.55 * r, 1.9 * r), (0.45 * r, s["top"]), (0, s["top"])], place, 0.03 * r)
    made = [_emit(bm, f"{name} body", bronze, collection, smooth=32.0)]
    bolt = max(0.12 * r, 0.012)
    places = [(place @ _vec(((r - bolt) * cos(tau * i / 6), (r - bolt) * sin(tau * i / 6), 1.9375 * r)), (0, 0, 1)) for i in range(6)]
    made.append(_emit(_heads(bmesh.new(), places, bolt, 1.2 * bolt, sides=6, dome=False), f"{name} bonnet bolts",
                      _finish(materials, None, None, "iron", "burnished"), collection, smooth=32.0))
    made[-1]["fastener_count"] = 6
    made += handwheel(name, middle + _vec((0, 0, s["wheel"])), (0, 0, 1),
                      stem=s["wheel"] - s["top"] + 0.02, collection=collection, materials=materials)
    ends = (("first", -run), ("second", run))
    for label, way in ends:
        made += bolted_flange(f"{name} {label} body flange", middle + way * half, way, r,
                               material=bronze, collection=collection, materials=materials)
    for label, way in ends:
        made += bolted_flange(f"{name} {label} pipe flange", middle + way * half, -way, r,
                               host=host, collection=collection, materials=materials)
    return made


# ------------------------------------------------------------------------------ timber saddle
def saddle_sizes(shaft_r):
    """The saddle for a shaft of radius `shaft_r`: `drop`, from the shaft's centre down to the sleeper's foot; `top`, from there
    up to the top of the upper half; `wide` and `deep`, the sleeper's size across and along the shaft; and the radii of the
    lining and the pegs.

    All of it keeps its proportion to the shaft, but a peg is never under 0.024 across, and the halves widen to hold it."""
    r = _least("Saddle", "the shaft's radius", shaft_r, WINDOW_LEAST, "under a shaft 0.09 across the gap between the halves is under "
               "three pixels")
    bore, peg = 1.46875 * r, max(0.15 * r, 0.012)
    peg_x = bore + peg + 0.05625 * r
    block = peg_x + peg + 0.05 * r
    return {"drop": 2.5 * r, "top": 1.96875 * r, "wide": 2 * (block + 0.6875 * r), "deep": 2 * r, "lining_r": bore, "peg_r": peg,
            "peg_x": peg_x, "half_wide": block}


@_takes_back
def timber_saddle(name, at, axis, shaft_r, *, material=None, collection=None, materials=None):
    """A split timber bearing for a level shaft of radius `shaft_r`: two oak halves on a sleeper, held by four upright pegs round a
    lead lining.

    `at` is on the shaft's centreline at the middle of the saddle, and `axis` the shaft's level direction. The timber it stands
    on is the model's, its top `saddle_sizes(shaft_r)["drop"]` below `at`: 0.20 for a shaft 0.16 across, where the saddle is
    0.36 high and its sleeper 0.41 wide. The shaft is the model's too. The saddle stands still while the shaft turns in it.

    The halves are `timber.hard`, the sleeper `timber.sawn`, the pegs `timber.turning` and the lining `lead.blue`. Every timber
    part has its `Grain` map, along the sleeper and the halves and up the pegs. `material` replaces the finish of the halves and
    the sleeper. Returns [sleeper, lower half, upper half, pegs, lining]."""
    import bmesh
    from forge.bl import bm as fbm
    try:
        s = saddle_sizes(shaft_r)
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None
    r, (t, lat) = float(shaft_r), _level(name, axis)
    face = _frame(at, t, x=-lat)                     # x across the shaft, y up, z along it
    bore, w, gap = s["lining_r"], s["half_wide"], 0.5 * r

    def timber(label, outline, deep, ease, finish):
        bm = bmesh.new()
        _slab(bm, [outline], -deep / 2, deep / 2, face, ease)
        return fbm.uv_member(_emit(bm, f"{name} {label}", finish, collection, smooth=32.0), tuple(lat))

    a0 = asin(gap / bore)
    under = [(bore * cos(a), bore * sin(a)) for a in (-a0 - (pi - 2 * a0) * i / 24 for i in range(25))]
    oak = _finish(materials, material, None, "timber", "hard")
    made = [timber("sleeper", _rect(-s["wide"] / 2, s["wide"] / 2, -2.5 * r, -2 * r), s["deep"], 0.010,
                   _finish(materials, material, None, "timber", "sawn")),
            timber("lower half", [(w, -gap), *under, (-w, -gap), (-w, -2 * r), (w, -2 * r)], 1.5 * r, 0.005, oak),
            timber("upper half", [(w, gap), *((x, -y) for x, y in under), (-w, gap), (-w, s["top"]), (w, s["top"])], 1.5 * r, 0.005, oak)]
    bm, high = bmesh.new(), s["top"] + 1.2 * r
    for x in (-s["peg_x"], s["peg_x"]):
        for z in (-0.425 * r, 0.425 * r):
            _lathed(bm, [(0, 0), (s["peg_r"], 0), (s["peg_r"], high), (0, high)], _frame(face @ _vec((x, -r, z)), (0, 0, 1)), segments=12)
    made.append(fbm.uv_member(_emit(bm, f"{name} pegs", _finish(materials, None, None, "timber", "turning"), collection), (0, 0, 1)))
    made[-1]["fastener_count"] = 4
    bm = bmesh.new()
    _lathed(bm, [(r, -r), (bore, -r), (bore, r), (r, r), (r, -r)], face, 0.003)
    made.append(_emit(bm, f"{name} lining", _finish(materials, None, None, "lead", "blue"), collection, smooth=32.0))
    return made


# ------------------------------------------------------------------------------ sight glass
def _window(r, top=None):
    """The outline of a tall window with round ends of radius `r`, its middle at (0, 0). `top` cuts it off level at that height."""
    end = [(r * cos(pi * i / 23), 0.20 + r * sin(pi * i / 23)) for i in range(24)]
    loop, out = end + [(-x, -y) for x, y in end], []
    if top is None:
        return loop
    for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1]):
        if y0 <= top:
            out.append((x0, y0))
        if min(y0, y1) < top < max(y0, y1):
            out.append((x0 + (x1 - x0) * (top - y0) / (y1 - y0), top))
    return out


@_takes_back
def sight_glass(name, at, outward, tank_r, *, level=0.0, liquid=None, material=None, collection=None, materials=None):
    """A tall window on a round upright tank of outer radius `tank_r`: a rounded frame with ten rivets, a pane, and the liquid's
    level behind it.

    `at` is on the tank's wall at the window's middle, and `outward` the level direction out of the tank there. The frame is
    always 0.38 wide and 0.78 high and stands 0.10 out from the wall at its middle. Its back goes in as far as the tank's curve
    needs. Leave the wall whole: the window has its own dark back. On a tank under 0.76 across the sides of the frame would
    stand half as far again off the wall, and that is refused.

    `level` is how full the window is, from 0, an empty glass, to 1. `liquid` is the material of what is in it, the model's own,
    and is needed for any level over 0. A level under 0.08 shows under three pixels of liquid and is refused.

    The frame is `bronze.worn`, its rivets `iron.burnished`, the back `iron.sooted` and the pane `glass.smoky`. Returns [frame,
    rivets, back, pane], and the liquid last when there is any."""
    import bmesh
    R = _least(name, "the tank's radius", tank_r, GLASS_LEAST, "a tank under 0.76 across curves too sharply for a frame 0.38 wide")
    t, lat = _level(name, outward)
    level = float(level)
    if not 0 <= level <= 1 or 0 < level < 0.08:
        raise ValueError(f"{name}: a level of {level}; use 0 for an empty glass, or from 0.08 to 1")
    if level and liquid is None:
        raise ValueError(f"{name}: a glass filled to {level} needs `liquid`, the material of what is in it")
    place, bm = _frame(at, t, x=-lat), bmesh.new()   # x across, y up, z out of the tank
    sunk = R - sqrt(R * R - 0.192 ** 2) + 0.01

    def frame():
        rings = [[bm.verts.new(place @ _vec((x, y, z))) for x, y in _window(r)]
                 for r, z in ((0.192, -sunk), (0.192, 0.104), (0.112, 0.104), (0.112, 0.027))]
        for a, b in zip(rings, rings[1:] + rings[:1]):
            for i in range(len(a)):
                j = (i + 1) % len(a)
                bm.faces.new((a[i], a[j], b[j], b[i]))
    _eased(bm, 0.008, frame)
    made = [_emit(bm, f"{name} frame", _finish(materials, material, None, "bronze", "worn"), collection, smooth=32.0)]
    places = [(place @ _vec((side * 0.153 * cos(pi * i / 4), side * (0.20 + 0.153 * sin(pi * i / 4)), 0.103)), t)
              for side in (1, -1) for i in range(5)]
    made.append(_emit(_heads(bmesh.new(), places, HEAD_R, HEAD_R * HEAD_H, sides=10, dome=True), f"{name} rivets",
                      _finish(materials, None, None, "iron", "burnished"), collection))
    made[-1]["fastener_count"] = 10

    def plate(label, outline, z0, z1, finish):
        bm = bmesh.new()
        _slab(bm, [outline], z0, z1, place, 0.0005)
        made.append(_emit(bm, f"{name} {label}", finish, collection, smooth=32.0))
    plate("back", _window(0.116), 0.020, 0.043, _finish(materials, None, None, "iron", "sooted"))
    plate("pane", _window(0.1135), 0.090, 0.094, _finish(materials, None, None, "glass", "smoky"))
    if level:
        plate("liquid", _window(0.110, -0.312 + 0.624 * level), 0.040, 0.053, liquid)
    return made

"""Timber: beams, posts, raking braces, lintels, planking, shingles.

Timber is the main partner to stone in a stone-and-timber house style.
It supplies the colour range stone alone cannot, and it is what makes a building
read as *propped and looked after* rather than moulded -- which is most of the
Ghibli character we are after.

Squared timber, hand-sawn: chamfered arrises, slight taper, never a perfect
prism. Each helper takes `tag=(material, form)`, usually `("timber", "frame")`, and
tags what it builds (`tags`).
"""

from __future__ import annotations

from math import atan2, cos, hypot, sin

from .. import bm
from . import tags


def beam(length: float, w: float, h: float, *, centre=(0.0, 0.0, 0.0),
         yaw: float = 0.0, chamfer: float = 0.018, seed: int = 0,
         bow: float = 0.012, taper: float = 0.06, rough: float = 0.006,
         name="Beam", collection=None, tag=None):
    """A hand-sawn timber lying along its own X, before yaw.

    A perfect prism reads as extruded plastic. Real squared timber does three
    things this reproduces:

    * **bows** slightly along its length -- no beam is straight
    * **tapers** toward one end, because it was a tree
    * carries **saw irregularity** on its faces

    `centre` is the x/y midpoint and the z of the underside, matching `bm.box`
    so beams and blocks stack predictably.
    """
    ob = bm.brick(length, w, h, centre=centre, yaw=yaw, round=chamfer,
                  seed=seed, rough=rough, chips=0, taper=0.0,
                  name=name, collection=collection)

    # Bow and taper in mesh space, so Object coordinates stay world aligned and
    # the grain does not swim when the beam is rotated.
    from math import cos as _cos, pi as _pi, sin as _sin

    ca, sa = _cos(yaw), _sin(yaw)
    cx, cy, cz = centre
    me = ob.data
    for v in me.vertices:
        # into the beam's own frame
        dx, dy = v.co.x - cx, v.co.y - cy
        u = dx * ca + dy * sa
        t = -dx * sa + dy * ca
        f = u / max(1e-6, length / 2.0)          # -1 at one end, +1 at other
        t *= 1.0 - taper * (f * 0.5 + 0.5)       # thin toward +X
        drop = bow * (1.0 - f * f)               # sag greatest mid-span
        v.co.x = cx + u * ca - t * sa
        v.co.y = cy + u * sa + t * ca
        v.co.z = v.co.z - drop
    me.update()
    return tags.write([ob], tag, role="member", dims={"member_w": w, "member_h": h})[0]


def peg(at, *, r: float | None = None, length: float = 0.09, axis: str = "Y",
        name="Peg", collection=None, tag=None, group=None, spread=None):
    """A treenail head standing proud of a joint.

    Small, but it is the single cheapest way to say *fastened* rather than
    *placed*. Two pegs at a joint reads as joinery; none reads as a stack.
    """
    from math import pi as _pi

    r = tags.size(tag, "treenail_r", r, 0.026)
    ob = bm.revolve([(0.0, length), (r * 0.75, length),
                     (r, length * 0.55), (r, 0.0)],
                    segments=10, name=name, collection=collection)
    ob.location = at
    if axis == "Y":
        ob.rotation_euler = (_pi / 2.0, 0.0, 0.0)
    elif axis == "X":
        ob.rotation_euler = (0.0, _pi / 2.0, 0.0)
    return tags.write([ob], tag, role="fastener", kind="treenail", group=group,
                      dims={"treenail_r": r, "treenail_spread": spread})[0]


def peg_pair(centre, *, spread: float | None = None, r: float | None = None,
             length: float = 0.09, axis: str = "Y", name="Peg",
             collection=None, tag=None):
    """Two pegs across a joint, one group named `name`. Reads as joinery even at a
    handful of pixels."""
    x, y, z = centre
    spread = tags.size(tag, "treenail_spread", spread, 0.07)
    tags.enforce_group(name, tag, "treenail", 2)
    return [
        peg((x, y, z + spread / 2.0), r=r, length=length, axis=axis, name=f"{name}A",
            collection=collection, tag=tag, group=name, spread=spread),
        peg((x, y, z - spread / 2.0), r=r, length=length, axis=axis, name=f"{name}B",
            collection=collection, tag=tag, group=name, spread=spread),
    ]


def post(h: float, section: float, *, at=(0.0, 0.0, 0.0), yaw: float = 0.0,
         chamfer: float = 0.016, name="Post", collection=None, tag=None):
    """An upright timber."""
    ob = bm.box(section, section, h, centre=at, name=name,
                collection=collection, bevel=chamfer, bevel_segments=2,
                bevel_profile=0.7, yaw=yaw)
    return tags.write([ob], tag, role="member", dims={"member_w": section})[0]


def strut(start, end, section: float = 0.09, *, chamfer: float = 0.014,
          seed: int = 0, name="Strut", collection=None, tag=None):
    """A timber between any two points in 3D. Use this for anything that spans
    in more than one axis -- rafters, hips, diagonal ties.

    `brace` is planar in XZ and silently drops the Y component, which lays a
    rafter flat instead of pitching it. That produced a roof rendered as a wall.
    If start and end differ in Y, you want this.
    """
    import mathutils

    from .. import bm as _bm

    a = mathutils.Vector(start)
    b = mathutils.Vector(end)
    d = b - a
    length = d.length
    if length < 1e-6:
        raise ValueError("strut needs two distinct points")

    mid = (a + b) / 2.0
    ob = _bm.brick(length, section, section, centre=(mid.x, mid.y, -section / 2),
                   round=chamfer, seed=seed, rough=0.004, chips=0,
                   name=name, collection=collection)

    quat = mathutils.Vector((1.0, 0.0, 0.0)).rotation_difference(d.normalized())
    me = ob.data
    for v in me.vertices:
        p = mathutils.Vector((v.co.x - mid.x, v.co.y - mid.y, v.co.z))
        p.rotate(quat)
        v.co = (mid.x + p.x, mid.y + p.y, mid.z + p.z)
    me.update()
    return tags.write([ob], tag, role="member", dims={"member_w": section})[0]


def member(start, end, w: float, d: float, *, across=(0.0, 0.0, 1.0), seed: int = 0,
           bow: float = 0.006, chamfer: float = 0.014, ext: float = 0.0, rough: float = 0.004,
           uv_scale: float = 2.0, name="Member", collection=None, tag=None):
    """A squared, hand-sawn timber from `start` to `end` in any direction, its section turned by
    `across`: `w` across along `across` (made square to the member) and `d` the other way.

    Use this where `strut` falls short: `strut` is square in section, rolls wherever the
    rotation from +x happens to leave it and has no bow or UV. A tower's legs, ties, knees and
    braces, a sail's whips and a rod each need a rectangular section held square to a named face,
    a slight bow and grain that runs along the member. Promoted from a windmill-blown smelting
    furnace's frame pass (its `member`), whose tower, sails and rod it built, unchanged in its
    numbers; a kiln family's shared parts, a burner crusher, a rotary kiln and a washing yard's
    crane each keep a local oriented member of the same kind.

    The member is `bm.brick` (chamfered `chamfer`, faces roughened `rough`), `ext` longer at each
    end than `start` to `end` (to run into a joint), and bowed by up to `bow` at mid-length, the
    direction picked by `seed`: `bow` along `across`, 0.6 of it the other way, each side by a coin
    toss. A `Grain` UV runs along it (`bm.uv_member`, `uv_scale` repeats a tile). Vertices are
    in world coordinates; the object sits at the origin unrotated."""
    import random

    import mathutils

    a, b = mathutils.Vector(start), mathutils.Vector(end)
    if (b - a).length < 1e-9:
        raise ValueError("member needs two distinct points")
    ax = (b - a).normalized()
    a, b = a - ax * ext, b + ax * ext
    ref = mathutils.Vector(across)
    e1 = ref - ax * ref.dot(ax)
    if e1.length < 1e-9:
        raise ValueError(f"member's across {tuple(across)!r} runs along the member")
    e1.normalize()
    e2 = ax.cross(e1).normalized()
    length = (b - a).length
    ob = bm.brick(length, w, d, centre=(0.0, 0.0, -d / 2), round=chamfer, seed=seed, rough=rough,
                  chips=0, name=name, collection=collection)
    rng = random.Random(seed)
    by = rng.choice((-1, 1)) * bow
    bz = rng.choice((-1, 1)) * bow * 0.6
    rot = mathutils.Matrix((ax, e1, e2)).transposed()
    mid = (a + b) / 2
    for v in ob.data.vertices:
        f = v.co.x / max(1e-6, length / 2)
        p = mathutils.Vector((v.co.x, v.co.y + by * (1 - f * f), v.co.z + bz * (1 - f * f)))
        v.co = mid + rot @ p
    ob.data.update()
    bm.uv_member(ob, tuple(ax), scale=uv_scale)
    return tags.write([ob], tag, role="member", dims={"member_w": w, "member_h": d})[0]


def brace(start, end, section: float = 0.09, *, chamfer: float = 0.014,
          name="Brace", collection=None, tag=None):
    """A raking brace between two points in the XZ plane at a fixed Y.

    Propping is the single most Ghibli thing a building can do -- it says the
    thing was put up by hand and has been kept standing since. Also useful
    structurally in the sprite: a raking line breaks a boxy silhouette.

    `start` and `end` are (x, y, z). Y must match; braces here are planar.
    """
    x0, y0, z0 = start
    x1, y1, z1 = end
    dx, dz = x1 - x0, z1 - z0
    length = hypot(dx, dz)
    ob = bm.box(length, section, section,
                centre=((x0 + x1) / 2.0, (y0 + y1) / 2.0, -section / 2.0),
                name=name, collection=collection, bevel=chamfer,
                bevel_segments=2, bevel_profile=0.7)
    # Rotate about Y in mesh space so Object coordinates stay world aligned.
    ang = atan2(dz, dx)
    ca, sa = cos(ang), sin(ang)
    cx, cz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
    me = ob.data
    for v in me.vertices:
        px, pz = v.co.x - cx, v.co.z
        v.co.x = cx + px * ca - pz * sa
        v.co.z = cz + px * sa + pz * ca
    me.update()
    return tags.write([ob], tag, role="member", dims={"member_w": section})[0]


def lintel(span: float, *, y: float, z: float, w: float = 0.16,
           h: float = 0.15, overhang: float = 0.14, chamfer: float = 0.022,
           name="Lintel", collection=None, tag=None):
    """A heavy timber head over an opening, running past it on both sides.

    The overhang matters. A lintel flush with its opening reads as part of the
    wall; one that visibly bears onto the piers reads as carrying something.
    """
    return beam(span + overhang * 2.0, w, h, centre=(0.0, y, z),
                chamfer=chamfer, name=name, collection=collection, tag=tag)


def plank_run(x0: float, x1: float, y: float, z: float, *, count: int,
              thickness: float = 0.045, depth: float = 0.34, gap: float | None = None,
              jitter=None, chamfer: float | None = None, name="Plank",
              collection=None, tag=None):
    """Side-by-side planking -- a platform, a door, a shelf, a hoarding.

    The joint between boards is the chamfer, not a hole: the gap stays below the
    chamfer or the camera sees through the slot, and a board stays at least 0.17
    wide or the run reads as a comb (skills/forge/references/building-doctrine.md section Form).
    Under active rules the timber-frame defaults are a 0.012 gap against a 0.018
    chamfer; with none active, the historical 0.012 against 0.010."""
    gap = tags.size(tag, "board_gap", gap, 0.012)
    chamfer = tags.size(tag, "board_chamfer", chamfer, 0.010)
    out = []
    span = x1 - x0
    unit = span / count
    for i in range(count):
        j = jitter(i) if jitter else 0.5
        out.append(bm.box(unit - gap, depth * (0.94 + 0.12 * j),
                          thickness * (0.9 + 0.2 * j),
                          centre=(x0 + unit * (i + 0.5), y, z),
                          name=f"{name}{i}", collection=collection,
                          bevel=chamfer, bevel_segments=2, bevel_profile=0.7))
    return tags.write(out, tag, role="board", dims={
        "board_w": unit - gap, "board_gap": gap, "board_chamfer": chamfer})


def shingle_ring(radius: float, z: float, *, count: int, w: float = 0.20,
                 length: float = 0.26, thickness: float = 0.035,
                 tilt: float = 0.55, phase: float = 0.0, jitter=None,
                 name="Shingle", collection=None, tag=None):
    """A course of overlapping shingles laid round a cone or dome.

    `tilt` leans each shingle down the slope. Overlap the courses by advancing
    z less than `length * cos(tilt)`, the same way masonry courses overlap.
    """
    out = []
    from math import pi as _pi, tau as _tau

    for i in range(count):
        a = phase + _tau * i / count
        j = jitter(i) if jitter else 0.5
        arc = _tau * radius / count
        ob = bm.box(arc * 1.22, length * (0.92 + 0.16 * j), thickness,
                    centre=(radius * cos(a), radius * sin(a), z),
                    name=f"{name}{i}", collection=collection, bevel=0.008,
                    bevel_segments=2, bevel_profile=0.7, yaw=a + _pi / 2.0)
        bm._lean(ob, a, -tilt, radius * cos(a), radius * sin(a), z)
        out.append(ob)
    return tags.write(out, tag, role="shingle", dims={"shingle_w": w})

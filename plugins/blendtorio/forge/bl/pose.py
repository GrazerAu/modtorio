"""Posing a plain forward-kinematics armature from world-space targets, bone by bone, keyed.

The method: clear the pose (`rest_pose`), assign a fresh action (`forge.bl.anim.new_action`),
then for each frame set every bone from the root out, parents before children, from a world
target, and key it as it is set. A bone set this way lands exactly where its target says whatever
its parents did, and with every frame keyed the sampled frames are exactly the poses written; no
constraint, IK solver or interpolation decides a shipped pose. `joint_point` solves a two-link
limb (hip, knee, ankle) analytically, so a leg or an arm is posed by aiming its two bones at the
solved joint and the end.

World frame: z up. A figure faces `FORWARD`, +y by default; every function that needs a facing
takes it as a parameter. Bones point along their own +y, as Blender's do.

`joint_point` and `knee_point` are pure Python and import nothing from Blender, so a build's tests
and Forge's (`tests/test_pose_math.py`) check them in system Python. Everything else imports bpy
and mathutils inside itself. `forge.bl.spring_chain` adds simulated secondary motion to a chain
posed this way.
"""

from __future__ import annotations

from math import acos, cos, radians, sin, sqrt

UP = (0.0, 0.0, 1.0)
FORWARD = (0.0, 1.0, 0.0)

_ROTATION_CHANNEL = {"QUATERNION": "rotation_quaternion", "AXIS_ANGLE": "rotation_axis_angle"}


# ---- pure: two-link joints ----------------------------------------------------------------------

def joint_point(a, b, la: float, lb: float, pole, fallback=(0.0, 0.0, -1.0)):
    """The joint between `a` and `b` on links of length `la` (from `a`) and `lb` (to `b`), bent
    toward the direction `pole`.

    Returns `(joint, over)`: the joint as an (x, y, z) tuple, and how far `b` lies beyond the
    links' reach (positive is an overreach; the joint then lies straight along a to b at `la`).
    Points closer than `|la - lb|` are treated as at that distance. `fallback` is the bend
    direction when `pole` is parallel to a to b."""
    d = [b[i] - a[i] for i in range(3)]
    dist = sqrt(sum(c * c for c in d))
    if dist < 1e-9:
        raise ValueError("joint_point needs its two ends apart")
    over = dist - (la + lb)
    reach = max(min(dist, la + lb - 1e-4), abs(la - lb) + 1e-4)
    u = [c / dist for c in d]
    c = max(-1.0, min(1.0, (la * la + reach * reach - lb * lb) / (2.0 * la * reach)))
    al = acos(c)
    along = sum(pole[i] * u[i] for i in range(3))
    n = [pole[i] - u[i] * along for i in range(3)]
    ln = sqrt(sum(x * x for x in n))
    n = [x / ln for x in n] if ln > 1e-6 else list(fallback)
    return tuple(a[i] + (u[i] * cos(al) + n[i] * sin(al)) * la for i in range(3)), over


def knee_point(hip, ankle, la: float, lb: float, forward=FORWARD):
    """`joint_point` for a leg: the knee between `hip` and `ankle`, bent toward `forward`, or
    up when the leg points along `forward`. Returns `(knee, over)`."""
    return joint_point(hip, ankle, la, lb, forward, fallback=UP)


# ---- Blender: reading the rig -------------------------------------------------------------------

def head_world(rig, name: str):
    """Bone `name`'s posed head in world space."""
    return rig.matrix_world @ rig.pose.bones[name].head


def tail_world(rig, name: str):
    """Bone `name`'s posed tail in world space."""
    return rig.matrix_world @ rig.pose.bones[name].tail


def bone_len(rig, name: str) -> float:
    """Bone `name`'s rest length, in the armature's units."""
    return rig.data.bones[name].length


def rest_vec(rig, name: str):
    """Head to tail of `name` at rest, in world space."""
    b = rig.data.bones[name]
    return rig.matrix_world.to_3x3() @ (b.tail_local - b.head_local)


# ---- Blender: setting and keying bones ----------------------------------------------------------

def _update():
    import bpy

    bpy.context.view_layer.update()


def rest_pose(rig):
    """Unassign `rig`'s action and put every bone at rest in quaternion mode, the state the
    posing functions start from. Returns `rig`."""
    from mathutils import Matrix

    if rig.animation_data is not None:
        rig.animation_data.action = None
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.matrix_basis = Matrix.Identity(4)
    _update()
    return rig


def key(pb) -> None:
    """Key pose bone `pb`'s location and its rotation in the channel its rotation mode uses,
    grouped under its name."""
    pb.keyframe_insert("location", group=pb.name)
    pb.keyframe_insert(_ROTATION_CHANNEL.get(pb.rotation_mode, "rotation_euler"), group=pb.name)


def place_world(rig, name: str, dloc=(0.0, 0.0, 0.0), rots=()) -> None:
    """Pose `name` where its parents put it at rest, turned about its own head by `rots`
    ((world axis, degrees) pairs, applied in order) and then moved by `dloc`; key it."""
    from mathutils import Matrix, Vector

    mw = rig.matrix_world
    pb = rig.pose.bones[name]
    pb.matrix_basis = Matrix.Identity(4)
    _update()
    m = mw @ pb.matrix
    head = m.to_translation()
    for axis, deg in rots:
        r = Matrix.Rotation(radians(deg), 4, Vector(axis))
        m = Matrix.Translation(head) @ r @ Matrix.Translation(-head) @ m
    m = Matrix.Translation(Vector(dloc)) @ m
    pb.matrix = mw.inverted() @ m
    _update()
    key(pb)


def aim(rig, name: str, target) -> None:
    """Turn bone `name` about its head, from where its parents put it, by the least rotation
    that points its tail at world point `target`; key it."""
    from mathutils import Matrix, Vector

    mw = rig.matrix_world
    pb = rig.pose.bones[name]
    pb.matrix_basis = Matrix.Identity(4)
    _update()
    m = mw @ pb.matrix
    head = m.to_translation()
    r = ((mw @ pb.tail) - head).rotation_difference(Vector(target) - head).to_matrix().to_4x4()
    pb.matrix = mw.inverted() @ (Matrix.Translation(head) @ r @ Matrix.Translation(-head) @ m)
    _update()
    key(pb)


def put(rig, name: str, origin, along, up) -> None:
    """Pose bone `name` with its head at world `origin`, its length along `along` and its own +z
    toward `up`; key it. For a prop bone (a held tool) placed outright rather than turned."""
    from mathutils import Matrix, Vector

    y = Vector(along).normalized()
    z = Vector(up) - y * Vector(up).dot(y)
    if z.length < 1e-9:
        raise ValueError(f"{name}: `up` is parallel to `along`")
    z.normalize()
    m = Matrix((y.cross(z), y, z)).transposed().to_4x4()
    m.translation = Vector(origin)
    pb = rig.pose.bones[name]
    pb.matrix = rig.matrix_world.inverted() @ m
    _update()
    key(pb)


def hang(rig, name: str, deg: float, forward=FORWARD) -> None:
    """Aim bone `name` so it hangs `deg` degrees ahead of straight down, toward the horizontal
    direction `forward` (negative is behind); key it. For cloth and flap bones posed by angle."""
    from mathutils import Vector

    a = radians(deg)
    f = Vector(forward)
    f.z = 0.0
    f.normalize()
    aim(rig, name, head_world(rig, name) + (f * sin(a) - Vector(UP) * cos(a)) * bone_len(rig, name))

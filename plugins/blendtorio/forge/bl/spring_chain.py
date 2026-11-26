"""Secondary motion for a bone chain trailing a moving parent bone: a tail, a pigtail, a hanging
flap, a dangling rope end or tool, anything that lags, swings and settles after what carries it.

The swing is simulated, not posed. The end of each link is a unit weight on a damped spring that
pulls it toward where the link would hang off the link before: its rest offset, turned by the
hang and by how far the links before it have bent. Each link is held to its length from the root
out. The springs are given per link as frequencies (hertz) and one damping ratio or one per link;
softer springs toward the tip make the chain bend along its length and the tip whip after the
root. The root follows the parent through the loop's frames at the speed the game plays them,
and the weights feel its motion about its mean scaled by `drive`: 0 carries the chain rigidly, 1
is physical, above 1 exaggerates the swing.

The rest shape is the hang, so gravity is carried by it and only the parent's motion moves the
weights; a spring set to carry gravity itself would need a rest offset longer than a soft link,
and the chain tips over. The hang turns with the parent's heading in full and `follow` of its
pitch and roll (`hang_of`).

A loop is simulated until it settles, at least `settle` seconds, and the last loop is kept. A
violent loop never quite repeats, so the miss between the kept loop's end and its start is
spread evenly over the loop, which closes it; `simulate` reports the miss. A link the closing
stretches is keyed stretched and thinned (`pose_link`), so its volume holds.

`simulate` and `hang_of` are pure Python, imports nothing from Blender, and take vectors and
quaternions as plain sequences ((x, y, z) and (w, x, y, z); mathutils values are such sequences),
so the step is checked in system Python (`tests/test_spring_chain.py`). `bake_loop` samples the
parent in Blender, simulates and keys the chain; `pose_chain` and `pose_link` key one frame.
"""

from __future__ import annotations

from math import acos, ceil, cos, floor, sin, sqrt

from .pose import FORWARD, UP

STEP = 0.0007
"""Longest substep, seconds. A running figure's stiffest member link, 4 Hz at 36 frames a second, ran
40 substeps a frame at this step."""

SETTLE = 6.0
"""Seconds simulated before the kept loop, at least; never fewer than `MIN_LOOPS` loops."""

MIN_LOOPS = 6

IDENTITY = (1.0, 0.0, 0.0, 0.0)


# ---- vectors and quaternions as tuples ----------------------------------------------------------

def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _len(a):
    return sqrt(_dot(a, a))


def _unit(a):
    n = _len(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


def _qmul(p, q):
    pw, px, py, pz = p
    qw, qx, qy, qz = q
    return (pw * qw - px * qx - py * qy - pz * qz, pw * qx + px * qw + py * qz - pz * qy,
            pw * qy - px * qz + py * qw + pz * qx, pw * qz + px * qy - py * qx + pz * qw)


def _qunit(q):
    n = sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)


def _qrot(q, v):
    """Vector `v` turned by unit quaternion `q`."""
    w, x, y, z = q
    u = (x, y, z)
    t = _mul(_cross(u, v), 2.0)
    return _add(_add(v, _mul(t, w)), _cross(u, t))


def _qbetween(a, b, axis=None):
    """The least rotation taking direction `a` onto direction `b`; half a turn about `axis` (or
    any perpendicular) when they are opposite."""
    a, b = _unit(a), _unit(b)
    c = _dot(a, b)
    if c < -1.0 + 1e-9:
        if axis is None:
            axis = _cross(a, (1.0, 0.0, 0.0))
            if _len(axis) < 1e-6:
                axis = _cross(a, (0.0, 1.0, 0.0))
        x, y, z = _unit(axis)
        return (0.0, x, y, z)
    x, y, z = _cross(a, b)
    return _qunit((1.0 + c, x, y, z))


def _qslerp(p, q, t):
    d = sum(a * b for a, b in zip(p, q))
    if d < 0.0:
        q, d = tuple(-c for c in q), -d
    if d > 0.9995:
        return _qunit(tuple(a + (b - a) * t for a, b in zip(p, q)))
    th = acos(d)
    s0, s1 = sin((1.0 - t) * th) / sin(th), sin(t * th) / sin(th)
    return tuple(a * s0 + b * s1 for a, b in zip(p, q))


def _crom(seq, x):
    """Periodic Catmull-Rom through the 3-vectors `seq` at frame `x`, and its slope per frame."""
    n = len(seq)
    i = floor(x)
    t = x - i
    p0, p1, p2, p3 = seq[(i - 1) % n], seq[i % n], seq[(i + 1) % n], seq[(i + 2) % n]
    pos, slope = [], []
    for k in range(3):
        a = 2.0 * p0[k] - 5.0 * p1[k] + 4.0 * p2[k] - p3[k]
        b = -p0[k] + 3.0 * p1[k] - 3.0 * p2[k] + p3[k]
        c = p2[k] - p0[k]
        pos.append((p1[k] * 2.0 + c * t + a * t * t + b * t ** 3) * 0.5)
        slope.append((c + a * (2.0 * t) + b * (3.0 * t * t)) * 0.5)
    return tuple(pos), tuple(slope)


# ---- pure: the hang and the simulation ----------------------------------------------------------

def hang_of(turn, follow: float, *, up=UP, forward=FORWARD):
    """The world turn a chain's hang takes from the parent's world turn `turn` (a unit quaternion
    from the parent's rest): the parent's heading about `up` in full, and `follow` (0 to 1) of
    the rest of its turn, its pitch and roll. Returns a (w, x, y, z) tuple."""
    q = _qunit(tuple(turn))
    fwd = _qrot(q, forward)
    fwd = _sub(fwd, _mul(up, _dot(fwd, up)))
    yaw = _qbetween(forward, fwd, axis=up) if _len(fwd) > 1e-6 else q
    return _qslerp(yaw, q, follow)


def simulate(roots, hangs, links, hz, damping, fps: float, *, drive: float = 1.0,
             step: float = STEP, settle: float = SETTLE, min_loops: int = MIN_LOOPS):
    """Run one loop of the chain until it repeats; return `(frames, miss)`.

    - `roots`: the chain root's world position at each frame of the loop.
    - `hangs`: the hang's world turn at each frame, quaternions (`hang_of`).
    - `links`: each link's rest offset, root to tip, in world space at the parent's rest.
    - `hz`: each link's spring frequency; `damping`: one damping ratio, or one per link.
    - `fps`: frames a second as the game plays the loop (Factorio: animation_speed times 60).
    - `drive`: how much of the root's motion about its mean the weights feel.

    `frames[k]` is each link's end at frame `k`, root to tip, as tuples, on the real root.
    `miss` is how far the kept loop's end missed its start before the loop was closed."""
    n, m = len(roots), len(links)
    if len(hangs) != n or n < 2:
        raise ValueError("simulate needs a root and a hang for each of at least two frames")
    if len(hz) != m:
        raise ValueError(f"{m} links need {m} spring frequencies, not {len(hz)}")
    damp = [damping] * m if isinstance(damping, (int, float)) else list(damping)
    if len(damp) != m:
        raise ValueError(f"{m} links need one damping ratio or {m}, not {len(damp)}")
    real = [tuple(r) for r in roots]
    hangs = [_qunit(tuple(q)) for q in hangs]
    links = [tuple(v) for v in links]
    lengths = [_len(v) for v in links]
    dirs = [_unit(v) for v in links]
    kb = [(2.0 * 3.141592653589793 * f) ** 2 for f in hz]
    cb = [2.0 * z * 2.0 * 3.141592653589793 * f for z, f in zip(damp, hz)]
    mean = _mul(tuple(sum(r[k] for r in real) for k in range(3)), 1.0 / n)
    driven = [_add(mean, _mul(_sub(r, mean), drive)) for r in real]
    turned = [[_qrot(q, v) for q in hangs] for v in links]
    sub = max(1, ceil(1.0 / (fps * step)))
    h = 1.0 / (fps * sub)
    loops = max(min_loops, ceil(settle * fps / n))

    p, at = [], driven[0]
    for i in range(m):
        at = _add(at, _mul(_qrot(hangs[0], dirs[i]), lengths[i]))
        p.append(at)
    v = [(0.0, 0.0, 0.0)] * m
    keep, start = [], None
    for k in range(loops * n + 1):
        if k >= (loops - 1) * n:
            if k == (loops - 1) * n:
                start = list(p)
            keep.append(list(p))
        if k == loops * n:
            break
        for j in range(sub):
            x = k + j / sub
            r, vr = _crom(driven, x)
            vr = _mul(vr, fps)
            f = [(0.0, 0.0, 0.0)] * m
            prev_p, prev_v, turn = r, vr, IDENTITY
            for i in range(m):
                a, _ = _crom(turned[i], x)
                ta = _qrot(turn, a)
                bend = _sub(_mul(_sub(_add(prev_p, ta), p[i]), kb[i]),
                            _mul(_sub(v[i], prev_v), cb[i]))
                f[i] = _add(f[i], bend)
                if i:
                    f[i - 1] = _sub(f[i - 1], bend)
                turn = _qunit(_qmul(_qbetween(ta, _sub(p[i], prev_p)), turn))
                prev_p, prev_v = p[i], v[i]
            # Step, then hold each link to its length from the root out, and take each weight's
            # velocity from where it ended up.
            prev, _ = _crom(driven, x + 1.0 / sub)
            for i in range(m):
                was = p[i]
                want = _add(p[i], _mul(_add(v[i], _mul(f[i], h)), h))
                p[i] = _add(prev, _mul(_unit(_sub(want, prev)), lengths[i]))
                v[i] = _mul(_sub(p[i], was), 1.0 / h)
                prev = p[i]
    end = keep.pop()
    miss = max(_len(_sub(e, s)) for e, s in zip(end, start))
    gaps = [_sub(s, e) for e, s in zip(end, start)]
    frames = [[_add(_add(q, _mul(g, k / n)), _sub(real[k], driven[k])) for q, g in zip(pts, gaps)]
              for k, pts in enumerate(keep)]
    return frames, miss


# ---- Blender: sampling, posing and keying -------------------------------------------------------

def pose_link(rig, name: str, head, target, turn, stretch: float):
    """Pose link `name` from world `head` toward world `target`: its rest turned by the world turn
    `turn`, then the least further turn onto the target, stretched along itself by `stretch` and
    thinned to keep its volume; key location, rotation and scale. Returns the world turn applied
    to its rest, a mathutils Quaternion, for the next link."""
    import bpy
    from mathutils import Matrix, Quaternion, Vector

    pb = rig.pose.bones[name]
    rest = rig.matrix_world.to_3x3() @ rig.data.bones[name].matrix_local.to_3x3()
    rot = Quaternion(turn).to_matrix() @ rest
    head, want = Vector(head), (Vector(target) - Vector(head)).normalized()
    rot = (rot @ Vector((0.0, 1.0, 0.0))).rotation_difference(want).to_matrix() @ rot
    thin = 1.0 / sqrt(stretch)
    m = Matrix.Translation(head) @ rot.to_4x4() @ Matrix.Diagonal((thin, stretch, thin, 1.0))
    pb.matrix = rig.matrix_world.inverted() @ m
    bpy.context.view_layer.update()
    for channel in ("location", "rotation_quaternion", "scale"):
        pb.keyframe_insert(channel, group=name)
    return (rot @ rest.inverted()).to_quaternion()


def pose_chain(rig, chain, root, hang, points) -> list[float]:
    """Key every link of `chain` (bone names, root to tip) from world `root` through the
    simulated ends `points`, starting from the hang turn `hang`; return each link's stretch.

    Each link is set to quaternion mode and, after the first, to inherit no scale from the link
    before, so one link's stretch does not shear the next."""
    turn, prev, out = hang, root, []
    for i, (name, at) in enumerate(zip(chain, points)):
        pb = rig.pose.bones[name]
        pb.rotation_mode = "QUATERNION"
        if i:
            rig.data.bones[name].inherit_scale = "NONE"
        stretch = _len(_sub(tuple(at), tuple(prev))) / rig.data.bones[name].length
        turn = pose_link(rig, name, prev, at, turn, stretch)
        prev = at
        out.append(stretch)
    return out


def bake_loop(rig, chain, parent: str, frames, *, fps: float, hz, damping, drive: float = 1.0,
              follow: float = 0.35, close_frame: int | None = None, up=UP, forward=FORWARD,
              step: float = STEP, settle: float = SETTLE) -> dict:
    """Simulate and key `chain` (bone names, root to tip, each link's head on the one before's
    tail) trailing bone `parent` over `frames`, the scene frames of one loop of the rig's active
    action, in order. `close_frame`, when given, is keyed with the first frame's pose, for an
    action whose last frame repeats its first. The other parameters are `simulate`'s and
    `hang_of`'s.

    Returns `{"miss", "tip_swing", "stretch", "ends"}`: the closing miss, the tip's largest
    distance from its rest hang, the links' smallest and largest stretch, and the simulated link
    ends per frame, which the keyed tails should meet."""
    import bpy

    scene = bpy.context.scene
    frames = list(frames)
    mw = rig.matrix_world
    bones = rig.data.bones
    rest_parent = mw @ bones[parent].matrix_local
    root_in_parent = rest_parent.inverted() @ (mw @ bones[chain[0]].head_local)
    links = [tuple(mw.to_3x3() @ (bones[n].tail_local - bones[n].head_local)) for n in chain]
    rest_turn = rest_parent.to_3x3().normalized().inverted()
    roots, hangs = [], []
    for f in frames:
        scene.frame_set(f)
        H = mw @ rig.pose.bones[parent].matrix
        roots.append(tuple(H @ root_in_parent))
        hangs.append(hang_of(tuple((H.to_3x3().normalized() @ rest_turn).to_quaternion()),
                             follow, up=up, forward=forward))
    points, miss = simulate(roots, hangs, links, hz, damping, fps, drive=drive, step=step,
                            settle=settle)
    stretch, swing = [], 0.0
    rest_tip = [sum(c) for c in zip(*links)]
    for k, f in enumerate(frames):
        scene.frame_set(f)
        stretch += pose_chain(rig, chain, roots[k], hangs[k], points[k])
        at_rest = _add(roots[k], _qrot(hangs[k], rest_tip))
        swing = max(swing, _len(_sub(points[k][-1], at_rest)))
    if close_frame is not None:
        scene.frame_set(close_frame)
        pose_chain(rig, chain, roots[0], hangs[0], points[0])
    return {"miss": round(miss, 5), "tip_swing": round(swing, 4),
            "stretch": (round(min(stretch), 4), round(max(stretch), 4)), "ends": points}

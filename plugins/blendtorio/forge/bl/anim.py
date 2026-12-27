"""Animation helpers shared by the Blender modules and by build tests.

Blender 4.4 replaced the flat `Action.fcurves` with layers -> strips ->
channelbags, and 5.1 dropped the `fcurves` attribute entirely, so reaching for
it raises AttributeError rather than returning an empty list.

Both `mat.pulse` (keyframing emission strength) and `bm.spin_driver` (setting
keyframe interpolation on a rotation) need to walk an action's curves, so the
walk lives here rather than being written twice and fixed once.

The overshoot step check and the timing curves (`hermite`, `cyclic`) are pure Python and import
nothing from Blender, so a build's tests can walk the profile its pure-Python layout computes, and
a Blender caller can pass `fc.evaluate(f)` for each of `shipped_frames`. `new_action` imports bpy
inside itself for the same reason.

Bone posing is `forge.bl.pose`; a bone chain's simulated swing is `forge.bl.spring_chain`.
"""

from __future__ import annotations

OVERSHOOT_FRACTION = 0.5
"""Largest share of the main run's peak per-frame step that motion past the target may take.
The contact chamber's sphere in revision 17 overran its dock by 6 percent of its turn and rolled
back at 1.08 times the main run's peak step; the owner found the overshoot quick and the roll
back jarring (revision 18 brief, engine commit fd20beb). Revision 18 brakes into a 2 percent
overrun and settles back on a smoothstep, at 0.29 of the peak, and was accepted. Half sits
1.7 times over the accepted settle and 2.2 times under the rejected one."""


def fcurves(action):
    """Yield an action's fcurves across both Blender animation APIs."""
    if action is None:
        return
    if hasattr(action, "fcurves"):
        yield from action.fcurves
        return
    for layer in getattr(action, "layers", []):
        for strip in getattr(layer, "strips", []):
            for bag in getattr(strip, "channelbags", []):
                yield from getattr(bag, "fcurves", [])


def shipped_frames(spec, name: str) -> list[float]:
    """Scene times of output frames 0 to `count` of pass `name`: every frame the sheet ships and
    the one the game draws after the last. `forge.loop_seam.pass_frames` compares the two ends.

    A step check reads motion at these frames, not at every scene frame, because a folded source
    range ships every second scene frame and the player sees the step between shipped frames."""
    count = spec.frames_for(name)
    return [spec.source_position(i, name) for i in range(count + 1)]


def overshoot(values, target: float, *, fraction: float = OVERSHOOT_FRACTION) -> dict:
    """Per-frame step through the settle against the main run's peak step.

    `values` is one channel of a move sampled at `shipped_frames`, from its start to its rest:
    a position, an angle or a 0-to-1 progress along a path. The main run is every step until
    the motion reaches `target`. The settle is everything from there: the part of the crossing
    step that lies past the target, and every later step. A motion that passes its target
    between two shipped frames therefore counts that overrun as a settle step.

    The verdict fails when the settle's largest step exceeds `fraction` of the main run's. A
    motion that never reaches its target has no settle and passes."""
    values = [float(v) for v in values]
    if len(values) < 2 or values[0] == target:
        raise ValueError("an overshoot check needs a move that starts away from its target")
    d = 1.0 if target > values[0] else -1.0
    past = [d * (v - target) for v in values]
    reached = next((i for i, e in enumerate(past) if e >= 0.0), None)
    steps = [abs(b - a) for a, b in zip(values, values[1:])]
    if reached is None:
        main, settle = steps, [0.0]
    else:
        main = steps[:reached - 1] + [-past[reached - 1]]
        settle = [past[reached]] + steps[reached:]
    main_peak, settle_peak = max(main), max(settle)
    return {
        "reached": reached,
        "overrun": round(max(past[reached:]), 6) if reached is not None else 0.0,
        "main_peak": round(main_peak, 6),
        "settle_peak": round(settle_peak, 6),
        "ratio": round(settle_peak / main_peak, 3) if main_peak else 0.0,
        "verdict": "PASS" if settle_peak <= fraction * main_peak else "FAIL",
    }


def new_action(owner, name: str):
    """A fresh action `name` assigned to `owner` (an object or armature), replacing any action of
    that name, kept by a fake user so it survives while another action is assigned.

    Blender 5's actions are layered: the first `keyframe_insert` on `owner` creates the action's
    slot, layer, strip and channelbag, and `fcurves` above walks them."""
    import bpy

    old = bpy.data.actions.get(name)
    if old is not None:
        bpy.data.actions.remove(old)
    owner.animation_data_create()
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    owner.animation_data.action = action
    return action


def hermite(knots, s: float, m0=None, m1=None):
    """Cubic Hermite through `knots` [(s, value)] at `s`, clamped to the knots' range.

    Each inner knot's tangent is the finite difference of its neighbours, scaled by each
    segment's own length, so a segment meets its neighbours at their speed however unevenly the
    knots are spaced. `m0` and `m1` set the end tangents (per unit s); left `None`, each end takes
    its own segment's slope. Values may be floats or anything with + and scalar * (a Vector)."""
    n = len(knots)
    if n < 2:
        raise ValueError("hermite needs at least two knots")
    tang = []
    for i in range(n):
        if i == 0:
            tang.append(m0 if m0 is not None
                        else (knots[1][1] - knots[0][1]) / (knots[1][0] - knots[0][0]))
        elif i == n - 1:
            tang.append(m1 if m1 is not None
                        else (knots[-1][1] - knots[-2][1]) / (knots[-1][0] - knots[-2][0]))
        else:
            tang.append((knots[i + 1][1] - knots[i - 1][1]) / (knots[i + 1][0] - knots[i - 1][0]))
    s = min(max(s, knots[0][0]), knots[-1][0])
    for i in range(n - 1):
        s0, p0 = knots[i]
        s1, p1 = knots[i + 1]
        if s <= s1:
            h = s1 - s0
            t = (s - s0) / h
            return ((2 * t ** 3 - 3 * t ** 2 + 1) * p0 + (t ** 3 - 2 * t ** 2 + t) * h * tang[i]
                    + (-2 * t ** 3 + 3 * t ** 2) * p1 + (t ** 3 - t ** 2) * h * tang[i + 1])
    return knots[-1][1]


def cyclic(knots, x: float, period: float):
    """`hermite` through `knots` over one loop of `period`, at `x` taken modulo the period.

    The knots run from s = 0 to s = `period`, and the last repeats the first's value. Both ends
    take one slope, the difference across the seam, so the loop leaves its start at the speed it
    arrives: a timing curve that closes without a kink."""
    if knots[0][0] != 0 or knots[-1][0] != period:
        raise ValueError(f"cyclic knots run from 0 to the period {period}, "
                         f"not {knots[0][0]} to {knots[-1][0]}")
    m = (knots[1][1] - knots[-2][1]) / (knots[1][0] - knots[0][0] + knots[-1][0] - knots[-2][0])
    return hermite(knots, x % period, m, m)

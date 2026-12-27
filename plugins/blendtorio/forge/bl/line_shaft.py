"""Check a building's exposed drive against the positive world X/Y line shafts."""

from math import atan2, degrees, hypot


def check_direction(spec, scene, facing="north", yaw=0):
    """Measure world rotations after the view turns, even on a one-frame preview."""
    if not spec.line_shafts:
        return
    turns = round(yaw / 90)
    if abs(yaw - turns * 90) > 1e-5:
        raise ValueError(f"{spec.id}/{facing}: line shafts require a cardinal orientation")
    rods = []
    for name, axis in spec.line_shafts:
        label = f"{spec.id}/{facing}: line shaft {name!r}"
        obj = scene.objects.get(name)
        if obj is None or obj.type != "MESH":
            raise ValueError(f"{label}: missing mesh")
        if axis not in ("X", "Y"):
            raise ValueError(f"{label}: north axis must be X or Y")
        rods.append((label, obj, (int(axis == "Y") + turns) % 2, []))

    frame, subframe = scene.frame_current, scene.frame_subframe
    try:
        for i in range(spec.frames_for("base")):
            scene.frame_set(**spec.source_time(i, "base"))
            for _, obj, _, poses in rods:
                poses.append(obj.matrix_world.to_quaternion())
    finally:
        scene.frame_set(frame, subframe=subframe)

    for label, _, axis, poses in rods:
        # Left multiplication gives the world-space change, independent of the
        # mesh's local rest orientation. q and -q describe the same rotation.
        steps = [(b @ a.conjugated())[:] for a, b in zip(poses, poses[1:] + poses[:1])]
        check_steps(label, axis, steps)


def check_steps(label, axis, steps):
    """Check signed increments, including the wrap. Allow holds within a moving loop."""
    moved = False
    for i, (w, x, y, z) in enumerate(steps):
        along, across = (x, y) if axis == 0 else (y, x)
        step = degrees(2 * atan2(along if w >= 0 else -along, abs(w)))
        if hypot(across, z) > 1e-5 or step < -0.001 or abs(step) >= 179.999:
            raise ValueError(
                f"{label}: samples {i}->{(i+1) % len(steps)} expected +{'XY'[axis]}, "
                f"measured {step:.4f} degrees, off-axis magnitude {hypot(across, z):.6f}")
        moved |= step > 0.001
    if not moved:
        raise ValueError(f"{label}: stationary over the entire base cycle")

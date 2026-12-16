"""Render a rotated vehicle: one image per world yaw, per pass.

This is the rotated class's equivalent of `forge.bl.render`, and it exists for
the same reason `belt_render` and `structure_render` do -- the contract genuinely
differs. `forge.bl.render` walks *passes* over *frames* at one orientation and
frames from a footprint plus margins. This walks *yaws*, and its frame is the
ENVELOPE of the silhouette over all of them (`forge.rotated`).

What is deliberately NOT forked
-------------------------------
The sun, the fill, the world and the ground come from `forge.bl.rig` unchanged,
driven by the build's ordinary `EntitySpec`, and the passes come from
`forge.bl.render._pass`. A boat lit differently from the canal it sails on would
not read as the same world. Only the camera and the resolution are this file's,
because only they depend on the envelope.

The model turns, the rig does not
---------------------------------
Same doctrine as the belt, the structure and a four-facing building, and here it
is not merely doctrine: the sun is fixed in the game world, so a boat heading
east has to be lit from the same side as one heading north. Turning the *rig*
instead would light 256 boats from 256 different suns and the sweep would strobe.
`forge.bl.render.turned` is the one implementation, shared.

Two passes, two cameras
-----------------------
Unlike a structure, the shadow here is NOT baked into the frame: a rotated layer
takes `draw_as_shadow`, so the shadow ships as its own sheet at its own size and
its own shift. That means the camera is rebuilt per pass, not per entity -- the
shadow's envelope is wider and sits somewhere else entirely.

Time frames
-----------
An animated spec renders every yaw at every time sample, the sun fixed and the
camera unchanged, so all cells share the pass's one frame. The art is parented
under one unkeyed pivot first, and the pivot is what turns: a render evaluates
the animation at the current frame, and that would overwrite a turn written
onto a root whose own transform is keyed. Before any GPU is spent the pose
after the last frame is compared with the first (`rotated.closure`) and the
planted feet give the ground travel (`rotated.step_travel`), written to
`rotated.MOTION`.
"""

from __future__ import annotations

import json
import os
from math import cos, floor, radians, sin

import bpy
import mathutils
import numpy as np

from .. import cameras, rotated as rotmod, sun as sunmod
from ..contract import EntitySpec
from . import rig
from .render import _entity_pass, _kept_between_frames, turned


def camera(rspec: rotmod.RotatedSpec,
           frame: rotmod.RotatedFrame) -> bpy.types.Object:
    """Orthographic camera on one pass's envelope frame.

    `ortho_scale` is the frame's width in tiles and `sensor_fit` is HORIZONTAL,
    so the frame spans exactly `frame_w_tiles` of world across `res_x` pixels:
    `ppt` pixels per tile, because the shared contract derives the width from
    the even resolution (`forge.contract.pixel_axis`). A rotated camera keeps
    the building camera's density rule rather than one of its own.

    The camera then slides to put the IMAGE CENTRE at `(u_centre, v_centre)` on
    the camera plane: the padded envelope's centre on the pixel grid. The
    emitted `shift` is that same point with v negated, because Factorio's +y
    points down the screen. Both axes move, because a cast shadow's envelope
    is not centred on the entity in u either.
    """
    cameras.require_renderable(rspec)
    t = radians(rspec.projection.tilt_deg)

    data = bpy.data.cameras.get(rig.CAM) or bpy.data.cameras.new(rig.CAM)
    data.name = rig.CAM
    data.type = "ORTHO"
    data.sensor_fit = "HORIZONTAL"
    data.ortho_scale = frame.ortho_scale
    data.clip_start = 1.0
    data.clip_end = 400.0
    data.shift_x = 0.0
    data.shift_y = 0.0

    ob = rig._obj(rig.CAM, data)
    ob.data = data
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = (t, 0.0, 0.0)

    view = mathutils.Vector((0.0, sin(t), -cos(t)))
    up = mathutils.Vector((0.0, cos(t), sin(t)))
    right = mathutils.Vector((1.0, 0.0, 0.0))
    ob.location = (-view * 100.0) + (up * frame.v_centre) + (right * frame.u_centre)

    bpy.context.scene.camera = ob
    return ob


def apply(rspec: rotmod.RotatedSpec, spec: EntitySpec,
          frame: rotmod.RotatedFrame, samples: int = 128) -> None:
    """Build or refresh the rig for one pass. Idempotent, FORGE_* only."""
    rig.world()
    rig.sun(light=sunmod.of(rspec))
    rig.fill(spec)
    rig.ground(spec)
    rig.render_settings(spec, samples=samples, res=(frame.res_x, frame.res_y))
    camera(rspec, frame)


def render_set(
    rspec: rotmod.RotatedSpec,
    mod,
    outdir: str,
    samples: int = 128,
    indices: tuple[int, ...] | None = None,
    passes: tuple[str, ...] | None = None,
) -> dict[str, list[str]]:
    """Render every yaw of every pass. Returns {pass: [paths]}.

    The build supplies `build_rotated(rspec)` and it is called ONCE: the sweep
    turns the built art rather than rebuilding it, because 256 rebuilds of a
    hull is minutes of pure waste and because rebuilding cannot be bit-identical
    across yaws the way a rigid rotation is.
    """
    problems = rotmod.check(rspec)
    if problems:
        raise SystemExit("[forge] rotated spec rejected:\n  "
                         + "\n  ".join(problems))

    spec = mod.SPEC
    print("[forge] " + rotmod.describe(rspec).replace("\n", "\n[forge] "))

    _clean()
    mod.build_rotated(rspec)

    times: tuple[float | None, ...] = (None,)
    pivot = _pivot() if (rspec.is_animated() or rspec.couples) else None
    if rspec.is_animated():
        motion = measure(rspec)
        _report(rspec, motion)
        refuse_open_loop(rspec, motion)
        mpath = rotmod.motion_path(outdir, rspec)
        os.makedirs(os.path.dirname(mpath), exist_ok=True)
        with open(mpath, "w", encoding="utf-8") as fh:
            json.dump(motion.to_json(), fh, indent=2)
        times = motion.samples

    todo = tuple(indices) if indices is not None else tuple(range(rspec.directions))
    want = tuple(passes) if passes is not None else rspec.passes

    written: dict[str, list[str]] = {}
    for name in want:
        frame = rotmod.frame_for(rspec, name)
        pdir = os.path.join(outdir, rspec.id, "rotated", name)
        stamp_path = os.path.join(pdir, rotmod.STAMP)
        stamp = rotmod.frame_stamp(frame, rspec)
        stale = (os.path.isdir(pdir) and _read_stamp(stamp_path) != stamp
                 and any(f.endswith(".png") for f in os.listdir(pdir)))
        if indices is not None and stale:
            raise SystemExit(
                f"[forge] {rspec.id}/{name}: the yaws already in {pdir} were "
                f"not rendered with this frame -- render every yaw, not a subset")
        apply(rspec, spec, frame, samples=samples)
        os.makedirs(pdir, exist_ok=True)
        only = rspec.cells_for(name)
        paths: list[str] = []
        # Each cell syncs only what changed since the last: the pose and the pivot's turn.
        with _entity_pass(name, spec), _kept_between_frames(bpy.context.scene):
            for t, when in enumerate(times):
                cells = [i for i in todo if only is None or (i, t) in only]
                if not cells:
                    continue
                if when is not None:
                    set_time(when)
                for i in cells:
                    if rspec.couples:
                        pivot.scale = (1.0, rspec.length_stretch(rspec.yaw_for_index(i)), 1.0)
                        bpy.context.view_layer.update()
                    with turned(rspec.yaw_for_index(i)):
                        path = os.path.join(pdir, rspec.cell_filename(i, t))
                        bpy.context.scene.render.filepath = path
                        bpy.ops.render.render(write_still=True)
                        paths.append(path)
        if rspec.couples:
            pivot.scale = (1.0, 1.0, 1.0)
            bpy.context.view_layer.update()
        if only is not None and indices is None:
            # Cells an earlier render left that this pass no longer renders.
            keep = {os.path.basename(p) for p in paths}
            for stray in os.listdir(pdir):
                if stray.endswith(".png") and stray not in keep:
                    os.remove(os.path.join(pdir, stray))
        # Written last, so an interrupted sweep leaves the old stamp and the
        # packer refuses the mixed directory.
        with open(stamp_path, "w", encoding="utf-8") as fh:
            json.dump(stamp, fh, indent=2)
        written[name] = paths
        print(f"[forge] {name}: {len(paths)} "
              f"{'cell(s)' if rspec.is_animated() else 'yaw(s)'} at "
              f"{frame.res_x}x{frame.res_y} -> {pdir}")
    return written


def _read_stamp(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def geometry_set(rspec: rotmod.RotatedSpec, mod) -> None:
    """Print the derived numbers and check the model against its hull box.

    NO GPU. One frame serves every direction, so a model that overruns the
    declared `hull_tiles` clips on some yaws and not others -- and a contact
    sheet of 16 of 256 will happily miss it. Catching it here costs seconds
    against an N-frame render.

    The check is on the CANONICAL geometry against the declared box, not on the
    envelope, because the envelope is derived from the box. What must fit is the
    art's circumscribing RADIUS -- see `rotated.envelope_overruns`, which owns
    the condition and the reason the earlier per-axis form was too strict.
    Evaluated meshes, because modifiers move the silhouette.
    """
    problems = rotmod.check(rspec)
    if problems:
        raise SystemExit("[forge] rotated spec rejected:\n  "
                         + "\n  ".join(problems))
    print("[forge] " + rotmod.describe(rspec).replace("\n", "\n[forge] "))

    _clean()
    mod.build_rotated(rspec)

    if rspec.is_animated():
        # The one frame has to hold every pose, so the art is checked at every
        # time sample and the worst of each measure is what must fit.
        _pivot()
        motion = measure(rspec)
        bounds, radius = [], 0.0
        for when in motion.samples:
            set_time(when)
            bounds.append(model_bounds())
            radius = max(radius, model_radius())
        x0, y0, z0 = (min(b[k] for b in bounds) for k in (0, 2, 4))
        x1, y1, z1 = (max(b[k] for b in bounds) for k in (1, 3, 5))
        set_time(motion.samples[0])
        _report(rspec, motion)
    else:
        motion = None
        x0, x1, y0, y1, z0, z1 = model_bounds()
        radius = model_radius()
    over = rotmod.envelope_overruns(radius, z0, z1, rspec)
    if rspec.couples:
        over += rotmod.coupled_overruns(model_plan_points(), rspec)
    if over:
        raise SystemExit(
            "[forge] the built art escapes the frame the declared box "
            "derives, so some yaw clips:\n  "
            + "\n  ".join(over)
            + "\n  Widen hull_tiles / model_height / model_floor and re-derive; "
              "never crop a yaw, and never tune the shift to hide it.")

    n = sum(len(o.data.vertices) for o in bpy.data.objects
            if o.type == "MESH" and not o.name.startswith(rig.PREFIX))
    # Report the radius, because the radius is what was checked. The old line
    # ended "inside the W x D hull box", which was false the moment any art
    # overhung the footprint -- and it said it in the same breath as a passing
    # check, which is the worst way for a log line to be wrong.
    box_r = (rspec.hull_tiles[0] ** 2 + rspec.hull_tiles[1] ** 2) ** 0.5 / 2.0
    print(f"[forge] model {n} verts, x [{x0:+.4f}, {x1:+.4f}] "
          f"y [{y0:+.4f}, {y1:+.4f}] z [{z0:+.4f}, {z1:+.4f}] tiles -- "
          f"radius {radius:.4f} of the box's {box_r:.4f} "
          f"({(box_r - radius) * 32.0:.1f} px spare at 32 px/tile)")
    if motion is not None:
        refuse_open_loop(rspec, motion)


PIVOT = "ForgeRotatedPivot"
"""The unkeyed empty an animated sweep turns. Not `rig.PREFIX`, so `turned`
treats it as the art's one root and `_clean` removes it with the art."""


def _pivot() -> bpy.types.Object:
    """Parent every root of the art under one unkeyed empty at the origin.

    The pivot is the identity, so each root keeps its world transform and any
    keyed transform keeps its meaning. Only the pivot is then parentless, and
    `turned` turns the pivot, whose matrix no frame change rewrites.
    """
    scene = bpy.context.scene
    roots = [ob for ob in scene.objects
             if ob.parent is None and not ob.name.startswith(rig.PREFIX)]
    pivot = bpy.data.objects.new(PIVOT, None)
    scene.collection.objects.link(pivot)
    for ob in roots:
        ob.parent = pivot
        ob.matrix_parent_inverse = mathutils.Matrix.Identity(4)
    bpy.context.view_layer.update()
    return pivot


def set_time(frame: float) -> None:
    """Evaluate the scene at a possibly fractional frame."""
    whole = floor(frame)
    bpy.context.scene.frame_set(int(whole), subframe=frame - whole)


def resolve_time(rspec: rotmod.RotatedSpec) -> tuple[float, float, str]:
    """(start, period, description) of the loop, binding the named action.

    The action goes to the scene's one armature: an animal rig has one, and
    guessing among several would sample whichever came first.
    """
    start = period = None
    source = "scene"
    if rspec.source_action is not None:
        action = bpy.data.actions.get(rspec.source_action)
        if action is None:
            raise SystemExit(
                f"[forge] {rspec.id}: no action {rspec.source_action!r} in the "
                f"built scene (have {sorted(a.name for a in bpy.data.actions)})")
        arms = [ob for ob in bpy.context.scene.objects
                if ob.type == "ARMATURE" and not ob.name.startswith(rig.PREFIX)]
        if len(arms) != 1:
            raise SystemExit(
                f"[forge] {rspec.id}: source_action needs exactly one armature "
                f"to bind it to, found {len(arms)}")
        data = arms[0].animation_data or arms[0].animation_data_create()
        data.action = action
        if getattr(data, "action_slot", True) is None:
            slots = list(getattr(data, "action_suitable_slots", ()))
            if not slots:
                raise SystemExit(
                    f"[forge] {rspec.id}: action {action.name!r} has no slot "
                    f"that suits armature {arms[0].name!r}")
            data.action_slot = slots[0]
        first, last = action.frame_range
        start, period = rotmod.period_of_action(first, last)
        source = f"action {action.name!r} frames {first:g}..{last:g}"
    if rspec.source_frame_range is not None:
        start, period = rotmod.period_of_range(rspec.source_frame_range)
        a, b = rspec.source_frame_range
        source += f", frames {a}..{b} inclusive"
    if start is None:
        raise SystemExit(f"[forge] {rspec.id}: nothing names the loop to sample")
    return start, period, source


def _pose() -> list[tuple[float, float, float]]:
    """World positions of every art vertex, objects in name order."""
    dg = bpy.context.evaluated_depsgraph_get()
    out: list[tuple[float, float, float]] = []
    for ob in sorted(bpy.context.scene.objects, key=lambda o: o.name):
        if ob.type != "MESH" or ob.name.startswith(rig.PREFIX):
            continue
        ev = ob.evaluated_get(dg)
        me = ev.data
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        m = np.array(ev.matrix_world)
        world = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        out += [tuple(v) for v in world.tolist()]
    return out


def measure(rspec: rotmod.RotatedSpec) -> rotmod.Motion:
    """Loop closure and ground travel, with the model facing north. No GPU."""
    start, period, source = resolve_time(rspec)
    samples = rotmod.time_samples(start, period, rspec.time_frames)
    poses = []
    for when in samples + (start + period,):
        set_time(when)
        poses.append(_pose())
    set_time(samples[0])
    gap = rotmod.closure(poses[0], poses[-1])
    return rotmod.Motion(
        start=start, period=period, samples=samples, source=source,
        step_travel=rotmod.step_travel(poses, 1.0 / rspec.projection.ppt),
        closure_tiles=gap[0] if gap else None,
        closure_offset=gap[1] if gap else None)


def _report(rspec: rotmod.RotatedSpec, motion: rotmod.Motion) -> None:
    ppt = rspec.projection.ppt
    print(f"[forge] time: {motion.source}; loop of {motion.period:g} frames "
          f"from {motion.start:g}, sampled every "
          f"{motion.period / rspec.time_frames:g}")
    if motion.closure_tiles is None:
        print("[forge] loop closure: not measured, the first pose and the one "
              "after the last differ in vertex count")
    else:
        print(f"[forge] loop closure: largest vertex gap "
              f"{motion.closure_tiles:.4f} tiles "
              f"({motion.closure_tiles * ppt:.2f} px at {ppt} px/tile)")
    steps = ", ".join("-" if s is None else f"{s:.4f}" for s in motion.step_travel)
    print(f"[forge] ground travel per frame (tiles): {steps}")
    cycle = motion.cycle_travel
    if cycle is None:
        print("[forge] ground travel: no vertex stays planted through any "
              "step -- declare cycle_travel_tiles")
    elif cycle < 1e-4:
        # A loop on planted feet measures zero or rounding noise: there is no distance per frame
        # to state, and dividing by it fails or prints a speed in the hundreds of millions.
        print("[forge] ground travel: 0 tiles per loop, the loop stands still")
    else:
        print(f"[forge] ground travel: {cycle:.4f} tiles per loop, "
              f"{cycle / rspec.time_frames:.4f} per frame -> unit "
              f"distance_per_frame, car animation_speed "
              f"{rspec.time_frames / cycle:.4f}")
    if rspec.cycle_travel_tiles is not None:
        print(f"[forge] ground travel declared: {rspec.cycle_travel_tiles:.4f} "
              f"tiles per loop; the wiring uses the declaration")


def refuse_open_loop(rspec: rotmod.RotatedSpec, motion: rotmod.Motion) -> None:
    """Stop when the pose after the last frame is not the first.

    One authoring pixel is the tolerance. A mean offset that carries the whole
    model is root motion: the engine moves the entity, so the cycle has to be
    authored on the spot.
    """
    limit = 1.0 / rspec.projection.ppt
    if motion.closure_tiles is None or motion.closure_tiles <= limit:
        return
    dx, dy, dz = motion.closure_offset
    raise SystemExit(
        f"[forge] {rspec.id}: the loop does not close -- the pose after the "
        f"last frame is up to {motion.closure_tiles:.4f} tiles from the first "
        f"(mean offset {dx:+.4f}, {dy:+.4f}, {dz:+.4f}); limit {limit:.4f}. "
        f"Key the last frame as the first, check the range, and author the "
        f"cycle on the spot rather than travelling.")


def model_radius() -> float:
    """Largest `hypot(x, y)` over the built art's VERTICES, in tiles.

    Vertices, not bounding-box corners: a box corner of a wide flat part sits
    outside the part, and inflating the radius by that much would reintroduce
    the over-strictness `rotated.envelope_overruns` exists to remove. Rig
    objects excluded for the same reason `model_bounds` excludes them -- the
    ground plane is hundreds of tiles across.
    """
    dg = bpy.context.evaluated_depsgraph_get()
    worst = 0.0
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.name.startswith(rig.PREFIX):
            continue
        try:
            ev = ob.evaluated_get(dg)
        except Exception:
            ev = ob
        m = ev.matrix_world
        for v in ev.data.vertices:
            p = m @ v.co
            worst = max(worst, (p.x * p.x + p.y * p.y) ** 0.5)
    return worst


def model_plan_points() -> list[tuple[float, float]]:
    """The convex hull of the built art's vertices in plan (x, y), in tiles. Rig objects
    excluded, as `model_radius` excludes them."""
    dg = bpy.context.evaluated_depsgraph_get()
    pts = set()
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.name.startswith(rig.PREFIX):
            continue
        try:
            ev = ob.evaluated_get(dg)
        except Exception:
            ev = ob
        m = ev.matrix_world
        for v in ev.data.vertices:
            p = m @ v.co
            pts.add((round(p.x, 6), round(p.y, 6)))
    return rotmod.convex_hull(sorted(pts))


def model_bounds() -> tuple[float, float, float, float, float, float]:
    """World AABB of the built art, in tiles: (x0, x1, y0, y1, z0, z1).

    Evaluated bounding boxes, because modifiers move the silhouette and the base
    mesh does not know it. Rig objects are excluded -- the ground plane is
    hundreds of tiles across and would swallow every check.
    """
    dg = bpy.context.evaluated_depsgraph_get()
    xs: list[float] = []
    ys: list[float] = []
    zs: list[float] = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or ob.name.startswith(rig.PREFIX):
            continue
        try:
            ev = ob.evaluated_get(dg)
        except Exception:
            ev = ob
        m = ev.matrix_world
        for corner in ev.bound_box:
            p = m @ mathutils.Vector(corner)
            xs.append(p.x)
            ys.append(p.y)
            zs.append(p.z)
    if not xs:
        raise SystemExit("[forge] build_rotated() produced no mesh -- an empty "
                         "sweep would pass every check and ship 256 blank "
                         "sprites")
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def _clean() -> None:
    """Drop the art, keep the rig."""
    for ob in list(bpy.data.objects):
        if not ob.name.startswith(rig.PREFIX):
            bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)

"""Render a `belt_animation_set`: 20 direction rows by N frame columns.

This is the belt's equivalent of `forge.bl.render`, and it exists because the
two contracts genuinely differ. `forge.bl.render` walks *passes* over *frames*
for one fixed orientation, and derives its frame from a footprint plus margins.
A belt walks *directions* over *frames*, and its frame is one tile of an
unbounded run -- square, centred on the tile origin, sized by `forge.belt`.

What is deliberately NOT forked
-------------------------------
Everything except the camera and the resolution comes from `forge.bl.rig`
unchanged, driven by the build's ordinary `EntitySpec`. The sun is calibrated
against vanilla and the fill, world and colour management were signed off on the
rev. 1 canal; a belt that lit itself differently would not be the asset that was
approved. `rig.render_settings` grew one optional `res` argument rather than a
second copy of itself.

The model turns, the rig does not
---------------------------------
`scripts/turntable.py` swings the *rig* because building materials read Object
coordinates and turning the model would re-texture it. A belt is the opposite
case and wants exactly that behaviour: the sun and the camera are fixed in the
game world, and a north-flowing canal must be the same casting as an
east-flowing one, seen from the same side and lit by the same key. Object
coordinates rotate with the object, so spinning the build about Z carries the
material with it and the flow keeps running down local +x whatever the row is.
That is why `build_belt` is handed a direction and returns oriented geometry,
rather than this module rotating the camera.

The shadow is baked, and it is one frame
----------------------------------------
`belt_animation_set` has no shadow layer -- vanilla's `transport-belt.png` has
the shadow drawn into the sheet. So the shadow is rendered separately (the
`shadow` pass of `forge.bl.render`, for the shadow-catcher alpha) and composited
underneath at pack time by `forge.sheet.pack_belt`.

It is **one frame per direction, not sixteen**. Only the water moves on this
asset; the ceramic that casts the shadow is static, so sixteen shadow frames
would be sixteen identical images. That is 20 shadow renders against 320 base
renders rather than 640 renders total.
"""

from __future__ import annotations

import os
from math import cos, radians, sin

import bpy
import mathutils

from .. import belt as beltmod, cameras
from .. import sun as sunmod
from ..contract import EntitySpec
from . import rig
from .render import _pass


def camera(bspec: beltmod.BeltSpec, spec: EntitySpec) -> bpy.types.Object:
    """Orthographic camera on one tile of the run.

    Unlike a building there is no shift to derive: the frame is centred on the
    tile origin by construction, so `v_centre` is 0 and Factorio's `shift` field
    is absent from the wiring entirely. `ortho_scale` is the frame's span in
    tiles and `sensor_fit` is HORIZONTAL, so one rendered pixel is exactly
    1/`ppt` of a tile across -- the same guarantee `forge.contract` gives, and
    the reason nothing downstream ever searches an image for the art.
    """
    cameras.require_renderable(bspec)
    g = beltmod.geometry(bspec)
    t = radians(spec.projection.tilt_deg)

    data = bpy.data.cameras.get(rig.CAM) or bpy.data.cameras.new(rig.CAM)
    data.name = rig.CAM
    data.type = "ORTHO"
    data.sensor_fit = "HORIZONTAL"
    data.ortho_scale = g.ortho_scale
    data.clip_start = 1.0
    data.clip_end = 400.0
    data.shift_x = 0.0
    data.shift_y = 0.0

    ob = rig._obj(rig.CAM, data)
    ob.data = data
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = (t, 0.0, 0.0)
    # Straight back along the view axis. No slide up the camera plane, because
    # the image centre IS the tile origin.
    ob.location = mathutils.Vector((0.0, -sin(t), cos(t))) * 100.0

    bpy.context.scene.camera = ob
    return ob


SQUASH = rig.PREFIX + "Squash"


def square_ground(bspec: beltmod.BeltSpec, spec: EntitySpec) -> bpy.types.Object:
    """Parent the row's art to an empty scaled 1/cos(tilt) along world y.

    Why, and the measurements behind it, are in `forge.belt.ground_stretch`.
    Short version: the engine steps a north neighbour a full tile of screen
    height, so a belt row rendered through a tilted camera is 29% short along
    flow on the north-south rows and gaps on every one of them.

    Parenting rather than scaling each object keeps every mesh, every UV layer
    and every Object-coordinate texture lookup in true model units -- the
    stretch is a property of the projection, not of the casting -- so the
    cross-section asserts in `build_belt` still measure what they think they
    measure. `matrix_parent_inverse` is left as identity on purpose: the
    default bind would cancel exactly the transform we are here to apply.
    """
    data = None
    ob = bpy.data.objects.get(SQUASH)
    if ob is None:
        ob = bpy.data.objects.new(SQUASH, data)
        bpy.context.scene.collection.objects.link(ob)
    ob.location = (0.0, 0.0, 0.0)
    ob.rotation_euler = (0.0, 0.0, 0.0)
    ob.scale = (1.0, beltmod.ground_stretch(bspec), 1.0)

    for art in list(bpy.data.objects):
        if art is ob or art.name.startswith(rig.PREFIX):
            continue
        if art.parent is None:
            art.parent = ob
            art.matrix_parent_inverse.identity()
    return ob


def apply(bspec: beltmod.BeltSpec, spec: EntitySpec, samples: int = 128) -> None:
    """Build or refresh the rig for a belt frame. Idempotent, FORGE_* only."""
    g = beltmod.geometry(bspec)
    rig.world()
    rig.sun(light=sunmod.of(bspec))
    rig.fill(spec)
    rig.ground(spec)
    rig.render_settings(spec, samples=samples, res=(g.frame_px, g.frame_px))
    camera(bspec, spec)
    square_ground(bspec, spec)


def render_set(
    bspec: beltmod.BeltSpec,
    mod,
    outdir: str,
    samples: int = 128,
    directions: tuple[str, ...] | None = None,
    passes: tuple[str, ...] = ("base", "shadow"),
) -> dict[str, dict[str, list[str]]]:
    """Render every direction row. Returns {direction: {pass: [paths]}}, an
    underground's and a splitter's start rows keyed `belt-structure/<direction>`
    (`forge.belt.structure_spec`).

    The build module supplies `build_belt(bspec, direction)`, which clears and
    rebuilds the scene's art for that row. Rebuilding per row rather than
    rotating one object is what lets curves, starts and ends -- which are
    genuinely different geometry, not the straight at another angle -- drop into
    the same loop without touching this file.
    """
    problems = beltmod.check(bspec)
    if problems:
        raise SystemExit("[forge] belt spec rejected:\n  " + "\n  ".join(problems))

    spec = mod.SPEC
    g = beltmod.geometry(bspec)
    print("[forge] " + beltmod.describe(bspec).replace("\n", "\n[forge] "))

    rows = directions or beltmod.BELT_DIRECTIONS
    scene = bpy.context.scene
    scene.frame_start = 0
    scene.frame_end = bspec.frames - 1

    # An underground's and a splitter's start rows, built from the spec without
    # moved starts into their own folder (`beltmod.structure_spec`).
    structure = beltmod.structure_spec(bspec)
    jobs = [(bspec, "belt", d) for d in rows]
    if structure is not None:
        jobs += [(structure, "belt-structure", d) for d in beltmod.STRUCTURE_STARTS
                 if directions is None or d in directions]

    written: dict[str, dict[str, list[str]]] = {}
    for row, (row_spec, folder, direction) in enumerate(jobs):
        _clean()
        mod.build_belt(row_spec, direction)
        apply(row_spec, spec, samples=samples)

        key = direction if folder == "belt" else f"{folder}/{direction}"
        written[key] = {}
        # base: every frame. shadow: one, because only the water moves, and
        # none on a row that bakes none (`beltmod.takes_shadow`). The `passes`
        # filter exists so a shadow fix costs 20 renders and not 340.
        shadow = 1 if beltmod.takes_shadow(direction) else 0
        for name, count in [p for p in (("base", bspec.frames), ("shadow", shadow))
                            if p[0] in passes and p[1]]:
            pdir = os.path.join(outdir, bspec.id, folder, direction, name)
            os.makedirs(pdir, exist_ok=True)
            # The stamp `forge.sheet.pack_belt` checks goes last, so an interrupted pass has none.
            stamp = os.path.join(pdir, sunmod.STAMP_FILE)
            if os.path.exists(stamp):
                os.remove(stamp)
            paths, observed = [], None
            with _pass(name, spec):
                for i in range(count):
                    scene.frame_set(i)
                    path = os.path.join(pdir, f"{i:04d}.png")
                    scene.render.filepath = path
                    bpy.ops.render.render(write_still=True)
                    if not paths:
                        observed = rig.observed_sun()
                    paths.append(path)
            sunmod.write_stamp(pdir, observed)
            written[key][name] = paths
        # Report what was rendered, not what a full run would have rendered --
        # a --belt-passes subset that still logs "16 base + 1 shadow" is a log
        # that lies about its own output.
        tally = ", ".join(f"{len(p)} {n}" for n, p in written[key].items())
        print(f"[forge] row {row:>2} {key:<16} "
              f"{tally} at {g.frame_px}x{g.frame_px}")

    return written


def _clean() -> None:
    """Drop the art, keep the rig. Rebuilding FORGE_* every row is wasted work
    and, worse, would re-seed nothing -- but leaving stale art in would silently
    render two canals on top of each other."""
    for ob in list(bpy.data.objects):
        if not ob.name.startswith(rig.PREFIX):
            bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)

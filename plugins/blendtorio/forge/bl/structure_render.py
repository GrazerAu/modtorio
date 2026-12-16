"""Render a `structure` sheet: one image per (variant, facing) cell.

This is the structure's equivalent of `forge.bl.render` and it exists for the
same reason `forge.bl.belt_render` does -- the contract genuinely differs.
`forge.bl.render` walks *passes* over *frames* for one fixed orientation and
derives its frame from a footprint plus margins. This walks *cells*, and its
frame is a fixed tile extent centred on the entity origin, sized by
`forge.structure`.

What is deliberately NOT forked
-------------------------------
Everything except the camera and the resolution comes from `forge.bl.rig`
unchanged, driven by the build's ordinary `EntitySpec`. The sun is calibrated
against vanilla; a gatehouse lit differently from the canal it stands on would
not read as the same world. `rig.render_settings` already takes an optional
`res`, which is all this path needs from it.

The model turns, the rig does not
---------------------------------
Same as the belt, and for the same reason: the sun and camera are fixed in the
game world, so a west-facing structure has to be the same casting as a
north-facing one seen from the same side. Materials in this repo read Object
coordinates, so rotating the OBJECTS carries the texture round with them and
every facing is one casting. `scripts/turntable.py` swings the rig instead --
that is a diagnostic, and a shipped structure rendered that way would have its
sun coming from four different places.

So the build supplies `build_structure(sspec, direction, variant)` and returns
geometry already at `structure.yaw_for(direction)`.

No ground squash
----------------
A belt row is stretched 1/cos(tilt) along world y because it TILES and the
engine steps a north neighbour a full tile of screen height
(`forge.belt.ground_stretch`). A structure does not tile -- it is drawn once,
at one position -- so it keeps the ordinary foreshortened building projection,
exactly like everything `forge.contract` frames. Squaring it here would make
the gatehouse 41% too deep against the canal it stands on.

Passes: base and shadow, never glow
-----------------------------------
`structure` has no shadow layer and no `draw_as_shadow` sibling -- vanilla bakes
the shadow into the frame -- so the shadow is rendered separately for its
shadow-catcher alpha and composited underneath at pack time by
`forge.sheet.pack_structure`. It is ONE frame per cell: nothing on a
`frame_count = 1` structure moves, and even an animated one animates something
that is not what casts the silhouette.
"""

from __future__ import annotations

import os
from math import cos, radians, sin

import bpy
import mathutils

from .. import cameras, structure as structmod
from .. import sun as sunmod
from ..contract import EntitySpec
from . import rig
from .render import _entity_pass, turned


def camera(sspec: structmod.StructureSpec, cell: structmod.Cell) -> bpy.types.Object:
    """Orthographic camera on one cell.

    There is no shift to derive: the frame is centred on the entity origin by
    construction, so the image centre IS the origin and the camera sits straight
    back along the view axis with no slide up the camera plane. `ortho_scale` is
    the frame's width in tiles and `sensor_fit` is HORIZONTAL, so one rendered
    pixel is exactly 1/ppt of a tile across.
    """
    cameras.require_renderable(sspec)
    t = radians(sspec.projection.tilt_deg)

    data = bpy.data.cameras.get(rig.CAM) or bpy.data.cameras.new(rig.CAM)
    data.name = rig.CAM
    data.type = "ORTHO"
    data.sensor_fit = "HORIZONTAL"
    data.ortho_scale = sspec.ortho_scale(cell)
    data.clip_start = 1.0
    data.clip_end = 400.0
    data.shift_x = 0.0
    data.shift_y = 0.0

    ob = rig._obj(rig.CAM, data)
    ob.data = data
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = (t, 0.0, 0.0)
    ob.location = mathutils.Vector((0.0, -sin(t), cos(t))) * 100.0

    bpy.context.scene.camera = ob
    return ob


def apply(sspec: structmod.StructureSpec, spec: EntitySpec,
          cell: structmod.Cell, samples: int = 128) -> None:
    """Build or refresh the rig for one cell. Idempotent, FORGE_* only."""
    res = sspec.cell_px(cell)
    rig.world()
    rig.sun(light=sunmod.of(sspec))
    rig.fill(spec)
    rig.ground(spec)
    rig.render_settings(spec, samples=samples, res=res)
    camera(sspec, cell)


def render_set(
    sspec: structmod.StructureSpec,
    mod,
    outdir: str,
    samples: int = 128,
    cells: tuple[structmod.Cell, ...] | None = None,
    passes: tuple[str, ...] = ("base", "shadow"),
) -> dict[str, dict[str, list[str]]]:
    """Render every cell. Returns {cell name: {pass: [paths]}}.

    The build supplies `build_structure(sspec, direction, variant)`, which clears
    and rebuilds the art for that cell. Rebuilding per cell rather than rotating
    one object is what lets the entry and exit variants -- genuinely mirrored
    geometry with a reversed chevron, not one model at another angle -- drop into
    the same loop without touching this file.
    """
    problems = structmod.check(sspec)
    if problems:
        raise SystemExit("[forge] structure spec rejected:\n  "
                         + "\n  ".join(problems))

    spec = mod.SPEC
    print("[forge] " + structmod.describe(sspec).replace("\n", "\n[forge] "))

    todo = cells or sspec.cells()
    scene = bpy.context.scene
    scene.frame_start = 0
    scene.frame_end = max(0, sspec.frames - 1)

    written: dict[str, dict[str, list[str]]] = {}
    for cell in todo:
        _clean()
        mod.build_structure(sspec, cell.direction, cell.variant)
        apply(sspec, spec, cell, samples=samples)

        written[cell.name] = {}
        # base: every frame (one, on a static structure). shadow: always one --
        # what casts the silhouette does not move -- and never on a patch, which
        # is drawn above the items (`structure.passes_for`).
        want = structmod.passes_for(cell, tuple(passes))
        for name, count in [p for p in (("base", sspec.frames), ("shadow", 1))
                            if p[0] in want]:
            pdir = os.path.join(outdir, sspec.id, "structure",
                                cell.variant, cell.direction, name)
            os.makedirs(pdir, exist_ok=True)
            # The stamp `forge.sheet.pack_structure` checks goes last, so an
            # interrupted pass has none.
            stamp = os.path.join(pdir, sunmod.STAMP_FILE)
            if os.path.exists(stamp):
                os.remove(stamp)
            paths, observed = [], None
            # The cell is authored already turned, so this is a no-op turn; it
            # stays for the one place a facing is applied.
            with _entity_pass(name, spec), turned(0.0):
                for i in range(count):
                    scene.frame_set(i)
                    path = os.path.join(pdir, f"{i:04d}.png")
                    scene.render.filepath = path
                    bpy.ops.render.render(write_still=True)
                    if not paths:
                        observed = rig.observed_sun()
                    paths.append(path)
            sunmod.write_stamp(pdir, observed)
            written[cell.name][name] = paths
        w, h = sspec.cell_px(cell)
        tally = ", ".join(f"{len(p)} {n}" for n, p in written[cell.name].items())
        print(f"[forge] cell {cell.name:<34} {tally} at {w}x{h}")

    return written


def geometry_set(
    sspec: structmod.StructureSpec,
    mod,
    cells: tuple[structmod.Cell, ...] | None = None,
) -> None:
    """Build every cell and run its asserts, with NO GPU spent.

    The handoff check -- does this cell leave the water aperture open, and does
    it fit its fixed frame -- costs seconds here against minutes of render, and
    a structure's frame is fixed, so "it did not fit" is a spec error the render
    would only show as a cropped silhouette. Run it before every render.
    """
    problems = structmod.check(sspec)
    if problems:
        raise SystemExit("[forge] structure spec rejected:\n  "
                         + "\n  ".join(problems))
    print("[forge] " + structmod.describe(sspec).replace("\n", "\n[forge] "))

    for cell in cells or sspec.cells():
        _clean()
        mod.build_structure(sspec, cell.direction, cell.variant)
        n = sum(len(o.data.vertices) for o in bpy.data.objects
                if o.type == "MESH" and not o.name.startswith(rig.PREFIX))
        u0, u1, v0, v1 = screen_bounds(sspec)
        tw, th = sspec.cell_tiles(cell)
        fit = (abs(u0) <= tw / 2.0 and abs(u1) <= tw / 2.0
               and abs(v0) <= th / 2.0 and abs(v1) <= th / 2.0)
        if not fit:
            raise SystemExit(
                f"[forge] {cell.name}: content spans u [{u0:+.3f}, {u1:+.3f}] "
                f"v [{v0:+.3f}, {v1:+.3f}] tiles against a fixed "
                f"{tw} x {th} frame -- widen frame_tiles and re-render; the "
                f"frame is never fitted to the model")
        print(f"[forge] cell {cell.name:<34} ok, {n:>5} verts, "
              f"u [{u0:+.3f}, {u1:+.3f}] v [{v0:+.3f}, {v1:+.3f}] of "
              f"{tw} x {th} tiles")


def screen_bounds(sspec: structmod.StructureSpec) -> tuple[float, float, float, float]:
    """Camera-plane bounds of the built art, in tiles: (u_min, u_max, v_min, v_max).

    Closed form off the evaluated bounding boxes -- `u = x`, `v = y*cos t +
    z*sin t`, the projection `forge.contract` is built on. Modifiers move the
    silhouette (displace is standard here), so the evaluated mesh is what is
    measured, never the base one. This does NOT include the cast shadow; the
    shadow's fit is the packer's gate, because only the packer has seen it.
    """
    # Authored (unstretched) art measured with the stretch folded into the
    # ground term, exactly as `forge.contract.Projection.ground_squash` does.
    ct, st = sspec.projection.ground_squash, sspec.projection.height_squash
    dg = bpy.context.evaluated_depsgraph_get()
    us: list[float] = []
    vs: list[float] = []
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
            us.append(p.x)
            vs.append(p.y * ct + p.z * st)
    if not us:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(us), max(us), min(vs), max(vs))


def _clean() -> None:
    """Drop the art, keep the rig. Leaving stale art in would silently render
    two gatehouses on top of each other -- and at four facings that reads as a
    thicker building, not as a bug."""
    for ob in list(bpy.data.objects):
        if not ob.name.startswith(rig.PREFIX):
            bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)

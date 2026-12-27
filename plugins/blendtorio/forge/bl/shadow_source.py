"""Scene side of the shadow gates: what in a prepared source view casts into the shadow pass,
and whether that shadow fits the frame the contract derives for it.

The shadow pass hides every subject from the camera and lets the rig's catcher take what the
calibrated sun throws (`render._render_pass_settings`). So a caster is any render-visible
geometry, whatever the viewport shows, and the frame is `contract.geometry(spec, "shadow")`,
sized from `model_height`, the footprint, the penumbra, one tile of pad and `shadow_margins`.

`source_problems` names what the source must not carry
(`render-projection.md § What the source casts`). `reach` measures how far the cast shadow and its soft edge actually reach on each side,
against that frame, over every frame the shadow pass ships.
"""

from __future__ import annotations

import bpy
import numpy as np

from .. import shadow_source as measure, sun as sunmod
from ..contract import geometry
from ..lights import require_no_stray_lights
from . import clearance, render, rig

GEOMETRY = {"MESH", "CURVE", "SURFACE", "FONT", "META"}


def _render_collections() -> set[str]:
    names = set()

    def walk(layer, parent_on):
        on = parent_on and not layer.exclude and not layer.collection.hide_render
        if on:
            names.add(layer.collection.name)
        for child in layer.children:
            walk(child, on)
    walk(bpy.context.view_layer.layer_collection, True)
    return names


def _casters(collections: set[str]) -> tuple[list, set[str]]:
    """Render-visible geometry the shadow pass keeps, and the names it keeps on purpose as
    unseen casters (`CASTER_FOR`)."""
    hidden, unseen, _ = render.pass_exclusions("shadow")
    gone = {ob.name for ob in hidden}
    return [ob for ob in bpy.context.scene.objects
            if ob.type in GEOMETRY and not ob.name.startswith(rig.PREFIX)
            and ob.name not in gone and not ob.hide_render and ob.visible_shadow
            and any(c.name in collections for c in ob.users_collection)], \
        {ob.name for ob in unseen}


def _world(ob, depsgraph):
    """World vertices and triangle indices of an object's evaluated geometry."""
    ev = ob.evaluated_get(depsgraph)
    try:
        me = ev.to_mesh()
    except RuntimeError:
        return None, None
    if me is None:
        return None, None
    try:
        me.calc_loop_triangles()
        co = np.empty(len(me.vertices) * 3, np.float64)
        me.vertices.foreach_get("co", co)
        idx = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", idx)
    finally:
        ev.to_mesh_clear()
    m = np.array(ev.matrix_world, np.float64)
    return co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], idx.reshape(-1, 3)


def _adapted_depsgraph():
    """A depsgraph that evaluates render-visible geometry hidden in the viewport, and the
    names of objects the author had hidden there."""
    scene = bpy.context.scene
    hidden = {ob.name for ob in scene.objects if ob.hide_viewport or ob.hide_get()}
    settings = clearance._source_viewport_settings(scene, bpy.context.view_layer)
    for curve in clearance._source_viewport_curves(settings):
        curve.mute = True
    return clearance._source_depsgraph(settings), settings, hidden


def source_problems(spec) -> list[str]:
    """What in this view would put a shadow into the sheet that the rig did not cast."""
    collections = _render_collections()
    problems = []
    try:
        require_no_stray_lights(bpy.context.scene.objects, rig.PREFIX)
    except RuntimeError as exc:
        problems.append(str(exc))
    for ob in bpy.context.scene.objects:
        if ob.name.startswith(rig.PREFIX) or ob.type not in GEOMETRY:
            continue
        if getattr(ob, "is_shadow_catcher", False):
            problems.append(f"{ob.name}: is a shadow catcher; the rig owns the only one")
    casters, unseen = _casters(collections)
    dg, _settings, hidden = _adapted_depsgraph()
    half_w, half_d = spec.tiles[0] / 2.0, spec.tiles[1] / 2.0
    for ob in casters:
        shown = "hidden" if ob.name in hidden else f"drawn as {ob.display_type.lower()}"
        if ob.name in hidden or ob.display_type in ("WIRE", "BOUNDS"):
            problems.append(f"{ob.name}: {shown} in the viewport but renders, so it casts a "
                            "shadow nobody sees the cause of; disable it for render")
        elif not ob.visible_camera and ob.name not in unseen:
            problems.append(f"{ob.name}: invisible to the camera but casts a shadow")
        verts, tris = _world(ob, dg)
        if verts is None:
            continue
        area = measure.ground_area(verts, tris, half_w, half_d)
        if area > measure.GROUND_AREA:
            problems.append(f"{ob.name}: a flat sheet on the ground with {area:.2f} square tiles "
                            "beyond the footprint; it darkens the catcher, so delete it or "
                            "disable its shadow")
    return problems


def reach(spec) -> dict:
    """How far this view's cast shadow reaches against its frame, over the shadow's frames.

    Each vertex at height z throws its shadow `ground_offset(z)` along the sun and blurs by
    `penumbra(z)` in every direction. Returns the tallest caster and the clearance in tiles
    on each side of the frame; a negative side is cut off by the frame's border.
    """
    scene = bpy.context.scene
    light = sunmod.of(spec)
    elevation = sunmod.resolve_shadow_elevation(spec.shadow_sun_elevation_deg, sun=light)
    ox, oy = sunmod.ground_offset(1.0, elevation_deg=elevation, sun=light)
    soft = sunmod.penumbra(1.0, elevation_deg=elevation, sun=light)
    collections = _render_collections()
    casters, _ = _casters(collections)
    dg, settings, _hidden = _adapted_depsgraph()
    lo = np.array([np.inf, np.inf])
    hi = -lo
    top, top_name, top_frame = -np.inf, None, None
    frames = spec.frames_for("shadow")
    for i in range(frames):
        frame = spec.source_frame(i, "shadow")
        scene.frame_set(**spec.source_time(i, "shadow"))
        dg = clearance._source_depsgraph(settings)
        for ob in casters:
            verts, _ = _world(ob, dg)
            if verts is None or not len(verts):
                continue
            a, b = measure.cast_extent(verts, (ox, oy), soft)
            lo, hi = np.minimum(lo, a), np.maximum(hi, b)
            k = int(verts[:, 2].argmax())
            if verts[k, 2] > top:
                top, top_name, top_frame = float(verts[k, 2]), ob.name, frame
    if top_name is None:
        return {"casters": 0}
    return {
        "casters": len(casters), "frames": frames,
        "top": round(top, 4), "top_object": top_name, "top_frame": top_frame,
        "model_height": spec.model_height,
        "clear": measure.clearances(lo, hi, geometry(spec, "shadow"),
                                    spec.projection.ground_squash),
    }

"""The standard scene in Blender: set it up, record it and check it (BRIEF C2).

`setup(spec)` is the scene every pass renders from and every authoring session should see:
`rig.apply` with the effective defaults, then `check`. `snapshot` records the evaluated scene
in the form `forge.scene.problems` compares, so parents, constraints and drivers count, not the
values a script asked for. `skills/forge/references/render-contract.md` states the tiers.
"""

from __future__ import annotations

from math import degrees

import bpy
import mathutils

from .. import scene as standard
from ..lights import pass_names
from ..contract import EntitySpec
from . import rig


def _matrix(ob) -> list[list[float]]:
    return [[float(v) for v in row] for row in ob.matrix_world]


def _lamp(ob, depsgraph) -> dict:
    if ob is None or ob.type != "LIGHT":
        return {"type": None}
    ev = ob.evaluated_get(depsgraph)
    data = ev.data
    out = {"type": data.type, "energy": float(data.energy), "color": [float(c) for c in data.color],
           "location": [float(v) for v in ev.matrix_world.translation]}
    if data.type == "SUN":
        direction = (ev.matrix_world.to_3x3() @ mathutils.Vector((0.0, 0.0, -1.0))).normalized()
        out.update(direction=[float(v) for v in direction], angle_deg=degrees(data.angle))
    if data.type == "AREA":
        out["size"] = float(data.size)
    owners = (data, getattr(data, "cycles", None))
    out["casts"] = any(owner is not None and bool(getattr(owner, attr, False))
                       for owner in owners for attr in ("use_shadow", "cast_shadow"))
    return out


def _world(scene) -> dict:
    w = scene.world
    if w is None or not w.use_nodes or w.node_tree is None:
        return {}
    nodes = w.node_tree.nodes
    out: dict = {}
    background = next((n for n in nodes if n.type == "BACKGROUND"), None)
    if background is not None:
        out["strength"] = float(background.inputs["Strength"].default_value)
    ramp = next((n for n in nodes if n.type == "VALTORGB"), None)
    if ramp is not None:
        out["ramp"] = [[float(e.position), [float(c) for c in e.color]]
                       for e in ramp.color_ramp.elements]
    span = next((n for n in nodes if n.type == "MAP_RANGE"), None)
    if span is not None:
        out["range"] = [float(span.inputs["From Min"].default_value),
                        float(span.inputs["From Max"].default_value)]
    return out


def _ground(depsgraph) -> dict:
    ob = bpy.data.objects.get(rig.GROUND)
    if ob is None or ob.type != "MESH":
        return {"present": False}
    ev = ob.evaluated_get(depsgraph)
    xs = [(ev.matrix_world @ v.co).x for v in ev.data.vertices]
    return {"present": True, "is_shadow_catcher": bool(ob.is_shadow_catcher),
            "visible_diffuse": bool(ob.visible_diffuse), "visible_glossy": bool(ob.visible_glossy),
            "size": float(max(xs) - min(xs)) if xs else 0.0,
            "location": [float(v) for v in ev.matrix_world.translation]}


def _grade(scene) -> dict | None:
    from . import grade

    node = grade._group_node(scene)
    if node is None:
        return None
    names = dict(standard.GRADE_PARAMETERS)
    return {s.name: float(s.default_value) for s in node.inputs if s.name in names}


def _preserved(spec: EntitySpec) -> list[str]:
    """The preserved-lighting checks `rig.apply` runs, as problems rather than a raise."""
    try:
        rig._preserved_lighting(spec)
    except ValueError as error:
        return [str(error)]
    return []


def snapshot(spec: EntitySpec) -> dict:
    """The evaluated scene, in the form `forge.scene.problems` compares."""
    scene = bpy.context.scene
    depsgraph = bpy.context.evaluated_depsgraph_get()
    cam = scene.camera
    camera = {}
    if cam is not None:
        data = cam.evaluated_get(depsgraph).data
        camera = {"name": cam.name, "type": data.type, "sensor_fit": data.sensor_fit,
                  "ortho_scale": float(data.ortho_scale),
                  "shift": [float(data.shift_x), float(data.shift_y)],
                  "clip": [float(data.clip_start), float(data.clip_end)],
                  "matrix_world": _matrix(cam.evaluated_get(depsgraph))}
    r = scene.render
    view = scene.view_settings
    holdouts = []
    for ob in scene.objects:
        tags = {tag: ob.get(tag) for tag in standard.PASS_TAGS if ob.get(tag) is not None}
        if ob.is_holdout or tags:
            holdouts.append({"name": ob.name, "is_holdout": bool(ob.is_holdout),
                             "visible_shadow": bool(ob.visible_shadow),
                             "tags": {k: sorted(pass_names(v)) for k, v in tags.items()}})
    lighting = standard.pinned(spec)["lighting"]
    return {
        "camera": camera,
        "render": {"resolution": [r.resolution_x, r.resolution_y],
                   "percentage": r.resolution_percentage,
                   "pixel_aspect": [float(r.pixel_aspect_x), float(r.pixel_aspect_y)],
                   "use_border": bool(r.use_border),
                   "film_transparent": bool(r.film_transparent),
                   "file_format": r.image_settings.file_format,
                   "color_mode": r.image_settings.color_mode,
                   "color_depth": r.image_settings.color_depth},
        "view": {"view_transform": view.view_transform, "look": view.look,
                 "exposure": float(view.exposure), "gamma": float(view.gamma),
                 "use_curve_mapping": bool(view.use_curve_mapping),
                 "display_device": scene.display_settings.display_device},
        "holdouts": holdouts,
        "sun": _lamp(scene.objects.get(rig.SUN), depsgraph),
        "fill": _lamp(scene.objects.get(rig.FILL), depsgraph),
        "front": _lamp(scene.objects.get(rig.FILL + "_Front"), depsgraph),
        "visible_fills": sorted(ob.name for ob in rig.fills() if not ob.hide_render),
        "world": _world(scene),
        "ground": _ground(depsgraph),
        "grade": _grade(scene),
        "preserved": _preserved(spec) if lighting else [],
    }


def check(spec: EntitySpec, defaults: dict | None = None, reason: str | None = None,
          absent_passes: tuple[str, ...] = ()) -> dict:
    """The scene against the standard. `{"ok", "problems", "notes", "pinned"}`.

    `defaults` are the effective defaults (`forge.scene.defaults`), the engine's when None.
    `reason` is the build's stated reason for a pinned override; a pin without one is noted.
    `absent_passes` are the checked view's, passes it declares without a subject.
    """
    pins = standard.pinned(spec)
    observed = snapshot(spec)
    problems = standard.problems(observed, spec, defaults, absent_passes)
    notes = []
    if any(pins.values()) and not (reason and reason.strip()):
        notes.append("pinned override declares no reason")
    return {"ok": not problems, "problems": problems,
            "contract_problems": standard.contract_problems(observed, spec, absent_passes),
            "notes": notes,
            "pinned": [k for k, v in pins.items() if v]}


def setup(spec: EntitySpec, defaults: dict | None = None, samples: int = 128) -> dict:
    """Make the current scene the standard scene for `spec`, then check it.

    Applies the rig with the effective defaults and raises ValueError naming every problem the
    check finds. Returns the check's result.
    """
    rig.apply(spec, samples=samples, defaults=defaults)
    result = check(spec, defaults)
    if not result["ok"]:
        raise ValueError("the scene is not the standard scene:\n  " + "\n  ".join(result["problems"]))
    return result

"""Render the item class (`forge.item`) in Blender: every pose's still, the review orbit, the
geometry check and the clean-source digest.

Each pose builds from its source in a clean scene, so one pose's visibility never reaches the
next. The light and the camera are the engine's: the `item` profile's tilt and sun vector
(`forge.cameras.ITEM`) and the D9: B studio (`rig.item_studio`), swung by the pose's yaw about
the subject. The still renders through the base pass's settings, emission off and stray lights
refused, under the item look (`forge.item.grade`): Khronos PBR Neutral at +0.22 EV and the
shared linear compositor (`grade.linear_graded`), all in float before the 8-bit PNG. The packer
(`scripts/pack_item.py`) frames the stills into icons in system Python.

Two more renders reuse a pose's camera. The icon pose's material mask (`_mask`) draws every
material as a flat colour (`forge.item.mask_colours`) with the lights hidden, one sample and
`LINEAR_VIEW` (Standard, no look, 0 EV), as the contact pass does. When the project sets
`bands.item.contact_shadow`, each pose's contact pass (`_contact`) draws the ground's
occlusion near the subject: the subject hidden from the camera
but still occluding, the lights hidden, and a ground plane under it whose alpha is the share of
its hemisphere, leaned toward the sun, that the subject blocks within `CONTACT_REACH`.
"""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path

import bpy
import mathutils

from .. import cameras
from .. import item as itemmod
from .. import scene as standard
from ..contract import EntitySpec
from ..lights import require_no_stray_lights
from ..sources import ProceduralSource
from . import gpu_queue, rig
from . import sources as source_loader

NOT_SUBJECT = ("LIGHT", "CAMERA", "EMPTY")


def _clean() -> None:
    """Empty the scene and the data a builder makes, so a procedural pose starts from nothing."""
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for collection in list(bpy.data.collections):
        bpy.data.collections.remove(collection)
    for block in (bpy.data.meshes, bpy.data.curves, bpy.data.cameras, bpy.data.lights):
        for data in list(block):
            if data.users == 0:
                block.remove(data)


def _layer_collection(layer, name: str):
    todo = [layer]
    while todo:
        current = todo.pop()
        if current.collection.name == name:
            return current
        todo.extend(current.children)
    return None


def _show(spec: itemmod.ItemSpec, pose: itemmod.Pose) -> list[str]:
    """Show what `pose` shows: its collection alone, or the source less every collection another
    pose names. Returns the shown subject objects' names."""
    named = spec.named_collections()
    missing = [name for name in named if bpy.data.collections.get(name) is None]
    if missing:
        raise ValueError(f"{spec.id}: the source has no collection {', '.join(map(repr, missing))} "
                         "that a pose names")
    layer = bpy.context.view_layer
    if pose.collection:
        collection = bpy.data.collections[pose.collection]
        collection.hide_render = False
        found = _layer_collection(layer.layer_collection, pose.collection)
        if found is not None:
            found.exclude = False
        shown = set(collection.all_objects)
        for ob in rig.subject_objects():
            if ob not in shown:
                ob.hide_render = True
    else:
        hidden = {ob for name in named for ob in bpy.data.collections[name].all_objects}
        for ob in hidden:
            ob.hide_render = True
    layer.update()
    return sorted(ob.name for ob in rig.subject_objects() if _renders(ob, layer))


def _renders(ob, layer) -> bool:
    return (ob.name in layer.objects and not ob.hide_render
            and getattr(ob, "visible_camera", True)
            and not (ob.users_collection and all(c.hide_render for c in ob.users_collection)))


def prepare(module, spec: itemmod.ItemSpec, root: Path, pose: itemmod.Pose) -> list[str]:
    """Load the source in a clean scene and show `pose`. Returns the shown objects' names."""
    _clean()
    selected = source_loader.load(spec.source, root)
    if isinstance(selected, ProceduralSource):
        builder = getattr(module, selected.builder, None)
        if builder is None:
            raise AttributeError(f"procedural source names missing builder {selected.builder!r}")
        builder(spec)
    return _show(spec, pose)


def subject_points() -> list:
    """The shown subject's evaluated world vertices."""
    dg = bpy.context.evaluated_depsgraph_get()
    layer = bpy.context.view_layer
    points = []
    for ob in rig.subject_objects():
        if not _renders(ob, layer):
            continue
        ev = ob.evaluated_get(dg)
        mesh = ev.to_mesh()
        try:
            points += [ev.matrix_world @ v.co for v in mesh.vertices]
        finally:
            ev.to_mesh_clear()
    return points


def _box(points):
    lo = mathutils.Vector([min(p[i] for p in points) for i in range(3)])
    hi = mathutils.Vector([max(p[i] for p in points) for i in range(3)])
    return lo, hi


def _camera(spec: itemmod.ItemSpec):
    return spec.camera or cameras.ITEM.camera


def _size(points) -> float:
    """The subject's longest side, in metres: the studio's `side` and the AO distance's unit."""
    lo, hi = _box(points)
    return max(hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, 1e-3)


def _rig(spec: itemmod.ItemSpec, yaw_deg: float, points, samples: int, res: int,
         look: dict) -> dict:
    """Light and frame the shown subject at `yaw_deg` in the item studio (`rig.item_studio`)
    at `look["studio"]`. The scene rests at `LINEAR_VIEW`; the still switches to the look's
    view for its own render (`_still`). Returns the pose's record."""
    camera = _camera(spec)
    lo, hi = _box(points)
    centre = (lo + hi) / 2.0
    side = _size(points)
    studio = rig.item_studio(centre, side, yaw_deg, look["studio"], light=camera.sun)
    rig.render_settings(None, samples=samples, res=(res, res))
    rig.set_view(bpy.context.scene, *standard.LINEAR_VIEW)
    _, framing = rig.item_camera(points, yaw_deg, camera.tilt_deg, itemmod.MARGIN)
    bpy.context.view_layer.update()
    geometry = itemmod.geometry(spec, max(framing["projected_span"]), res)
    if abs(geometry.ortho_scale - framing["ortho_scale"]) > 1e-9:
        raise RuntimeError("the item camera and forge.item.geometry disagree on the frame")
    fill = studio["lights"][rig.FILL]
    return {"yaw_deg": yaw_deg, "geometry": asdict(geometry), "framing": framing,
            "fill": {"energy": fill["energy"], "size": fill["size"], "side_m": side,
                     "location": fill["location"]},
            "studio": studio, "sun": rig.observed_sun()}


def _still(spec: itemmod.ItemSpec, path: Path, look: dict, points) -> dict:
    """Render the base pass's settings to `path` through the item look: its Khronos view and
    the shared linear compositor (`grade.linear_graded`) at its AO weight, sharpen and blur, its
    AO pass at `occlusion` of the subject's longest side. Returns the still's view record."""
    from . import grade
    from .render import _pass
    from .item_finish import applied

    scene = bpy.context.scene
    require_no_stray_lights(scene.objects, rig.PREFIX)
    # The pass context reads an EntitySpec only for tint passes and source compositing; a 1x1
    # stand-in with Forge lighting keeps the scene's compositor, which is the linear one.
    stand_in = EntitySpec(id=spec.id, tiles=(1, 1))
    view, comp = look["view"], look["compositor"]
    scene.render.filepath = str(path)
    distance = comp["occlusion"] * _size(points)
    viewed = rig.viewed(scene, view["view_transform"], view["look"], view["exposure"],
                        view.get("gamma", 1.0))
    graded = grade.linear_graded(scene, ao_strength=comp["ao_strength"],
                                 sharpen=comp["sharpen"], blur_px=comp["blur_px"],
                                 clamp=tuple(comp["clamp"]), distance=distance)
    with viewed, graded:
        with _pass("base", stand_in), applied(scene, spec.finish):
            bpy.ops.render.render(write_still=True)
        vs = scene.view_settings
        return {"view_transform": vs.view_transform, "look": vs.look, "exposure": vs.exposure,
                "gamma": vs.gamma, "occlusion_m": distance,
                "compositor": scene.compositing_node_group.name}


def _flat(name: str, colour) -> bpy.types.Material:
    """An emission material of the 8-bit `colour`, which the Standard view writes back as it."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (*(itemmod.srgb_to_linear(c) for c in colour), 1.0)
    emission.inputs["Strength"].default_value = 1.0
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(emission.outputs[0], output.inputs["Surface"])
    return material


def _look(material, key: str):
    value = material.get(key) if material is not None else None
    return None if value is None else str(value)


def _mask(path: Path) -> list[dict]:
    """Render the shown subject's materials as flat colours to `path`. Returns one row per
    material, in colour order: its `colour`, `material` name, `look` and `variant`."""
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    shown = [ob for ob in rig.subject_objects() if _renders(ob, layer)]
    names = sorted({slot.material.name if slot.material else "" for ob in shown
                    for slot in ob.material_slots} | ({""} if any(
                        not ob.material_slots for ob in shown) else set()))
    colours = itemmod.mask_colours(len(names))
    flats = {name: _flat(f"{rig.PREFIX}Mask{k}", colour)
             for k, (name, colour) in enumerate(zip(names, colours))}
    saved, appended = [], []
    settings = [(scene.cycles, "samples", 1), (scene.cycles, "use_denoising", False),
                (scene.cycles, "filter_width", 0.01), (scene.render, "dither_intensity", 0.0),
                (scene.render, "use_compositing", False), (scene.render, "use_sequencer", False),
                (scene.view_settings, "view_transform", "Standard"),
                (scene.view_settings, "look", "None"), (scene.view_settings, "exposure", 0.0),
                (scene.view_settings, "gamma", 1.0)]
    kept = [(owner, attr, getattr(owner, attr)) for owner, attr, _ in settings]
    lights = [(ob, ob.hide_render) for ob in scene.objects if ob.type == "LIGHT"]
    try:
        for ob in shown:
            if not ob.material_slots:
                ob.data.materials.append(flats[""])
                appended.append(ob)
                continue
            for slot in ob.material_slots:
                original = slot.material
                saved.append((slot, slot.link, original))
                slot.link = "OBJECT"   # leaves a mesh other objects share untouched
                slot.material = flats[original.name if original else ""]
        for owner, attr, value in settings:
            setattr(owner, attr, value)
        for ob, _ in lights:
            ob.hide_render = True
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
    finally:
        for owner, attr, value in kept:
            setattr(owner, attr, value)
        for ob, hidden in lights:
            ob.hide_render = hidden
        for slot, link, original in reversed(saved):
            slot.material = original
            slot.link = link
        for ob in appended:
            ob.data.materials.pop()
        for material in flats.values():
            bpy.data.materials.remove(material)
    rows = []
    for name, colour in zip(names, colours):
        material = bpy.data.materials.get(name) if name else None
        rows.append({"colour": list(colour), "material": name or None,
                     "look": _look(material, "forge_look"),
                     "variant": _look(material, "forge_variant")})
    return rows


def _occlusion(reach_m: float, normal) -> bpy.types.Material:
    """The contact ground's material: clear where nothing occludes it within `reach_m` across
    the hemisphere about `normal`, black where the subject blocks it, so its alpha is the
    occluded share."""
    material = bpy.data.materials.new(rig.PREFIX + "Contact")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    ao = tree.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = itemmod.CONTACT_SAMPLES
    ao.inside = False
    ao.only_local = False
    ao.inputs["Distance"].default_value = reach_m
    lean = tree.nodes.new("ShaderNodeCombineXYZ")   # an unlinked Normal reads the surface's
    for k in range(3):
        lean.inputs[k].default_value = normal[k]
    tree.links.new(lean.outputs[0], ao.inputs["Normal"])
    blocked = tree.nodes.new("ShaderNodeMath")
    blocked.operation = "SUBTRACT"
    blocked.inputs[0].default_value = 1.0
    tree.links.new(ao.outputs["AO"], blocked.inputs[1])
    clear = tree.nodes.new("ShaderNodeBsdfTransparent")
    black = tree.nodes.new("ShaderNodeEmission")
    black.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    mix = tree.nodes.new("ShaderNodeMixShader")
    tree.links.new(blocked.outputs[0], mix.inputs["Fac"])
    tree.links.new(clear.outputs[0], mix.inputs[1])
    tree.links.new(black.outputs[0], mix.inputs[2])
    output = tree.nodes.new("ShaderNodeOutputMaterial")
    tree.links.new(mix.outputs[0], output.inputs["Surface"])
    return material


def _contact(path: Path, points, span: float) -> dict:
    """Render the shown pose's contact pass to `path` through its camera. Returns its record."""
    from math import cos, radians, sin

    scene = bpy.context.scene
    layer = bpy.context.view_layer
    lo, hi = _box(points)
    half = 4.0 * max(hi.x - lo.x, hi.y - lo.y, span)
    centre = ((lo.x + hi.x) / 2.0, (lo.y + hi.y) / 2.0, lo.z)
    sun = bpy.data.objects.get(rig.SUN)
    if sun is None:
        raise RuntimeError("the contact pass leans toward the rig's sun, and there is none")
    toward = sun.matrix_world.to_3x3() @ mathutils.Vector((0.0, 0.0, 1.0))
    flat = mathutils.Vector((toward.x, toward.y, 0.0))
    flat = flat.normalized() if flat.length > 1e-9 else flat
    tilt = radians(itemmod.CONTACT_TILT_DEG)
    normal = mathutils.Vector((0.0, 0.0, cos(tilt))) + flat * sin(tilt)
    reach = itemmod.CONTACT_REACH * span
    mesh = bpy.data.meshes.new(rig.PREFIX + "Contact")
    mesh.from_pydata([(centre[0] + x * half, centre[1] + y * half, centre[2])
                      for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))], [], [(0, 1, 2, 3)])
    material = _occlusion(reach, normal)
    mesh.materials.append(material)
    ground = bpy.data.objects.new(rig.PREFIX + "Contact", mesh)
    scene.collection.objects.link(ground)
    shown = [ob for ob in rig.subject_objects() if _renders(ob, layer)]
    lights = [(ob, ob.hide_render) for ob in scene.objects if ob.type == "LIGHT"]
    kept = [(ob, ob.visible_camera) for ob in shown]
    samples, denoise = scene.cycles.samples, scene.cycles.use_denoising
    compositing = scene.render.use_compositing
    try:
        for ob in shown:
            ob.visible_camera = False
        for ob, _ in lights:
            ob.hide_render = True
        scene.cycles.samples = itemmod.CONTACT_SAMPLES
        scene.cycles.use_denoising = False
        scene.render.use_compositing = False
        scene.render.filepath = str(path)
        with rig.linear_view(scene):
            bpy.ops.render.render(write_still=True)
    finally:
        scene.render.use_compositing = compositing
        scene.cycles.samples, scene.cycles.use_denoising = samples, denoise
        for ob, hidden in lights:
            ob.hide_render = hidden
        for ob, visible in kept:
            ob.visible_camera = visible
        bpy.data.objects.remove(ground, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        bpy.data.materials.remove(material)
    return {"still": path.name, "reach_m": reach, "lean": list(normal),
            "tilt_deg": itemmod.CONTACT_TILT_DEG, "samples": itemmod.CONTACT_SAMPLES}


def _check(spec: itemmod.ItemSpec) -> None:
    problems = itemmod.problems(spec)
    if problems:
        raise SystemExit("[item] spec rejected:\n  " + "\n  ".join(problems))
    cameras.require_renderable(spec)


def geometry_set(module, spec: itemmod.ItemSpec, root: Path) -> list[dict]:
    """Build every pose and check it shows geometry, with no GPU spent. Raises SystemExit."""
    _check(spec)
    rows = []
    for name, pose in spec.poses():
        shown = prepare(module, spec, root, pose)
        require_no_stray_lights(bpy.context.scene.objects, rig.PREFIX)
        points = subject_points()
        if not points:
            raise SystemExit(f"[item] {spec.id} {name}: the pose shows no geometry")
        lo, hi = _box(points)
        size = hi - lo
        rows.append({"pose": name, "objects": shown, "size_m": list(size)})
        print(f"[item] {name:<11} yaw {pose.yaw_deg:>6g}  {len(shown):>3} object(s)  "
              f"box {size.x:.3f} x {size.y:.3f} x {size.z:.3f} m"
              + (f"  collection {pose.collection}" if pose.collection else ""))
    camera = _camera(spec)
    print(f"[item] {spec.id}: {len(rows)} pose(s) ok; camera {camera.name} tilt "
          f"{camera.tilt_deg:g}, sun {camera.sun.elevation_deg:g}; still {itemmod.RESOLUTION} px, "
          f"long axis {itemmod.FIT_PX} of {itemmod.FRAME_PX} px")
    return rows


def render_set(module, spec: itemmod.ItemSpec, root: Path, out: str, samples: int = 128,
               orbit: bool = True) -> Path:
    """Render every pose's still, the icon's material mask, each pose's contact pass when the
    project sets `bands.item.contact_shadow`, and the review orbit into `<out>/<id>/item/raw/`,
    with `render.json`, which records the look every still rendered through as `grade`
    (`forge.item.grade`: view, linear compositor and studio) and each pose's lamps (`studio`)
    and observed view (`view`). Returns the raw folder."""
    _check(spec)
    contact = itemmod.contact_shadow(module)
    look = itemmod.grade(module)
    raw = itemmod.output_dir(Path(out), spec) / itemmod.RAW_DIR
    raw.mkdir(parents=True, exist_ok=True)
    for stale in raw.glob("*.png"):
        stale.unlink()
    camera = _camera(spec)
    record = {"id": spec.id, "camera": {"name": camera.name, "tilt_deg": camera.tilt_deg,
                                        "sun_elevation_deg": camera.sun.elevation_deg,
                                        "sun_angle_deg": camera.sun.angle_deg},
              "samples": samples, "blender": bpy.app.version_string, "contact_shadow": contact,
              "grade": look, "linear_view": list(standard.LINEAR_VIEW), "poses": {}, "orbit": []}
    gpu_queue.expect(itemmod.render_count(spec, contact is not None, orbit), f"{spec.id} item")
    for name, pose in spec.poses():
        shown = prepare(module, spec, root, pose)
        points = subject_points()
        if not points:
            raise SystemExit(f"[item] {spec.id} {name}: the pose shows no geometry")
        row = _rig(spec, pose.yaw_deg, points, samples, itemmod.RESOLUTION, look)
        row["view"] = _still(spec, raw / f"{name}.png", look, points)
        row.update(collection=pose.collection, objects=shown, still=f"{name}.png",
                   device=bpy.context.scene.cycles.device, scene=_scene_record())
        if name == "icon":
            file = f"{name}-mask.png"
            row["mask"] = {"still": file, "materials": _mask(raw / file)}
        if contact is not None:
            row["contact"] = _contact(raw / f"{name}-contact.png", points,
                                      max(row["framing"]["projected_span"]))
        record["poses"][name] = row
        print(f"[item] {name} -> {raw / (name + '.png')}")
        if name == "icon":
            if orbit:
                for k, turn in enumerate(itemmod.ORBIT_YAWS):
                    yaw = pose.yaw_deg + turn
                    _rig(spec, yaw, points, min(samples, 64), itemmod.ORBIT_RESOLUTION, look)
                    file = f"orbit-{k}.png"
                    _still(spec, raw / file, look, points)
                    record["orbit"].append({"yaw_deg": yaw, "still": file})
                print(f"[item] orbit: {len(itemmod.ORBIT_YAWS)} yaws -> {raw}")
    (raw / itemmod.RENDER_RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return raw


def _scene_record() -> dict:
    """The shown pose's objects and materials as `forge.richness` reads them, for the library
    material check (`forge.item_review`)."""
    from . import richness

    try:
        return richness.measure(bpy.context.scene, _camera_tilt())
    except Exception as exc:  # recorded, so the review reports the check as not measured
        return {"error": f"{type(exc).__name__}: {exc}"}


def _camera_tilt() -> float:
    return cameras.ITEM.camera.tilt_deg


def digest(module, spec: itemmod.ItemSpec, root: Path) -> str:
    """Print each pose's per-object table and the one digest the clean-source gate compares."""
    from . import digest as digest_mod

    _check(spec)
    h = hashlib.sha256(itemmod.describe(spec).encode())
    for name, pose in spec.poses():
        prepare(module, spec, root, pose)
        frame = bpy.context.scene.frame_current
        layer = bpy.context.view_layer
        shown = {ob.name for ob in rig.subject_objects() if _renders(ob, layer)}
        rows = [row for row in digest_mod.object_digests(frame) if row[0] in shown]
        if not rows:
            raise SystemExit(f"[digest] FAILED: {name} shows no mesh objects")
        print(f"[digest] {name}, {len(rows)} mesh objects")
        h.update(f"@{name}\n".encode())
        for obj, obj_hash, verts, polys in rows:
            print(f"[digest]   {obj_hash[:16]}  v={verts:<7} f={polys:<7} {obj}")
            h.update(f"{obj}|{obj_hash}|{verts}|{polys}\n".encode())
    value = h.hexdigest()
    print(f"[digest] DIGEST {value}")
    return value

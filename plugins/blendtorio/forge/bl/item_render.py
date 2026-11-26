"""Render the item class (`forge.item`) in Blender: every pose's still, the review orbit, the
geometry check and the clean-source digest.

Each pose builds from its source in a clean scene, so one pose's visibility never reaches the
next. The light and the camera are the engine's: the `item` profile's tilt and sun
(`forge.cameras.ITEM`), the engine's scene defaults rather than a project's, `rig.item_fill` and
`rig.world`, all swung by the pose's yaw about the subject. The still renders through the base
pass's settings: emission off, the ground hidden, stray lights refused. The packer
(`scripts/pack_item.py`) frames and strips the stills in system Python.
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
from . import rig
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


def _rig(spec: itemmod.ItemSpec, yaw_deg: float, points, samples: int, res: int) -> dict:
    """Light and frame the shown subject at `yaw_deg`. Returns the pose's record."""
    camera = _camera(spec)
    values = standard.engine_defaults()
    lo, hi = _box(points)
    centre = (lo + hi) / 2.0
    side = max(hi.x - lo.x, hi.y - lo.y, 1e-3)
    rig.world(values=values)
    rig.sun(yaw_deg=yaw_deg, light=camera.sun, values=values)
    fill = rig.item_fill(centre, side, yaw_deg, values=values)
    rig.render_settings(None, samples=samples, res=(res, res))
    _, framing = rig.item_camera(points, yaw_deg, camera.tilt_deg, itemmod.MARGIN)
    bpy.context.view_layer.update()
    geometry = itemmod.geometry(spec, max(framing["projected_span"]), res)
    if abs(geometry.ortho_scale - framing["ortho_scale"]) > 1e-9:
        raise RuntimeError("the item camera and forge.item.geometry disagree on the frame")
    return {"yaw_deg": yaw_deg, "geometry": asdict(geometry), "framing": framing,
            "fill": {"energy": fill.data.energy, "size": fill.data.size, "side_m": side,
                     "location": list(fill.location)},
            "sun": rig.observed_sun()}


def _still(spec: itemmod.ItemSpec, path: Path) -> None:
    """Render the base pass's settings to `path`."""
    from .render import _pass

    scene = bpy.context.scene
    require_no_stray_lights(scene.objects, rig.PREFIX)
    # The pass context reads an EntitySpec only for tint passes and source compositing; a 1x1
    # stand-in with Forge lighting and no compositor gives the base pass's settings.
    stand_in = EntitySpec(id=spec.id, tiles=(1, 1))
    scene.render.filepath = str(path)
    with _pass("base", stand_in):
        bpy.ops.render.render(write_still=True)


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
    """Render every pose's still and the review orbit into `<out>/<id>/item/raw/`, with
    `render.json`. Returns the raw folder."""
    _check(spec)
    raw = itemmod.output_dir(Path(out), spec) / itemmod.RAW_DIR
    raw.mkdir(parents=True, exist_ok=True)
    for stale in raw.glob("*.png"):
        stale.unlink()
    camera = _camera(spec)
    record = {"id": spec.id, "camera": {"name": camera.name, "tilt_deg": camera.tilt_deg,
                                        "sun_elevation_deg": camera.sun.elevation_deg,
                                        "sun_angle_deg": camera.sun.angle_deg},
              "samples": samples, "blender": bpy.app.version_string, "poses": {}, "orbit": []}
    for name, pose in spec.poses():
        shown = prepare(module, spec, root, pose)
        points = subject_points()
        if not points:
            raise SystemExit(f"[item] {spec.id} {name}: the pose shows no geometry")
        row = _rig(spec, pose.yaw_deg, points, samples, itemmod.RESOLUTION)
        _still(spec, raw / f"{name}.png")
        row.update(collection=pose.collection, objects=shown, still=f"{name}.png",
                   device=bpy.context.scene.cycles.device, scene=_scene_record())
        record["poses"][name] = row
        print(f"[item] {name} -> {raw / (name + '.png')}")
        if name == "icon":
            if orbit:
                for k, turn in enumerate(itemmod.ORBIT_YAWS):
                    yaw = pose.yaw_deg + turn
                    _rig(spec, yaw, points, min(samples, 64), itemmod.ORBIT_RESOLUTION)
                    file = f"orbit-{k}.png"
                    _still(spec, raw / file)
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

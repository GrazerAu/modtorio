"""Render named inventory studies from Forge buildings. Preview only.

Run through scripts/background.py on a JSON file of family pilots before choosing
an icon. Supply the sum of all view counts to --frames. See the building icon
workflow in skills/forge/references/building-icons.md. No master or sheet is saved.
"""

from pathlib import Path
from types import SimpleNamespace
import json
import re
import sys
import traceback

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run
from forge import building_icon, cameras, scene, style
from forge.bl import item_render, mat, rig
from forge.contract import source_master


def prepare(spec):
    active = bpy.context.scene
    # The item studio rebuilds the Forge compositor. Do not restore a deleted
    # node group from the world rig when the first item view finishes.
    active.compositing_node_group = None
    active.render.use_compositing = False
    active.frame_set(**spec.source_time(0, "base"))
    for ob in active.objects:
        if ob.type == "LIGHT":
            ob.hide_render = ob.name not in {rig.SUN, rig.SOFTBOX, rig.RIM, rig.FILL}
        if ob.name == "FORGE_Ground":
            ob.hide_render = True
    bpy.context.view_layer.update()
    objects = {ob.name: ob for ob in rig.subject_objects()
               if item_render._renders(ob, bpy.context.view_layer)}
    spans = {}
    for name, ob in objects.items():
        lo, hi = item_render._box([ob.matrix_world @ Vector(p) for p in ob.bound_box])
        spans[name] = hi - lo
    return objects, spans


def material(role, finish):
    key = "icon_panel" if role == "panel" and "icon_panel" in finish else role
    colour = finish[key]
    return mat.metal("Inventory " + colour["name"], colour["linear_rgb"],
                     metallic=0.29 if role == "panel" else 0.65,
                     roughness=0.33 if role == "accent" else 0.44)


def study_one(study, dest, samples, size):
    build = study["build"]
    views = building_icon.views(study)
    tier = study.get("tier")
    packet = style.compile_packet(build, tier=tier) if tier else {}
    finish = packet.get("building_finish", {})
    roles = building_icon.finish_roles(study, finish)
    module = run.load_build(build)
    spec = module.SPEC
    first = run.resolve_views(spec.views, spec.directions)[0]
    with run._prepared_view(module, spec, first) as oriented:
        render_study(study, dest, samples, size, views, packet, roles, oriented)


def render_study(study, dest, samples, size, views, packet, roles, spec):
    finish = packet.get("building_finish", {})
    objects, spans = prepare(spec)
    selections = [building_icon.select(spans, study, view) for view in views]
    surfaces = {role: material(role, finish) for role in roles}
    source = source_master(spec.source)
    record = {"study": study, "profile_hash": packet.get("profile_hash"),
              "source_sha256": getattr(source, "expected_sha256", None),
              "finish": finish, "samples": samples, "size": size, "views": []}
    dest.mkdir(parents=True)
    for view, selected in zip(views, selections):
        for name, ob in objects.items():
            ob.hide_render = name not in selected
            role = selected.get(name)
            if role:
                if not ob.material_slots:
                    if ob.data.users > 1:
                        ob.data = ob.data.copy()
                    ob.data.materials.append(surfaces[role])
                for slot in ob.material_slots:
                    slot.link = "OBJECT"
                    slot.material = surfaces[role]
        bpy.context.view_layer.update()
        points = item_render.subject_points()
        lo, hi = item_render._box(points)
        yaw = view["yaw"]
        rig.item_studio((lo + hi) / 2, item_render._size(points), yaw, light=cameras.ITEM.camera.sun)
        rig.render_settings(None, samples=samples, res=(size, size))
        rig.set_view(bpy.context.scene, *scene.LINEAR_VIEW)
        rig.item_camera(points, yaw, view["tilt"], 0.03)
        bpy.context.view_layer.update()
        path = dest / (view["name"] + ".png")
        item_render._still(SimpleNamespace(id=spec.id), path, scene.item_look(), points)
        record["views"].append({"file": path.name, "shown": len(selected),
                                "hidden": len(objects) - len(selected)})
    (dest / "study.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def main(path, output):
    batch = json.loads(path.read_text(encoding="utf-8-sig"))
    samples, size = batch.get("samples", 16), batch.get("size", 256)
    if not 1 <= samples <= 4096 or not 64 <= size <= 2048:
        raise ValueError("invalid samples or preview size")
    studies = batch["studies"]
    if not studies:
        raise ValueError("supply at least one building study")
    seen = set()
    for study in studies:
        build = study["build"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", build) or build.lower() in seen:
            raise ValueError(f"unsafe or duplicate build name: {build!r}")
        seen.add(build.lower())
        building_icon.views(study)
        if (output / build).exists():
            raise FileExistsError(f"choose a fresh study directory: {output / build}")
    failures = []
    for study in studies:
        build = study["build"]
        print(f"[building-icons] {build}", flush=True)
        try:
            study_one(study, output / build, samples, size)
        except (ValueError, KeyError, FileNotFoundError) as exc:
            # One model can have stale camera-dependent material data. Keep
            # other studies independent and still fail the overall command.
            traceback.print_exc()
            failures.append(f"{build}: {exc}")
    if failures:
        raise RuntimeError("Incomplete building studies:\n" + "\n".join(failures))


if __name__ == "__main__":
    main(*map(Path, sys.argv[sys.argv.index("--") + 1:]))

"""Render library materials as swatches under the standard scene (BRIEF C3; plan 8.4).

Run through `scripts/swatches.py`, which measures and lays out the board in system Python. Each
swatch is one 1 by 1 tile build in a fresh scene that `forge.bl.standard.setup` makes and checks:
the standard camera, sun, fill, world and ground, at the standard render density. The subject is the same
for every material, a bevelled plinth with a step on top, so its top, two lit sides, convex edges
and one concave corner show each material's look and its geometric wear under the same light.
No wear source is placed, so source layers stay off. Emission stays on: the swatch shows the
material as built, not one render pass of it. The standard ground is hidden after the scene check:
its caught shadow would count as dark swatch pixels, and as diffuse and glossy rays never see it,
the subject's light is the same without it.

Nothing is saved; each swatch is a PNG in the output folder, with `swatches.json` recording the
Blender version, the scene check and the files.
"""

from __future__ import annotations

import json
from pathlib import Path

import bpy

from ...contract import EntitySpec
from .. import rig, standard
from . import get
from .wear import anchor_objects, wear_sources

SPEC = EntitySpec(id="material-swatch", tiles=(1, 1), model_height=1.0)
SAMPLES = 64
PLINTH = ((-0.36, -0.36, 0.0), (0.36, 0.36, 0.42))
STEP = ((-0.36, -0.36, 0.42), (0.06, 0.06, 0.66))
BEVEL = 0.025


def _box(name: str, lo, hi) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    bevel = ob.modifiers.new("Bevel", "BEVEL")
    bevel.width = BEVEL
    bevel.segments = 3
    bevel.limit_method = "ANGLE"
    for poly in mesh.polygons:
        poly.use_smooth = True
    return ob


def subject() -> list[bpy.types.Object]:
    return [_box("Swatch_Plinth", *PLINTH), _box("Swatch_Step", *STEP)]


def render(material_id: str, path: Path, samples: int = SAMPLES) -> dict:
    """Render one material's swatch to `path` in a fresh standard scene; return the scene check."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    check = standard.setup(SPEC, samples=samples)
    bpy.data.objects[rig.GROUND].hide_render = True
    parts = subject()
    material = get(material_id)
    for part in parts:
        part.data.materials.append(material)
    anchor_objects(parts)
    wear_sources()
    scene = bpy.context.scene
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    return {"id": material_id, "file": path.name, "scene_ok": check["ok"],
            "notes": check["notes"], "frame": [scene.render.resolution_x,
                                                scene.render.resolution_y]}


def render_all(material_ids, out_dir: Path, samples: int = SAMPLES) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [render(i, out_dir / f"{i}.png", samples) for i in material_ids]
    record = {"blender": bpy.app.version_string, "samples": samples, "spec": SPEC.id,
              "subject": {"plinth": PLINTH, "step": STEP, "bevel": BEVEL}, "ground": "hidden",
              "swatches": rows}
    (out_dir / "swatches.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    return record

"""Record a saved .blend's active scene camera for `forge camera new --from`.

Run by Blender in the background on the opened file:

    blender -b <file.blend> --python forge/bl/camera_read.py -- <out.json>

Writes the scene, its active camera's name, type and evaluated world rotation, and the names of
every camera object, and nothing else. `forge.cameras.tilt_from_record` judges the record in
system Python, so the rules are tested without Blender.
"""

import json
import sys

import bpy


def record() -> dict:
    scene = bpy.context.scene
    found = {"file": bpy.data.filepath, "scene": scene.name,
             "cameras": sorted(ob.name for ob in bpy.data.objects if ob.type == "CAMERA"),
             "camera": None}
    camera = scene.camera
    if camera is not None and camera.type == "CAMERA":
        evaluated = camera.evaluated_get(bpy.context.evaluated_depsgraph_get())
        rotation = evaluated.matrix_world.to_3x3().normalized()
        found["camera"] = {"name": camera.name, "type": camera.data.type,
                           "matrix_world": [list(row) for row in rotation]}
    return found


if __name__ == "__main__":
    out = sys.argv[sys.argv.index("--") + 1]
    with open(out, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(record(), handle, indent=2)
        handle.write("\n")

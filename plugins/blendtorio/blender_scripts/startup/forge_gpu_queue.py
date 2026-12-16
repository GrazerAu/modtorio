"""Queue a background Cycles GPU render that never joined Forge's GPU queue.

`forge setup` puts the folder above this one on `BLENDER_SYSTEM_SCRIPTS`, so every Blender imports
this module at start, also under `--factory-startup`. In a background Blender it registers one
persistent `render_pre` handler. When a render starts in a process with no queue handler, such as
a script that selected the GPU itself, the handler calls `forge.bl.gpu_queue.join`, which queues a
Cycles GPU render and waits for its turn. A GUI Blender registers nothing.

It imports nothing from Forge until a Cycles render starts outside the queue, and it never fails a
render: an error is printed and the render goes on without the queue.
"""

import os
import sys

import bpy

persistent = bpy.app.handlers.persistent

ENGINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TAG = "_forge_gpu_queue"  # forge.bl.gpu_queue.TAG, set on each handler it installs


@persistent
def forge_gpu_queue_join(*args):
    if any(getattr(f, TAG, None) == "render_pre" for f in bpy.app.handlers.render_pre):
        return
    scene = next((a for a in args if hasattr(a, "render") and hasattr(a, "cycles")), None)
    if scene is None or scene.render.engine != "CYCLES":
        return
    try:
        if "forge" not in sys.modules and ENGINE not in sys.path:
            sys.path.append(ENGINE)
        from forge.bl import gpu_queue

        gpu_queue.join(scene)
    except Exception as exc:
        print(f"[forge] GPU queue: could not join ({exc}); rendering without the queue", flush=True)


def register():
    if not bpy.app.background:
        return
    hooks = bpy.app.handlers.render_pre
    if not any(getattr(f, "__name__", "") == forge_gpu_queue_join.__name__ for f in hooks):
        hooks.insert(0, forge_gpu_queue_join)


def unregister():
    hooks = bpy.app.handlers.render_pre
    for f in [f for f in hooks if getattr(f, "__name__", "") == forge_gpu_queue_join.__name__]:
        hooks.remove(f)

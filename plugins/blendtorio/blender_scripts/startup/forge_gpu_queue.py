"""Queue a background Cycles GPU render that never joined Forge's GPU queue.

`forge setup` puts the folder above this one on `BLENDER_SYSTEM_SCRIPTS`, so every Blender imports
this module at start, also under `--factory-startup`. In a background Blender it registers one
persistent `render_pre` handler. When a render starts in a process with no queue handler, such as
a script that selected the GPU itself, the handler calls `forge.bl.gpu_queue.join`, which queues a
Cycles GPU render and waits for its turn, and moves a Cycles CPU render to the GPU when the
GPU is free or the job is large. A GUI Blender registers nothing.

It imports nothing from Forge until a Cycles render starts outside the queue, and it never fails a
render: an error is printed and the render goes on without the queue.

A script that renders several passes or builds calls `forge_gpu_queue.job(<frames>)` before its
first render, so the queue widget shows the whole job. One that does not is told so once.
"""

import atexit
import json
import os
import sys
import time

import bpy

persistent = bpy.app.handlers.persistent

ENGINE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TAG = "_forge_gpu_queue"  # forge.bl.gpu_queue.TAG, set on each handler it installs
_declared = False
_reminded = False
_first = None  # The start of the `expect` pass the first queued render was in, in a tuple.


def _queue():
    if "forge" not in sys.modules and ENGINE not in sys.path:
        sys.path.append(ENGINE)
    from forge.bl import gpu_queue

    return gpu_queue


def job(total):
    """Declare how many frames this whole process will render, over every pass and build. The queue
    widget then shows its frames done of that total and when it ends. A failure is printed only."""
    global _declared
    _declared = True
    if not bpy.app.background:
        return
    try:
        path = _queue().progress_dir() / f"{os.getpid()}.job"
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".jobpart")
        part.write_text(json.dumps({"total": int(total), "at": round(time.time(), 2)}),
                        encoding="utf-8")
        os.replace(part, path)
        atexit.register(path.unlink, missing_ok=True)
    except Exception as exc:
        print(f"[forge] GPU queue: could not declare the job's frames ({exc})", flush=True)


def _remind(scene):
    """Tell a script, once, that the widget cannot show its total: a queued render starts after the
    first one, outside the `gpu_queue.expect` pass the first was in."""
    global _reminded, _first
    if _declared or _reminded or scene is None or scene.render.engine != "CYCLES":
        return
    gpu_queue = _queue()
    if not gpu_queue.enabled() or not (gpu_queue._uses_gpu(scene) or gpu_queue._device == "CPU"):
        return
    script = gpu_queue.job_args()["script"] or ("--python-expr" in sys.argv and "this expression")
    if not script or script == "run.py":
        return
    now = gpu_queue._progress
    if _first is None:
        _first = (now["since"],)
        return
    if _first == (now["since"],) and now["total"] is not None and now["done"] < now["total"]:
        return
    _reminded = True
    print(f"[forge] GPU queue: the queue widget has no frame total for {script}. Before its first "
          "render, add: import forge_gpu_queue; forge_gpu_queue.job(<frames over every pass and "
          "build>)", flush=True)


@persistent
def forge_gpu_queue_join(*args):
    scene = next((a for a in args if hasattr(a, "render") and hasattr(a, "cycles")), None)
    try:
        _remind(scene)
    except Exception as exc:
        print(f"[forge] GPU queue: could not check the job's frame total ({exc})", flush=True)
    if any(getattr(f, TAG, None) == "render_pre" for f in bpy.app.handlers.render_pre):
        return
    if scene is None or scene.render.engine != "CYCLES":
        return
    try:
        _queue().join(scene)
    except Exception as exc:
        print(f"[forge] GPU queue: could not join ({exc}); rendering without the queue", flush=True)


def register():
    if not bpy.app.background:
        return
    handle = os.environ.pop("FORGE_LEASE_HANDLE", None)
    if os.name == "nt" and handle and os.environ.get("FORGE_WORKER_REQUEST"):
        try:
            os.set_handle_inheritable(int(handle), False)
        except (ValueError, OSError) as exc:
            print(f"[forge] could not restrict worker lease inheritance: {exc}", flush=True)
    hooks = bpy.app.handlers.render_pre
    if not any(getattr(f, "__name__", "") == forge_gpu_queue_join.__name__ for f in hooks):
        hooks.insert(0, forge_gpu_queue_join)


def unregister():
    hooks = bpy.app.handlers.render_pre
    for f in [f for f in hooks if getattr(f, "__name__", "") == forge_gpu_queue_join.__name__]:
        hooks.remove(f)

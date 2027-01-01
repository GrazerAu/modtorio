# Background Blender launcher

Read when: running any headless Blender script, render, bake, or check from a command line or Python controller.

## Command line

From the engine root, run:

```powershell
python scripts/background.py -b <copy.blend> -P <script.py> -- <args>
```

For a job that renders frames, put `--frames <count>` before `-b`. Count every frame the job renders across all passes, views, and builds (or `0` for a bake-only job). The launcher refuses a render without `--frames` unless the script calls `forge_gpu_queue.job(<count>)` itself.

One render runs at a time alongside up to ten builds and checks while memory lasts. Submit builds and checks as one job and renders as another so a quick build never holds the render slot. Forge reads the script to decide which lane it uses. If your script triggers a render through another file, set `FORGE_WORKER_LANE=gpu` on the command so it does not run beside another render.

## Python controllers

For a new Python controller, set `FORGE_ENGINE` to the engine root and launch Blender through `worker_admission`:

```python
import os
import sys
sys.path.insert(0, os.environ["FORGE_ENGINE"])
from forge import gates, worker_admission as workers

def shoot(blender_args):
    return workers.run([gates.blender(), "-b", *blender_args],
                       capture_output=True, text=True, errors="replace")
```

- Keep the original arguments, environment, error checks, and separate passes.
- For a custom executable, pass `executable=exe` alongside `[exe, "-b", ...]`.
- For streaming output, use `with workers.launch(command) as child:`, drain the pipes, and wait inside the `with` block.
- Acquire admission only when spawning Blender. Leave Python packers outside it.
- Never launch another Blender from inside Blender or claim a GPU ticket directly in a controller.

Before running a generated controller, validate it with:

```powershell
python scripts/background.py --check <controller.py> [<driver.py> ...]
```

Inspect computed commands, shell scripts, and indirectly called helpers yourself.

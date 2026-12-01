"""Finish-role check on a build's scene (BRIEF C3; STANDARD-construction section 5).

    blender -b --python-exit-code 1 -P scripts/finish_roles.py -- --build <build>
        [--source <candidate.blend>] [--json <out.json>]
    blender -b --python-exit-code 1 -P scripts/finish_roles.py -- --source <file.blend> [--json ...]

Opens the saved source (or `--source`) as saved, or prepares a procedural build as the render
prepares it, then judges every rendered part's name against the finish-role table the scene
declares, and its recorded `forge_finish` against the role its name matches
(`forge.bl.materials.roles.check`). Prints one `FINISH_ROLES <json>` summary line, a `fail:` line
per part that matches no role or records another, and a `FINISH_ROLES verdict` line: FAIL,
PASS, or N/A with the `FINISH_ROLES_UNDECLARED` marker when the scene declares no roles. Writes
the result to `--json`, by default `finish-roles.json` in the build's output folder, and exits 1
on FAIL.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge import entities, paths  # noqa: E402
from forge.bl import sources  # noqa: E402
from forge.sources import master as source_master  # noqa: E402
from forge.bl.materials import roles  # noqa: E402

UNDECLARED = "FINISH_ROLES_UNDECLARED"


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="finish_roles")
    ap.add_argument("--build")
    ap.add_argument("--source", help="a .blend to open in place of the declared source")
    ap.add_argument("--json", help="write the result here")
    a = ap.parse_args(tail)
    if not a.build and not a.source:
        ap.error("give --build, --source or both")

    spec = None
    if a.build:
        mod = entities.load(a.build)
        spec = mod.SPEC
    if a.source:
        source = Path(a.source).resolve()
    else:
        declared = getattr(source_master(spec.source), "path", None)
        source_root = entities.source_root(a.build)
        source = (source_root / declared).resolve() if declared else None
        if source is None:
            sources.prepare(mod, spec, source_root)
    if source is not None:
        sources.open_whole(spec.source if spec else None, source,
                           variant=sources.check_variant(spec) if spec else None)
    bpy.context.view_layer.update()

    result = roles.check()
    out = {"build": a.build, "source": str(source) if source else "procedural", **result}
    print("FINISH_ROLES", json.dumps({k: result[k] for k in ("status", "roles", "parts", "counts")}
                                     | {"unmatched": len(result["unmatched"]),
                                        "stale": len(result["stale"])}), flush=True)
    for name in result["unmatched"]:
        print(f"fail: {name}: matches no finish role", flush=True)
    for row in result["stale"]:
        print(f"fail: {row['object']}: records finish role {row['role']!r}, its name matches "
              f"{row['expected']!r}; run the build's finish step again", flush=True)
    if a.json:
        path = Path(a.json)
    elif a.build:
        path = paths.out_dir((spec or entities.load(a.build).SPEC).id) / "finish-roles.json"
    else:
        path = None
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    if result["status"] == "N/A":
        print(f"{UNDECLARED} {result['reason']}", flush=True)
    print("FINISH_ROLES verdict", result["status"], flush=True)
    return 1 if result["status"] == "FAIL" else 0


if __name__ == "__main__":
    sys.exit(main())

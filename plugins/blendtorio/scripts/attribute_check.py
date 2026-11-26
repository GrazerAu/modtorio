"""Mesh attributes read under Cycles standard attribute names, on a build's scene.

    blender -b --python-exit-code 1 -P scripts/attribute_check.py -- --build <build>
        [--source <candidate.blend>] [--json <out.json>]

Opens `--source`, else prepares the build's declared source as the richness measurement does
(`forge.bl.richness._open`), and lists each shader node on a render-visible mesh that reads, by a
Cycles standard attribute name (`forge.finish.CYCLES_STANDARD_ATTRIBUTES`), a mesh attribute its
object carries (`forge.bl.finish.reserved_attribute_reads`). Cycles renders its own attribute
there, not the mesh's. Prints one `RESERVED_ATTRIBUTES <json>` summary line and an `advisory:`
line per node, writes the rows to `--json`, by default `reserved-attributes.json` in the build's
output folder, and exits 0 whatever it finds or fails on, each failure an `advisory:` line: the
check advises and never refuses.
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


def main() -> int:
    from forge import finish as ff
    from forge import paths
    from forge.bl import finish, richness

    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="attribute_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a candidate .blend to open in place of the declared source")
    ap.add_argument("--json", help="write the rows here")
    a = ap.parse_args(tail)
    spec = richness._open(a.build, str(Path(a.source).resolve()) if a.source else None)
    meshes = [o for o in bpy.context.scene.objects
              if o.type == "MESH" and not o.hide_render and not o.name.startswith("FORGE_")]
    rows = finish.reserved_attribute_reads(meshes)
    print("RESERVED_ATTRIBUTES", json.dumps({"meshes": len(meshes), "nodes": len(rows)}),
          flush=True)
    for row in rows:
        print(f"advisory: {ff.reserved_attribute_note(row)}", flush=True)
    try:
        path = Path(a.json) if a.json else paths.out_dir(spec.id) / "reserved-attributes.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"build": a.build, "source": a.source, "rows": rows},
                                   indent=2), encoding="utf-8")
    except Exception as exc:
        print(f"advisory: reserved-attributes.json not written: {type(exc).__name__}: {exc}",
              flush=True)
    return 0


if __name__ == "__main__":
    # Every failure is an advisory and exits 0: a non-zero exit makes this ADVISORY gate BROKEN,
    # which blocks (`forge.gates`). The catch includes argparse's exit and a failed import.
    try:
        main()
    except BaseException as exc:
        print(f"advisory: reserved attribute names not measured: {type(exc).__name__}: {exc}",
              flush=True)
    sys.exit(0)

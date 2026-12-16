"""Shadow gates on a build's source: what casts, and whether the cast shadow fits its frame.

    blender -b --python-exit-code 1 -P scripts/shadow_check.py -- --build my_building
        --check source|reach [--source <candidate.blend>] [--json]

`source` refuses a stray light, a shadow catcher, a flat sheet on the ground beyond the
footprint, and a caster the author cannot see: hidden or wire-drawn in the viewport, or
invisible to the camera, yet still rendering. `reach` refuses a cast shadow whose soft edge
passes the derived shadow frame on any side, and notes a caster taller than `model_height`.
Both run on every view and, for `reach`, on every frame the shadow pass ships. A build with no shadow pass prints
NO_SHADOW_PASS and exits 0. Method and tolerances are in `forge/shadow_source.py`; the
rules are `render-projection.md § What the source casts`.

Geometry only: no render, no GPU and no rig, so this runs before the first render.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge.bl import build_views  # noqa: E402
from forge import shadow_source as measure  # noqa: E402
from forge.bl import shadow_source  # noqa: E402


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="shadow_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--check", required=True, choices=("source", "reach"))
    ap.add_argument("--source", help="a saved candidate .blend in place of the pinned source")
    ap.add_argument("--json", action="store_true", help="print each view's measurement")
    a = ap.parse_args(tail)

    mod, spec, rows = build_views.load(a.build, a.source)
    if "shadow" not in spec.passes:
        print(f"[shadow-{a.check}] {spec.id}: NO_SHADOW_PASS")
        return 0
    failures = 0
    for view in rows:
        key = build_views.label(view)
        with build_views.prepared(mod, spec, view) as view_spec:
            if a.check == "source":
                problems = shadow_source.source_problems(view_spec)
            else:
                r = shadow_source.reach(view_spec)
                if a.json:
                    print(f"[shadow-reach] {key} " + json.dumps(r))
                problems = measure.reach_problems(r)
                note = measure.height_note(r)
                if note:
                    print(f"[shadow-reach] {key}: NOTE {note}")
                if not problems and r.get("casters"):
                    c = r["clear"]
                    print(f"[shadow-reach] {key}: top {r['top']:.3f} of {r['model_height']}, "
                          f"clear L {c['left']:.2f} R {c['right']:.2f} "
                          f"B {c['bottom']:.2f} T {c['top']:.2f} tiles")
        for p in problems:
            print(f"[shadow-{a.check}] {key}: {p}")
        failures += len(problems)
    print(f"[shadow-{a.check}] SUMMARY {spec.id}: {failures} problem(s) over {len(rows)} view(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

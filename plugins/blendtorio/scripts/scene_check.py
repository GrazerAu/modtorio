"""Scene check: each declared view's scene after `rig.apply`, against the scene standard.

    forge scene check calib_tank [--source <candidate.blend>] [--defaults <project-defaults.json>]
        [--out DIR] [--report]

Internal; `forge scene check <build>` runs it in headless Blender.

Loads each view as the render stages load it, applies the rig with the effective defaults and
compares the evaluated scene with `forge.scene` (`forge.bl.standard.check`). Prints one line per
problem and a SUMMARY, writes `scene-check.json`, and exits 1 on any problem. `--contract-only`
fails only projection, output and lighting geometry; look departures remain reported. `--report`
prints all problems and exits 0 for diagnosis. A pinned override
without a stated reason is printed as a note. `--defaults` holds a project's scene defaults
(`forge.scene.PROJECT_KEYS`); the tiers are in `skills/forge/references/render-contract.md`.

No render: the check reads the scene, so it needs no GPU.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge import paths, scene as standard  # noqa: E402
from forge.bl import build_views, rig  # noqa: E402
from forge.bl import standard as bl_standard  # noqa: E402

# A build states why it pins its lighting or compositor in this module attribute.
PIN_REASON = "SCENE_PIN_REASON"


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="scene_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a saved candidate .blend in place of the pinned source")
    ap.add_argument("--defaults", help="JSON file of project scene defaults")
    ap.add_argument("--out", help="default <store>/work/<id>/scene-check")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--contract-only", action="store_true",
                      help="fail scene invariants and lighting geometry; report look departures")
    mode.add_argument("--report", action="store_true",
                    help="print problems but do not fail on them (the advisory gate)")
    a = ap.parse_args(tail)

    project = json.loads(Path(a.defaults).read_text(encoding="utf-8")) if a.defaults else None
    effective = standard.defaults(project)
    mod, spec, rows = build_views.load(a.build, a.source)
    reason = getattr(mod, PIN_REASON, None)
    out = Path(a.out) if a.out else paths.work_dir(spec.id) / "scene-check"
    results, failed = {}, 0
    for view in rows:
        key = build_views.label(view)
        with build_views.prepared(mod, spec, view) as view_spec:
            rig.apply(view_spec, samples=1, defaults=effective)
            r = bl_standard.check(view_spec, effective, reason=reason,
                                  absent_passes=tuple(getattr(view, "absent_passes", ())))
        results[key] = r
        failed += len(r["contract_problems"] if a.contract_only else r["problems"])
        for line in r["problems"]:
            print(f"[scene] {key}: {line}")
        for line in r["notes"]:
            print(f"[scene] {key}: note: {line}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "scene-check.json").write_text(json.dumps(
        {"build": a.build, "defaults": project or {}, "views": results}, indent=2) + "\n",
        encoding="utf-8")
    print(f"[scene] SUMMARY {a.build}: {len(results)} view(s), {failed} blocking problem(s) -> "
          f"{out / 'scene-check.json'}")
    return 1 if failed and not a.report else 0


if __name__ == "__main__":
    sys.exit(main())

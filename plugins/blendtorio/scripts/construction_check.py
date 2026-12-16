"""Construction and mounting checks on a build's scene (BRIEF C4, STANDARD-construction.md).

    blender -b --python-exit-code 1 -P scripts/construction_check.py -- --build <build>
        [--source <candidate.blend>] [--check construction|mounting|both] [--json <out.json>]

Opens the saved source (or `--source`) as saved, or prepares a procedural build as the render
prepares it, then resolves the build's effective construction rules (`forge.construction.effective`:
review.json `construction_exceptions`, then the project style profile's `construction_overrides`,
then the library) and judges the scene:

* `construction`: every rendered part's `forge_part` tag (`forge.bl.parts.tags`) against the rules
  for its material and form: fastener kind, fastener count and spacing, sizes, and the contacts of
  straps, bands and bolts. Source integrity blocks the check whatever the overrides say: missing
  or external dependencies, and the closed-solid topology of review.json `construction_parts`, or
  of the scene's default parts (`forge.construction.default_parts`) where the build declares none.
  Untagged parts are unsupported coverage, printed with the `UNSUPPORTED_COVERAGE` marker; the
  check then neither passes nor fails.
* `mounting`: a low solid on the ground under most of the footprint or more than one tagged unit
  (`forge_unit`) fails under the default style and passes under a declared `mounting.bedplate`
  exception (`forge.mounting.check`). A low solid under at most one unit prints a `review:` line.

Prints one `CONSTRUCTION <json>` and one `MOUNTING <json>` summary line, a `fail:` line per failure,
an `override:` line per override in force, and a `CONSTRUCTION verdict` line: FAIL, UNSUPPORTED
(nothing failed, but some coverage is unsupported) or PASS. Writes the results to
`--json`, by default `construction-<check>.json` in the build's output folder, so the two checks
can run side by side, and exits 1 on a failure. `--report-mounting` prints mounting failures
without failing on them.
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

from forge import construction, entities, mounting, paths  # noqa: E402
from forge.bl import construction as scene_construction  # noqa: E402
from forge.bl import sources  # noqa: E402
from forge.sources import master as source_master  # noqa: E402

UNSUPPORTED = "UNSUPPORTED_COVERAGE"


def integrity(build: str) -> dict:
    """The technical checks that block the construction check: never waived by an exception."""
    missing = sources.dependency_problems()
    linked = [lib.filepath for lib in sources.linked_libraries()]
    out = {"dependencies": {"status": "FAIL" if missing or linked else "PASS",
                            "missing": list(missing), "linked": linked}}
    try:
        config = json.loads(paths.review_config(build).read_text(encoding="utf-8"))
    except (OSError, ValueError, entities.UnknownBuild, paths.NoBundle):
        config = {}
    # Always measured: without review.json `construction_parts` the scene's default parts
    # (`forge.construction.default_parts`) are.
    try:
        result = scene_construction.evaluate(config.get("construction_parts"))
    except ValueError as e:
        result = {"status": "FAIL", "measurements": {"failures": [str(e)]}}
    out["construction_topology"] = {"status": result["status"],
                                    "failures": result["measurements"].get("failures", []),
                                    "defaulted": result["measurements"].get("defaulted", False)}
    return out


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="construction_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a .blend to open in place of the declared source")
    ap.add_argument("--check", choices=("construction", "mounting", "both"), default="both")
    ap.add_argument("--json", help="write the results here")
    ap.add_argument("--report-mounting", action="store_true",
                    help="print mounting failures but do not fail on them (the advisory gate)")
    a = ap.parse_args(tail)

    mod = entities.load(a.build)
    spec = mod.SPEC
    source_root = entities.source_root(a.build)
    declared = getattr(source_master(spec.source), "path", None)
    source = Path(a.source).resolve() if a.source else (
        (source_root / declared).resolve() if declared else None)
    if source is not None:
        sources.open_whole(spec.source, source, variant=sources.check_variant(spec))
    else:
        sources.prepare(mod, spec, source_root)
    bpy.context.view_layer.update()

    try:
        rules = construction.effective(a.build)
    except construction.RuleError as e:
        print(f"fail: rules: {e}", flush=True)
        print("CONSTRUCTION verdict FAIL", flush=True)
        return 1
    records, solids = scene_construction.scene()
    out = {"build": a.build, "source": str(source) if source else "procedural"}
    failed = []
    if a.check in ("construction", "both"):
        result = construction.check(records, rules, integrity(a.build))
        out["construction"] = result
        print("CONSTRUCTION", json.dumps({k: result[k] for k in ("status", "judged")}
                                         | {k: len(result[k]) for k in
                                            ("failures", "unsupported", "unjudged")}
                                         | {"blocked": sorted(result["blocked"])}), flush=True)
        for f in result["failures"]:
            print(f"fail: {f['object']}: {f['rule']} found {f['found']!r}, expected "
                  f"{f['expected']!r} ({f['origin']})", flush=True)
        for name, why in sorted(result["blocked"].items()):
            print(f"fail: blocked by {name}: {json.dumps(why, default=str)[:400]}", flush=True)
        if result["unsupported"]:
            print(f"{UNSUPPORTED} {len(result['unsupported'])} untagged or unruled part(s): "
                  + ", ".join(u["object"] for u in result["unsupported"][:12]), flush=True)
        if result["status"] == "FAIL":
            failed.append("construction")
    if a.check in ("mounting", "both"):
        result = mounting.check(solids, spec.tiles, rules)
        out["mounting"] = result
        print("MOUNTING", json.dumps({"status": result["status"], "flagged": len(result["flagged"]),
                                      "accepted": len(result["accepted"]),
                                      "review": len(result["review"]),
                                      "units": result["units"]}), flush=True)
        for f in result["failures"]:
            print(f"fail: {f['object']}: {f['rule']} ({f['origin']}): "
                  f"{', '.join(f.get('reasons', [])) or f.get('found')}", flush=True)
        for r in result["review"]:
            print(f"review: {r['object']}: {r['item']}", flush=True)
        if result["status"] == "FAIL" and not a.report_mounting:
            failed.append("mounting")
    for o in rules.report():
        print(f"override: {o['rule']} = {o['value']!r} (default {o['default']!r}, {o['origin']}): "
              f"{o['reason']}; applied to {', '.join(o['applied_to']) or 'nothing'}", flush=True)
    path = Path(a.json) if a.json else paths.out_dir(spec.id) / f"construction-{a.check}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    unsupported = out.get("construction", {}).get("status") == "UNSUPPORTED"
    print("CONSTRUCTION verdict", "FAIL " + ",".join(failed) if failed
          else "UNSUPPORTED" if unsupported else "PASS", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

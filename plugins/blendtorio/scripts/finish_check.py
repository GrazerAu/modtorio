"""Texture swim and wear hold on a build's saved source: does each moving part's finish hold on it?

    blender -b --python-exit-code 1 -P scripts/finish_check.py -- --build my_building
        [--source <candidate.blend>] [--check swim|wear|both|certify] [--stride N] [--groups A,B]
        [--parts A,B] [--json <out.json>] [--list]

`--check certify` bakes nothing. It opens the saved source as saved, not as the render prepares
it, since the rest bake's provenance records the saved file, and runs `forge.bl.finish.certify`:
each moving part is certified or refused with its reasons, one `uncertified: <part>, <reasons>;
<fix>` line each, unless a fresh owner decision in the bundle's
`finish-acceptance.json` accepts it (`forge.finish.accepted`), which prints an `accepted:` line
and the `ACCEPTED_EXPERT` marker. It writes `finish-certified.json` to the build's output folder
and exits 1 when a part is refused and not accepted. A procedural build is prepared as the render
prepares it.

Loads the build's source (or `--source`) as the render does and runs `forge.bl.finish`'s checks
over the loop the spec declares (`source_frame_range`, else frames 0 to `frames` - 1): texture
swim on every `--stride`th frame against the rest frame, by default every sixteenth of the loop,
and wear hold at every scan frame (`--wear-picked`: the two that carry the motion furthest). The
moving parts are those that read a Worn finish group, and, unless `--groups` names the groups,
those whose materials read the world directly (`forge.bl.finish.direct_reads`), with the parts
whose evaluated mesh changes while their bounds stay put; `--parts` keeps only the named ones.
Bakes queue on the GPU. Prints one
`FINISH <check> <json>` line per check and exits 1 when one fails. A source with no such moving
part prints `NO_MOVING_FINISH` and exits 0. `--list` prints the finish groups, the direct readers
and the moving parts without baking. The results go to `--json`, by default `finish-<check>.json`
in the build's output folder: every row (part, frame, mean, p99), each part's pass, frames and
channels, and the inputs' fingerprints, which an expert acceptance (`forge review
--accept-expert`) binds to.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge import entities, paths  # noqa: E402
from forge import finish as ff  # noqa: E402
from forge.bl import finish, rig, sources  # noqa: E402
from forge.sources import master as source_master  # noqa: E402


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="finish_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a candidate .blend to open in place of the declared source")
    ap.add_argument("--check", choices=("swim", "wear", "both", "certify"), default="both")
    ap.add_argument("--stride", type=int,
                    help="swim bakes every Nth frame of the loop; default a sixteenth of the loop")
    ap.add_argument("--groups", help="finish group names, comma separated; default every Worn "
                                     "group and every direct reader")
    ap.add_argument("--parts", help="swim and wear only these moving parts, comma separated")
    ap.add_argument("--json", help="write the results and every swim row here")
    ap.add_argument("--list", action="store_true", help="print groups and moving parts, bake nothing")
    ap.add_argument("--wear-picked", action="store_true",
                    help="wear hold bakes the two frames that carry the motion furthest, not every "
                         "scan frame; its evidence then cannot support an acceptance")
    a = ap.parse_args(tail)
    if a.stride is not None and a.stride < 1:
        ap.error('--stride must be positive')

    t0 = time.time()
    mod = entities.load(a.build)
    spec = mod.SPEC
    declared_path = getattr(source_master(spec.source), 'path', None)
    source_root = entities.source_root(a.build)
    source_path = Path(a.source).resolve() if a.source else (
        (source_root / declared_path).resolve() if declared_path else None)
    identity = ff.check_identity(ROOT, source_path) if source_path is not None else None
    if a.check == "certify":
        return certify(a, mod, spec, source_root, source_path, identity, t0)
    if a.source:
        sources.open_whole(spec.source, Path(a.source).resolve(), variant=sources.check_variant(spec))
    else:
        sources.prepare(mod, spec, source_root)
    rest, loop = ff.loop_of(spec)
    stride = a.stride or ff.scan_step(loop)
    names = a.groups.split(",") if a.groups else None
    direct = names is None
    groups = finish.finish_groups(names)
    scan = ff.scan_frames(rest, loop)
    parts, picked = finish.moving_parts(groups, scan, rest=rest, direct=direct, deforming=True)
    readers = finish.direct_reads(groups) if direct else {}
    moving = {o.name for o in parts}
    direct_parts = sorted(o.name for o in parts if any(s.material in readers for s in o.material_slots))
    survey = {"build": a.build, "source": str(source_path) if source_path else "procedural",
              "rest": rest, "loop": loop, "groups": [g.name for g in groups],
              "parts_in_groups": len(finish.parts_with(groups, frames=(rest, *scan))),
              "moving_parts": len(parts),
              "part_names": sorted(moving), "stride": stride,
              "wear_frames": [rest, *picked], "load_seconds": round(time.time() - t0, 1),
              "direct_moving_parts": len(direct_parts),
              "unmeasured": finish.unmeasured(parts, groups, direct)}
    print("FINISH survey", json.dumps(survey), flush=True)
    if a.list:
        used = {s.material for o in parts for s in o.material_slots}
        print("FINISH direct", json.dumps({m.name: {"reads": r, "measurable": ok,
                                                    "reach_m": None if far == float("inf") else far}
                                           for m, (r, ok, far) in sorted(readers.items(), key=lambda kv: kv[0].name)
                                           if m in used}), flush=True)
        print("FINISH direct_parts", json.dumps(direct_parts), flush=True)
        print("FINISH parts", json.dumps(sorted(moving)), flush=True)
        return 0
    if not parts:
        print("NO_MOVING_FINISH: no moving part reads a finish group or the world; nothing to check",
              flush=True)
        return 0
    prints = finish.fingerprints(parts, rest, loop)
    rig._gpu()
    results, rows, wear_rows, checks = {}, [], [], {}
    only = a.parts.split(",") if a.parts else None
    if a.check in ("swim", "both"):
        frames = ff.swim_frames(rest, loop, stride)
        results["texture_swim"] = finish.texture_swim(names, frames, scan=scan, rest=rest, parts=only,
                                                      rows_out=rows, direct=direct, deforming=True)
        checks["texture_swim"] = {"status": results["texture_swim"]["status"],
                                  "parts": ff.evidence_parts(
                                      results["texture_swim"], rows, ff.SWIM_CHANNELS,
                                      results["texture_swim"]["measurements"]["keyed_out"])}
        print("FINISH texture_swim", json.dumps(results["texture_swim"], default=str), flush=True)
    if a.check in ("wear", "both"):
        results["wear_hold"] = finish.wear_hold(names, scan, rest=rest, direct=direct,
                                                every=not a.wear_picked, deforming=True,
                                                parts=only, rows_out=wear_rows)
        if not a.wear_picked:
            checks["wear_hold"] = {"status": results["wear_hold"]["status"],
                                   "parts": ff.evidence_parts(
                                       results["wear_hold"], wear_rows, ff.WEAR_CHANNELS,
                                       results["wear_hold"]["measurements"]["keyed_out"])}
        print("FINISH wear_hold", json.dumps(results["wear_hold"], default=str), flush=True)
    identity_after = ff.check_identity(ROOT, source_path) if source_path is not None else None
    unchanged = identity == identity_after
    out = Path(a.json) if a.json else paths.out_dir(spec.id) / f"finish-{a.check}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"identity": identity, "identity_after": identity_after,
                              "blender": bpy.app.version_string, "rest": rest, "loop": loop,
                              "scan": list(scan), "fingerprints": prints, "checks": checks,
                              "survey": survey, "results": results, "swim_rows": rows,
                              "wear_rows": wear_rows}, default=str, indent=1), encoding="utf-8")
    failed = sorted(k for k, v in results.items() if v["status"] != "PASS")
    if not unchanged:
        failed.append('inputs_changed')
    print("FINISH verdict", "FAIL " + ",".join(failed) if failed else "PASS",
          f"in {round(time.time() - t0)} s", flush=True)
    return 1 if failed else 0


def certify(a, mod, spec, source_root, source_path, identity, t0) -> int:
    if source_path is not None:
        sources.open_whole(spec.source, source_path, variant=sources.check_variant(spec))
    else:
        sources.prepare(mod, spec, source_root)
    rest, loop = ff.loop_of(spec)
    names = a.groups.split(",") if a.groups else None
    result = finish.certify(names, rest=rest, loop=loop)
    result.update(build=a.build, source=str(source_path) if source_path else "procedural",
                  rest=rest, loop=loop, scan=list(ff.scan_frames(rest, loop)), identity=identity,
                  blender=bpy.app.version_string)
    result["accepted"] = accepted(a.build, result)
    out = Path(a.json) if a.json else paths.out_dir(spec.id) / "finish-certified.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, default=str, indent=1), encoding="utf-8")
    print("FINISH certify", json.dumps({k: v for k, v in result.items() if k != "details"},
                                       default=str), flush=True)
    if result["status"] == "NO_MOVING_FINISH":
        print("NO_MOVING_FINISH: no moving part reads a finish group or the world; nothing to "
              "certify", flush=True)
        return 0
    refused = {p: why for p, why in result["parts"].items() if p not in result["accepted"]}
    for part, why in sorted(result["accepted"].items()):
        print(f"accepted: {part}, {', '.join(why)}; owner decision on expert evidence", flush=True)
    for part, why in sorted(refused.items()):
        print(f"uncertified: {part}, {', '.join(why)}; pin its look to the part, join what moves "
              "with it, or bake it at rest if it bends (technique-machine-grime.md, Moving parts)",
              flush=True)
    if result["accepted"] and not refused:
        print(f"{ff.ACCEPTED_MARKER} {len(result['accepted'])} part(s)", flush=True)
    print("FINISH verdict", "FAIL" if refused else "PASS",
          f"{len(result['certified'])} of {result['subjects']} moving part(s) certified, "
          f"{len(result['accepted'])} accepted, in {round(time.time() - t0)} s; {out}", flush=True)
    return 1 if refused else 0


def accepted(build: str, result: dict) -> dict:
    """The refused parts of `result` a fresh owner decision in the bundle accepts."""
    bundle = paths.bundle_dir(build)
    record = bundle / ff.ACCEPTANCE if bundle else None
    if record is None or not record.is_file():
        return {}
    decisions = json.loads(record.read_text(encoding="utf-8")).get("decisions", {})
    held = {}
    for f in {f for d in decisions.values() for f in d.get("evidence", ())}:
        path = bundle / ff.EVIDENCE_DIR / f
        held[f] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    return ff.accepted(result, decisions, held)


if __name__ == "__main__":
    sys.exit(main())

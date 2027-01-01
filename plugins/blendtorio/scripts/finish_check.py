"""Does each moving part's finish hold still on it? Checks a build's saved source in seconds.

    blender -b --python-exit-code 1 -P scripts/finish_check.py -- --build my_building
        [--source <candidate.blend>] [--groups A,B] [--json <out.json>]

Bakes and renders nothing. It opens the saved source as saved and runs `forge.bl.finish.certify`:
each moving part is certified or refused with its reasons, one
`uncertified: <part>, <reasons>; <fix>` line each. A procedural build is prepared as the render
prepares it. A model approved before Forge 0.6 may carry a texture bake: parts on its baked
materials are allowed while the master matches the build's pin, and refused in a review, which
checks a candidate.

A part whose look must stay behind while it moves, such as flowing liquid or the wet line on a
wheel in water, is named in the build's adapter with the reason:

    FINISH_ALLOW = ((part name pattern, reason kinds, "one line of reason"), ...)

`reason kinds` is one key of `forge.finish.REASONS` or a tuple of them. A refused part passes when
its entries cover every reason (`forge.finish.exceptions`), and prints an `allowed:` line. An entry
that matches no refused part is stale and fails the check, so the list stays true.

Writes `finish-certified.json` to the build's output folder, or to `--json`, and exits 1 when a
part is refused and not allowed or an entry is stale. A source with no moving part that reads a
finish group or the world prints `NO_MOVING_FINISH` and exits 0, as does a flora build, whose
frames are separate pictures.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge import entities, gates, paths, tree_shape  # noqa: E402
from forge import finish as ff  # noqa: E402
from forge.bl import finish, sources, unbake  # noqa: E402
from forge.sources import master as source_master  # noqa: E402


OLD_BAKE = "approved with an old texture bake; pin it when the model is next edited"


def approved(candidate, source, identity) -> bool:
    """Whether the file checked is the build's own approved master, unchanged: its declared source,
    not a `candidate`, whose hash is the one the build pins."""
    pin = getattr(source_master(source), "expected_sha256", None)
    return not candidate and bool(pin and identity) and (
        pin.upper() == identity["source_sha256"].upper())


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="finish_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a candidate .blend to open in place of the declared source")
    ap.add_argument("--check", choices=("certify",), default="certify",
                    help="the only check; kept so older commands still run")
    ap.add_argument("--groups", help="finish group names, comma separated; default every Worn "
                                     "group and every direct reader")
    ap.add_argument("--json", help="write the result here, not to the build's output folder")
    a = ap.parse_args(tail)

    t0 = time.time()
    mod = entities.load(a.build)
    spec = mod.SPEC
    entries = getattr(mod, "FINISH_ALLOW", ())
    ff.exceptions(entries, {})      # a malformed entry fails before the source opens
    out = Path(a.json) if a.json else paths.out_dir(spec.id) / "finish-certified.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if gates.declared_asset_class(a.build) == tree_shape.ASSET_CLASS:
        out.write_text(json.dumps({"status": "NO_MOVING_FINISH", "build": a.build, "parts": {}}),
                       encoding="utf-8")
        print("NO_MOVING_FINISH: a flora build's frames are separate pictures, such as growth "
              "stages, not motion", flush=True)
        return 0
    declared_path = getattr(source_master(spec.source), 'path', None)
    source_root = entities.source_root(a.build)
    source_path = Path(a.source).resolve() if a.source else (
        (source_root / declared_path).resolve() if declared_path else None)
    identity = ff.check_identity(ROOT, source_path) if source_path is not None else None
    if source_path is not None:
        sources.open_whole(spec.source, source_path, variant=sources.check_variant(spec))
    else:
        sources.prepare(mod, spec, source_root)
    rest, loop = ff.loop_of(spec)
    names = a.groups.split(",") if a.groups else None
    result = finish.certify(names, rest=rest, loop=loop)
    allowed, stale = ff.exceptions(entries, result["parts"])
    if names is not None:
        stale = []                  # entries for the groups left out match nothing here
    baked = unbake.parts_on_baked_materials()
    if baked and approved(a.source, spec.source, identity):
        allowed.update({p: [OLD_BAKE] for p in result["parts"] if p in baked and p not in allowed})
        stale = []                  # its entries were matched when the bake still passed
    refused = {p: why for p, why in result["parts"].items() if p not in allowed}
    result.update(build=a.build, source=str(source_path) if source_path else "procedural",
                  rest=rest, loop=loop, scan=list(ff.scan_frames(rest, loop)), identity=identity,
                  blender=bpy.app.version_string, allowed=allowed, refused=refused,
                  stale_exceptions=[list(e) for e in stale])
    out.write_text(json.dumps(result, default=str, indent=1), encoding="utf-8")
    print("FINISH certify", json.dumps({k: v for k, v in result.items() if k != "details"},
                                       default=str), flush=True)
    for part, why in sorted(allowed.items()):
        print(f"allowed: {part}, {', '.join(result['parts'][part])}; {'; '.join(why)}", flush=True)
    for part, why in sorted(refused.items()):
        print(f"uncertified: {part}, {', '.join(why)}; {ff.fix(why)}", flush=True)
    for e in stale:
        print(f"stale: FINISH_ALLOW entry {e[0]!r} matches no refused part; delete it", flush=True)
    if result["status"] == "NO_MOVING_FINISH" and not stale:
        print("NO_MOVING_FINISH: no moving part reads a finish group or the world; nothing to "
              "certify", flush=True)
        return 0
    failed = bool(refused or stale)
    print("FINISH verdict", "FAIL" if failed else "PASS",
          f"{len(result['certified'])} of {result['subjects']} moving part(s) certified, "
          f"{len(allowed)} allowed, in {round(time.time() - t0)} s; {out}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

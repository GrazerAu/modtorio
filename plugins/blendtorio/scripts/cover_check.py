"""Checks that every pipe cover on a building moulds into it and has somewhere to go. Renders nothing.

Run it on a saved model after any change to its walls or its covers, and before a review:

    FORGE_WORKER_LANE=cpu python scripts/background.py -b <model.blend> --python-exit-code 1 \\
        -P scripts/cover_check.py -- --build <build> [--covers <covers.py | fitting>] [--only S1 W0]
        [--json <out.json>]

With no .blend opened it loads the build's own source, as the `covers` gate does. The model may
already hold its covers, each object tagged with its place (`connection` = "S1",
`connection_kind` = "fluid"). Else `--covers` names what makes them, or the review declaration's
`connections.covers`. Prints a line of figures a place and a `fail:` line a fault, and exits 1 on
any. Only the unflipped building is checked. `forge.covers` holds the measures and limits."""
import argparse
import contextlib
import json
import sys
from pathlib import Path

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forge import connections, covers, entities, paths  # noqa: E402

FIGURES = (("lands", "{} of 24 points land"), ("thin_pct", "thin wall {}%"), ("open_pct", "no wall {}%"),
           ("wall_depth", "closed for {} tile"), ("narrowest", "narrowest {}"), ("ground", "ground turn {}"),
           ("hang", "hangs {} tile"), ("short_px", "short {} px"), ("seen_px", "cover seen {} px"))


def report(found, partial) -> None:
    for key, row in found["places"].items():
        if row.get("missing"):
            figures = "no cover"
        elif row.get("excluded"):
            figures = "cover excluded from the picture"
        elif not row["starts"]:
            figures = "does not start at the pipe"
        elif row.get("by_eye"):
            figures = row.get("eye_reason", "Bent masonry mouth") + ". Judge it by eye"
        else:
            measured = [text.format(row[name]) for name, text in FIGURES if row[name] is not None]
            figures = ", ".join(["joint out of sight"] * row["hidden"] + measured)
        if row.get("unchecked"):
            figures += ", not checked: " + ", ".join(row["unchecked"])
        print(f"COVER {key} {'FAIL ' + '+'.join(row['fails']) if row['fails'] else 'pass'}: {figures}")
    for line in found["accepted"]:
        print("accepted:", line)
    for line in found["problems"]:
        print("fail:", line)
    print("COVER_CHECK", "FAIL" if found["problems"] else "PASS", "(partial)" * partial, flush=True)


@contextlib.contextmanager
def opened(build):
    """The build's own spec, with the opened .blend or its source's north-facing view in the scene."""
    if bpy.data.filepath:
        spec = entities.load(build).SPEC
        bpy.context.scene.frame_set(spec.source_frame(0, "base"))
        bpy.context.view_layer.update()
        yield spec
        return
    from forge.bl import build_views
    mod, spec, rows = build_views.load(build)
    with build_views.prepared(mod, spec, connections.body_view(rows) or rows[0]):
        yield spec


def main() -> int:
    ap = argparse.ArgumentParser(prog="cover_check")
    ap.add_argument("--build", required=True)
    ap.add_argument("--covers")
    ap.add_argument("--only", nargs="+", help="measure only these places, for a quick look; prints (partial)")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    data = paths.review_data(a.build)
    if "connections" not in data:
        try:
            configured = paths.review_config(a.build).is_file()
        except (paths.NoBundle, LookupError):
            configured = False
        if configured:
            print('fail: review.json needs "connections". Add "connections": [] when there are none.')
            return 1
    declared = data.get("connections", [])
    options = declared if isinstance(declared, dict) else {}
    mod = entities.load(a.build)
    records = [r for r in connections.from_review(mod.SPEC, declared) if r.kind == "fluid"]
    if not records:
        print(f"[covers] {a.build}: NO_FLUID_PLACES")
        return 0
    accept = options.get("cover_exceptions")
    if a.only:
        records = [r for r in records if r.key in a.only]
        accept = {k: v for k, v in (accept or {}).items() if k in a.only}
    source, root = (a.covers, None) if a.covers else (options.get("covers"), entities.source_root(mod))
    with opened(a.build) as spec:
        found = covers.check(spec, records, source, root, accept)
    report(found, bool(a.only))
    if a.json:
        a.json.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
    return 1 if found["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())

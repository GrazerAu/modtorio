"""Measure how each view of a ground building fills its footprint, north and south.

    python scripts/footprint_fill.py my_building                 # the build's output folder
    python scripts/footprint_fill.py my_building --raw <packet>/raw

`forge/footprint_fill.py` owns the measure, its limit, what it applies to and the `review.json`
declarations. For each shipping view this prints the median, min and p75 bare depth in tiles, the
gap at the south edge and any stretched plan, each with its verdict, then the record on one
`FILL_RECORD` line. It judges but does not enforce: it exits
0 whatever the verdict, so the `footprint-fill` gate is advisory under `forge run` and `forge
verify`, and `forge review`, `--form` and `--preview` read the record and turn a failing view into
a finding. An invalid declaration is recorded and judged as none. It exits 2 when it cannot read
a frame.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, footprint_fill as fill, gates, paths  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("build")
    parser.add_argument("--raw", help="the folder holding <asset id>/ (default: the output root)")
    parser.add_argument("--index", type=int, default=0, help="output frame (default 0)")
    args = parser.parse_args(argv)

    spec = entities.load(args.build).SPEC
    try:
        why = fill.applies(spec, gates.declared_asset_class(args.build.replace("-", "_")))
    except (OSError, ValueError, gates.Unresolved) as exc:
        print(f"footprint fill not measured: {exc}", file=sys.stderr)
        return 2
    if why:
        print(f"not applicable: {why}")
        print(fill.RECORD_MARKER + json.dumps({"not_applicable": why}))
        return 0
    errors, declared, config = [], {}, {}
    try:
        config = paths.review_data(args.build)
    except ValueError as exc:
        errors.append(str(exc))
    for name, read in (("north", fill.declaration),
                       ("south", lambda data: fill.declaration(data, fill.SOUTH_DECLARATION)),
                       ("stretch", fill.stretch_declaration)):
        try:
            declared[name] = read(config)
        except ValueError as exc:
            declared[name] = None
            errors.append(str(exc))
    try:
        rows = fill.measure(spec, Path(args.raw) if args.raw else paths.out_dir(), args.index)
    except (OSError, ValueError) as exc:
        print(f"footprint fill not measured: {exc}", file=sys.stderr)
        return 2
    record = fill.judge(rows, declared["north"], south=declared["south"],
                        stretch=declared["stretch"])
    if errors:
        record["declaration_error"] = "; ".join(errors)
    for text in fill.report(record):
        print(text)
    print(fill.RECORD_MARKER + json.dumps(record))
    return 0


if __name__ == "__main__":
    sys.exit(main())

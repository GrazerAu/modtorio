"""Measure a tree's crown depth and trunk width against vanilla's trees.

    python scripts/tree_shape.py my-tree                 # the build's output folder
    python scripts/tree_shape.py my-tree --raw <packet>/raw

`forge/tree_shape.py` owns the measures, their limits, what they apply to and the `review.json`
declaration. This prints each shipping view's figures with their limits, vanilla's range and the
verdict, then the record on one `TREE_RECORD` line. It judges but does not enforce: it exits 0
whatever the verdict, so the `tree-shape` gate is advisory under `forge run` and `forge verify`,
and `forge review`, `--form` and `--preview` read the record and turn a failing measure into a
finding. An invalid declaration is recorded and judged as none. It exits 2 when it cannot read a
frame.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, gates, paths, tree_shape as tree  # noqa: E402


def _bundle_builds(build: str) -> list[str]:
    """The ids of the builds that share `build`'s bundle, and so its `review.json`."""
    found = entities.find(build)
    return [found.id] if found.bundle is None else sorted(
        other.id for other in entities.index().values() if other.bundle == found.bundle)


def _record(build: str, spec, raw: Path, index: int) -> dict:
    """The build's judged record, or why the measure does not apply to it."""
    why = tree.applies(spec, gates.declared_asset_class(build.replace("-", "_")))
    if why:
        return {"not_applicable": why}
    declared = error = None
    try:
        declared = tree.declaration(paths.review_data(build), entities.find(build).id,
                                    _bundle_builds(build))
    except ValueError as exc:
        error = str(exc)
    record = tree.judge(tree.measure(spec, raw, index), declared)
    return {**record, "declaration_error": error} if error else record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("build")
    parser.add_argument("--raw", help="the folder holding <asset id>/ (default: the output root)")
    parser.add_argument("--index", type=int, default=0,
                        help="the output frame that holds every leaf (default 0)")
    args = parser.parse_args(argv)

    spec = entities.load(args.build).SPEC
    try:
        record = _record(args.build, spec, Path(args.raw) if args.raw else paths.out_dir(),
                         args.index)
    except (OSError, ValueError, gates.Unresolved) as exc:
        print(f"tree shape not measured: {exc}", file=sys.stderr)
        return 2
    print(tree.table(record))
    print(tree.RECORD_MARKER + json.dumps(record))
    return 0


if __name__ == "__main__":
    sys.exit(main())

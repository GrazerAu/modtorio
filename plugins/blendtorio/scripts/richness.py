"""Model richness of a build or a saved candidate: advisory numbers, never a verdict.

    python scripts/richness.py <build> [--source <candidate.blend>] [--frame <base.png>]
        [--out <richness.json>]

Run as `forge diag richness`. Measures the candidate (else the build's declared source) in
headless Blender, the frame given (else, when no candidate is given, frame 0 of the build's last
render at rest, the base with any mechanism over it) and, when the game's data is configured,
the vanilla peers its `review.json` names (`forge.richness`). Prints the table, with the
`plain_parts` and `local_materials` waivers that review applies, and writes `richness.json`, by
default to the build's output folder. Exits 0 when it measured and 2 when it could not.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forge import entities, paths, pipeline, richness, style  # noqa: E402


def _config(build: str) -> dict:
    """The build's `review.json`, or nothing when it has none."""
    try:
        return json.loads(paths.review_config(build).read_text(encoding="utf-8"))
    except (OSError, ValueError, LookupError, paths.NoBundle):
        return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forge diag richness", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("build")
    parser.add_argument("--source", help="a saved candidate .blend to measure in place of the "
                                         "declared source")
    parser.add_argument("--frame", help="the frame to measure the outline and detail on: the "
                                        "resting frame, base with any mechanism over it")
    parser.add_argument("--out", help="where to write richness.json")
    args = parser.parse_args(argv)
    try:
        spec = entities.load(args.build).SPEC
        source = Path(args.source).resolve() if args.source else None
        if source is not None and not source.is_file():
            raise FileNotFoundError(f"no saved source at {source}")
        frame = Path(args.frame) if args.frame else None
        if frame is None and source is None:
            found = pipeline.verify_inputs(args.build, spec)[1]
            frame = Path(found) if found else None
        projection = getattr(spec, "projection", None)
        ppt = getattr(projection, "ppt", None) or getattr(spec, "ppt", richness.PX_PER_TILE)
        config = _config(args.build)
        record = richness.measure(args.build, source, frame, ppt, config.get("vanilla_peers", []))
        richness.apply_waivers(record["plain_parts"]["objects"], config.get("plain_parts", {}))
        richness.library_findings(record, *style.library_requirement(args.build),
                                  config.get("local_materials", {}))
    except Exception as exc:  # a measurement that did not happen is not a clean result
        print(f"richness: not measured: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else paths.out_dir(spec.id) / richness.NAME
    richness.write(record, out)
    print(richness.table(record))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

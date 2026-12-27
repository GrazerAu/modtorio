"""Print every pass a queued `run.py` render job will make, as JSON, for the queue widget.

The widget (`scripts/queue_widget.ps1`) runs it once per job with the arguments after the `--` of
the job's Blender command line, so it can show the job's frame out of all its frames: the queue's
own progress file counts one pass of one facing at a time. It mirrors the pass loop of
`forge.bl.render.render` from outside the engine modules, because the render fingerprint hashes
those and an edit there re-renders every build. It reads the build's spec and writes nothing.

    python scripts/queue_plan.py --build <id> --stage render --out <folder>

`stages` lists the passes in render order, each with the label its progress file carries, its frame
count and the marker file the render leaves when that facing has nothing to draw in the pass.
`stages` is null for a job with no such list: another stage, or a build it cannot load. Retire it
if `gpu_queue` ever publishes a whole job's frames.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.contract import rendered_passes  # noqa: E402
from forge.lights import RECEIVED  # noqa: E402
from forge.views import output_names, resolve  # noqa: E402

STAGES = ("render", "review-render")


def _numbers(text: str) -> set[int]:
    return {int(n) for n in text.split(",") if n.strip()}


def stages(spec, out: Path, frames: set[int] | None = None, facings=()) -> list[dict]:
    """The passes of `spec` in render order. `frames` are the output frames a review renders,
    folded onto each pass's own length; None renders every frame. `facings` limits a preview to
    those views. A view that repeats another's picture is copied, not rendered, so it has no
    rows."""
    directional = bool(output_names(spec.views, spec.directions))
    views = [v for v in resolve(spec.views, spec.directions)
             if not facings or (v.factorio_key or v.name) in facings]
    rows = []
    for view, name in rendered_passes(spec, views):
        if name == RECEIVED and frames is not None:
            continue
        facing = view.factorio_key or view.name
        folder = out / spec.id / facing if directional else out / spec.id
        count = spec.frames_for(name)
        # The received pass is rendered only where the mechanism is.
        marker = folder / ("mechanism" if name == RECEIVED else name) / ".absent"
        rows.append({"label": f"{facing} {name}" if directional else name,
                     "frames": count if frames is None else len({f % count for f in frames}),
                     "absent": str(marker)})
    return rows


def plan(argv: list[str]) -> list[dict] | None:
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    p.add_argument("--build")
    p.add_argument("--stage", default="render")
    p.add_argument("--out")
    p.add_argument("--review-frames", default="0")
    p.add_argument("--loop-frames", default="")
    p.add_argument("--preview-facings", default="")
    p.add_argument("--sweep")
    a, _ = p.parse_known_args(argv)
    if not a.build or a.sweep or a.stage not in STAGES:
        return None
    spec = getattr(entities.load(a.build), "SPEC", None)
    if spec is None:
        return None
    # Blender runs with the engine folder as its working directory.
    out = ROOT / a.out if a.out else paths.out_dir()
    frames = (_numbers(a.review_frames) | _numbers(a.loop_frames)
              if a.stage == "review-render" else None)
    return stages(spec, out, frames, [f for f in a.preview_facings.split(",") if f])


def main() -> None:
    if sys.argv[1:] in (["-h"], ["--help"]):
        print(__doc__)
        return
    try:
        found = plan(sys.argv[1:])
    except (Exception, SystemExit) as exc:  # The widget then shows the pass's own count.
        print(f"no plan: {exc}", file=sys.stderr)
        found = None
    # A build module may print while it loads, so the plan is the last line.
    print(json.dumps({"stages": found}))


if __name__ == "__main__":
    main()

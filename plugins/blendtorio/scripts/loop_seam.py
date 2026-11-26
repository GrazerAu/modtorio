"""Loop seam: render each animated pass's frame 0 and the frame after its last, and compare.

    blender -b --python-exit-code 1 -P scripts/loop_seam.py -- --build my_building
        [--source <candidate.blend>] [--passes base,glow] [--samples 128] [--out DIR]

Prints one line per view and pass and a SUMMARY, and exits 1 when any pass shows more than
`forge.loop_seam.LIMIT` pixels changed by more than `forge.split.STRONG` levels. A build with no
pass longer than one frame prints STATIC and exits 0. Renders go to
`<store>/work/<id>/loop-seam/<view>/` with an eight-times difference image per pass.

The integrity tool's KD-tree closure compares positions only; this compares what renders.
Samples default to the production render's 128 because the floor depends on them. At 32 the
contact chamber's closed base pass shows 1 pixel over 12 levels and 5 over 6, against 0 and 1
at 128. The chamber's four passes take 54 s.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge import loop_seam, paths  # noqa: E402
from forge.bl import build_views, rig  # noqa: E402
from forge.bl import loop_seam as bl_seam  # noqa: E402


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="loop_seam")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a saved candidate .blend in place of the pinned source")
    ap.add_argument("--passes", help="comma-separated; default every animated pass")
    ap.add_argument("--samples", type=int, default=128, help="the production render's samples")
    ap.add_argument("--out", help="default <store>/work/<id>/loop-seam")
    a = ap.parse_args(tail)

    mod, spec, rows = build_views.load(a.build, a.source)
    out = Path(a.out) if a.out else paths.work_dir(spec.id) / "loop-seam"
    wanted = set(a.passes.split(",")) if a.passes else None
    started, results, checked = time.time(), {}, 0
    for view in rows:
        key = build_views.label(view)
        with build_views.prepared(mod, spec, view) as view_spec:
            names = [n for n in bl_seam.animated_passes(view_spec, view)
                     if wanted is None or n in wanted]
            if not names:
                continue
            rig.apply(view_spec, samples=a.samples)
            for name in names:
                stats = bl_seam.measure(view_spec, name, out / key)
                results[f"{key}/{name}"] = stats
                checked += 1
                print(f"[loop-seam] {key} {name} frames {stats['frames'][0]}->{stats['frames'][1]} "
                      f"over {loop_seam.STRONG} levels {stats['pixels_over']} px (limit {loop_seam.LIMIT}), "
                      f"max {stats['max']}, p99.9 {stats['p999_drawn']}, box {stats['box']}, "
                      f"{stats['seconds']} s {stats['verdict']}", flush=True)
    if not checked:
        print(f"[loop-seam] STATIC: {spec.id} has no animated pass to check")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    (out / "loop-seam.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    failed = sorted(k for k, v in results.items() if v["verdict"] != "PASS")
    print(f"[loop-seam] SUMMARY {spec.id}: {checked} pass(es), {len(failed)} failed "
          f"{failed or ''} in {time.time() - started:.0f} s -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    if code:
        sys.exit(code)

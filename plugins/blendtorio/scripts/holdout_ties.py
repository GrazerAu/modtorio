"""Holdout ties: drawn faces that lie in a held-out solid's faces, in every holdout pass.

    blender -b --python-exit-code 1 -P scripts/holdout_ties.py -- --build my_building
        [--source <candidate.blend>] [--passes tint,smoke] [--survey 0.005] [--out DIR]

Each pass is entered through its production context, so who is drawn and who is held out
is what the renderer sees, at every frame the pass ships. Prints one line per tied pair
(drawn and held-out object, frames, tied samples, tied area of each side in cm squared, a
world point on the drawn side) and a SUMMARY, and exits 1 on any tie. A build whose passes
hold nothing out prints NO_HOLDOUT_PASS and exits 0. Method and tolerances are in
`forge/holdout_ties.py`.

`--survey R` also histograms, per pass, every near-parallel separation under R tiles
between drawn and held-out faces, the evidence that no deliberate offset sits near the
tolerance. Writes `holdout-ties.json` under `<store>/work/<id>/holdout-ties/`.

Geometry only: no render, no GPU and no rig, so a candidate saved under an older sun
still checks.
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

import numpy as np  # noqa: E402

from forge import holdout_ties as ties, paths  # noqa: E402
from forge.bl import build_views, render  # noqa: E402
from forge.bl import holdout_ties as bl_ties  # noqa: E402

BINS = (0.0, 1e-6, 1e-5, 2e-5, 5e-5, 1e-4, 2e-4, 5e-4, 1e-3, 2e-3, 5e-3, 1e-2)


def _histogram(gaps: list[float], top: float) -> dict:
    edges = [b for b in BINS if b < top] + [top]
    counts, _ = np.histogram(gaps, bins=edges)
    return {f"{lo:g}-{hi:g}": int(n) for lo, hi, n in zip(edges, edges[1:], counts)}


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="holdout_ties")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a saved candidate .blend in place of the pinned source")
    ap.add_argument("--passes", help="comma-separated; default every pass that holds out")
    ap.add_argument("--survey", type=float, default=0.0, help="survey radius in tiles")
    ap.add_argument("--out", help="default <store>/work/<id>/holdout-ties")
    a = ap.parse_args(tail)

    mod, spec, rows = build_views.load(a.build, a.source)
    out = Path(a.out) if a.out else paths.work_dir(spec.id) / "holdout-ties"
    wanted = set(a.passes.split(",")) if a.passes else None
    started, results = time.time(), {}
    for view in rows:
        key = build_views.label(view)
        with build_views.prepared(mod, spec, view) as view_spec:
            names = [n for n in view_spec.passes
                     if n != "shadow" and n not in view.absent_passes
                     and render._pass_has_subject(n) and (wanted is None or n in wanted)]
            if not names:
                continue
            for name in names:
                r = bl_ties.check_pass(view_spec, name, survey=a.survey)
                if not r["holdout_pass"]:
                    continue
                gaps = r.pop("gaps")
                if a.survey:
                    r["survey"] = _histogram(gaps, a.survey)
                    r["closest"] = float(min(gaps)) if gaps else None
                results[f"{key}/{name}"] = r
                print(f"[holdout-ties] {key} {name}: {r['frames']} frame(s), up to "
                      f"{r['drawn_max']} drawn and {r['held_max']} held out, "
                      f"{r['pairs_measured']} pair poses measured, {len(r['ties'])} tied pair(s), "
                      f"{r['seconds']} s {r['verdict']}", flush=True)
                for t in r["ties"]:
                    frames = t["frames"]
                    shown = ",".join(map(str, frames[:8])) + ("..." if len(frames) > 8 else "")
                    print(f"[holdout-ties]   {t['drawn']} <-> {t['held']}: frames {shown} "
                          f"({len(frames)}), {t['samples']} samples, drawn {t['drawn_cm2']} cm2, "
                          f"held {t['held_cm2']} cm2, at {t['at']}", flush=True)
                if a.survey:
                    print(f"[holdout-ties]   survey, closest {r['closest']}: {r['survey']}", flush=True)
    if not results:
        print(f"[holdout-ties] NO_HOLDOUT_PASS: {spec.id} holds nothing out in any pass")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    (out / "holdout-ties.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    failed = sorted(k for k, v in results.items() if v["verdict"] != "PASS")
    print(f"[holdout-ties] SUMMARY {spec.id}: {len(results)} pass(es), {len(failed)} failed "
          f"{failed or ''}, distance {ties.DISTANCE:g} tile, angle {ties.ANGLE_DEG:g} deg, "
          f"in {time.time() - started:.0f} s -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    if code:
        sys.exit(code)

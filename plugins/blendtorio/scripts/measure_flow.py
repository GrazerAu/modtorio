"""Measure which way rendered water actually flows, and how fast.

    python scripts/measure_flow.py my_belt                 # all measurable rows
    python scripts/measure_flow.py my_belt east starting_north
    python scripts/measure_flow.py --selftest                   # prove the sign convention

This script exists because the question "is the inlet reversed?" was answered
five different ways in one session, four of them noisy. Correlation on raw
strips locks onto geometry-pinned water (a meniscus against a dam is
legitimately static) and reads a moving row as 0.00 px/frame; a mixed mask
splits the difference and reads +1.96 against a true +4.0
(`references/class-belts-structures.md § The two constraints buildings never have`). The method
that settled it, checked in here so it is never re-derived inline:

1. **Diff-image mask.** Mean |frame_{k+1} - frame_k| over the whole cycle picks
   out the pixels that actually move. Static geometry, menisci and dam walls
   fall out of the mask by construction instead of by hand-tuned exclusion.
2. **Subtract each pixel's temporal mean before correlating.** The water is
   semi-transparent, so even a moving pixel's value is mostly the static bed
   under it; correlating raw luminance locks onto the bed and reads a healthy
   row as 0.00 px/frame. The residual after removing the per-pixel mean over
   the cycle is the travelling component alone.
3. **Correlate the residual along flow, inside the mask only**, with sub-pixel
   parabolic peak fit -- and calibrate the correlation's own sign on a
   synthetic `np.roll` first, because getting *that* backwards inverts the
   conclusion.

Sign convention: **positive = downstream** for the row's own flow direction
(`starting_D` flows opposite D -- the inlet of a south-flowing line is
`starting_north`). So every row of a correct sheet reads positive, and the
PASS/FAIL column is the cheapest discriminating check to run before briefing
any fix agent on a "reversed flow" report.

Curves are skipped: their flow axis turns through the cell and a single-axis
correlation is meaningless there. Judge a curve on the run
(`scripts/belt_run.py`), where its handoff to the straights is what matters.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge import belt as beltmod  # noqa: E402

# Screen axes: image x grows east, image y grows down-screen = south.
# (axis, downstream sign along that axis) per flow direction.
_FLOW = {
    "east": (1, +1), "west": (1, -1), "south": (0, +1), "north": (0, -1),
}


def _flow_axis(direction: str) -> tuple[int, int] | None:
    """(numpy axis, downstream sign) for rows with a single flow axis."""
    if direction in _FLOW:
        return _FLOW[direction]
    kind, _, d = direction.partition("_")
    if kind == "starting":          # starting_D flows opposite D
        axis, sign = _FLOW[d]
        return axis, -sign
    if kind == "ending":
        return _FLOW[d]
    return None                     # a curve


def _lum(img: Image.Image) -> np.ndarray:
    a = np.asarray(img.convert("RGBA"), dtype=np.float64)
    return (a[..., :3].mean(axis=2)) * (a[..., 3] / 255.0)


def _shift(prev: np.ndarray, cur: np.ndarray, mask: np.ndarray, axis: int) -> float:
    """Sub-pixel shift of `cur` relative to `prev` along `axis`, masked.

    Positive means the pattern moved toward +axis. Both profiles are collapsed
    across the other axis weighted by the moving mask, mean-removed, and
    correlated circularly; the peak gets a parabolic fit.
    """
    w = mask.sum(axis=1 - axis)
    w = np.where(w > 0, w, 1.0)
    p = (prev * mask).sum(axis=1 - axis) / w
    c = (cur * mask).sum(axis=1 - axis) / w
    p -= p.mean(); c -= c.mean()
    corr = np.fft.irfft(np.fft.rfft(c) * np.conj(np.fft.rfft(p)), n=len(p))
    k = int(np.argmax(corr))
    y0, y1, y2 = corr[k - 1], corr[k], corr[(k + 1) % len(corr)]
    denom = (y0 - 2 * y1 + y2)
    frac = 0.5 * (y0 - y2) / denom if denom != 0 else 0.0
    shift = k + frac
    if shift > len(p) / 2:
        shift -= len(p)
    return float(shift)


def _selftest() -> int:
    """A synthetic pattern rolled +2 px/frame must measure +2.00."""
    rng = np.random.default_rng(7)
    base = rng.random((64, 64))
    frames = [np.roll(base, 2 * k, axis=1) for k in range(8)]
    mask = np.ones_like(base, dtype=bool)
    shifts = [_shift(frames[k], frames[k + 1], mask, axis=1) for k in range(7)]
    got = float(np.mean(shifts))
    ok = abs(got - 2.0) < 0.05
    print(f"[measure_flow] selftest: np.roll(+2, axis=1) measured {got:+.3f} "
          f"px/frame -- {'OK' if ok else 'SIGN CONVENTION BROKEN'}")
    return 0 if ok else 1


def measure(build: str, directions: list[str], out: Path) -> int:
    import importlib
    spec = entities.load(build).SPEC
    failed = False
    print(f"{'row':<16} {'px/frame':>9} {'moving%':>8}  verdict")
    for direction in directions:
        flow = _flow_axis(direction)
        if flow is None:
            print(f"{direction:<16} {'--':>9} {'--':>8}  skipped (curve: judge on belt_run)")
            continue
        axis, sign = flow
        frame_dir = out / spec.id / "belt" / direction / "base"
        paths = sorted(frame_dir.glob("[0-9]*.png"))
        if len(paths) < 2:
            print(f"{direction:<16} {'--':>9} {'--':>8}  no frames under {frame_dir}")
            failed = True
            continue
        frames = [_lum(Image.open(p)) for p in paths]
        # The diff-image mask: pixels that move over the cycle. The 10% floor
        # of the peak diff keeps antialiased fringes out without a hand tune.
        diff = np.mean([np.abs(b - a) for a, b in zip(frames, frames[1:])], axis=0)
        mask = diff > 0.1 * diff.max()
        moving = mask.mean() * 100
        # Residuals: the static bed under semi-transparent water dominates raw
        # luminance, so remove each pixel's mean over the cycle first.
        mean = np.mean(frames, axis=0)
        resid = [f - mean for f in frames]
        shifts = [_shift(a, b, mask, axis) for a, b in zip(resid, resid[1:])]
        px = float(np.median(shifts)) * sign
        verdict = "OK downstream" if px > 0.25 else (
            "REVERSED" if px < -0.25 else "STATIC -- check the mask before believing this")
        if px <= 0.25:
            failed = True
        print(f"{direction:<16} {px:>+9.2f} {moving:>7.1f}%  {verdict}")
    return 1 if failed else 0


def main() -> int:
    p = argparse.ArgumentParser(prog="measure_flow", description=__doc__)
    p.add_argument("build", nargs="?")
    p.add_argument("directions", nargs="*",
                   help="row names; default is every non-curve row")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    if a.selftest:
        return _selftest()
    if not a.build:
        p.error("build required (or --selftest)")
    if _selftest():          # the sign calibration always runs first
        return 1
    dirs = list(a.directions) or [d for d in beltmod.BELT_DIRECTIONS
                                  if _flow_axis(d) is not None]
    return measure(a.build, dirs, Path(a.out))


if __name__ == "__main__":
    raise SystemExit(main())

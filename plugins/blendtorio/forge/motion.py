"""What each moving part of a loop does, from its points on screen: how far it goes per picture, how
often its shape repeats, and which change would let it repeat sooner.

Pure numpy, so system Python can test it; `scripts/motion.py` reads the model in Blender. It works
from positions only. Wear, stains and loose items can still differ between two repeats, so a repeat
found here is a reason to try a shorter cycle and never proof that the pictures match.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import gcd

import numpy as np

REPEAT_PX = 0.4
"""Two poses match when the typical picture's worst point lies within this many pixels."""
SLOW_PX = 0.75
"""A part whose fastest point moves under this per picture can hold each picture twice: the step
then stays under 1.5 px at the drawn density, under a screen pixel at zoom 1."""
SHAKE_PX = 1.5
"""A part at rest for most of the loop that never moves further than this per picture only shakes."""
RETIME = 0.25
"""How far from its present speed a part may be suggested to run."""


@dataclass(frozen=True)
class Part:
    """One moving part over the loop. `points` is (frames, points, 2) in pixels, NaN where hidden.
    `turns` is the turns a loop about one axis at an even rate, else 0. `symmetry` is how many
    times its shape repeats in one turn."""

    name: str
    points: np.ndarray
    turns: float = 0.0
    symmetry: int = 1
    odd: str = ""
    """The member that breaks the others' symmetry, when one does."""


def steps(points: np.ndarray) -> np.ndarray:
    """Pixels the fastest point moves from each picture to the next, the last to the first."""
    moved = np.linalg.norm(np.roll(points, -1, axis=0) - points, axis=2)
    return np.where(np.isfinite(moved), moved, 0).max(axis=1)


def path_repeats(points: np.ndarray) -> int:
    """How many times the part retraces its own motion in one loop, 1 when it does not.

    The median over the loop's pictures decides, so a chain that jumps back one pitch still counts;
    a part that rests for most of the loop is held to its worst picture. A part that comes and goes
    is compared at whole pictures only."""
    frames = len(points)
    shown = np.isfinite(points)
    judge = np.median if np.median(steps(points)) > 0.05 else np.max
    for count in range(frames // 2, 1, -1):
        if shown.all():
            when = np.arange(frames) + frames / count
            low = np.floor(when).astype(int)
            part = (when - low)[:, None, None]
            later = points[low % frames] * (1 - part) + points[(low + 1) % frames] * part
            if judge(np.linalg.norm(later - points, axis=2).max(axis=1)) <= REPEAT_PX:
                return count
        elif frames % count == 0:
            later = np.roll(points, -(frames // count), axis=0)
            if np.array_equal(shown, np.isfinite(later)) and \
                    np.nanmax(np.abs(points - later)) <= REPEAT_PX:
                return count
    return 1


def cycle(frames: int, repeats: int) -> int:
    """Pictures before a shape that repeats `repeats` times a loop lands on a whole picture."""
    return frames // gcd(frames, repeats)


def retimed(frames: int, repeats: int) -> tuple[int, int] | None:
    """The nearest repeat count within `RETIME` whose cycle is at most half the present one, as
    `(repeats, cycle)`, or None."""
    now = cycle(frames, repeats)
    near = [(abs(other - repeats), cycle(frames, other), other)
            for other in range(1, 2 * repeats)
            if abs(other - repeats) <= RETIME * repeats and cycle(frames, other) * 2 <= now]
    if not near:
        return None
    _, length, other = min(near)
    return other, length


def read(part: Part) -> dict:
    """One part's row: its box, speed, repeats, cycle and advice."""
    frames = len(part.points)
    step = steps(part.points)
    fixed = np.isfinite(part.points).all(axis=(0, 2))
    loose = fixed.any() and not fixed.all()
    repeats = path_repeats(part.points[:, fixed] if loose else part.points)
    teeth = abs(part.turns) * part.symmetry
    if abs(teeth - round(teeth)) < 0.05:
        repeats = max(repeats, round(teeth))
    length = cycle(frames, repeats)
    pitch = teeth / frames
    advice = []
    if part.symmetry > 1 and pitch >= 0.5:
        advice.append(f"moves {pitch:.2f} of its repeat per picture: if that is a tooth, bolt or spoke "
                      "you can see, it seems to stand still or run backward, so slow it down or give "
                      "it fewer")
    if length < frames:
        advice.append(f"repeats every {length} pictures by shape")
    if length > frames // 4 and repeats > 1 and (new := retimed(frames, repeats)):
        advice.append(f"repeats {repeats} times a loop; {new[0]} times would repeat every "
                      f"{new[1]} pictures, at {new[0] / repeats:.0%} of its present speed")
    if loose and repeats > 1:
        advice.append("carries items that come and go; they must repeat as often as it does")
    if part.odd and length > frames // 2:
        advice.append(f"only {part.odd} stops it repeating sooner")
    if 0 < step.max() <= SLOW_PX:
        advice.append(f"moves at most {step.max():.2f} px per picture: half the pictures would do")
    low, high = np.nanmin(part.points, axis=(0, 1)), np.nanmax(part.points, axis=(0, 1))
    return {"name": part.name, "box": [float(v) for v in (*low, *high)],
            "typical_px": float(np.median(step)), "fastest_px": float(step.max()),
            "turns": float(part.turns), "symmetry": part.symmetry, "repeats": repeats,
            "cycle": length, "shakes": bool(np.median(step) == 0 and step.max() <= SHAKE_PX),
            "advice": advice}


def _shared(a, b) -> float:
    """The overlap of two boxes as a share of the smaller."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    return w * h / max(min((r[2] - r[0]) * (r[3] - r[1]) for r in (a, b)), 1e-6)


def clusters(rows: list[dict], overlap: float = 0.5) -> list[dict]:
    """Rows joined into groups while one box lies at least `overlap` inside another, largest
    first. A part that only shakes joins none."""
    groups = [{"names": [r["name"]], "box": list(r["box"])} for r in rows if not r["shakes"]]
    while True:
        pair = next(((i, j) for i in range(len(groups)) for j in range(i + 1, len(groups))
                     if _shared(groups[i]["box"], groups[j]["box"]) >= overlap), None)
        if pair is None:
            break
        a, b = groups[pair[0]], groups.pop(pair[1])
        a["names"] += b["names"]
        a["box"] = [*np.minimum(a["box"][:2], b["box"][:2]).tolist(),
                    *np.maximum(a["box"][2:], b["box"][2:]).tolist()]
    return sorted(groups, key=lambda g: -(g["box"][2] - g["box"][0]) * (g["box"][3] - g["box"][1]))

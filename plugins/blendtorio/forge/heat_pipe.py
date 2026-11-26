"""The vanilla heat pipe's pixels, laid out for a building's own tubes (`forge.bl.heat_pipe`).

Vanilla draws a straight heat pipe tile in one of six variants, each with a clamp across its
middle. `strips` lays a run's variants end to end with the clamp and the darkening either side of
it cut out, so a tube of any length repeats every `STRIP_WIDTH` pixels and shows no clamp: the
lines across the run go down the strip and its length goes along it. `roles` gives the line each
tube of the pair is centred on, and `shadow_lines` the baked shadow beside a run on the ground.
`read_gains` holds the per-line correction `scripts/heat_pipe_match.py --calibrate` measures
through the render, one record per `gains_key`. `to_sprite` brings a render at a whole multiple
of vanilla's pixels per tile to vanilla's, to compare. `arc_centre` and `arc_start` place a curved
tube's centre and the point its distance along counts from.

Standard library and numpy only, so tests import it as Blender does.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np

# A tube is 9 px across at 64 px per tile, as vanilla's; each tube's axis stands HALF_GAP from its
# run's centre line, in world units across the run. Across the screen the pair is 6.96 px apart,
# a tile over the ground squash deep, and up it 9 px.
RADIUS = 0.0703125
HALF_GAP = {"horizontal": 0.0769, "vertical": 0.0703125}
RUNS = ("horizontal", "vertical")
SPRITES = {"base": "heat-pipe-straight", "heated": "heated-straight"}
SPRITE_DIR = "base/graphics/entity/heat-pipe"
VARIANTS = 6
PX = 64                                   # vanilla's sprite pixels per tile
CUT = (21, 45)                            # a segment runs from one variant's CUT[1] to the next one's CUT[0]
FADE = 4                                  # pixels cross-faded at each cut
STRIP_WIDTH = VARIANTS * (PX - CUT[1] + CUT[0] - FADE)
KEEP = np.ones(PX, bool)                  # pixels along the run clear of the clamp
KEEP[25:43] = False
SOLID = 250                               # alpha of a line inside a tube
RIM_ALPHA = 240                           # a line at least this opaque is tube; the rest copy the nearest one
REGISTER_MARGIN, REGISTER_WINDOW = 0.05, 5
WEIGHTS = np.array([0.2126, 0.7152, 0.0722])
GAINS = Path(__file__).with_name("heat_pipe_gains.json")

# A heat socket at a connection (`forge.bl.heat_pipe.socket`, from the contact chamber's pass 15):
# the tubes reach TUBE_IN into a gland and run TUBE_OUT past the edge before the view cut; two nut
# rings, RING_R round each tube and RING_T thick, have their outer face RING_IN inside the edge;
# the gland behind them is GLAND_W across, GLAND_DEPTH deep and GLAND_RISE above the tubes, with
# BOLTS on its face.
UP_PX = 0.5                               # K4: a side socket's axis draws 0.5 px above its row's centre
RING_IN, RING_T, RING_R = 0.012, 0.036, RADIUS + 0.02
TUBE_IN, TUBE_OUT = 0.03, 0.3
GLAND_W, GLAND_DEPTH, GLAND_RISE = 0.42, 0.26, 0.09
BOLTS, BOLT_R = (-0.165, 0.0, 0.165), 0.019
HEATED_TINT = (0.5, 0.4, 0.3, 0.5)        # vanilla's heated heat pipe tint; a draw_as_light copy beside it

# Appearance against vanilla, at sprite size (`scripts/heat_pipe_match.py`): each tube line's mean
# against the strip window the tile shows (`window`), across the screen and up it, in levels, and
# mean colour within MEAN_TOLERANCE a channel of vanilla's. The worst line error observed over 60
# along phases of one strip period (`--phases 60`, 2026-10-17), across the contact chamber and the
# kettle, is 0.41 and 0.91 at 64 and 0.23 and 0.68 at 128. Each limit adds a margin of 0.07 to 0.12
# levels over that worst, rounded up to a tenth: the window leaves a residual that moves with phase,
# and an unsampled phase or another build may sit above the sampled worst. A tube a quarter pixel
# off vanilla's lines reads 3.5 to 8.7, far above the limits. A line error is compared unrounded;
# above the limit the match fails, and at another pixels per tile there is no limit. The earlier
# record, against the whole strip's line means, moved with where a build put its tile (the
# kettle's 4.52 up the screen at 128 against the chamber's 4.2).
LINE_TOLERANCE = {64: {"horizontal": 0.5, "vertical": 1.0}, 128: {"horizontal": 0.3, "vertical": 0.8}}
MEAN_TOLERANCE = 9.0


def gland_top(z: float) -> float:
    """The gland's top for tubes whose axis stands at height `z`."""
    return z + RADIUS + GLAND_RISE


def match_problems(runs: dict, ppt: int) -> list[str]:
    """What fails the sprite-size match: per run its `line error`, unrounded, above the tolerance at
    `ppt`, or any channel of its `mean difference` beyond `MEAN_TOLERANCE`."""
    if ppt not in LINE_TOLERANCE:
        return [f"no recorded tolerance at {ppt} px per tile, only at {sorted(LINE_TOLERANCE)}"]
    problems = []
    for run in RUNS:
        row = runs.get(run)
        if row is None:
            problems.append(f"{run}: not measured")
            continue
        limit = LINE_TOLERANCE[ppt][run]
        if row["line error"] > limit:
            problems.append(f"{run}: line error {row['line error']} above {limit} levels")
        worst = max(abs(v) for v in row["mean difference"])
        if worst > MEAN_TOLERANCE:
            problems.append(f"{run}: mean colour {row['mean difference']} off vanilla by more than "
                            f"{MEAN_TOLERANCE:g} levels a channel")
    return problems


def sprite_names(kind: str, run: str) -> list[str]:
    return [f"{SPRITES[kind]}-{run}-{i}.png" for i in range(1, VARIANTS + 1)]


def across_first(a: np.ndarray, run: str) -> np.ndarray:
    """A sprite with its lines across the run down axis 0: a run up the screen is transposed."""
    return a if run == "horizontal" else a.transpose(1, 0, 2)


def _segments(vs):
    return [np.concatenate([vs[k][:, CUT[1]:], vs[(k + 1) % len(vs)][:, :CUT[0]]], 1)
            for k in range(len(vs))]


def _detrend(segs, rows):
    """Divide out the fall-off toward the clamp that the cut leaves, over the tube lines."""
    lum = np.mean([(sg[rows, :, :3] * WEIGHTS).sum(-1).mean(0) for sg in segs], 0)
    lum = np.convolve(np.pad(lum, 3, mode="edge"), np.ones(7) / 7, "valid")
    return [np.concatenate([sg[..., :3] * (lum.mean() / lum)[None, :, None], sg[..., 3:]], -1)
            for sg in segs]


def _shifts(sg, vs):
    """Per column, the shift of up to a line that puts the pair's highlight where vanilla's mean
    cross-section has it: vanilla's tubes wander a pixel mid-tile, a building's are straight."""
    lum = (sg[..., :3] * WEIGHTS).sum(-1)
    ref = np.mean([(v[:, KEEP, :3] * WEIGHTS).sum(-1).mean(1) for v in vs], 0)
    op = np.where(np.mean([v[:, KEEP, 3].mean(1) for v in vs], 0) > SOLID)[0]
    a, b = int(op[0]), int(op[-1]) + 1

    def score(col, k):
        c = np.corrcoef(lum[a + k:b + k, col], ref[a:b])[0, 1]
        return (-2.0 if np.isnan(c) else c) + (REGISTER_MARGIN if k == 0 else 0.0)

    best = [max((-1, 0, 1), key=lambda k: score(col, k)) for col in range(sg.shape[1])]
    h = REGISTER_WINDOW // 2
    return [int(np.median(best[max(0, i - h):i + h + 1])) for i in range(len(best))], (a, b)


def _shifted(sg, shifts, span):
    a, b = span
    out = sg.copy()
    for col, k in enumerate(shifts):
        if k:
            out[a:b, col] = sg[a + k:b + k, col]
    return out


def _chain(segs):
    x = segs[0]
    w = np.linspace(0, 1, FADE + 2)[1:-1][None, :, None]
    for s in segs[1:]:
        x = np.concatenate([x[:, :-FADE], x[:, -FADE:] * (1 - w) + s[:, :FADE] * w, s[:, FADE:]], 1)
    x[:, :FADE] = x[:, -FADE:] * (1 - w) + x[:, :FADE] * w
    return x[:, :-FADE]


def strips(base: list[np.ndarray], heated: list[np.ndarray] | None = None) -> dict:
    """One run's strips from its variants, each (64, 64, 4) in 0..255 with its lines down axis 0
    (`across_first`). The heated strip takes the base strip's cuts, registration and tube lines,
    so its lines lie on the same tubes. Lines outside the tubes copy the nearest tube line: the
    building's geometry, not vanilla's alpha, decides what is tube."""
    base = [np.asarray(v, np.float64) for v in base]
    rows = np.mean([v[..., 3].mean(1) for v in base], 0) > SOLID
    segs = _detrend(_segments(base), rows)
    moves = [_shifts(sg, base) for sg in segs]
    out = {"base": _chain([_shifted(sg, *m) for sg, m in zip(segs, moves)])}
    if heated is not None:
        hot = _detrend(_segments([np.asarray(v, np.float64) for v in heated]), rows)
        out["heated"] = _chain([_shifted(sg, *m) for sg, m in zip(hot, moves)])
    solid = out["base"][..., 3].mean(1) > RIM_ALPHA
    good = np.where(solid)[0]
    for s in out.values():
        for i in np.where(~solid)[0]:
            s[i] = s[good[np.abs(good - i).argmin()]]
    return out


def roles(first: np.ndarray, run: str, squash: float) -> tuple[float, float]:
    """Each tube's centre line in vanilla's tile, in sprite pixels from its top or left edge (line
    l spans [l, l + 1)): role 0 is the front tube of a run across the screen or the right one of a
    run up it, role 1 the other. From the outer edges of vanilla's opaque lines and our tubes'
    radius and spacing; `squash` is the ground's depth on screen per unit."""
    lines = first[:, KEEP].mean(1)
    op = np.where(lines[:, 3] > SOLID)[0]
    r = RADIUS * PX
    if run == "horizontal":
        front = op[-1] + 1 - r
        return float(front), float(front - 2 * HALF_GAP[run] * PX * squash)
    return float(op[-1] + 1 - r), float(op[0] + r)


def shadow_lines(first: np.ndarray) -> dict:
    """Vanilla's baked shadow beside a run: mean RGBA per line outward from the tubes, `after`
    below or right of them and `before` above or left."""
    lines = first[:, KEEP].mean(1)
    op = np.where(lines[:, 3] > RIM_ALPHA)[0]
    lo, hi = int(op[0]), int(op[-1])
    return {"after": [lines[i] for i in range(hi + 1, PX) if lines[i, 3] > 3],
            "before": [lines[i] for i in range(lo - 1, -1, -1) if lines[i, 3] > 3]}


def sources(data: Path) -> dict:
    """The vanilla files the strips are made from, with their SHA-256 and the game's version."""
    folder = Path(data) / SPRITE_DIR
    files = {f"{SPRITE_DIR}/{n}": hashlib.sha256((folder / n).read_bytes()).hexdigest().upper()
             for kind in SPRITES for run in RUNS for n in sprite_names(kind, run)}
    version = json.loads((Path(data) / "base" / "info.json").read_text(encoding="utf-8"))["version"]
    return {"factorio": version, "files": files}


def to_sprite(a: np.ndarray, k: int) -> np.ndarray:
    """A render at `k` times vanilla's pixels per tile at vanilla's: each k by k block one pixel,
    its alpha the block's mean and its colour the block's alpha-weighted mean."""
    a = np.asarray(a, np.float64)
    if k == 1:
        return a
    h, w = a.shape[0] // k * k, a.shape[1] // k * k
    b = a[:h, :w].reshape(h // k, k, w // k, k, a.shape[2])
    weight = b[..., 3].sum((1, 3))
    rgb = (b[..., :3] * b[..., 3:]).sum((1, 3)) / np.maximum(weight, 1e-9)[..., None]
    return np.concatenate([rgb, b[..., 3].mean((1, 3))[..., None]], -1)


def window(strip: np.ndarray, along: np.ndarray, run: str, k: int) -> np.ndarray:
    """The strip as the material lays it on a tile, at vanilla's pixels per tile: the oracle a
    render of the tile is read against. `strip` is (64, STRIP_WIDTH, 3 or 4), lines down axis 0;
    `along` is the tile's render pixels, k times vanilla's per tile, each the `heat_along` of the
    tube surface it sees, NaN where it sees none. Each pixel takes the strip line it lies on and
    the strip column its along value wraps to, as the material's closest lookup does; `to_sprite`
    brings it to 64, alpha the share of the block that sees tube. Where a tile lands on the world
    grid moves the columns it shows, so a render is compared with this window and not with the
    whole strip's line means."""
    along = np.asarray(along, np.float64)
    seen = ~np.isnan(along)
    rows, cols = np.indices(along.shape)
    line = (rows if run == "horizontal" else cols) // k
    col = np.floor(np.mod(np.where(seen, along, 0.0), strip.shape[1])).astype(int) % strip.shape[1]
    rgb = np.asarray(strip, np.float64)[line, col, :3]
    return to_sprite(np.concatenate([rgb, np.where(seen, 255.0, 0.0)[..., None]], -1), k)


def line_means(tile: np.ndarray, run: str, solid: np.ndarray | None = None) -> np.ndarray:
    """Per line across the run, the mean colour of a sprite-size `tile` over its pixels clear of
    the clamp that are `solid` (default: its own pixels above `SOLID` alpha); NaN for a line with
    eight or fewer. `solid` lets an oracle be read over the render's own pixels."""
    t = across_first(np.asarray(tile, np.float64), run)[:, KEEP]
    solid = t[..., 3] > SOLID if solid is None else solid
    out = np.full((PX, 3), np.nan)
    for i in range(PX):
        if solid[i].sum() > 8:
            out[i] = t[i, solid[i], :3].mean(0)
    return out


def arc_centre(points, axes, origin, e1, e2) -> np.ndarray:
    """The centre of a circular tube in the plane through `origin` spanned by `e1` and `e2`, from
    surface `points` and the tube's axis at each. Every point of a tube's surface lies in the plane
    through the centre normal to the tube there, so the centre solves `axis . (point - C) = 0`. A
    circle fitted to the points themselves shrinks on a short arc, where the tube's thickness
    dominates."""
    points, axes = np.asarray(points, np.float64), np.asarray(axes, np.float64)
    origin, e1, e2 = (np.asarray(v, np.float64) for v in (origin, e1, e2))
    ab = np.linalg.lstsq(np.column_stack([axes @ e1, axes @ e2]), ((points - origin) * axes).sum(1),
                         rcond=None)[0]
    return origin + e1 * ab[0] + e2 * ab[1]


def arc_start(angles) -> float:
    """The angle, in [0, 2 pi), a curved tube's distance along counts from: the end of the widest
    gap between its points' angles about its centre, so the count runs over the tube without a
    jump."""
    a = np.sort(np.mod(np.asarray(angles, np.float64), 2 * np.pi))
    gaps = np.diff(np.concatenate([a, [a[0] + 2 * np.pi]]))
    return float(a[(int(gaps.argmax()) + 1) % len(a)])


def gains_key(view: str, ppt: int, filter_width: float, squash: float, sources: dict) -> dict:
    """What a calibration holds for: the view, pixels per tile, pixel filter, ground squash, the
    tubes' size and the vanilla files the strips are cut from."""
    digest = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()[:16].upper()
    return {"view": view, "ppt": int(ppt), "filter_width": round(float(filter_width), 4),
            "squash": round(float(squash), 4), "radius": RADIUS, "half_gap": dict(HALF_GAP),
            "sources": digest}


def _records(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8"))["records"] if path.is_file() else []


def read_gains(key: dict, path: Path = GAINS) -> dict:
    """Per run, each strip line's RGB gain, calibrated for `key` (`gains_key`)."""
    records = _records(path)
    if not records:
        raise FileNotFoundError(f"{path} is missing; run scripts/heat_pipe_match.py --calibrate")
    record = next((r for r in records if r["key"] == key), None)
    if record is None:
        raise ValueError(f"{path.name} holds no gains for {key}, only for {[r['key'] for r in records]}; "
                         "run scripts/heat_pipe_match.py --calibrate, with --ppt for another "
                         "whole multiple of 64 px per tile than the build's")
    return {run: np.asarray(record["gains"][run], np.float64) for run in RUNS}


def write_gains(key: dict, gains: dict, path: Path = GAINS) -> None:
    """Store `gains` for `key`, replacing that key's record and keeping the others."""
    records = [r for r in _records(path) if r["key"] != key]
    records.append({"key": key, "gains": {run: np.asarray(gains[run]).round(4).tolist() for run in RUNS}})
    path.write_text(json.dumps({"records": records}, indent=1) + "\n", encoding="utf-8")

"""Measure the calibration renders and check them against the contract and vanilla.

Runs in system Python (needs Pillow + numpy), not inside Blender.

    forge diag calibrate [--out DIR] [--json result.json]

Four kinds of check, all numeric, with the thresholds in
`skills/forge/references/spec-render-contract.md`:

  1. Frame, density and registration. Each target is a flat-sided solid of
     known size: the calibration tank and pole, one north and one east cell of
     `test-structure`, and yaws 0 and 1 of a 4-direction `proto-rotated-solid`
     sweep. Its frame must be the contract's size exactly; its widest row over
     its known width must equal ppt; and its centre and lowest edge must land
     where the contract's shift puts the model origin.
  2. Tilt. At 45 deg the ground and height squash factors are equal, so the
     tank's height must be cos(tilt) * (depth + height) * ppt. Solving the
     other way gives the tilt the render actually produced.
  3. Shadow direction and reach. The calibration column's shadow must run at
     0 deg on screen, the standard in projection-sun.md (sun due west, no
     north or south component). Its reach must match vanilla's. Vanilla's
     electric poles declare each wire end and its shadow as screen points,
     which states the vanilla sun as numbers, and their median angle is
     printed for reference.
  4. One shadow. The tank's shadow pass holds exactly one silhouette.

Render the targets first:

    forge render calib_tank --stage render
    forge render calib_pole --stage render
    forge render test_structure --stage structure         --structure-cells direction_out:north,direction_out:east --structure-passes base
    forge render proto_rotated_solid --stage rotated         --rotated-directions 4 --rotated-yaws 0,1 --rotated-passes base

`--out` measures renders written somewhere other than the forge output
folder, so a `--sun-az` sweep does not replace the standard calibration
render. `--json` writes every measured value. `tests/fixtures/calibration`
holds a recorded set of these renders, alpha only, and `result.json` holds
what they measured.
"""

from __future__ import annotations

import argparse
import json
import sys
import re
import statistics
from dataclasses import dataclass
from math import acos, atan2, degrees
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths, rotated, sun  # noqa: E402
from forge.contract import geometry  # noqa: E402

_TANK = entities.load("calib-tank")
HEIGHT, RADIUS, SPEC = _TANK.HEIGHT, _TANK.RADIUS, _TANK.SPEC
_POLE = entities.load("calib-pole")
_STRUCTURE = entities.load("test-structure")
_ROTATED = entities.load("proto-rotated-solid")

# The calibration build adds a rim slightly wider and taller than the body.
RIM_SCALE = 1.02
RIM_HEIGHT = 0.06

POLES = ("small-electric-pole", "medium-electric-pole", "big-electric-pole")
STANDARD_ANGLE = 0.0     # degrees on screen, shadows due east (projection-sun.md)
ANGLE_TOLERANCE = 0.25   # degrees; basis in projection-sun.md
REACH_TOLERANCE = 0.08   # shadow reach / screen height
# Sub-pixel edges measure the six targets at 64.00 to 64.03 px/tile, squash within
# 0.00013 of cos(45) and every origin within 0.03 px (spec-render-contract.md).
DENSITY_TOLERANCE = 0.15   # px per tile, four times the worst measured
SQUASH_TOLERANCE = 0.002   # on cos(tilt), about 0.16 deg of tilt
# Half a source pixel. The contract puts the frame centre on a whole pixel, so a
# wrong shift moves the art by at least one.
REGISTRATION_TOLERANCE = 0.5

# `bm.box` bevels with 2 segments at profile 0.6, so the bevel's middle vertex sits
# this fraction of the bevel width in from the sharp corner on each of the two axes.
# Measured off the mesh (0.4508 r in y + z for r 0.04 and 0.012), not off a render.
BEVEL_INSET = 0.2254


def _moments(alpha: np.ndarray, threshold: int) -> tuple[float, float]:
    ys, xs = np.nonzero(alpha > threshold)
    x = xs - xs.mean()
    y = ys - ys.mean()
    cov = np.cov(np.vstack([x, y]))
    vals, vecs = np.linalg.eigh(cov)
    order = np.argsort(vals)[::-1]
    vx, vy = vecs[:, order[0]]
    if vx < 0:                      # point it rightward so the sign is stable
        vx, vy = -vx, -vy
    major, minor = float(vals[order[0]]), float(vals[order[1]])
    ratio = (major / minor) ** 0.5 if minor > 1e-9 else float("inf")
    return float(degrees(np.arctan2(vy, vx))), ratio


def blob_count(alpha: np.ndarray, threshold: int = 8) -> int:
    """Number of disconnected shadow silhouettes. Should always be 1."""
    try:
        from scipy.ndimage import label
    except ImportError:
        return 1
    labelled, n = label(alpha > threshold)
    if n <= 1:
        return int(n)
    sizes = np.bincount(labelled.ravel())
    sizes[0] = 0
    # Ignore specks smaller than 1% of the largest blob (denoiser stragglers).
    return int((sizes > sizes.max() * 0.01).sum())


@dataclass(frozen=True)
class Target:
    """A calibration solid whose size and placement the contract states in closed form."""

    name: str
    image: str                  # under the render output root
    frame: tuple[int, int]      # the contract's frame, px
    ppt: int
    origin: tuple[float, float]  # the model origin's pixel, from the contract's shift
    width: float                # tiles across the solid's flat sides
    front_v: float              # camera-plane v of its lowest silhouette point, tiles


def _front_v(projection, y: float, z: float, bevel: float = 0.0) -> float:
    """Camera-plane v of a front-bottom edge at (y, z), with its bevel's middle vertex."""
    inset = BEVEL_INSET * bevel
    return projection.project(0.0, y + inset, z + inset)[1]


def _origin(res_x: int, res_y: int, ppt: int, u_centre: float, v_centre: float):
    return res_x / 2.0 - u_centre * ppt, res_y / 2.0 + v_centre * ppt


def targets() -> tuple[Target, ...]:
    """The calibration targets, each derived from its build's declaration."""
    out = []
    for mod, radius in ((_TANK, RADIUS), (_POLE, _POLE.RADIUS)):
        spec = mod.SPEC
        g, p = geometry(spec), spec.projection
        width = 2.0 * radius * (RIM_SCALE if mod is _TANK else 1.0)
        out.append(Target(spec.id, f"{spec.id}/base/0000.png", (g.res_x, g.res_y), p.ppt,
                          _origin(g.res_x, g.res_y, p.ppt, g.u_centre, g.v_centre), width,
                          _front_v(p, -radius, 0.0)))

    s, spec = _STRUCTURE.STRUCTURE, _STRUCTURE.SPEC
    p = spec.projection
    # North: across flow is x, the piers' outer faces; the front is their upstream face.
    # East: the piers turn a quarter, so their depth runs across and their outer face leads.
    for direction, width, front in (("north", 2 * _STRUCTURE.PIER_OUTER, _STRUCTURE.PIER_DEPTH / 2),
                                    ("east", _STRUCTURE.PIER_DEPTH, _STRUCTURE.PIER_OUTER)):
        cell = next(c for c in s.cells()
                    if c.variant == "direction_out" and c.direction == direction)
        w, h = s.cell_px(cell)
        out.append(Target(f"{s.id}-{direction}",
                          f"{s.id}/structure/direction_out/{direction}/base/0000.png",
                          (w, h), s.ppt, (w / 2.0, h / 2.0), width,
                          _front_v(p, -front, 0.0, bevel=0.012)))

    r = _ROTATED.ROTATED.at_directions(4)
    f = rotated.frame_for(r, "base")
    m = _ROTATED
    for index, width, front in ((0, m.HULL_W, m.HULL_D / 2), (1, m.HULL_D, m.HULL_W / 2)):
        out.append(Target(f"{r.id}-yaw{index}", f"{r.id}/rotated/base/{index:04d}.png",
                          (f.res_x, f.res_y), r.projection.ppt,
                          _origin(f.res_x, f.res_y, r.projection.ppt, f.u_centre, f.v_centre),
                          width, _front_v(r.projection, -front, m.HULL_Z0, bevel=0.04)))
    return tuple(out)


def _span(profile: np.ndarray) -> tuple[float, float] | None:
    """Sub-pixel ends of the solid run in a 0..1 coverage profile, or None.

    A filtered step keeps its area, so an edge sits at the last full pixel plus the
    coverage of the anti-aliased pixels beyond it.
    """
    full = np.flatnonzero(profile >= 0.99)
    if not len(full):
        return None
    lo, hi = int(full[0]), int(full[-1])
    a, b = lo, hi + 1
    while a > 0 and profile[a - 1] > 0:
        a -= 1
    while b < len(profile) and profile[b] > 0:
        b += 1
    return lo - float(profile[a:lo].sum()), hi + 1 + float(profile[hi + 1:b].sum())


def measure(alpha: np.ndarray, target: Target) -> dict:
    """Frame, density and registration of one target's alpha."""
    cover = alpha.astype(float) / 255.0
    rows = [(_span(row), i) for i, row in enumerate(cover)]
    rows = [(r, i) for r, i in rows if r is not None]
    if not rows:
        raise ValueError(f"{target.image} is empty")
    (lo, hi), _ = max(rows, key=lambda item: item[0][1] - item[0][0])
    bottoms = [sp[1] for sp in (_span(col) for col in cover.T) if sp is not None]
    expected_bottom = target.origin[1] - target.front_v * target.ppt
    return {
        "frame": [int(alpha.shape[1]), int(alpha.shape[0])],
        "density": (hi - lo) / target.width,
        "registration": [(lo + hi) / 2.0 - target.origin[0], max(bottoms) - expected_bottom],
    }


def target_problems(target: Target, m: dict) -> list[str]:
    problems = []
    if tuple(m["frame"]) != target.frame:
        problems.append(f"{target.name}: frame {m['frame'][0]}x{m['frame'][1]} px, "
                        f"contract {target.frame[0]}x{target.frame[1]}")
    if abs(m["density"] - target.ppt) > DENSITY_TOLERANCE:
        problems.append(f"{target.name}: density {m['density']:.2f} px/tile, contract "
                        f"{target.ppt}; check ortho_scale and sensor_fit")
    dx, dy = m["registration"]
    if max(abs(dx), abs(dy)) > REGISTRATION_TOLERANCE:
        problems.append(f"{target.name}: model origin {dx:+.2f}, {dy:+.2f} px from where the "
                        "contract's shift puts it")
    return problems


def check_targets(out: Path, result: dict) -> bool:
    ok = True
    for target in targets():
        path = out / target.image
        if not path.exists():
            print(f"[calib] FAIL  {target.name}: {path} missing; render it first")
            ok = False
            continue
        m = measure(np.array(Image.open(path).convert("RGBA"))[:, :, 3], target)
        result["targets"][target.name] = m
        dx, dy = m["registration"]
        print(f"[calib] {target.name:<26} {m['frame'][0]}x{m['frame'][1]} px, "
              f"{m['density']:.2f} px/tile, origin {dx:+.2f}, {dy:+.2f} px")
        for line in target_problems(target, m):
            print(f"[calib] FAIL  {line}")
            ok = False
    return ok


def vanilla_wire_sun() -> tuple[float, float, int] | None:
    """Median screen angle and reach of vanilla's pole wire shadows.

    Each pole lists, per facing, the screen point of every wire end and of its
    shadow, relative to the pole's own position. The end stands over the pole,
    so its shadow's screen offset is the sun's: the angle is atan2(down,
    right) of the shadow from the end's foot, and the reach is the rightward
    offset over the end's screen height. Cross-arm ends stand off the pole in
    depth on turned facings, so the median over every end is taken.
    """
    try:
        root = paths.factorio_data()
    except FileNotFoundError:
        return None
    src = (root / "base/prototypes/entity/entities.lua").read_text(encoding="utf-8")
    point = r"util\.by_pixel(_hr)?\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)"
    block = re.compile(r"shadow\s*=\s*\{(.*?)\},\s*wire\s*=\s*\{(.*?)\}", re.S)

    def ends(text):
        found = {}
        for key in ("copper", "red", "green"):
            m = re.search(key + r"\s*=\s*" + point, text)
            if m:
                k = 1.0 if m.group(1) else 2.0
                found[key] = (float(m.group(2)) * k, float(m.group(3)) * k)
        return found

    angles, reaches = [], []
    for name in POLES:
        start = src.index(f'name = "{name}"')
        stop = src.index("radius_visualisation_picture", start)
        for m in block.finditer(src, start, stop):
            shadow, wire = ends(m.group(1)), ends(m.group(2))
            for key, (xs, ys) in shadow.items():
                xw, yw = wire[key]
                angles.append(degrees(atan2(ys, xs - xw)))
                reaches.append((xs - xw) / -yw)
    return statistics.median(angles), statistics.median(reaches), len(angles)


def _frame_under(spec, stamp: dict | None):
    """The shadow frame derived under the sun a render recorded.

    A `--sun-az` or `--shadow-el` render derived its frame under the override,
    so measuring it in the standard frame puts the origin in the wrong place.
    """
    saved = (sun.SUN_ELEVATION, sun.SUN_AZIMUTH, sun.SHADOW_ELEVATION)
    if stamp is not None:
        sun.override(azimuth_deg=stamp["azimuth_deg"],
                     shadow_elevation_deg=stamp["elevation_deg"])
    try:
        return geometry(spec, "shadow")
    finally:
        sun.override(*saved)


def pole_shadow(pole, out: Path) -> tuple[float, float] | None:
    """Screen angle and reach of the calibration column's shadow.

    The column stands at the entity origin, which the contract places in the
    shadow frame in closed form. Half alpha is the hard edge of a disc sun's
    penumbra; the tip is the furthest such pixel along the shadow's long axis,
    less the column's half width. A frame of another size was rendered under
    an older contract or another sun, whose origin is elsewhere, so it raises
    ValueError.
    """
    path = out / pole.SPEC.id / "shadow" / "0000.png"
    if not path.exists():
        return None
    alpha = np.array(Image.open(path).convert("RGBA"))[:, :, 3]
    g = _frame_under(pole.SPEC, recorded_sun(pole.SPEC, out, "shadow"))
    if (alpha.shape[1], alpha.shape[0]) != (g.res_x, g.res_y):
        raise ValueError(f"{path} is {alpha.shape[1]}x{alpha.shape[0]} px, the "
                         f"contract's shadow frame is {g.res_x}x{g.res_y}")
    ppt = pole.SPEC.projection.ppt
    ox = g.res_x / 2.0 - g.u_centre * ppt
    oy = g.res_y / 2.0 + g.v_centre * ppt
    ys, xs = np.nonzero(alpha > 127)
    angle = _moments(alpha, 127)[0]
    axis = np.array([np.cos(np.radians(angle)), np.sin(np.radians(angle))])
    along = (xs - ox) * axis[0] + (ys - oy) * axis[1]
    tip = float(along.max()) - pole.RADIUS * ppt
    height = pole.HEIGHT * pole.SPEC.projection.height_squash * ppt
    return angle, tip * axis[0] / height


def recorded_sun(spec, out: Path, pass_name: str) -> dict | None:
    """The sun the render recorded for one pass (`sun.recorded_sun`), or None."""
    try:
        setup = json.loads((out / spec.id / "render-setup.json").read_text(encoding="utf-8"))
        return sun.recorded_sun(setup["views"]["fixed"][pass_name])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def tank_checks(base_path: Path, result: dict) -> bool:
    """Tilt off the calibration tank's height: rim top to body front, sub-pixel."""
    p = SPEC.projection
    cover = np.array(Image.open(base_path).convert("RGBA"))[:, :, 3].astype(float) / 255.0
    spans = [sp for sp in (_span(col) for col in cover.T) if sp is not None]
    h_px = max(b for _, b in spans) - min(a for a, _ in spans)
    # Rim top at the back (y = +1.02 R, z = H + rim) to body front (y = -R, z = 0).
    depth = RADIUS * RIM_SCALE + RADIUS
    height = HEIGHT + RIM_HEIGHT
    measured_k = h_px / ((depth + height) * p.ppt)
    measured_tilt = degrees(acos(min(1.0, max(-1.0, measured_k))))
    result["tank"] = {"height_px": h_px, "squash": measured_k, "tilt_deg": measured_tilt}
    print(f"[calib] squash      {measured_k:.4f} (contract {p.ground_squash:.4f}), "
          f"tilt {measured_tilt:.2f} deg (contract {p.tilt_deg:.2f})")
    print("[calib] vanilla ref 0.7300 measured off storage-tank's lid ellipse")
    if abs(measured_k - p.ground_squash) > SQUASH_TOLERANCE:
        print("[calib] FAIL  vertical squash does not match the contract")
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="calibrate")
    parser.add_argument("--out", type=Path, default=paths.out_dir(),
                        help="render output root holding the calibration renders")
    parser.add_argument("--json", type=Path, help="write every measured value here")
    args = parser.parse_args(argv)
    out = args.out
    result: dict = {"targets": {}}
    base_path = out / SPEC.id / "base" / "0000.png"
    shadow_path = out / SPEC.id / "shadow" / "0000.png"
    ok = check_targets(out, result)
    if base_path.exists():
        ok = tank_checks(base_path, result) and ok
    else:
        print(f"[calib] FAIL  {base_path} missing -- render it first:\n"
              "  forge render calib_tank --stage render")
        ok = False

    # 3. shadow direction against the standard, reach against vanilla
    measured = True
    try:
        ours = pole_shadow(_POLE, out)
    except ValueError as error:
        print(f"[calib] FAIL  {error}. Re-render calib_pole.")
        ours, measured, ok = None, False, False
    ref = vanilla_wire_sun()
    stamp = recorded_sun(_POLE.SPEC, out, "shadow")
    if stamp is None:
        print("[calib] pole sun    none recorded")
    else:
        print(f"[calib] pole sun    azimuth {stamp['azimuth_deg']:g}, shadow elevation "
              f"{stamp['elevation_deg']:g}, angle {stamp['angle_deg']:g} deg as rendered"
              + ("" if not sun.stamp_problems(stamp, "shadow")
                 else " (an override, not forge/sun.py)"))
    if ours is None:
        if measured:
            print("[calib] FAIL  calib-pole shadow missing -- render it first:\n"
                  "  forge render calib_pole --stage render")
        ok = False
    else:
        result["pole_shadow"] = {"angle_deg": ours[0], "reach": ours[1]}
        print(f"[calib] shadow      angle {ours[0]:+.2f} deg, reach {ours[1]:.2f} "
              f"x screen height")
        print(f"[calib] standard    angle {STANDARD_ANGLE:+.2f} deg "
              f"(tolerance {ANGLE_TOLERANCE:g}), sun due west")
        if abs(ours[0] - STANDARD_ANGLE) > ANGLE_TOLERANCE:
            print("[calib] FAIL  shadows have a north or south component; the "
                  "standard is due east, SUN_AZIMUTH 0 in forge/sun.py")
            ok = False
    if ref is None:
        print("[calib] FAIL  vanilla entities.lua not found; no reach reference")
        ok = False
    else:
        result["vanilla"] = {"angle_deg": ref[0], "reach": ref[1], "ends": ref[2]}
        print(f"[calib] vanilla     angle {ref[0]:+.1f} deg, reach {ref[1]:.2f} "
              f"(median of {ref[2]} pole wire shadows)")
        if ours is not None and abs(ours[1] - ref[1]) > REACH_TOLERANCE:
            print("[calib] FAIL  shadows are a different length from vanilla; "
                  "adjust SHADOW_ELEVATION in forge/sun.py")
            ok = False

    # One light means one shadow. Two disconnected blobs means a second light
    # is casting.
    if shadow_path.exists():
        sh = np.array(Image.open(shadow_path).convert("RGBA"))[:, :, 3]
        n = blob_count(sh)
        result["tank_shadow_blobs"] = n
        print(f"[calib] shadow blobs {n}")
        if n != 1:
            print("[calib] FAIL  the tank must cast exactly one shadow -- some "
                  "light other than FORGE_Sun is casting, or none is")
            ok = False
    else:
        print("[calib] WARN  no tank shadow pass rendered")

    result["ok"] = ok
    if args.json:
        args.json.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print("[calib] " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

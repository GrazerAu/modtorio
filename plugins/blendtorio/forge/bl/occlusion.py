"""Which part actually drew each pixel: the raycast that replaces guessing.

    blender -b -P run.py -- --build my_building --stage occlusion

The camera is orthographic with `u = x` and `v = cos45*y + sin45*z`, so the view
direction is `(0, +1, -1)/sqrt(2)` and **`y + z` is constant along it**. That
makes every pixel of the shipped frame a closed-form world ray, and
`scene.ray_cast` on the evaluated depsgraph names the object that drew it.

Why it exists
-------------
Analytic occlusion models drift, and they drift *optimistically*. The crusher's
band model said 37.3% of the roll crest was hidden; a raycast against the same
build said 61.3%, because the model counted a cross member's band as its depth
in z alone when the band is depth in y **plus** depth in z. Four revisions of
composition work were budgeted against the wrong number.

It answers three questions the render cannot:

* **share** -- what fraction of the sprite each object and each collection wins.
  A part that has to stay visible is checked per *object*, not per collection:
  the crusher's hopper once reached its physical limit with every collection
  number improving while `GEAR_TRAIN` fell 2.39% -> 0.21%, i.e. the drive wheel
  deleted and the mainspring meshing into timber.
* **a named read** -- `--occl-target` takes `name=glob[,glob...]` groups, so
  "does the discharge route read" is a number rather than an opinion.
* **a line's occlusion** -- `--occl-line` takes `name=x,z0,z1` and walks a
  vertical line at that `u`, reporting the share of samples whose first hit is
  the line's own owner. That is how "how much of the roll crest is hidden" is
  measured, and it is the only form of it that has ever agreed with a render.

Two traps, both paid for once already
-------------------------------------
* **Sample every 2nd pixel.** Full resolution is 4x the time for no change in
  any figure to two decimal places.
* **Cast from well outside the scene and skip nothing.** The ray starts 30 tiles
  in front; a ray launched from a surface re-enters the part it started on.
"""

from __future__ import annotations

import time
from fnmatch import fnmatchcase

import bpy

from ..contract import geometry

SQ = 0.7071067811865476
"""cos 45 = sin 45: every ray and band below assumes the contract's 45-degree tilt."""
TILT_DEG = 45.0

# Sample every Nth pixel in each axis. 2 is the documented default: it is 4x
# faster than 1 and moves no reported share by as much as 0.01 points.
STRIDE = 2


def _collection_of(ob) -> str:
    for c in ob.users_collection:
        return c.name
    return "-"


def _ray(u: float, s: float):
    """Origin and direction for the view ray at screen column `u`, `y + z = s`.

    `s` is `y + z`, which is constant along the view direction -- so a ray is
    named by the column it is in and the band it belongs to, and neither of
    those changes as it travels.
    """
    return (u, -30.0, s + 30.0), (0.0, SQ, -SQ)


def _cast(scene, dg, u: float, s: float):
    hit, _loc, _nor, _idx, ob, _mx = scene.ray_cast(dg, *_ray(u, s))
    return ob if hit else None


def _sprite_rays(spec):
    """Every sampled pixel of the shipped frame, as `(u, s)` pairs.

    `v = 0.7071 * (y + z)`, so the band a pixel belongs to is `v / 0.7071`.
    """
    g = geometry(spec)
    W, H = g.res_x, g.res_y
    for iy in range(0, H, STRIDE):
        v = g.v_centre + g.frame_h_tiles / 2.0 - (iy + 0.5) / H * g.frame_h_tiles
        for ix in range(0, W, STRIDE):
            u = g.u_centre - g.frame_w_tiles / 2.0 + (ix + 0.5) / W * g.frame_w_tiles
            yield u, v / SQ


def require_tilt(spec) -> None:
    """Refuse a spec at another tilt: its rays would miss the pixels they name, and every share
    would be measured on the wrong picture without any sign of it."""
    tilt = spec.projection.tilt_deg
    if abs(tilt - TILT_DEG) > 1e-9:
        raise ValueError(f"the occlusion stage casts 45-degree rays (SQ) and cannot measure a "
                         f"projection tilted {tilt} degrees")


def parse_targets(spec_str: str) -> dict:
    """`"route=Chute*|Pan*,hopper=CollectHopper*"` -> {name: [glob, ...]}."""
    out = {}
    for group in (spec_str or "").split(","):
        group = group.strip()
        if not group:
            continue
        name, _, globs = group.partition("=")
        out[name.strip()] = [g.strip() for g in globs.split("|") if g.strip()]
    return out


def parse_lines(spec_str: str) -> dict:
    """`"crest=0.6,0.7,2.0"` -> {name: (u, s_lo, s_hi)}."""
    out = {}
    for group in (spec_str or "").split(";"):
        group = group.strip()
        if not group:
            continue
        name, _, nums = group.partition("=")
        u, s0, s1 = (float(t) for t in nums.split(","))
        out[name.strip()] = (u, s0, s1)
    return out


def report(spec, *, targets: dict | None = None, lines: dict | None = None,
           top: int = 22) -> dict:
    """Cast the sprite, print the shares, and return the per-object counts."""
    require_tilt(spec)
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    scene.frame_set(0)

    by_ob: dict[str, int] = {}
    by_coll: dict[str, int] = {}
    total = drawn = 0
    t0 = time.perf_counter()
    for u, s in _sprite_rays(spec):
        total += 1
        ob = _cast(scene, dg, u, s)
        if ob is None:
            continue
        drawn += 1
        by_ob[ob.name] = by_ob.get(ob.name, 0) + 1
        c = _collection_of(ob)
        by_coll[c] = by_coll.get(c, 0) + 1
    dt = time.perf_counter() - t0

    print(f"[occlusion] {total} samples, {drawn} drawn "
          f"({drawn / total:.2%} of the frame), {dt:.1f} s")
    print("[occlusion] --- by collection, share of the whole sprite ---")
    for c, n in sorted(by_coll.items(), key=lambda kv: -kv[1]):
        print(f"[occlusion]   {n / total:7.3%}  {c}")
    print(f"[occlusion] --- top {top} objects ---")
    for name, n in sorted(by_ob.items(), key=lambda kv: -kv[1])[:top]:
        print(f"[occlusion]   {n / total:7.3%}  {name}")

    for tname, globs in (targets or {}).items():
        n = sum(v for k, v in by_ob.items()
                if any(fnmatchcase(k, g) for g in globs))
        print(f"[occlusion] TARGET {tname:16s} {n / total:7.3%} of the sprite "
              f"({n} samples)  <- {'|'.join(globs)}")

    for lname, (u, s0, s1) in (lines or {}).items():
        _line(scene, dg, lname, u, s0, s1)

    return by_ob


def _line(scene, dg, name: str, u: float, s0: float, s1: float,
          samples: int = 400) -> None:
    """Walk one screen column and say who owns it.

    A "line" here is a `u` and a band of `y + z`: the crest of a roll running
    along Y is exactly that, and so is the open slot between two of them.
    """
    owners: dict[str, int] = {}
    for i in range(samples):
        s = s0 + (s1 - s0) * (i + 0.5) / samples
        ob = _cast(scene, dg, u, s)
        owners[ob.name if ob else "(sky)"] = owners.get(
            ob.name if ob else "(sky)", 0) + 1
    print(f"[occlusion] LINE {name}: u={u:+.3f}, y+z in [{s0:.3f}, {s1:.3f}]")
    for who, n in sorted(owners.items(), key=lambda kv: -kv[1])[:8]:
        print(f"[occlusion]     {n / samples:7.2%}  {who}")

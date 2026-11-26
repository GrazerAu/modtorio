"""Compare a grade replay with a rendered frame, and measure regions through its stages.

    python scripts/grade_compare.py match <replay/final.png> <out/<id>/base/0000.png> [--tolerance 0.04]
    python scripts/grade_compare.py regions <replay-dir> <ids-dir> "fan=CC_Cooler*" ["name=glob,glob@x0,y0,x1,y1" ...]

`match` prints the mean and largest difference, in 0-255 levels, of RGB over the pixels opaque
in either image (alpha above 8) and of alpha over all pixels, and exits 1 when the RGB mean is
over the tolerance.

`regions` reads `object_ids.py`'s `ids.png` and `ids.json`. A region is the pixels of the
objects whose names match any glob, within a pixel box when one is given. For each stage
`grade_replay.py` wrote, in grade order, it prints each region's mean luminance over the mean of
the rest of the opaque body, so the stage where a region falls behind is the one that darkens it.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

LUMA = np.array([0.2126, 0.7152, 0.0722])
OPAQUE = 8
STAGES = ("raw", "ao", "side_overlay", "side_darken", "grey", "height", "edge", "light_a",
          "light_b", "final", "saved")


def _rgba(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGBA")).astype(np.float64)


def match(a: Path, b: Path) -> dict[str, float]:
    x, y = _rgba(a), _rgba(b)
    if x.shape != y.shape:
        raise SystemExit(f"{a} is {x.shape[1]}x{x.shape[0]} and {b} is {y.shape[1]}x{y.shape[0]}")
    opaque = (x[..., 3] > OPAQUE) | (y[..., 3] > OPAQUE)
    rgb = np.abs(x[..., :3] - y[..., :3])[opaque]
    alpha = np.abs(x[..., 3] - y[..., 3])
    return {"rgb_mean": float(rgb.mean()), "rgb_max": float(rgb.max()),
            "alpha_mean": float(alpha.mean()), "alpha_max": float(alpha.max()),
            "opaque_px": int(opaque.sum())}


def parse_region(text: str) -> tuple[str, tuple[str, ...], tuple[int, int, int, int] | None]:
    name, sep, rest = text.partition("=")
    if not sep or not name or not rest:
        raise SystemExit(f"region {text!r} must read name=glob[,glob][@x0,y0,x1,y1]")
    globs, _, box = rest.partition("@")
    bounds = None
    if box:
        values = tuple(int(v) for v in box.split(","))
        if len(values) != 4:
            raise SystemExit(f"region {text!r}: a box is four pixel bounds x0,y0,x1,y1")
        bounds = values
    return name, tuple(g for g in globs.split(",") if g), bounds


def masks(ids_dir: Path, regions) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Each region's pixels and the body's, from `ids.png`."""
    ids = _rgba(ids_dir / "ids.png")
    index = (ids[..., 0] + 256 * ids[..., 1]).astype(int)
    names = {int(k): v for k, v in json.loads((ids_dir / "ids.json").read_text(encoding="utf-8"))["ids"].items()}
    body = index > 0
    out = {}
    for name, globs, box in regions:
        hit = [i for i, n in names.items() if any(fnmatch.fnmatchcase(n, g) for g in globs)]
        mask = np.isin(index, hit)
        if box is not None:
            x0, y0, x1, y1 = box
            inside = np.zeros_like(mask)
            inside[y0:y1, x0:x1] = True
            mask &= inside
        if not mask.any():
            raise SystemExit(f"region {name!r} covers no pixel")
        out[name] = mask
    return out, body


def regions(replay_dir: Path, ids_dir: Path, specs: list[str]) -> list[dict]:
    """Per stage, each region's mean luminance over the rest of the body's."""
    found, body = masks(ids_dir, [parse_region(s) for s in specs])
    rows = []
    for stage in STAGES:
        path = replay_dir / f"{stage}.png"
        if not path.is_file():
            continue
        px = _rgba(path)
        if px.shape[:2] != body.shape:
            raise SystemExit(f"{path} does not match the ids frame's size")
        lum = px[..., :3] @ LUMA
        row = {"stage": stage}
        for name, mask in found.items():
            rest = body & ~mask
            row[name] = float(lum[mask].mean() / max(lum[rest].mean(), 1e-9))
        rows.append(row)
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(prog="grade_compare", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    m = sub.add_parser("match")
    m.add_argument("a", type=Path)
    m.add_argument("b", type=Path)
    m.add_argument("--tolerance", type=float, default=0.04, help="largest RGB mean, in levels")
    r = sub.add_parser("regions")
    r.add_argument("replay", type=Path)
    r.add_argument("ids", type=Path)
    r.add_argument("region", nargs="+")
    args = ap.parse_args()
    if args.command == "match":
        result = match(args.a, args.b)
        print(f"rgb mean {result['rgb_mean']:.4f} max {result['rgb_max']:.0f} over "
              f"{result['opaque_px']:,} px; alpha mean {result['alpha_mean']:.4f} "
              f"max {result['alpha_max']:.0f}")
        sys.exit(0 if result["rgb_mean"] <= args.tolerance else 1)
    rows = regions(args.replay, args.ids, args.region)
    names = [k for k in rows[0] if k != "stage"] if rows else []
    print(f"{'stage':14s}" + "".join(f"{n:>12s}" for n in names))
    for row in rows:
        print(f"{row['stage']:14s}" + "".join(f"{row[n]:12.2f}" for n in names))


if __name__ == "__main__":
    main()

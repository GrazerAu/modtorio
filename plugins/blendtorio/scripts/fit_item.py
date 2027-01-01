"""Fit the Gen 3 item finish against measured Cycles responses at 64 and 32 px.

Run before the first item review or after material, lighting or shape changes.
Writes samples and an ItemFinish suggestion to a fresh scratch directory only.
Normal renders replay the chosen values and do not require SciPy.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
from math import isfinite
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import item  # noqa: E402

# Same order as ItemFinish. Measure one control at a time with the same seed.
STEP = .65
LOW = (-.99, -.99, -.28, -.99, -.75, -.42)
HIGH = (1.45, 1.28, .91, .46, 1.15, .94)


def response(materials, knobs, height):
    return item.ItemFinish(materials, tuple(knobs[:6]),
                           tuple(knobs[6:]) if height else None, height)


def probes(args):
    import bpy
    import run
    from forge.bl import item_finish, item_render, rig
    from forge.sources import sha256

    module = run.load_build(args.build)
    run.clean_scene()
    args.review_source = args.source
    args.review_sha256 = sha256(args.source) if args.source else None
    spec, root = run._item_spec(module, args)
    item_render.prepare(module, spec, root, spec.icon)
    visible = {s.material for ob in rig.subject_objects()
               if item_render._renders(ob, bpy.context.view_layer)
               for s in ob.material_slots if s.material}
    allowed = {m.name for m in visible if item_finish.eligible(m)}
    materials = tuple(sorted(set(args.material or allowed)))
    if not materials or set(materials) - allowed:
        raise ValueError(f"choose visible, editable materials from {sorted(allowed)}")
    points = item_render.subject_points()
    look = item.grade(module)
    count = 12 if args.height_m else 6
    for i in range(count + 1):
        knobs = [0.] * count
        if i:
            knobs[i - 1] = STEP
        row = response(materials, knobs, args.height_m)
        item_render._rig(spec, spec.icon.yaw_deg, points, 32, item.RESOLUTION, look)
        item_render._still(replace(spec, finish=(row,)), args.out / f"{i}.png", look, points)
    import json
    (args.out / "materials.json").write_text(json.dumps(materials), encoding="utf-8")


def fit(samples, contrast):
    """Solve bounded changes in luminance. Penalise clipping, colour shifts and large controls."""
    import numpy as np
    from scipy.optimize import least_squares

    base, *steps = samples
    if len(steps) not in (6, 12) or len(base) == 0:
        raise ValueError("the icon needs visible samples and a complete set of probes")
    weights = np.array([.2126, .7152, .0722])
    y = base @ weights
    center = np.median(y)
    target = np.clip(center + (y - center) * contrast, 4., 244.)
    basis = (np.stack(steps, axis=-1) - base[..., None]) / STEP
    # Only score pixels that the chosen materials can change.
    used = np.max(abs(basis), axis=(1, 2)) > 1.
    if not used.any():
        raise ValueError("no visible response to the finish on the selected materials")
    basis, base, target = basis[used], base[used], target[used]
    scale = len(target) ** .5

    def error(knobs):
        rgb = base + np.einsum("ijk,k->ij", basis, knobs)
        tone = rgb @ weights
        chroma = (rgb - base) - ((rgb - base) @ weights)[:, None]
        clipping = rgb - np.clip(rgb, 0., 250.)
        return np.concatenate(((tone - target) / scale, .33 * chroma.ravel() / scale,
                               2 * clipping.ravel() / scale, 1.25 * knobs))

    repeat = len(steps) // 6
    result = least_squares(error, np.zeros(len(steps)), bounds=(LOW * repeat, HIGH * repeat))
    if not result.success:
        raise ValueError(result.message)
    return result.x.round(4).tolist()



def solve(args):
    import json
    import numpy as np
    from PIL import Image

    materials = tuple(json.loads((args.out / "materials.json").read_text(encoding="utf-8")))
    samples = []
    for i in range(13 if args.height_m else 7):
        with Image.open(args.out / f"{i}.png") as still:
            icon = item.frame(still, 1.)[0]
        small = icon.resize((32, 32), Image.Resampling.LANCZOS)
        samples.append(np.vstack([np.asarray(im, dtype=float).reshape((-1, 4))
                                  for im in (icon, small)]))
    data = np.stack(samples)
    pixels = data[:, np.min(data[:, :, 3], axis=0) > 210, :3]
    row = response(materials, fit(pixels, args.contrast), args.height_m)
    suggestion = f"finish=({row!r},)"
    (args.out / "finish.txt").write_text(suggestion + "\n", encoding="utf-8")
    print(suggestion)


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build")
    parser.add_argument("--source", type=Path, help="candidate in this bundle, defaults to the master")
    parser.add_argument("--material", action="append", help="repeat to select a group of materials")
    parser.add_argument("--height-m", type=float, help="split lit and shaded faces using pile height")
    parser.add_argument("--contrast", type=float, default=1.15)
    parser.add_argument("--out", type=Path, required=True, help="new directory in scratch")
    args = parser.parse_args(argv)
    for value in (args.height_m, args.contrast):
        if value is not None and (not isfinite(value) or value <= 0):
            parser.error("height and contrast must be finite and positive")
    return args


def main(argv):
    import os
    from scripts import background

    args = parse(argv)
    args.out.mkdir(parents=True)
    os.environ["FORGE_WORKER_LANE"] = "gpu"
    code = background.main(["--frames", str(13 if args.height_m else 7), "-b",
                            "--factory-startup", "--python-exit-code", "1", "-P",
                            str(Path(__file__).resolve()), "--", *argv])
    if not code:
        solve(args)
    return code


if __name__ == "__main__":
    if "bpy" in sys.modules:
        probes(parse(sys.argv[sys.argv.index("--") + 1:]))
    else:
        raise SystemExit(main(sys.argv[1:]))

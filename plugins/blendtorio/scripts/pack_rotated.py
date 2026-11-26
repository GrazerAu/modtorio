"""Pack a rotated sweep into its sheet pages. System Python -- needs Pillow.

    python scripts/pack_rotated.py proto_rotated_solid [--shadow-opacity 0.85]
    python scripts/pack_rotated.py <build> --plan

Reads the build module's ROTATED so the page layout comes from the same
`forge.rotated` contract the render did, then writes one or more pages per pass.
The sidecars and the wiring Lua are written by the `rotated` stage, which needs
no images to derive them. `--plan` packs nothing: it prints the derived frames,
sheet layout and sprite memory before anything is rendered.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge import rotated as rotmod  # noqa: E402


def plan(rspec: rotmod.RotatedSpec) -> str:
    """`describe` plus the calibrated compressed estimate the budget uses."""
    from forge.budget import MIB, load_calibration

    problems = rotmod.check(rspec)
    if problems:
        return "\n".join([f"{rspec.id}  (rotated) rejected:"]
                         + [f"  {p}" for p in problems])
    rates = load_calibration()["bytes_per_pixel"]
    hq = sum(row["pixels"] * (rates["shadow"] if row["pass"] == "shadow"
                              else rates["color_hq"])
             for row in rotmod.memory(rspec)["passes"])
    return "\n".join([rotmod.describe(rspec),
                      f"  memory HQ      about {hq / MIB:.1f} MiB compressed "
                      f"(provisional calibration, forge/calibration)"])


def main() -> int:
    p = argparse.ArgumentParser(prog="pack_rotated")
    p.add_argument("build", help="build id, or its module-style name")
    p.add_argument("--shadow-opacity", type=float, default=1.0)
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--dest", default=None,
                   help="write the pages here instead of beside the frames")
    p.add_argument("--directions", type=int, default=None,
                   help="override the spec's direction count. Must match the "
                        "--rotated-directions the render used, or the packer "
                        "looks for yaws nobody rendered")
    p.add_argument("--time-frames", type=int, default=None,
                   help="override an animated spec's frame count. Must match "
                        "the --rotated-time-frames the render used")
    p.add_argument("--plan", action="store_true",
                   help="print the frames, sheet layout and sprite memory the "
                        "spec will produce, and pack nothing")
    a = p.parse_args()

    mod = entities.load(a.build)
    rspec = mod.ROTATED
    if a.directions is not None:
        rspec = rspec.at_directions(a.directions)
    if a.time_frames is not None:
        rspec = rspec.at_time_frames(a.time_frames)
    if a.plan:
        print(plan(rspec))
        return 1 if rotmod.check(rspec) else 0
    from forge.sheet import pack_rotated
    pack_rotated(rspec, a.out,
                 shadow_opacity=a.shadow_opacity, dest=a.dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

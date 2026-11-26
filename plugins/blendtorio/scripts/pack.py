"""Pack rendered frames into sheets. System Python -- needs Pillow.

    python scripts/pack.py my_building [--shadow-opacity 0.85]

Reads the build module's SPEC so the grid comes from the same contract the
render did, then writes animation.png / shadow.png / glow.png next to the
frames.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.sheet import pack  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(prog="pack")
    p.add_argument("build", help="build id, or its module-style name")
    p.add_argument("--shadow-opacity", type=float, default=1.0)
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--dest", default=None,
                   help="write sheets here instead of beside the frames")
    a = p.parse_args()

    mod = entities.load(a.build)
    written = pack(
        mod.SPEC, a.out, shadow_opacity=a.shadow_opacity, dest=a.dest
    )
    if not written:
        print("[pack] nothing written -- does the spec list any passes?")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

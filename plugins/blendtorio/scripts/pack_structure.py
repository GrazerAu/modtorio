"""Pack a `structure` sheet. System Python -- needs Pillow.

    python scripts/pack_structure.py test_structure

Reads the build module's STRUCTURE so the grid comes from the same
`forge.structure` contract the render did, then writes either one 4-way sheet
(underground-belt) or one PNG per facing plus the east/west patches (splitter),
shadow composited in.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.sheet import pack_structure  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(prog="pack_structure")
    p.add_argument("build", help="build id, or its module-style name")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--dest", default=None,
                   help="write the sheet here instead of beside the frames")
    a = p.parse_args()

    mod = entities.load(a.build)
    pack_structure(mod.STRUCTURE, a.out,
                   dest=a.dest,
                   shadow_elevation_deg=mod.SPEC.shadow_sun_elevation_deg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

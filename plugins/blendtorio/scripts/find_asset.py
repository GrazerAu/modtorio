"""Find existing Forge generators, parts, materials and library models before making another.

    python scripts/find_asset.py "raked timber support"
    python scripts/find_asset.py --json "procedural brick texture"
    python scripts/find_asset.py --export-json out/forge-assets.json

A thin shim: the search lives in `forge.catalog` (`cli`).
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge.catalog import cli  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(cli())

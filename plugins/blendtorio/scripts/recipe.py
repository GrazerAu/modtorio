"""Find the repo's preferred way to build something.

    python scripts/recipe.py search "masonry course"
    python scripts/recipe.py show construction/masonry-course
    python scripts/recipe.py list --kind construction
    python scripts/recipe.py check          # lint the corpus

A thin shim: the commands live in `forge.recipes` (`cli`). An empty search result is a real
answer: the repo has not written down a method, so freeform construction is the honest path.
`check` exits 1 if any recipe claims more than it has checked, so it can be wired into a gate.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge.recipes import cli  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(cli())

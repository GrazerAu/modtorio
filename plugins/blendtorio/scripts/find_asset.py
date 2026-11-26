"""Find existing Forge generators, parts and materials before making another.

    python scripts/find_asset.py "raked timber support"
    python scripts/find_asset.py --json "procedural brick texture"
    python scripts/find_asset.py --export-json out/forge-assets.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge.catalog import assets, export_json, export_markdown, search  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="?", help="plain-language asset need")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--json", action="store_true", help="machine-readable results")
    parser.add_argument("--export-json", type=Path, metavar="PATH")
    parser.add_argument("--export-md", type=Path, metavar="PATH")
    args = parser.parse_args()

    inventory = assets()
    if args.export_json:
        args.export_json.parent.mkdir(parents=True, exist_ok=True)
        export_json(args.export_json, inventory)
        print(f"[assets] wrote {len(inventory)} records to {args.export_json}")
    if args.export_md:
        args.export_md.parent.mkdir(parents=True, exist_ok=True)
        export_markdown(args.export_md, inventory)
        print(f"[assets] wrote {len(inventory)} records to {args.export_md}")
    if args.query:
        matches = search(args.query, inventory, limit=args.limit)
        if args.json:
            print(json.dumps([
                {"score": score, **asset.to_dict()} for score, asset in matches
            ], indent=2))
        else:
            print(f"[assets] {len(matches)} matches for {args.query!r}")
            for score, asset in matches:
                examples = ", ".join(asset.usage[:3]) or "no current consumer"
                print(f"\n{score:>3}  {asset.module}.{asset.signature}")
                print(f"     {asset.summary or '(no docstring)'}")
                print(f"     {asset.source}:{asset.line}; used: {examples}")
        return 0 if matches else 1
    if not (args.export_json or args.export_md):
        parser.error("provide a query or an export option")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

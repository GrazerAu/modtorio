"""Icon-consequence handoff gate.

    python scripts/icon_handoff.py check my_building
    python scripts/icon_handoff.py check my_building --out out

A build's receipt must carry an `icon_handoff` entry (`forge/workflow.py`:
`icon_handoff_entry`) naming the deterministic `entity_art_hash` a consumer's
icon-freshness audit compares against, plus the consumer icon and
tech-companion paths this build's sheets can make stale. `check` fails when
the entry is missing, incomplete, or stale against the sheets actually on
disk -- so a build that replaced an entity's sheets cannot hand off a receipt
that is silent about the icon consequence.

Exit 0: the entry is present, complete, and its hash matches the sheets on
disk. Exit 1: the receipt is missing, the entry is missing or incomplete, or
the recorded hash is stale.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.workflow import delivery_paths, entity_art_hash, read_receipt  # noqa: E402

REQUIRED_KEYS = (
    "entity_art_hash",
    "entity_art_hash_algorithm",
    "consumer_icon_regeneration_required",
)


def cmd_check(args: argparse.Namespace) -> int:
    adapter = entities.load(args.build)
    spec = adapter.SPEC
    out = Path(args.out)
    receipt = read_receipt(spec, out)
    if receipt is None:
        print(f"[icon-handoff] {spec.id}: FAIL - no valid build receipt; "
              f"run `forge run {args.build}` first")
        return 1

    config = getattr(adapter, "STATE_EXPORT", None)
    if config is not None or "state_export" in receipt:
        from forge import state_export
        if not config or not state_export.current(
                args.build, spec, config, out / spec.id, receipt.get("state_export")):
            print(f"[icon-handoff] {spec.id}: FAIL - missing or stale state export")
            return 1
    handoff = receipt.get("icon_handoff")
    if not handoff:
        print(f"[icon-handoff] {spec.id}: FAIL - receipt has no icon_handoff "
              f"entry. Every build's packed sheets are a possible consumer "
              f"icon source; forge/workflow.py:write_receipt must record "
              f"one (forge/workflow.py:icon_handoff_entry).")
        return 1

    missing = [key for key in REQUIRED_KEYS if not handoff.get(key)]
    if missing:
        print(f"[icon-handoff] {spec.id}: FAIL - icon_handoff is missing "
              f"{missing}")
        return 1

    current = entity_art_hash(spec, delivery_paths(spec, out, receipt))
    recorded = handoff["entity_art_hash"]
    if recorded != current:
        print(f"[icon-handoff] {spec.id}: FAIL - recorded entity_art_hash "
              f"{recorded[:12]} does not match the sheets on disk "
              f"({current[:12]}); rerun the receipt after packing "
              f"(`forge run {args.build}`).")
        return 1

    print(f"[icon-handoff] {spec.id}: OK - entity_art_hash {current[:12]} is "
          f"fresh. Regenerate on the consumer side if bespoke: "
          f"{handoff['consumer_icon_regeneration_required']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("check", help="the receipt carries a fresh icon_handoff entry")
    pc.add_argument("build")
    pc.add_argument("--out", default=str(paths.out_dir()))
    pc.set_defaults(func=cmd_check)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

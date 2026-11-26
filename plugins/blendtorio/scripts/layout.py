"""Check that every engine file is owned and reached by a capability (forge/capabilities.toml).

    python scripts/layout.py              errors, pending moves, C8 builder counts
    python scripts/layout.py --builders   every builder with its users
    python scripts/layout.py --pending    every pending file
    python scripts/layout.py --json

Exits 1 on an ERROR: a file in no owned location, a file no capability declares or imports, a
register pattern that matches nothing, a file two capabilities declare, or a capability missing a
field. PENDING files (leaving the engine in phase 2, 3.3 or 4.3) and C8 builder flags are reported
and never fail the run.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import layout  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true")
    p.add_argument("--builders", action="store_true", help="list every C8 builder")
    p.add_argument("--pending", action="store_true", help="list every pending file")
    p.add_argument("--root", type=Path, default=layout.ROOT,
                   help="check another tree, with its own forge/capabilities.toml")
    args = p.parse_args(argv)

    report = layout.check(args.root)
    errors = report.errors
    if args.json:
        print(json.dumps({
            "findings": [f.__dict__ for f in report.findings],
            "builders": [{"module": b.module, "name": b.name, "builds": len(b.builds),
                          "engine": len(b.engine), "recorded_failure": b.recorded_failure,
                          "flagged": b.flagged} for b in report.builders],
            "module_users": {m: {k: len(v) for k, v in u.items()}
                             for m, u in report.module_users.items()},
        }, indent=2))
        return 1 if errors else 0

    for f in errors:
        print(f"[ERROR] {f.check}: {f.where}\n        {f.message}")
    for f in report.findings:
        if f.severity == layout.NOTE:
            print(f"[NOTE] {f.check}: {f.where}\n        {f.message}")

    kinds = Counter(row.get("kind", "pending") for row in report.pending.values())
    print(f"[layout] pending, reported not failed: {len(report.pending)} file(s) "
          + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
    if args.pending:
        for path, row in sorted(report.pending.items()):
            print(f"    {row.get('kind', ''):<12} {row.get('until', ''):<4} {path}")

    per_cap = Counter(c for caps in report.reached.values() for c in caps)
    print("[layout] files reached per capability: "
          + ", ".join(f"{c} {per_cap[c]}" for c in sorted(per_cap, key=lambda c: int(c[1:]))))
    derived = sorted(f for f in report.reached if f not in report.declared
                     and f in report.location_of)
    print(f"[layout] {len(report.declared)} file(s) declared, {len(derived)} reached through "
          f"imports only")

    where = (f"the engine and the content root {report.content.as_posix()}" if report.content
             else "the engine only (no content root configured)")
    print(f"[layout] C8 builder imports over {where}:")
    for module, users in report.module_users.items():
        print(f"    {module}: {len(users['builds'])} build file(s), "
              f"{len(users['engine'])} engine module(s)")
    flagged = [b for b in report.builders if b.flagged]
    shown = report.builders if args.builders else flagged
    if shown:
        print(f"    {'builder':<34} builds engine  {'flag' if not args.builders else 'state'}")
    for b in shown:
        state = ("flagged: below two users, no recorded failure" if b.flagged
                 else "kept: recorded failure" if b.recorded_failure and b.users < 2
                 else f"kept: helper of {', '.join(b.internal)}" if b.users < 2 else "kept")
        print(f"    {b.module.rsplit('/', 1)[-1][:-3] + '.' + b.name:<34} "
              f"{len(b.builds):>6} {len(b.engine):>6}  {state}")
    print(f"    {len(flagged)} of {len(report.builders)} builder(s) flagged for review")

    print(f"\n[layout] {len(errors)} error(s), {len(report.pending)} pending, "
          f"{len(flagged)} builder flag(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Check the invariants six phases of refactor established.

    python scripts/health.py
    python scripts/health.py --json

Exits 1 on an ERROR, 0 on warnings alone.

**ERROR** is something simply wrong: a route to a file that is not there, an
anchor naming no heading, an evidence entry claiming a state whose promise it
does not keep, a style number living outside its owner, a gate list restated in
skill prose.

A skill file over 12,000 characters (C1), a reference-to-reference link, and a
reference no job core links (C3) are errors too. Nothing is grandfathered.
`scripts/publish_plugin.py` runs these checks and refuses on any error.

**WARN** is a reference restating what an owner holds: a gate list or the style band
in prose. It does not fail the run.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import health  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--json", action="store_true")
    args = p.parse_args()

    findings = health.run()
    if args.json:
        print(json.dumps([f.__dict__ for f in findings], indent=2))
        return 1 if health.errors(findings) else 0

    by_check: dict[str, list[health.Finding]] = {}
    for finding in findings:
        by_check.setdefault(finding.check, []).append(finding)

    for check, rows in sorted(by_check.items()):
        severity = rows[0].severity
        print(f"[{severity}] {check}: {len(rows)}")
        for row in rows:
            print(f"    {row.where}")
            print(f"        {row.message}")

    errors = health.errors(findings)
    warnings = [f for f in findings if f.severity == health.WARN]
    print(f"\n[health] {len(errors)} error(s), {len(warnings)} warning(s), "
          f"{len(health.CHECKS)} checks run")
    if not findings:
        print("[health] every route resolves, every anchor names a heading, "
              "every cited test exists")
    if errors:
        print("[health] each error is a claim the corpus makes and does not "
              "keep. A route that points nowhere still reads as checked.")
        return 1
    if warnings:
        print("[health] warnings are references restating an owner's data. "
              "They do not fail the run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

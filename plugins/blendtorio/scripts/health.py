"""Check Forge skill docs for broken links, stale citations, and ownership rules.

    python scripts/health.py
    python scripts/health.py --json

Exits 1 on an ERROR, 0 on warnings alone.

**ERROR** is a broken link, a missing heading anchor, a missing test citation, a
style number hardcoded in code, a gate list restated in a job skill, a
reference-to-reference link, or an unlinked reference. `scripts/publish_plugin.py`
blocks publishing on any ERROR.

**WARN** is advisory: a skill file over 12,000 characters (C1), or a reference
restating a gate list or style band. Warnings do not fail the run.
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
        print("[health] warnings are advisory (such as files past the size guideline or "
              "restated gate/style lists). They do not fail the run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

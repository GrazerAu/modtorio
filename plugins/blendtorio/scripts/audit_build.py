"""Audit Forge build source for avoidable object/material proliferation.

    python scripts/audit_build.py my_building
    python scripts/audit_build.py --all --duplicate-helpers
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge.build_audit import all_build_paths, audit, build_paths  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", nargs="?")
    parser.add_argument("--all", action="store_true", help="audit every build")
    parser.add_argument("--duplicate-helpers", action="store_true",
                        help="compare top-level helper bodies across selected files")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true",
                        help="return non-zero for warnings as well as errors")
    args = parser.parse_args()
    if args.all == bool(args.build):
        parser.error("provide exactly one BUILD or --all")

    paths = all_build_paths() if args.all else build_paths(args.build)
    findings, metrics = audit(paths, check_duplicate_helpers=args.duplicate_helpers)
    if args.json:
        print(json.dumps({
            "files": [item.to_dict() for item in metrics],
            "findings": [item.to_dict() for item in findings],
        }, indent=2))
    else:
        totals = {
            "files": len(metrics),
            "geometry_calls": sum(item.geometry_calls for item in metrics),
            "material_calls": sum(item.material_calls for item in metrics),
            "loops": sum(item.loops for item in metrics),
            "helpers": sum(item.helpers for item in metrics),
        }
        print("[audit] source metrics: " + ", ".join(
            f"{key}={value}" for key, value in totals.items()))
        for finding in findings:
            print(f"[{finding.severity}] {finding.code} "
                  f"{finding.path}:{finding.line}\n  {finding.message}\n  {finding.suggestion}")
        if not findings:
            print("[audit] no static efficiency findings")

    has_error = any(item.severity == "error" for item in findings)
    return 1 if has_error or (args.strict and findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())

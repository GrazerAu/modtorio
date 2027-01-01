"""Inventory Forge output or save a rollback copy before retirement. No deletion mode."""
from __future__ import annotations

import csv
import json
import os
import re
import stat
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from . import paths

NAME = re.compile(r"([0-9a-f]{20})(?:-attempt-([1-9][0-9]*))?")
REFERENCE = re.compile(rb"(?<![0-9a-f])([0-9a-f]{20})(?![0-9a-f])")
PREVIEW_FILES = {"blender.log", "preview.json", "fill.json", "tree.json",
                 "render-attempt.json", "finish-certified.json"}


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def inventory(root: Path, now=None, days=30, *, handoffs=(), records=()):
    """Group attempts before ranking. A gap would change Forge's next attempt lookup."""
    now = time.time() if now is None else now
    groups = {}
    references = set()
    errors = []
    newest = defaultdict(float)

    def visit(folder, parts, owner=None):
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if _linked(info):
                            errors.append(entry.path)
                            if owner:
                                owner["blocked"] = True
                            continue
                        names = (*parts, entry.name)
                        if stat.S_ISDIR(info.st_mode):
                            child = owner
                            if len(names) == 3 and parts[1] in ("review", "preview"):
                                match = NAME.fullmatch(entry.name)
                                key = match[1] if match else entry.name
                                child = groups.setdefault((*parts, key), dict(
                                    asset=parts[0], kind=parts[1], family=key, attempts=[],
                                    files=0, bytes=0, modified=0, blocked=False, records=[]))
                                child["attempts"].append(int(match[2] or 1) if match else 0)
                                child["modified"] = max(child["modified"], info.st_mtime)
                                child["records"].append((Path(entry.path), set()))
                            if child and len(names) == 4 and child["kind"] == "preview":
                                if entry.name not in ("raw", "samples"):
                                    child["blocked"] = True
                            visit(entry.path, names, child)
                            continue
                        if not stat.S_ISREG(info.st_mode):
                            errors.append(entry.path)
                            continue
                        row = owner
                        if not row:
                            asset = names[0] if parts else "."
                            row = groups.setdefault((asset, "other", ""), dict(
                                asset=asset, kind="other", family="", attempts=[],
                                files=0, bytes=0, modified=0, blocked=True, records=[]))
                        row["files"] += 1
                        row["bytes"] += info.st_size
                        row["modified"] = max(row["modified"], info.st_mtime)
                        if owner and len(names) == 4:
                            row["records"][-1][1].add(entry.name)
                        if owner and row["kind"] == "preview":
                            if not (entry.name.endswith(".png") or
                                    (len(names) == 4 and entry.name in PREVIEW_FILES) or
                                    (len(names) > 4 and entry.name in {
                                        "review-checks.json", "render-setup.json", "wiring.lua", ".absent"})):
                                row["blocked"] = True
                        if entry.name.endswith((".json", ".md", ".txt", ".lua")):
                            with open(entry.path, "rb") as stream:
                                for line in stream:
                                    for token in REFERENCE.findall(line):
                                        if token.decode() != row["family"]:
                                            references.add(token.decode())
                    except OSError as exc:
                        errors.append(str(exc))
                        if owner:
                            owner["blocked"] = True
        except OSError as exc:
            errors.append(str(exc))
            if owner:
                owner["blocked"] = True

    visit(root, ())
    for row in groups.values():
        builds, stages = set(), set()
        sources, keys = set(), set()
        source_files = []
        verified = True
        failures = 0
        for folder, files in row.pop("records"):
            if row["kind"] == "preview":
                if not ({"game.png", "preview.json"} & files) or "blender.log" not in files:
                    row["blocked"] = True
                if not row["blocked"]:
                    newest[row["asset"]] = max(newest[row["asset"]], row["modified"])
                continue
            if "findings.json" in files:
                row["blocked"] = True
            if "manifest.json" not in files:
                if ("findings.json" in files and not files.intersection({
                        "source.blend", "native-review-request.json", "verified-layers.json"})):
                    failures += 1
                row["blocked"] = True
                continue
            try:
                data = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
                build, stage = data["build"], data.get("stage", "full")
                if not isinstance(data, dict) or not isinstance(build, str) or stage not in ("full", "form"):
                    raise ValueError
                if handoffs:
                    source, key = data.get("source_sha256"), data.get("key")
                    if (not all(isinstance(v, str) and re.fullmatch("[a-fA-F0-9]{64}", v)
                                for v in (source, key)) or data.get("asset_id") != row["asset"]
                            or "source.blend" not in files):
                        verified = False
                    else:
                        source_files.append((folder / "source.blend", source.lower()))
                        sources.add(source.lower())
                        keys.add(key.lower())
                builds.add(build)
                stages.add(stage)
                if "native-review-request.json" not in files:
                    row["blocked"] = True
                else:
                    stamp = (folder / "manifest.json").stat().st_mtime
                    newest[row["asset"], build, stage] = max(newest[row["asset"], build, stage], stamp)
                    row["stamp"] = max(row.get("stamp", 0), stamp)
            except (ValueError, KeyError, TypeError, OSError):
                row["blocked"] = True
        if handoffs:
            row.update(sources=sources, source_files=source_files, keys=keys, verified=verified, failures=failures)
        row["build"] = ", ".join(sorted(builds))
        row["stage"] = ", ".join(sorted(stages))
        if len(builds) > 1 or len(stages) > 1:
            row["blocked"] = True

    for row in groups.values():
        attempts = sorted(row.pop("attempts"))
        row["folders"] = len(attempts)
        row["age_days"] = int((now - row["modified"]) // 86400)
        blocked = row.pop("blocked")
        stamp = row.pop("stamp", 0)
        if row["kind"] == "other":
            reason = "outside review and preview"
        elif attempts != list(range(1, len(attempts) + 1)) or blocked:
            reason = "unknown or incomplete"
        elif row["kind"] == "review" and stamp >= newest[row["asset"], row["build"], row["stage"]]:
            reason = "latest prepared"
        elif row["kind"] == "preview" and row["age_days"] <= (now - newest[row["asset"]]) // 86400:
            reason = "latest preview day"
        elif row["family"] in references:
            reason = "possible reference"
        elif row["age_days"] < days:
            reason = "recent"
        elif row["kind"] == "review":
            reason = "older packet, check manually"
        else:
            reason = "older preview, check handoffs"
        if handoffs and reason == "unknown or incomplete" and row["failures"] == len(attempts):
            reason = "failed review with findings"
        row["status"] = reason
        if not handoffs:
            del row["modified"]
    if handoffs:
        from .retirement import plan
        plan(groups.values(), handoffs, errors, records)
        for row in groups.values():
            for field in ("modified", "sources", "source_files", "keys", "verified", "failures"):
                del row[field]
    return sorted(groups.values(), key=lambda row: -row["bytes"]), errors


def command(args):
    root = paths.out_dir()
    if args.save_rollback or args.archive_unbound:
        from . import rollback
        if args.csv or args.retirement_plan or args.records:
            print("rollback storage is separate from inventory and retirement planning", file=sys.stderr)
            return 2
        try:
            if args.archive_unbound:
                saved = rollback.archive_unbound(args.archive_unbound)
                print(saved or "No unmatched acceptance needs recovery.")
            else:
                print(rollback.from_packet(args.save_rollback))
        except (OSError, ValueError, LookupError, TypeError, RuntimeError) as exc:
            print(f"keep the review packet: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.records and not args.retirement_plan:
        print("--records requires --retirement-plan", file=sys.stderr)
        return 2
    rows, errors = inventory(root, handoffs=args.retirement_plan, records=args.records)
    if args.csv:
        writer = csv.DictWriter(sys.stdout, fieldnames=[
            "asset", "kind", "family", "folders", "build", "stage", "age_days",
            "files", "bytes", "status"] + (["decision", "eligible", "source_sha256",
                                            "bound_visuals", "dependencies_status",
                                            "restore_verified", "hold_reasons"]
                                           if args.retirement_plan else []))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, sort_keys=True) if isinstance(v, (dict, list)) else v
                             for k, v in row.items()})
    else:
        print(f"{root} (logical sizes, read only, 30-day window)")
        totals = Counter()
        for row in rows:
            totals[row["kind"], row.get("decision", row["status"])] += row["bytes"]
        for (kind, reason), size in totals.most_common():
            print(f"{size / 2**30:9.3f} GiB  {kind:8} {reason}")
        print(f"{sum(totals.values()) / 2**30:9.3f} GiB  total")
        print("Check external references, active sessions and handoffs before retiring any family.")
    if errors:
        print(f"Incomplete scan. Skipped {len(errors)} links or unreadable paths.", file=sys.stderr)
        for message in errors[:25]:
            print(message, file=sys.stderr)
    return int(bool(errors))

"""Build a read-only retirement plan for old Forge attempts before any removal."""
from __future__ import annotations

import json
import os
import re
import stat
from functools import lru_cache
from pathlib import Path

from . import paths, rollback
from .hashing import file_sha256
from .sources import sha256

TOKEN = re.compile(rb"[a-f0-9]{20,}")
TEXT = {".json", ".md", ".txt", ".lua", ".toml", ".py", ".csv", ".cfg"}


def _records(root, errors):
    """Read reference tokens without following links or loading build scripts."""
    from .storage import _linked

    try:
        if _linked(root.lstat()):
            errors.append(str(root))
            return
        with os.scandir(root) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                path = Path(entry.path)
                if _linked(info):
                    errors.append(str(path))
                elif stat.S_ISDIR(info.st_mode):
                    if entry.name not in (".git", "__pycache__"):
                        yield from _records(path, errors)
                elif stat.S_ISREG(info.st_mode) and path.suffix.lower() in TEXT:
                    yield path
    except OSError as exc:
        errors.append(str(exc))


def _accepted(build):
    """Require matching state, accepted manifest and promoted master in the bundle."""
    base = paths.asset_dir(build).resolve()
    state = json.loads(paths.review_state(build).read_text(encoding="utf-8"))
    record = state["accepted"]
    path = paths.accepted_dir(build) / "manifest.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    master = (base / state["accepted_source"]).resolve()
    if (not master.is_relative_to(base) or master.suffix.lower() != ".blend"
            or master.is_relative_to(path.parent.resolve())
            or file_sha256(path) != record["manifest_sha256"]
            or data["key"] != record["review_key"] or data["build"] != build
            or data["source_sha256"] != record["source_sha256"]
            or sha256(master) != record["source_sha256"]):
        raise ValueError("unverified promotion")
    return data, path.stat().st_mtime


def plan(rows, handoffs, errors, records=()):
    """Annotate the inventory. This produces no executable list of paths."""
    rows = list(rows)
    content = paths.content_root()
    if not content:
        raise ValueError("a configured content root is required to verify promotions")
    refs = set()
    active = set()
    before = len(errors)
    targets = {row["family"].encode() for row in rows if row["family"]}
    for root in (content, *handoffs, *records):
        for file in _records(root, errors):
            try:
                text = file.read_bytes().lower()
            except OSError as exc:
                errors.append(str(exc))
                continue
            for token in TOKEN.findall(text):
                refs.add(token[:20].decode())
                for i in range(1, len(token) - 19):
                    if token[i:i + 20] in targets:
                        refs.add(token[i:i + 20].decode())
            if root in handoffs:
                active.update(re.findall(rb"[a-z0-9]+(?:-[a-z0-9]+)*", text.replace(b"_", b"-")))
    accepted = lru_cache(None)(_accepted)
    for row in rows:
        status = row["status"]
        reasons = []
        sources = sorted(row["sources"])
        row.update(decision="keep", eligible=False, hold_reasons=reasons,
                   source_sha256=sources[0] if len(sources) == 1 else sources or None,
                   bound_visuals=[], dependencies_status="unverified", restore_verified=False)
        if not status.startswith("older "):
            reasons.append(status)
            continue
        if len(errors) > before:
            reasons.append("incomplete reference scan")
        if row["family"] in refs:
            reasons.append("record match")
        if any(name.lower().replace("_", "-").encode() in active
               for name in (row["asset"], row["build"]) if name):
            reasons.append("handoff")
        if row["kind"] != "review":
            reasons.append("no bound review source")
        else:
            try:
                data, stamp = accepted(row["build"])
                if data["asset_id"] != row["asset"]:
                    raise ValueError
                if row["modified"] >= stamp:
                    reasons.append("no later acceptance proven")
                if data["source_sha256"].lower() in sources:
                    reasons.append("accepted source")
                if any(value[:20] in refs for value in row["sources"] | row["keys"]):
                    reasons.append("source or review key referenced")
            except (ValueError, TypeError, OSError, LookupError, AttributeError):
                reasons.append("unverified promotion")
            if not row["verified"] or len(sources) != 1 or not row["source_files"]:
                reasons.append("incomplete evidence")
            elif not reasons:
                _check_family(row, sources[0], reasons)
        if reasons:
            row["decision"] = "keep: " + reasons[0]
        elif errors:
            reasons.append("incomplete scan")
            row["decision"] = "hold until scan complete: superseded packet"
        elif "folders" not in row:
            reasons.append("missing family inventory")
            row["decision"] = "check: missing family inventory"
        else:
            row["decision"] = "check: superseded packet"
            row["eligible"] = True
    return rows


def _check_family(row, source, reasons):
    build = row["build"]
    if not rollback.verified(build, source):
        reasons.append("verify rollback first")
        return
    try:
        if any(sha256(path).lower() != expected for path, expected in row["source_files"]):
            reasons.append("changed source")
            return
        row["restore_verified"] = True
        if "folders" not in row:
            return
        proof = rollback.evidence(build, source)
        row.update(bound_visuals=proof["bound_visuals"], dependencies_status=proof["dependencies_status"])
        if proof["dependencies_status"] != "verified-empty":
            reasons.append("retain packet with external dependencies")
        if len(row["source_files"]) != row["folders"]:
            reasons.append("incomplete attempt family")
        for path, expected in row["source_files"]:
            manifest, _, pictures = rollback.packet_evidence(path.parent)
            key = manifest["key"]
            if any(v["review_key"] == key and v["mode"] != "blender"
                   and v not in proof["comparisons"] for v in proof["bound_visuals"]):
                reasons.append("game capture has no matching replay")
                break
            if (expected != source or manifest["source_sha256"].lower() != source
                    or manifest["build"] != build or key.lower() not in row["keys"]
                    or not any(v["review_key"] == key and v["mode"] == "blender"
                               for v in proof["comparisons"])):
                reasons.append("review has no matching restore")
                break
            bound = {(v["name"], v["sha256"]) for v in proof["bound_visuals"]
                     if v["review_key"] == key and v["mode"] == "blender"}
            if any((p.name, check) not in bound for p, check in pictures):
                reasons.append("unbound preview")
                break
    except rollback.INVALID:
        reasons.append("missing or changed packet evidence")

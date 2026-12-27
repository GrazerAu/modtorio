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
        row["decision"] = "keep"
        if not status.startswith("older "):
            continue
        if len(errors) > before:
            row["decision"] = "keep: incomplete reference scan"
        elif row["family"] in refs:
            row["decision"] = "keep: record match"
        elif any(name.lower().replace("_", "-").encode() in active
                 for name in (row["asset"], row["build"]) if name):
            row["decision"] = "keep: handoff"
        elif row["kind"] == "preview":
            row["decision"] = "check: superseded preview"
        else:
            try:
                data, stamp = accepted(row["build"])
                if data["asset_id"] != row["asset"]:
                    raise ValueError
                if row["modified"] >= stamp:
                    row["decision"] = "keep: no later acceptance proven"
                elif data["source_sha256"].lower() in row["sources"]:
                    row["decision"] = "keep: accepted source"
                elif any(value[:20] in refs for value in row["sources"] | row["keys"]):
                    row["decision"] = "keep: source or review key referenced"
                elif not row["verified"] or not row["sources"]:
                    row["decision"] = "keep: incomplete evidence"
                elif not all(rollback.verified(row["build"], source) for source in row["sources"]):
                    row["decision"] = "keep: verify rollback first"
                elif not row["source_files"] or any(sha256(path).lower() != expected
                                                   for path, expected in row["source_files"]):
                    row["decision"] = "keep: changed source"
                else:
                    row["decision"] = "check: superseded packet"
            except (ValueError, TypeError, OSError, LookupError):
                row["decision"] = "keep: unverified promotion"
        if errors and row["decision"].startswith("check:"):
            row["decision"] = row["decision"].replace("check:", "hold until scan complete:")

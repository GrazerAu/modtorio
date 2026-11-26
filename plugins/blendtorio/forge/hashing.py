"""File digests for identity, fingerprints and evidence.

Windows tools write text with CRLF or LF, and Git hides the difference, so text is hashed with
CRLF folded to LF. Other files are hashed as raw bytes.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

TEXT_SUFFIXES = frozenset({
    ".cfg", ".csv", ".json", ".lua", ".md", ".py", ".toml", ".txt", ".yaml", ".yml",
})


def content_bytes(path: Path) -> bytes:
    path = Path(path)
    raw = path.read_bytes()
    if path.suffix.lower() in TEXT_SUFFIXES:
        return raw.replace(b"\r\n", b"\n")
    return raw


def file_sha256(path: Path) -> str:
    return hashlib.sha256(content_bytes(path)).hexdigest()

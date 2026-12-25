"""The owner's tag on a `review.json` acceptance: `<owner's words> [owner YYYY-MM-DD]`.

An acceptance lets a build past a limit, so it needs words that say what was accepted and the date
the owner said it. The tag may carry their own words too: `[owner 2026-12-19: "as made"]`.
"""

from __future__ import annotations

import re
from datetime import date

_TAG = re.compile(r"\[owner (\d{4}-\d{2}-\d{2})[^\]]*\]\s*$")


def problem(reason: str) -> str | None:
    """Why `reason` is not the owner's acceptance, or None when it is."""
    tag = _TAG.search(reason)
    if tag is None:
        return "the declaration carries no [owner YYYY-MM-DD] tag"
    try:
        date.fromisoformat(tag[1])
    except ValueError:
        return f"the declaration's owner tag holds no real date ({tag[1]})"
    if not re.search(r"\w", reason[:tag.start()]):
        return "the declaration gives no reason before its owner tag"
    return None

"""Finish roles: each rendered part's finish, assigned by name (BRIEF C3; STANDARD-construction
section 5, "a new part gets a finish role by name").

A build that weathers by part, as the contact chamber does, names a finish per part (machined,
painted, rusted, flaking, dark and so on) through a table of `(role, name patterns)` rows, first
match wins. A part added later that no pattern matches silently takes the base finish, which is
the defect this check catches.

`forge.bl.materials.roles.assign` writes each matched part's role to its `forge_finish`
property and the role table to the scene's `forge_finish_roles`, so a saved source carries
both. `check` judges the rendered parts by name against that table: a part no pattern matches
fails, and so does one whose recorded role is not the one its name matches, since the build's
finish step has not seen it. A scene that declares no roles is not judged (`N/A`).

Standard library only, so system Python and Blender's Python both import it.
"""

from __future__ import annotations

import fnmatch
import json
import re
from collections.abc import Mapping

PART = "forge_finish"
"""Object property: the part's finish role."""
DECLARED = "forge_finish_roles"
"""Scene property: the build's role table, `[[role, [patterns]], ...]` as JSON."""

_SUFFIX = re.compile(r"\.\d+$")


def base_name(name: str) -> str:
    """`name` without Blender's duplicate suffix (`.001`)."""
    return _SUFFIX.sub("", name)


def validate(roles) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The `(role, patterns)` rows, checked: at least one row, each role a distinct non-empty
    name without a comma, each with at least one non-empty pattern."""
    rows, seen = [], set()
    for row in roles:
        if not isinstance(row, (list, tuple)) or len(row) != 2:
            raise ValueError(f"a finish role row is (role, patterns), not {row!r}")
        role, patterns = row
        if not isinstance(role, str) or not role.strip() or "," in role:
            raise ValueError(f"a finish role is a non-empty name without a comma, not {role!r}")
        if role in seen:
            raise ValueError(f"finish role {role!r} is declared twice")
        if isinstance(patterns, str):
            patterns = (patterns,)
        patterns = tuple(patterns)
        if not patterns or not all(isinstance(p, str) and p for p in patterns):
            raise ValueError(f"finish role {role!r} needs at least one name pattern")
        seen.add(role)
        rows.append((role, patterns))
    if not rows:
        raise ValueError("a finish role table needs at least one role")
    return tuple(rows)


def match(name: str, roles) -> str | None:
    """The first role whose patterns match `name` without its duplicate suffix, or None."""
    name = base_name(name)
    return next((role for role, patterns in roles
                 if any(fnmatch.fnmatchcase(name, p) for p in patterns)), None)


def dumps(roles) -> str:
    """The scene property value that declares `roles`."""
    return json.dumps([[role, list(patterns)] for role, patterns in validate(roles)])


def loads(value) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The roles a scene's `forge_finish_roles` declares; () when it holds none."""
    if not value:
        return ()
    return validate(json.loads(value))


def check(parts: Mapping[str, str | None], roles) -> dict:
    """Judge rendered `parts` (`{object name: its forge_finish or None}`) against the declared
    `roles`, `(role, patterns)` rows.

    FAIL when a part's name matches no role (`unmatched`) or its recorded role is not the one its
    name matches (`stale`: added or renamed after the finish step ran); PASS otherwise; `N/A`
    when no roles are declared, since the build does not weather by part."""
    out = {"roles": [role for role, _ in roles], "parts": len(parts), "counts": {},
           "unmatched": [], "stale": []}
    if not roles:
        return out | {"status": "N/A", "reason": "the build declares no finish roles"}
    for name, recorded in sorted(parts.items()):
        role = match(name, roles)
        if role is None:
            out["unmatched"].append(name)
            continue
        if recorded != role:
            out["stale"].append({"object": name, "role": recorded, "expected": role})
        out["counts"][role] = out["counts"].get(role, 0) + 1
    out["status"] = "FAIL" if out["unmatched"] or out["stale"] else "PASS"
    return out

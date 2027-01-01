"""Choose visible building parts for an inventory study, without changing the source model."""

from fnmatch import fnmatchcase
import math
import re


def finish_roles(study, finish):
    """Only assign surfaces defined by this tier. The icon panel is a colour override."""
    roles = study.get("surfaces", {})
    missing = set(roles) - (set(finish) - {"icon_panel"})
    if missing:
        raise ValueError(f"no tier colours for {sorted(missing)} in {study.get('tier')!r}")
    return roles


def views(study):
    """Check one family pilot. Every view uses the same build and tier."""
    rows = study["views"]
    if not rows:
        raise ValueError("supply at least one view")
    names = set()
    for view in rows:
        name = view["name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or name.lower() in names:
            raise ValueError(f"unsafe or duplicate view name: {name!r}")
        names.add(name.lower())
        if not (math.isfinite(view["yaw"]) and 0 < view["tilt"] < 90):
            raise ValueError("specify yaw and a tilt between 0 and 90 degrees")
    return rows


def select(parts, study, view):
    """Map object names to visible finish roles. Dimensions are world-space box spans.

    The size filter is opt-in. Measure the longest extent to keep narrow posts and pipes.
    The author can protect small features and name details to omit in one view.
    """
    if not parts:
        raise ValueError("no visible model geometry")
    span = max(max(size) for size in parts.values())
    limit = view.get("min_px", study.get("min_px", 0))
    if not 0 <= limit < 32:
        raise ValueError("min_px must be between 0 and 32, exclusive of 32")
    colours = study.get("surfaces", {})
    keep = study.get("keep", [])
    if not all(isinstance(group, list) and all(isinstance(p, str) for p in group) for group in
               (study.get("omit", []), view.get("omit", []), keep, *colours.values())):
        raise ValueError("part selectors must be lists of object name patterns")
    omit = [*study.get("omit", []), *view.get("omit", [])]

    def matches(name, patterns):
        return any(fnmatchcase(name, pattern) for pattern in patterns)

    visible = {}
    for name, size in parts.items():
        if not matches(name, keep) and (matches(name, omit) or max(size) * 32 < limit * span):
            continue
        roles = [role for role, patterns in colours.items() if matches(name, patterns)]
        if len(roles) > 1:
            raise ValueError(f"{name} has conflicting finish roles: {roles}")
        visible[name] = roles[0] if roles else None
    if not visible:
        raise ValueError("the study hides the whole building")
    missing = set(colours) - set(visible.values())
    if missing:
        raise ValueError(f"no visible parts for finish roles: {sorted(missing)}")
    return visible

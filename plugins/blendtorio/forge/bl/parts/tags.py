"""Construction tags: what a part is made of and what it declares about itself (BRIEF C4).

Every part helper writes one `forge_part` custom property on each object it builds:

    {"role": "strap", "material": "iron-pale", "form": "plate",
     "kind": "rivet", "dims": {"strap_w": 0.055, "strap_t": 0.028, "host_r": 0.4},
     "group": "FlangeBolts", "host": "timber/stave"}

`role` is what the part is (strap, band, board, lashing, fastener, ...); `kind` names the fastener
kind of a fastener; `dims` are its sizes under their rule keys (the material files'
`[construction.<form>]` tables) plus
`host_r`, the radius of the pipe or vessel it sits on; `group` joins the members of one bolt ring,
peg pair or rivet row; `host` names the construction whose rules a part serves when its own
material's table does not hold them (an iron hoop on a coopered stave). `material` and `form` come
from the caller's `tag=(material, form)`; without them the part is unsupported coverage, which the
construction check reports instead of passing. Hand-modelled or imported geometry is tagged with
`tag()`, and the unit a solid belongs to, for the mounting check, with `unit()`.

When a build has activated its construction rules (`forge.construction.activate`), a helper
takes each unset size from the effective rules and refuses a part that breaks them, or that has no
tag. With none active it keeps its historical default sizes and only tags, so approved procedural
builds rebuild unchanged.
"""

from __future__ import annotations

from ... import construction

KEY = "forge_part"
UNIT = "forge_unit"


def _pair(tag):
    if tag is None:
        return None, None
    material, form = tag
    if not (isinstance(material, str) and material and isinstance(form, str) and form):
        raise ValueError(f"a construction tag is (material, form), not {tag!r}")
    return material, form


def size(tag, key: str, given, legacy, *, dims=None, host=None):
    """A helper's size `key`: the caller's value, else the active rules' default, else `legacy`."""
    if given is not None:
        return given
    rules = construction.active()
    if rules is None or tag is None:
        return legacy
    material, form = _pair(tag)
    found = rules.default_for(material, form, key, dims, host)
    return legacy if found is None else found


def record(name: str, tag, *, role: str, kind=None, dims=None, group=None, host=None) -> dict:
    """The `forge_part` payload for one object, as `forge.construction.check` reads it."""
    material, form = _pair(tag)
    out = {"name": name, "role": role}
    if material:
        out.update(material=material, form=form)
    if kind:
        out["kind"] = kind
    if dims:
        out["dims"] = {k: float(v) for k, v in dims.items() if v is not None}
    if group:
        out["group"] = group
    if host:
        out["host"] = list(_pair(host))
    return out


def enforce(rec: dict) -> None:
    """Raise when active rules refuse this record; nothing when no rules are active."""
    rules = construction.active()
    if rules is None:
        return
    if not rec.get("material"):
        raise ValueError(f"{rec['name']}: construction rules are active, so this {rec['role']} "
                         f"needs tag=(material, form)")
    problems = rules.problems(rec)
    if problems:
        raise ValueError(f"{rec['name']}: refused by the construction rules: " + "; ".join(
            f"{p['rule']} found {p['found']!r}, expected {p['expected']!r} ({p['origin']})"
            for p in problems))


def enforce_group(name: str, tag, kind: str, count: int, *, dims=None, host=None) -> None:
    """Raise when active rules refuse a fastener group of `count` members."""
    rules = construction.active()
    if rules is None or tag is None:
        return
    material, form = _pair(tag)
    tables = [(material, form)] + ([_pair(host)] if host else [])
    rule = rules.rule_for(f"{kind}_count", tables)
    if rule is None:
        return
    verdict = construction.judge(f"{kind}_count", rules.value(rule, name), count, dims or {}, 0.0)
    if verdict is not None and not verdict[0]:
        raise ValueError(f"{name}: refused by the construction rules: {rule} found {count}, "
                         f"expected {verdict[1]!r} ({rules.origin(rule, name)})")


def write(obs, tag, *, role: str, kind=None, dims=None, group=None, host=None):
    """Tag each object in `obs` and enforce the active rules on it. Returns `obs`."""
    for ob in obs:
        rec = record(ob.name, tag, role=role, kind=kind, dims=dims, group=group, host=host)
        enforce(rec)
        payload = {k: v for k, v in rec.items() if k != "name"}
        if "host" in payload:
            payload["host"] = "/".join(payload["host"])  # an ID property holds no string list
        ob[KEY] = payload
    return obs


def tag(obs, material: str, form: str, *, role: str, kind=None, dims=None, group=None,
        host=None):
    """Tag hand-modelled or imported objects, which no helper built."""
    return write(list(obs), (material, form), role=role, kind=kind, dims=dims, group=group,
                 host=host)


def unit(obs, name: str):
    """Mark `obs` as belonging to unit `name`: one vessel, machine or engine."""
    for ob in obs:
        ob[UNIT] = name
    return obs


def read(ob) -> dict:
    """An object's record for `forge.construction.check`: its tag, or just its name."""
    raw = ob.get(KEY)
    out = {"name": ob.name}
    if raw is None:
        return out
    data = raw.to_dict() if hasattr(raw, "to_dict") else dict(raw)
    out.update(data)
    if "host" in out:
        out["host"] = out["host"].split("/")
    return out

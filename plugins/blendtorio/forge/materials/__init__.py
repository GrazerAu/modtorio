"""The material library (BRIEF C3, STANDARD-materials.md): one TOML file per material.

`forge/materials/<id>.toml` holds everything about one material: its look, the wear layers it
takes and, per form, its construction rules (STANDARD-construction.md section 2). The family it
names has a schema, `schema/<family>.toml`, that maps each look and wear key onto an input of the
family's shader group `FORGE_<Family>` (`forge.bl.materials.<family>`) and gives its kind, range
and default. `schema/layers.toml` is the wear-layer contract every family shares: each layer's
physical cause, its placement and the mask that carries it.

This module reads and checks files; it imports nothing Blender's Python or system Python lacks.
`get(id)` returns a checked record and `sockets(record)` the input values its family group takes,
so a build and the schema test read one mapping.

Construction tables are open here: `[construction.<form>]` may hold any keys. Their rules and
check belong to the construction capability (C4).
"""

from __future__ import annotations

import re
import tomllib
from functools import lru_cache
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent
SCHEMAS = LIBRARY / "schema"
LAYERS = SCHEMAS / "layers.toml"

ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
FORM = re.compile(r"[a-z][a-z0-9_]*")
STATUSES = ("draft", "approved")
SECTIONS = ("look", "wear")
TOP = ("id", "family", "status", "source", "look", "wear", "construction")
REQUIRED_TOP = ("id", "family", "status", "source", "look")
KINDS = ("rgb", "float", "choice")
FIELD_KEYS = {"kind", "socket", "node", "input", "required", "default", "min", "max",
              "choices", "doc"}
SCHEMA_TOP = {"family", "group", "doc", "layers", "masks", "look", "wear"}
BAND = "tone_band"
"""`[look] tone_band`: the accepted swatch's luminance band (M8), `[]` until the owner accepts."""


class MaterialError(ValueError):
    """A material id that does not exist, or a file or schema that fails its check."""


# ------------------------------------------------------------------------------------ reading

def _toml(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


@lru_cache(maxsize=None)
def layers() -> dict[str, dict]:
    """The shared wear-layer contract: layer -> {cause, placement, mask, source, status}."""
    return _toml(LAYERS)["layer"]


def families() -> list[str]:
    return sorted(p.stem for p in SCHEMAS.glob("*.toml") if p != LAYERS)


@lru_cache(maxsize=None)
def schema(family: str) -> dict:
    path = SCHEMAS / f"{family}.toml"
    if family not in families():
        raise MaterialError(f"no material family {family!r}; families: {', '.join(families())}")
    data = _toml(path)
    problems = schema_problems(data, family)
    if problems:
        raise MaterialError(f"{path.name}: " + "; ".join(problems))
    return data


def ids(root: Path = LIBRARY) -> list[str]:
    return sorted(p.stem for p in root.glob("*.toml"))


def path(material_id: str, root: Path = LIBRARY) -> Path:
    return root / f"{material_id}.toml"


def read(material_id: str, root: Path = LIBRARY) -> dict:
    file = path(material_id, root)
    if not file.is_file():
        raise MaterialError(f"no material {material_id!r} in {root}")
    return _toml(file)


def get(material_id: str, root: Path = LIBRARY) -> dict:
    """The checked record of `material_id`; raises `MaterialError` naming every problem."""
    record = read(material_id, root)
    problems = record_problems(record, material_id)
    if problems:
        raise MaterialError(f"{material_id}.toml: " + "; ".join(problems))
    return record


# -------------------------------------------------------------------------------- the schemas

def fields(family_schema: dict) -> dict[str, tuple[str, dict]]:
    """key -> (section, field) over the schema's look and wear tables."""
    out: dict[str, tuple[str, dict]] = {}
    for section in SECTIONS:
        for key, spec in family_schema.get(section, {}).items():
            out[key] = (section, spec)
    return out


def _value_problem(spec: dict, value, where: str) -> str | None:
    kind = spec.get("kind")
    if kind == "rgb":
        if (not isinstance(value, list) or len(value) != 3
                or not all(isinstance(c, (int, float)) and not isinstance(c, bool) for c in value)):
            return f"{where} must be three numbers (linear RGB)"
        if not all(0.0 <= c <= 1.0 for c in value):
            return f"{where} {value} has a component outside 0 to 1"
    elif kind == "float":
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return f"{where} must be a number"
        low, high = spec.get("min", float("-inf")), spec.get("max", float("inf"))
        if not low <= value <= high:
            return f"{where} {value} is outside {low} to {high}"
    elif kind == "choice":
        if value not in spec.get("choices", {}):
            return f"{where} {value!r} is not one of {', '.join(spec.get('choices', {}))}"
    return None


def schema_problems(data: dict, family: str) -> list[str]:
    """What is wrong with a family schema: its own shape, its fields and its layers."""
    out = []
    if data.get("family") != family:
        out.append(f"family {data.get('family')!r} is not the file name {family!r}")
    if data.get("group") != f"FORGE_{family.title()}":
        out.append(f"group {data.get('group')!r} is not FORGE_{family.title()}")
    out += [f"unknown key {k!r}" for k in sorted(set(data) - SCHEMA_TOP)]
    contract = layers()
    masks = data.get("masks", [])
    for layer in data.get("layers", []):
        if layer not in contract:
            out.append(f"layer {layer!r} is not in layers.toml")
        elif family not in contract[layer]["families"]:
            out.append(f"layer {layer!r} is not assigned to {family} (layers.toml families)")
        elif contract[layer]["mask"] and contract[layer]["mask"] not in masks:
            out.append(f"layer {layer!r} needs mask {contract[layer]['mask']!r} in masks")
    seen: dict[str, str] = {}
    for section in SECTIONS:
        for key, spec in data.get(section, {}).items():
            where = f"{section}.{key}"
            if not isinstance(spec, dict):
                out.append(f"{where} is not a table")
                continue
            out += [f"{where}: unknown field {k!r}" for k in sorted(set(spec) - FIELD_KEYS)]
            kind = spec.get("kind")
            if kind not in KINDS:
                out.append(f"{where}: kind {kind!r} is not one of {', '.join(KINDS)}")
                continue
            if key == BAND:
                out.append(f"{where}: {BAND} is common to every family")
            targets = []
            if kind == "choice":
                choices = spec.get("choices")
                if not isinstance(choices, dict) or not choices:
                    out.append(f"{where}: a choice needs choices")
                    choices = {}
                for name, values in choices.items():
                    if not isinstance(values, dict):
                        out.append(f"{where}.choices.{name} is not a table of socket values")
                        continue
                    targets += [s for s in values if s not in targets]
            elif "node" in spec:
                if "input" not in spec:
                    out.append(f"{where}: a node field needs an input")
                targets.append(f"{spec['node']}:{spec.get('input')}")
            elif not isinstance(spec.get("socket"), str):
                out.append(f"{where}: needs a socket")
            else:
                targets.append(spec["socket"])
            for target in targets:
                if target in seen:
                    out.append(f"{where} and {seen[target]} both set {target!r}")
                seen[target] = where
            if spec.get("required"):
                if "default" in spec:
                    out.append(f"{where}: a required field has no default")
            elif "default" not in spec:
                out.append(f"{where}: an optional field needs a default")
            else:
                problem = _value_problem(spec, spec["default"], f"{where} default")
                if problem:
                    out.append(problem)
    return out


# ---------------------------------------------------------------------------------- the files

def record_problems(record: dict, stem: str | None = None) -> list[str]:
    """What is wrong with one material record against the common rules and its family schema."""
    out = []
    out += [f"unknown key {k!r}" for k in sorted(set(record) - set(TOP))]
    out += [f"missing {k!r}" for k in REQUIRED_TOP if k not in record]
    material_id = record.get("id")
    if not isinstance(material_id, str) or not ID.fullmatch(material_id):
        out.append(f"id {material_id!r} is not lower-case words joined by hyphens")
    elif stem is not None and material_id != stem:
        out.append(f"id {material_id!r} is not the file name {stem!r}")
    if record.get("status") not in STATUSES:
        out.append(f"status {record.get('status')!r} is not one of {', '.join(STATUSES)}")
    if not isinstance(record.get("source"), str) or not record.get("source", "").strip():
        out.append("source must name where the values came from")
    family = record.get("family")
    if family not in families():
        out.append(f"family {family!r} is not one of {', '.join(families())}")
        return out
    family_schema = schema(family)
    known = fields(family_schema)
    tables = {}
    for section in SECTIONS:
        table = record.get(section, {})
        if not isinstance(table, dict):
            out.append(f"[{section}] is not a table")
            table = {}
        tables[section] = table
        for key, value in table.items():
            if section == "look" and key == BAND:
                continue
            if key not in known or known[key][0] != section:
                out.append(f"{section}.{key} is not a {family} {section} key")
                continue
            problem = _value_problem(known[key][1], value, f"{section}.{key}")
            if problem:
                out.append(problem)
    for key, (section, spec) in known.items():
        if spec.get("required") and key not in tables[section]:
            out.append(f"missing required {section}.{key}")
    band = tables["look"].get(BAND, [])
    if band != [] and not (isinstance(band, list) and len(band) == 2
                           and all(isinstance(v, (int, float)) for v in band)
                           and 0 <= band[0] <= band[1] <= 255):
        out.append(f"look.{BAND} {band!r} must be [] or [low, high] luminance levels in 0 to 255")
    if record.get("status") == "approved" and band == []:
        out.append(f"an approved material records its accepted swatch's look.{BAND}")
    construction = record.get("construction", {})
    if not isinstance(construction, dict):
        out.append("[construction] is not a table of forms")
    else:
        for form, rules in construction.items():
            if not FORM.fullmatch(form):
                out.append(f"construction.{form} is not a lower-case form name")
            if not isinstance(rules, dict):
                out.append(f"construction.{form} is not a table")
    return out


def library_problems(root: Path = LIBRARY) -> dict[str, list[str]]:
    """file name -> problems, over every schema and every material file; clean files omitted."""
    out = {}
    for family in families():
        problems = schema_problems(_toml(SCHEMAS / f"{family}.toml"), family)
        if problems:
            out[f"schema/{family}.toml"] = problems
    for material_id in ids(root):
        try:
            problems = record_problems(read(material_id, root), material_id)
        except (tomllib.TOMLDecodeError, MaterialError) as error:
            problems = [str(error)]
        if problems:
            out[f"{material_id}.toml"] = problems
    return out


# ------------------------------------------------------------------------------- the mapping

def sockets(record: dict, overrides: dict | None = None) -> dict[str, dict]:
    """The family group's input values for `record`, defaults filled.

    Returns `{"group": {socket: value}, "nodes": {node: {input: value}}}`. A choice expands to
    the socket values its choice names. `overrides` are look or wear keys set inline by one
    build (STANDARD-materials section 2); an unknown key raises.
    """
    family_schema = schema(record["family"])
    known = fields(family_schema)
    overrides = dict(overrides or {})
    unknown = sorted(set(overrides) - set(known))
    if unknown:
        raise MaterialError(f"{record['id']}: {', '.join(unknown)} not {record['family']} keys")
    group: dict[str, object] = {}
    nodes: dict[str, dict[str, object]] = {}
    for key, (section, spec) in known.items():
        value = overrides.get(key, record.get(section, {}).get(key, spec.get("default")))
        if value is None:
            raise MaterialError(f"{record['id']}: missing required {section}.{key}")
        problem = _value_problem(spec, value, f"{section}.{key}")
        if problem:
            raise MaterialError(f"{record['id']}: {problem}")
        if spec["kind"] == "choice":
            for socket, setting in spec["choices"][value].items():
                group[socket] = tuple(setting) if isinstance(setting, list) else setting
        elif "node" in spec:
            nodes.setdefault(spec["node"], {})[spec["input"]] = (
                tuple(value) if isinstance(value, list) else value)
        else:
            group[spec["socket"]] = tuple(value) if isinstance(value, list) else value
    return {"group": group, "nodes": nodes}


def band(record: dict) -> tuple[float, float] | None:
    values = record.get("look", {}).get(BAND, [])
    return (float(values[0]), float(values[1])) if values else None


def catalog(root: Path = LIBRARY) -> list[dict]:
    """One row per material: id, family, status, source and recorded tone band."""
    rows = []
    for material_id in ids(root):
        record = read(material_id, root)
        rows.append({"id": material_id, "family": record.get("family"),
                     "status": record.get("status"), "source": record.get("source"),
                     "tone_band": record.get("look", {}).get(BAND, [])})
    return rows

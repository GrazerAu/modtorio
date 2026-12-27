"""Resolve the shared material library and an optional project's materials.toml in system Python.

A build consumes the resolved classes. The catalog and index use the same rows to report
where each finish comes from, which names a project hides and which additions repeat Core.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import tomllib

from . import paths

CORE_SPEC = Path(__file__).resolve().parents[1] / "library" / "core" / "materials-spec.json"
_NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*")
_FIELDS = {"schema", "extends", "core_version", "prefix", "version", "default",
           "override", "add", "hide", "sets"}


def _name(value, where: str) -> str:
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ValueError(f"{where}: invalid name {value!r}")
    return value


def _material_id(value: str) -> tuple[str, str]:
    if isinstance(value, str) and value.count(".") == 1:
        cls, variant = value.split(".")
        return _name(cls, "class"), _name(variant, "variant")
    raise ValueError(f"expected class.variant, got {value!r}")


def _table(value, where: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a table")
    return value


def _fields(table: dict, allowed: set[str], where: str) -> None:
    unknown = table.keys() - allowed
    if unknown:
        raise ValueError(f"{where}: unknown fields {sorted(unknown)}")


def _version(value, where: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{where} must be a positive integer")
    return value


def _validate_classes(classes: dict) -> None:
    if not classes:
        raise ValueError("Core classes are missing")
    for cls, entry in classes.items():
        _name(cls, "material class")
        variants = _table(_table(entry, cls).get("variants"), f"{cls} variants")
        default = entry.setdefault("default", None)
        if not variants or (default is not None and _name(default, cls) not in variants):
            raise ValueError(f"{cls}: missing variants or unknown default")
        for variant, row in variants.items():
            _name(variant, "variant")
            key = f"{cls}.{variant}"
            _name(_table(row, key).get("method"), f"{key} method")
            _table(row.setdefault("args", {}), f"{key} args")
            if not isinstance(row.get("palette", ""), str):
                raise ValueError(f"{key}: palette must be a string")


def load_core_spec() -> dict:
    """Read a fresh table so edits in a Blender session cannot leak between projects."""
    spec = json.loads(CORE_SPEC.read_text(encoding="utf-8"))
    _table(spec, "Core spec")
    _table(spec.get("engine_common"), "Core engine_common")
    if type(spec.get("schema")) is not int or spec["schema"] != 1:
        raise ValueError("Core materials need schema 1")
    if _version(spec.get("version"), "Core version") >= 1000:
        raise ValueError("Core version must fit in the last three digits of a receipt version")
    classes = _table(spec.get("classes"), "Core classes")
    _validate_classes(classes)
    extra = json.loads(CORE_SPEC.with_name("extra-materials.json").read_text(encoding="utf-8"))
    for cls, row in _table(_table(extra, "extra spec").get("classes"), "extra classes").items():
        _table(row, f"extra class {cls}")
        if cls not in classes:
            classes[cls] = row
            continue
        variants = classes[cls]["variants"]
        additions = _table(row.get("variants"), f"{cls} variants")
        default = classes[cls].get("default")
        if variants.keys() & additions.keys() or row.get("default", default) != default:
            raise ValueError(f"{cls}: extra finishes cannot replace Core variants or defaults")
        variants.update(additions)
    _validate_classes(classes)
    return spec


def core_version() -> int:
    return load_core_spec()["version"]


def core_classes() -> tuple[str, ...]:
    return tuple(sorted(load_core_spec()["classes"]))


def core_variants(cls: str) -> tuple[str, ...]:
    classes = load_core_spec()["classes"]
    if cls not in classes:
        raise ValueError(f"unknown Core class {cls!r}, choose from {sorted(classes)}")
    return tuple(sorted(classes[cls]["variants"]))


def load_project_toml(project_dir: Path) -> dict | None:
    """Read a project's optional declaration. Effective names are checked during resolution."""
    file = Path(project_dir) / "materials.toml"
    if not file.is_file():
        return None
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{file}: {exc}") from exc
    _fields(data, _FIELDS, str(file))
    if type(data.get("schema")) is not int or data["schema"] != 1:
        raise ValueError(f"{file}: expected schema = 1")
    if data.get("extends", "core") not in ("core", "none"):
        raise ValueError(f"{file}: extends must be 'core' or 'none'")
    _version(data.get("version"), f"{file} version")
    for name in ("default", "override", "add", "hide", "sets"):
        _table(data.get(name, {}), name)
    return data


def _signature(row: dict) -> tuple[str, str]:
    """Ignore ordering, metadata and the spelling of integral numbers in TOML and JSON."""
    def normal(value):
        if isinstance(value, dict):
            return {k: normal(v) for k, v in value.items()}
        if isinstance(value, list):
            return [normal(v) for v in value]
        return int(value) if isinstance(value, float) and value.is_integer() else value

    try:
        return row["method"], json.dumps(normal(row["args"]), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"material args must contain finite JSON values: {exc}") from exc


def _similar(a, b) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_similar(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_similar(x, y) for x, y in zip(a, b))
    if type(a) in (int, float) and type(b) in (int, float):
        limit = abs(b) * .02
        delta = abs(a - b)
        return delta <= limit or math.isclose(delta, limit, rel_tol=1e-12)
    return type(a) is type(b) and a == b


def _apply_changes(data: dict, classes: dict, core: dict, errors: list, warnings: list) -> None:
    """Apply at most one action per finish, retaining variant metadata on overrides."""
    signatures = {_signature(row): name for name, row in core.items()}
    methods = {row["method"] for row in core.values()}
    seen = set()
    for action in ("hide", "override", "add"):
        for key, value in data.get(action, {}).items():
            cls, variant = _material_id(key)
            if key in seen:
                raise ValueError(f"{key}: choose only one of hide, override or add")
            seen.add(key)
            row = {} if action == "hide" else _table(value, key)
            reason = value if action == "hide" else row.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                errors.append(f"E3: {action} {key} needs a non-empty reason")
            if action != "add" and (key not in core or cls not in classes):
                raise ValueError(f"{action} {key}: no inherited Core finish with that name")
            if action == "hide":
                entry = classes[cls]
                del entry["variants"][variant]
                if entry["default"] == variant:
                    entry["default"] = None
                continue

            args = _table(row.get("args", {}), f"{key} args")
            if not isinstance(row.get("palette", ""), str):
                raise ValueError(f"{key}: palette must be a string")
            if action == "override":
                _fields(row, {"reason", "args", "replace", "palette"}, key)
                if not isinstance(row.get("replace", False), bool):
                    raise ValueError(f"{key}: replace must be true or false")
                base = core[key]
                if not row.get("replace"):
                    args = {**base["args"], **args}
                merged = {**base, "args": args, "origin": "override", "reason": reason,
                          "palette": row.get("palette", base.get("palette", ""))}
                if _signature(merged) == _signature(base):
                    errors.append(f"E1: override {key} leaves the Core finish unchanged")
            else:
                _fields(row, {"reason", "method", "args", "palette", "moving"}, key)
                if key in core and data.get("extends", "core") == "core":
                    raise ValueError(f"{key}: use override to change an inherited finish")
                method = _name(row.get("method"), f"{key} method")
                if method not in methods:
                    raise ValueError(f"{key}: unknown method {method!r}, choose from {sorted(methods)}")
                if not isinstance(row.get("moving", True), bool):
                    raise ValueError(f"{key}: moving must be true or false")
                merged = {"palette": "", **row, "args": args, "origin": "project"}
                duplicate = signatures.get(_signature(merged))
                if duplicate:
                    errors.append(f"E2: add {key} duplicates Core {duplicate}")
                else:
                    for name, other in core.items():
                        if method == other["method"] and _similar(args, other["args"]):
                            warnings.append(f"W2: add {key} is within 2% of Core {name}")
                            break
            entry = classes.setdefault(cls, {"default": None, "variants": {}})
            entry["variants"][variant] = merged


def _sets(sets: dict, classes: dict) -> dict:
    for name, roles in sets.items():
        _name(name, "set")
        for role, key in _table(roles, f"sets.{name}").items():
            _name(role, f"sets.{name} role")
            cls, variant = _material_id(key)
            if variant not in classes.get(cls, {}).get("variants", {}):
                raise ValueError(f"sets.{name}.{role}: unknown or hidden material {key!r}")
    return sets


def _resolve(project: str | None, content_root: Path | None, errors: list, warnings: list) -> dict:
    spec = load_core_spec()
    version = spec["version"]
    classes = spec["classes"]
    core = {}
    for cls, entry in classes.items():
        for variant, row in entry["variants"].items():
            row["origin"] = "core"
            core[f"{cls}.{variant}"] = row
    spec.update(core_version=version, prefix="Core", extends="core", sets={})
    if project is None:
        return spec

    root = Path(content_root) if content_root is not None else paths.content_root()
    if root is None:
        raise ValueError("configure a content root to resolve a project material library")
    if (not isinstance(project, str) or not project or project.startswith((".", "_"))
            or any(c in project for c in "/\\:")):
        raise ValueError(f"expected a project name, got {project!r}")
    data = load_project_toml(root / project)
    if data is None:
        return spec

    requirement = data.get("core_version", f">={version},<{version + 1}")
    try:
        _, bounds = paths.engine_range({"engine": requirement})
    except ValueError as exc:
        raise ValueError(f"core_version: {exc}") from exc
    if not paths._admits(bounds, (version, 0, 0)):
        raise ValueError(f"core_version {requirement!r} excludes Core {version}")
    prefix = _name(data.get("prefix", project), "prefix")
    if prefix.casefold() == "core":
        raise ValueError("prefix Core is reserved for inherited materials")
    spec.update(extends=data.get("extends", "core"), prefix=prefix,
                version=data["version"] * 1000 + version)
    if spec["extends"] == "none":
        classes.clear()

    _apply_changes(data, classes, core, errors, warnings)
    for cls in list(classes):
        if not classes[cls]["variants"]:
            del classes[cls]
    for cls, variant in data.get("default", {}).items():
        if not isinstance(variant, str) or variant not in classes.get(cls, {}).get("variants", {}):
            raise ValueError(f"unknown or hidden default {cls}.{variant}")
        classes[cls]["default"] = variant
    spec["sets"] = _sets(data.get("sets", {}), classes)
    return spec


def resolve_project_spec(project: str | None = None, content_root: Path | None = None) -> dict:
    """Return Core or the effective project table. Invalid edits fail before a build starts."""
    errors = []
    spec = _resolve(project, content_root, errors, [])
    if errors:
        raise ValueError("; ".join(errors))
    return spec


def lint_project_materials(project: str, content_root: Path | None = None) -> tuple[list[str], list[str]]:
    """Return configuration errors and duplicate warnings for the static index."""
    errors, warnings = [], []
    try:
        _resolve(project, content_root, errors, warnings)
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    return errors, warnings


def material_sets(project: str, content_root: Path | None = None) -> dict[str, dict[str, str]]:
    """List effective project roles without loading Blender or a saved library."""
    return resolve_project_spec(project, content_root)["sets"]


def resolve_role(project: str, set_name: str, role: str, content_root: Path | None = None) -> str:
    """Return the class.variant bound to a role in a named project set."""
    sets = material_sets(project, content_root)
    if set_name not in sets:
        raise ValueError(f"unknown material set {set_name!r}, choose from {sorted(sets)}")
    if role not in sets[set_name]:
        raise ValueError(f"unknown role {role!r} in {set_name}, choose from {sorted(sets[set_name])}")
    return sets[set_name][role]

"""Static efficiency audit for Forge build source.

This catches expensive representation mistakes before Blender is launched.  It
does not pretend to know evaluated scene counts; its output deliberately labels
source estimates separately from runtime measurements.
"""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from forge import entities
from forge.catalog import ROOT, assets


GEOMETRY_NAMES = {
    item.name for item in assets(include_usage=False)
    if item.kind == "geometry"
}
MATERIAL_NAMES = {
    item.name for item in assets(include_usage=False) if item.kind == "material"
}
FRAME_NAMES = {"frame", "frames", "frame_no", "frame_index", "f"}


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    path: str
    line: int
    message: str
    suggestion: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class FileMetrics:
    path: str
    geometry_calls: int
    material_calls: int
    loops: int
    helpers: int

    def to_dict(self) -> dict:
        return asdict(self)


def _call_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _literal_range_size(node: ast.For) -> int | None:
    call = node.iter
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            and call.func.id == "range"):
        return None
    values: list[int] = []
    for arg in call.args:
        try:
            value = ast.literal_eval(arg)
        except (ValueError, TypeError):
            return None
        if not isinstance(value, int):
            return None
        values.append(value)
    try:
        return len(range(*values))
    except (TypeError, ValueError):
        return None


def _target_names(target: ast.expr) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        result: set[str] = set()
        for item in target.elts:
            result |= _target_names(item)
        return result
    return set()


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def audit_file(path: Path, *, root: Path = ROOT) -> tuple[list[Finding], FileMetrics]:
    """Audit one build module and return findings plus source-level metrics."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    rel = _relative(path, root)
    findings: list[Finding] = []
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    geometry = [call for call in calls if _call_name(call) in GEOMETRY_NAMES]
    materials = [call for call in calls if _call_name(call) in MATERIAL_NAMES]
    loops = [node for node in ast.walk(tree) if isinstance(node, (ast.For, ast.While))]
    helpers = [node for node in tree.body if isinstance(node, ast.FunctionDef)
               and node.name != "build"]

    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and node.attr == "ops"
                and isinstance(node.value, ast.Name) and node.value.id == "bpy"):
            findings.append(Finding(
                "error", "BYPASS_DATA_API", rel, node.lineno,
                "Build source uses bpy.ops, which depends on UI context.",
                "Use bmesh or the forge.bl data-API helpers."))

    # A literal repeated call is often copied geometry. Three is enough to ask;
    # this remains a warning because deliberate supports sometimes are clearer
    # as three authored calls.
    fingerprints: dict[str, list[ast.Call]] = defaultdict(list)
    for call in geometry + materials:
        fingerprints[ast.dump(call, include_attributes=False)].append(call)
    for group in fingerprints.values():
        if len(group) >= 3:
            name = _call_name(group[0]) or "call"
            findings.append(Finding(
                "warning", "REPEATED_LITERAL_CALL", rel, group[0].lineno,
                f"The identical {name} call appears {len(group)} times.",
                "Use one loop/array/instance, or one aggregate bmesh when the "
                "pieces form one surface."))

    for loop in loops:
        if not isinstance(loop, ast.For):
            continue
        body_calls = [node for node in ast.walk(loop) if isinstance(node, ast.Call)]
        geom_calls = [call for call in body_calls if _call_name(call) in GEOMETRY_NAMES]
        mat_calls = [call for call in body_calls if _call_name(call) in MATERIAL_NAMES]
        count = _literal_range_size(loop)
        targets = _target_names(loop.target)
        if geom_calls and count is not None and count >= 32:
            findings.append(Finding(
                "warning", "LARGE_OBJECT_LOOP", rel, loop.lineno,
                f"A literal loop of {count} iterations contains reusable geometry calls.",
                "Confirm this produces one aggregate mesh or instances; do not "
                "emit one independently modified object per visual unit."))
        if mat_calls:
            names = ", ".join(sorted({_call_name(call) or "material" for call in mat_calls}))
            findings.append(Finding(
                "warning", "MATERIAL_IN_LOOP", rel, loop.lineno,
                f"Material factories ({names}) run inside a loop.",
                "Create and reuse one procedural material outside the loop unless "
                "independent animated materials are required."))
        if geom_calls and targets & FRAME_NAMES:
            findings.append(Finding(
                "error", "PER_FRAME_GEOMETRY", rel, loop.lineno,
                "Geometry is created in a loop whose target is named as a frame.",
                "Build one mesh and animate transforms, drivers, modifiers or material values."))

    metrics = FileMetrics(rel, len(geometry), len(materials), len(loops), len(helpers))
    return findings, metrics


def build_paths(build: str) -> list[Path]:
    return entities.source_files(build)


def all_build_paths() -> list[Path]:
    return entities.all_source_files()


def duplicate_helpers(paths: Iterable[Path], *, root: Path = ROOT) -> list[Finding]:
    """Find exact helper bodies copied across build modules."""
    groups: dict[str, list[tuple[Path, ast.FunctionDef]]] = defaultdict(list)
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or node.name == "build":
                continue
            # Ignore the name and annotations: exact executable bodies are what
            # signal a missed promotion opportunity.
            fingerprint = ast.dump(ast.Module(body=node.body, type_ignores=[]),
                                   include_attributes=False)
            groups[fingerprint].append((path, node))
    findings: list[Finding] = []
    for copies in groups.values():
        distinct = {path for path, _node in copies}
        if len(distinct) < 2:
            continue
        locations = ", ".join(
            f"{_relative(path, root)}:{node.lineno}" for path, node in copies)
        first_path, first_node = copies[0]
        findings.append(Finding(
            "warning", "DUPLICATE_HELPER", _relative(first_path, root),
            first_node.lineno,
            f"Equivalent helper bodies exist in multiple builds: {locations}.",
            "Promote the shared shape or arithmetic into forge/bl/parts or a pure Forge module."))
    return findings


def audit(paths: Iterable[Path], *, root: Path = ROOT,
          check_duplicate_helpers: bool = False) -> tuple[list[Finding], list[FileMetrics]]:
    path_list = list(paths)
    findings: list[Finding] = []
    metrics: list[FileMetrics] = []
    for path in path_list:
        file_findings, file_metrics = audit_file(path, root=root)
        findings.extend(file_findings)
        metrics.append(file_metrics)
    if check_duplicate_helpers:
        findings.extend(duplicate_helpers(path_list, root=root))
    severity_order = {"error": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda item: (severity_order[item.severity], item.path, item.line))
    return findings, metrics

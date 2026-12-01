"""Declarative source authority for Forge builds. Pure Python; no bpy."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
from pathlib import Path
from typing import TypeAlias

PRESERVATION_MODES = ("preserve", "extend", "replace")
BLEND_LOAD_MODES = ("open-scene", "append-collection")


@dataclass(frozen=True)
class ProceduralSource:
    """Python construction retained for existing legacy builds."""

    builder: str = "build"


@dataclass(frozen=True)
class BlendSource:
    """An approved Blender master loaded without recreating its contents."""

    path: str
    expected_sha256: str
    mode: str = "open-scene"
    preservation: str = "preserve"
    scene: str | None = None
    collections: tuple[str, ...] = ()
    replace_authorization: str | None = None


@dataclass(frozen=True)
class VariantSource:
    """Named model variants selected by views."""

    variants: tuple[tuple[str, "Source"], ...]


Source: TypeAlias = ProceduralSource | BlendSource | VariantSource


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def select(source: Source, variant: str | None = None) -> Source:
    if not isinstance(source, VariantSource):
        if variant is not None:
            raise ValueError(f"view selects variant {variant!r}, but source has no variants")
        return source
    choices = dict(source.variants)
    if variant is None:
        if len(choices) != 1:
            raise ValueError("variant source requires each view to select a source variant")
        return next(iter(choices.values()))
    try:
        return choices[variant]
    except KeyError as exc:
        raise ValueError(f"unknown source variant {variant!r}; expected {tuple(choices)}") from exc


def master(source: Source) -> BlendSource | None:
    """The one saved file `source` renders: a BlendSource, or a VariantSource whose variants are
    all BlendSources pinned to one path and digest (scenes of one master). Review, preview and
    promotion work on that file; None when there is no such file."""
    if isinstance(source, BlendSource):
        return source
    if not isinstance(source, VariantSource) or not source.variants:
        return None
    children = [child for _, child in source.variants]
    if not all(isinstance(child, BlendSource) for child in children):
        return None
    first = children[0]
    if any(child.path != first.path
           or child.expected_sha256.upper() != first.expected_sha256.upper()
           for child in children[1:]):
        return None
    return first


def with_master(source: Source, path: str, expected_sha256: str | None = None) -> Source:
    """`source` with its one saved file (`master`) replaced by `path`, and its pin by
    `expected_sha256` when given; every variant keeps its own scene or collections."""
    if master(source) is None:
        raise ValueError("source does not render one saved .blend")

    def moved(child: BlendSource) -> BlendSource:
        return replace(child, path=path, expected_sha256=(
            child.expected_sha256 if expected_sha256 is None else expected_sha256))

    if isinstance(source, BlendSource):
        return moved(source)
    return replace(source, variants=tuple((name, moved(child)) for name, child in source.variants))


def blend_sources(source: Source) -> tuple[BlendSource, ...]:
    if isinstance(source, BlendSource):
        return (source,)
    if isinstance(source, ProceduralSource):
        return ()
    return tuple(item for _, child in source.variants for item in blend_sources(child))


def validate(source: Source, root: Path) -> list[str]:
    problems: list[str] = []
    if isinstance(source, ProceduralSource):
        if not source.builder.strip():
            problems.append("procedural source builder must not be empty")
        return problems
    if isinstance(source, VariantSource):
        names = [name for name, _ in source.variants]
        if not names:
            problems.append("variant source must declare at least one variant")
        if len(names) != len(set(names)):
            problems.append("variant source names must be unique")
        for name, child in source.variants:
            if not name.strip():
                problems.append("variant source name must not be empty")
            problems.extend(f"variant {name}: {p}" for p in validate(child, root))
        return problems

    if source.mode not in BLEND_LOAD_MODES:
        problems.append(f"blend source mode {source.mode!r} must be one of {BLEND_LOAD_MODES}")
    if source.preservation not in PRESERVATION_MODES:
        problems.append(
            f"blend preservation {source.preservation!r} must be one of {PRESERVATION_MODES}"
        )
    if source.mode == "append-collection" and not source.collections:
        problems.append("append-collection source must name at least one collection")
    if source.mode == "open-scene" and source.collections:
        problems.append("open-scene source must not declare collections")
    if source.mode == "append-collection" and source.scene:
        problems.append("append-collection source must not declare a scene")
    if source.preservation == "replace" and not (
        source.replace_authorization and source.replace_authorization.strip()
    ):
        problems.append("replace preservation requires explicit replace_authorization")

    path = (root / source.path).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        problems.append(f"blend source escapes repository root: {source.path}")
        return problems
    if path.suffix.lower() != ".blend":
        problems.append(f"blend source is not a .blend file: {source.path}")
    if not path.is_file():
        problems.append(f"blend source missing: {source.path}")
        return problems
    expected = source.expected_sha256.upper()
    if len(expected) != 64 or any(c not in "0123456789ABCDEF" for c in expected):
        problems.append(f"blend source expected_sha256 is invalid: {source.path}")
    else:
        actual = sha256(path)
        if actual != expected:
            problems.append(
                f"blend source digest changed: {source.path}; expected {expected}, got {actual}"
            )
    return problems


def paths(source: Source, root: Path) -> tuple[Path, ...]:
    return tuple(dict.fromkeys((root / item.path).resolve() for item in blend_sources(source)))

"""Build discovery and loading.

Builds live in bundles as `<root>/<project>/<bundle>/builds/<build-id>.py` or
a `builds/<build-id>/` package, where `<root>` is the engine's `entities/` or the
configured content root (`forge.paths.content_root`), and in
`library/calibration/builds/`. A build is named by its id (`my-vent`); the
module-style form (`my_vent`), which style packets and gate arguments use, finds
it too. Every build loads by path under a generated module name, and each
project's `_shared/` folder imports as `<project>_shared`.

Standard library only: Blender's bundled Python imports this too.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
from types import ModuleType

from . import cameras, item, paths

PREFIX = "forge_entity_"
"""Module-name prefix of every build, for callers that purge reloaded modules."""


class UnknownBuild(LookupError):
    """No build has this id or module-style name."""


@dataclass(frozen=True)
class Build:
    id: str
    module: str
    path: Path
    project: str | None
    bundle: Path | None


def _scan(folder: Path):
    """(name, path) for each module and package in a builds folder."""
    if not folder.is_dir():
        return
    for path in sorted(folder.iterdir()):
        if path.name.startswith(("_", ".")):
            continue
        if path.suffix == ".py":
            yield path.stem, path
        elif path.is_dir() and (path / "__init__.py").is_file():
            yield path.name, path


def _module_name(build_id: str) -> str:
    return PREFIX + build_id.replace("-", "_")


def index() -> dict[str, Build]:
    """Every build by id. Fails on an id that two locations both declare."""
    found: dict[str, Build] = {}

    def add(build: Build) -> None:
        if build.id in found:
            raise ValueError(f"build id {build.id!r} is declared twice: "
                             f"{found[build.id].path} and {build.path}")
        found[build.id] = build

    for project in paths._project_dirs():
        for builds in sorted(project.glob("*/builds")):
            for name, path in _scan(builds):
                add(Build(name, _module_name(name), path, project.name, builds.parent))
    for name, path in _scan(paths.library_dir() / "calibration" / "builds"):
        add(Build(name, _module_name(name), path, None, None))
    return found


def find(name: str) -> Build:
    """The build named by id, or by its module-style name."""
    builds = index()
    build = builds.get(name) or builds.get(name.replace("_", "-"))
    if build is None:
        raise UnknownBuild(f"no build named {name!r}")
    return build


def source_files(name: str) -> list[Path]:
    """Every Python file of a build: its module, or all modules of its package."""
    build = find(name)
    if build.path.is_dir():
        return sorted(build.path.rglob("*.py"))
    return [build.path]


def all_source_files() -> list[Path]:
    """Every Python file that build code lives in, helpers and shared code included."""
    files: list[Path] = []
    for project in paths._project_dirs():
        files += project.glob("*/builds/**/*.py")
        files += project.glob("_shared/**/*.py")
    files += (paths.library_dir() / "calibration" / "builds").glob("**/*.py")
    return sorted(set(files))


def adapter(name: str) -> Path:
    """The single-file module that holds a source build's pin."""
    path = find(name).path
    if path.is_dir():
        raise ValueError(f"{name} is a package; a pinned source build needs one adapter file")
    return path


def _shared_dirs() -> dict[str, Path]:
    """Each project's `_shared/` by import name. Fails when the engine and the content root
    both hold one for the same project."""
    found: dict[str, Path] = {}
    for project in paths._project_dirs():
        shared = project / "_shared"
        if not shared.is_dir():
            continue
        name = project.name.replace("-", "_") + "_shared"
        if name in found:
            raise ValueError(f"{name} is declared twice: {found[name]} and {shared}")
        found[name] = shared
    return found


def module_file(name: str, shared: dict[str, Path] | None = None) -> Path | None:
    """The engine or `_shared` file that module `name` loads from, if any.

    Static, so system Python can follow a build's imports without importing `bpy`."""
    shared = _shared_dirs() if shared is None else shared
    head, _, rest = name.partition(".")
    if head == "forge":
        base = Path(__file__).resolve().parent
    elif head in shared:
        base = shared[head]
    else:
        return None
    target = base.joinpath(*(rest.split(".") if rest else []))
    for candidate in (target / "__init__.py", target.with_suffix(".py")):
        if candidate.is_file():
            return candidate
    return None


def register_shared() -> None:
    """Import each project's `_shared/` folder as `<project>_shared`, once per process.

    `load` calls this before any build runs."""
    for name, shared in _shared_dirs().items():
        if name in sys.modules:
            continue
        init = shared / "__init__.py"
        if init.is_file():
            spec = importlib.util.spec_from_file_location(
                name, init, submodule_search_locations=[str(shared)])
        else:
            spec = importlib.machinery.ModuleSpec(name, None, is_package=True)
            spec.submodule_search_locations = [str(shared)]
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        if spec.loader is not None:
            spec.loader.exec_module(module)


def load(name: str, *, reload: bool = False) -> ModuleType:
    """Import a build. `reload` re-executes one already imported in this process.

    Each spec the module declares then carries the build's camera profile (`forge.cameras.stamp`):
    its `CAMERA`, else its project's `style.json` `camera`, else `vanilla-45`. A spec whose tilt
    disagrees with that profile raises `forge.cameras.ProfileError`."""
    build = find(name)
    register_shared()
    if build.module in sys.modules and not reload:
        return sys.modules[build.module]
    if build.path.is_dir():
        spec = importlib.util.spec_from_file_location(
            build.module, build.path / "__init__.py",
            submodule_search_locations=[str(build.path)])
    else:
        spec = importlib.util.spec_from_file_location(build.module, build.path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[build.module] = module
    try:
        spec.loader.exec_module(module)
        item.refuse_beside_entity(module, build.id)
        # The camera resolves from the build id, never from a spec (`forge.cameras`).
        cameras.stamp(module, build.id)
        from .contract import EntitySpec
        from . import gates, style

        body = getattr(module, "SPEC", None)
        if isinstance(body, EntitySpec) and build.project:
            kind = gates.declared_asset_class(build.id)
            legacy = style.consumers().get(build.project, {}).get("legacy_buildings", ())
            chamber = kind == "building" or (kind is None and build.id in legacy)
            if chamber != body.chamber_lighting:
                stamped = replace(body, chamber_lighting=chamber)
                for key, value in list(vars(module).items()):
                    if value is body:
                        setattr(module, key, stamped)
    except BaseException:
        sys.modules.pop(build.module, None)
        raise
    return module


def is_build_module(module_name: str) -> bool:
    """Whether a `sys.modules` key belongs to a build, for live-reload purges."""
    return (module_name.startswith(PREFIX)
            or module_name.split(".", 1)[0].endswith("_shared"))


def source_root(build: str | ModuleType) -> Path:
    """What a build's `BlendSource` and external-input paths are relative to."""
    if not isinstance(build, str):
        name = getattr(build, "__name__", "")
        if not name.startswith(PREFIX):
            return paths.REPO
        found = next((b for b in index().values() if b.module == name), None)
    else:
        found = find(build)
    return found.bundle if found and found.bundle else paths.REPO

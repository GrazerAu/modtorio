"""The one module that builds repository, store and content paths, and the one configuration reader.

A per-building path resolves into the bundle that the build index (`forge.entities`) gives the
build id, `<content>/<project>/<bundle>/` or the engine's `entities/<project>/<bundle>/`; never
from a spec id, which is the Factorio-facing name. A build outside any bundle (a calibration
build in `library/calibration/builds/`) has no master, review or packet folder: `asset_dir`
raises `NoBundle`. Standard library only: Blender's bundled Python imports this too.

Each root is read with this precedence: a command flag (`configure`), the environment
(`ROOTS`), the user config file (`FORGE_CONFIG`, else `%APPDATA%/Forge/config.toml`), then the
optional workspace adapter, which applies only when this engine sits in the Factorio workspace.
The exception is a workspace store: it outranks the user config for `store` and `output`.
No mutable root defaults to a path inside the engine: an installed plugin's root is replaced on
every update.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re

from . import __version__

# Every function reads REPO when called, so a test redirects the whole tree by
# patching this one name.
REPO = Path(__file__).resolve().parents[1]
# Set by tests so no run writes into the real store.
STORE: Path | None = None

ROOTS = {
    "blender": "FORGE_BLENDER",
    "factorio_data": "FORGE_FACTORIO_DATA",
    "store": "FORGE_STORE",
    "content": "FORGE_CONTENT",
    "output": "FORGE_OUTPUT",
    "mcp_config": "FORGE_MCP_CONFIG",
}
"""Each configurable root and its environment variable. `mcp_config` names the MCP host
registration that holds the live-session provider (`live_provider`)."""
TABLES = {
    "runtime": "FORGE_REVIEW_RUNTIME_ROOT",
}
"""Each per-project configuration table, keyed by content project folder, and the environment
variable that overrides every project's entry. `runtime` names a project's shipping mod folder,
which `<runtime>/` review inputs read (`runtime_root`)."""
CONFIG_ENV = "FORGE_CONFIG"
CONTENT_MANIFEST = "forge-content.toml"
CONTENT_PREFIX = "<content>/"
"""How a recorded or cited path names a file in the content root, wherever that root is."""
_TEXTURES = "textures"
"""The content root's texture-set folder; never a project."""
_CAMERAS = "cameras"
"""The content root's camera-profile folder (`forge.cameras`); never a project."""
FLAGS: dict[str, str] = {}
"""Roots given as command flags; `configure` sets them."""


class StoreUnset(RuntimeError):
    """No Forge store is configured."""


class ContentRootError(RuntimeError):
    """The configured content root is missing, unmarked or needs another engine."""


class IncompatibleEngine(ContentRootError):
    """The content root's engine range excludes this engine. The message starts with
    `incompatible-engine:`, the diagnostic name the README's compatibility section explains."""


class NoBundle(ValueError):
    """The build lives outside any bundle, so it has no master, review or packet folder."""


def configure(**roots) -> None:
    """Apply command flags. Each also goes into the environment so child processes inherit it."""
    for name, value in roots.items():
        if name not in ROOTS:
            raise KeyError(f"unknown Forge root: {name}")
        if value:
            FLAGS[name] = str(value)
            os.environ[ROOTS[name]] = str(value)


def config_file() -> Path:
    """The user config file: `FORGE_CONFIG`, else `Forge/config.toml` under `%APPDATA%`."""
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Forge" / "config.toml"


_config_cache: dict = {}


def user_config() -> dict:
    """The user config file's table, or an empty one when the file does not exist."""
    path = config_file()
    try:
        stamp = path.stat().st_mtime_ns
    except FileNotFoundError:
        return {}
    cached = _config_cache.get(path)
    if cached and cached[0] == stamp:
        return cached[1]
    import tomllib
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"unreadable Forge config {path}: {exc}") from exc
    _config_cache[path] = (stamp, data)
    return data


def workspace_root() -> Path | None:
    """The Factorio workspace holding this engine, or None for an installed engine."""
    parents = Path(__file__).resolve().parents
    if len(parents) < 4:
        return None
    root = parents[3]
    return root if (root / "WORKSPACE.json").is_file() and (root / "tooling").is_dir() else None


def _local(key: str):
    """A value from the workspace's `workspace.local.json`, and the file's path."""
    root = workspace_root()
    if root is None:
        return None, None
    config = root / "workspace.local.json"
    try:
        return json.loads(config.read_text(encoding="utf-8")).get(key), config
    except FileNotFoundError:
        return None, config


WORKSPACE_TOOLING_ID = "blender-forge"
"""This engine's id in the workspace registry, which the workspace resolver answers for."""
_engine_data: dict[Path, str] = {}
_engine_error: dict[Path, str] = {}


def _workspace_engine_data(root: Path) -> str | None:
    """The `FactorioDataDir` the workspace resolver gives this tooling id: the default engine's data
    folder, the test engine mirror's when the workspace configures one. Cached for the process once
    it resolves; a failure is kept in `_engine_error` for the caller's message."""
    if root in _engine_data:
        return _engine_data[root]
    import subprocess
    command = ["pwsh", "-NoProfile", "-NonInteractive", "-File",
               str(root / "scripts" / "resolve-workspace.ps1"),  # publish: workspace adapter
               "-WorkspaceRoot", str(root), "-ToolingId", WORKSPACE_TOOLING_ID]
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8-sig", check=False,
                              timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _engine_error[root] = f"the workspace resolver did not run: {exc}"
        return None
    try:
        answer = json.loads(done.stdout) if done.returncode == 0 else {}
    except ValueError:
        answer = {}
    value = answer.get("FactorioDataDir") if isinstance(answer, dict) else None
    if not value:
        _engine_error[root] = ((answer.get("EngineError") if isinstance(answer, dict) else None)
                               or (done.stderr or done.stdout).strip() or "the workspace resolver gave no engine")
        return None
    _engine_error.pop(root, None)
    _engine_data[root] = value
    return value


def _workspace(name: str) -> str | None:
    """The workspace adapter: roots derived from the workspace's local config, layout and resolver."""
    if name == "store":
        value, _ = _local("store_dir")
        return str(Path(value) / "_workspace" / "blender") if value else None
    if name == "factorio_data":
        root = workspace_root()
        return _workspace_engine_data(root) if root else None
    if name == "content":
        root = workspace_root()
        content = root / "shared" / "forge-content" if root else None
        return str(content) if content and content.is_dir() else None
    return None


_WORKSPACE_FIRST = ("store", "output")
"""Roots the workspace store decides ahead of the user config: `output` then falls back to the
store's out folder."""


def setting(name: str) -> tuple[str | None, str]:
    """A root's configured value and where it came from."""
    if name not in ROOTS:
        raise KeyError(f"unknown Forge root: {name}")
    if FLAGS.get(name):
        return FLAGS[name], "flag"
    value = os.environ.get(ROOTS[name])
    if value:
        return value, f"environment {ROOTS[name]}"
    if name in _WORKSPACE_FIRST:
        # The user config is machine-wide: an installed plugin's `forge setup` writes its own
        # store and output defaults there, which must not move a workspace engine's store.
        store = _workspace("store")
        if store:
            return (store, "workspace") if name == "store" else (None, "workspace store's out folder")
    value = user_config().get(name)
    if value:
        return os.path.expandvars(os.path.expanduser(str(value))), f"config {config_file()}"
    value = _workspace(name)
    if value:
        return value, "workspace"
    return None, "unset"


def runtime_root(project: str) -> Path:
    """The shipping mod folder of content project `project`: `FORGE_REVIEW_RUNTIME_ROOT`, else
    `<project> = "<mod folder>"` in the user config's `[runtime]` table. Raises ValueError naming
    both when neither is set, or when the folder is relative or missing."""
    env = TABLES["runtime"]
    value, source = os.environ.get(env), f"environment {env}"
    if not value:
        table = user_config().get("runtime", {})
        if not isinstance(table, dict):
            raise ValueError(f"[runtime] in {config_file()} must map project folders to mod folders")
        value, source = table.get(project), f"config {config_file()} [runtime] {project}"
    if not value:
        raise ValueError(f"no shipping mod folder for {project}: add {project} = \"<mod folder>\" "
                         f"under [runtime] in {config_file()}, or set {env}")
    root = Path(os.path.expandvars(os.path.expanduser(str(value))))
    if not root.is_absolute():
        raise ValueError(f"the shipping mod folder must be absolute: {value} ({source})")
    if not root.is_dir():
        raise ValueError(f"the shipping mod folder does not exist: {root} ({source})")
    return root


def mcp_registration() -> tuple[Path, str]:
    """The MCP host registration file that names the live-session provider, and where it came
    from: the configured `mcp_config`, else the engine's own `.mcp.json`. In the workspace that is
    the tooling root's project registration; in an installed plugin it is the plugin's."""
    value, source = setting("mcp_config")
    if value:
        return Path(value), source
    return REPO / ".mcp.json", "engine"


_EXPANSION = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


def expand(text: str) -> str:
    """`${VAR}` and `${VAR:-default}` from the environment, as the MCP host expands them, so the
    live tools reach the endpoint the provider process reaches."""
    return _EXPANSION.sub(lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), text)


def live_provider(server: str = "blender", path: Path | None = None) -> dict:
    """The registered live-session provider: `config`, `source`, `command`, `args` and `env`, with
    the host's variable expansion applied. `path` reads that registration file instead of the
    configured one. Raises FileNotFoundError or ValueError."""
    path, source = (Path(path), "given") if path is not None else mcp_registration()
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        entry = data["mcpServers"][server]
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{path} registers no {server!r} MCP server") from exc
    return {"config": str(path), "source": source, "server": server,
            "command": expand(str(entry.get("command", ""))),
            "args": [expand(str(arg)) for arg in entry.get("args", [])],
            "env": {key: expand(str(value)) for key, value in (entry.get("env") or {}).items()}}


def installed_blender() -> Path | None:
    """`Blender X.Y` under `%ProgramFiles%/Blender Foundation`: the series Forge supports
    (`forge.live.BLENDER_SERIES`) when it is installed, else the highest, which `forge setup`
    then reports as the wrong version. A newer Blender beside 5.2 no longer wins."""
    from .live import BLENDER_SERIES  # live imports this module

    base = os.environ.get("ProgramFiles")
    if not base:
        return None

    def version(exe: Path) -> tuple[int, ...]:
        match = re.fullmatch(r"Blender (\d+)\.(\d+)", exe.parent.name)
        return tuple(map(int, match.groups())) if match else (-1,)

    found = sorted((Path(base) / "Blender Foundation").glob("Blender */blender.exe"), key=version)
    supported = [exe for exe in found if exe.parent.name == f"Blender {BLENDER_SERIES}"]
    return (supported or found or [None])[-1]


def store() -> Path:
    """Forge's mutable data root: work, live hand-offs and, unless `output` is set, output."""
    if STORE is not None:
        return STORE
    value, _ = setting("store")
    if not value:
        raise StoreUnset("no Forge store is configured: run `forge setup`, "
                         f"set {ROOTS['store']}, or set store in {config_file()}")
    return Path(value)


def factorio_data() -> Path:
    """The game's `data` folder."""
    value, source = setting("factorio_data")
    if not value:
        root = workspace_root()
        why = f" (the workspace engine: {_engine_error[root]})" if root in _engine_error else ""
        raise FileNotFoundError("Factorio data is not configured: run "
                                f"`forge --factorio-data <dir> setup` or set {ROOTS['factorio_data']}{why}")
    data = Path(value)
    if not (data / "base").is_dir():
        raise FileNotFoundError(f"no base data in {data} ({source})")
    return data


def forge_store() -> Path:
    """Forge's part of the store; the workspace adapter maps it below the workspace store."""
    return store()


_VERSION = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+._]?[A-Za-z][0-9A-Za-z.+-]*)?")
_COMPARATOR = re.compile(r"\s*(>=|<=|==|>|<)\s*(\d+(?:\.\d+){0,2})\s*")


def _version(text: str) -> tuple[int, int, int]:
    """`MAJOR[.MINOR[.PATCH]]` as `(MAJOR, MINOR, PATCH)`, missing parts 0. A prerelease or build
    suffix (`0.3.0rc1`, `0.3.0-dev`) is dropped, so a prerelease counts as the release it leads
    to: content whose range ends below 0.3.0 refuses a 0.3.0 prerelease too."""
    match = _VERSION.fullmatch(text.strip())
    if not match:
        raise ValueError(f"not a version: {text!r}")
    return tuple(int(part or 0) for part in match.groups())


ENGINE_VERSION = _version(__version__)


def engine_range(manifest: dict) -> tuple[str, list[tuple[str, tuple[int, int, int]]]]:
    """The content root's supported engine range, as its text and its comparators.

    `engine = ">=0.2.0, <0.3.0"` names it. The range needs a lower and an upper bound, because a
    minimum alone admits every later, incompatible engine and a maximum alone every earlier one,
    and it must admit some version. A manifest with only the earlier `requires_engine = "X.Y.Z"`
    supports the series of X.Y.Z from that version on."""
    from .api import next_series

    if "engine" in manifest:
        text = str(manifest["engine"])
        rows = []
        for clause in text.split(","):
            match = _COMPARATOR.fullmatch(clause)
            if not match:
                raise ValueError(f"engine range clause {clause.strip()!r} is not OP X.Y.Z "
                                 "with OP one of >=, >, <=, <, ==")
            rows.append((match.group(1), _version(match.group(2))))
        lower = [row for row in rows if row[0] in (">=", ">", "==")]
        upper = [row for row in rows if row[0] in ("<", "<=", "==")]
        if not lower:
            raise ValueError(f"engine range {text!r} has no lower bound")
        if not upper:
            raise ValueError(f"engine range {text!r} has no upper bound")
        low = max(lower, key=lambda row: (row[1], row[0] == ">"))
        high = min(upper, key=lambda row: (row[1], row[0] != "<"))
        if low[1] > high[1] or (low[1] == high[1] and (low[0] == ">" or high[0] == "<")):
            raise ValueError(f"engine range {text!r} admits no version")
        return text, rows
    minimum = _version(str(manifest["requires_engine"]))
    upper = next_series(minimum)
    text = (f">={'.'.join(map(str, minimum))}, <{'.'.join(map(str, upper))} "
            "(from requires_engine)")
    return text, [(">=", minimum), ("<", upper)]


def _admits(rows, version: tuple[int, ...]) -> bool:
    tests = {">=": version.__ge__, ">": version.__gt__, "<=": version.__le__,
             "<": version.__lt__, "==": version.__eq__}
    return all(tests[op](bound) for op, bound in rows)


def check_content(root: Path) -> Path:
    """`root` when it is a content root whose engine range admits this engine; else
    ContentRootError, or IncompatibleEngine for a range that excludes it. Callers check this
    before any build module is imported."""
    manifest = root / CONTENT_MANIFEST
    if not root.is_dir():
        raise ContentRootError(f"content root does not exist: {root}")
    if not manifest.is_file():
        raise ContentRootError(f"not a Forge content root, no {CONTENT_MANIFEST}: {root}")
    import tomllib
    try:
        text, rows = engine_range(tomllib.loads(manifest.read_text(encoding="utf-8")))
    except (tomllib.TOMLDecodeError, KeyError, ValueError) as exc:
        raise ContentRootError(f'{manifest} needs engine = ">=X.Y.Z, <X.Y.Z": {exc}') from exc
    if not _admits(rows, ENGINE_VERSION):
        raise IncompatibleEngine(
            f"incompatible-engine: {root} supports Forge {text}; this engine is {__version__}. "
            "Run an engine in that range, or migrate the content and widen its range "
            "(README.md, Updates and compatibility).")
    return root


def content_root() -> Path | None:
    """The configured content root, checked against this engine; None when none is configured."""
    value, _ = setting("content")
    return check_content(Path(value)) if value else None


def roots() -> list[Path]:
    """Where recorded and referenced paths may live: the engine, then the content root."""
    content = content_root()
    return [REPO] + ([content] if content else [])


def within(path: Path, *bases: Path) -> bool:
    """Whether `path` resolves inside one of `bases` (default: the engine and content roots)."""
    path = Path(path).resolve()
    return any(path.is_relative_to(Path(base).resolve()) for base in (bases or roots()))


def display(path: Path) -> str:
    """A path for reports: engine-relative, `<content>/`-prefixed, else absolute (posix)."""
    path = Path(path).resolve()
    if path.is_relative_to(REPO.resolve()):
        return path.relative_to(REPO.resolve()).as_posix()
    content = content_root()
    if content and path.is_relative_to(content.resolve()):
        return "<content>/" + path.relative_to(content.resolve()).as_posix()
    return path.as_posix()


def find_reference(name: str) -> Path | None:
    """A root-relative reference (a recipe exemplar or impl): the engine's, else the content root's."""
    for root in roots():
        candidate = root / name
        if candidate.exists():
            return candidate
    return None


def _projects(root: Path | None) -> list[Path]:
    if root is None or not root.is_dir():
        return []
    return [p for p in sorted(root.iterdir()) if p.is_dir() and not p.name.startswith(("_", "."))
            and p.name not in (_TEXTURES, _CAMERAS)]


def _project_dirs():
    """Project folders in the engine's `entities/`, then in the content root."""
    return _projects(REPO / "entities") + _projects(content_root())


def _plain(name: str) -> str:
    if not name or name in (".", "..") or any(c in name for c in "/\\:"):
        raise ValueError(f"not a plain build or asset name: {name!r}")
    return name


def _study_bundle(name: str) -> Path | None:
    """A bundle folder named `name` that holds no build, such as a parked study whose authoring
    scripts find their own folder."""
    for project in _project_dirs():
        candidate = project / name
        if candidate.is_dir() and not (candidate / "builds").is_dir():
            return candidate
    return None


def bundle_dir(build: str) -> Path | None:
    """The bundle holding `build`, named by build id or module-style name, from the build index;
    None for a build outside any bundle. A build-less bundle is found by its folder name.

    A spec id is not a build id: it is the Factorio-facing name, and it need not match the
    build or its bundle. Any other name raises `entities.UnknownBuild`."""
    from . import entities

    _plain(build)
    try:
        return entities.find(build).bundle
    except entities.UnknownBuild:
        study = _study_bundle(build)
        if study is None:
            raise
        return study


def asset_dir(build: str) -> Path:
    """Where a build's master, review configuration and accepted evidence live: its bundle.
    Raises `NoBundle` for a build outside any bundle, and for a bundle that holds no build."""
    bundle = bundle_dir(build)
    if bundle is None:
        raise NoBundle(f"{build} is in no bundle; a master, review files and a style packet "
                       "live in a bundle, <content>/<project>/<build-id>/")
    if not (bundle / "builds").is_dir():
        raise NoBundle(f"{build} holds no build; review files belong to a build's bundle")
    return bundle


def review_config(build: str) -> Path:
    return asset_dir(build) / "review.json"


def review_data(build: str) -> dict:
    """The build's `review.json`, or nothing when it has none. A file that is not a JSON object
    raises ValueError, so it never reads as a build that declares nothing."""
    try:
        path = review_config(build)
    except (LookupError, NoBundle):
        return {}
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a review object")
    return data


def _review_slot(build: str) -> Path | None:
    """A build's own review folder, `review/<build-id>/`, or None for the bundle's primary
    build, whose id is the folder name and whose review files sit at the bundle level. A bundle
    can hold several builds; each keeps its own state and accepted review, so one build's
    acceptance is never read as, or overwritten by, another's."""
    from . import entities

    bundle = asset_dir(build)
    build_id = entities.find(build).id
    return None if build_id == bundle.name else bundle / "review" / build_id


def review_state(build: str) -> Path:
    slot = _review_slot(build)
    return asset_dir(build) / "review-state.json" if slot is None else slot / "state.json"


def accepted_dir(build: str) -> Path:
    slot = _review_slot(build)
    return (asset_dir(build) / "review" if slot is None else slot) / "accepted"


def style_data() -> Path:
    """The engine's style data: the shared fundamentals and the builds that are not mod art."""
    return library_dir() / "style" / "style.json"


def style_consumers() -> dict[str, Path]:
    """Each project's style profile, `<project>/style.json`, by project folder name."""
    found: dict[str, Path] = {}
    for project in _project_dirs():
        profile = project / "style.json"
        if not profile.is_file():
            continue
        if project.name in found:
            raise ValueError(f"two style profiles for {project.name}: {found[project.name]} "
                             f"and {profile}")
        found[project.name] = profile
    return found


def library_dir() -> Path:
    return REPO / "library"


def textures_dir() -> Path:
    """The content root's photographic texture sets, `<content>/textures/<set>/`, with their
    provenance in `ATTRIBUTION.md` there. The engine ships none; each user supplies the sets
    their builds read (`skills/forge/references/model-materials.md`). ContentRootError when no
    content root is configured."""
    content = content_root()
    if content is None:
        raise ContentRootError("no content root is configured, so there are no texture sets; "
                               f"they live in <content>/{_TEXTURES}/")
    return content / _TEXTURES


def out_dir(asset_id: str | None = None) -> Path:
    """Regenerable output: render passes, sheets, generated Lua and review packets."""
    output, _ = setting("output")
    root = Path(output) if output and STORE is None else forge_store() / "out"
    return root / _plain(asset_id) if asset_id else root


def logs_dir() -> Path:
    return out_dir() / "review-logs"


def work_dir(asset_id: str | None = None) -> Path:
    """Candidates, checkpoints and iteration renders that are not authority."""
    root = forge_store() / "work"
    return root / _plain(asset_id) if asset_id else root


def live_dir() -> Path:
    """Live-sculpt hand-offs."""
    return forge_store() / "live"


def record_base(build: str) -> Path:
    """What a build's recorded paths are relative to: its bundle, or the repository."""
    return bundle_dir(build) or REPO


def resolve(base: Path, name: str) -> Path:
    """A recorded path. Bundle-relative names resolve in the bundle; a name that only
    exists repository-relative, such as a shared reference, resolves there; a
    `<content>/` name resolves in the configured content root."""
    if name.startswith(CONTENT_PREFIX):
        content = content_root()
        if content is None:
            raise ContentRootError(f"{name} names the content root, and none is configured")
        return content / name[len(CONTENT_PREFIX):]
    candidate = base / name
    if base == REPO or candidate.exists() or not (REPO / name).exists():
        return candidate
    return REPO / name


def record(base: Path, path: Path) -> str:
    """The recorded form of `path`: relative to `base` when inside it, else to the repository,
    else `<content>/` and its path in the content root, such as a project's style profile."""
    path = path.resolve()
    for root in (base, REPO):
        try:
            return path.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    content = content_root()
    if content is not None:
        try:
            return CONTENT_PREFIX + path.relative_to(content.resolve()).as_posix()
        except ValueError:
            pass
    raise ValueError(f"{path} is outside the Forge repository and the content root")

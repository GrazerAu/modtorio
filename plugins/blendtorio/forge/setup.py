"""`forge setup`: find what Forge needs on this machine, report readiness and write the user config.

Export readiness: Blender 5.2, numpy and Pillow in the Python running Forge, the store,
output and content roots, and the camera profiles: every `<content>/cameras/*.toml` parses and
every project's `style.json` `camera` names a profile (`forge.cameras.problems`). Setup writes those roots, plus any Blender, Factorio data or MCP
registration path given as a flag or found in a standard install folder, to the user config
(`paths.config_file`). Every root it writes lies outside the engine, because an installed
plugin's folder is replaced on every update.

Live-authoring readiness (BRIEF C11), reported separately: the registered Blender Lab MCP
provider (`forge.live.provider`), its `uvx` launcher, the Blender extension at the provider's
version, a responding GUI Blender, and with `--source` the file it has open. Export works
without live authoring, and the report says so; `--live` makes a missing live prerequisite fail.

It reports what is missing and changes nothing else: it creates no folder and installs nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys

from . import paths

BLENDER_SERIES = (5, 2)
PACKAGES = {"numpy": "numpy", "PIL": "Pillow"}
DEFAULTS = {"store": "%LOCALAPPDATA%/Forge/store", "output": "%USERPROFILE%/Forge/output"}
"""Written when neither a flag, the environment, a workspace store nor the existing config names
the root. A workspace store outranks a config value (`paths.setting`); setup reports one it
overrides and leaves it for an installed plugin sharing the config."""
FACTORIO_DATA = ("%ProgramFiles(x86)%/Steam/steamapps/common/Factorio/data",
                 "%ProgramFiles%/Steam/steamapps/common/Factorio/data",
                 "%ProgramFiles%/Factorio/data")


@dataclass
class Item:
    name: str
    value: str | None
    status: str
    """`ok`, `missing` (setup fails) or `optional` (some commands need it)."""
    note: str = ""


def blender_version(exe: Path) -> tuple[int, int] | None:
    """`(major, minor)` from `blender --version`, or None when it does not run."""
    try:
        result = subprocess.run([str(exe), "--version"], capture_output=True, text=True,
                                timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"Blender (\d+)\.(\d+)", result.stdout)
    return (int(match.group(1)), int(match.group(2))) if match else None


def _blender() -> Item:
    value, source = paths.setting("blender")
    exe = Path(value) if value else paths.installed_blender()
    if exe is None:
        return Item("blender", None, "missing",
                    "install Blender 5.2 LTS, or pass --blender <blender.exe>")
    if not exe.is_file():
        return Item("blender", str(exe), "missing", f"no such file ({source})")
    version = blender_version(exe)
    wanted = ".".join(map(str, BLENDER_SERIES))
    if version != BLENDER_SERIES:
        found = ".".join(map(str, version)) if version else "an unreadable version"
        return Item("blender", str(exe), "missing",
                    f"{found}; Forge needs Blender {wanted}: install Blender {wanted} LTS, or pass "
                    f"--blender <path to the {wanted} blender.exe>")
    origin = source if value else "standard install folder"
    return Item("blender", str(exe), "ok", f"Blender {wanted} ({origin})")


def _packages() -> list[Item]:
    items = []
    for module, package in PACKAGES.items():
        found = importlib.util.find_spec(module) is not None
        items.append(Item(package, sys.executable, "ok" if found else "missing",
                          "" if found else f'"{sys.executable}" -m pip install {package}'))
    return items


def _inside_engine(value: str) -> bool:
    return paths.within(Path(os.path.expandvars(os.path.expanduser(value))), paths.REPO)


def _root(name: str, existing: dict) -> tuple[str | None, str]:
    """The value setup writes for a root, and where it came from."""
    if paths.FLAGS.get(name):
        return paths.FLAGS[name], "flag"
    if os.environ.get(paths.ROOTS[name]):
        return None, f"environment {paths.ROOTS[name]}"
    if name in paths._WORKSPACE_FIRST and paths._workspace("store"):
        source = "workspace" if name == "store" else "the workspace store's out folder"
        if existing.get(name):
            source += f"; overrides {name} = {existing[name]} in {paths.config_file()}"
        return None, source
    if existing.get(name):
        return str(existing[name]), "existing config"
    if paths._workspace(name):
        return None, "workspace"
    if name == "output" and os.environ.get(paths.ROOTS["store"]):
        return None, "the store's out folder"
    if name in DEFAULTS:
        return DEFAULTS[name], "default"
    if name == "factorio_data":
        for candidate in FACTORIO_DATA:
            if (Path(os.path.expandvars(candidate)) / "base").is_dir():
                return candidate, "standard install folder"
    return None, "unset"


def plan(existing: dict) -> tuple[dict[str, str], list[Item]]:
    """The config values to write and the report rows."""
    values = {k: str(v) for k, v in existing.items() if not isinstance(v, dict)}
    items = [_blender(), *_packages()]
    for name in ("blender", "mcp_config"):
        if paths.FLAGS.get(name):
            values[name] = paths.FLAGS[name]
    for name in ("store", "output", "content", "factorio_data"):
        value, source = _root(name, existing)
        shown = value or paths.setting(name)[0]
        if name == "output" and not shown and paths.setting("store")[0]:
            shown = str(Path(paths.setting("store")[0]) / "out")
        shown = os.path.expandvars(shown) if shown else None
        if value and _inside_engine(value):
            items.append(Item(name, value, "missing",
                              "inside the engine folder, which an update replaces; choose another"))
            values.pop(name, None)
            continue
        if name == "content" and shown:
            try:
                paths.check_content(Path(os.path.expandvars(shown)))
            except paths.ContentRootError as exc:
                # A refused root is not written; an existing config entry stays as it was.
                items.append(Item(name, shown, "missing", str(exc)))
                continue
        if value:
            values[name] = value
        if shown:
            items.append(Item(name, shown, "ok", source))
        elif name == "content":
            items.append(Item(name, None, "optional",
                              "builds load from the engine library only; run `forge --content <dir> setup`"))
        else:
            items.append(Item(name, None, "optional",
                              "review against vanilla peers needs it; run `forge --factorio-data <dir> setup`"))
    items.append(_cameras())
    return values, items


def _cameras() -> Item:
    """Every camera profile and every project's choice of one (`forge.cameras`)."""
    from . import cameras

    try:
        problems = cameras.problems()
        count = len(cameras.available())
    except (paths.ContentRootError, OSError) as error:
        return Item("cameras", None, "missing", str(error))
    if problems:
        return Item("cameras", f"{len(problems)} problem(s)", "missing",
                    "\n          ".join(problems))
    return Item("cameras", f"{count} profile(s)", "ok",
                "every profile parses and every project's choice resolves")


def _toml(values: dict[str, str], tables: dict[str, dict] | None = None) -> str:
    """The config file: the roots, then each per-project table (`paths.TABLES`) as it was."""
    def quoted(value) -> str:
        return '"' + str(value).replace("\\", "/").replace('"', '\\"') + '"'

    lines = ["# Forge user config, written by `forge.py setup`. Values may use %VARIABLE% and ~."]
    lines += [f"{key} = {quoted(values[key])}" for key in sorted(values)]
    for name, table in sorted((tables or {}).items()):
        lines += ["", f"[{name}]"] + [f"{quoted(key)} = {quoted(table[key])}" for key in sorted(table)]
    return "\n".join(lines) + "\n"


def _health() -> dict:
    """The responding GUI's identity, through the live-session client `scripts/mcp.py`."""
    script = Path(__file__).resolve().parents[1] / "scripts" / "mcp.py"
    spec = importlib.util.spec_from_file_location("forge_setup_mcp", script)
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    return client.health(timeout=2.0)


def live_items(source: str | None = None, probe=None) -> list[Item]:
    """The live-authoring report rows; `probe` returns the responding GUI's identity."""
    from . import live

    try:
        provider = live.provider()
    except live.Unsupported as exc:
        return [Item("provider", None, "missing",
                     f"{exc}. Register the Blender Lab MCP server (README.md, Live authoring).")]
    items = [Item("provider", provider["config"], "ok",
                  f"Blender Lab blender-mcp {provider['version'] or 'unpinned'} "
                  f"({provider['source']})")]
    found = live.command_found(provider["command"])
    items.append(Item("uvx", found or provider["command"], "ok" if found else "missing",
                      "" if found else "install uv (https://docs.astral.sh/uv/), then start a "
                                       "new terminal and Claude Code session"))
    extension = live.extension()
    if extension is None:
        items.append(Item("extension", None, "missing",
                          f"install the Blender Lab MCP extension {provider['version'] or ''} in "
                          f"Blender {live.BLENDER_SERIES} and enable it (README.md, Live "
                          "authoring)"))
    elif provider["version"] and extension["version"] != provider["version"]:
        items.append(Item("extension", extension["manifest"], "missing",
                          f"extension {extension['version']} does not match the registered "
                          f"provider {provider['version']}; install the matching one"))
    else:
        items.append(Item("extension", extension["manifest"], "ok",
                          f"Blender Lab MCP {extension['version']}"))
    endpoint = f"{provider['host']}:{provider['port']}"
    try:
        identity = (probe or _health)()
    except Exception as exc:  # any failure means no usable session; the note names it
        items.append(Item("session", endpoint, "missing",
                          f"no responding GUI Blender ({exc}). Start this session's with "
                          f"`forge scene gui`, or set port {provider['port']} in the MCP add-on "
                          "of an open Blender"))
        return items
    items.append(Item("session", endpoint, "ok",
                      f"Blender {identity.get('blender_version')} pid {identity.get('pid')}, "
                      f"open: {identity.get('path') or 'an unsaved scene'}"))
    if source:
        opened = identity.get("path") or ""
        same = bool(opened) and Path(opened).resolve() == Path(source).resolve()
        items.append(Item("source", source, "ok" if same else "missing",
                          "" if same else f"the responding Blender has {opened or 'an unsaved scene'} "
                                          "open; open the expected source"))
    return items


def engine_line() -> str:
    """The engine's name and version, and for an installed plugin the commit it was published
    from (`engine.json`), so a report names the copy that made it."""
    from . import api

    identity = api.identity()
    line = f"engine    {identity['name']} {identity['version']}"
    if identity["install"] == "package" and identity.get("commit"):
        line += f" (commit {identity['commit'][:12]})"
    return line


def _print(items: list[Item]) -> None:
    for item in items:
        print(f"{item.status:<9} {item.name:<14} {item.value or '-'}"
              + (f"\n          {item.note}" if item.note else ""))


def run(write: bool = True, live: bool = False, source: str | None = None, probe=None) -> int:
    """Report export and live-authoring readiness; write the user config unless `write` is
    False. Fails on a missing export prerequisite, and with `live` on a missing live one."""
    existing = paths.user_config()
    values, items = plan(existing)
    target = paths.config_file()
    print(engine_line())
    print("export")
    _print(items)
    missing = [item for item in items if item.status == "missing"]
    tables = {k: v for k, v in existing.items() if isinstance(v, dict)}
    if write and values != {k: str(v) for k, v in existing.items() if k not in tables}:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_toml(values, tables), encoding="utf-8")
        print(f"wrote {target}")
    elif write:
        print(f"unchanged {target}")
    if missing:
        print(f"{len(missing)} missing: " + ", ".join(item.name for item in missing))
    print("live authoring")
    live_rows = live_items(source, probe)
    _print(live_rows)
    live_missing = [item.name for item in live_rows if item.status == "missing"]
    print("export: " + ("not ready" if missing else "ready"))
    print("live authoring: " + (f"not ready ({', '.join(live_missing)} missing); export "
                                "commands work, authoring in a running Blender does not"
                                if live_missing else "ready"))
    return 1 if missing or (live and live_missing) else 0

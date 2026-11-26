"""The live-session provider: its host registration, its Blender extension and its endpoint (BRIEF C11).

Forge authors in a running Blender through the Blender Lab MCP server, which an MCP host (Claude
Code, Codex) starts from a registration file, and its Blender extension, which listens inside the
GUI. This module reads that registration through the shared configuration reader
(`forge.paths.live_provider`), refuses another provider before any socket call, and finds the
extension, so `forge setup` can say which live-authoring prerequisite is missing. The socket
client is `scripts/mcp.py`.

Machine-specific values stay out of the install. The registration a plugin ships runs `uvx` from
`PATH`, and `mcp_config` in the user configuration points at another registration file.

A registration that starts the server through `scripts/blender_mcp_session.py`, by its path or
through the bootstrap the plugin registers, gives each agent session its own port
(`forge.session`). The endpoint here is then that session's lease, so the live commands reach the
Blender this session's server reaches. A port the registration or the environment sets
(`BLENDER_MCP_PORT`, else `FORGE_MCP_PORT`) pins it instead, and `FORGE_MCP_HOST` names another
host, as they do for the wrapper.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import tomllib

from . import paths, session

PACKAGE = "projects.blender.org/lab/blender_mcp"
# Provider releases by commit. A pin names a release by its commit, because uv fetches a tag on
# every start but reuses a commit it has cached.
RELEASES = {"2cea8d566dde07fbac28a61d698909d69724e853": "1.0.3"}
WRAPPER = "blender_mcp_session.py"
EXTENSION_ID = "mcp"
EXTENSION_MAINTAINER = "Blender Lab"
DEFAULT_HOST = "localhost"
DEFAULT_PORT = session.DEFAULT_PORT
BLENDER_SERIES = "5.2"


class Unsupported(RuntimeError):
    """The registration names no supported provider."""


def wrapped(args: list[str]) -> bool:
    """Whether the registration starts the server through the session wrapper: by the wrapper's
    path, or through the plugin's bootstrap, which finds it in the plugin root."""
    if args[-2:-1] == ["python"]:
        return Path(args[-1]).name == WRAPPER
    return args[-3:-1] == ["python", "-c"] and WRAPPER in args[-1]


def release(source: str) -> str | None:
    """The provider release a `--from` source pins: its `vX.Y.Z` tag, or the release commit
    `RELEASES` names. None for an unpinned source or an unknown commit."""
    url = source.split("#", 1)[0].removeprefix("git+")
    if "@" not in url:
        return None
    ref = url.rsplit("@", 1)[1]
    if re.fullmatch(r"[0-9a-f]{40}", ref):
        return RELEASES.get(ref)
    tag = re.fullmatch(r"v?(\d+(?:\.\d+)*)", ref)
    return tag.group(1) if tag else None


def provider(path: Path | None = None) -> dict:
    """The registered Blender Lab provider, its pinned version and this session's endpoint;
    Unsupported for a missing file, another provider, an invalid endpoint or no session port."""
    try:
        entry = paths.live_provider(path=path)
        args = entry["args"]
        source = args[args.index("--from") + 1] if "--from" in args else ""
        session_wrapped = bool(args) and wrapped(args)
        if (Path(entry["command"]).stem.lower() != "uvx" or not args
                or not (args[-1] == "blender-mcp" or session_wrapped) or PACKAGE not in source):
            raise ValueError("expected the uvx Blender Lab blender-mcp provider "
                             f"(--from git+https://{PACKAGE}.git@<release commit or vX.Y.Z>"
                             f"#subdirectory=mcp), run directly or through scripts/{WRAPPER}")
        env = entry["env"]
        if session_wrapped:
            # The wrapper reads the server's environment, which the session's own extends.
            env = {**os.environ, **env}
            host = env.get("BLENDER_MCP_HOST") or env.get("FORGE_MCP_HOST") or DEFAULT_HOST
            pinned = env.get("BLENDER_MCP_PORT") or env.get("FORGE_MCP_PORT")
        else:
            host = env.get("BLENDER_MCP_HOST") or DEFAULT_HOST
            pinned = env.get("BLENDER_MCP_PORT")
        port = int(pinned) if pinned else session.port() if session_wrapped else DEFAULT_PORT
        if not 1 <= port <= 65535:
            raise ValueError(f"invalid Blender endpoint port {port}")
    except session.Unavailable as exc:
        raise Unsupported(f"No Blender MCP port for this session: {exc}") from exc
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        where = path or paths.mcp_registration()[0]
        raise Unsupported(f"Unsupported Blender MCP configuration in {where}: {exc}") from exc
    return {"provider": "blender-lab-mcp", "protocol": "NUL-terminated execute JSON",
            "config": entry["config"], "source": entry["source"], "command": entry["command"],
            "package": source, "version": release(source), "host": host, "port": port}


def command_found(command: str) -> str | None:
    """Where the provider's launcher is: the file it names, or the first on PATH."""
    if Path(command).is_file():
        return str(Path(command))
    return shutil.which(command)


def extension_roots(series: str = BLENDER_SERIES) -> list[Path]:
    """Folders Blender searches for user extension repositories, most specific first."""
    roots = []
    if os.environ.get("BLENDER_USER_EXTENSIONS"):
        roots.append(Path(os.environ["BLENDER_USER_EXTENSIONS"]))
    if os.environ.get("BLENDER_USER_RESOURCES"):
        roots.append(Path(os.environ["BLENDER_USER_RESOURCES"]) / "extensions")
    if os.environ.get("APPDATA"):
        roots.append(Path(os.environ["APPDATA"]) / "Blender Foundation" / "Blender" / series
                     / "extensions")
    return roots


def extension(series: str = BLENDER_SERIES) -> dict | None:
    """The installed Blender Lab MCP extension: its manifest path, version and repository, or
    None when no extension repository holds it."""
    for root in extension_roots(series):
        for manifest in sorted(root.glob(f"*/{EXTENSION_ID}/blender_manifest.toml")):
            try:
                data = tomllib.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, tomllib.TOMLDecodeError):
                continue
            if data.get("id") == EXTENSION_ID and data.get("maintainer") == EXTENSION_MAINTAINER:
                return {"manifest": str(manifest), "version": data.get("version"),
                        "repository": manifest.parent.parent.name}
    return None


def same_source(opened: str | None, expected) -> bool:
    """Whether the file Blender reports open (`bpy.data.filepath`) is `expected`, however each
    path is spelled: Blender reports its own separators and letter case. An unsaved scene
    (an empty path) is no source."""
    if not opened:
        return False
    a, b = Path(opened), Path(expected)
    try:
        return a.samefile(b)
    except OSError:
        return os.path.normcase(a.resolve()) == os.path.normcase(b.resolve())

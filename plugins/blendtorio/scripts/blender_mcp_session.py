"""Start the pinned Blender Lab MCP server on this agent session's own Blender port.

The plugin registers it as `uvx --from <the Blender Lab pin> python -c <bootstrap>`
(`distribution.toml`, `[mcp.blender]`). The bootstrap runs this file from `CLAUDE_PLUGIN_ROOT`,
which Claude Code exports to the server, else from the working folder, which Codex sets to the
plugin root. A checkout can also run it by path, with the same pin:

    uvx --from <the Blender Lab pin> python scripts/blender_mcp_session.py

The server reaches Blender at `BLENDER_MCP_PORT`, so every session started from a plain
`blender-mcp` registration reached the same Blender. This wrapper leases the port of the agent
session it runs under (`forge.session`), sets `BLENDER_MCP_PORT`, names the port at the start of
the server's instructions, which Claude Code cuts at 4096 characters, adds a `session_port` tool
that reports it and runs the server otherwise unchanged.
A `BLENDER_MCP_PORT` or `FORGE_MCP_PORT` already set pins the port instead. Codex passes a
registration's values literally, so the wrapper also sets the host (`FORGE_MCP_HOST`, else
localhost) and the Blender the server's command-line tools start (Forge's configured Blender)
unless the environment names them. Forge's live commands in the same session resolve the same
lease, and `forge scene gui` starts that session's Blender on it.

Before the session's first `execute_blender_code` (`MUTATING_TOOLS`), the wrapper has Blender save
one Zstd compressed checkpoint of the open file (`scripts/mcp.py` `checkpoint`), once per Blender
process and open file, and names it in that call's reply under `forge_checkpoint`. A failed
checkpoint is named there as a warning and never stops the edit; nothing reloads one.

The server's environment has no Forge on its import path. The wrapper adds the engine root after
the server's packages and drops this folder and the working folder, where `scripts/mcp.py` or a
project's own module would shadow the server's `mcp` package.
"""

from __future__ import annotations

import functools
import importlib.util
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
MUTATING_TOOLS = frozenset({"execute_blender_code"})
"""The pinned server's tools that edit the live scene. Its other `destructiveHint` tools move the
UI or write files outside the scene, and its `_for_cli` tools run on a background copy."""
NOTE = ("This server reaches only the Blender listening on {endpoint}, a port leased to this "
        "agent session. Forge's live commands in this session use the same port, and "
        "`forge scene gui` starts this session's Blender on it. When Forge's commands ask for "
        "FORGE_MCP_PORT, run them with FORGE_MCP_PORT={port}.")
TOOL = ("Report this agent session's Blender MCP endpoint and the FORGE_MCP_PORT value for "
        "Forge's live commands. Reads nothing from Blender.")


def _blender(paths) -> str:
    """The Blender the server's command-line tools start: Forge's configured one, else the newest
    standard install, else `blender` from PATH."""
    try:
        value = paths.setting("blender")[0]
    except ValueError:
        value = None
    return value or str(paths.installed_blender() or "blender")


def _client():
    """`scripts/mcp.py`, loaded by path: on the import path its name would shadow the server's
    `mcp` package."""
    spec = importlib.util.spec_from_file_location("forge_mcp_client", HERE / "mcp.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checkpointed(function, note):
    """`function`, a tool, run after `note()`, which saves the session's checkpoint and returns
    a line to report or None. The line joins a dict reply under `forge_checkpoint`."""
    @functools.wraps(function)
    def run(*args, **kwargs):
        line = note()
        reply = function(*args, **kwargs)
        if line and isinstance(reply, dict):
            reply = {**reply, "forge_checkpoint": line}
        return reply
    return run


def main() -> int:
    # `python -c` puts the working folder first, and a run by path puts this folder there.
    sys.path[:] = [entry for entry in sys.path if entry and Path(entry).resolve() != HERE]
    sys.path.append(str(HERE.parent))
    from forge import paths, session

    pinned = os.environ.get("BLENDER_MCP_PORT") or os.environ.get("FORGE_MCP_PORT")
    try:
        port = int(pinned) if pinned else session.serve_port()
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"blender_mcp_session: no Blender MCP port for this session: {exc}", file=sys.stderr)
        return 1
    host = os.environ.get("BLENDER_MCP_HOST") or os.environ.get("FORGE_MCP_HOST") or "localhost"
    os.environ.update(BLENDER_MCP_HOST=host, BLENDER_MCP_PORT=str(port),
                      BLENDER_PATH=os.environ.get("BLENDER_PATH") or _blender(paths))
    import blmcp

    note = NOTE.format(endpoint=f"{host}:{port}", port=port)
    client = _client()

    def save():
        return client.checkpoint_note(endpoint=(host, port))

    class SessionServer(blmcp.FastMCP):
        def __init__(self, *args, instructions: str | None = None, **kwargs):
            super().__init__(*args, instructions="\n\n".join(filter(None, (note, instructions))),
                             **kwargs)

            def session_port() -> str:
                return f"{host}:{port} (FORGE_MCP_PORT={port})"

            self.tool(name="session_port", description=TOOL)(session_port)

        def tool(self, name=None, *args, **kwargs):
            register = super().tool(name, *args, **kwargs)

            def wrap(function):
                if (name or function.__name__) in MUTATING_TOOLS:
                    function = checkpointed(function, save)
                return register(function)
            return wrap

    blmcp.FastMCP = SessionServer
    sys.argv = ["blender-mcp", *sys.argv[1:]]
    return blmcp.main()


if __name__ == "__main__":
    raise SystemExit(main())

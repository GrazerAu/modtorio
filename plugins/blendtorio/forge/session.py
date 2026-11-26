"""Each agent session's own Blender MCP port.

An MCP host starts one Blender Lab server per agent session, but the server reaches Blender at
`BLENDER_MCP_PORT`, so every session started from one registration reached the same Blender. Here
a session is the agent host process a command runs under: the nearest ancestor named `claude` or
`codex`, identified by its process id and creation time, so a reused process id never matches.
Each host leases its own port from `PORTS`, recorded as `port-<port>.json` in `lease_dir()` and
changed only under the folder's lock. The registered server (`scripts/blender_mcp_session.py`)
takes a lease through `serve_port`. Forge's live commands in the same session read it through
`port`, and `forge scene gui` starts that session's Blender on it. Outside an agent host, and off
Windows, the port is the add-on's default, 9876.

An MSYS program that runs another leaves its exited starter as the parent, so a command run
through one (`timeout`, `env`) has no agent ancestor. Claude Code names its process in
`CLAUDE_PID` for its tool commands, which then identifies the host. A command an agent marks
(`AGENT_MARKERS`) whose host still cannot be found gets no port rather than the default, which
another session's Blender may hold.

A lease outlives its server, so a restarted server keeps its session's port and Blender. It is
released once its host and server have exited and nothing listens on its port, so a Blender left
open by a closed session keeps its port from every other session.

One `codex` process hosts every Codex thread, and each thread starts its own server. A Codex host
can therefore hold several live leases, and Forge cannot tell which is its thread's. It then asks
for `FORGE_MCP_PORT`, which the server's `session_port` tool reports.

An agent of a session that models beside the session's own Blender takes an agent lease
(`lease`, `forge scene lease`): another free port, which its commands name in `FORGE_MCP_PORT`.
The registered server of an installed older engine reads this folder too, so the lease's shape
keeps it away from both versions' `port` and `serve_port`: its `host` is empty, and its taker's
host sits in `server`. Every version's `_held` therefore keeps it while that host runs, before
any Blender listens on it, and releases it once the host has exited and nothing listens.

Standard library only: the server runs this module in its own environment.
"""

from __future__ import annotations

import contextlib
from datetime import datetime
import json
import os
from pathlib import Path
import socket
import sys
import time

DEFAULT_PORT = 9876
PORTS = range(9877, 9977)
HOSTS = ("claude", "codex")
SHARED_HOSTS = ("codex",)
AGENT_MARKERS = ("CLAUDECODE", "CLAUDE_PID", "CODEX_THREAD_ID")
LOCK_SECONDS = 10.0
SUPPORTED = sys.platform == "win32"


class Unavailable(RuntimeError):
    """No port can be named: every port is held, or this host's live leases are ambiguous."""


def lease_dir() -> Path:
    """The lease folder: `FORGE_MCP_SESSIONS`, else a per-user folder outside every repository."""
    if os.environ.get("FORGE_MCP_SESSIONS"):
        return Path(os.environ["FORGE_MCP_SESSIONS"])
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".cache") / "forge" / "mcp-sessions"


def _me() -> int:
    return os.getpid()


if SUPPORTED:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    _K32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    _K32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _K32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _K32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    _K32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_Entry))
    _K32.OpenProcess.restype = wintypes.HANDLE
    _K32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _K32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _K32.GetProcessTimes.argtypes = (wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4)
    _K32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _INVALID = ctypes.c_void_p(-1).value
    _QUERY_LIMITED = 0x1000
    _STILL_ACTIVE = 259

    def _table() -> dict[int, tuple[int, str]]:
        """Every process: its id to its parent's id and its executable name."""
        snapshot = _K32.CreateToolhelp32Snapshot(0x2, 0)
        if snapshot in (None, _INVALID):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = _Entry(dwSize=ctypes.sizeof(_Entry))
            table = {}
            more = _K32.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile)
                more = _K32.Process32NextW(snapshot, ctypes.byref(entry))
            return table
        finally:
            _K32.CloseHandle(snapshot)

    def _created(pid: int) -> int | None:
        """A running process's creation time, None once it has exited or cannot be read."""
        handle = _K32.OpenProcess(_QUERY_LIMITED, False, pid)
        if not handle:
            return None
        try:
            code = wintypes.DWORD()
            times = [wintypes.FILETIME() for _ in range(4)]
            if (not _K32.GetExitCodeProcess(handle, ctypes.byref(code))
                    or code.value != _STILL_ACTIVE
                    or not _K32.GetProcessTimes(handle, *map(ctypes.byref, times))):
                return None
            return times[0].dwHighDateTime << 32 | times[0].dwLowDateTime
        finally:
            _K32.CloseHandle(handle)

    def _lock(fh, release: bool = False) -> None:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK if release else msvcrt.LK_NBLCK, 1)
else:
    import fcntl

    def _table() -> dict[int, tuple[int, str]]:
        return {}

    def _created(pid: int) -> int | None:
        return None

    def _lock(fh, release: bool = False) -> None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN if release else fcntl.LOCK_EX | fcntl.LOCK_NB)


def host() -> dict | None:
    """The agent host this process runs under, as {pid, created, name}: the nearest ancestor named
    `claude` or `codex`, else the `claude` process `CLAUDE_PID` names. None outside one."""
    if not SUPPORTED:
        return None
    try:
        table = _table()
    except OSError:
        return None
    return _ancestor(table) or _named(table, os.environ.get("CLAUDE_PID"), "claude")


def _ancestor(table: dict) -> dict | None:
    pid = _me()
    created = _created(pid)
    for _ in range(64):
        if pid not in table or created is None:
            return None
        parent = table[pid][0]
        parent_created = _created(parent) if parent not in (0, pid) else None
        # An exited parent leaves its id to be reused by a younger process.
        if parent not in table or parent_created is None or parent_created > created:
            return None
        name = Path(table[parent][1]).stem.lower()
        if name in HOSTS:
            return {"pid": parent, "created": parent_created, "name": name}
        pid, created = parent, parent_created
    return None


def _named(table: dict, pid: str | None, name: str) -> dict | None:
    """The running process `pid` names, when its executable is `name` and it started before this
    process, which a process that took an exited host's id did not."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    created, mine = _created(pid), _created(_me())
    if (pid not in table or created is None or mine is None or created > mine
            or Path(table[pid][1]).stem.lower() != name):
        return None
    return {"pid": pid, "created": created, "name": name}


def _owner() -> dict | None:
    """This process's host, or None outside any agent host. Unavailable for a command an agent
    marks whose host cannot be found, which the default port would send to another Blender."""
    owner = host()
    if owner is None and any(os.environ.get(name) for name in AGENT_MARKERS):
        found = ", ".join(name for name in AGENT_MARKERS if os.environ.get(name))
        raise Unavailable(f"this process runs in an agent session ({found}) whose process Forge "
                          "cannot find. Set FORGE_MCP_PORT to the port its blender server's "
                          "session_port tool reports.")
    return owner


def _same(a: dict | None, b: dict | None) -> bool:
    try:
        return a["pid"] == b["pid"] and a["created"] == b["created"]
    except (KeyError, TypeError):
        return False


def _alive(process: dict | None) -> bool:
    try:
        return process["created"] is not None and _created(process["pid"]) == process["created"]
    except (KeyError, TypeError):
        return False


def _taken(port: int) -> bool:
    """Whether a new listener could not bind `port` here. Bind-tested on the loopback and the
    wildcard address, without address reuse, so no listening session is ever connected to."""
    for address in ("127.0.0.1", "0.0.0.0"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind((address, port))
            except OSError:
                return True
    return False


@contextlib.contextmanager
def _locked():
    folder = lease_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "lock", "a+b") as fh:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                _lock(fh)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise Unavailable(f"another Forge process holds {folder / 'lock'}") from None
                time.sleep(0.05)
        try:
            yield folder
        finally:
            _lock(fh, release=True)


def _held(folder: Path) -> list[dict]:
    """The leases still held, releasing each whose host and server have exited and whose port
    nothing listens on. An unreadable lease counts as ownerless."""
    held = []
    for path in sorted(folder.glob("port-*.json")):
        try:
            port = int(path.stem.removeprefix("port-"))
        except ValueError:
            continue
        try:
            lease = json.loads(path.read_text(encoding="utf-8"))
            if lease.get("port") != port:
                raise ValueError(path)
        except (OSError, ValueError, AttributeError):
            lease = {"port": port, "host": None, "server": None}
        if _alive(lease.get("host")) or _alive(lease.get("server")) or _taken(port):
            held.append(lease)
        else:
            path.unlink(missing_ok=True)
    return held


def _write(folder: Path, lease: dict) -> int:
    lease = {**lease, "session": os.environ.get("CLAUDE_CODE_SESSION_ID"),
             "updated": datetime.now().astimezone().isoformat(timespec="seconds")}
    path = folder / f"port-{lease['port']}.json"
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(lease, indent=2) + "\n", encoding="utf-8")
    os.replace(staged, path)
    return lease["port"]


def _allocate(folder: Path, held: list[dict], owner: dict | None, server: dict | None,
              **extra) -> int:
    used = {lease["port"] for lease in held}
    for port in PORTS:
        if port not in used and not _taken(port):
            return _write(folder, {"port": port, "host": owner, "server": server, **extra})
    raise Unavailable(f"every Blender MCP port from {PORTS.start} to {PORTS.stop - 1} is held; "
                      "close Blender windows that closed sessions left open")


def port() -> int:
    """The port Forge's live commands use: this host's one live server lease, else its own lease,
    else a new lease. Unavailable when this host holds several live server leases."""
    if not SUPPORTED:
        return DEFAULT_PORT
    owner = _owner()
    if owner is None:
        return DEFAULT_PORT
    with _locked() as folder:
        held = _held(folder)
        mine = sorted((lease for lease in held if _same(lease.get("host"), owner)),
                      key=lambda lease: lease["port"])
        served = [lease for lease in mine if _alive(lease.get("server"))]
        if len(served) > 1:
            ports = ", ".join(str(lease["port"]) for lease in served)
            raise Unavailable(f"this {owner['name']} process runs several Blender MCP servers "
                              f"(ports {ports}). Set FORGE_MCP_PORT to this thread's port, which "
                              "its blender server's session_port tool reports.")
        if served or mine:
            return (served or mine)[0]["port"]
        return _allocate(folder, held, owner, None)


def serve_port() -> int:
    """Lease a port for the calling server and record it as the lease's server. The server takes
    over its host's lease that has no live server, so a restart keeps the session's Blender. A
    Codex host's lease passes to another thread only once nothing listens on its port. Outside an
    agent host the server, like Forge's commands there, uses the default port."""
    if not SUPPORTED:
        return DEFAULT_PORT
    owner = _owner()
    if owner is None:
        return DEFAULT_PORT
    server = {"pid": _me(), "created": _created(_me())}
    with _locked() as folder:
        held = _held(folder)
        for lease in sorted(held, key=lambda lease: lease["port"]):
            if (_same(lease.get("host"), owner) and not _alive(lease.get("server"))
                    and not (owner["name"] in SHARED_HOSTS and _taken(lease["port"]))):
                return _write(folder, {**lease, "server": server})
        return _allocate(folder, held, owner, server)


def _agent_owner() -> dict:
    owner = _owner() if SUPPORTED else None
    if owner is None:
        raise Unavailable("agent leases belong to an agent session on Windows. Outside one, set "
                          "FORGE_MCP_PORT to a free port for Forge's live commands and "
                          "`forge scene gui`.")
    return owner


def lease(label: str | None = None) -> int:
    """Lease another free port to an agent of this session, beside the session's own lease, and
    return it. The agent's commands name it in `FORGE_MCP_PORT`, and `forge scene gui` started
    with it set starts that agent's Blender on it. It is held while this host runs or a Blender
    listens on it, until `release`."""
    owner = _agent_owner()
    with _locked() as folder:
        return _allocate(folder, _held(folder), None, owner, agent={"label": label})


def _agent_lease(folder: Path, port: int, owner: dict) -> dict:
    found = next((lease for lease in _held(folder) if lease["port"] == port), None)
    if found is None or not found.get("agent") or not _same(found.get("server"), owner):
        raise Unavailable(f"port {port} holds no agent lease of this session")
    return found


def check_agent_lease(port: int) -> dict:
    """This session's agent lease on `port`. Unavailable as for `release`."""
    owner = _agent_owner()
    with _locked() as folder:
        return _agent_lease(folder, port, owner)


def release(port: int) -> bool:
    """Release this session's agent lease on `port`, and return whether a Blender still listens
    there, which keeps the port from every new lease until it closes. Unavailable for a session's
    own lease, another session's lease or a port no lease holds."""
    owner = _agent_owner()
    with _locked() as folder:
        _agent_lease(folder, port, owner)
        (folder / f"port-{port}.json").unlink(missing_ok=True)
        return _taken(port)

"""Close Forge-started GUI Blenders from outside: one an agent lease ends, and one that hangs.

`forge scene release <port>` closes the agent's Blender before it frees the lease (`close`). A
Blender that answers saves a recovery copy (`forge.bl.gui_idle.save_recovery`), since a script's
edits leave `is_dirty` false, and then quits. It is refused while it reports unsaved changes
unless the caller discards them, and when the copy fails. A Blender that does not answer within
about 20 s, or does not quit, could not be asked about unsaved work, so it is ended only when the
caller discards; otherwise the release is refused and the lease kept.

`forge scene reap`, which `forge scene gui` and `forge scene lease` also run, ends each Blender
whose heartbeat (`forge.bl.gui_idle`) is older than `HUNG_SECONDS` and which does not answer a
request either: its main thread has not run for that long, so nothing inside it can save or
close it. A healthy Blender whose heartbeat is stale, after the machine slept for example,
answers and is kept. The heartbeat names the process by id and creation time, so a reused id is
never ended. A Blender started before the heartbeat existed has none, and only `close` reaches
it.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import time

from forge import session

ROOT = Path(__file__).resolve().parents[1]
ANSWER_SECONDS = 5.0
ANSWER_TRIES = 3
QUIT_SECONDS = 30.0
HUNG_SECONDS = 3600.0
QUIT = ("import bpy, sys\n"
        f"sys.path.insert(0, {str(ROOT)!r}) if {str(ROOT)!r} not in sys.path else None\n"
        "from forge.bl import gui_idle\n"
        "result = {'copy': str(gui_idle.save_recovery(bpy))}\n"
        "bpy.app.timers.register(lambda: bpy.ops.wm.quit_blender() and None, first_interval=0.5)\n")
HEALTH = "import bpy,os\nresult={'pid':os.getpid(),'dirty':bpy.data.is_dirty}\n"


class Refused(RuntimeError):
    """The Blender may hold unsaved work, so it was left open and its lease kept."""


def _client():
    spec = importlib.util.spec_from_file_location("forge_mcp_client", ROOT / "scripts" / "mcp.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ask(port: int, source: str, timeout: float):
    return _client().call(source, timeout=timeout, strict_json=True,
                          endpoint=("localhost", port))["result"]


def _state(port: int, tries: int = ANSWER_TRIES):
    """The Blender's reply to `HEALTH`, or None when it does not answer."""
    for attempt in range(tries):
        try:
            return _ask(port, HEALTH, ANSWER_SECONDS)
        except (OSError, RuntimeError, TimeoutError):
            if attempt + 1 < tries:
                time.sleep(2)
    return None


def listener(port: int) -> int | None:
    """The id of the process listening on `port` on this machine, from `netstat`."""
    try:
        text = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                              timeout=20, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in text.splitlines():
        parts = line.split()
        if (len(parts) == 5 and parts[3].upper() == "LISTENING"
                and parts[1].rsplit(":", 1)[-1] == str(port)):
            return int(parts[4])
    return None


def _is_blender(pid: int) -> bool:
    try:
        entry = session._table().get(pid)
    except OSError:
        return False
    return bool(entry) and Path(entry[1]).stem.lower() == "blender"


def end(pid: int, created: int | None = None) -> bool:
    """End process `pid`, when it is still the process `created` names (any, when None)."""
    if created is not None and session._created(pid) != created:
        return False
    try:
        os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows.
        return True
    except OSError:
        return False


def _wait_free(port: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not session._taken(port):
            return True
        time.sleep(0.5)
    return not session._taken(port)


def close(port: int, discard: bool = False, log=print) -> str:
    """Close the Blender listening on `port`. Returns what happened; raises `Refused` when it
    leaves a Blender open that may hold unsaved work."""
    if not session._taken(port):
        return "no Blender listened"
    state = _state(port)
    copy = None
    if state is not None:
        if state.get("dirty") and not discard:
            raise Refused(f"the Blender on port {port} has unsaved changes. Save them, or pass "
                          "--discard to close it without saving.")
        try:
            copy = _ask(port, QUIT, 120.0)["copy"]
        except (OSError, RuntimeError, TimeoutError, KeyError, TypeError) as exc:
            if not discard:
                raise Refused(f"the Blender on port {port} could not save a recovery copy "
                              f"({exc}), so it stays open. Save and retry, or pass --discard.")
        if _wait_free(port, QUIT_SECONDS):
            return f"closed its Blender (recovery copy {copy})" if copy else "closed its Blender"
    pid = listener(port)
    if pid is None or not _is_blender(pid):
        return f"left port {port} open: its listener is not a Blender"
    if not discard:
        why = "did not quit" if state is not None else "does not answer"
        raise Refused(f"the Blender on port {port} (pid {pid}) {why}, so Forge cannot tell whether "
                      "it holds unsaved work. Wait for it and retry, or pass --discard to end it.")
    log(f"the Blender on port {port} (pid {pid}) does not answer or quit; ending it")
    if end(pid) and _wait_free(port, 10):
        return f"ended its Blender (pid {pid})"
    raise Refused(f"could not end the Blender (pid {pid}) on port {port}")


def reap(now: float | None = None, log=print) -> list[int]:
    """End each Forge-started Blender whose heartbeat is older than `HUNG_SECONDS` and which does
    not answer, remove the heartbeats of processes that have exited, and return the ids ended."""
    now = time.time() if now is None else now
    ended = []
    for path in sorted(session.lease_dir().glob("gui-*.json")):
        try:
            beat = json.loads(path.read_text(encoding="utf-8"))
            pid, created, tick = int(beat["pid"]), beat["created"], float(beat["tick"])
            port = int(beat["port"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if created is None or session._created(pid) != created:
            path.unlink(missing_ok=True)
            continue
        if now - tick < HUNG_SECONDS or not _is_blender(pid):
            continue
        if _state(port, tries=1) is not None:
            continue  # It answers, so its main thread runs; the heartbeat will catch up.
        log(f"the Blender on port {port} (pid {pid}) has not run for "
            f"{(now - tick) / 60:.0f} min and does not answer; ending it")
        if end(pid, created):
            ended.append(pid)
            path.unlink(missing_ok=True)
    return ended

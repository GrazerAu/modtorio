"""Close a Forge-started GUI Blender that nobody has used for a while, and leave a heartbeat.

A GUI Blender that `forge scene gui` starts stays open until someone closes it, and an agent
session can stay open for hours after its last command. Eleven such Blenders held about 2.4 GB of
GPU memory and about 26 GB of committed memory between them (docs/evidence/forge-gui-idle-2026-11-21).
`install`, which the launcher's boot script calls, registers a persistent timer that ends the
process once it has been idle for `FORGE_GUI_IDLE_MINUTES` (default 60, 0 off).

Activity is either of:

- a request the Blender Lab add-on served. Its poll timer calls
  `mcp_to_blender_server.timer_idle_reset()` after every poll that did work, read-only snippets
  included, so the timer wraps that module function. Scene updates are no signal: a read fires
  none, and playback fires them without anyone using Blender.
- input to this Blender: it is the foreground window and the machine's last input changed since
  the previous tick. A window merely left in front does not count.

A render, bake or compositing job running in this Blender also keeps it open. Without the
add-on's function the timer cannot see requests, so it never closes the Blender on idle.

Before it quits, it saves a copy of the open scene to `recovery_dir()` (`save_recovery`), because
`bpy.data.is_dirty` stays false after a script's edits. If the copy fails it stays open. A Blender
whose `is_dirty` is true is never closed: someone changed it through the GUI.

With the limit on, when the session that leased the port has ended, the Blender closes after
`OWNERLESS_SECONDS` without activity, by the same rules. Ended means two readings running found
the lease removed or neither its host nor its server running (`forge.session`). Only a lease
whose owners ran when the Blender started counts, so a pinned port that matches a file an ended
session left behind never closes on this rule.

Each tick writes `gui-<port>.json` in the lease folder with this process's id and creation time
and the tick's time. A Blender whose main thread is stuck stops ticking, and `forge scene reap`
(`forge.gui_reap`) ends one whose heartbeat is older than its limit. The name keeps it out of the
`port-*.json` glob of every engine version.

The decisions import no bpy, so system Python tests them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import time

ENV_IDLE = "FORGE_GUI_IDLE_MINUTES"
DEFAULT_IDLE_MINUTES = 60.0
MAX_IDLE_MINUTES = 7 * 24 * 60
TICK_SECONDS = 30.0
OWNERLESS_SECONDS = 120.0
RECOVERY_KEEP = 20
ADDON_SERVER = "bl_ext.user_default.mcp.mcp_to_blender_server"
# Jobs that keep a Blender open while they run, with or without requests.
BUSY_JOBS = ("RENDER", "OBJECT_BAKE", "COMPOSITE")
TAG = "_forge_gui_idle"


def _log(message: str) -> None:
    print(f"[forge] GUI idle: {message}", file=sys.stderr, flush=True)


def idle_seconds() -> float:
    """The idle limit in seconds; 0 when the limit is off."""
    value = os.environ.get(ENV_IDLE)
    if value is None or value == "":
        return DEFAULT_IDLE_MINUTES * 60
    try:
        minutes = float(value)
    except ValueError:
        minutes = -1
    if not 0 <= minutes <= MAX_IDLE_MINUTES:
        raise ValueError(f"{ENV_IDLE} must be a number of minutes from 0 to {MAX_IDLE_MINUTES}")
    return minutes * 60


def recovery_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".cache") / "forge" / "gui-recovery"


def heartbeat_path(folder: Path, port: int) -> Path:
    return Path(folder) / f"gui-{port}.json"


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Reading:
    now: float
    last_activity: float
    limit: float  # 0 when off.
    armed: bool  # Whether the add-on's requests are visible.
    owners_gone: bool
    dirty: bool
    rendering: bool


def verdict(r: Reading) -> str | None:
    """Why this Blender should close now, or None to keep it."""
    if not r.limit or not r.armed or r.dirty or r.rendering:
        return None
    idle = r.now - r.last_activity
    if r.owners_gone and idle >= OWNERLESS_SECONDS:
        return f"its session has ended and it has been idle for {idle:.0f} s"
    if idle >= r.limit:
        return f"idle for {idle / 60:.0f} min"
    return None


def prune(folder: Path, keep: int = RECOVERY_KEEP) -> None:
    """Keep the newest `keep` recovery copies."""
    copies = sorted(Path(folder).glob("*.blend"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in copies[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def recovery_name(filepath: str, now: datetime) -> str:
    stem = Path(filepath).stem if filepath else "untitled"
    return f"{stem}-{now:%Y%m%d-%H%M%S}-{os.getpid()}.blend"


def write_heartbeat(path: Path, record: dict) -> None:
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.replace(staged, path)


# ---------------------------------------------------------------------------
# Machine readings (Windows)
# ---------------------------------------------------------------------------

def _input_tick() -> int | None:
    """The machine's last input time in ms, None off Windows or on failure."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]

    info = Info(size=ctypes.sizeof(Info))
    if not ctypes.WinDLL("user32").GetLastInputInfo(ctypes.byref(info)):
        return None
    return info.time


def _foreground_is_me() -> bool:
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    window = user32.GetForegroundWindow()
    if not window:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
    return pid.value == os.getpid()


# ---------------------------------------------------------------------------
# The timer inside Blender
# ---------------------------------------------------------------------------

def save_recovery(bpy) -> Path:
    """Save a copy of the open scene to `recovery_dir()` and return its path; raise on failure.
    Release's close (`forge.gui_reap`) runs it inside Blender before it quits, as the idle close
    does."""
    folder = recovery_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / recovery_name(bpy.data.filepath, datetime.now())
    bpy.ops.wm.save_as_mainfile(filepath=str(target), copy=True, compress=True)
    if not target.exists():
        raise OSError(f"{target} was not written")
    prune(folder)
    return target


class Watch:
    def __init__(self, port: int, limit: float):
        from forge import session

        self.session = session
        self.port = port
        self.limit = limit
        self.last_activity = time.monotonic()
        self.armed = False
        self.ticks_unarmed = 0
        self.gone_readings = 0
        self.input_tick = _input_tick()
        self.folder = session.lease_dir()
        self.created = session._created(os.getpid()) if session.SUPPORTED else None
        # Only a lease a running session holds now is this Blender's. A file an ended session
        # left behind for a pinned port names owners that have already exited.
        lease = self._lease()
        self.leased = isinstance(lease, dict) and self._owned(lease)

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    def _arm(self) -> None:
        module = sys.modules.get(ADDON_SERVER)
        reset = getattr(module, "timer_idle_reset", None)
        if reset is None:
            self.ticks_unarmed += 1
            if self.ticks_unarmed == 4:
                _log(f"the add-on's {ADDON_SERVER}.timer_idle_reset is missing, so this Blender "
                     "never closes on idle")
            self.armed = False
            return
        if not getattr(reset, TAG, False):
            def counted(*args, _reset=reset, **kwargs):
                self.touch()
                return _reset(*args, **kwargs)

            setattr(counted, TAG, True)
            module.timer_idle_reset = counted
        self.armed = True

    def _input(self) -> None:
        now_input = _input_tick()
        if now_input is not None and now_input != self.input_tick and _foreground_is_me():
            self.touch()
        self.input_tick = now_input

    def _lease(self):
        """The lease of this port; None when it has been removed, False when unreadable."""
        try:
            return json.loads((self.folder / f"port-{self.port}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            return False

    def _owned(self, lease: dict) -> bool:
        return self.session._alive(lease.get("host")) or self.session._alive(lease.get("server"))

    def _owners_gone(self) -> bool:
        """Whether two readings running found the session ended. A lease being rewritten can read
        as unreadable for a moment, so that counts as owned."""
        if not self.leased:
            return False
        lease = self._lease()
        gone = lease is None or (isinstance(lease, dict) and not self._owned(lease))
        self.gone_readings = self.gone_readings + 1 if gone else 0
        return self.gone_readings >= 2

    def _beat(self, bpy) -> None:
        try:
            write_heartbeat(heartbeat_path(self.folder, self.port), {
                "port": self.port, "pid": os.getpid(), "created": self.created,
                "tick": time.time(), "idle_seconds": round(time.monotonic() - self.last_activity),
                "limit_seconds": self.limit, "armed": self.armed, "file": bpy.data.filepath,
                "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
            })
        except Exception as exc:  # noqa: BLE001 - a heartbeat must never stop the timer.
            _log(f"WARNING could not write the heartbeat ({exc})")

    def _close(self, bpy, why: str) -> bool:
        try:
            target = save_recovery(bpy)
        except Exception as exc:  # A copy that fails keeps the Blender open.
            _log(f"WARNING {why}, but the recovery copy failed ({exc}); staying open")
            self.touch()
            return False
        _log(f"{why}; saved a copy to {target} and quitting")
        self.touch()  # Should the quit not happen, the next close waits a full limit again.
        bpy.ops.wm.quit_blender()
        return True

    def tick(self) -> float:
        import bpy

        try:
            self._arm()
            self._input()
            dirty = bool(bpy.data.is_dirty)
            busy = any(bpy.app.is_job_running(job) for job in BUSY_JOBS)
            if busy:
                self.touch()
            why = verdict(Reading(time.monotonic(), self.last_activity, self.limit, self.armed,
                                  self._owners_gone(), dirty, busy))
            if why:
                self._close(bpy, why)
        except Exception as exc:  # The timer must keep running.
            _log(f"WARNING tick failed ({exc})")
        finally:
            self._beat(bpy)
        return TICK_SECONDS


_watch: Watch | None = None


def install(port: int) -> bool:
    """Start the idle timer and heartbeat in a GUI Blender. Returns whether it is on."""
    global _watch
    import bpy

    if bpy.app.background:
        return False
    limit = idle_seconds()
    _watch = Watch(int(port), limit)
    tick = _watch.tick
    bpy.app.timers.register(tick, first_interval=1.0, persistent=True)
    _log(f"on, port {port}, " + (f"closes after {limit / 60:g} min idle" if limit
                                 else "idle limit off; heartbeat only"))
    return True

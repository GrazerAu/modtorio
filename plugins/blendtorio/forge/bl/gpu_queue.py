"""Per-user queue for the Cycles GPU: one job at a time, served close to arrival order.

Concurrent headless Blender processes run by one Windows user take the GPU one job at a time
instead of sharing it. A job is one process's GPU work from its first render or bake until it has
gone `IDLE_SECONDS` without any, or exits. The process keeps its ticket and its synced scene
between frames, so a 300-frame run queues once. When each frame queued on its own, such a run
waited behind every other process at every frame and synced its scene again each time
(docs/evidence/forge-gpu-jobs-2026-11-21).

Two limits stop a job keeping the GPU from work that needs it. A watch thread closes the ticket
of a process that has stopped rendering, since no handler fires when a process turns to other
work. A holder past `FORGE_GPU_TURN_SECONDS` (default 600) gives the GPU up at its next frame end
when another process waits, and queues again behind it. A short render so waits at most one turn
for each long run ahead of it, and a job shorter than a turn is never interrupted. A turn of 0
gives the GPU up at every frame end another process waits for.

The queue is a directory of empty ticket files named
`<seq>-<pid>-<nonce>.ticket`. A new ticket takes the highest sequence number
present plus one, so a process that re-requests the GPU straight after
releasing it queues behind every waiter. Reading the highest number and
creating the file are two steps, so two processes can take the same number.
After creating its ticket, a process scans again. If any other ticket has the
same or a higher number, it removes its own, waits 0 to 2 ms and takes a new
number. Two processes that arrive within that window may therefore swap
places. The first `FORGE_GPU_SLOTS` (default 1) live tickets hold the GPU.
A process that still frees its ticket at every frame end follows the same rules, so it and a
process that keeps its ticket for a job never render at once. It queues again behind the job
after each frame, so beside a job longer than a turn it renders about one frame a turn. Restart
such a process on the current module.

A ticket is live while its process holds the file open. On Windows the open
handle shares no delete access, so a waiter tests a ticket ahead of it by
deleting it: success means the owner's handle is gone because the process
released, exited, crashed or was killed, and a sharing violation means the
owner is alive. On POSIX the owner holds an exclusive `flock` and the waiter
tries a non-blocking one. The PID in the name is only for log lines and for
recognising this process's own tickets, so a reused PID cannot keep a dead
ticket alive.

Among queued processes, only slot holders keep a scene on the GPU. GUI Blenders, which never
queue, render a Rendered viewport and their own renders on the GPU beside them
(`forge.bl.rig.gui_device`). A render with `use_persistent_data` on leaves its
synced scene in device memory, 1.6 GB for a small Cycles scene, and a process waiting for a slot
would keep it there while the holders render. With the rest of the card in use, the holder's
memory then went partly to shared system memory, and its frames took 14 to 118 s instead of 1 s
(docs/evidence/forge-render-speed-2026-10-24). So a process frees what persistent data kept
before it waits for a slot, and a holder frees it before giving its turn up. A process that never
waits keeps its data. The watch thread cannot free it, because only Blender's main thread may
change a scene, so a process whose ticket closed while idle keeps its data until it next waits.

`install(either=True)` lets a process render on the CPU when the GPU is taken. It chooses at its
first GPU render or bake: the GPU if a slot is free, else the CPU, else whichever frees first.
The CPU is free when one of `CPU_SLOTS` is, at least `CPU_IDLE_SHARE` of the machine's processor
time is idle and `CPU_FREE_GB` of memory is free, since CPU renders that never queue and other
work use both. The machine must read so `CPU_STEADY_READINGS` times running, because a busy
machine reads free now and then. The choice holds for the life of the process, because frames of one animation
rendered on both devices could differ. A CPU job holds a ticket in the `cpu` subdirectory under
the same rules and runs at below-normal priority, which leaves it the cores that the GPU job's
scene sync and the GUI sessions do not use. The caller opts in because only it knows the run is
short: a frame takes about five times as long on the CPU here, and a shipped sprite or a measured
bake must not change with what else was rendering.

`install()` registers persistent handlers once in a background Blender process.
A GUI session never installs them. `FORGE_GPU_QUEUE=0` disables the queue and
`FORGE_GPU_QUEUE_DIR` moves it, for tests; the default is one directory per
user under `%LOCALAPPDATA%`, whatever worktree or store configuration a
process runs from. When `FORGE_GPU_WAIT_LOG` names a file, each acquisition
appends the seconds it waited there, so the process that launched a Blender run
can total its queue wait (`waited`). Renders and bakes that are not Cycles on the GPU never
queue. If the queue directory is unusable, the render logs a warning and runs
without the queue.

Blender 5.2 fires no `object_bake_*` handler for a background bake, exec or
invoke, so the bake handlers only cover a build that does fire them. Wrap a
background bake in `hold()` to count it in the job.

The ticket logic imports no bpy, so system Python can test it.
"""

from __future__ import annotations

import atexit
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import random
import re
import secrets
import tempfile
import threading
import time

ENV_SWITCH = "FORGE_GPU_QUEUE"
ENV_SLOTS = "FORGE_GPU_SLOTS"
ENV_DIR = "FORGE_GPU_QUEUE_DIR"
ENV_WAIT_LOG = "FORGE_GPU_WAIT_LOG"
ENV_TURN = "FORGE_GPU_TURN_SECONDS"
MAX_SLOTS = 64
MAX_TURN = 86400
# A process that starts no GPU work for this long has ended its job. It spans the scene reload
# between two views of one build, and is the most a process that turned to other work wastes.
IDLE_SECONDS = 20.0
# One CPU render uses every core, and each keeps its scene in system memory.
CPU_SLOTS = 1
CPU_TRY_SECONDS = 1.0
# What a CPU job needs of the machine. With under half the processor time idle a frame takes over
# ten times its GPU time, and a render that pages takes longer than any wait for the GPU.
CPU_IDLE_SHARE = 0.5
CPU_FREE_GB = 4.0
CPU_SAMPLE_SECONDS = 0.2
# A machine with every core busy read free on 1 reading in 12, and one such reading would set
# the device for the life of the process.
CPU_STEADY_READINGS = 5
POLL_SECONDS = 0.05
NOTE_SECONDS = 60.0
TAG = "_forge_gpu_queue"

_TICKET = re.compile(r"^(\d+)-(\d+)-([0-9a-f]+)\.ticket$")


def _log(message: str) -> None:
    print(f"[forge] GPU queue: {message}", flush=True)


# ---------------------------------------------------------------------------
# Machine controls
# ---------------------------------------------------------------------------

def enabled() -> bool:
    value = os.environ.get(ENV_SWITCH)
    if value is not None and value not in ("0", "1"):
        raise ValueError(f"{ENV_SWITCH} must be 0 or 1")
    return value != "0"


def _whole(name: str, default: int, low: int, high: int) -> int:
    value = os.environ.get(name)
    if value is None:
        return default
    if not value.isascii() or not value.isdecimal() or not low <= int(value) <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return int(value)


def slots() -> int:
    return _whole(ENV_SLOTS, 1, 1, MAX_SLOTS)


def turn_seconds() -> int:
    """How long a holder keeps the GPU before it gives it up to a waiting process."""
    return _whole(ENV_TURN, 600, 0, MAX_TURN)


def note_wait(seconds: float) -> None:
    """Append the seconds one acquisition waited to the file `FORGE_GPU_WAIT_LOG` names, if any.
    A file that cannot be written is logged, never raised, so the render still runs."""
    path = os.environ.get(ENV_WAIT_LOG)
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as log:
            log.write(f"{seconds:.3f}\n")
    except OSError as exc:
        _log(f"WARNING could not record the wait in {path} ({exc})")


def waited(path: Path) -> float:
    """The seconds a wait log records in total; 0 for a missing file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return 0.0
    return sum(float(line) for line in text.split() if line)


def queue_dir() -> Path:
    override = os.environ.get(ENV_DIR)
    if override is not None:
        if not override.strip():
            raise ValueError(f"{ENV_DIR} must name a directory")
        return Path(override)
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "forge" / "gpu-queue"
    return Path(tempfile.gettempdir()) / "forge-gpu-queue"


def cpu_dir() -> Path:
    """The CPU jobs' queue. A scan of the GPU queue skips it, since it has no ticket's name."""
    return queue_dir() / "cpu"


# ---------------------------------------------------------------------------
# Ticket files: an open handle is the owner's liveness
# ---------------------------------------------------------------------------

if os.name == "nt":
    def _open_ticket(path: Path) -> int:
        """Create the ticket exclusively and keep it open; the handle shares no delete access."""
        return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)

    _undeletable: set[str] = set()

    def _reclaim(path: Path) -> bool | None:
        """Remove a ticket nobody holds open. True removed, False held, None already gone."""
        try:
            os.unlink(path)
            return True
        except FileNotFoundError:
            return None
        except PermissionError as exc:
            # A sharing violation (32) is a live owner's open handle. Anything else, such as a
            # read-only attribute or an ACL (5), leaves a ticket no waiter can clear.
            if getattr(exc, "winerror", None) != 32 and str(path) not in _undeletable:
                _undeletable.add(str(path))
                _log(f"WARNING: cannot remove the ticket {path} ({exc}); delete it by hand")
            return False

    def _close_ticket(fd: int, path: Path) -> bool:
        """Close, then remove. False when the file is still there."""
        os.close(fd)
        for _ in range(3):
            try:
                path.unlink(missing_ok=True)
                return True
            except PermissionError:
                time.sleep(0.01)  # A scanner can hold a closed ticket open briefly.
        return False
else:
    import fcntl

    def _open_ticket(path: Path) -> int:
        """Lock a private file, then link it to the ticket name, so no ticket is ever unlocked."""
        staging = path.with_name(f".{path.name}.new")
        fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.link(staging, path)
        except BaseException:
            os.close(fd)
            raise
        finally:
            os.unlink(staging)
        return fd

    def _reclaim(path: Path) -> bool | None:
        try:
            fd = os.open(path, os.O_RDONLY)
        except FileNotFoundError:
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        else:
            try:
                os.unlink(path)
                return True
            except FileNotFoundError:
                return None
        finally:
            os.close(fd)

    def _close_ticket(fd: int, path: Path) -> bool:
        """Remove while still locked, then close, so a waiter never sees it unheld."""
        try:
            path.unlink(missing_ok=True)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)


# Tickets this process closed but could not remove. Any waiter can remove
# them as well, since nobody holds them open.
_unremoved: set[Path] = set()


def _keep_for_retry(path: Path, log) -> None:
    if path not in _unremoved:
        _unremoved.add(path)
        log(f"WARNING cannot remove {path} yet; it no longer blocks other processes")


def _retry_unremoved() -> None:
    for path in list(_unremoved):
        try:
            path.unlink(missing_ok=True)
            _unremoved.discard(path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Ticket queue
# ---------------------------------------------------------------------------

@dataclass(frozen=True, order=True)
class Ticket:
    seq: int
    pid: int
    nonce: str

    @property
    def name(self) -> str:
        return f"{self.seq:012d}-{self.pid}-{self.nonce}.ticket"

    @classmethod
    def parse(cls, name: str) -> Ticket | None:
        match = _TICKET.match(name)
        return cls(int(match[1]), int(match[2]), match[3]) if match else None


class GpuQueue:
    """One process's place in the queue.

    A process never waits for its own tickets: the queue orders processes, and
    two GPU calls in one background Blender process cannot run at once.
    """

    def __init__(self, root: Path, slots: int = 1, poll: float = POLL_SECONDS, log=_log,
                 note_every: float = NOTE_SECONDS):
        self.root = Path(root)
        self.slots = slots
        self.poll = poll
        self.log = log
        self.note_every = note_every
        self.ticket: Ticket | None = None
        self._fd: int | None = None

    def _tickets(self) -> list[Ticket]:
        try:
            names = [entry.name for entry in os.scandir(self.root)]
        except FileNotFoundError:
            return []
        return sorted(t for t in map(Ticket.parse, names) if t is not None)

    def _enqueue(self) -> Ticket:
        """Take the next number, keeping it only if no other ticket has it or a later one."""
        pid = os.getpid()
        self.root.mkdir(parents=True, exist_ok=True)
        while True:
            seq = max((t.seq for t in self._tickets()), default=0) + 1
            me = Ticket(seq, pid, secrets.token_hex(4))
            self._fd = _open_ticket(self.root / me.name)
            self.ticket = me  # Owned from here, so an error below still closes it.
            if all(t.seq < seq for t in self._tickets() if t != me):
                return me
            self._drop()
            time.sleep(random.uniform(0, 0.002))

    def _live(self, tickets: list[Ticket], me: Ticket) -> list[Ticket]:
        """Those of `tickets` that another process holds open, removing any that nobody holds."""
        live = []
        for ticket in tickets:
            removed = _reclaim(self.root / ticket.name)
            if removed:
                self.log(f"removed the stale ticket of pid {ticket.pid}")
            elif removed is False and ticket.pid != me.pid:
                live.append(ticket)
        return live

    def _ahead(self, me: Ticket) -> list[Ticket] | None:
        """Live tickets of other processes ahead of mine; None when mine is missing."""
        tickets = self._tickets()
        if me not in tickets:
            return None
        return self._live(tickets[:tickets.index(me)], me)

    def has_waiters(self) -> bool:
        """Whether another process waits for a slot while this one holds a slot.

        A holder shares the slots with at most `slots - 1` other holders, so that many other
        live tickets or more means one of them waits."""
        me = self.ticket
        if me is None:
            return False
        return len(self._live([t for t in self._tickets() if t != me], me)) >= self.slots

    @property
    def held(self) -> bool:
        return self.ticket is not None

    def try_acquire(self) -> bool:
        """Take a slot if one is free now, and leave the queue if none is."""
        if self.ticket is not None:
            raise RuntimeError("this GPU queue entry is already held")
        _retry_unremoved()
        try:
            ahead = self._ahead(self._enqueue())
            if ahead is not None and len(ahead) < self.slots:
                return True
            self._drop()
            return False
        except BaseException:
            self.release()
            raise

    def acquire(self, before_wait=None, give_up=None) -> float:
        """Queue, wait for a slot and return the seconds waited.

        `before_wait` runs once, when this process first finds every slot taken. `give_up` runs
        at each poll that finds every slot taken. When it returns true the wait ends with no
        ticket, so `held` is false."""
        if self.ticket is not None:
            raise RuntimeError("this GPU queue entry is already held")
        _retry_unremoved()
        started = time.monotonic()
        note_at = started + self.note_every
        waiting = False
        try:
            me = self._enqueue()
            while True:
                ahead = self._ahead(me)
                if ahead is None:
                    self._drop()  # The ticket was removed by hand; queue again at the back.
                    me = self._enqueue()
                    continue
                now = time.monotonic()
                if len(ahead) < self.slots:
                    if waiting:
                        self.log(f"acquired after {now - started:.1f} s")
                    return now - started
                holders = ", ".join(str(t.pid) for t in ahead[:self.slots])
                if give_up is not None and give_up():
                    self._drop()
                    return now - started
                if not waiting:
                    self.log(f"waiting for pid {holders} ({len(ahead)} ahead)")
                    waiting = True
                    if before_wait is not None:
                        before_wait()
                elif now >= note_at:
                    self.log(f"still waiting for pid {holders} after {now - started:.0f} s "
                             f"({len(ahead)} ahead)")
                    note_at += self.note_every
                time.sleep(self.poll)
        except BaseException:
            self.release()
            raise

    def _drop(self) -> None:
        ticket, fd = self.ticket, self._fd
        self.ticket = self._fd = None
        if ticket is not None and fd is not None:
            path = self.root / ticket.name
            if not _close_ticket(fd, path):
                _keep_for_retry(path, self.log)

    def release(self) -> None:
        self._drop()
        _retry_unremoved()


# ---------------------------------------------------------------------------
# Blender handlers
# ---------------------------------------------------------------------------

# Keys of the GPU calls in progress in this process. The ticket is taken at the first and kept
# after the last, until the job ends, so a render inside a held bake or `hold()` never queues
# behind itself and the next frame does not queue at all.
_held: set = set()
_active: GpuQueue | None = None
_since = 0.0  # When this process took the ticket it holds.
_idle_from = 0.0  # When its last GPU call ended.
# The watch thread closes an idle ticket, so every read and write of the state above takes this.
_lock = threading.RLock()
_watcher: threading.Thread | None = None
_exit_registered = False
# True from a free until a render ends, while there is nothing new for persistent data to keep.
_freed = False
# Whether this process may render on the CPU when the GPU is taken, and the device it chose.
_either = False
_device: str | None = None


def _uses_gpu(scene) -> bool:
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    if scene.render.engine != "CYCLES" or scene.cycles.device != "GPU":
        return False
    try:
        return bpy.context.preferences.addons["cycles"].preferences.compute_device_type != "NONE"
    except (AttributeError, KeyError):
        return True


def _free_kept(when: str) -> None:
    """Free the render data each scene's `use_persistent_data` kept, keeping the setting on.

    Turning the setting off frees the engine a scene's last render kept
    (`rna_Scene_use_persistent_data_update` calls `RE_FreePersistentData`), unless the engine is
    flagged as rendering. Blender sets that flag only inside `RE_engine_render`, after
    `render_pre` and before `render_post`, so a free from either handler takes effect at once. The
    render that `render_pre` starts copied the setting before the handler ran, so it keeps its
    data again. After a free it does nothing until a render ends. A failure is logged, never
    raised, so the render still queues."""
    global _freed
    import bpy

    if _freed:
        return
    started = time.monotonic()
    try:
        kept = [s for s in bpy.data.scenes if s.render.use_persistent_data]
        for scene in kept:
            scene.render.use_persistent_data = False
            scene.render.use_persistent_data = True
    except Exception as exc:  # A scene it cannot set must not stop the render queueing.
        _log(f"WARNING could not free the render data kept by persistent data ({exc})")
        return
    _freed = True
    if kept:
        _log(f"freed the render data kept by persistent data {when} "
             f"({time.monotonic() - started:.2f} s)")


def _kernel32():
    """A private handle on kernel32, so the argument types set here reach no other caller."""
    import ctypes

    return ctypes.WinDLL("kernel32", use_last_error=True)


def _lower_priority() -> None:
    """Run this process below normal priority. A failure is logged, never raised."""
    try:
        if os.name == "nt":
            import ctypes

            kernel = _kernel32()
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            if not kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000):  # Below normal.
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.nice(5)
    except Exception as exc:
        _log(f"WARNING could not lower this process's priority ({exc})")


def _machine() -> tuple[float, float]:
    """The share of processor time idle over `CPU_SAMPLE_SECONDS`, and the free memory in GB."""
    if os.name != "nt":
        idle = 1.0 - os.getloadavg()[0] / (os.cpu_count() or 1)
        return max(0.0, idle), os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**30
    import ctypes
    from ctypes import wintypes

    kernel = _kernel32()

    def times() -> tuple[int, int]:
        idle, system, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user)):
            raise ctypes.WinError(ctypes.get_last_error())
        ticks = [(t.dwHighDateTime << 32) | t.dwLowDateTime for t in (idle, system, user)]
        return ticks[0], ticks[1] + ticks[2]  # Kernel time includes idle time.

    class Memory(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD),
                    *((name, ctypes.c_ulonglong) for name in (
                        "total", "free", "page_total", "page_free", "virtual_total",
                        "virtual_free", "extended_free"))]

    memory = Memory(length=ctypes.sizeof(Memory))
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise ctypes.WinError(ctypes.get_last_error())
    idle_before, all_before = times()
    time.sleep(CPU_SAMPLE_SECONDS)
    idle_after, all_after = times()
    return (idle_after - idle_before) / max(1, all_after - all_before), memory.free / 2**30


def _cpu_free() -> bool:
    """Whether the machine has the idle processor time and the memory a CPU render needs. A
    reading that fails counts as not free, so the process waits for the GPU."""
    try:
        idle, memory = _machine()
    except Exception as exc:
        _log(f"WARNING could not read the machine's load ({exc})")
        return False
    return idle >= CPU_IDLE_SHARE and memory >= CPU_FREE_GB


def _cpu_taker(cpu: GpuQueue):
    """A check for `GpuQueue.acquire` to run while it waits: take a ticket of `cpu` once the
    machine has read free `CPU_STEADY_READINGS` times running, `CPU_TRY_SECONDS` apart."""
    last, free = None, 0

    def take() -> bool:
        nonlocal last, free
        now = time.monotonic()
        if last is not None and now - last < CPU_TRY_SECONDS:
            return False
        last = now
        free = free + 1 if _cpu_free() else 0
        return free >= CPU_STEADY_READINGS and cpu.try_acquire()

    return take


def _wants(scene) -> bool:
    """Whether a call needs a ticket. A process that chose the CPU renders this scene on it.

    Blender 5.2.2 reads the Cycles device after `render_pre`, so a change made in that handler
    applies to the render that fired it (docs/evidence/forge-gpu-jobs-2026-11-21)."""
    if not enabled():
        return False
    if _device != "CPU":
        return _uses_gpu(scene)
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    if scene.render.engine != "CYCLES":
        return False
    scene.cycles.device = "CPU"
    return True


def _take() -> GpuQueue:
    """Wait for a ticket on the device this process renders on, choosing the device first in a
    process that may use either."""
    global _device

    def free():
        _free_kept("before waiting")

    if _device == "CPU":
        entry = GpuQueue(cpu_dir(), CPU_SLOTS)
        note_wait(entry.acquire(before_wait=free))
        return entry
    entry = GpuQueue(queue_dir(), slots())
    if not _either or _device == "GPU":
        note_wait(entry.acquire(before_wait=free))
        return entry
    cpu = GpuQueue(cpu_dir(), CPU_SLOTS)
    note_wait(entry.acquire(before_wait=free, give_up=_cpu_taker(cpu)))
    if entry.held:
        _device = "GPU"
        return entry
    _device = "CPU"
    _lower_priority()
    _log("the GPU is taken, so this process renders on the CPU")
    return cpu


def _release_when_idle() -> None:
    """Close the ticket once this process has started no GPU call for `IDLE_SECONDS`.

    It only closes the ticket file. It leaves persistent data alone, which only Blender's main
    thread may free."""
    global _active, _watcher
    while True:
        time.sleep(min(1.0, IDLE_SECONDS / 4))
        with _lock:
            if _active is None:
                _watcher = None
                return
            if _held or time.monotonic() - _idle_from < IDLE_SECONDS:
                continue
            _active.release()
            _active = _watcher = None
            _log(f"released after {IDLE_SECONDS:.0f} s without GPU work")
            return


def _enter(key, scene) -> bool:
    global _active, _since, _watcher
    with _lock:
        if key in _held:
            return False
        if _held:
            _held.add(key)
            return True
    if not _wants(scene):
        return False
    with _lock:
        if _active is not None:  # The job goes on with the ticket it kept.
            _held.add(key)
            return True
    try:
        entry = _take()
    except OSError as exc:
        _log(f"WARNING unavailable ({exc}); rendering without it")
        return False
    if _device == "CPU":
        _wants(scene)  # The device may have been chosen after the first check.
    with _lock:
        _active, _since = entry, time.monotonic()
        _held.add(key)
        if _watcher is None:
            _watcher = threading.Thread(target=_release_when_idle, name="forge-gpu-queue",
                                        daemon=True)
            _watcher.start()
    return True


def _leave(key) -> None:
    global _active, _idle_from
    with _lock:
        if key not in _held:
            return
        _held.discard(key)
        if _held or _active is None:
            return
        entry, _idle_from = _active, time.monotonic()
        held_for = _idle_from - _since
    if held_for < turn_seconds():
        return
    try:
        waited_for = entry.has_waiters()
    except OSError:
        waited_for = False
    if not waited_for:
        return
    _free_kept("for a waiting process")
    with _lock:
        if _active is entry:
            entry.release()
            _active = None
            _log(f"gave the turn up to a waiting process after {held_for:.0f} s")


def release_all() -> None:
    """Release this process's ticket whatever holds it. Runs at interpreter exit."""
    global _active
    with _lock:
        _held.clear()
        if _active is not None:
            _active.release()
            _active = None
    _retry_unremoved()


def _scene(args):
    return next((a for a in args if hasattr(a, "render") and hasattr(a, "cycles")), None)


def _render_pre(*args):
    _enter("render", _scene(args))


def _render_ended() -> None:
    """A render that ran may have kept data, so the next free cannot be skipped."""
    global _freed
    _freed = False
    _leave("render")


def _render_post(*args):
    _render_ended()


def _render_cancel(*args):
    _render_ended()  # An animation frame that is cancelled fires no render_post.


def _render_complete(*args):
    _leave("render")  # Backstop for a render_pre that saw no post or cancel.


def _bake_pre(*args):
    _enter("bake", _scene(args))


def _bake_complete(*args):
    _leave("bake")


def _bake_cancel(*args):
    _leave("bake")


HOOKS = (
    ("render_pre", _render_pre), ("render_post", _render_post), ("render_cancel", _render_cancel),
    ("render_complete", _render_complete), ("object_bake_pre", _bake_pre),
    ("object_bake_complete", _bake_complete), ("object_bake_cancel", _bake_cancel),
)
for _name, _fn in HOOKS:
    setattr(_fn, TAG, _name)


def install(either: bool = False) -> bool:
    """Register the queue handlers once per background Blender process.

    Returns whether the queue is active. Handlers are persistent, so loading a
    .blend or resetting to factory settings keeps them. A reloaded copy of
    this module finds the existing handlers and adds none. `either` lets this process render
    on the CPU when the GPU is taken.
    """
    global _exit_registered, _either
    import bpy

    if not getattr(bpy.app, "background", False) or not enabled():
        return False
    count, root = slots(), queue_dir()
    turn_seconds()
    _either = _either or either
    handlers = bpy.app.handlers
    added = False
    for name, fn in HOOKS:
        hooks = getattr(handlers, name)
        if any(getattr(f, TAG, None) == name for f in hooks):
            continue
        hooks.append(handlers.persistent(fn))
        added = True
    if not _exit_registered:
        atexit.register(release_all)
        _exit_registered = True
    if added:
        _log(f"on, {count} slot{'s' if count != 1 else ''} at {root}, one job at a time")
    return True


@contextmanager
def hold(scene=None):
    """Count GPU work that fires no render handler in this process's job.

    A no-op outside background Blender, when disabled, or when the scene does
    not use Cycles on the GPU. Nested holds and renders inside share one ticket.
    """
    import bpy

    key = object()
    entered = bool(getattr(bpy.app, "background", False)) and _enter(key, scene)
    try:
        yield
    finally:
        if entered:
            _leave(key)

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
time is idle and `CPU_FREE_GB` of memory is free, since GUI renders, which never queue, and other
work use both. The machine must read so `CPU_STEADY_READINGS` times running, because a busy
machine reads free now and then. The choice holds up to the CPU limit below, because frames of one animation
rendered on both devices could differ. A CPU job holds a ticket in the `cpu` subdirectory under
the same rules and runs at below-normal priority, which leaves it the cores that the GPU job's
scene sync and the GUI sessions do not use. The caller opts in because only it knows the run is
short: a frame takes about five times as long on the CPU here, and a shipped sprite or a measured
bake must not change with what else was rendering.

No background process renders on the CPU while the GPU is free, however it came to the CPU:
`FORGE_CYCLES_DEVICE`, a script that sets `scene.cycles.device`, or one that never selects a GPU
backend. It looks before each frame and moves for the rest of the job. While the GPU is taken a
short job goes on with the CPU. A large one waits for the GPU, so that it does not hold up quick
work: over `CPU_MAX_FRAMES` frames by its declared or expected total, or `CPU_MAX_SECONDS` spent.
A job that waits for the CPU slot takes the GPU if that frees first. The rule moves no bake, no
render inside `hold()`, no `--cycles-device CPU` and no `FORGE_GPU_QUEUE=0`, but once a frame has
moved the job its later bakes run on the GPU too.

`install(cpu=True)` puts a process that renders only on the CPU, by `FORGE_CYCLES_DEVICE=CPU` or
for want of a GPU backend, in the same CPU queue at normal priority (owner, 2026-12-12). It waits
for the CPU slot without the machine checks, because it has no other device, so two CPU renders
that each use every core take turns and the widget shows it as a CPU job.

When a process's ticket closes, it appends one JSON line to `history.jsonl` in the queue
directory: the build, stage and output folder its command line names, the device, the seconds
held and waited, the frames rendered and cancelled, and why it closed (`idle`, `turn` or `exit`).
`job_s` adds the turns an earlier `turn` line gave up, so a job's length counts every turn.
`scripts/queue_widget.ps1` reads it for recent jobs and typical lengths. A process that is killed
or crashes writes no line. The file moves to `history.1.jsonl` past `HISTORY_MAX_BYTES`.

While a job holds its ticket, each frame end rewrites `progress/<pid>.json` in the queue directory:
the job's start, frames rendered, the end times of its last frames, and the pass that `expect()`
declared with its frame count and frames done. The widget reads it for a job's frame, pace and
ETA. The job's end removes it; a killed process leaves it, and the next process to publish
removes files a day old.

`install()` registers persistent handlers once in a background Blender process.
A GUI session never installs them. A script that selects the GPU itself never calls it; Forge's
Blender startup module, which `forge setup` puts on `BLENDER_SYSTEM_SCRIPTS`, queues such a render
through `join()` when it starts. `FORGE_GPU_QUEUE=0` disables the queue and
`FORGE_GPU_QUEUE_DIR` moves it, for tests; the default is `~/.forge/gpu-queue`, one directory
per user whatever worktree or store configuration a process runs from. It is not under
`%LOCALAPPDATA%`, because a packaged Windows app, such as the Claude desktop app, redirects its
processes' writes there to a private copy, which split the queue between Blenders started inside
and outside the app. When `FORGE_GPU_WAIT_LOG` names a file, each acquisition
appends the seconds it waited there, so the process that launched a Blender run
can total its queue wait (`waited`). Renders and bakes that are not Cycles never queue, and a
process on the GPU queues only its GPU ones. If the queue directory is unusable, the render logs a warning and runs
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
import json
import itertools
import os
from pathlib import Path
import random
import re
import secrets
import sys
import threading
import time

ENV_SWITCH = "FORGE_GPU_QUEUE"
ENV_SLOTS = "FORGE_GPU_SLOTS"
ENV_DIR = "FORGE_GPU_QUEUE_DIR"
ENV_WAIT_LOG = "FORGE_GPU_WAIT_LOG"
ENV_TURN = "FORGE_GPU_TURN_SECONDS"
ENV_CPU_MAX = "FORGE_CYCLES_CPU_FRAMES"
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
# What a background job may render on the CPU while the GPU is taken (owner, 2026-12-26). Past
# either it waits for the GPU. `ENV_CPU_MAX` changes the frames, and 0 leaves a test on the CPU.
CPU_MAX_FRAMES = 12
CPU_MAX_SECONDS = 60.0
MULTI_FRAME_STAGES = frozenset({
    "render", "review-render", "belt", "structure", "rotated", "resource", "item",
})
POLL_SECONDS = 0.05
NOTE_SECONDS = 45.0
TAG = "_forge_gpu_queue"
HISTORY = "history.jsonl"
PROGRESS = "progress"
# Frame ends a progress file keeps, for the widget's pace.
PROGRESS_ENDS = 12
STALE_PROGRESS_SECONDS = 86400.0
HISTORY_MAX_BYTES = 1_000_000

_TICKET = re.compile(r"^(\d+)-(\d+)-([0-9a-f]+)\.ticket$")


_events = itertools.count()
_last_sample = None


def _stats(*args):
    """Only explicit sample numbers are milestones, not elapsed time in a stats string."""
    global _last_sample
    for text in args:
        if isinstance(text, str):
            match = re.search(r"\bSample\s+(\d+)(?:\s*/\s*\d+)?", text, re.I)
            if match:
                now = time.monotonic()
                sample = int(match.group(1))
                if _last_sample is None or (sample != _last_sample[0] and now - _last_sample[1] >= 5):
                    _last_sample = (sample, now)
                    _signal(f"sample {sample}")


def _signal(phase):
    """Only a managed child reports to its own controller. Never change a scene."""
    target = os.getenv("FORGE_WORKER_STATE")
    if not target or not os.getenv("FORGE_WORKER_REQUEST"):
        return
    try:
        Path(target).write_text(f"{next(_events)}|{phase}", encoding="utf-8")
    except OSError:
        pass  # Diagnostics must never interfere with rendering or ticket release.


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
    return Path.home() / ".forge" / "gpu-queue"


def cpu_dir() -> Path:
    """The CPU jobs' queue. A scan of the GPU queue skips it, since it has no ticket's name."""
    return queue_dir() / "cpu"


def progress_dir() -> Path:
    """Live job progress, one `<pid>.json` per job. A scan of the GPU queue skips it, since it has
    no ticket's name."""
    return queue_dir() / PROGRESS


def job_args(argv: list[str] | None = None) -> dict:
    """The build, stage, output folder and script a Blender command line names. The last
    `module.function(` call of a `--python-expr` adds to the stage as `<stage> / <call>`, as the
    queue widget reads it, so the key of a job is the same in its history and in the widget."""
    argv = sys.argv if argv is None else argv

    def value(*flags: str) -> str | None:
        for flag in flags:
            if flag in argv[:-1]:
                return argv[argv.index(flag) + 1]
        return None

    stage = value("--stage")
    expr = value("--python-expr")
    calls = re.findall(r"\b(\w+\.\w+)\(", expr) if expr else []
    if calls:
        stage = " / ".join(s for s in (stage, calls[-1]) if s)
    script = value("-P", "--python")
    return {"build": value("--build"), "stage": stage, "out": value("--out"),
            "script": Path(script).name if script else None}


def record(entry: dict, root: Path | None = None) -> None:
    """Append one line to the queue's history, moving a full file aside first. A failure is
    logged, never raised, so the render still runs."""
    path = (queue_dir() if root is None else Path(root)) / HISTORY
    try:
        if path.exists() and path.stat().st_size > HISTORY_MAX_BYTES:
            os.replace(path, path.with_name("history.1.jsonl"))
        with open(path, "a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")
    except OSError as exc:
        _log(f"WARNING could not record the job in {path} ({exc})")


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
        # Look first, so that a try that cannot succeed never shows up as a waiting process.
        if len(self._live(self._tickets(), Ticket(0, os.getpid(), ""))) >= self.slots:
            return False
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
                    _signal("waiting CPU ticket" if self.root == cpu_dir() else "waiting GPU ticket")
                    self.log(f"waiting for pid {holders} ({len(ahead)} ahead)")
                    waiting = True
                    if before_wait is not None:
                        before_wait()
                elif now >= note_at:
                    _signal("waiting CPU ticket" if self.root == cpu_dir() else "waiting GPU ticket")
                    self.log(f"still waiting for pid {holders} after {now - started:.0f} s "
                             f"({len(ahead)} ahead)")
                    note_at += self.note_every
                time.sleep(self.poll)
        except BaseException:
            self.release()
            raise
        finally:
            if waiting:
                _signal("device wait ended")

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
# The job's figures for its history line: seconds held in turns it gave up, seconds waited, frames.
_job = {"held": 0.0, "waited": 0.0, "frames": 0, "cancelled": 0}
# What the widget shows of the job: when it took its first ticket, the end times of its last
# frames, and the pass `expect` declared with its frame count and frames done.
_progress = {"started": None, "ends": [], "label": None, "total": None, "done": 0, "since": None}
_pruned = False
# Seconds this process rendered on the CPU, when its current CPU frame started, whether it was
# moved to the GPU, and whether it found no GPU to move to.
_cpu_seconds = 0.0
_cpu_since: float | None = None
_cpu_moved = False
_no_gpu = False


def _ended(reason: str, held: float) -> None:
    """Record that this process's ticket closed. A `turn` keeps the job's figures for its next
    turn; an `idle` or `exit` ends the job."""
    record({"end": round(time.time(), 1), "pid": os.getpid(), "device": _device or "GPU",
            "request": os.getenv("FORGE_WORKER_REQUEST"), "frame_kind": "callback",
            "reason": reason, "held_s": round(held, 1), "job_s": round(_job["held"] + held, 1),
            "waited_s": round(_job["waited"], 1), "frames": _job["frames"],
            "cancelled": _job["cancelled"], **job_args()})
    if reason == "turn":
        _job["held"] += held
    else:
        _job.update(held=0.0, waited=0.0, frames=0, cancelled=0)
        _progress.update(started=None, ends=[])
        # A pass declared but not finished belongs to the next job of this process.
        if _progress["total"] is None or _progress["done"] >= _progress["total"]:
            _progress.update(label=None, total=None, done=0, since=None)
        _unpublish()


def expect(total: int, label: str | None = None) -> None:
    """Declare that this process's next `total` renders are one pass named `label`, so the queue
    widget shows the pass's frame `done/total` and when it ends. Render calls in the pass's loop
    only: a check render counted in the pass shows a frame past its total."""
    with _lock:
        # The pace restarts with the pass: passes differ in resolution and setup.
        _progress.update(label=label or None, total=max(0, int(total)), done=0, ends=[],
                         since=round(time.time(), 2))


def _progress_path() -> Path:
    return progress_dir() / f"{os.getpid()}.json"


def _publish(entry: dict) -> None:
    """Write this job's progress for the queue widget. A failure is ignored, so the render goes on."""
    global _pruned
    path = _progress_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps(entry), encoding="utf-8")
        os.replace(part, path)  # Fails while the widget reads the old file; the next frame writes.
    except OSError:
        return
    if _pruned:
        return
    _pruned = True
    cutoff = time.time() - STALE_PROGRESS_SECONDS
    for old in path.parent.iterdir():
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except OSError:
            pass


def _unpublish() -> None:
    try:
        _progress_path().unlink()
    except OSError:
        pass


def _frame_done() -> None:
    """Note a frame of this job and publish its progress."""
    with _lock:
        if "render" not in _held:
            return
        p = _progress
        p["done"] += 1
        p["ends"] = (p["ends"] + [round(time.time(), 2)])[-PROGRESS_ENDS:]
        entry = {"pid": os.getpid(), "device": _device or "GPU", "started": p["started"],
                 "frames": _job["frames"], "ends": p["ends"], "pass": p["label"],
                 "total": p["total"], "done": p["done"], "since": p["since"], **job_args()}
    _publish(entry)


def device_override(argv: list[str] | None = None) -> str | None:
    """The device `--cycles-device` names after `--`, upper case. Cycles reads it there and it
    overrides the scene and the preferences (Blender 5.2 `addons_core/cycles/engine.py`)."""
    argv = sys.argv if argv is None else argv
    if "--" not in argv:
        return None
    rest = argv[argv.index("--") + 1:]
    for i, arg in enumerate(rest):
        if arg == "--cycles-device" and i + 1 < len(rest):
            return rest[i + 1].upper()
        if arg.startswith("--cycles-device="):
            return arg.split("=", 1)[1].upper()
    return None


def _uses_gpu(scene) -> bool:
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    if scene.render.engine != "CYCLES":
        return False
    override = device_override()
    if override is not None:
        return override.split("+")[0] != "CPU"
    if scene.cycles.device != "GPU":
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


def _lower_priority(priority: int = 0x4000) -> None:
    """Run this process below normal priority. A failure is logged, never raised."""
    try:
        if os.name == "nt":
            import ctypes

            kernel = _kernel32()
            kernel.GetCurrentProcess.restype = ctypes.c_void_p
            kernel.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            if not kernel.SetPriorityClass(kernel.GetCurrentProcess(), priority):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.nice(5)
    except Exception as exc:
        _log(f"WARNING could not change this process's priority ({exc})")


def _restore_priority() -> None:
    """Undo `_lower_priority`. Only Windows lets a process raise itself again."""
    if os.name == "nt":
        _lower_priority(0x20)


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
    if _device != "CPU" and not _cpu_moved:
        return _uses_gpu(scene)
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    if scene.render.engine != "CYCLES":
        return False
    # The rig sets each scene it prepares to the device the job asked for, not the one it is on.
    scene.cycles.device = _device
    return _device == "CPU" or _uses_gpu(scene)


def check_stage_device(stage: str | None) -> str | None:
    """Enforce device policy for multi-frame `run.py` stages, before they record their device.

    Refuses `FORGE_CYCLES_DEVICE=EITHER` on shipping and review render stages so multi-frame jobs
    wait for the GPU instead of spilling to CPU. Drops `FORGE_CYCLES_DEVICE=CPU` on those stages,
    so they render on the GPU, and returns the warning it logged. A machine without a GPU still
    renders them on the CPU, and `ENV_CPU_MAX=0` keeps them there for a test.
    """
    if stage not in MULTI_FRAME_STAGES:
        return None
    device = os.environ.get("FORGE_CYCLES_DEVICE")
    if device == "EITHER":
        raise ValueError(
            f"FORGE_CYCLES_DEVICE=EITHER is not allowed for stage {stage!r}: "
            "wait for the GPU instead of spilling multi-frame renders to CPU"
        )
    if device == "CPU" and cpu_max_frames():
        del os.environ["FORGE_CYCLES_DEVICE"]
        warning = (
            f"[forge] WARNING: ignoring FORGE_CYCLES_DEVICE=CPU on stage {stage!r}: the CPU is for "
            "short jobs while the GPU is taken, so this renders on the GPU"
        )
        print(warning, flush=True)
        return warning
    return None


def _declared_job_frames() -> int | None:
    """Whole-job frame count declared via `forge_gpu_queue.job(total)` for this PID, if any."""
    path = progress_dir() / f"{os.getpid()}.job"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        total = data.get("total")
    except (OSError, ValueError, AttributeError):
        return None
    return total if type(total) is int and total >= 0 else None


def _take(scene=None) -> GpuQueue:
    """Wait for a ticket on the device this process renders on, choosing the device first in a
    process that may use either. A render passes its `scene`, so that one waiting for the CPU
    takes the GPU if that frees first."""
    global _device

    def free():
        _free_kept("before waiting")

    def note(seconds: float) -> None:
        note_wait(seconds)
        _job["waited"] += seconds

    if _device == "CPU":
        entry, gpu = GpuQueue(cpu_dir(), CPU_SLOTS), GpuQueue(queue_dir(), slots())
        movable = scene is not None and cpu_max_frames() and not _no_gpu
        note(entry.acquire(before_wait=free, give_up=gpu.try_acquire if movable else None))
        if not gpu.held:
            return entry
        if _to_gpu(scene, "the GPU is free, so this job goes on there", gpu):
            return gpu
        note(entry.acquire(before_wait=free))
        return entry
    entry = GpuQueue(queue_dir(), slots())
    declared = _declared_job_frames() if (_either and _device is None) else None
    if not _either or _device == "GPU" or (declared is not None and declared > CPU_MAX_FRAMES):
        if _either and _device is None and declared is not None and declared > CPU_MAX_FRAMES:
            _log(f"job declares {declared} frames (>{CPU_MAX_FRAMES}); waiting for the GPU "
                 "instead of spilling to CPU")
            _device = "GPU"
        note(entry.acquire(before_wait=free))
        return entry
    cpu = GpuQueue(cpu_dir(), CPU_SLOTS)
    note(entry.acquire(before_wait=free, give_up=_cpu_taker(cpu)))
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
            _ended("idle", _idle_from - _since)
            _log(f"released after {IDLE_SECONDS:.0f} s without GPU work")
            return


def _enter(key, scene) -> bool:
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
        entry = _take(scene if key == "render" else None)
    except OSError as exc:
        _log(f"WARNING unavailable ({exc}); rendering without it")
        return False
    if _device == "CPU":
        _wants(scene)  # The device may have been chosen after the first check.
    _hold(entry, key)
    return True


def _hold(entry: GpuQueue, key) -> None:
    """Keep the ticket for this process's job, and count `key` as a call in progress."""
    global _active, _since, _watcher
    with _lock:
        _active, _since = entry, time.monotonic()
        if _progress["started"] is None:
            _progress["started"] = round(time.time(), 2)
        _held.add(key)
        if _watcher is None:
            _watcher = threading.Thread(target=_release_when_idle, name="forge-gpu-queue",
                                        daemon=True)
            _watcher.start()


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
            _ended("turn", held_for)
            _log(f"gave the turn up to a waiting process after {held_for:.0f} s")


def release_all() -> None:
    """Release this process's ticket whatever holds it. Runs at interpreter exit."""
    global _active
    with _lock:
        busy = bool(_held)
        _held.clear()
        if _active is not None:
            _active.release()
            _active = None
            _ended("exit", time.monotonic() - _since if busy else _idle_from - _since)
    _retry_unremoved()


def _scene(args):
    return next((a for a in args if hasattr(a, "render") and hasattr(a, "cycles")), None)


def cpu_max_frames() -> int:
    """The largest job that may render on the CPU, in frames. 0 leaves every job there."""
    try:
        return max(0, int(os.environ[ENV_CPU_MAX]))
    except (KeyError, ValueError):
        return CPU_MAX_FRAMES


def _select_gpu():
    from . import rig

    return rig.select_gpu()


def _limit_cpu(scene) -> None:
    """Move a process that renders on the CPU to the GPU, if the GPU is free or the job is large.

    It runs from `render_pre`, where a changed device still applies to the render that fired it.
    A machine without a GPU backend stays on the CPU, and so does a render inside a held bake or
    `hold()`, which keeps the ticket it has."""
    global _no_gpu
    limit = cpu_max_frames()
    if not enabled() or not limit or _no_gpu or _held or _on_gpu(scene) is not False:
        return
    if (device_override() or "").split("+")[0] == "CPU":
        _no_gpu = True
        _log("WARNING --cycles-device CPU cannot be changed here, so this job stays on the CPU")
        return
    entry, why = None, "this job is too large for the CPU, so it goes on the GPU"
    with _lock:
        kept = _active is not None and _device != "CPU"
    if kept:  # A second ticket would block the GPU for everyone until this process ends.
        why = "this job holds the GPU, so it goes on there"
    elif not _cpu_moved:
        total = max(_declared_job_frames() or 0, _progress["total"] or 0)
        if total <= limit and _cpu_seconds < CPU_MAX_SECONDS:
            entry = GpuQueue(queue_dir(), slots())
            try:
                if not entry.try_acquire():
                    return
            except OSError as exc:
                _log(f"WARNING unavailable ({exc}); this frame stays on the CPU")
                return
            why = "the GPU is free, so this job goes on there"
    if _to_gpu(scene, why, entry) and entry is not None:
        _hold(entry, "render")


def _to_gpu(scene, message: str, entry: GpuQueue | None = None) -> bool:
    """Put this process on the GPU for the rest of its job. `entry` is a GPU ticket taken for it,
    released again when no GPU can be selected."""
    global _active, _cpu_moved, _device, _either, _no_gpu
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    # A script may set the device again before every frame. The backend stays selected.
    device, scene.cycles.device = scene.cycles.device, "GPU"
    if not (_cpu_moved and _uses_gpu(scene)):
        try:
            found, why = _select_gpu(), "no GPU backend"
        except Exception as exc:
            found, why = None, f"WARNING could not select a GPU ({exc})"
        if not found:
            if entry is not None:
                entry.release()
            scene.cycles.device = device
            _no_gpu = True
            _log(f"{why}, so this job stays on the CPU")
            return False
    if _device == "CPU":  # A process already on the GPU keeps its ticket.
        with _lock:
            if _active is not None:
                _active.release()
                _active = None
                _ended("turn", time.monotonic() - _since)
        if _either:
            _restore_priority()
    if not _cpu_moved:
        _free_kept("before leaving the CPU")
        _log(message)
    _device, _either, _cpu_moved = "GPU", False, True
    return True


def _on_gpu(scene) -> bool | None:
    """Whether this Cycles render runs on the GPU, or None when it is not a Cycles render."""
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    if scene.render.engine != "CYCLES":
        return None
    return _device != "CPU" and _uses_gpu(scene)


def _start_render(scene) -> None:
    global _cpu_since
    import bpy

    scene = scene if scene is not None else bpy.context.scene
    _limit_cpu(scene)
    _enter("render", scene)
    _cpu_since = time.monotonic() if _on_gpu(scene) is False else None


def _render_pre(*args):
    _start_render(_scene(args))


def _render_ended() -> None:
    """A render that ran may have kept data, so the next free cannot be skipped."""
    global _freed
    _freed = False
    _leave("render")


def _count(kind: str) -> None:
    with _lock:
        if "render" in _held:
            _job[kind] += 1


def _render_post(*args):
    global _cpu_seconds, _cpu_since
    if _cpu_since is not None:
        _cpu_seconds, _cpu_since = _cpu_seconds + time.monotonic() - _cpu_since, None
    _count("frames")
    _frame_done()
    _signal("frame completed")
    _render_ended()


def _render_cancel(*args):
    _count("cancelled")
    _render_ended()  # An animation frame that is cancelled fires no render_post.


def _render_complete(*args):
    _leave("render")  # Backstop for a render_pre that saw no post or cancel.


def _bake_pre(*args):
    _enter("bake", _scene(args))
    _signal("bake started")


def _bake_complete(*args):
    _signal("bake completed")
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


def install(either: bool = False, cpu: bool = False) -> bool:
    """Register the queue handlers once per background Blender process.

    Returns whether the queue is active. Handlers are persistent, so loading a
    .blend or resetting to factory settings keeps them. A reloaded copy of
    this module finds the existing handlers and adds none. `either` lets this process render
    on the CPU when the GPU is taken. `cpu` puts a process that renders only on the CPU
    (`FORGE_CYCLES_DEVICE=CPU`, or no GPU backend) in the CPU queue, so it waits for the CPU
    slot as a fallback job does and shows in the queue's CPU table. It keeps normal priority.
    """
    global _exit_registered, _either, _device
    import bpy

    if not getattr(bpy.app, "background", False) or not enabled():
        return False
    count, root = slots(), queue_dir()
    turn_seconds()
    _either = _either or (either and not _cpu_moved)
    if cpu and not _cpu_moved:  # The rig installs again for each view, on a moved job as well.
        _device = "CPU"
    handlers = bpy.app.handlers
    added = False
    for name, fn in HOOKS:
        hooks = getattr(handlers, name)
        if any(getattr(f, TAG, None) == name for f in hooks):
            continue
        hooks.append(handlers.persistent(fn))
        added = True
    stats = getattr(handlers, "render_stats", None)
    if (stats is not None and os.getenv("FORGE_WORKER_STATE")
            and not any(getattr(f, TAG, None) == "render_stats" for f in stats)):
        setattr(_stats, TAG, "render_stats")
        stats.append(handlers.persistent(_stats))
    if not _exit_registered:
        atexit.register(release_all)
        _exit_registered = True
    if added and _device == "CPU":
        _log(f"on, the CPU queue at {cpu_dir()}, one CPU job at a time")
    elif added:
        _log(f"on, {count} slot{'s' if count != 1 else ''} at {root}, one job at a time")
    return True


def join(scene=None) -> bool:
    """Queue the render that is starting in a background process that never installed the queue,
    such as a script that selected the GPU itself, and wait for its turn.

    Forge's Blender startup module (`blender_scripts/startup/forge_gpu_queue.py`) calls it from
    `render_pre`. It does nothing unless the render is Cycles. A Cycles render on the CPU takes no
    ticket, but it moves to the GPU by the same rule. It installs the handlers,
    with `either` when `FORGE_CYCLES_DEVICE` is `EITHER` and no `--cycles-device` names the GPU,
    then enters the render that fired, so the
    installed `render_post` ends it. Returns whether the render holds a ticket."""
    import bpy

    if not getattr(bpy.app, "background", False) or not enabled() or _on_gpu(scene) is None:
        return False
    # A `--cycles-device` GPU beats the scene's device, so a CPU fallback could not move it.
    either = os.environ.get("FORGE_CYCLES_DEVICE") == "EITHER" and device_override() is None
    if not install(either=either):
        return False
    _start_render(scene)
    with _lock:
        return "render" in _held


@contextmanager
def hold(scene=None):
    """Count GPU work that fires no render handler in this process's job.

    A no-op outside background Blender, when disabled, or when the scene does
    not use Cycles on this process's device. Nested holds and renders inside share one ticket.
    """
    import bpy

    key = object()
    entered = bool(getattr(bpy.app, "background", False)) and _enter(key, scene)
    if entered:
        _signal("device hold started")
    try:
        yield
    finally:
        if entered:
            _signal("device hold ended")
            _leave(key)

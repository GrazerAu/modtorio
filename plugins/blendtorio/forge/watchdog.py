"""Read-only progress observations for one child. Nothing here can stop the child."""
from collections import deque
from contextlib import contextmanager
import ctypes as ct
import os
import re
import sys
import threading
import time

SAMPLE = 30
WARN = 600
LINE_LIMIT = 8192
WAIT_TTL = 95  # Two 45 s refresh intervals plus scheduling slack.
STATE = "FORGE_WORKER_STATE"
PREFIX = "[forge] watch:"
# Progress tokens, never elapsed/remaining times or queue heartbeat counters.
_STEP = re.compile(r"\b(?:Fra:|Frame\s+|Sample\s+|Rendering\s+|Baking\s+)\s*\d+(?:\s*/\s*\d+|%)?"
                   r"|(?:Saved:|Wrote:|Rendered frame )\s*.{1,256}", re.I)


def counters(proc):
    """Cumulative CPU seconds and transferred bytes on the original process handle."""
    if os.name != "nt":
        return None
    try:
        handle = ct.c_void_p(int(proc._handle))
        kernel = ct.windll.kernel32
        times = [ct.c_uint64() for _ in range(4)]
        io = (ct.c_uint64 * 6)()
        if (kernel.GetProcessTimes(handle, *(ct.byref(v) for v in times))
                and kernel.GetProcessIoCounters(handle, ct.byref(io))):
            return (times[2].value + times[3].value) / 10_000_000, io[3] + io[4]
    except (AttributeError, ValueError, OSError):
        pass
    return None


def emit(text):
    try:
        sys.stderr.write(f"{PREFIX} {text}\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass


class Watch:
    def __init__(self, proc, warn=WARN):
        self.proc, self.warn = proc, warn
        self.start = self.last = self.sample = time.monotonic()
        self.prev = counters(proc)
        self.busy = self.unknown = float("-inf")
        self.warned = ""
        self.wait = self.event = ""
        self.wait_until = 0
        self.partial = [b"", b""]
        self.steps = deque(maxlen=32)
        self.nested = 0
        self.lock = threading.Lock()
        self.output_stamp = self._stamp()
        self.detail = "starting"

    def _stamp(self):
        target = getattr(self.proc, "_forge_output", None)
        if target:
            try:
                return target.stat().st_mtime_ns
            except FileNotFoundError:
                return "missing"
            except OSError:
                pass
        return None

    def output(self, block, stream=0, *, eof=False):
        """Observe whole lines only. A discarded line stays discarded until CR, LF or EOF."""
        with self.lock:
            parts = block.replace(b"\r", b"\n").split(b"\n")
            for i, part in enumerate(parts):
                pending = self.partial[stream]
                if pending is not None:
                    pending = pending + part if len(pending) + len(part) <= LINE_LIMIT else None
                if not eof and i == len(parts) - 1:
                    self.partial[stream] = pending
                else:
                    self.partial[stream] = b""
                    if pending:
                        self._line(pending.decode("utf-8", "replace"))

    def _line(self, line):
        now = time.monotonic()
        if line.startswith(PREFIX):
            text = line[len(PREFIX):].strip()
            if text:
                self.nested = now + WAIT_TTL
                emit(text)
            return
        if line.startswith("[forge] workers:"):
            if "position " in line or line.startswith("[forge] workers: WARNING "):
                self.nested = now + WAIT_TTL
                emit(line)
            return
        if "waiting for pid " in line and "queue" in line:
            self.nested = now + WAIT_TTL
            return
        token = " ".join(_STEP.findall(line))
        if token and token not in self.steps:
            self.steps.append(token)
            self.progress(now, token[:100])

    def progress(self, now, detail):
        self.last, self.detail = now, detail
        self.busy = self.unknown = float("-inf")
        self.warned = ""

    def read_event(self, now):
        path = getattr(self.proc, "_forge_state", None)
        if path is None:
            return
        try:
            message = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return
        if not message or message == self.event:
            return
        self.event = message
        phase = message.partition("|")[2]
        if phase.startswith("waiting "):
            self.wait = phase
            self.wait_until = now + WAIT_TTL
        elif phase:
            self.wait = ""
            self.progress(now, phase)

    def tick(self):
        try:
            self._sample()
        except Exception as exc:
            emit(f"observation unavailable: {exc}")

    def _sample(self):
        now = time.monotonic()
        if now - self.sample < SAMPLE:
            return
        with self.lock:
            self.sample = now
            self.read_event(now)
            if self.wait and now >= self.wait_until:
                self.wait = ""
            stamp = self._stamp()
            if stamp is not None:
                if stamp != "missing" and self.output_stamp is not None and stamp != self.output_stamp:
                    self.progress(now, "output changed")
                self.output_stamp = stamp
            current, before = counters(self.proc), self.prev
            self.prev = current
            if self.wait or now < self.nested:
                self.last = now  # Suspend the detector without claiming a milestone.
                self.busy = self.unknown = float("-inf")
                self.warned = ""
                if self.wait:
                    emit(f"pid {self.proc.pid} {self.wait}")
                return
            if current is None or before is None:
                self.unknown = now
                delta = "CPU and I/O unknown"
            else:
                cpu, io = current[0] - before[0], current[1] - before[1]
                if cpu > 0 or io > 0:
                    self.busy = now
                delta = f"CPU +{cpu:.3f}s, I/O +{io} bytes"
            age = int(now - self.last)
            message = f"pid {self.proc.pid} executing, last milestone {self.detail} ({age}s ago)"
            if age >= self.warn:
                status = ("busy, progress uncertain" if now - self.busy < self.warn else
                          "activity unknown" if now - self.unknown < self.warn else "suspected stall")
                if not self.warned or (status == "suspected stall" and self.warned != status):
                    message += f", WARNING {status}, {delta}, per-process GPU unknown"
                    self.warned = status
            emit(message)


@contextmanager
def background(proc):
    """Observe communicate() without competing for its pipes or changing timeout semantics."""
    def observe():
        try:
            watch = Watch(proc)
            while not stop.wait(SAMPLE) and proc.poll() is None:
                watch.tick()
        except Exception as exc:
            emit(f"observation unavailable: {exc}")

    try:
        stop = threading.Event()
        thread = threading.Thread(target=observe, daemon=True)
        thread.start()
    except Exception as exc:
        emit(f"observation unavailable: {exc}")
        thread = None
    try:
        yield
    finally:
        if thread is not None:
            stop.set()
            thread.join(1)

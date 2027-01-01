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
WORKER_WAIT_TTL = 605  # Two 300 s worker-admission wait intervals plus scheduling slack.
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
            if "position " in line or line.startswith("[forge] workers: WARNING FIFO"):
                self.nested = max(self.nested, now + WORKER_WAIT_TTL)
                emit(line)
            elif line.startswith("[forge] workers: WARNING "):
                self.nested = max(self.nested, now + WAIT_TTL)
                emit(line)
            return
        if "waiting for pid " in line and "queue" in line:
            self.nested = now + WAIT_TTL
            return
        recorder = getattr(self.proc, "_forge_recorder", None)
        if recorder:
            recorder.observe(line)
        token = " ".join(_STEP.findall(line))
        if token and token not in self.steps:
            self.steps.append(token)
            self.progress(now, token[:100])

    def progress(self, now, detail):
        self.last, self.detail = now, detail
        self.nested = 0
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
            recorder = getattr(self.proc, "_forge_recorder", None)
            if recorder:
                recorder.tick()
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
    """Observe an admitted process without competing with output readers."""
    def observe():
        try:
            recorder = getattr(proc, "_forge_recorder", None)
            if recorder and recorder.record.get("stage") in ("review-render", "review-frames", "render"):
                recorder.tick()
            while not stop.wait(SAMPLE) and proc.poll() is None:
                watch.tick()
        except Exception as exc:
            emit(f"observation unavailable: {exc}")

    try:
        watch = Watch(proc)
        stop = threading.Event()
        thread = threading.Thread(target=observe, daemon=True)
        thread.start()
    except Exception as exc:
        emit(f"observation unavailable: {exc}")
        watch = thread = None
    try:
        yield watch
    finally:
        if thread is not None:
            stop.set()
            thread.join(1)


@contextmanager
def streams(options):
    """Prepare both readers before spawn. Pass bytes through or retain them as requested."""
    import io
    import locale
    import subprocess

    capture = options.get("stdout") == options.get("stderr") == subprocess.PIPE
    inherited = options.get("stdout") is None and options.get("stderr") is None
    targets = [getattr(stream, "buffer", None) for stream in (sys.stdout, sys.stderr)]
    if ((not capture and not (inherited and all(targets))) or
            options.get("stdin") == subprocess.PIPE or options.get("bufsize") == 0):
        yield None
        return

    text = any(options.get(k) for k in ("text", "encoding", "errors", "universal_newlines"))
    encoding = options.get("encoding") or ("utf8" if sys.flags.utf8_mode else locale.getpreferredencoding(False))
    errors = options.get("errors") or "strict"
    original = options.copy()
    ready = threading.Event()
    threads = []
    child = observer = None
    data = [bytearray(), bytearray()]
    failures = []

    def read(index):
        ready.wait()
        if child is None:
            return
        stream = (child.stdout, child.stderr)[index]
        target = targets[index]
        watch = observer
        try:
            while True:
                chunk = stream.read1(65536)
                if chunk and capture:
                    data[index].extend(chunk)
                elif chunk and target:
                    try:
                        target.write(chunk)
                        target.flush()
                    except (ValueError, OSError) as exc:
                        target = None
                        failures.append(exc)
                if watch:
                    try:
                        watch.output(chunk, index, eof=not chunk)
                    except Exception as exc:
                        emit(f"stream observation unavailable: {exc}")
                        watch = None
                if not chunk:
                    return
        except OSError as exc:
            failures.append(exc)

    def collect(proc, watch, timeout):
        nonlocal child, observer
        child, observer = proc, watch
        ready.set()
        try:
            proc.wait(timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.wait()
            for reader in threads:
                reader.join()
            if capture:
                exc.stdout, exc.stderr = map(bytes, data)
            raise
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            for reader in threads:
                reader.join()
        if failures:
            raise failures[0]
        if not capture:
            return None, None
        proc._forge_bytes = tuple(map(bytes, data))
        if text:
            return tuple(io.TextIOWrapper(io.BytesIO(b), encoding, errors).read()
                         for b in proc._forge_bytes)
        return proc._forge_bytes

    try:
        for index in range(2):
            reader = threading.Thread(target=read, args=(index,), daemon=True)
            reader.start()
            threads.append(reader)
        for key in ("text", "encoding", "errors", "universal_newlines"):
            options.pop(key, None)
        options.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception as exc:
        ready.set()
        options.clear()
        options.update(original)
        emit(f"stream observation unavailable before launch: {exc}")
        yield None
        return
    try:
        yield collect
    finally:
        ready.set()
        for reader in threads:
            reader.join()

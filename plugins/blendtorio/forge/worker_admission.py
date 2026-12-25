"""Admission for Forge background Blender launches. One live lease per child.

The GPU queue owns render turns. This FIFO owns only the interval before a
spawn. A separate inherited file handle accounts for the child's lifetime.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from . import __version__, render_diagnostics as diagnostics_gpu, watchdog

from .bl import gpu_queue as queue

MIB = 1 << 20
OWNER = "FORGE_WORKER_REQUEST"
NOTE_SECONDS = 45
_spawn_lock = threading.Lock()


class AdmissionTimeout(Exception):
    """A memory wait expired before spawn. Never classify as a child I/O error."""

    outcome = "admission_timeout"
    exit_code = 75

    def report(self):
        print(json.dumps({"outcome": self.outcome, "reason": str(self)}),
              file=sys.stderr, flush=True)
        return self.exit_code


class ImpossibleAdmission(AdmissionTimeout):
    """Even an idle host cannot supply this much physical RAM."""

    outcome = "admission_impossible"


def _deadline(policy):
    # v1 wrote 1800 into every bootstrap file. Preserve non-default operator limits.
    explicit = os.environ.get("FORGE_ADMISSION_TIMEOUT_S")
    if explicit is None:
        return None if policy.deadline_s == 1800 else policy.deadline_s
    if not explicit.isdecimal():
        raise ValueError("FORGE_ADMISSION_TIMEOUT_S must be whole seconds (0 disables)")
    return int(explicit) or None


@dataclass(frozen=True)
class Policy:
    # Bootstrap one at a time. Use the observed 3.9 GiB production peak
    # rounded up and keep the existing CPU fallback margin for the desktop.
    # Local paired measurements are required before raising this limit.
    version: int = 1
    limit: int = 1
    ram_reserve_mib: int = 4096
    commit_reserve_mib: int = 4096
    ram_worker_mib: int = 4096
    commit_worker_mib: int = 4096
    deadline_s: int = 1800

    def __post_init__(self):
        if (any(type(v) is not int or v <= 0 for v in asdict(self).values())
                or self.version != 1 or self.limit not in (1, 2, 3)):
            raise ValueError("invalid worker policy, expected version 1 and positive integers")


def _policy(root):
    path = root / "policy.json"
    if not path.exists():
        # Publish a complete initial file atomically, even with competing launchers.
        tmp = root / (uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(json.dumps(asdict(Policy()), indent=2) + "\n", encoding="utf-8")
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.keys() != asdict(Policy()).keys():
        raise ValueError(f"incomplete or unknown policy in {path}")
    return Policy(**data)


def _policy_id(policy):
    return hashlib.sha256(json.dumps(asdict(policy), sort_keys=True).encode()).hexdigest()[:16]


def _legacy_roots():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        base = Path(local)
        yield base / "forge" / "gpu-queue"
        packages = base / "Packages"
        for package in packages.glob("*"):
            candidate = package / "LocalCache" / "Local" / "forge" / "gpu-queue"
            if candidate.is_dir():
                yield candidate


def _older_engines():
    """Report possible bypasses. A cache entry alone cannot prove a live session."""
    for host, variable in (("codex", "CODEX_HOME"), ("claude", "CLAUDE_CONFIG_DIR")):
        base = Path(os.getenv(variable) or Path.home() / ("." + host)) / "plugins"
        cache = base / "cache" / "modtorio" / "blendtorio"
        for folder in sorted(cache.glob("*")):
            if not (folder / "scripts" / "forge.py").is_file():
                continue
            if (folder / "forge" / "worker_admission.py").is_file():
                continue
            try:
                version = json.loads((folder / "engine.json").read_bytes()).get("version")
            except (OSError, ValueError, AttributeError):
                version = None
            yield f"{host} {version or folder.name}"


def _warn_versions():
    versions = list(_older_engines())
    if versions:
        _note("older Blendtorio copies found (" + ", ".join(versions)
              + "). Sessions using them bypass worker admission. Check their version.")


def diagnostics():
    from . import __version__
    root = queue.queue_dir()
    return dict(version=__version__, engine=str(Path(__file__).resolve().parents[1]),
                queue=str(root), gpu_enabled=queue.enabled(), gpu_slots=queue.slots(),
                startup=os.environ.get("BLENDER_SYSTEM_SCRIPTS"),
                active_legacy=[str(p) for p in _legacy_roots() if p != root and
                               any(d.exists() and any(d.glob("*.ticket")) for d in (p, p / "cpu"))],
                cached_without_admission=list(_older_engines()),
                worker_policy=str(root / "workers" / "policy.json"),
                coverage="Forge launches and live device tickets. Other Blender processes use headroom only.")


class _Performance(ct.Structure):
    _fields_ = ([("size", ct.c_uint32)] +
                [(k, ct.c_size_t) for k in
                 "commit limit peak total available cache kernel paged nonpaged page".split()] +
                [(k, ct.c_uint32) for k in ("handles", "processes", "threads")])


def _performance():
    p = _Performance()
    if not ct.windll.psapi.GetPerformanceInfo(ct.byref(p), ct.sizeof(p)) or not p.page:
        raise OSError("GetPerformanceInfo unavailable")
    return p


def memory_mib():
    """System physical and commit headroom, independent of process limits."""
    p = _performance()
    return (p.available * p.page // MIB, (p.limit - p.commit) * p.page // MIB)


def _check_possible(policy):
    try:
        p = _performance()
    except OSError:
        return  # missing data is handled by the admission loop
    # A second worker can always wait for the first one to exit. Commit limit
    # may grow with the pagefile. Only a single-worker physical minimum is final.
    need = policy.ram_reserve_mib + policy.ram_worker_mib
    if p.total and need * MIB > p.total * p.page:
        raise ImpossibleAdmission(f"requires {need} MiB physical RAM, "
                                  f"machine has only {p.total * p.page // MIB} MiB")


def blocked(policy, count, exclusive, free):
    if count >= policy.limit or (exclusive and count):
        return "worker capacity"
    if free is None:
        return "memory telemetry unavailable"
    for name, available, reserve, demand in (
        ("RAM", free[0], policy.ram_reserve_mib, policy.ram_worker_mib),
        ("commit", free[1], policy.commit_reserve_mib, policy.commit_worker_mib),
    ):
        need = reserve + (count + 1) * demand
        if available < need:
            return f"{name} {available} MiB available, need {need} MiB"
    return ""


class _Waiting(queue.GpuQueue):
    def _live(self, tickets, me):
        # Threads in the same controller are independent submitters.
        return [t for t in tickets if queue._reclaim(self.root / t.name) is False]


def _active(directory):
    leases = []
    for path in directory.glob("*.lease"):
        if queue._reclaim(path) is False:
            leases.append(path)
        else:
            _discard(path.with_suffix(".json"))
            _discard(path.with_suffix(".watch"))
    return leases


def _discard(path):
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        _note(f"worker metadata cleanup failed: {exc}")


def _note(text):
    try:
        sys.stderr.write(f"[forge] workers: {text}\n")
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass


def _record(path, data, *, append=False):
    try:
        line = (json.dumps(data, ensure_ascii=True) + "\n").encode()
        if append:
            with path.open("ab", buffering=0) as f:
                f.write(line)
        else:
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(line)
            tmp.replace(path)
    except OSError as exc:
        _note(f"cannot record {path}: {exc}")


def _arg(argv, flag):
    return argv[argv.index(flag) + 1] if flag in argv[:-1] else None


def _configured(program, executable):
    if executable is None:
        from .gates import blender
        executable = blender()
    def resolve(value):
        path = Path(value)
        if path.parent == Path("."):
            path = Path(shutil.which(str(value)) or value)
        return path.resolve(strict=False)
    try:
        actual, expected = resolve(program), resolve(executable)
        return actual == expected or actual.samefile(expected)
    except (OSError, ValueError):
        return Path(program) == Path(executable)


def background(argv, executable=None):
    """A Python controller may carry Blender arguments after its own name."""
    if not argv or isinstance(argv, (str, bytes)):
        return False
    args = list(map(str, argv))
    if not {"-b", "--background"}.intersection(args[1:args.index("--") if "--" in args else None]):
        return False
    # A second installation or a PATH spelling must not bypass the gate.
    name = Path(args[0]).name.lower()
    return name in {"blender", "blender.exe"} or _configured(args[0], executable)


def _stamp(handle):
    times = [ct.c_uint64() for _ in range(4)]
    if ct.windll.kernel32.GetProcessTimes(ct.c_void_p(int(handle)), *(ct.byref(t) for t in times)):
        return times[0].value
    return None


def _device_pids(legacy=()):
    """Lower bound for unmanaged workers. Only count live device tickets.
    GUI and pre-render processes without a ticket still affect headroom.
    """
    result = set()
    for folder in (queue.queue_dir(), queue.cpu_dir(), *legacy):
        for t in queue.GpuQueue(folder)._tickets():
            if queue._reclaim(folder / t.name) is False:
                result.add(t.pid)
    return result


def _process_count(leases, legacy=()):
    pids = _device_pids(legacy)
    for lease in leases:
        try:
            record = json.loads(lease.with_suffix(".json").read_bytes())
            pids.discard(record["pid"])
        except (ValueError, OSError, KeyError):
            continue  # The lease still counts during a controller crash.
    return len(leases) + len(pids)


@contextmanager
def _fifo(argv, stage):
    app = getattr(sys.modules.get("bpy"), "app", None)
    if os.environ.get(OWNER) or getattr(app, "background", False) or queue._active is not None:
        raise RuntimeError("nested Blender launch: submit it from the outer Forge controller")
    root = queue.queue_dir() / "workers"
    active = root / "active"
    active.mkdir(parents=True, exist_ok=True)
    policy = _policy(root)
    if os.environ.get("FORGE_BLENDER_WORKERS", str(policy.limit)) != str(policy.limit):
        _note(f"ignoring FORGE_BLENDER_WORKERS, shared limit {policy.limit} at {root}")
    token = _policy_id(policy)
    legacy = []
    if not os.getenv(queue.ENV_DIR):
        _warn_versions()
        for old in _legacy_roots():
            if old != root.parent and old.exists():
                legacy.extend((old, old / "cpu"))
        if any(any(d.glob("*.ticket")) for d in legacy):
            _note("legacy queue detected, waiting for older Blendtorio workers to drain")
    if not queue.enabled() or queue.slots() != 1:
        _note(f"nonstandard GPU policy at {root.parent}: enabled={queue.enabled()}, slots={queue.slots()}")
    entry = _Waiting(root / "waiting")
    start = time.monotonic()
    deadline = _deadline(policy)
    warned_pressure = False
    pressure_since = None
    next_note = 0
    last_reason = ""
    warned_unmanaged = False
    record = dict(request=uuid.uuid4().hex, parent=os.getpid(), parent_start=_stamp(-1),
                  build=_arg(argv, "--build"), stage=stage or "unknown", submitted=time.time())
    record.update(engine=__version__, estimate_mib=[policy.ram_worker_mib, policy.commit_worker_mib])
    source = _arg(argv, "--review-sha256")
    key = None
    if stage == "review-render" and record["build"] and source and len(source) == 64:
        try:
            binary = Path(argv[0]).stat().st_mtime_ns
        except OSError:
            binary = None
        record["source_sha256"] = source
        if binary:
            frames = [_arg(argv, "--review-frames"), _arg(argv, "--loop-frames")]
            key = [__version__, binary, record["build"], stage, source,
                   _arg(argv, "--samples"), hashlib.sha256(json.dumps(frames).encode()).hexdigest(),
                   "--directions" in argv, _arg(argv, "--cycles-device")]
            record["workload"] = key
    history_checked = False
    extra_until = 0
    try:
        _check_possible(policy)
    except ImpossibleAdmission as exc:
        _record(root / "history.jsonl",
                dict(record, outcome=exc.outcome, reason=str(exc), wait_s=0), append=True)
        raise
    try:
        me = entry._enqueue()
        file = entry.root / Path(me.name).with_suffix(".json")
        try:
            while True:
                elapsed = time.monotonic() - start
                ahead = entry._ahead(me)
                if ahead is None:
                    raise OSError("worker ticket disappeared")
                reason = "FIFO"
                if not ahead:
                    leases = _active(active)
                    single = not stage or any(p.name.startswith("solo-") for p in leases)
                    count = _process_count(leases, legacy)
                    if count > len(leases) and not warned_unmanaged:
                        _note("unmanaged device job detected. Older Forge sessions including "
                              "0.5.2 may share this device queue without worker admission.")
                        warned_unmanaged = True
                    try:
                        free = memory_mib()
                    except OSError:
                        free = None
                    reason = blocked(policy, count, single, free)
                    if any(token not in p.name for p in leases):
                        reason = "draining previous worker policy"
                    if not reason and key:
                        if not history_checked:
                            history_checked = True
                            profiles = []
                            peaks = diagnostics_gpu.envelope(root, key, profiles)
                            if profiles:
                                record["prior_device_samples"] = profiles
                            if peaks:
                                record["estimate_mib"] = list(map(max, peaks, record["estimate_mib"]))
                                extra_until = elapsed + NOTE_SECONDS
                        # A measured high-water mark is a hint, never an impossible request.
                        for resource, available, reserve, peak in zip(
                                ("RAM", "commit"), free or (),
                                (policy.ram_reserve_mib, policy.commit_reserve_mib), record["estimate_mib"]):
                            if not reason and available < reserve + peak:
                                warning = f"{resource} below matched review peak plus reserve ({reserve+peak} MiB)"
                                if elapsed < extra_until:
                                    reason = "observed peak: " + warning
                                else:
                                    _note("WARNING " + warning + ". Proceeding under shared policy.")
                                break
                    if not reason:
                        name = ("" if stage else "solo-") + token + "-" + record["request"] + ".lease"
                        record.update(wait_s=round(elapsed, 3), free_mib=free, admitted=time.time(),
                                      wait_reason=last_reason, worker_limit=policy.limit)
                        yield root, active / name, record
                        return
                # No deadline runs behind another request or a busy worker.
                # Bound only a continuous memory/telemetry refusal at the head.
                if ahead or reason.startswith("observed peak:") or reason in ("worker capacity", "draining previous worker policy"):
                    pressure_since = None
                    warned_pressure = False
                elif pressure_since is None:
                    pressure_since = elapsed
                elif deadline and elapsed - pressure_since >= deadline:
                    pressure = elapsed - pressure_since
                    _record(root / "history.jsonl",
                            dict(record, outcome="admission_timeout", reason=reason,
                                 wait_s=elapsed, pressure_s=pressure), append=True)
                    raise AdmissionTimeout(f"Blender admission timeout: {reason}, "
                                           f"blocked {pressure:.1f}s, total wait {elapsed:.1f}s")
                if pressure_since is not None and elapsed - pressure_since >= 1800 and not warned_pressure:
                    warned_pressure = True
                    _note(f"WARNING FIFO head {record['request']} (pid {os.getpid()}) blocked "
                          f"for 30 minutes: {reason}. Waiting in order. Cancel this request "
                          "and resubmit later to defer it.")
                message = f"{reason}, position {len(ahead)+1}, waited {elapsed:.1f}s"
                last_reason = reason
                if elapsed >= next_note:
                    _note(message)
                    _record(file, dict(record, reason=reason, position=len(ahead)+1,
                                       pressure_warning=warned_pressure))
                    next_note = elapsed + NOTE_SECONDS
                time.sleep(min(1.0, 0.1 + elapsed / 30))
        finally:
            _discard(file)
    finally:
        entry.release()


def _inherit(fd, argv, options):
    import msvcrt
    if not options.get("close_fds", True):
        raise ValueError("worker leases require close_fds=True")
    startup = options.pop("startupinfo", None)
    startup = startup.copy() if startup else subprocess.STARTUPINFO()
    with _spawn_lock:
        dup = os.dup(fd)
        try:
            handle = msvcrt.get_osfhandle(dup)
            os.set_handle_inheritable(handle, True)
            attrs = startup.lpAttributeList
            attrs["handle_list"] = [*attrs.get("handle_list", []), handle]
            options["env"]["FORGE_LEASE_HANDLE"] = str(handle)
            return subprocess.Popen(argv, startupinfo=startup, **options)
        finally:
            os.close(dup)


class _Counters(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("faults", ct.c_uint32)] + [
        (k, ct.c_size_t) for k in "peak_ws ws pp p pnp np private peak_private".split()]


def _sample(proc):
    info = _Counters()
    peaks = None
    if ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(int(proc._handle)), ct.byref(info),
                                            ct.sizeof(info)):
        peaks = [info.peak_ws // MIB, info.peak_private // MIB]
    return dict(available_mib=memory_mib(), peaks_mib=peaks)


def _finish(proc, root, lease, record):
    info = _Counters()
    if ct.windll.psapi.GetProcessMemoryInfo(ct.c_void_p(int(proc._handle)), ct.byref(info),
                                            ct.sizeof(info)):
        record.update(peak_private_mib=info.peak_private // MIB, peak_ws_mib=info.peak_ws // MIB)
    record.update(exit=time.time(), runtime_s=round(time.time() - record["spawn"], 3),
                  returncode=proc.returncode,
                  outcome="success" if proc.returncode == 0 else "child failed")
    recorder = getattr(proc, "_forge_recorder", None)
    if recorder:
        try:
            if "peak_private_mib" in record:
                actual = [record["peak_ws_mib"], record["peak_private_mib"]]
                if any(a > e for a, e in zip(actual, record["estimate_mib"])):
                    record["underestimated"] = True
                    if record["stage"] == "review-render":
                        _note(f"WARNING {record['request']} working set/private peaks {actual} MiB "
                              f"vs estimate {record['estimate_mib']} MiB")
            recorder.finish()
        except Exception as exc:
            watchdog.emit(f"diagnostics unavailable: {exc}")
    _record(root / "history.jsonl", record, append=True)
    if queue._reclaim(lease) is not False:
        _discard(lease.with_suffix(".json"))


@contextmanager
def launch(argv, *, stage=None, executable=None, **options):
    """Yield a monitored child. Callers wait before leaving this context.
    Direct Blender call sites supply a stage. Generic runners match argv[0].
    """
    if os.name != "nt" or not (stage or background(argv, executable)):
        yield subprocess.Popen(argv, **options)
        return
    args = list(map(str, argv))
    flags = args[1:args.index("--") if "--" in args else None]
    script = _arg(flags, "-P") or _arg(flags, "--python")
    if (not stage and script and Path(script) == Path(__file__).resolve().parents[1] / "run.py"
            and _configured(args[0], executable)):
        stage = _arg(args, "--stage")
    with _fifo(args, stage) as (root, lease, record):
        base = options.get("env")
        options["env"] = {**(os.environ if base is None else base), OWNER: record["request"]}
        state = lease.with_suffix(".watch")
        options["env"][watchdog.STATE] = str(state)
        fd = queue._open_ticket(lease)
        try:
            try:
                proc = _inherit(fd, argv, options)
            finally:
                os.close(fd)
        except BaseException:
            queue._reclaim(lease)
            _record(root / "history.jsonl", dict(record, outcome="spawn failed"), append=True)
            raise
        record.update(pid=proc.pid, child_start=_stamp(proc._handle), spawn=time.time())
        _record(lease.with_suffix(".json"), record)
    try:
        log = options["env"].get(queue.ENV_WAIT_LOG)
        if log:
            try:
                with open(str(log) + ".workers", "a", encoding="ascii") as out:
                    out.write(f"{record['wait_s']}\n")
            except OSError as exc:
                _note(str(exc))
        proc._forge_state = state
        proc._forge_recorder = diagnostics_gpu.Recorder(root, record, lambda: _sample(proc), _record)
        target = _arg(args, "--out") or _arg(args, "--output")
        if target and Path(target).is_absolute():
            proc._forge_output = Path(target)
        yield proc
    finally:
        if proc.poll() is not None:
            _finish(proc, root, lease, record)
            _discard(state)


def run(argv, *, stage=None, executable=None, **options):
    """subprocess.run for Forge call sites. Timeout starts after admission."""
    if os.name != "nt" or not (stage or background(argv, executable)):
        return subprocess.run(argv, **options)
    timeout = options.pop("timeout", None)
    check = options.pop("check", False)
    data = options.pop("input", None)
    if data is not None:
        if options.get("stdin") is not None:
            raise ValueError("cannot supply both stdin and input")
        options["stdin"] = subprocess.PIPE
    if options.pop("capture_output", False):
        if options.get("stdout") is not None or options.get("stderr") is not None:
            raise ValueError("cannot combine capture_output and explicit output streams")
        options.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with (watchdog.streams(options) as collect,
          launch(argv, stage=stage, executable=executable, **options) as proc,
          proc, watchdog.background(proc) as watch):
        if collect:
            out, err = collect(proc, watch, timeout)
        else:
            out, err = _communicate(proc, data, timeout)
        if check and proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, argv, output=out, stderr=err)
        result = subprocess.CompletedProcess(argv, proc.returncode, out, err)
        result.raw_streams = getattr(proc, "_forge_bytes", None)
        recorder = getattr(proc, "_forge_recorder", None)
        result.device_findings = recorder.findings if recorder else []
        result.worker = recorder.record if recorder else {}
        return result


def _communicate(proc, data, timeout):
    try:
        return proc.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()  # Preserve the caller's explicit subprocess.run timeout.
        exc.stdout, exc.stderr = proc.communicate()
        raise
    except BaseException:
        proc.kill()
        raise


if __name__ == "__main__":
    _warn_versions()
    print(json.dumps(diagnostics(), indent=2))

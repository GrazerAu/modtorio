"""Bounded evidence for one admitted Blender process. No Blender or third-party imports."""
from collections import deque
import ctypes as ct
from functools import lru_cache
import json
import os
import re
import time
import threading

from . import __version__, watchdog

_ERROR = re.compile(r"^(?:\s*(?:[\d:.]+\s+)?(?:cycles|render)\s*\|\s*ERROR\s*:?\s*|"
                    r"(?:RuntimeError: )?Error:\s*|CUDA error:\s*)(.*)$", re.I)
_MEMORY = re.compile(r"^(?:System is out of GPU and shared host memory|"
                     r"(?:CUDA|OptiX)(?: error)?:? (?:out of memory|.*ERROR_OUT_OF_MEMORY)|"
                     r"Out of memory in (?:cu[A-Z]|CUDA|OptiX))", re.I)
_DEVICE = re.compile(r"^(?:Illegal address in (?:CUDA|cu(?:Mem|Stream|Ctx|Launch))|"
                     r"(?:an )?illegal memory access was encountered|"
                     r"(?:CUDA|OptiX)(?: error)?[: ]+.*(?:illegal address|illegal memory access|"
                     r"CUDA_ERROR_ILLEGAL_ADDRESS|OPTIX_ERROR_(?:LAUNCH_FAILURE|CUDA_ERROR))|"
                     r"Failed to .*CUDA error code: 700\b)", re.I)
_SAVE = re.compile(r"^\s*(?:[\d:.]+\s+render\s*\|\s*)?Saved:\s*['" + '"' + r"]?(.+?\.png)['" + '"' + r"]?\s*$", re.I)
_TOTAL = 1 << 20


def classify(line):
    match = _ERROR.match(line)
    if not match:
        return None
    reason = match.group(1)
    if _MEMORY.match(reason) or (line.startswith("CUDA error:") and reason.lower().startswith("out of memory")):
        return "device_memory"
    if _DEVICE.match(reason) or re.match(r"^(?:CUDA_ERROR_ILLEGAL_ADDRESS|OPTIX_ERROR_(?:CUDA_ERROR|LAUNCH_FAILURE))\b", reason):
        return "device_exception"
    return None


@lru_cache(maxsize=1)
def _nvml():
    # Only the system driver DLL. Never infer an adapter on multi-GPU hosts.
    try:
        dll = ct.WinDLL("nvml.dll", winmode=0x800)
        count, handle = ct.c_uint(), ct.c_void_p()
        version = ct.create_string_buffer(96)
        if (dll.nvmlInit_v2() or dll.nvmlDeviceGetCount_v2(ct.byref(count)) or count.value != 1
                or dll.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(handle))):
            return None
        dll.nvmlSystemGetDriverVersion(version, len(version))
        return dll, handle, version.value.decode("ascii", "replace") or None
    except (AttributeError, OSError):
        return None


def _adapter():
    api = _nvml()
    if api:
        dll, handle, version = api
        mem = (ct.c_ulonglong * 3)()
        if not dll.nvmlDeviceGetMemoryInfo(handle, ct.byref(mem)) and mem[0] and sum(mem[1:]) == mem[0]:
            return dict(driver=version, total=mem[0] // _TOTAL, free=mem[1] // _TOTAL,
                        used=mem[2] // _TOTAL)
    return None


class _Value(ct.Structure):
    _fields_ = [("status", ct.c_uint32), ("bytes", ct.c_longlong)]


class _Item(ct.Structure):
    _fields_ = [("name", ct.c_wchar_p), ("value", _Value)]


def _wddm(pid):
    """English PDH gauges. Do not sum unrelated adapters or identify system free as DXGI budget."""
    if os.name != "nt":
        return {}
    dll = ct.WinDLL("pdh.dll", winmode=0x800)
    query = ct.c_void_p()
    if dll.PdhOpenQueryW(None, 0, ct.byref(query)):
        return {}
    try:
        counters = {}
        for key, obj, field in (("local", "Adapter", "Dedicated"), ("shared", "Adapter", "Shared"),
                                ("child", "Process", "Dedicated"), ("child_shared", "Process", "Shared")):
            counter = ct.c_void_p()
            path = f"\\GPU {obj} Memory(*)\\{field} Usage"
            if not dll.PdhAddEnglishCounterW(query, path, 0, ct.byref(counter)):
                counters[key] = counter
        if dll.PdhCollectQueryData(query):
            return {}
        result = {}
        for key, counter in counters.items():
            size, count = ct.c_uint32(), ct.c_uint32()
            args = counter, 0x400, ct.byref(size), ct.byref(count)
            dll.PdhGetFormattedCounterArrayW(*args, None)
            if not 0 < size.value <= 1048576:
                continue
            buf = ct.create_string_buffer(size.value)
            if dll.PdhGetFormattedCounterArrayW(*args, buf):
                continue
            items = ct.cast(buf, ct.POINTER(_Item))[:count.value]
            rows = {item.name.removeprefix(f"pid_{pid}_"): item.value.bytes // _TOTAL
                    for item in items if item.value.status in (0, 1) and item.value.bytes >= 0
                    and (not key.startswith("child") or item.name.startswith(f"pid_{pid}_"))}
            if rows:
                result[key] = dict(list(rows.items())[:8])
        return result
    finally:
        dll.PdhCloseQuery(query)


def telemetry(pid):
    result = dict(local=None, shared=None, child=None, child_shared=None, budget=None, nvidia=None)
    try:
        result["nvidia"] = _adapter()
    except Exception:
        pass
    try:
        result.update(_wddm(pid))
    except Exception:
        pass
    return result


def envelope(root, key, gpu=None):
    """Exact cohort only. Missing/partial/legacy lines cannot create an estimate."""
    if not key:
        return None
    try:
        with (root / "history.jsonl").open("rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 524288))
            lines = f.read(524288).splitlines()
    except OSError:
        return None
    values = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
            if row.get("workload") == key and "returncode" in row:
                peaks = row["peak_ws_mib"], row["peak_private_mib"]
                if all(type(n) is int and n > 0 for n in peaks):
                    values.append(peaks)
                    if gpu is not None:
                        device = row.get("nvidia_profile")
                        if isinstance(device, list) and len(device) == 3:
                            driver, total, peak = device
                            if (isinstance(driver, str) and type(total) is int
                                    and type(peak) is int and 0 < peak <= total):
                                gpu.append(device)
                    if len(values) == 8:
                        break
        except (AttributeError, KeyError, ValueError):
            continue
    return list(map(max, zip(*values))) if values else None


def gpu_advice(profiles, snapshot):
    """Screen the matched child's observed footprint against free board memory.

    This is advisory only: PDH LUID ownership cannot generally be matched to CUDA
    ordinals and free board memory isn't the next process's residency budget.
    """
    if not profiles:
        return None
    if snapshot and snapshot.get("driver"):
        match = [p for driver, total, p in profiles
                 if driver == snapshot["driver"] and total == snapshot["total"]]
        if match and max(match) > snapshot["free"]:
            return (f"NVIDIA free {snapshot['free']} MiB below prior child dedicated "
                    f"sample {max(match)} MiB. Adapter mapping and budget unconfirmed.")


class Recorder:
    def __init__(self, root, record, sample, write):
        self.record, self.sample, self.write = record, sample, write
        self.window = deque(maxlen=8)
        self.label = self.frame = self.last_save = self.version = None
        self.saves = 0
        self.findings = []
        self.seen = set()
        self.next_sample = 0
        self.probe = None
        self.closed = False
        # Dedicated, bounded evidence ring. Review packets also retain their own logs.
        self.slot = root / "incidents" / ("%02x.json" % (int(record["request"][:2], 16) % 32))

    def observe(self, line):
        if line.startswith("[forge] rendering "):
            self.label, _, self.frame = line[18:180].strip().rpartition(" ")
            return
        if line.startswith("Blender "):
            self.version = line[:100]
        saved = _SAVE.match(line)
        if saved:
            self.saves += 1
            self.last_save = "/".join(saved.group(1).replace("\\", "/").split("/")[-3:])[-150:]
            return
        kind = classify(line)
        key = self.label, kind
        if not kind or key in self.seen or len(self.seen) >= 32:
            return
        self.seen.add(key)
        event = dict(time=time.time(), request=self.record["request"], pid=self.record["pid"],
                     kind=kind, state="observed", layer=self.label, frame=self.frame,
                     saved_messages=self.saves, last_save=self.last_save, message=line[:320])
        self.findings.append(event)
        watchdog.emit(json.dumps(event, separators=(",", ":")))
        self.tick()
        self.persist()

    def tick(self):
        if time.monotonic() < self.next_sample:
            return
        self.next_sample = time.monotonic() + 30
        sample = dict(time=time.time(), layer=self.label, frame=self.frame,
                      saved_messages=self.saves, last_save=self.last_save)
        try:
            sample.update(self.sample())
        except Exception:
            sample.update(available_mib=None, peaks_mib=None)
        sample["gpu_mib"] = None
        self.window.append(sample)
        # A cold Windows driver query can take tens of seconds. Never run one
        # on either pipe, under the FIFO head, or in a deadline/cancel loop.
        if self.probe is None or not self.probe.is_alive():
            try:
                self.probe = threading.Thread(target=self._probe, args=(sample,), daemon=True)
                self.probe.start()
            except RuntimeError:
                self.probe = None

    def _probe(self, sample):
        values = telemetry(self.record["pid"])
        if self.closed:
            return
        sample["gpu_time"] = time.time()
        sample["gpu_mib"] = values
        nv = values.get("nvidia")
        advice = gpu_advice(self.record.get("prior_device_samples"), nv)
        if advice and not self.record.get("device_warning"):
            self.record["device_warning"] = advice
            watchdog.emit(f"WARNING {self.record['request']} {advice}")
        used = [m for m in (sample["gpu_mib"].get("child") or {}).values() if m > 0]
        if nv and nv.get("driver") and len(used) == 1 and used[0] <= nv["used"]:
            prior = self.record.get("nvidia_profile", [None, None, 0])
            self.record["nvidia_profile"] = [nv["driver"], nv["total"], max(prior[2], used[0])]
        for adapter, mib in (sample["gpu_mib"].get("child") or {}).items():
            peaks = self.record.setdefault("sampled_dedicated_mib", {})
            if adapter in peaks or len(peaks) < 8:
                peaks[adapter] = max(mib, peaks.get(adapter, 0))

    def persist(self):
        try:
            self.slot.parent.mkdir(exist_ok=True)
            self.write(self.slot, dict(worker=self.record, blender=self.version, findings=self.findings,
                                       samples=list(self.window)))
        except OSError:
            pass

    def finish(self):
        self.closed = True
        if self.findings:
            self.record.update(device_events=list(dict.fromkeys(e["kind"] for e in self.findings)),
                               device_result="failed" if self.record["returncode"] else "unconfirmed")
            watchdog.emit(json.dumps({k: self.record[k] for k in
                                      ("request", "returncode", "device_events", "device_result")}))
        if self.findings or self.record["returncode"]:
            self.persist()

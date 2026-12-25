"""Small, serializable review results; no Blender dependency."""
from dataclasses import dataclass, asdict
import hashlib
import json
import locale
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import traceback
import uuid

from . import paths, watchdog, worker_admission as workers
from .hashing import file_sha256

ROOT = Path(__file__).resolve().parents[1]

@dataclass
class CommandResult:
    status: str
    returncode: int | None
    duration: float
    log_path: str

    def to_dict(self):
        return asdict(self)

STALL_SECONDS = watchdog.WARN
"""Warn after this long without progress. Only explicit cancellation or a deadline stops work."""


def _stop(proc):
    """On explicit cancellation or timeout, include the controller's Windows descendants."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True,
                           timeout=30)
        proc.kill()
        proc.wait(30)
    except subprocess.TimeoutExpired:
        pass

def _watched(argv, cwd, stall, timeout):
    """Admission happens before the explicit execution deadline starts."""
    # A pipe without a reader can block a renderer. Reserve both readers before
    # admission, and wake them even when admission or process creation fails.
    ready = threading.Event()
    printed = ([], [])
    readers = []
    proc = watch = None

    def drain(index):
        ready.wait()
        if proc is None:
            return
        stream = (proc.stdout, proc.stderr)[index]
        observer = watch
        while True:
            chunk = stream.read1(65536)
            if chunk:
                printed[index].append(chunk)
            if observer is not None:
                try:
                    observer.output(chunk, index, eof=not chunk)
                except Exception as exc:
                    observer = None
                    watchdog.emit(f"stream {index} observation unavailable: {exc}")
            if not chunk:
                return

    try:
        for index in range(2):
            try:
                reader = threading.Thread(target=drain, args=(index,), daemon=True)
                reader.start()
            except Exception as exc:
                raise OSError(f"could not start output reader before launch: {exc}") from exc
            readers.append(reader)
        with workers.launch(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env={**os.environ, "PYTHONUNBUFFERED": "1"}) as proc:
            try:
                deadline = None if timeout is None else time.monotonic() + timeout
                try:
                    watch = watchdog.Watch(proc, stall)
                except Exception as exc:
                    watchdog.emit(f"observation unavailable: {exc}")
                ready.set()
                while proc.poll() is None:
                    if watch is not None:
                        watch.tick()
                    left = 1.0 if deadline is None else deadline - time.monotonic()
                    if left <= 0:
                        break
                    try:
                        proc.wait(min(1.0, left))
                    except subprocess.TimeoutExpired:
                        pass
                code = proc.poll()
                if code is None:
                    _stop(proc)
                # Observe buffered final errors before launch() records the worker outcome.
                if proc.poll() is not None and getattr(proc, "_forge_recorder", None):
                    for reader in readers:
                        reader.join(5)
            except (KeyboardInterrupt, SystemExit):
                if proc.poll() is None:
                    _stop(proc)
                raise
    finally:
        ready.set()
        for reader in readers:
            reader.join(30)
    text = "".join(b"".join(part).decode(locale.getpreferredencoding(False), "replace") for part in printed)
    return code, text.replace("\r\n", "\n")

def run_command(argv, *, cwd=ROOT, stall=STALL_SECONDS, log_dir=None, timeout=None):
    directory = Path(log_dir or paths.logs_dir())
    directory.mkdir(parents=True, exist_ok=True)
    log = directory / (uuid.uuid4().hex + ".log")
    start = time.monotonic()
    rc = None
    try:
        rc, output = _watched(argv, cwd, stall, timeout)
        status = "execution_timeout" if rc is None else "success" if rc == 0 else "nonzero_exit"
        if rc == workers.AdmissionTimeout.exit_code:
            for outcome in ("admission_timeout", "admission_impossible"):
                if f'"outcome": "{outcome}"' in output:
                    status = outcome
        if rc is None:
            output += f"\n[forge] stopped at explicit execution deadline ({timeout:g} s)\n"
    except workers.AdmissionTimeout as exc:
        status = exc.outcome
        output = str(exc)
    except OSError as exc:
        status = "launch_denied" if isinstance(exc, PermissionError) else "launch_error"
        output = traceback.format_exc()
    log.write_text(output, encoding="utf-8")
    return CommandResult(status, rc, round(time.monotonic()-start, 3), str(log))

def fingerprint(files, root=ROOT):
    root = Path(root).resolve()
    rows = {str(Path(p).resolve().relative_to(root)): file_sha256(p)
            for p in sorted(set(files), key=str)}
    return {"sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(), "files": rows}

def source_identity():
    """Conservative dependency closure: every engine module, contract and asset file under
    `forge/`, and every build's Python, wherever its bundle lives."""
    from . import entities

    files = [p for p in (ROOT / "forge").rglob("*")
             if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"]
    files += entities.all_source_files()
    rows = {paths.display(p): file_sha256(p) for p in sorted(set(files), key=str)}
    return {"sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
            "files": rows}

def image_metrics(path, *, started_ns=0, region=None):
    from PIL import Image
    path = Path(path)
    if not path.exists():
        return {"valid": False, "reason": "missing"}
    if path.stat().st_mtime_ns < started_ns:
        return {"valid": False, "reason": "stale"}
    with Image.open(path) as image:
        if region:
            image = image.crop(tuple(region))
        pixels = list(image.convert("RGBA").getdata())
        values = sorted(max(p[:3]) for p in pixels if p[3] > 0)
        bright = sum(v > 12 for v in values)
        coverage = bright / len(pixels)
        percentile = values[min(len(values)-1, int(len(values)*.99))] if values else 0
    variation = (max(values)-min(values)) if values else 0
    valid = bright >= 4 and (variation > 8 or len(values) < len(pixels))
    return {"valid": valid, "reason": "foreground" if valid else "empty_foreground",
            "variation": variation, "region": region,
            "coverage": coverage, "bright_p99": percentile,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "mtime_ns": path.stat().st_mtime_ns}

def affine_point(transform, x, y):
    """Image pixel of ground point `(x, y)` in tiles, from a `world_to_image` transform:
    `origin_px`, `x_tile_px` and `y_tile_px`."""
    origin = transform["origin_px"]; bx = transform["x_tile_px"]; by = transform["y_tile_px"]
    return (origin[0] + x * bx[0] + y * by[0], origin[1] + x * bx[1] + y * by[1])


GAME_GRID_FORMULA = ("square game tiles: x_tile = camera x_tile; y_tile = x_tile turned 90 degrees "
                     "up the screen; origin = the camera's image of (0, -D/2, 0) moved D/2 tiles up")
"""How `game_ground` places the game's tile grid on a camera render."""


def game_ground(camera, footprint):
    """The game's square tile grid on a render, as a `world_to_image` transform.

    `camera` is the render's own ground transform (`origin_px`, `x_tile_px`, `y_tile_px`), in
    which a tile of depth is foreshortened to `cos(tilt)` of a tile of width. The game draws its
    tiles square and registers a Forge sprite so the foreshortened front ground edge, world
    `(0, -D/2, 0)`, lies on the footprint's south edge (`forge/contract.py`, Registration). So the
    game's entity position sits D/2 square tiles above the camera's image of that edge, and its
    tile of depth is a tile of width turned up the screen."""
    _, depth = footprint
    origin, bx, by = camera["origin_px"], camera["x_tile_px"], camera["y_tile_px"]
    south = (origin[0] - depth / 2 * by[0], origin[1] - depth / 2 * by[1])
    up = [bx[1], -bx[0]]                  # x_tile turned a quarter turn toward the screen's top
    return {"origin_px": [south[0] + depth / 2 * up[0], south[1] + depth / 2 * up[1]],
            "x_tile_px": [bx[0], bx[1]], "y_tile_px": up}


def draw_grid(image, transform, footprint):
    """A copy of `image` with the footprint's one-tile ground grid, its bold outline and the
    entity origin drawn over it; the rendered pixels underneath are unchanged."""
    from PIL import ImageDraw
    out = image.copy().convert("RGBA"); draw = ImageDraw.Draw(out, "RGBA")
    width, depth = footprint; x0, x1 = -width / 2, width / 2; y0, y1 = -depth / 2, depth / 2
    thin = max(1, round(max(out.size) / 512)); bold = max(3, round(max(out.size) / 180))
    for i in range(int(width) + 1):
        x = x0 + i
        draw.line([affine_point(transform, x, y0), affine_point(transform, x, y1)],
                  fill=(82, 214, 255, 170), width=thin)
    for i in range(int(depth) + 1):
        y = y0 + i
        draw.line([affine_point(transform, x0, y), affine_point(transform, x1, y)],
                  fill=(82, 214, 255, 170), width=thin)
    corners = [affine_point(transform, x0, y0), affine_point(transform, x1, y0),
               affine_point(transform, x1, y1), affine_point(transform, x0, y1)]
    draw.line(corners + [corners[0]], fill=(255, 196, 52, 235), width=bold, joint="curve")
    ox, oy = transform["origin_px"]; radius = max(4, bold + 2)
    draw.ellipse((ox - radius, oy - radius, ox + radius, oy + radius), outline=(255, 73, 91, 255), width=bold)
    draw.line((ox - radius * 2, oy, ox + radius * 2, oy), fill=(255, 73, 91, 255), width=bold)
    draw.line((ox, oy - radius * 2, ox, oy + radius * 2), fill=(255, 73, 91, 255), width=bold)
    return out


CAMERA_FLOAT_TOLERANCE = 1e-6
CAMERA_FLOAT_FIELDS = frozenset({"rotation_x", "rotation_y", "rotation_z", "ortho_scale"})


def validate_camera_contract(actual, expected):
    """Reject any camera state that would invalidate the recorded projection."""
    for key, wanted in expected.items():
        if key not in actual:
            raise ValueError("camera contract missing: " + key)
        got = actual[key]
        if key in CAMERA_FLOAT_FIELDS:
            matches = math.isclose(got, wanted, rel_tol=0.0,
                                   abs_tol=CAMERA_FLOAT_TOLERANCE)
        else:
            matches = got == wanted
        if not matches:
            raise ValueError("camera contract mismatch: " + key)
    return True


def _identity_hash(value, label):
    if not isinstance(value, dict) or not value.get("sha256"):
        raise ValueError("baseline missing provenance: " + label)
    return value["sha256"]


def _evidence_provenance(item, label):
    for key in ("source", "scene"):
        _identity_hash(item.get(key), f"{label}.{key}")
    for key in ("revision", "output_hash"):
        if not item.get(key):
            raise ValueError(f"baseline missing provenance: {label}.{key}")
    freshness = item.get("freshness")
    if (not isinstance(freshness, dict) or not freshness.get("valid")
            or freshness.get("sha256") != item["output_hash"]):
        raise ValueError(f"baseline missing provenance: {label}.freshness")
    camera = item.get("camera")
    _identity_hash(camera, f"{label}.camera")
    camera_fields = {
        "name", "type", "rotation_mode", "rotation_x", "rotation_y", "rotation_z",
        "sensor_fit", "shift_x", "shift_y", "ortho_scale", "resolution",
        "pixel_aspect_x", "pixel_aspect_y", "matrix", "tilt_deg", "yaw_deg",
    }
    if not camera_fields.issubset(camera):
        raise ValueError(f"baseline missing provenance: {label}.camera.identity")
    grid = item.get("grid")
    grid_fields = {"formula", "world_to_image", "interval_tiles", "footprint",
                   "displayed_width_to_depth", "footprint_outline", "entity_origin",
                   "post_process_only"}
    if not isinstance(grid, dict) or not grid_fields.issubset(grid):
        raise ValueError(f"baseline missing provenance: {label}.grid")
    transform = grid.get("world_to_image")
    if (not isinstance(transform, dict)
            or not {"origin_px", "x_tile_px", "y_tile_px"}.issubset(transform)):
        raise ValueError(f"baseline missing provenance: {label}.grid.transform")
    if "crop_rectangle" not in item:
        raise ValueError(f"baseline missing provenance: {label}.crop_rectangle")
    composition = item.get("composition")
    if not isinstance(composition, dict):
        raise ValueError(f"baseline missing provenance: {label}.composition")
    if not {"base", "shadow"}.issubset(composition):
        raise ValueError(f"baseline missing provenance: {label}.composition.rules")
    raw = composition.get("raw_passes")
    order = composition.get("order")
    if not isinstance(raw, dict) or not isinstance(order, list) or set(raw) != set(order):
        raise ValueError(f"baseline missing provenance: {label}.raw_passes")
    for name, evidence in raw.items():
        if not isinstance(evidence, dict):
            raise ValueError(f"baseline missing provenance: {label}.raw_passes.{name}")
        fresh = evidence.get("freshness")
        if (not evidence.get("path") or not isinstance(fresh, dict) or not fresh.get("valid")
                or not fresh.get("sha256")):
            raise ValueError(f"baseline missing provenance: {label}.raw_passes.{name}")
    composite = composition.get("composite")
    composite_fresh = composite.get("freshness") if isinstance(composite, dict) else None
    if (not isinstance(composite, dict) or not composite.get("path")
            or not isinstance(composite_fresh, dict) or not composite_fresh.get("valid")
            or not composite_fresh.get("sha256")):
        raise ValueError(f"baseline missing provenance: {label}.composite")


def _composition_signature(item):
    composition = item["composition"]
    return {
        "order": composition["order"],
        "raw_passes": sorted(composition["raw_passes"]),
        **{key: value for key, value in composition.items()
           if key not in ("raw_passes", "composite", "order")},
    }


def compatible_baseline(current, baseline):
    """Require equivalent canonical capture contracts and valid provenance."""
    _evidence_provenance(current, "current")
    _evidence_provenance(baseline, "baseline")
    required = ("build", "view", "pass", "frame", "engine", "settings", "kind")
    for key in required:
        if key not in baseline or baseline[key] != current.get(key):
            raise ValueError("incompatible baseline: " + key)
    for key in ("camera", "grid", "crop_rectangle"):
        if baseline.get(key) != current.get(key):
            raise ValueError("incompatible baseline: " + key)
    if _composition_signature(baseline) != _composition_signature(current):
        raise ValueError("incompatible baseline: composition")
    return True

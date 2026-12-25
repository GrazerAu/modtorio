"""Reuse only the raw pass files of an otherwise clean south-gap finding.

A caller supplies the original attempt. Keep the files there, bind their digests
to the receipt, and run Blender's scene preparation, checks and evidence anew.
"""
import hashlib
import json
import os
import re
from pathlib import Path

from PIL import Image

from . import __version__, paths, render_diagnostics
from .contract import geometry
from .review_gate import digest, target_identity
from .sources import BlendSource
from .views import output_names, resolve
from .workflow import render_fingerprint

RECEIPT = "verified-layers.json"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def environment(build):
    """Bind declared switches even when an adapter uses a non-Forge variable."""
    variants = paths.review_data(build).get("review_variants", {})
    declared = {key for group in variants.values() for key in group}
    values = {k: v for k, v in os.environ.items()
              if k.startswith(("CYCLES_", "BLENDER_", "CUDA_", "FORGE_RENDER_", "FORGE_CYCLES_"))
              or k in {"COMPUTERNAME", "OCIO", "PROCESSOR_IDENTIFIER"} or k in declared}
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def identity(build, spec, source_hash, frames, executable):
    """Refuse unknown reads. Keep the pinned source too, even when it over-invalidates."""
    if (not isinstance(spec.source, BlendSource) or spec.source.mode != "open-scene"
            or spec.source.preservation != "preserve"):
        return None
    if os.getenv("FORGE_CYCLES_DEVICE") == "EITHER" or os.getenv("OCIO"):
        return None
    render, problems = render_fingerprint(build, spec, 128)
    if problems:
        return None
    from . import inputs
    files, problems = inputs.render_inputs(build, spec)
    if problems or any(not p.is_file() for p in files):
        return None
    names = paths.review_data(build).get("construction_evidence")
    if (not isinstance(names, list) or not names or len(set(names)) != len(names)
            or any(not isinstance(n, str) or Path(n).name != n or not n.endswith(".png")
                   for n in names)):
        return None
    return dict(schema=2, build=build, source=source_hash, engine=__version__, frames=frames,
                construction=sorted(names),
                render=render, target=target_identity(build, spec, render_only=True),
                binary=digest(executable), samples=128, machine=os.getenv("COMPUTERNAME"),
                environment=environment(build))


def _stills(raw, key):
    """Construction PNGs are fresh evidence, never copied as raw pass inputs."""
    names = key["construction"]
    if {p.name for p in raw.glob("*.png")} != set(names):
        raise ValueError("unexpected or missing construction evidence")
    records = {}
    for name in names:
        path = raw / name
        if path.is_symlink() or not paths.within(path, raw):
            raise ValueError("external construction evidence")
        with Image.open(path) as image:
            if image.format != "PNG" or min(image.size) < 256 or image.n_frames != 1:
                raise ValueError("invalid construction evidence")
            image.verify()
        with Image.open(path) as image:
            image.load()
            records[name] = dict(file=digest(path), size=list(image.size), mode=image.mode,
                                 pixels=hashlib.sha256(image.tobytes()).hexdigest())
    return records


def _resting_outputs(raw, spec):
    """Only the tone gate's exact base + mechanism composite may sit beside the passes."""
    from .sheet import RESTING, _resting
    derived = {}
    for direction in output_names(spec.views, spec.directions) or ("",):
        root = raw / direction
        folder = root / RESTING
        if not folder.exists():
            continue
        path = folder / "0000.png"
        if ("mechanism" not in spec.passes or not (root / "mechanism" / path.name).is_file()
                or set(folder.iterdir()) != {path}):
            raise ValueError("unexpected resting evidence")
        expected = _resting(root, 0, True)
        with Image.open(path) as image:
            if image.format != "PNG" or image.n_frames != 1:
                raise ValueError("expected one resting PNG")
            image.verify()
        with Image.open(path) as image:
            if (expected is None or image.format != "PNG" or image.mode != "RGBA"
                    or image.size != expected.shape[1::-1] or image.tobytes() != expected.tobytes()):
                raise ValueError("resting evidence differs from raw layers")
        derived[path.relative_to(raw).as_posix()] = digest(path)
    return derived


def _layers(raw, spec, frames, setup, *, derived=None):
    from .review_packet import _verify_layers
    names = output_names(spec.views, spec.directions) or (None,)
    roots = {x.name for x in raw.iterdir() if x.is_dir()}
    if names != (None,) and roots != set(names):
        raise ValueError("unexpected view folder")
    for view in names:
        folder = raw / (view or "")
        found = {x.name for x in folder.iterdir()} if view else roots
        extras = {Path(p).parent.name for p in derived or ()
                  if (raw / p).parent.parent == folder}
        if found != set(spec.passes) | extras:
            raise ValueError("unexpected pass or view contents")
    expected, files = {}, {}
    for row, direction in zip(resolve(spec.views, spec.directions), names, strict=True):
        name = row.factorio_key or row.name
        expected[name] = set()
        for layer in spec.passes:
            folder = raw / (direction or "") / layer
            if (folder / ".absent").exists():
                members = {".absent"}
            else:
                expected[name].add(layer)
                actual = setup["views"][name][layer]
                size = geometry(spec, layer, direction)
                if (actual["resolution"] != [size.res_x, size.res_y] or
                        not actual.get("reuse_device") or actual["samples"] != 128):
                    raise ValueError("unverified render settings")
                members = {f"{i % spec.frames_for(layer):04d}.png" for i in frames}
            if {x.name for x in folder.iterdir()} != members:
                raise ValueError("incomplete or unexpected pass files")
            for member in members:
                path = folder / member
                if not paths.within(path.resolve(), raw.resolve()) or path.is_symlink():
                    raise ValueError("layer outside attempt")
                files[path.relative_to(raw).as_posix()] = digest(path)
    if any(p.stem.isdecimal() for p in raw.glob("*.png")):
        raise ValueError("unexpected root frame")
    if {k: set(v) for k, v in setup["views"].items()} != expected:
        raise ValueError("unexpected render setup")
    return files, _verify_layers(spec, raw, frames)


def _successful(packet, spec, source):
    raw = packet / "raw" / spec.id
    if (not paths.within(raw, packet) or any(p.is_symlink() or not paths.within(p, raw)
                                            for p in raw.rglob("*"))):
        raise ValueError("unexpected external layer path")
    attempt = _read(packet / "render-attempt.json")
    worker = attempt["worker"]
    checks = _read(raw / "review-checks.json")
    if (attempt["returncode"] != 0
            or worker.get("outcome") != "success" or worker.get("returncode") != 0
            or worker.get("device_events") or worker.get("device_result")
            or worker.get("stage") != "review-render" or attempt["findings"] != []
            or checks.get("render_skipped") or checks["source_sha256"] != source
            or attempt["source_sha256"] != source):
        raise ValueError("render was not verified")
    log = packet / "blender.log"
    with log.open(encoding="utf-8", errors="replace") as stream:
        fault = re.compile(r"\b(?:cancelled|canceled|fatal|error|exception|traceback)\b", re.I)
        if any(render_diagnostics.classify(line.strip()) or fault.search(line) for line in stream):
            raise ValueError("renderer fault or cancellation")
    return attempt


def _record(packet, spec, key, target):
    if not key:
        raise ValueError("render inputs not verified")
    attempt = _successful(packet, spec, key["source"])
    raw = packet / "raw" / spec.id
    setup = _read(raw / "render-setup.json")
    if (attempt.get("inputs") != key or setup["build"] != key["build"]
            or setup["source_sha256"] != key["source"]):
        raise ValueError("render setup differs from input identity")
    derived = _resting_outputs(raw, spec)
    files, counts = _layers(raw, spec, key["frames"], setup, derived=derived)
    if counts != attempt["decoded_layers"]:
        raise ValueError("layer count changed")
    return dict(inputs=key, decision=target, files=files, setup=setup,
                construction=_stills(raw, key), derived=derived,
                evidence={p.relative_to(packet).as_posix(): digest(p) for p in
                          (packet / "render-attempt.json", packet / "blender.log", raw / "review-checks.json",
                           packet / "fill.json")}, attempt=packet.name)


def publish(packet, build, spec, source_hash, frames, target, fill):
    if not fill or not all("the south edge" in line for line in fill):
        return
    from .review_packet import _blender
    try:
        key = identity(build, spec, source_hash, frames, _blender())
        data = _record(packet, spec, key, target)
        tmp = packet / (RECEIPT + ".tmp")
        tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        tmp.replace(packet / RECEIPT)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        print(f"[forge] no reusable layers: {exc}")


def lookup(previous, packet, build, spec, source_hash, frames, target):
    from .review_packet import _blender
    previous = Path(previous).resolve()
    if previous.parent != packet.parent.resolve() or previous == packet.resolve():
        raise ValueError("expected a previous attempt for this build")
    saved = _read(previous / RECEIPT)
    stopped = _read(previous / "findings.json")
    key = identity(build, spec, source_hash, frames, _blender())
    if (not key or saved["inputs"] != key or saved["decision"] == target
            or stopped["input_failures"] or not stopped["findings"]
            or not all("the south edge" in line for line in stopped["findings"])
            or saved != _record(previous, spec, key, saved["decision"])):
        raise ValueError("prior layers are stale or incomplete, use --fresh")
    return dict(raw=previous / "raw" / spec.id, receipt=saved)


def confirm(prior, packet, build, spec, source_hash, frames):
    from .review_packet import _blender
    saved = prior["receipt"]
    _successful(packet, spec, source_hash)
    raw = packet / "raw" / spec.id
    setup = _read(raw / "render-setup.json")
    if (setup != saved["setup"] or identity(build, spec, source_hash, frames, _blender()) != saved["inputs"]
            or _layers(raw, spec, frames, setup)[0] != saved["files"]):
        raise ValueError("replayed layer files or runtime setup differ, use --fresh")
    for name, record in _stills(raw, saved["inputs"]).items():
        if any(record[k] != saved["construction"][name][k] for k in ("mode", "size", "pixels")):
            raise ValueError(f"fresh construction evidence differs: {name}, use --fresh")
    return dict(attempt=saved["attempt"], receipt=digest(prior["raw"].parent.parent / RECEIPT),
                decision=saved["decision"], files=saved["files"])

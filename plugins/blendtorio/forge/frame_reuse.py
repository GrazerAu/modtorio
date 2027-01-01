"""Draw a building's frames once: continue an interrupted review, then build the game sprites.

`resume` hands a new review attempt the finished frames of an earlier attempt that stopped before
its packet was written. `promote` proves that the accepted packet's frames still match everything
Forge reads and notes it in the packet, and `reviewed` hands those frames to `forge run` in place
of its render step.

Frames are used only when everything that shaped them is unchanged: the model, the settings, the
Forge and Blender versions and the machine (`review_layers.identity`). Anything else raises
`NotReusable` with the reason, and the caller draws the frames as usual.
"""

from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from . import entities, paths
from .hashing import content_bytes
from .lights import RECEIVED
from .review_gate import digest, read_state
from .review_layers import (_layers, _read, _resting_outputs, _stills, _successful, environment,
                            identity)
from .sheet import RESTING
from .sources import master, sha256
from .views import output_names, resolve
from .workflow import _building_grade, _without_exceptions

NOTE = "frames.json"
"""Beside an accepted packet's manifest: proof that its frames are the promoted master's."""

SCHEMA = 2
"""The proof's form. Version 1 held one fingerprint over the build's check lists too."""
SAMPLES = 128
"""What every review renders with (`review_packet._render`)."""


class NotReusable(ValueError):
    """The finished frames cannot be used; the message says why."""


def _finished(attempt: Path, spec, key: dict) -> dict[str, str]:
    """Every file of a finished review render under `raw/<id>/` with its digest. Raises when the
    render failed, drew something else than `key` or is not whole."""
    record = _successful(attempt, spec, key["source"])
    raw = attempt / "raw" / spec.id
    setup = _read(raw / "render-setup.json")
    if (record.get("inputs") != key or setup["build"] != key["build"]
            or setup["source_sha256"] != key["source"]):
        raise NotReusable("the model, a setting, Forge, Blender or the machine changed")
    # `reuse_device` says whether a live scene may replay the frames. These are copied, never
    # replayed, so an empty one is no fault here.
    copied = {**setup, "views": {
        view: {name: {**row, "reuse_device": row.get("reuse_device") or "copied"}
               for name, row in layers.items()} for view, layers in setup["views"].items()}}
    files, counts = _layers(raw, spec, key["frames"], copied, derived=_resting_outputs(raw, spec))
    if counts != record["decoded_layers"]:
        raise NotReusable("the number of frames changed")
    files.update({name: row["file"] for name, row in _stills(raw, key).items()})
    files.update({name: digest(raw / name)
                  for name in ("render-setup.json", "review-checks.json", "wiring.lua")})
    if (raw / "footprint.json").is_file():  # packs made before 2027 name it in wiring.lua
        files["footprint.json"] = digest(raw / "footprint.json")
    return files


def _attempts(packet: Path) -> list[Path]:
    """The other attempts at this model and review target that wrote no manifest, newest first."""
    base = re.sub(r"-attempt-\d+$", "", packet.name)
    found = {}
    for folder in packet.parent.glob(base + "*"):
        number = re.fullmatch(re.escape(base) + r"(?:-attempt-(\d+))?", folder.name)
        if (number and folder.is_dir() and folder != packet
                and not (folder / "manifest.json").exists()):
            found[int(number[1] or 1)] = folder
    return [found[number] for number in sorted(found, reverse=True)]


def resume(build: str, spec, source_hash: str, packet: Path, frames: list[int]) -> str | None:
    """Copy the finished frames of an interrupted attempt into `packet`, which has none yet.
    Returns that attempt's name, or None when no attempt finished its render with these inputs.
    The checks and pictures that follow a render still run in the new attempt."""
    from .review_packet import _blender
    attempts = _attempts(packet)
    try:
        key = identity(build, spec, source_hash, frames, _blender()) if attempts else None
    except Exception:  # noqa: BLE001 -- whatever is wrong with old frames, drawing still works
        key = None
    if key is None:
        return None
    for attempt in attempts:
        try:
            files = _finished(attempt, spec, key)
            for name in files:
                target = packet / "raw" / spec.id / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(attempt / "raw" / spec.id / name, target)
            shutil.copyfile(attempt / "blender.log", packet / "blender.log")
            record = {**_read(attempt / "render-attempt.json"), "resumed_from": attempt.name}
            (packet / "render-attempt.json").write_text(json.dumps(record, indent=2),
                                                        encoding="utf-8")
            if _finished(packet, spec, key) != files:
                raise NotReusable("a frame changed while it was copied")
        except Exception as exc:  # noqa: BLE001 -- the next attempt, or a render, still works
            print(f"[forge] {attempt.name} cannot be continued: {exc}", flush=True)
            shutil.rmtree(packet / "raw", ignore_errors=True)
            for name in ("blender.log", "render-attempt.json"):
                (packet / name).unlink(missing_ok=True)
            continue
        print(f"[forge] continuing {attempt.name}: its finished frames are used and none is "
              "drawn again", flush=True)
        return attempt.name
    return None


def _accepted_packet(build: str, spec) -> tuple[Path, dict]:
    """The packet the build's accepted review was given for, and that acceptance."""
    accepted = read_state(build).get("accepted") or {}
    root = paths.out_dir(spec.id) / "review"
    for folder in sorted(root.iterdir()) if accepted and root.is_dir() else ():
        manifest = folder / "manifest.json"
        if manifest.is_file() and digest(manifest) == accepted["manifest_sha256"]:
            return folder, accepted
    raise NotReusable("the accepted review's packet is gone" if accepted
                      else "the build has no accepted review")


CHECK_LISTS = ("FINISH_ALLOW", "CLEARANCE_ALLOW")
"""The build module's lists of what its checks let through. `forge run` checks clearance after the
promotion, and explaining a pair there changes nothing that is drawn."""


def _adapter(raw: bytes) -> bytes:
    """A build module's bytes without its pin and its check lists. A list that anything else in
    the module mentions stays, since that code could draw from it. A comment and a `+=` both count
    as a mention."""
    for name in CHECK_LISTS:
        if raw.count(name.encode()) == 1:
            raw = _without_exceptions(raw, name)
    return re.sub(rb"(expected_sha256\s*=\s*['\"])[0-9a-fA-F]{64}", rb"\1", raw)


def _spec(spec) -> str:
    """The build's settings as evaluated, without the master's pin and what draws nothing. An
    environment variable can change one while every file stays the same."""
    values = asdict(spec)
    for name in ("lua_header_comments", "entity", "moving_groups"):
        values.pop(name, None)
    return re.sub(r'("expected_sha256": ")[0-9a-fA-F]{64}', r"\1",
                  json.dumps(values, sort_keys=True, default=str))


def _other_inputs(build: str, spec) -> dict[str, str]:
    """Everything the frames were drawn from but the master: each file's digest and the settings."""
    from .inputs import render_inputs
    files, problems = render_inputs(build, spec)
    if problems:
        raise NotReusable("; ".join(problems))
    adapter = entities.find(build).path.resolve()
    saved = (entities.source_root(build) / master(spec.source).path).resolve()
    found = {paths.display(path): hashlib.sha256(
        _adapter(content_bytes(path)) if path == adapter else content_bytes(path)
    ).hexdigest() for path in files if path != saved}
    found["spec"] = _spec(spec)
    found["building grade"] = json.dumps(_building_grade(build, spec), sort_keys=True)
    return found


def _machine(build: str) -> dict:
    from .review_packet import _blender
    return {"blender": digest(_blender()), "machine": os.getenv("COMPUTERNAME"),
            "environment": environment(build)}


def _prove(build: str, spec, packet: Path, source_hash: str) -> None:
    """Raise unless `packet` holds every frame a production render of `source_hash` would draw."""
    from .review_packet import _blender
    if spec.carried_shadow is not None:
        raise NotReusable("a review does not draw the shadow that moving parts receive")
    frames = _read(packet / "render-attempt.json").get("inputs", {}).get("frames")
    if frames != list(range(max(spec.frames_for(name) for name in spec.passes))):
        raise NotReusable("the review did not draw every frame")
    key = identity(build, spec, source_hash, frames, _blender())
    if key is None:
        raise NotReusable("Forge cannot tell everything this build reads")
    _finished(packet, spec, key)


def promote(build: str, action) -> dict:
    """Run the promotion `action(build)` and note in the accepted packet that its frames show the
    new master. A promotion changes the adapter's pin and the master's bytes and nothing else, so
    it is the one moment when the frames can be proved. It never fails because of its frames: the
    result's `frames` says whether `forge run` can use them, and why not."""
    module = entities.load(build)
    if not hasattr(module, "SPEC"):
        return action(build)
    reason = packet = accepted = before = None
    try:
        packet, accepted = _accepted_packet(build, module.SPEC)
        # First, so an input edited while the frames are being checked shows up in `_note`.
        before = _other_inputs(build, module.SPEC)
        _prove(build, module.SPEC, packet, accepted["source_sha256"])
    except Exception as exc:  # noqa: BLE001 -- reported; the promotion does not need the frames
        reason = str(exc) or type(exc).__name__
    result = action(build)
    if reason is None:
        try:
            _note(build, packet, accepted, before)
        except Exception as exc:  # noqa: BLE001 -- reported; the promotion already happened
            reason = str(exc) or type(exc).__name__
    result["frames"] = (f"forge run {build} will draw its frames: {reason}" if reason
                        else f"forge run {build} will use the reviewed frames")
    return result


def _note(build: str, packet: Path, accepted: dict, before: dict) -> None:
    spec = entities.load(build, reload=True).SPEC
    if (_other_inputs(build, spec) != before
            or master(spec.source).expected_sha256.upper() != accepted["source_sha256"].upper()):
        raise NotReusable("something besides the master changed during the promotion")
    note = {"schema": SCHEMA, "build": build, "manifest_sha256": accepted["manifest_sha256"],
            "inputs": before, **_machine(build)}
    temporary = packet / (NOTE + ".tmp")
    temporary.write_text(json.dumps(note, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(packet / NOTE)


def reviewed(build: str, spec, plan: dict, out: Path) -> dict:
    """Put the accepted review's frames in `out/<id>/` in place of a render, and return what the
    receipt records about them. Raises `NotReusable` when `promote` left no proof, when something
    changed since, or when a frame differs from the accepted one."""
    try:
        packet, accepted, copies = _checked(build, spec, plan)
        _install(packet / "raw" / spec.id, out / spec.id, copies)
    except NotReusable:
        raise
    except Exception as exc:  # noqa: BLE001 -- the caller draws the frames instead
        raise NotReusable(f"{type(exc).__name__}: {exc}") from exc
    return {"review_key": accepted["review_key"], "manifest_sha256": accepted["manifest_sha256"],
            "packet": paths.display(packet)}


def _checked(build: str, spec, plan: dict) -> tuple[Path, dict, dict[Path, dict[str, str]]]:
    """The accepted packet, its acceptance, and each pass folder with its files' digests."""
    if plan["samples"] != SAMPLES:
        raise NotReusable(f"a review draws with {SAMPLES} samples")
    packet, accepted = _accepted_packet(build, spec)
    if not (packet / NOTE).is_file():
        raise NotReusable("its promotion did not prove the reviewed frames")
    pinned = master(spec.source)
    if {pinned.expected_sha256.upper(), sha256(entities.source_root(build) / pinned.path).upper()
            } != {accepted["source_sha256"].upper()}:
        raise NotReusable("the model changed since the promotion")
    note = _read(packet / NOTE)
    if note.get("schema") != SCHEMA:
        raise NotReusable("another version of Forge wrote the promotion's proof")
    if note != {
            "schema": SCHEMA, "build": build, "manifest_sha256": accepted["manifest_sha256"],
            "inputs": _other_inputs(build, spec), **_machine(build)}:
        raise NotReusable("a setting, Forge, Blender or the machine changed since the promotion")
    manifest = _read(packet / "manifest.json")
    raw = packet / "raw" / spec.id
    setup = _read(raw / "render-setup.json")
    if setup != manifest["render_setup"]["runtime"]:
        raise NotReusable("the review's record of its render settings changed")
    copies = {}
    for view, direction in zip(resolve(spec.views, spec.directions),
                               output_names(spec.views, spec.directions) or ("",), strict=True):
        drawn = setup["views"][view.factorio_key or view.name]
        for name in spec.passes:
            folder = Path(direction) / name
            names = ([f"{i:04d}.png" for i in range(spec.frames_for(name))] if name in drawn
                     else [".absent"])
            copies[folder] = {file: digest(raw / folder / file) for file in names}
            for file, found in copies[folder].items():
                key = (raw / folder / file).relative_to(packet).as_posix()
                if name in drawn and found != manifest["content_sha256"].get(key):
                    raise NotReusable(f"a frame changed since the review: {key}")
    return packet, accepted, copies


def _install(raw: Path, target: Path, copies: dict[Path, dict[str, str]]) -> None:
    """Copy the pass folders beside the old ones, then swap them in whole, so no frame or
    `.absent` marker of an earlier build stays behind."""
    stage = target / ".reviewed-frames"
    shutil.rmtree(stage, ignore_errors=True)
    try:
        for folder, files in copies.items():
            (stage / folder).mkdir(parents=True)
            for file, expected in files.items():
                shutil.copyfile(raw / folder / file, stage / folder / file)
                if digest(stage / folder / file) != expected:
                    raise NotReusable(f"a frame changed while it was copied: {folder}/{file}")
        for folder in copies:
            for old in (folder, folder.parent / RECEIVED, folder.parent / RESTING):
                if (target / old).exists():
                    shutil.rmtree(target / old)
            (target / folder).parent.mkdir(parents=True, exist_ok=True)
            (stage / folder).rename(target / folder)
        shutil.copyfile(raw / "render-setup.json", target / "render-setup.json")
    finally:
        shutil.rmtree(stage, ignore_errors=True)

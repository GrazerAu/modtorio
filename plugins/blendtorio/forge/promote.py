"""Accept a prepared review packet, capture its approval preview and promote it.

`forge.review_flow` re-exports this module.

The preview (forge-v3 SPEC 6.1, `D6`) is bound to one review packet and made from its Blender
pictures alone. Nothing here starts the game. `capture_preview` writes
`out/<id>/ingame/<review key[:20]>/` outside the packet, so its manifest stays hash-stable:
`preview-day.webp`, a small copy of the packet's working loop (`preview-day.gif` for a GIF loop,
`preview-day.png` for a still build or an item), and `ingame.json`, which records the review key,
the manifest, candidate and picture digests and each preview's digest. Once the building is
installed, `forge ingame loop run --live` films it working in the live mod.

Reviews accepted before this kept a game capture (mode `consumer` or `preview-mod`). Status,
promotion and rollback still read those.

`accept_owner` and a passing `capture_review` make the preview when the packet has none that
matches (`capture_preview`).
`_install_acceptance` copies only `ACCEPTED_FILES`, the acceptance record and the capture into
`review/accepted/`, and `_promote_pin` moves the previews beside the master, removes the accepted
`source.blend`, the orphaned `.review-*.blend` snapshots and records again what the master reads
(`<stem>.deps.json`). Those steps run after the promotion is committed, so one that fails is
reported in the result and never raised.
"""

from __future__ import annotations

from contextlib import contextmanager
import datetime
import errno
import time
import uuid
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

from . import entities, paths
from .review_gate import (ROOT, digest, read_state, reset_critique_rounds, save_state,
                          target_identity, upgrade_state)
from .sources import blend_sources, master as source_master, sha256
from .review_packet import (_config, _expected_native_request, _item_build, _latest_packet,
                            _reviewer_selection, _validate_packet_checks, _validate_packet_images,
                            _validate_visual_gate)
from .review_critique import _critique_status


def promote(build: str) -> dict:
    if _item_build(build):
        from . import item_review
        return item_review.promote(build)
    spec = entities.load(build).SPEC
    state = read_state(build)
    accepted, _ = _accepted_review(build, state)
    if target_identity(build, spec) != accepted["target"]:
        raise ValueError("review target changed before promotion")
    return _promote_pin(build, spec.source, state, accepted)


def _accepted_review(build: str, state: dict) -> tuple[dict, str]:
    """The build's accepted review and who accepted it. Raises ValueError when there is none."""
    accepted = state.get("accepted")
    if not accepted or accepted.get("build") != build:
        raise ValueError("no accepted review for this build")
    accepted_by = accepted.get("by", "native")
    if accepted_by not in ACCEPTED_BY:
        raise ValueError(f"unknown acceptance kind {accepted_by!r}")
    return accepted, accepted_by


def _promote_pin(build: str, source, state: dict, accepted: dict) -> dict:
    """Copy the accepted candidate over the master `source` names and rewrite the adapter's one
    pin to it, restoring both if either write fails. The caller has checked the review target."""
    accepted_by = accepted.get("by", "native")
    candidate = paths.resolve(paths.record_base(build), state["accepted_source"])
    if sha256(candidate) != accepted["source_sha256"]:
        raise ValueError("accepted candidate bytes changed")
    adapter = entities.find(build).path
    source = source_master(source)
    if source is None or not adapter.is_file():
        raise ValueError("promotion requires a file adapter and one saved .blend source")
    old = source.expected_sha256.upper()
    text = adapter.read_text(encoding="utf-8")
    matches = list(re.finditer(r"expected_sha256\s*=\s*(['\"])([0-9a-fA-F]{64})\1", text))
    if len(matches) != 1 or matches[0].group(2).upper() != old:
        raise ValueError("adapter pin is not one exact literal; update manually after review")
    master = (entities.source_root(build) / source.path).resolve()
    if not paths.within(master, entities.source_root(build)):
        raise ValueError("the declared master is outside the build's bundle")
    if sha256(master) != old:
        raise ValueError("canonical master differs from adapter pin")
    accepted_dir = paths.accepted_dir(build)
    if digest(accepted_dir / "manifest.json") != accepted["manifest_sha256"]:
        raise ValueError("accepted packet changed")
    from . import rollback
    if old != accepted["source_sha256"] or any((master.parent / name).is_file() for name in PREVIEWS):
        # A first promotion may have a master without an earlier acceptance record.
        images = [(master.parent / name, digest(master.parent / name))
                  for name in PREVIEWS if (master.parent / name).is_file()]
        rollback.save(build, master, old, images, bound=False)
    preview_note = _accepted_preview(build, accepted_dir, accepted)
    # Shared masters can overwrite a sibling's preview name. Save the bound pair first.
    bundle = paths.bundle_dir(build)
    if bundle:
        siblings = [item for item in entities.index().values() if item.bundle == bundle]
        if len(siblings) > 1:
            for sibling in siblings:
                prior = read_state(sibling.id)
                if prior.get("accepted"):
                    name = prior["accepted"]["build"]
                    if paths.accepted_dir(name) != paths.accepted_dir(sibling.id):
                        raise ValueError("shared bundle review belongs to another build")
                    _require_rollback(name, prior, paths.accepted_dir(name))
    match = matches[0]
    new_text = text[:match.start(2)] + accepted["source_sha256"] + text[match.end(2):]
    temporary = master.with_suffix(".blend.review-tmp")
    shutil.copyfile(candidate, temporary)
    if sha256(temporary) != accepted["source_sha256"]:
        temporary.unlink()
        raise ValueError("source copy verification failed")
    adapter_tmp = adapter.with_suffix(".py.review-tmp")
    adapter_tmp.write_text(new_text, encoding="utf-8", newline="\n")
    master_backup = master.with_suffix(".blend.review-backup")
    adapter_backup = adapter.with_suffix(".py.review-backup")
    backups_ready = False
    try:
        shutil.copyfile(master, master_backup)
        shutil.copyfile(adapter, adapter_backup)
        backups_ready = True
        temporary.replace(master)
        adapter_tmp.replace(adapter)
    except BaseException:
        if backups_ready:
            master_backup.replace(master)
            adapter_backup.replace(adapter)
        raise
    finally:
        temporary.unlink(missing_ok=True)
        adapter_tmp.unlink(missing_ok=True)
        master_backup.unlink(missing_ok=True)
        adapter_backup.unlink(missing_ok=True)
    # The master now holds the accepted bytes: it is the accepted source, and the copy goes.
    state["accepted_source"] = paths.record(paths.record_base(build), master)
    state.update(upgrade_state(state))
    reset_critique_rounds(state, "promoted")
    save_state(build, state)
    # The promotion is done. Each step below is cleanup: one that fails is reported in
    # `cleanup_errors`, never raised, so a retry does not promote over the new pin.
    result = {"master": str(master), "sha256": accepted["source_sha256"], "accepted_by": accepted_by}
    errors: list[str] = []

    def step(name: str, action, default=None):
        try:
            return action()
        except Exception as exc:  # noqa: BLE001 -- reported; the promotion already happened
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
            return default

    step("remove accepted source.blend", lambda: (accepted_dir / "source.blend").unlink(missing_ok=True))
    result["preview"] = step("install previews",
                             lambda: _install_previews(accepted_dir, master.parent)) or preview_note
    stale = step("refresh deps", lambda: _refresh_deps(build, master, accepted_dir))
    if stale:
        result["deps_stale"] = stale
    removed = step("remove orphan snapshots",
                   lambda: _orphan_snapshots(build, entities.source_root(build), errors), [])
    result["removed"] = [paths.display(p) for p in removed]
    if errors:
        result["cleanup_errors"] = errors
    return result


def _refresh_deps(build: str, master: Path, accepted_dir: Path) -> str | None:
    """Record again what the promoted master reads (`library_assets.write_blend_deps`), so its
    `<stem>.deps.json` names the new bytes; None when done, else what to run.

    It runs when the master or the promoted candidate kept a record. The candidate's record is not
    copied: promotion copies bytes without remapping, so a `//` relative image read from
    `candidate/` resolves elsewhere beside the master, and only Blender says where. A refresh that
    fails leaves the old record, which `forge.inputs.blend_deps` refuses until `forge validate`."""
    from . import inputs
    candidate = None
    try:
        manifest = json.loads((accepted_dir / "manifest.json").read_text(encoding="utf-8"))
        candidate = paths.resolve(paths.record_base(build), manifest["candidate"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not (inputs.deps_path(master).is_file()
            or (candidate is not None and inputs.deps_path(candidate).is_file())):
        return None
    from . import library_assets
    try:
        library_assets.write_blend_deps([master])
    except Exception as exc:  # noqa: BLE001 -- Blender missing or failing; reported, not raised
        return (f"run `python scripts/forge.py validate {build}`: the master's dependency record "
                f"was not refreshed ({type(exc).__name__}: {exc})")
    return None


def capture_review(build: str, capture_path: Path) -> dict:
    """Ingest the operational agent's captured native terminal result."""
    if _item_build(build):
        from . import item_review
        raise item_review.refuse("a native G1-G9 capture")
    spec = entities.load(build).SPEC
    capture = json.loads(capture_path.read_text(encoding="utf-8"))
    packet = Path(capture["packet"]).resolve()
    packet.relative_to((paths.out_dir(spec.id) / "review").resolve())
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("stage") == "form":
        raise ValueError("a form packet is only for independent critique")
    request = capture.get("spawn_request", {})
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    config = _config(build)
    selected = _reviewer_selection(config)
    if prepared["manifest_sha256"] != digest(packet / "manifest.json"):
        raise ValueError("prepared review manifest changed")
    if prepared != _expected_native_request(packet, config, manifest):
        raise ValueError("prepared native request differs from canonical review packet")
    if (not isinstance(request, dict) or set(request) != set(selected)
            or any(request.get(key) != value for key, value in selected.items())
            or not isinstance(capture.get("task_name"), str) or not capture["task_name"].strip()):
        raise ValueError("fresh native launch evidence must match the prepared reviewer selection")
    result = capture.get("result", {})
    key = manifest["key"]
    if capture.get("review_key") != key or result.get("review_key") != key:
        raise ValueError("native result belongs to another packet")
    if manifest["build"] != build or manifest["target"] != target_identity(build, spec) or sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review source or target changed")
    _validate_packet_images(packet, manifest)
    _validate_packet_checks(spec, config, manifest)
    gates = result.get("gates", {})
    blockers = result.get("blockers", [])
    if set(result) != {"review_key", "verdict", "gates", "blockers"} or set(gates) != {f"G{i}" for i in range(1, 10)} or not isinstance(blockers, list):
        raise ValueError("native result requires complete G1-G9 and a list of blockers")
    for name, gate in gates.items():
        _validate_visual_gate(name, gate, packet, manifest, prepared)
    if (manifest["conditional"]["motion"] and gates["G6"]["status"] == "N/A") or (manifest["conditional"]["connections"] and gates["G4"]["status"] == "N/A"):
        raise ValueError("required connection or motion gate cannot be N/A")
    passed = all(g["status"] != "FAIL" for g in gates.values())
    if result["verdict"] != ("PASS" if passed else "FAIL") or (passed and blockers) or (not passed and not blockers):
        raise ValueError("native verdict contradicts gates or blockers")
    for blocker in blockers:
        if set(blocker) != {"gate", "evidence", "observed", "required"} or blocker["gate"] not in gates or gates[blocker["gate"]]["status"] != "FAIL" or not all(isinstance(value, str) and value.strip() for value in blocker.values()):
            raise ValueError("invalid native blocker")
    state = upgrade_state(read_state(build))
    if state.get("failures", 0) and state.get("brief_sha256") != manifest["brief_sha256"]:
        raise ValueError("design brief changed after failure")
    if state.get("failures", 0) >= 6 or state.get("last_failed") == {"source": manifest["source_sha256"], "target": manifest["target"]}:
        raise ValueError("review retry is capped or unchanged")
    destination = paths.accepted_dir(build)
    state.update(target=manifest["target"], brief_sha256=manifest["brief_sha256"])
    if passed:
        if state.get("accepted", {}).get("review_key") == key:
            raise ValueError("native result already captured")
        preview = capture_preview(build, packet)
        _install_acceptance(build, packet, state, manifest, "native-capture.json", capture,
                            preview=preview)
    else:
        failed = destination.parent / "failed" / f"{key}.json"
        failed.parent.mkdir(parents=True, exist_ok=True)
        if failed.exists():
            raise ValueError("native result already captured")
        failed.write_text(json.dumps(capture, indent=2) + "\n", encoding="utf-8")
        state["failures"] = state.get("failures", 0) + 1
        state["last_failed"] = {"source": manifest["source_sha256"], "target": manifest["target"]}
        save_state(build, state)
    return {"verdict": result["verdict"], "failures": state["failures"]}


ACCEPTED_BY = ("native", "owner")


ACCEPTED_FILES = ("manifest.json", "source.blend", "native-review-request.json", "game.png",
                  "detail.png", "context.png", "states.png", "board.png", "loop.webp", "loop.gif",
                  "clay-loop.webp", "clay-loop.gif", "clay-strip.png")
"""The packet files an acceptance keeps (forge-v3 SPEC 6.2): the manifest byte for byte, so its
digest still binds the state; the candidate until promotion; the request; and the images a family
review and the owner read. Raw frames, part close-ups and logs stay in the regenerable packet."""
REQUIRED_ACCEPTED = ("manifest.json", "source.blend")


def _require_rollback(build, state, accepted):
    from . import rollback
    # An unbound archive preserves unmatched files for inspection only.
    if rollback.previous(build, state, accepted) is not None:
        raise ValueError("unbound recovery cannot replace a verified acceptance rollback")


def _install_acceptance(build: str, packet: Path, state: dict, manifest: dict, record_name: str,
                        record: dict, extra: dict | None = None,
                        preview: dict | None = None) -> None:
    """Copy an accepted packet's `ACCEPTED_FILES` into the build's accepted dir with the record that
    accepted it and the packet's capture (`preview`: `ingame.json` and its previews), and bind the
    build's review state to it. Both routes write the same binding; an owner acceptance adds `by`
    and `at` (`extra`)."""
    destination = paths.accepted_dir(build)
    temporary = destination.with_name("accepted.next")
    backup = destination.with_name("accepted.old")
    if temporary.exists() or backup.exists():
        raise ValueError("interrupted acceptance files need recovery before capture")
    missing = [name for name in REQUIRED_ACCEPTED if not (packet / name).is_file()]
    if missing:
        raise ValueError(f"the accepted packet has no {', '.join(missing)}")
    _require_rollback(build, state, destination)
    temporary.mkdir(parents=True)
    try:
        for name in ACCEPTED_FILES:
            if (packet / name).is_file():
                shutil.copyfile(packet / name, temporary / name)
        if preview is not None:
            folder = Path(preview["folder"])
            for name in (INGAME, *preview["files"]):
                shutil.copyfile(folder / name, temporary / name)
            copied = json.loads((temporary / INGAME).read_text(encoding="utf8"))
            if ({**copied, "folder": str(folder)} != preview or
                    any(digest(temporary / name) != value for name, value in preview["files"].items()) or
                    digest(temporary / "manifest.json") != preview["manifest_digest"]):
                raise ValueError("capture changed during acceptance")
        (temporary / record_name).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    state["failures"] = 0
    state.pop("last_failed", None)
    state.update(upgrade_state(state))
    reset_critique_rounds(state, "full")
    state["accepted"] = {"build": build, "target": manifest["target"], "review_key": manifest["key"], "source_sha256": manifest["source_sha256"], "manifest_sha256": digest(temporary / "manifest.json"), **(extra or {})}
    state["accepted_source"] = paths.record(paths.record_base(build), destination / "source.blend")
    backed_up = promoted = False
    try:
        if destination.exists():
            destination.rename(backup)
            backed_up = True
        temporary.rename(destination)
        promoted = True
        save_state(build, state)
    except BaseException:
        if promoted:
            shutil.rmtree(destination)
        if backed_up:
            backup.rename(destination)
        raise
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    if backup.exists():
        shutil.rmtree(backup)


def accept_owner(build: str, packet: Path | None = None, when: str | None = None) -> dict:
    """Record the owner's acceptance of a prepared review packet, the latest by default.

    The owner looks at the packet's board and accepts the candidate. This binds the same state a
    native capture does, with `by: owner` and a timestamp, and records no G1-G9 verdict
    (review-gate.md). It refuses a packet whose candidate bytes or review target changed
    after it was prepared. The packet's preview is captured first when it has none
    (`capture_preview`)."""
    if _item_build(build):
        from . import item_review
        return item_review.accept_owner(build, packet, when)
    spec = entities.load(build).SPEC
    config = _config(build)
    review_root = (paths.out_dir(spec.id) / "review").resolve()
    packet = Path(packet).resolve() if packet else _latest_packet(review_root, build)
    if not paths.within(packet, review_root):
        raise ValueError(f"review packet must be inside {review_root}")
    if not (packet / "manifest.json").is_file() or not (packet / "native-review-request.json").is_file():
        raise ValueError(f"no prepared review packet at {packet}")
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    if manifest.get("build") != build:
        raise ValueError("review packet belongs to another build")
    if manifest.get("stage") == "form":
        raise ValueError("a form packet is only for independent critique")
    if manifest.get("target") != target_identity(build, spec):
        raise ValueError("review target changed since the packet was prepared; run forge review again")
    if prepared.get("manifest_sha256") != digest(packet / "manifest.json"):
        raise ValueError("prepared review manifest changed")
    if prepared != _expected_native_request(packet, config, manifest):
        raise ValueError("prepared native request differs from canonical review packet")
    if sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review packet source changed")
    if not manifest.get("candidate"):
        raise ValueError("review packet does not name its candidate; run forge review again")
    candidate = paths.resolve(paths.record_base(build), manifest["candidate"])
    if not candidate.is_file() or sha256(candidate) != manifest["source_sha256"]:
        raise ValueError("candidate bytes changed since the packet was prepared; run forge review again")
    _validate_packet_images(packet, manifest)
    _validate_packet_checks(spec, config, manifest)
    state = upgrade_state(read_state(build))
    if state.get("accepted", {}).get("review_key") == manifest["key"]:
        raise ValueError("review packet already accepted")
    preview = capture_preview(build, packet)
    when = when or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    record = {"by": "owner", "at": when, "packet": str(packet), "review_key": manifest["key"]}
    state.update(target=manifest["target"], brief_sha256=manifest["brief_sha256"])
    _install_acceptance(build, packet, state, manifest, "owner-acceptance.json", record,
                        {"by": "owner", "at": when}, preview=preview)
    return {"accepted_by": "owner", "at": when, "review_key": manifest["key"],
            "source_sha256": manifest["source_sha256"],
            "accepted": paths.display(paths.accepted_dir(build)),
            "preview": {"mode": preview["mode"], "files": sorted(preview["files"])}}


def status(build: str, consumer: Path | None = None) -> dict:
    """Where a build lives, whether its masters match their pins, its accepted review and
    whether its handoff is current.

    `target_current` is false after any change to the build's review inputs or to the
    pipeline files its target hashes, so it is a freshness signal, not a validity one.
    `handoff` compares the build receipt with the declared sources, the receipt-listed output
    bytes and, given `consumer`, the sheets copied into that folder (`forge.workflow.handoff`).
    """
    from .workflow import handoff
    if _item_build(build):
        from . import item_review
        return item_review.status(build)
    found = entities.find(build)
    spec = entities.load(build).SPEC
    root = entities.source_root(build)
    sources = []
    for item in blend_sources(spec.source):
        master = (root / item.path).resolve()
        actual = sha256(master) if master.is_file() else None
        pin = item.expected_sha256.upper()
        sources.append({"path": item.path, "pin": pin, "master_sha256": actual,
                        "pin_matches": actual == pin})
    state = read_state(build)
    review_row = None
    accepted_source = None
    if state:
        accepted = state.get("accepted") or {}
        manifest = paths.accepted_dir(build) / "manifest.json"
        try:
            current = target_identity(build, spec) == accepted.get("target")
        except (OSError, ValueError) as exc:
            current = f"unavailable: {exc}"
        review_row = {
            "state": paths.display(paths.review_state(build)),
            "accepted": bool(accepted),
            "accepted_by": accepted.get("by", "native") if accepted else None,
            "accepted_source": state.get("accepted_source"),
            "source_matches_master": bool(accepted) and (accepted.get("source_sha256") or "").upper()
            in {row["master_sha256"] for row in sources},
            "manifest_intact": bool(accepted) and manifest.is_file()
            and digest(manifest) == accepted.get("manifest_sha256"),
            "target_current": current,
        }
        accepted_source = accepted.get("source_sha256")
    return {"build": found.id, "module": found.module, "spec_id": spec.id,
            "project": found.project, "location": paths.display(found.path),
            "bundle": paths.display(found.bundle) if found.bundle else None,
            "sources": sources, "review": review_row,
            "preview": preview_status(build),
            "critiques": _critique_status(build, spec),
            "handoff": handoff(build, spec, paths.out_dir(), accepted_source, consumer)}


# ------------------------------------------------------------------- approval preview

INGAME = "ingame.json"
PREVIEWS = ("preview-day.webp", "preview-night.webp",
            "preview-day.gif", "preview-night.gif", "preview-day.png", "preview-night.png")
CAPTURE_MODES = ("blender", "consumer", "preview-mod")
"""The modes a saved capture may name. New ones are `blender`. The other two come from reviews
accepted while Forge still filmed candidates in the game."""
PREVIEW_SIDE = 384
"""The longest side of a preview in pixels."""
PREVIEW_QUALITY = 85
BLENDER_NOTE = "mode blender: made from the packet's own Blender pictures, not filmed in the game"
INSTALLED_CAPTURE = "forge ingame loop run --live --project <id> --entity <name>"


def capture_folder(spec_id: str, review_key: str) -> Path:
    """Where the capture of the packet keyed `review_key` lives: outside the packet."""
    return paths.out_dir(spec_id) / "ingame" / review_key[:20]


def _spec(build: str):
    module = entities.load(build)
    return module.ITEM if _item_build(build) else module.SPEC


@contextmanager
def _capture_lock(asset, kind):
    """One writer per asset and stage. Capture may take payload, never the reverse."""
    from .session import _lock
    path = paths.out_dir(asset) / f".{kind}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    notice = 0
    with path.open("a+b") as fh:
        while True:
            try:
                _lock(fh)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= notice:
                    print(f"[forge] waiting for {asset} {kind}", file=sys.stderr, flush=True)
                    notice = time.monotonic() + 45
                time.sleep(.25)
        try:
            yield
        finally:
            _lock(fh, release=True)


def _archive(folder):
    if folder.exists():
        history = folder.parent.parent / "capture-history"
        history.mkdir(exist_ok=True)
        folder.rename(history / f"{folder.name}-{uuid.uuid4().hex[:12]}")


def _seal(record):
    content = {k: v for k, v in record.items() if k != "receipt_sha256"}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def captured(spec_id: str, manifest: dict) -> dict | None:
    """The Blender preview whose `ingame.json` names this packet's review key and candidate digest
    and whose files still hold the bytes it records, with its `folder`; None when there is none.
    An older game capture of the packet does not count."""
    key = manifest.get("key")
    if not key:
        return None
    folder = capture_folder(spec_id, key)
    try:
        record = json.loads((folder / INGAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    files = record.get("files")
    if (record.get("schema") != 2 or record.get("receipt_sha256") != _seal(record)
            or record.get("mode") != "blender" or not record.get("input_sha256")
            or record.get("review_key") != key or record.get("candidate_digest") != manifest.get("source_sha256")
            or not isinstance(files, dict) or not any(name.startswith("preview-day.") for name in files)
            or any(name not in PREVIEWS or not (folder / name).is_file()
                   or digest(folder / name) != sha for name, sha in files.items())):
        return None
    return {**record, "folder": str(folder)}


def _capture_packet(build: str, spec, packet: Path | None) -> tuple[Path, dict]:
    """The packet to capture, the latest prepared full packet by default, or the accepted one,
    and its manifest, after the checks that bind a capture to it."""
    review_root = (paths.out_dir(spec.id) / "review").resolve()
    accepted = paths.accepted_dir(build).resolve()
    packet = Path(packet).resolve() if packet else _latest_packet(review_root, build)
    if not (paths.within(packet, review_root) or packet == accepted):
        raise ValueError(f"a captured packet must be inside {review_root} or the accepted review")
    try:
        manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"no review packet manifest at {packet}") from exc
    if manifest.get("build") != build:
        raise ValueError("review packet belongs to another build")
    if manifest.get("stage", "full") == "form":
        raise ValueError("a form packet has no preview; capture a full review packet")
    if not manifest.get("key") or not manifest.get("source_sha256"):
        raise ValueError("the review packet names no review key or candidate")
    source = packet / "source.blend"
    if not source.is_file() or sha256(source) != manifest["source_sha256"]:
        raise ValueError("review packet source changed")
    return packet, manifest


def _picture(packet: Path, manifest: dict) -> tuple[Path, str]:
    """The packet picture the preview is made from and its digest: the working loop, else the
    game-size render or an item's board. It must still be the picture the manifest lists."""
    listed = manifest.get("content_sha256", {})
    source = next((packet / name for name in ("loop.webp", "loop.gif", "game.png", "board.png", "detail.png")
                   if name in listed), None)
    if source is None:
        raise ValueError(f"the packet {packet} lists no loop, game.png, board.png or detail.png to preview")
    found = digest(source) if source.is_file() else None
    if listed[source.name] != found:
        raise ValueError(f"{source.name} changed since the packet was prepared; run forge review again")
    return source, found


def _blender_preview(source: Path, target: Path) -> Path:
    """`source` at `PREVIEW_SIDE` as `preview-day` in `target`: every frame of a loop at its own
    delay, or a still. The full-size loop stays in the packet and the accepted review."""
    from PIL import Image, ImageSequence

    from .loop_gif import encode

    def fit(image, mode):
        image = image.convert(mode)
        image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.Resampling.LANCZOS)
        return image

    with Image.open(source) as image:
        if getattr(image, "n_frames", 1) == 1:
            path = target / "preview-day.png"
            fit(image, "RGBA").save(path, optimize=True)
            return path
        frames, delays = [], []
        for frame in ImageSequence.Iterator(image):
            frame.load()  # a WebP frame's delay is known once it is decoded
            delays.append(frame.info["duration"])
            frames.append(fit(frame, "RGB"))
    path = target / f"preview-day{source.suffix}"
    if path.suffix == ".gif":
        encode(frames, path, delays)
    else:
        frames[0].save(path, save_all=True, append_images=frames[1:], duration=delays, loop=0,
                       quality=PREVIEW_QUALITY)
    return path


def capture_preview(build: str, packet: Path | None = None, *, force: bool = False) -> dict:
    """Make the approval preview of a prepared review packet, the latest full packet by default,
    in `capture_folder` (module docstring) and return its `ingame.json` record with its `folder`.
    A preview already matching the packet is kept unless `force`. The new one is written beside
    the folder and swapped in whole, so a failure leaves the last one in place. What it replaces
    moves to `capture-history`."""
    spec = _spec(build)
    with _capture_lock(spec.id, "capture"):
        return _capture(build, spec, packet, force)


def _capture(build, spec, packet, force):
    packet, manifest = _capture_packet(build, spec, packet)
    folder = capture_folder(spec.id, manifest["key"])
    staged = folder.with_name(folder.name + ".next")
    previous = folder.with_name(folder.name + ".prev")
    if previous.exists() and not folder.exists():
        previous.rename(folder)  # a swap stopped between its renames: the last capture is back
    source, identity = _picture(packet, manifest)
    manifest_digest = digest(packet / "manifest.json")
    found = None if force else captured(spec.id, manifest)
    if found and (found["manifest_digest"], found["input_sha256"]) == (manifest_digest, identity):
        return found
    for stale in (staged, previous):
        _archive(stale)
    staged.mkdir(parents=True)
    try:
        made = _blender_preview(source, staged)
        record = {"schema": 2, "build": build, "review_key": manifest["key"],
                  "input_sha256": identity, "manifest_digest": manifest_digest,
                  "candidate_digest": manifest["source_sha256"], "mode": "blender",
                  "files": {made.name: digest(made)},
                  "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                  "notes": [BLENDER_NOTE, f"from {source.name}"]}
        record["receipt_sha256"] = _seal(record)
        (staged / INGAME).write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                                     encoding="utf-8", newline="\n")
        # The last capture moves aside before the new one moves in, and comes back if that fails.
        aside = folder.exists()
        if aside:
            folder.rename(previous)
        try:
            staged.rename(folder)
        except BaseException:
            if aside:
                previous.rename(folder)
            raise
    finally:
        if staged.exists():
            shutil.rmtree(staged, ignore_errors=True)
    _archive(previous)
    return {**record, "folder": str(folder)}


def _accepted_preview(build: str, accepted_dir: Path, accepted: dict) -> dict | None:
    """Before promotion, capture the accepted packet's preview into `accepted_dir` when an older
    acceptance holds none. Promotion never waits on it: a capture that fails is reported."""
    try:
        manifest = json.loads((accepted_dir / "manifest.json").read_text(encoding="utf-8"))
        spec = _spec(build)
        if manifest.get("key") != accepted.get("review_key"):
            raise ValueError("the accepted manifest names another review key")
        record_path = accepted_dir / INGAME
        if record_path.is_file():
            record = json.loads(record_path.read_text(encoding="utf-8"))
            if (record.get("review_key") == manifest["key"]
                    and record.get("candidate_digest") == manifest.get("source_sha256")):
                return None
        made = capture_preview(build, accepted_dir)
        for name in (INGAME, *made["files"]):
            shutil.copyfile(Path(made["folder"]) / name, accepted_dir / name)
        return None
    except Exception as exc:  # noqa: BLE001 -- a preview never blocks promotion
        return {"error": f"no preview captured: {type(exc).__name__}: {exc}"}


def _install_previews(accepted_dir: Path, beside: Path) -> dict | None:
    """Move the accepted capture's previews beside the master, replacing each atomically, and
    remove any older preview the capture does not have. None without a capture."""
    try:
        record = json.loads((accepted_dir / INGAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    names = [name for name in record.get("files", {}) if name in PREVIEWS]
    moved = [name for name in names if (accepted_dir / name).is_file()]
    for name in moved:
        os.replace(accepted_dir / name, beside / name)
    if moved:
        for stale in PREVIEWS:
            if stale not in names:
                (beside / stale).unlink(missing_ok=True)
    return {"mode": record.get("mode"), "files": [paths.display(beside / name) for name in names],
            "moved": moved}


_SNAPSHOT = re.compile(r"^\..+\.review-[0-9a-fA-F]{16}-(?P<pid>\d+)\.blend$")


def _alive(pid: int) -> bool:
    """Whether process `pid` still runs. On Windows `os.kill(pid, 0)` would end it, so the process
    is opened for its exit code instead."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists
        try:
            code = wintypes.DWORD()
            return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _remove(path: Path, removed: list[Path], errors: list[str] | None) -> None:
    """Remove `path` into `removed`; a file that will not go (open on Windows) goes in `errors`."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        if errors is None:
            raise
        errors.append(f"remove {paths.display(path)}: {type(exc).__name__}: {exc}")
        return
    removed.append(path)


def _orphan_snapshots(build: str, root: Path, errors: list[str] | None = None) -> list[Path]:
    """Remove the review snapshots (`review_packet._snapshot`) under `root` whose process has
    ended, which a review that was stopped left behind; return them. A running review's stays."""
    removed: list[Path] = []
    for path in root.rglob(".*.review-*.blend"):
        found = _SNAPSHOT.match(path.name)
        if not found or int(found["pid"]) == os.getpid() or _alive(int(found["pid"])):
            continue
        from . import rollback
        # A stopped review may have left the only copy of these bytes.
        rollback.save(build, path, sha256(path), [], bound=False)
        _remove(path, removed, errors)
    return removed


def preview_status(build: str) -> dict:
    """The build's approval preview: its capture mode and review key, where each preview is
    (`bundle` beside the master, still `accepted`, or `missing`), and `current`, true when the
    capture's candidate digest is the master's pin and every preview is beside the master with
    the bytes the capture recorded."""
    try:
        accepted_dir = paths.accepted_dir(build)
        record = json.loads((accepted_dir / INGAME).read_text(encoding="utf-8"))
    except (OSError, ValueError, paths.NoBundle):
        return {"current": False, "reason": "no accepted capture; run forge capture <build> "
                                            "before accepting"}
    pinned = source_master(_spec(build).source)
    master = (entities.source_root(build) / pinned.path).resolve() if pinned else None
    where = {}
    for name, sha in record.get("files", {}).items():
        if master is not None and (master.parent / name).is_file() and digest(master.parent / name) == sha:
            where[name] = "bundle"
        elif (accepted_dir / name).is_file() and digest(accepted_dir / name) == sha:
            where[name] = "accepted"
        else:
            where[name] = "missing"
    current = (pinned is not None and bool(where)
               and (record.get("candidate_digest") or "").upper() == pinned.expected_sha256.upper()
               and all(place == "bundle" for place in where.values()))
    return {"current": current, "mode": record.get("mode"), "review_key": record.get("review_key"),
            "candidate_digest": record.get("candidate_digest"), "files": where}


def preview_current(build: str) -> bool:
    """Whether the build's preview shows its pinned master (`preview_status`)."""
    return preview_status(build)["current"]


def capture_arguments(parser) -> None:
    """The `forge capture` arguments, on an argparse parser."""
    parser.add_argument("build")
    parser.add_argument("--packet", help="a prepared review packet; default the latest full one")
    parser.add_argument("--mode", choices=CAPTURE_MODES,
                        help="only blender, the default; the other two are retired")
    parser.add_argument("--recipe", help="retired; choose the installed building's recipe with "
                                         "forge ingame loop run --live")
    parser.add_argument("--force", action="store_true", help="capture again over a matching capture")


def cmd_capture(args) -> int:
    """`forge capture <build>`: make the packet's approval preview and print its record. The retired
    game options still parse, as the published commands promise, and say what replaced them."""
    if args.mode not in (None, "blender") or args.recipe:
        raise ValueError("forge capture no longer starts the game. It uses the packet's Blender "
                         f"pictures. Once the building is installed, run {INSTALLED_CAPTURE}")
    record = capture_preview(args.build, Path(args.packet) if args.packet else None, force=args.force)
    print(json.dumps(record, indent=2))
    return 0

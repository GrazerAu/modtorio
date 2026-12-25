"""Accept a prepared review packet, capture its approval preview and promote it.

`forge.review_flow` re-exports this module.

The preview (forge-v3 SPEC 6.1, `D6: A`) is bound to one review packet. `capture_preview` writes
`out/<id>/ingame/<review key[:20]>/` outside the packet, so its manifest stays hash-stable:
`preview-day.gif`, `preview-night.gif` when the build has a glow pass or its prototype draws light
(`preview-day.png` and `preview-night.png` for a still), and `ingame.json`, which records the
review key, the manifest and candidate digests, each sheet's digest, the capture mode, the
runtime commit and the engine version, and each preview's digest. Its modes:

- `consumer`: the candidate's sheets (`scripts/ingame/candidate_payload.py`) over the consumer
  runtime that already defines the entity, captured by `loop_shot.py`, or for an entity that is
  not a crafter by `batch_shot.py --loop-ticks`.
- `preview-mod`: a building with no consumer prototype yet, wired from the candidate's pack into a
  generated mod (`mod_load.py --loop`).
- `blender`: the packet's own game-size render, labelled so, for an item, ore patch or flora, a
  bundle outside a registered workspace project, or the standalone plugin, which has no in-game
  tools.

`forge review` stays fast and Blender-only. `accept_owner` and a passing `capture_review` require
a capture matching the packet and capture one when there is none (`ensure_preview`).
`_install_acceptance` copies only `ACCEPTED_FILES`, the acceptance record and the capture into
`review/accepted/`, and `_promote_pin` moves the previews beside the master, removes the accepted
`source.blend`, the orphaned `.review-*.blend` snapshots and, in a bundle that holds one build, the
candidates older than the promoted one, and records again what the master reads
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
from types import SimpleNamespace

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
    preview_note = _accepted_preview(build, accepted_dir, accepted)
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
                   lambda: _orphan_snapshots(entities.source_root(build), errors), [])
    removed += step("remove older candidates",
                    lambda: _older_candidates(build, accepted_dir, master.parent, errors), [])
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
        preview = ensure_preview(build, packet, manifest, spec.id)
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
                  "detail.png", "context.png")
"""The packet files an acceptance keeps (forge-v3 SPEC 6.2): the manifest byte for byte, so its
digest still binds the state; the candidate until promotion; the request; and the images a family
review and the owner read. Raw frames, part close-ups and logs stay in the regenerable packet."""
REQUIRED_ACCEPTED = ("manifest.json", "source.blend")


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
    (`ensure_preview`)."""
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
    preview = ensure_preview(build, packet, manifest, spec.id)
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


EXPERT_EVIDENCE = ("finish-swim.json", "finish-wear.json", "finish-both.json")


def accept_expert(build: str, when: str | None = None) -> dict:
    """Record the owner's acceptance of the parts the last `finish-certified` run refused, where
    the expert evidence in the build's output folder clears every reason (BRIEF C6).

    The evidence each decision rests on is copied into the bundle's `finish-evidence/` by its
    sha256, and the decisions merge into the bundle's `finish-acceptance.json`
    (`forge.finish.decide`). A part the evidence does not clear in full is reported with the
    reasons left and not recorded."""
    from . import finish as ff
    if _item_build(build):
        from . import item_review
        raise item_review.refuse("forge review --accept-expert")
    spec = entities.load(build).SPEC
    out, bundle = paths.out_dir(spec.id), paths.bundle_dir(build)
    if bundle is None:
        raise ValueError(f"{build} has no bundle to record a decision in")
    certified_path = out / "finish-certified.json"
    if not certified_path.is_file():
        raise FileNotFoundError(f"run the finish-certified gate first: no {certified_path}")
    certified = json.loads(certified_path.read_text(encoding="utf-8"))
    evidence, shas, raw = {}, {}, {}
    for name in EXPERT_EVIDENCE:
        path = out / name
        if path.is_file():
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            key = f"{sha[:16]}-{name}"
            evidence[key], shas[key], raw[key] = json.loads(data), sha, data
    if not evidence:
        raise FileNotFoundError(f"run forge verify {build} --profile expert first: no "
                                f"{' or '.join(EXPERT_EVIDENCE)} in {out}")
    when = when or datetime.date.today().isoformat()
    decisions, left = ff.decide(certified, evidence, shas, when)
    record_path = bundle / ff.ACCEPTANCE
    record = (json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file()
              else {"decisions": {}})
    record["decisions"].update(decisions)
    store = bundle / ff.EVIDENCE_DIR
    for key in {f for d in decisions.values() for f in d["evidence"]}:
        store.mkdir(parents=True, exist_ok=True)
        (store / key).write_bytes(raw[key])
    if decisions:
        record_path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n",
                               encoding="utf-8")
    return {"accepted": sorted(decisions), "not_cleared": left, "record": str(record_path)}


# ------------------------------------------------------------------- approval preview

INGAME = "ingame.json"
PREVIEWS = ("preview-day.gif", "preview-night.gif", "preview-day.png", "preview-night.png")
CAPTURE_MODES = ("consumer", "preview-mod", "blender")
PREVIEW_SIDE = 384
"""The longest side of a preview in pixels, as `loop_shot.PREVIEW_SIDE`."""
LOOP_TICKS = 120
"""The ticks a non-crafter's loop is shot for (`batch_shot.py --loop-ticks`)."""
BLENDER_NOTE = ("mode blender: the packet's own render, not an in-game capture; no in-game "
                "capturer covers this build here (D6: A)")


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


def _runtime_inputs(build, mode, recipe):
    tools = _ingame_tools()
    project = _registered_project(build)
    if not tools or (not project and mode == "consumer"):
        raise ValueError(f"mode {mode} needs the workspace's in-game tools and project")
    return tools.game.inputs(project, mode, recipe)


def _inputs(build, packet, mode, recipe):
    if _item_build(build):
        from .item_review import target_identity
    else:
        from .review_gate import target_identity
    if mode == "blender":
        runtime = [(name, digest(packet / name)) for name in ("board.png", "game.png", "detail.png")
                   if (packet / name).is_file()]
    else:
        runtime = _runtime_inputs(build, mode, recipe)
    identity = [mode, recipe, runtime, target_identity(build, _spec(build)), digest(packet / "manifest.json")]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _seal(record):
    content = {k: v for k, v in record.items() if k != "receipt_sha256"}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def captured(spec_id: str, manifest: dict) -> dict | None:
    """The capture whose `ingame.json` names this packet's review key and candidate digest and
    whose previews still hold the bytes it records, with its `folder`; None when there is none."""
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
            or record.get("mode") not in CAPTURE_MODES or not record.get("input_sha256")
            or record.get("review_key") != key or record.get("candidate_digest") != manifest.get("source_sha256")
            or not isinstance(files, dict) or not any(name.startswith("preview-day.") for name in files)
            or any(name not in PREVIEWS or not (folder / name).is_file()
                   or digest(folder / name) != sha for name, sha in files.items())):
        return None
    if record["mode"] != "blender":
        proof = record.get("proof")
        if (not isinstance(proof, dict) or not proof.get("staged_sha256") or not proof.get("frame_digests")
                or not record.get("sheet_digests") or not isinstance(record.get("night_required"), bool)
                or (record["night_required"] and not any(n.startswith("preview-night.") for n in files))):
            return None
    return {**record, "folder": str(folder)}


def ensure_preview(build: str, packet: Path, manifest: dict, spec_id: str) -> dict:
    """The packet's capture (`captured`), capturing it first in the mode the build takes
    (`capture_preview`) when there is none."""
    with _capture_lock(spec_id, "capture"):
        found = captured(spec_id, manifest)
        if found and found["manifest_digest"] == digest(packet / "manifest.json"):
            if found.get("input_sha256") == _inputs(build, packet, found["mode"], found.get("recipe")):
                return found
            raise ValueError("preview inputs changed, capture and review the preview again")
    return capture_preview(build, packet)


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


def _ingame_tools():
    """The workspace's in-game tools (`scripts/ingame`), or None where they do not ship, as in the
    standalone plugin, or outside the Factorio workspace whose resolver selects the game."""
    folder = ROOT / "scripts" / "ingame"
    if paths.workspace_root() is None or not (folder / "loop_shot.py").is_file():
        return None
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
    import batch_shot
    import candidate_payload
    import loop_shot
    import mod_load
    import runtime_game
    return SimpleNamespace(batch=batch_shot, payload=candidate_payload, loop=loop_shot,
                           mod=mod_load, game=runtime_game)


def _registered_project(build: str) -> str | None:
    """The registered workspace project whose content folder holds `build`'s bundle; None for a
    bundle elsewhere or a project the workspace does not register."""
    try:
        bundle, content = paths.bundle_dir(build), paths.content_root()
    except (paths.NoBundle, LookupError, ValueError):
        return None
    workspace = paths.workspace_root()
    if (bundle is None or content is None or workspace is None
            or bundle.parent.parent.resolve() != Path(content).resolve()):
        return None
    try:
        rows = json.loads((workspace / "WORKSPACE.json").read_text(encoding="utf-8"))["projects"]
        ids = {row["id"] for row in rows}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return bundle.parent.name if bundle.parent.name in ids else None


def _runtime_defines(tools, project: str, entity: str) -> bool:
    """Whether the project's runtime prototypes name `entity`, so the consumer mode can show the
    candidate's sheets over it."""
    runtime, _ = tools.game.resolve(project)
    named = re.compile(r"\bname\s*=\s*[\"']" + re.escape(entity) + r"[\"']")
    files = [*runtime.glob("data*.lua"), *(runtime / "prototypes").rglob("*.lua")]
    return any(named.search(path.read_text(encoding="utf-8", errors="replace")) for path in files)


def capture_mode(build: str) -> str:
    """The mode `capture_preview` takes by default: `blender` for an item, a build outside a
    registered workspace project or where the in-game tools do not ship; else `consumer` when the
    project's runtime defines the entity and `preview-mod` when it does not yet."""
    if _item_build(build):
        return "blender"
    tools, project = _ingame_tools(), _registered_project(build)
    if tools is None or project is None:
        return "blender"
    return ("consumer" if _runtime_defines(tools, project, entities.load(build).SPEC.entity_id)
            else "preview-mod")


def _lit(spec) -> bool:
    """Whether the build draws light, so it takes a night preview: a glow pass or a glow light."""
    return (any("glow" in name for name in getattr(spec, "passes", ()))
            or getattr(spec, "glow_light", None) is not None)


def _blender_preview(packet: Path, target: Path) -> dict:
    """`preview-day.png` from the packet's own game-size render, or an item's board."""
    from PIL import Image

    source = next((packet / name for name in ("game.png", "board.png", "detail.png")
                   if (packet / name).is_file()), None)
    if source is None:
        raise ValueError(f"the packet {packet} holds no game.png, board.png or detail.png to preview")
    with Image.open(source) as image:
        image = image.convert("RGBA")
        image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE), Image.Resampling.LANCZOS)
        image.save(target / "preview-day.png", optimize=True)
    return {"notes": [BLENDER_NOTE, f"from {source.name}"]}


def _ingame_preview(build: str, spec, packet: Path, target: Path, work: Path, mode: str,
                    recipe: str | None) -> dict:
    """The candidate's sheets in game, by day and, when lit, by night, as previews in `target`."""
    tools, project = _ingame_tools(), _registered_project(build)
    if tools is None:
        raise ValueError(f"mode {mode} needs the workspace's in-game tools (scripts/ingame); "
                         "capture with --mode blender")
    try:
        payload = tools.payload.make(build, packet=packet, out=work / "payload")
        night = _lit(spec)
        if mode == "preview-mod":
            made = tools.mod.loop_capture(Path(payload["pack"]), work / "mod-load", spec.entity_id,
                                          project)
            run, setup = Path(made["loop"]), made["setup"]
            night = night or bool(setup.get("prototype", {}).get("lit"))
            tools.loop.preview(run, target, night=night)
        else:
            if project is None:
                raise ValueError("mode consumer needs the build's registered workspace project")
            args = SimpleNamespace(project=project, entity=spec.entity_id,
                                   recipe=[recipe] if recipe else [], temperature=None, ticks=None,
                                   frame=None, wire=False, pipes=None, committed=False,
                                   revision=None, payload=str(work / "payload"),
                                   engine_project=None, out=str(work / "loop"))
            try:
                run = tools.loop.run(args)
            except tools.loop.NotCrafter:
                if recipe:
                    raise ValueError("a non-crafter cannot verify the requested recipe")
                daytimes = "0,0.5" if night else "0"
                argv = [spec.entity_id, "--project", project, "--out", str(work / "batch"),
                        "--payload", str(work / "payload"), "--states", "working",
                        "--daytimes", daytimes, "--zoom", "2",
                        "--loop-ticks", str(LOOP_TICKS), "--preview", str(target)]
                tools.batch.run(tools.batch.parse(argv))
                setup = json.loads((work / "batch" / "manifest.json").read_text(encoding="utf-8"))
            else:
                setup = json.loads((run / "setup.json").read_text(encoding="utf-8"))
                night = night or bool(setup.get("prototype", {}).get("lit"))
                tools.loop.preview(run, target, night=night)
    except SystemExit as exc:  # the in-game tools stop with SystemExit; a capture is an error
        raise RuntimeError(f"in-game capture ({mode}) failed: {exc}") from exc
    return {"sheets": {row["path"]: row["sha256"] for row in payload["files"]},
            "capture_proof": setup["capture_proof"], "night": night,
            "runtime_commit": setup.get("revision"), "engine_version": setup.get("engine_version")}


def capture_preview(build: str, packet: Path | None = None, *, mode: str | None = None,
                    recipe: str | None = None, force: bool = False) -> dict:
    """Capture the approval preview of a prepared review packet, the latest full packet by
    default, into `capture_folder` (module docstring) and return its `ingame.json` record with its
    `folder`. A capture already matching the packet is kept unless `force` or another `mode` is
    asked for. `mode` defaults to `capture_mode`; `recipe` is the recipe a consumer crafter runs,
    by default the first it can craft. The capture is written beside the folder and swapped in
    whole, so a failed capture leaves the last one; its in-game work folder stays beside it for
    diagnosis and is removed after a capture succeeds."""
    spec = _spec(build)
    with _capture_lock(spec.id, "capture"):
        return _capture(build, spec, packet, mode, recipe, force)


def _capture(build, spec, packet, mode, recipe, force):
    packet, manifest = _capture_packet(build, spec, packet)
    folder = capture_folder(spec.id, manifest["key"])
    mode = mode or capture_mode(build)
    if mode not in CAPTURE_MODES:
        raise ValueError(f"capture mode must be one of {list(CAPTURE_MODES)}")
    if mode != "blender" and _item_build(build):
        raise ValueError("an item has no in-game capturer yet; it captures in mode blender (D6: A)")
    staged = folder.with_name(folder.name + ".next")
    work = folder.with_name(folder.name + ".work")
    previous = folder.with_name(folder.name + ".prev")
    if previous.exists() and not folder.exists():
        previous.rename(folder)  # a swap stopped between its renames: the last capture is back
    if recipe and mode != "consumer":
        raise ValueError("only a consumer capture can select a recipe")
    identity = _inputs(build, packet, mode, recipe)
    found = None if force else captured(spec.id, manifest)
    if (found and found["manifest_digest"] == digest(packet / "manifest.json") and found["input_sha256"] == identity
            and (found["mode"], found.get("recipe")) == (mode, recipe)):
        return found
    for stale in (staged, work, previous):
        _archive(stale)
    staged.mkdir(parents=True)
    try:
        made = (_blender_preview(packet, staged) if mode == "blender"
                else _ingame_preview(build, spec, packet, staged, work, mode, recipe))
        files = {name: digest(staged / name) for name in PREVIEWS if (staged / name).is_file()}
        if not any(name.startswith("preview-day.") for name in files):
            raise RuntimeError(f"the {mode} capture wrote no preview-day")
        if made.get("night") and not any(name.startswith("preview-night.") for name in files):
            raise RuntimeError("missing night preview")
        proof = made.get("capture_proof") or {}
        if mode != "blender" and not (proof.get("frame_digests") and proof.get("staged_sha256") and made.get("sheets")):
            raise RuntimeError("missing verified capture evidence")
        if _inputs(build, packet, mode, recipe) != identity or sha256(packet / "source.blend") != manifest["source_sha256"]:
            raise ValueError("capture inputs changed during capture")
        record = {"schema": 2, "build": build, "review_key": manifest["key"],
                  "input_sha256": identity, "recipe": recipe, "proof": made.get("capture_proof"),
                  "manifest_digest": digest(packet / "manifest.json"),
                  "candidate_digest": manifest["source_sha256"],
                  "sheet_digests": made.get("sheets", {}), "mode": mode,
                  "runtime_commit": made.get("runtime_commit"),
                  "engine_version": made.get("engine_version"), "files": files,
                  "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                  "notes": made.get("notes", [])}
        record["night_required"] = bool(made.get("night"))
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
    except BaseException:
        if staged.exists():
            # A failed swap may itself be a rename failure. Keep diagnostic work.
            shutil.rmtree(staged, ignore_errors=True)
        raise
    _archive(previous)
    shutil.rmtree(work, ignore_errors=True)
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


def _orphan_snapshots(root: Path, errors: list[str] | None = None) -> list[Path]:
    """Remove the review snapshots (`review_packet._snapshot`) under `root` whose process has
    ended, which a review that was stopped left behind; return them. A running review's stays."""
    removed: list[Path] = []
    for path in root.rglob(".*.review-*.blend"):
        found = _SNAPSHOT.match(path.name)
        if not found or int(found["pid"]) == os.getpid() or _alive(int(found["pid"])):
            continue
        _remove(path, removed, errors)
    return removed


def _older_candidates(build: str, accepted_dir: Path, beside: Path,
                      errors: list[str] | None = None) -> list[Path]:
    """Remove the `.blend` and `.blend1` files directly in the bundle's `candidate/` folder that
    were last saved before the promoted candidate, which the master now holds, with each one's
    `<stem>.deps.json`; return them. The promoted candidate itself and any newer one, such as a
    parallel revision, stay, and so does every hidden file: a review's snapshot is
    `_orphan_snapshots`'s to remove once its process has ended. Nothing goes when the promoted
    candidate is not there to compare with, or when the bundle holds another build: its builds
    share the folder, and neither a file's name nor its date tells whose candidate it is."""
    from .inputs import deps_path
    try:
        manifest = json.loads((accepted_dir / "manifest.json").read_text(encoding="utf-8"))
        bundle = paths.bundle_dir(build) or beside
        promoted = paths.resolve(paths.record_base(build), manifest["candidate"]).resolve()
    except (OSError, ValueError, KeyError, TypeError, paths.NoBundle):
        return []
    folder = bundle / "candidate"
    if not promoted.is_file() or not folder.is_dir():
        return []
    if sum(found.bundle == bundle for found in entities.index().values()) > 1:
        return []
    cutoff = promoted.stat().st_mtime_ns
    removed: list[Path] = []
    for path in sorted([*folder.glob("*.blend"), *folder.glob("*.blend1")]):
        if (path.name.startswith(".") or path.resolve() == promoted or not path.is_file()
                or path.stat().st_mtime_ns >= cutoff):
            continue
        _remove(path, removed, errors)
        record = deps_path(path)
        if path.suffix == ".blend" and record.is_file() and not path.exists():
            _remove(record, removed, errors)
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
                        help="default: consumer when the project's runtime defines the entity, "
                             "preview-mod when it does not yet, blender for an item or outside "
                             "the workspace")
    parser.add_argument("--recipe", help="the recipe a consumer crafter runs; default the first it "
                                         "can craft")
    parser.add_argument("--force", action="store_true", help="capture again over a matching capture")


def cmd_capture(args) -> int:
    """`forge capture <build>`: capture the packet's approval preview and print its record."""
    record = capture_preview(args.build, Path(args.packet) if args.packet else None,
                             mode=args.mode, recipe=args.recipe, force=args.force)
    print(json.dumps(record, indent=2))
    return 0

"""Review, owner acceptance, critique and promotion of an item build (`forge.item`).

A build that declares `ITEM` and no `SPEC` reviews through this module; `forge.review_flow`
dispatches here and keeps the entity path for everything else. An item packet needs no vanilla
peers and no footprint boards: the board shows the 64x64 icons, and their reads downscaled to 32
and 16 px, on the inventory slot and on a belt beside base icons, and the orbit sheet shows the
model from nine yaws.

The packet binds as an entity packet does. Its target (`target_identity`) hashes the item
`review.json`, the brief and design references, the adapter and the declaration with the source
pin masked, and the item pipeline's files; its key adds the candidate's bytes and the packet's
images. The owner's acceptance installs the packet and binds the build's review state to it, and
promotion copies the accepted candidate over the master and rewrites the adapter's pin, both
through `forge.promote`'s own transactions. Acceptance makes the packet's preview from its board
(`forge.promote.capture_preview`), and promotion moves it beside the master.

`review.json` for an item:

    {"class": "item", "brief": "brief.md", "design_references": [],
     "native_reviewer": {...}, "local_materials": {...}}

`native_reviewer` and `local_materials` are optional and mean what they mean for an entity.
"""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
from . import worker_admission as workers
import subprocess
import sys

from . import entities, paths, richness, style
from . import item as itemmod
from .review_gate import (ROOT, config_path, digest, evidence_input, read_state)
from .sources import BlendSource, sha256

CLASS = "item"
CONFIG_KEYS = frozenset({"class", "brief", "design_references", "native_reviewer",
                         "local_materials"})
PIPELINE = ("run.py", "forge/item.py", "forge/item_review.py", "forge/bl/item_render.py",
            "forge/bl/grade.py", "forge/bl/rig.py", "forge/bl/render.py", "forge/bl/sources.py", "forge/bl/richness.py",
            "forge/cameras.py", "forge/sun.py", "forge/lights.py", "forge/scene.py",
            "forge/sources.py", "forge/richness.py", "forge/review_gate.py",
            "forge/review_flow.py", "forge/review_packet.py", "forge/review_critique.py",
            "forge/promote.py", "scripts/pack_item.py",
            "skills/forge/references/review-gate.md")
"""The engine files an item packet's pixels and checks depend on; a change to one makes the
target stale."""
CRITIC_GATES = ("G2", "G3", "G4", "G5")
"""The rubric gates the critic reads an item packet's board and orbit sheet against
(`review-gate.md`)."""
LIBRARY = "library.json"
PACKET_FILES = (itemmod.MASK, itemmod.BOARD, itemmod.ORBIT, itemmod.RECEIPT, itemmod.LUA)


def is_item(build: str) -> bool:
    """Whether `build` declares `ITEM` and no `SPEC`, so it reviews through this module."""
    return itemmod.item_only(entities.load(build))


def _spec(build: str) -> itemmod.ItemSpec:
    return entities.load(build).ITEM


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def config(build: str) -> dict:
    """The build's item `review.json`, checked. Raises ValueError naming what is wrong."""
    from .review_packet import _reviewer_selection

    path = config_path(build)
    if not path.is_file():
        raise ValueError(f'missing {path}; an item review needs {{"class": "item", "brief": '
                         '"brief.md"}')
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("class") != CLASS or not _text(data.get("brief")):
        raise ValueError(f'{path}: an item review.json needs "class": "item" and a "brief"')
    unknown = sorted(set(data) - CONFIG_KEYS)
    if unknown:
        raise ValueError(f"{path}: an item review.json takes {sorted(CONFIG_KEYS)}, not "
                         f"{unknown}; an item review needs no vanilla peers or footprint boards")
    references = data.get("design_references", [])
    if not isinstance(references, list) or not all(map(_text, references)):
        raise ValueError(f"{path}: design_references must list files")
    base = paths.record_base(build)
    for name in (data["brief"], *references):
        evidence_input(base, name)
    _reviewer_selection(data)
    return data


def target_identity(build: str, spec: itemmod.ItemSpec) -> str:
    """The review target: what the packet's pixels and checks depend on besides the candidate."""
    data = config(build)
    adapter_path = entities.find(build).path
    base = paths.record_base(build)
    files = [config_path(build)]
    files += [evidence_input(base, name) for name in (data["brief"],
                                                       *data.get("design_references", ()))]
    files += [ROOT / name for name in PIPELINE]
    if spec.finish:
        files += [ROOT / "forge/bl/gen3.py", ROOT / "forge/bl/item_finish.py"]
    from .review_inputs import shared_input
    payload = {paths.display(p): shared_input(p, digest(p)) for p in files}
    adapter = re.sub(r"(expected_sha256\s*=\s*['\"])[0-9a-fA-F]{64}(['\"])",
                     r"\1<accepted-source>\2", adapter_path.read_text(encoding="utf-8"))
    payload["adapter"] = hashlib.sha256(adapter.encode()).hexdigest()
    payload["spec"] = itemmod.spec_digest(spec)
    payload["class"] = CLASS
    if spec.scale_as:
        payload["scale_as"] = _scale_reference(spec)
    contact = itemmod.contact_shadow(build)
    if contact is not None:
        # Absent, the payload is as it was, so no project without the band sees a new target.
        payload["contact_shadow"] = contact
    look = itemmod.grade(build)
    if look is not None:
        payload["grade"] = look
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _scale_reference(spec: itemmod.ItemSpec) -> dict:
    """The `scale_as` reference the pack reads from the configured output: re-rendering the
    reference at a new scale changes the target, so an accepted packet drawn at the old scale is
    no longer current. A reference not yet rendered records none, and the pack then stops."""
    reference = getattr(entities.load(spec.scale_as), "ITEM", None)
    if not isinstance(reference, itemmod.ItemSpec):
        raise ValueError(f"scale_as {spec.scale_as} declares no ITEM = ItemSpec(...)")
    try:
        px_per_m, _ = itemmod.scale_reference(reference.id, paths.out_dir())
    except LookupError:
        px_per_m = None
    return {"build": spec.scale_as, "px_per_m": px_per_m}


def _brief_identity(data: dict, base: Path) -> str:
    inputs = {name: digest(paths.resolve(base, name))
              for name in (data["brief"], *data.get("design_references", []))}
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def _images(spec: itemmod.ItemSpec, data: dict | None = None) -> list[str]:
    """The packet images the critic reads, in order: `references.png` last when `data` names a
    design reference image."""
    from .review_packet import REFERENCE_BOARD, reference_images

    references = reference_images((data or {}).get("design_references", []))
    return [itemmod.BOARD, itemmod.ORBIT, *itemmod.icon_names(spec),
            *((REFERENCE_BOARD,) if references else ())]


def _reference_board(spec: itemmod.ItemSpec, data: dict, base: Path, packet: Path) -> list[dict]:
    """`references.png` for an item: each pose's icon at the 64 px it ships at over the 32 px an
    inventory slot shows, beside each design reference image cropped to its visible pixels and
    fitted to the icon's height. Returns the manifest's `reference_board` rows."""
    from PIL import Image

    from .review_packet import (REFERENCE_BOARD, _reference_columns, _rescaled, _two_row_board,
                                reference_images)

    icons = []
    for name in itemmod.icon_names(spec):
        with Image.open(packet / name) as image:
            image = image.convert("RGBA")
        icons.append((f"{Path(name).stem} (64 px over 32 px)", [image, _rescaled(image, 0.5)]))
    if not icons:
        raise ValueError("the item declares no icon or picture to draw beside its references")
    columns, rows = _reference_columns(
        base, reference_images(data.get("design_references", [])), {},
        [cell.height for cell in icons[0][1]], fitted="fitted to icon height")
    _two_row_board([*icons, *columns], packet / REFERENCE_BOARD)
    return rows


def expected_request(packet: Path, data: dict, manifest: dict) -> dict:
    """The reviewer request rebuilt from the packet's canonical data."""
    from .review_packet import _reviewer_selection

    selected = _reviewer_selection(data)
    if manifest.get("native_reviewer") != selected:
        raise ValueError("review manifest reviewer selection differs from asset declaration")
    base = paths.record_base(manifest["build"])
    return {"provider": "collaboration.spawn_agent", **selected,
            "review_key": manifest["key"],
            "manifest_sha256": digest(packet / "manifest.json"),
            "manifest": {key: manifest[key] for key in ("build", "key", "class", "checks",
                                                        "reference_board") if key in manifest},
            "role": "Factorio art direction and visual design reviewer",
            "brief": str(paths.resolve(base, data["brief"])),
            "design_references": [str(paths.resolve(base, name))
                                   for name in data.get("design_references", [])],
            "brief_decisions": manifest["brief_decisions"],
            "images": [str(packet / name) for name in manifest["images"]],
            "gates": list(CRITIC_GATES),
            "gate_reference": str(ROOT / "skills/forge/references/review-gate.md")}


def _content_hashes(packet: Path) -> dict[str, str]:
    return {p.relative_to(packet).as_posix(): digest(p) for p in sorted(packet.glob("*.png"))}


def validate_images(packet: Path, manifest: dict) -> None:
    for name, expected in manifest["content_sha256"].items():
        path = (packet / name).resolve()
        if not paths.within(path, packet) or not path.is_file() or digest(path) != expected:
            raise ValueError(f"review evidence changed: {name}")


def _library(build: str, record: dict, data: dict) -> tuple[dict, list[str], list[str]]:
    """The library material check over every pose's shown objects (`richness.library_findings`):
    the record, its findings and its advisories."""
    scene = {"objects": [], "materials": {}}
    seen = set()
    for name, row in record["poses"].items():
        measured = row.get("scene") or {}
        if "error" in measured or not measured:
            raise RuntimeError(f"{name}: {measured.get('error', 'no scene measurement')}")
        scene["materials"].update(measured.get("materials", {}))
        for obj in measured.get("objects", []):
            if obj["name"] not in seen:
                seen.add(obj["name"])
                scene["objects"].append(obj)
    library = {"material_library": richness.material_library(scene)}
    findings, advisories = richness.library_findings(library, *style.library_requirement(build),
                                                     data.get("local_materials", {}))
    return library, findings, advisories


def _require_self_contained(snapshot: Path) -> None:
    """Refuse a candidate that reads any file outside itself, as `run.py` does for a building.
    An approved item must not change when a texture is edited or moved."""
    from . import library_assets

    reads = library_assets.run_blender("rollback", {"blends": [str(snapshot)]})[
        str(snapshot)]["external_paths"]
    if reads:
        raise ValueError(
            f"the candidate reads files outside itself: {', '.join(reads)}. In Blender, choose "
            "File > External Data > Pack Resources (bpy.ops.file.pack_all()), append anything "
            "linked, make any text file internal, save the candidate and review it again")


def _render(build: str, snapshot: Path, source_hash: str, raw: Path, packet: Path) -> None:
    """Render the candidate's stills and orbit (`_render_stills`), then pack them (`_pack`)."""
    _pack(build, raw, packet, _render_stills(build, snapshot, source_hash, raw, packet))


def _render_stills(build: str, snapshot: Path, source_hash: str, raw: Path, packet: Path) -> str:
    """`run.py --stage item` on the candidate snapshot into `raw`; returns Blender's log."""
    from .review_packet import _blender

    executable = _blender()
    if not executable.is_file():
        raise RuntimeError(f"Blender not found: {executable}")
    argv = [str(executable), "-b", "--python-exit-code", "1", "-P", str(ROOT / "run.py"), "--",
            "--build", build, "--stage", "item", "--samples", "128", "--out", str(raw),
            "--review-source", str(snapshot), "--review-sha256", source_hash]
    result = workers.run(argv, stage="item-review", cwd=ROOT, capture_output=True, text=True, check=False)
    log = result.stdout + result.stderr
    if result.returncode:
        (packet / "blender.log").write_text(log, encoding="utf-8", newline="\n")
        raise RuntimeError("item review render failed: " + log[-1200:])
    return log


def _pack(build: str, raw: Path, packet: Path, log: str) -> None:
    """`scripts/pack_item.py --out raw`. A pack whose icon or fit check fails exits
    `PACK_FINDINGS` after writing the receipt those findings are read from; any other exit, such
    as `PACK_ABORT` for a missing `scale_as` reference, is an error carrying the pack's message."""
    pack = subprocess.run([sys.executable, str(ROOT / "scripts" / "pack_item.py"), build,
                           "--out", str(raw)], cwd=ROOT, capture_output=True, text=True,
                          check=False)
    (packet / "blender.log").write_text(log + pack.stdout + pack.stderr, encoding="utf-8",
                                        newline="\n")
    receipt = itemmod.output_dir(raw, entities.load(build).ITEM) / itemmod.RECEIPT
    if pack.returncode and not (pack.returncode == itemmod.PACK_FINDINGS and receipt.is_file()):
        raise RuntimeError(f"item pack stopped (exit {pack.returncode}): "
                           + (pack.stderr or pack.stdout).strip()[-1200:])


def review(build: str, source: Path) -> dict:
    """Render and check a saved item candidate into a review packet keyed by its bytes and the
    review target, as `forge.review_flow.review` does for an entity."""
    from .review_packet import (OWNER_LOG, ReviewFindings, _Stages, _brief_decisions, _candidate,
                                _accepted_owner_items, _owner_quote_check,
                                _snapshot)

    with _Stages() as clock:
        module = entities.load(build)
        spec = module.ITEM
        if not isinstance(spec.source, BlendSource):
            raise ValueError("an item review needs ITEM's source to be one saved BlendSource")
        data = config(build)
        root = entities.source_root(module)
        candidate, _ = _candidate(source, root)
        with clock.stage("snapshot"):
            snapshot, source_hash = _snapshot(candidate)
        try:
            target = target_identity(build, spec)
            base = paths.record_base(build)
            state = read_state(build) or {"schema": 1, "failures": 0}
            brief_hash = _brief_identity(data, base)
            if state.get("failures", 0) and state.get("brief_sha256") != brief_hash:
                raise ValueError("design brief changed after failure; a user-approved reset is "
                                 "required")
            if state.get("failures", 0) >= 6:
                raise ValueError("six failed reviews recorded; stop and revisit the design brief")
            if state.get("last_failed") == {"source": source_hash, "target": target}:
                raise ValueError("unchanged failed source and brief cannot trigger another review")
            packet = paths.out_dir(spec.id) / "review" / hashlib.sha256(
                f"{source_hash}:{target}".encode()).hexdigest()[:20]
            if packet.exists():
                if (packet / "native-review-request.json").is_file():
                    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
                    native = json.loads((packet / "native-review-request.json")
                                        .read_text(encoding="utf-8"))
                    if native != expected_request(packet, data, manifest):
                        raise ValueError("pending review request differs from canonical packet")
                    validate_images(packet, manifest)
                    return {"status": "NEEDS_NATIVE_REVIEW", "packet": str(packet),
                            "native_request": native, "failures": state["failures"],
                            "advisories": manifest.get("advisories", [])}
                if (packet / "manifest.json").is_file():
                    raise ValueError("review packet already exists for unchanged source and target")
                shutil.rmtree(packet)
            with clock.stage("outside files"):
                _require_self_contained(snapshot)
            packet.mkdir(parents=True)
            raw = packet / "raw"
            with clock.stage("render"):
                _render(build, snapshot, source_hash, raw, packet)
            folder = itemmod.output_dir(raw, spec)
            receipt = json.loads((folder / itemmod.RECEIPT).read_text(encoding="utf-8"))
            record = json.loads((folder / itemmod.RAW_DIR / itemmod.RENDER_RECORD)
                                .read_text(encoding="utf-8"))
            for name in (*itemmod.icon_names(spec), *PACKET_FILES):
                if (folder / name).is_file():
                    shutil.copyfile(folder / name, packet / name)
            checks = receipt["checks"]
            findings = [f"item-strip: {line}" for line in checks["item-strip"]]
            if checks["item-fit"].get("problem"):
                findings.append(f"item-fit: {checks['item-fit']['problem']}")
            brief = paths.resolve(base, data["brief"])
            quoted, advisories = _owner_quote_check(
                brief, base / OWNER_LOG, _accepted_owner_items(build, brief, brief_hash))
            findings += quoted
            try:
                library, failed, notes = _library(build, record, data)
                (packet / LIBRARY).write_text(json.dumps(library, indent=2) + "\n",
                                              encoding="utf-8", newline="\n")
                findings += failed
                advisories += notes
            except (RuntimeError, KeyError, ValueError) as exc:
                findings.append(f"library material check not measured: {exc}")
            references, input_failures = [], []
            if _images(spec, data) != _images(spec):
                try:
                    references = _reference_board(spec, data, base, packet)
                except (OSError, ValueError) as exc:
                    input_failures.append(f"review image not written: references.png: {exc}")
            input_failures += [f"required review evidence missing: {name}"
                               for name in _images(spec, data) if not (packet / name).is_file()]
            if findings or input_failures:
                timings = clock.record()
                (packet / "findings.json").write_text(json.dumps(
                    {"findings": findings, "input_failures": input_failures,
                     "advisories": advisories, "timings": timings}, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
                raise ReviewFindings(findings, advisories, packet, timings, input_failures)
            if target_identity(build, spec) != target:
                raise ValueError("review inputs changed while the packet was rendering")
            shutil.copyfile(snapshot, packet / "source.blend")
            if sha256(packet / "source.blend") != source_hash:
                raise ValueError("the review snapshot of the candidate changed during rendering")
            contents = _content_hashes(packet)
            key = hashlib.sha256(json.dumps({"source": source_hash, "target": target,
                                             "images": contents, "technical": "PASS"},
                                            sort_keys=True).encode()).hexdigest()
            from .review_packet import _reviewer_selection
            manifest = {
                "schema": 1, "stage": "full", "class": CLASS, "build": build,
                "asset_id": spec.id, "source_sha256": source_hash,
                "candidate": paths.record(base, candidate), "target": target, "key": key,
                "brief_sha256": brief_hash,
                "brief_decisions": _brief_decisions(paths.resolve(base, data["brief"])),
                "native_reviewer": _reviewer_selection(data),
                "checks": {"item-strip": "PASS", "item-fit": (
                    "PASS" if checks["item-fit"].get("enforced") else "NOT-ENFORCED"),
                    "library": "PASS"},
                "camera": receipt["camera"],
                "framing": {name: row["framing"] for name, row in receipt["poses"].items()},
                "receipt_sha256": digest(packet / itemmod.RECEIPT),
                "lua_sha256": digest(packet / itemmod.LUA),
                "library_sha256": digest(packet / LIBRARY),
                "images": _images(spec, data), "advisories": advisories,
                "content_sha256": contents, "timings": clock.record()}
            if references:
                manifest["reference_board"] = references
            (packet / "manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8",
                newline="\n")
            native = expected_request(packet, data, manifest)
            (packet / "native-review-request.json").write_text(
                json.dumps(native, sort_keys=True, indent=2) + "\n", encoding="utf-8",
                newline="\n")
            return {"status": "NEEDS_NATIVE_REVIEW", "packet": str(packet),
                    "native_request": native, "failures": state["failures"],
                    "advisories": advisories, "timings": clock.record()}
        finally:
            snapshot.unlink(missing_ok=True)


def _prepared(build: str, spec: itemmod.ItemSpec, packet: Path | None) -> tuple[Path, dict, dict, dict]:
    """The packet, its manifest, its request and the config, after every binding check an
    acceptance or a critique needs."""
    from .review_packet import _latest_packet

    data = config(build)
    review_root = (paths.out_dir(spec.id) / "review").resolve()
    packet = Path(packet).resolve() if packet else _latest_packet(review_root, build)
    if not paths.within(packet, review_root):
        raise ValueError(f"review packet must be inside {review_root}")
    if not (packet / "manifest.json").is_file() or not (packet / "native-review-request.json").is_file():
        raise ValueError(f"no prepared review packet at {packet}")
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    if manifest.get("build") != build or manifest.get("class") != CLASS:
        raise ValueError("review packet belongs to another build or is not an item packet")
    if manifest.get("target") != target_identity(build, spec):
        raise ValueError("review target changed since the packet was prepared; run forge review again")
    if prepared.get("manifest_sha256") != digest(packet / "manifest.json"):
        raise ValueError("prepared review manifest changed")
    if prepared != expected_request(packet, data, manifest):
        raise ValueError("prepared review request differs from canonical review packet")
    if sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review packet source changed")
    validate_images(packet, manifest)
    for name, key in ((itemmod.RECEIPT, "receipt_sha256"), (itemmod.LUA, "lua_sha256"),
                      (LIBRARY, "library_sha256")):
        if not (packet / name).is_file() or digest(packet / name) != manifest[key]:
            raise ValueError(f"review evidence changed: {name}")
    return packet, manifest, prepared, data


def accept_owner(build: str, packet: Path | None = None, when: str | None = None) -> dict:
    """Record the owner's acceptance of a prepared item packet, the latest by default, as
    `forge.promote.accept_owner` does for an entity, its preview made first when it has
    none (`forge.promote.capture_preview`)."""
    from .promote import _install_acceptance, capture_preview

    spec = _spec(build)
    packet, manifest, _, _ = _prepared(build, spec, packet)
    candidate = paths.resolve(paths.record_base(build), manifest["candidate"])
    if not candidate.is_file() or sha256(candidate) != manifest["source_sha256"]:
        raise ValueError("candidate bytes changed since the packet was prepared; run forge review again")
    state = read_state(build) or {"schema": 1, "failures": 0}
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


def critique_review(build: str, critique_path: Path, packet: Path | None = None,
                    when: str | None = None) -> dict:
    """Bind an independent critique to a prepared item packet, as
    `forge.review_flow.critique_review` does for an entity. The critique is advice."""
    from .review_critique import CRITIQUE_SCHEMA, _critique_name, _validate_critique, critiques

    spec = _spec(build)
    raw = json.loads(Path(critique_path).read_text(encoding="utf-8"))
    critique = _validate_critique(raw)
    if critique["stage"] != "full":
        raise ValueError("an item packet takes a full critique")
    packet, manifest, prepared, _ = _prepared(build, spec, packet)
    critique = _validate_critique(raw, packet, prepared, manifest)
    when = when or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    record = {"schema": CRITIQUE_SCHEMA, **critique, "build": build, "review_key": manifest["key"],
              "manifest_sha256": digest(packet / "manifest.json"),
              "source_sha256": manifest["source_sha256"],
              "critique_sha256": digest(Path(critique_path)), "recorded_at": when}
    (packet / _critique_name("full")).write_text(json.dumps(record, indent=2) + "\n",
                                                 encoding="utf-8", newline="\n")
    return {"recorded": "full", "verdict": critique["verdict"], "packet": str(packet),
            "critiques": critiques(packet)}


def promote(build: str) -> dict:
    """Copy the accepted item candidate over the master and pin it, as an entity promotes."""
    from .promote import _accepted_review, _promote_pin

    spec = _spec(build)
    state = read_state(build)
    accepted, _ = _accepted_review(build, state)
    if target_identity(build, spec) != accepted["target"]:
        raise ValueError("review target changed before promotion")
    return _promote_pin(build, spec.source, state, accepted)


def status(build: str) -> dict:
    """Where an item build lives, whether its master matches its pin, its accepted review, and
    whether its item receipt is current against its declaration and source."""
    from .promote import preview_status
    from .sources import blend_sources

    found = entities.find(build)
    spec = _spec(build)
    root = entities.source_root(build)
    sources = []
    if isinstance(spec.source, BlendSource):
        for item in blend_sources(spec.source):
            master = (root / item.path).resolve()
            actual = sha256(master) if master.is_file() else None
            pin = item.expected_sha256.upper()
            sources.append({"path": item.path, "pin": pin, "master_sha256": actual,
                            "pin_matches": actual == pin})
    state = read_state(build)
    review_row = None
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
            "source_matches_master": bool(accepted) and (accepted.get("source_sha256") or "")
            .upper() in {row["master_sha256"] for row in sources},
            "manifest_intact": bool(accepted) and manifest.is_file()
            and digest(manifest) == accepted.get("manifest_sha256"),
            "target_current": current,
        }
    return {"build": found.id, "module": found.module, "spec_id": spec.id, "class": CLASS,
            "project": found.project, "location": paths.display(found.path),
            "bundle": paths.display(found.bundle) if found.bundle else None,
            "sources": sources, "review": review_row, "preview": preview_status(build),
            "item": receipt_status(build, spec, paths.out_dir())}


def receipt_status(build: str, spec: itemmod.ItemSpec, out: Path) -> dict:
    """Whether `<out>/<id>/item/` matches the declaration, the source, the project's
    `bands.item.contact_shadow` and `bands.item.grade` and its own outputs, the material mask
    among them."""
    folder = itemmod.output_dir(out, spec)
    try:
        receipt = itemmod.read_receipt(out, spec.id)
    except (OSError, ValueError):
        return {"receipt": None, "current": False,
                "reason": f"no item receipt; run forge render {build} --stage item"}
    problems = []
    if receipt.get("spec_sha256") != itemmod.spec_digest(spec):
        problems.append("ITEM changed since the render")
    drawn = receipt.get("contact_shadow")
    try:
        wanted = itemmod.contact_shadow(build)
    except ValueError as exc:
        problems.append(str(exc))
    else:
        if (wanted is None) != (drawn is None) or (wanted is not None and any(
                drawn.get(key) != value for key, value in wanted.items())):
            problems.append("bands.item.contact_shadow changed since the render")
    try:
        if itemmod.grade(build) != receipt.get("grade"):
            problems.append("bands.item.grade changed since the render")
    except ValueError as exc:
        problems.append(str(exc))
    outputs = receipt.get("outputs", {})
    missing = [name for name in (*itemmod.icon_names(spec), itemmod.MASK) if name not in outputs]
    if missing:
        problems.append(f"the receipt records no {', '.join(missing)}; render again")
    for row in receipt.get("source", {}).get("blends", []):
        master = (entities.source_root(build) / row["path"]).resolve()
        if not master.is_file() or sha256(master) != row.get("sha256"):
            problems.append(f"{row['path']} changed since the render")
    for name, expected in outputs.items():
        if not (folder / name).is_file() or digest(folder / name) != expected:
            problems.append(f"{name} differs from the receipt")
    return {"receipt": paths.display(folder / itemmod.RECEIPT), "current": not problems,
            "problems": problems}


def refuse(what: str) -> ValueError:
    """The error for an entity-only review route asked of an item build."""
    return ValueError(f"{what} is for entity builds; an item build is reviewed with forge review "
                      "<build> --source <candidate.blend>, accepted with --accept-owner and "
                      "promoted with forge promote")


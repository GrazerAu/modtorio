"""Plan, fingerprint and receipt support for the lean building workflow."""

from __future__ import annotations

from dataclasses import asdict
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

from . import api, entities, paths
from .budget import absent, estimate, load_calibration
from .contract import CONTRACT_VERSION, EntitySpec, drawn_views, geometry
from .gates import blender
from .hashing import content_bytes, file_sha256
from .lights import RECEIVED
from .sheet import filename_for, split_files
from .sources import (
    blend_sources, paths as source_paths, select as select_source,
    validate as validate_source,
)
from .views import output_names, resolve as resolve_views
from .inputs import (  # noqa: F401  (re-exported: callers and tests use forge.workflow)
    CORE, EXTERNAL_LITERAL, IMAGE_SUFFIXES, DepsMismatch, build_sources, external_inputs,
    import_closure,
    library_inputs, render_inputs, texture_inputs, unfingerprinted,
)

ROOT = Path(__file__).resolve().parents[1]
RECEIPT_SCHEMA = 2
OUTPUT_POLICY_DECLARATION = re.compile(
    rb"(?m)^[ \t]*lua_header_comments(?:[ \t]*:[ \t]*bool)?[ \t]*=[ \t]*(?:True|False),?[ \t]*\r?\n"
)


def _sha(path: Path) -> str:
    return file_sha256(path)


def _without_exceptions(raw: bytes, name: str = "FINISH_ALLOW") -> bytes:
    """A build module's bytes without its `name` assignment and the blank lines above it.
    Which parts a check lets through draws nothing, so naming one leaves a finished render
    current. A module that does not parse, or shares a line with it, is returned as it is."""
    if name.encode() not in raw:
        return raw
    try:
        body = ast.parse(raw).body
    except (SyntaxError, ValueError):
        return raw
    lines = raw.split(b"\n")
    drop = set()
    for i, node in enumerate(body):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == name):
            continue
        if any(n.end_lineno == node.lineno or n.lineno == node.end_lineno
               for n in body[max(0, i - 1):i] + body[i + 1:i + 2]):
            return raw
        first = node.lineno - 1
        while first and not lines[first - 1].strip():
            first -= 1
        drop.update(range(first, node.end_lineno))
    return b"\n".join(line for i, line in enumerate(lines) if i not in drop)


def _render_sha(path: Path) -> str:
    """Hash render inputs while excluding declarations that draw nothing."""
    raw = content_bytes(path)
    if path.suffix == ".py":
        raw = _without_exceptions(OUTPUT_POLICY_DECLARATION.sub(b"", raw))
    return hashlib.sha256(raw).hexdigest()


def _digest(payload) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def source_manifest(spec: EntitySpec, root: Path | None = None) -> dict:
    root = root or ROOT
    blends = blend_sources(spec.source)
    return {
        "declaration": json.loads(json.dumps(asdict(spec.source))),
        "files": [
            {
                "path": item.path,
                "expected_sha256": item.expected_sha256,
                "actual_sha256": _sha((root / item.path).resolve())
                if (root / item.path).is_file() else None,
                "mode": item.mode,
                "preservation": item.preservation,
                "scene": item.scene,
            }
            for item in blends
        ],
        "views": [json.loads(json.dumps(asdict(view)))
                  for view in resolve_views(spec.views, spec.directions)],
    }


def _source_manifest_valid(receipt: dict, spec: EntitySpec, root: Path | None = None) -> bool:
    """A schema-2 receipt is reusable only for its exact declared sources."""
    actual = receipt.get("source")
    expected = source_manifest(spec, root)
    if actual != expected:
        return False
    return all(
        not item.get("expected_sha256")
        or (item.get("actual_sha256") or "").lower()
        == item["expected_sha256"].lower()
        for item in expected["files"]
    )


def _building_grade(build: str, spec: EntitySpec) -> dict | None:
    from . import style
    return style.building_grade_for_spec(spec, build=build)


def render_fingerprint(build: str, spec: EntitySpec,
                       samples: int = 128) -> tuple[str, list[str]]:
    """The render inputs' identity: the build's own files, the engine and `_shared` modules it
    imports, the material and texture files those name, declared external inputs and the
    pipeline core."""
    files, problems = render_inputs(build, spec)
    spec_payload = asdict(spec)
    spec_payload.pop("lua_header_comments", None)
    spec_payload.pop("entity", None)
    spec_payload.pop("moving_groups", None)
    payload = {
        "contract_version": CONTRACT_VERSION,
        "blender": blender(),
        "samples": samples,
        "spec": spec_payload,
        "files": {
            paths.display(p): _render_sha(p)
            for p in files if p.is_file()
        },
    }
    if (graded := _building_grade(build, spec)) is not None:
        payload["building_grade"] = graded
    return _digest(payload), problems


def pack_fingerprint(render_hash: str, shadow_opacity: float,
                     lua_header_comments: bool = True,
                     entity: str | None = None, moving_groups=None) -> str:
    return _digest({
        "moving_groups": moving_groups and asdict(moving_groups),
        "render": render_hash,
        "shadow_opacity": shadow_opacity,
        "lua_header_comments": lua_header_comments,
        "entity": entity,
        "sheet": _sha(ROOT / "forge" / "sheet.py"),
        "lua": _sha(ROOT / "forge" / "lua.py"),
        "split": _sha(ROOT / "forge" / "split.py"),
        "carried_shadow": _sha(ROOT / "forge" / "carried_shadow.py"),
        "shipping_review": _sha(ROOT / "forge" / "composite.py"),
    })


def budget_fingerprint(calibration: dict) -> str:
    return _digest({
        "schema": calibration["schema_version"],
        "record": calibration["record_sha256"],
        "factorio": calibration["factorio_version"],
        "compression": calibration["texture_compression"],
        "metric": calibration["metric"],
        "thresholds": calibration["threshold_mib"],
        "implementation": _sha(ROOT / "forge" / "budget.py"),
        "atlas": _sha(ROOT / "forge" / "atlas.py"),
    })


def placement_fingerprint(pack_hash: str) -> str:
    return _digest({
        "pack": pack_hash,
        "placement": _sha(ROOT / "scripts" / "placement.py"),
        "composite": _sha(ROOT / "forge" / "composite.py"),
    })


def entity_art_hash(spec: EntitySpec, sheets: list[Path]) -> str:
    """The digest a consumer's entity-art freshness audit compares against.

    Every shipped sheet (`shipped_paths`) lands in the mod at the literal path
    `graphics/entity/<id>/<filename>` (forge/lua.py's wiring filename) once a
    consumer copies it across unrenamed, so hashing that same runtime-relative
    path against each sheet's own sha256 -- sorted, `path:sha256\\n` per row,
    sha256 of the joined rows -- reproduces the same digest as a consumer
    audit that hashes its wired `graphics/entity/<id>/...` files the same way,
    without either side knowing about the other's code.
    """
    rows = sorted((f"graphics/entity/{spec.entity_id}/{path.name}", _sha(path))
                  for path in sheets)
    digest = hashlib.sha256()
    for rel, sha in rows:
        digest.update(rel.encode("utf-8"))
        digest.update(b":")
        digest.update(sha.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def icon_handoff_entry(spec: EntitySpec, sheets: list[Path]) -> dict:
    """What a replaced entity's sheets make stale, named explicitly at handoff.

    Forge renders an item icon only for a build that declares `ITEM`
    (`forge.item`), and does not know which consumer artifacts are bespoke or
    exist at all (`skills/forge/references/render-output.md`). Emitting an
    icon-source view for every entity build would grow every build's contract
    with a camera and pass forge-render does not otherwise need, for a fact the
    consumer already computes from files on disk. Naming the two paths a
    replaced entity's sheets can make stale, plus the hash a freshness audit
    checks them against, is the smaller change that still makes the
    consequence explicit and checkable at handoff instead of silently
    skippable.
    """
    return {
        "entity_art_hash": entity_art_hash(spec, sheets),
        "entity_art_hash_algorithm": (
            "sha256 over sorted 'graphics/entity/<id>/<sheet filename>:"
            "<sha256 of the sheet file>\\n' rows, one per shipped sheet, "
            "joined and hashed again; a consumer audit that hashes its own "
            "wired graphics/entity/<id>/... files by the same convention "
            "gets the identical digest once the sheets are copied to that "
            "runtime path unrenamed."
        ),
        "consumer_icon_regeneration_required": [
            f"graphics/icons/{spec.entity_id}.png -- item/recipe icon, if the "
            f"consumer ships a bespoke one for {spec.entity_id}",
            f"graphics/technology/icons/{spec.entity_id}.png -- technology icon "
            f"overlay, if {spec.entity_id} has a tech companion",
        ],
        "note": (
            "Forge packs entity sheets and, for a single view, "
            "icon-source.png: base frame 0 with mechanism frame 0 over it. "
            "It does not know whether a bespoke icon or tech companion "
            "exists for this id. Use the approved inventory study for the "
            "item and its technology companion. The resting frame is a "
            "reference or fallback. Save the study inputs separately. Record "
            "entity_art_hash on the manifest row that owns the icon."
        ),
    }


def _packed_metadata(spec: EntitySpec, out: Path) -> dict:
    try:
        return json.loads((out / spec.id / "sheet-metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def raw_paths(spec: EntitySpec, out: Path) -> list[Path]:
    roots = output_names(spec.views, spec.directions) or (None,)
    metadata = _packed_metadata(spec, out)
    paths = []
    for direction in roots:
        base = out / spec.id / direction if direction else out / spec.id
        for name in spec.passes:
            branch = metadata.get(direction, {}) if direction else metadata
            state = branch.get(name, {})
            if state.get("absent") and not state.get("fully_transparent"):
                continue
            paths.extend(base / name / f"{i:04d}.png"
                         for i in range(spec.frames_for(name)))
        state = (metadata.get(direction, {}) if direction else metadata).get("mechanism", {})
        if spec.carried_shadow is not None and (
                not state.get("absent") or state.get("fully_transparent")):
            paths.extend(base / RECEIVED / f"{i:04d}.png" for i in range(spec.frames_for(RECEIVED)))
    return paths


def sheet_paths(spec: EntitySpec, out: Path) -> list[Path]:
    directions = output_names(spec.views, spec.directions) or (None,)
    metadata = _packed_metadata(spec, out)
    return [out / spec.id / filename_for(spec, name, direction)
            for direction in directions for name in spec.passes
            if not absent(metadata, direction, name)]


def shipped_paths(spec: EntitySpec, out: Path) -> list[Path]:
    """The packed files a consumer ships: `sheet_paths`, with each split pass's full sheet
    replaced by the static frame and tiles its wiring names (`forge/lua.py`), and a repeated
    view's files left out, since the wiring names the first view's (`view_pictures`)."""
    directions = drawn_views(spec)
    metadata = _packed_metadata(spec, out)
    shipped = []
    for direction in directions:
        branch = metadata.get(direction, {}) if direction else metadata
        for name in spec.passes:
            layer = branch.get(name, {})
            if layer.get("absent"):
                continue
            if layer.get("split"):
                shipped += [out / spec.id / f for f in split_files({name: layer})]
            else:
                shipped.append(out / spec.id / filename_for(spec, name, direction))
    return shipped


def pack_artifact_paths(spec: EntitySpec, out: Path) -> list[Path]:
    paths = [out / spec.id / "sheet-metadata.json", out / spec.id / "wiring.lua"]
    if (out / spec.id / "footprint.json").is_file():  # older packs name it in wiring.lua
        paths.append(out / spec.id / "footprint.json")
    paths += [out / spec.id / name for name in split_files(_packed_metadata(spec, out))]
    if not output_names(spec.views, spec.directions) and "base" in spec.passes:
        paths.append(out / spec.id / "icon-source.png")
    if output_names(spec.views, spec.directions) == (
        "north", "east", "south", "west",
    ):
        paths.append(out / spec.id / "shipping-review.png")
    return paths


def directional_asset_manifest(spec: EntitySpec, out: Path) -> dict:
    """Join each shipping direction to its exact source and packed layers."""
    from PIL import Image

    metadata = _packed_metadata(spec, out)
    result = {}
    for view in resolve_views(spec.views, spec.directions):
        direction = view.factorio_key or view.name
        branch = metadata.get(direction, {})
        source = select_source(spec.source, view.source_variant)
        layers = {}
        for name in spec.passes:
            layout = branch.get(name, {})
            if layout.get("absent"):
                layers[name] = {
                    "absent": True,
                    "fully_transparent": bool(layout.get("fully_transparent", False)),
                }
                continue
            path = out / spec.id / filename_for(spec, name, direction)
            with Image.open(path) as image:
                sheet_width, sheet_height = image.size
            g = geometry(spec, name, direction)
            layers[name] = {
                "path": str(path.resolve()),
                "sha256": _sha(path),
                "sheet_width": sheet_width,
                "sheet_height": sheet_height,
                "frame_width": int(layout.get("width", g.res_x)),
                "frame_height": int(layout.get("height", g.res_y)),
                "frame_count": spec.frames_for(name),
                "line_length": int(layout.get("line_length", spec.line_length)),
                "shift_tiles": list(layout.get("shift_tiles", g.shift_tiles)),
            }
        result[direction] = {
            "source_variant": view.source_variant,
            "source": json.loads(json.dumps(asdict(source))),
            "source_yaw_deg": view.source_yaw_deg,
            "source_plane_scale": list(view.source_plane_scale),
            "source_plane_offset": list(view.source_plane_offset),
            "layers": layers,
        }
    return result


def _valid_files(records: list[dict], expected: list[Path]) -> bool:
    by_path = {
        Path(item["path"]).resolve(): item for item in records
        if isinstance(item, dict) and isinstance(item.get("path"), str)
    }
    for path in expected:
        p = path.resolve()
        item = by_path.get(p)
        if item is None or not p.is_file() or _sha(p) != item.get("sha256"):
            return False
    return True


def read_receipt(spec: EntitySpec, out: Path) -> dict | None:
    path = out / spec.id / "build-receipt.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("schema_version") == RECEIPT_SCHEMA else None


def plan(build: str, spec: EntitySpec, out: Path, shadow_opacity: float = 1.0,
         samples: int = 128) -> dict:
    calibration = load_calibration()
    budget = estimate(spec, calibration)
    errors = list(budget["errors"])
    try:
        render_hash, input_problems = render_fingerprint(build, spec, samples)
    except DepsMismatch as exc:
        # A dependency record of another version of the master: no fingerprint, nothing reused.
        render_hash, input_problems = None, [str(exc)]
        errors.append(str(exc))
    pack_hash = pack_fingerprint(
        render_hash, shadow_opacity, spec.lua_header_comments, spec.entity_id,
        spec.moving_groups,
    )
    placement_hash = placement_fingerprint(pack_hash)
    budget_hash = budget_fingerprint(calibration)
    receipt = read_receipt(spec, out)
    source_ok = bool(receipt and _source_manifest_valid(receipt, spec, entities.source_root(build)))
    raw_ok = bool(source_ok and receipt.get("render_fingerprint") == render_hash
                  and _valid_files(receipt.get("raw_frames", []), raw_paths(spec, out)))
    pack_ok = bool(raw_ok and receipt and receipt.get("pack_fingerprint") == pack_hash
                   and _valid_files(receipt.get("sheets", []), sheet_paths(spec, out))
                   and _valid_files(receipt.get("pack_artifacts", []),
                                    pack_artifact_paths(spec, out)))
    placement = out / spec.id / "placement.png"
    placement_ok = bool(pack_ok and receipt
                        and receipt.get("placement_fingerprint") == placement_hash
                        and placement.is_file()
                        and receipt.get("evidence", {}).get("placement_sha256") == _sha(placement))
    budget_ok = bool(receipt and receipt.get("budget_fingerprint") == budget_hash)
    # Unknown external inputs disable reuse but do not block a clean render.
    directions = output_names(spec.views, spec.directions)
    return {
        "schema_version": RECEIPT_SCHEMA,
        "build": build,
        "id": spec.id,
        "body_mode": "directional" if len(directions) > 1 else "fixed-front",
        "directions": list(directions),
        "direction_authorization": spec.direction_authorization,
        "passes": {name: spec.frames_for(name) for name in spec.passes},
        "blender": blender(),
        "samples": samples,
        "render_fingerprint": render_hash,
        "pack_fingerprint": pack_hash,
        "placement_fingerprint": placement_hash,
        "budget_fingerprint": budget_hash,
        "reuse_raw": raw_ok and not input_problems,
        "reuse_pack": pack_ok and not input_problems,
        "reuse_placement": placement_ok and not input_problems,
        "reuse_budget": budget_ok,
        "run_clearance": not raw_ok or bool(input_problems),
        "input_warnings": input_problems,
        "budget": budget,
        "errors": errors,
    }


def _records(paths: list[Path]) -> list[dict]:
    from PIL import Image

    rows = []
    for path in paths:
        with Image.open(path) as image:
            rows.append({
                "path": str(path.resolve()), "sha256": _sha(path),
                "width": image.width, "height": image.height,
            })
    return rows


def _plain_records(paths: list[Path]) -> list[dict]:
    return [{"path": str(path.resolve()), "sha256": _sha(path)} for path in paths]


def rendered_blender_version(spec: EntitySpec, out: Path) -> str | None:
    """The version that rendered these frames, as render-setup.json records it.

    Only preserved-source renders write that record; None means unrecorded.
    """
    try:
        stack = [json.loads((out / spec.id / "render-setup.json").read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return None
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            found = node.get("blender")
            if isinstance(found, dict) and found.get("version"):
                return str(found["version"])
            stack.extend(node.values())
    return None


def _finish_certified(path: Path) -> dict | None:
    """The last `finish-certified` result for the receipt: its verdict, the parts refused, and the
    parts the build's `FINISH_ALLOW` allows with why, on which source."""
    if not path.is_file():
        return None
    result = json.loads(path.read_text(encoding="utf-8"))
    allowed = result.get("allowed") or {}
    return {"status": result.get("status"), "sha256": _sha(path),
            "source_sha256": (result.get("identity") or {}).get("source_sha256"),
            "allowed": allowed,
            "refused": {p: r for p, r in (result.get("parts") or {}).items() if p not in allowed}}


def write_receipt(build: str, spec: EntitySpec, out: Path,
                  shadow_opacity: float = 1.0, samples: int = 128,
                  *, forced: bool = False, states_pending: bool = False) -> dict:
    from .budget import cropped_estimate, inspect_sheet, read_sheet_metadata, shipped

    current = plan(build, spec, out, shadow_opacity, samples)
    if current["render_fingerprint"] is None:
        raise ValueError("cannot write receipt: " + "; ".join(current["errors"]))
    raw = raw_paths(spec, out)
    sheets = sheet_paths(spec, out)
    pack_artifacts = pack_artifact_paths(spec, out)
    missing = [str(p) for p in raw + sheets + pack_artifacts if not p.is_file()]
    placement = out / spec.id / "placement.png"
    if not placement.is_file():
        missing.append(str(placement))
    if missing:
        raise FileNotFoundError("cannot write receipt; missing: " + ", ".join(missing[:5]))
    sheet_records = _records(sheets)
    alpha = {}
    sheet_set = {path.resolve() for path in sheets}
    for direction in (output_names(spec.views, spec.directions) or (None,)):
        for name in spec.passes:
            key = f"{direction}/{name}" if direction else name
            path = out / spec.id / filename_for(spec, name, direction)
            alpha[key] = ({"absent": True} if path.resolve() not in sheet_set
                          else inspect_sheet(path, spec, name))
    calibration = load_calibration()
    receipt_budget = dict(current["budget"])
    drawn = {one or "" for one in drawn_views(spec)}
    receipt_budget["alpha_cropped_estimate"] = cropped_estimate(
        spec, {k: v for k, v in alpha.items() if k.rpartition("/")[0] in drawn}, calibration)
    # `budget` is the plan's full-canvas forecast; `shipped` is what the packed audit judged.
    receipt_budget["shipped"] = shipped(spec, read_sheet_metadata(out / spec.id), calibration,
                                        current["budget"], out / spec.id)
    receipt = {
        "schema_version": RECEIPT_SCHEMA,
        "status": "success",
        "build": build,
        "id": spec.id,
        "engine": api.identity(),
        "blender": current["blender"],
        "blender_version": rendered_blender_version(spec, out),
        "samples": samples,
        "shadow_opacity": shadow_opacity,
        "render_fingerprint": current["render_fingerprint"],
        "pack_fingerprint": current["pack_fingerprint"],
        "placement_fingerprint": current["placement_fingerprint"],
        "budget_fingerprint": current["budget_fingerprint"],
        "body_direction_policy": {
            "mode": current["body_mode"],
            "directions": current["directions"],
            "authorization": current["direction_authorization"],
        },
        "source": source_manifest(spec, entities.source_root(build)),
        "directional_assets": directional_asset_manifest(spec, out)
        if output_names(spec.views, spec.directions) else {},
        "icon_handoff": icon_handoff_entry(spec, shipped_paths(spec, out)),
        "raw_frames": _records(raw),
        "sheets": sheet_records,
        "pack_artifacts": _plain_records(pack_artifacts),
        "budget": receipt_budget,
        "alpha": alpha,
        "evidence": {
            "placement": str(placement.resolve()),
            "placement_sha256": _sha(placement),
            **({
                "shipping_review": str((out / spec.id / "shipping-review.png").resolve()),
                "shipping_review_sha256": _sha(out / spec.id / "shipping-review.png"),
            } if (out / spec.id / "shipping-review.png").is_file() else {}),
        },
        "checks": [
            {"name": "spec-and-budget-preflight", "result": "pass"},
            {"name": "packed-budget-and-alpha",
             "result": "over-limit" if receipt_budget["shipped"]["questions"] else "pass"},
            {"name": "placement", "result": "pass"},
            {"name": "icon-handoff", "result": "pass"},
        ],
        "finish_certified": _finish_certified(out / spec.id / "finish-certified.json"),
        "forced": forced,
    }
    if states_pending:
        receipt["state_export"] = None
    save_receipt(spec, out, receipt)
    return receipt


def save_receipt(spec: EntitySpec, out: Path, receipt: dict) -> None:
    destination = out / spec.id / "build-receipt.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=destination.name, suffix=".tmp",
                                     dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(receipt, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def delivery_paths(spec: EntitySpec, out: Path, receipt: dict) -> list[Path]:
    """The consumer takes the state sheets when a build exported them."""
    if state := receipt.get("state_export"):
        return [Path(state["folder"]) / name for name in state["sheets"]]
    return shipped_paths(spec, out)


def receipt_outputs(receipt: dict) -> list[dict]:
    """Every output file a receipt lists, with the sha256 it recorded."""
    rows = [*receipt.get("raw_frames", []), *receipt.get("sheets", []),
            *receipt.get("pack_artifacts", [])]
    if state := receipt.get("state_export"):
        rows.extend(state["outputs"])
    evidence = receipt.get("evidence", {})
    rows += [{"path": evidence[key], "sha256": evidence.get(f"{key}_sha256")}
             for key in ("placement", "shipping_review") if evidence.get(key)]
    return rows


def _differs(path: Path, sha: str | None) -> bool:
    return not path.is_file() or _sha(path) != sha


HANDOFF_EXAMPLES = 20


def handoff(build: str, spec: EntitySpec, out: Path, accepted_source: str | None = None,
            consumer: Path | None = None) -> dict:
    """Whether the receipt-listed files still describe what would be handed off (BRIEF C7).

    `source_current`: the receipt's source rows match the declared sources and their bytes now.
    `from_accepted`: the receipt rendered the accepted review's source, None without one.
    `outputs_intact`: every receipt-listed output has its recorded bytes.
    `consumer`: the folder the consumer owner copied the sheets into, unrenamed
    (render-output.md); each shipped sheet (`shipped_paths`) there must have the bytes the receipt
    recorded for it.
    Render-input freshness beyond the sources stays with `forge run`'s plan."""
    receipt = read_receipt(spec, out)
    if receipt is None:
        return {"receipt": None, "current": False,
                "reason": f"no valid build receipt; run forge run {build}"}
    source_current = _source_manifest_valid(receipt, spec, entities.source_root(build))
    rendered = {(row.get("actual_sha256") or "").upper()
                for row in receipt.get("source", {}).get("files", [])}
    from_accepted = None if not accepted_source else accepted_source.upper() in rendered
    changed = [paths.display(Path(row["path"])) for row in receipt_outputs(receipt)
               if _differs(Path(row["path"]), row.get("sha256"))]
    result = {"receipt": paths.display(out / spec.id / "build-receipt.json"),
              "source_current": source_current, "from_accepted": from_accepted,
              "outputs_intact": not changed, "changed_outputs": len(changed),
              "changed_examples": changed[:HANDOFF_EXAMPLES], "consumer": None}
    current = source_current and from_accepted is not False and not changed
    config = getattr(entities.load(build), "STATE_EXPORT", None)
    if "state_export" in receipt or config is not None:
        from . import state_export
        state = receipt.get("state_export")
        result["state_export"] = (state or {}).get("folder")
        result["states_current"] = bool(config and not receipt.get("state_checks_pending") and state_export.current(
            build, spec, config, out / spec.id, state))
        current = current and result["states_current"]
    if consumer is not None:
        consumer = Path(consumer)
        if not consumer.is_dir():
            raise ValueError(f"consumer destination is not a folder: {consumer}")
        recorded = {Path(row["path"]).name: row.get("sha256")
                    for row in [*receipt.get("sheets", []), *receipt.get("pack_artifacts", [])]}
        if state := receipt.get("state_export"):
            recorded = {Path(row["path"]).name: row["sha256"] for row in state["outputs"]}
        if result.get("states_current") is False:
            stale = sorted(config["sheets"]) if config else ["missing state export"]
        else:
            stale = sorted(path.name for path in delivery_paths(spec, out, receipt)
                           if _differs(consumer / path.name, recorded.get(path.name)))
        result["consumer"] = {"destination": str(consumer.resolve()), "intact": not stale,
                              "stale_sheets": stale}
        current = current and not stale
    result["current"] = current
    return result


def require_fresh_sheets(build: str, spec: EntitySpec, out: Path) -> dict:
    """Reject diagnostics or archives made from stale or unreceipted sheets."""
    receipt = read_receipt(spec, out)
    if receipt is None:
        raise SystemExit(
            f"[workflow] {spec.id} has no valid build receipt; run `forge run {build}`"
        )
    current = plan(
        build, spec, out,
        shadow_opacity=float(receipt.get("shadow_opacity", 1.0)),
        samples=int(receipt.get("samples", 128)),
    )
    has_states = "state_export" in receipt or getattr(entities.load(build), "STATE_EXPORT", None) is not None
    if has_states and not handoff(build, spec, out)["states_current"]:
        raise SystemExit(f"[workflow] {spec.id} state export is missing or stale")
    if not current["reuse_pack"]:
        raise SystemExit(
            f"[workflow] {spec.id} sheets are stale; run `forge run {build}`"
        )
    return receipt

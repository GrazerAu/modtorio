"""Save a previous Blender source and its visual before acceptance or promotion replaces them."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import tempfile

from PIL import Image, ImageChops, ImageSequence

from . import inputs, paths
from .hashing import file_sha256 as digest
from .sources import sha256


def folder(build, source_hash):
    if not re.fullmatch("[0-9a-fA-F]{64}", source_hash):
        raise ValueError("expected a Blender source digest")
    root = paths.forge_store().resolve() / "rollback"
    saved = root / paths._plain(build) / source_hash.lower()
    if saved.resolve() != saved or saved.is_relative_to(paths.out_dir().resolve()):
        raise ValueError("rollback must be separate from generated output and free of links")
    return saved


def _check(saved, source_hash):
    info = json.loads((saved / "rollback.json").read_text(encoding="utf-8"))
    if any(p.is_symlink() for p in (saved / "source.blend", saved / "rollback.json")):
        raise ValueError("linked rollback file")
    if (info["source_sha256"] != source_hash.lower()
            or sha256(saved / "source.blend").lower() != source_hash.lower()):
        raise ValueError(f"rollback source changed in {saved}")
    if not isinstance(info["files"], dict):
        raise ValueError("invalid rollback file list")
    for name, expected in info["files"].items():
        path = saved / paths._plain(name)
        if path.is_symlink() or digest(path) != expected:
            raise ValueError(f"rollback file changed in {saved}: {name}")
    return info


PICTURES = {".png": "PNG", ".gif": "GIF", ".webp": "WEBP"}
INVALID = (ValueError, OSError, TypeError, LookupError, AttributeError, SyntaxError,
           EOFError, Image.DecompressionBombError)


def _picture(path):
    with Image.open(path) as image:
        if image.format != PICTURES[path.suffix.lower()]:
            raise ValueError(f"wrong preview format: {path}")
        for frame in ImageSequence.Iterator(image):
            frame.load()


def _write(path, data):
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        temp = Path(stage) / path.name
        temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        temp.replace(path)


def _dependencies(root, source, info):
    """Snapshot sidecar reads relative to the file that Blender originally opened.
    Even a current sidecar needs an independent check in the restored tree.
    """
    record = inputs.deps_path(source)
    if not record.is_file():
        if record.exists() or record.is_symlink():
            raise ValueError("invalid dependency sidecar")
        return
    copied = root / "source.deps.json"
    shutil.copyfile(record, copied)
    info["files"][copied.name] = digest(copied)
    try:
        reads, problems = inputs.blend_deps(source, build=info["build"])
        data = json.loads(copied.read_text(encoding="utf-8"))
        if (problems or digest(record) != digest(copied)
                or data["blend_sha256"].lower() != info["source_sha256"]):
            raise ValueError("missing or stale external dependencies")
        for name, path in zip(data["images"] + data["libraries"], reads, strict=True):
            if Path(name).anchor or ":" in name or not path.is_file():
                raise ValueError(f"dependency cannot be restored: {name}")
            check = sha256(path).lower()
            target = root / ("dep-" + check)
            if not target.exists():
                shutil.copyfile(path, target)
            if sha256(target).lower() != check:
                raise ValueError(f"dependency changed: {name}")
            info["external_paths"][name] = check
    except (inputs.DepsMismatch, *INVALID) as exc:
        info["problems"].append(str(exc))


def _add_pictures(root, info, pictures, review_key, mode, capture):
    for image, check in pictures:
        if image.suffix.lower() not in PICTURES or image.is_symlink() or digest(image) != check:
            raise ValueError(f"rollback file changed: {image}")
        if info["bound"]:
            _picture(image)
        name = paths._plain(image.name)
        if name in info["files"] and info["files"][name] != check:
            name = check + image.suffix
        target = root / name
        if not target.exists():
            with target.open("xb") as stream, image.open("rb") as original:
                shutil.copyfileobj(original, stream)
        if target.is_symlink() or digest(target) != check:
            raise ValueError(f"rollback file changed: {target}")
        info["files"][name] = check
        if info["bound"]:
            binding = dict(file=name, name=image.name, sha256=check, review_key=review_key,
                           source_sha256=info["source_sha256"], mode=mode, capture=capture)
            if binding not in info["bound_visuals"]:
                info["bound_visuals"].append(binding)


def _context(info):
    """The same blend can read different paths, or different bytes at the same path."""
    if "external_paths" not in info:
        return None  # A legacy archive never proves even an empty inventory.
    inventory = [info["files"].get("source.deps.json"), info["external_paths"], info["problems"]]
    return hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()


def _copies(build, source_hash):
    saved = folder(build, source_hash)
    info = _check(saved, source_hash)
    yield saved, info
    keys = info.get("inventories", [])
    if "external_paths" not in info:
        # Keep the original legacy receipt byte for byte.
        keys = [p.name.removeprefix("inputs-") for p in sorted(saved.glob("inputs-*"))]
    for key in keys:
        path = saved / paths._plain("inputs-" + key)
        if path.resolve() != path:
            raise ValueError("linked rollback inventory")
        other = _check(path, source_hash)
        if _context(other) != key:
            raise ValueError("changed rollback inventory")
        yield path, other


def save(build, source, expected, pictures, *, bound, review_key=None, mode="blender",
         capture=None, original=None, stills=(), require_complete=False):
    """Retain every approval, including different pictures with the same name."""
    saved = folder(build, expected)
    if not bound:
        saved = saved.with_name(saved.name + "-legacy")
    if saved.resolve() != saved or sha256(source).lower() != expected.lower():
        raise ValueError("previous Blender source changed before archival")
    pictures = list(pictures)
    if bound and not pictures and not stills:
        raise ValueError("cannot replace an accepted source without its picture")
    saved.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=saved.parent) as stage:
        draft = Path(stage) / "copy"
        draft.mkdir()
        origin = original or source
        info = dict(build=build, source_sha256=expected.lower(), original=str(origin),
                    files={}, bound=bound, review_key=review_key, bound_visuals=[],
                    dependencies="unverified", external_paths={}, problems=[])
        _dependencies(draft, origin, info)
        if require_complete and info["problems"]:
            raise ValueError("missing or stale external dependencies: " + "; ".join(info["problems"]))
        # Keep the first inventory at the original location for existing archives.
        # Each additional inventory owns its visuals and its own reopen receipt.
        root = saved
        key = _context(info)
        first = _check(root, expected) if root.exists() else None
        old = first
        if first is not None and _context(first) != key:
            saved = root / ("inputs-" + key)
            if saved.resolve() != saved:
                raise ValueError("linked rollback inventory")
            old = _check(saved, expected) if saved.exists() else None
            if old is None and key in first.get("inventories", []):
                raise ValueError("missing rollback inventory")
        if old is not None:
            if old["bound"] is not bound or old["build"] != build or _context(old) != key:
                raise ValueError(f"unexpected rollback at {saved}")
            info = old
            target = saved
        else:
            shutil.copyfile(source, draft / "source.blend")
            target = draft
        before = len(info.setdefault("bound_visuals", [])), len(info["files"])
        _add_pictures(target, info, pictures, review_key, mode, capture)
        _add_pictures(target, info, stills, review_key, "blender", None)
        if target == draft or before != (len(info["bound_visuals"]), len(info["files"])):
            _write(target / "rollback.json", info)
        if target == draft:
            _check(draft, expected)
            draft.rename(saved)
        if saved != root and "external_paths" in first and key not in first.setdefault("inventories", []):
            first["inventories"].append(key)
            _write(root / "rollback.json", first)
        return saved


def _same_build(one, other):
    """Whether two names mean one build. Reviews accepted before builds took their hyphenated
    ids kept the module-style name (`entities.find` reads either)."""
    return str(one).replace("_", "-") == str(other).replace("_", "-")


def previous(build, state, accepted, *, recover=False):
    """Return None once the pair is saved and its hashes match, or with no acceptance.
    Only unbound recovery returns a path."""
    record = state.get("accepted")
    if not record:
        if accepted.exists():
            raise ValueError("previous acceptance has no review state")
        return
    manifest_file = accepted / "manifest.json"
    if not manifest_file.is_file() or manifest_file.is_symlink():
        raise ValueError("missing or linked previous acceptance manifest")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if (digest(manifest_file) != record["manifest_sha256"]
            or not _same_build(manifest["build"], build)
            or manifest["key"] != record["review_key"]
            or manifest["source_sha256"] != record["source_sha256"]):
        raise ValueError("previous acceptance does not match its manifest")
    source = paths.resolve(paths.record_base(build), state["accepted_source"]).resolve()
    if not paths.within(source, paths.asset_dir(build)) or source.suffix.lower() != ".blend":
        raise ValueError("previous source outside the build bundle")
    try:
        _pair(build, accepted, record, source, manifest)
    except (*INVALID, RuntimeError) as exc:
        reason = str(exc)
        saved = _unbound(build, accepted, record, source, reason, write=recover)
        if saved:
            return saved
        raise ValueError(f"Cannot verify previous rollback: {exc}. Recover the original pair "
                         f"or inspect forge storage --archive-unbound {build}") from exc


def _unbound(build, accepted, record, source, reason, *, write):
    """An explicit exception covers only this exact set of surviving files."""
    from .promote import PREVIEWS
    base = folder(build, record["source_sha256"])
    if not write and not base.parent.exists():
        return None
    items = {}
    for path in accepted.iterdir():
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"unexpected acceptance entry: {path}")
        items["accepted/" + path.name] = path
    missing = []
    for path in (source, inputs.deps_path(source), *(source.parent / n for n in PREVIEWS)):
        if path.resolve() != path:
            raise ValueError(f"linked recovery file: {path}")
        if path.is_file():
            items["current/" + path.name] = path
        elif path.exists():
            raise ValueError(f"unexpected recovery entry: {path}")
        else:
            missing.append(path.name)
    hashes = {name: digest(path) for name, path in items.items()}
    info = dict(bound=False, build=build, accepted=record, source=str(source),
                files=hashes, absent=missing, problem=reason)
    data = json.dumps(info, sort_keys=True, indent=2).encode()
    saved = base.with_name("unbound-" + hashlib.sha256(data).hexdigest())
    if saved.resolve() != saved:
        raise ValueError("linked recovery directory")

    def check(root):
        for name, expected in hashes.items():
            path = root / name
            if path.resolve() != path or digest(path) != expected:
                raise ValueError(f"changed recovery file: {path}")
        receipt = root / "unbound.json"
        if receipt.resolve() != receipt or receipt.read_bytes() != data:
            raise ValueError("changed recovery record")

    if not saved.exists():
        if not write:
            return None
        saved.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=saved.parent) as stage:
            draft = Path(stage).resolve() / "copy"
            draft.mkdir()
            for name, path in items.items():
                (draft / name).parent.mkdir(exist_ok=True)
                shutil.copyfile(path, draft / name)
            (draft / "unbound.json").write_bytes(data)
            check(draft)
            draft.rename(saved)
    check(saved)
    return saved


def archive_unbound(build):
    from .review_gate import read_state
    return previous(build, read_state(build), paths.accepted_dir(build), recover=True)


def _pair(build, accepted, record, source, manifest):
    from .promote import ACCEPTED_FILES, CAPTURE_MODES, INGAME, PREVIEWS, _seal
    pictures = []
    receipt = None
    sha = record["source_sha256"]
    if (accepted / INGAME).is_file():
        receipt = json.loads((accepted / INGAME).read_text(encoding="utf-8"))
        if (receipt.get("receipt_sha256") != _seal(receipt)
                or receipt.get("manifest_digest") != record["manifest_sha256"]
                or receipt.get("candidate_digest") != record["source_sha256"]
                or receipt.get("review_key") != record["review_key"]):
            raise ValueError("previous preview is not bound to the accepted source")
        for name, expected in receipt["files"].items():
            if name not in PREVIEWS:
                raise ValueError("unexpected preview name")
            path = accepted / name
            if not path.is_file():
                path = source.parent / name
                # A sibling can own this name now. Only use our exact prior binding.
                if folder(build, sha).exists() and (not path.is_file() or digest(path) != expected):
                    path = next((saved / paths._plain(v["file"])
                                 for saved, old in _copies(build, sha)
                                 for v in old.get("bound_visuals", [])
                                 if v["capture"] == receipt and v["name"] == name
                                 and v["sha256"] == expected), path)
            pictures.append((path, expected))
        if not _same_build(receipt.get("build"), build) or receipt.get("mode") not in CAPTURE_MODES:
            raise ValueError("unexpected preview build or mode")
        if not pictures:
            raise ValueError("empty preview receipt")
    visuals = _visuals(manifest)
    for path in accepted.iterdir():
        if (path.suffix.lower() in PICTURES and path.name not in visuals
                and (not receipt or path.name not in receipt["files"])):
            raise ValueError(f"unbound acceptance picture: {path.name}")
    stills = [(accepted / name, check) for name, check in visuals.items()
              if name in ACCEPTED_FILES or (accepted / name).is_file()]
    saved = save(build, source, sha, pictures, bound=True, review_key=record["review_key"],
                 mode=receipt["mode"] if receipt else "blender", capture=receipt, stills=stills,
                 original=_origin(build, source, manifest), require_complete=True)
    info = _check(saved, sha)
    # Accepting a new model needs the saved bytes to match, never a fresh render of the old one:
    # renders vary slightly from run to run. Clearing old reviews still needs one (`evidence`).
    _inventory(saved, info)


def _origin(build, source, manifest):
    if manifest.get("candidate") and not inputs.deps_path(source).exists():
        candidate = paths.resolve(paths.record_base(build), manifest["candidate"]).resolve()
        if (paths.within(candidate, paths.asset_dir(build)) and candidate.is_file()
                and sha256(candidate).lower() == manifest["source_sha256"].lower()):
            return candidate
    return source


def _visuals(manifest):
    return {name: check for name, check in manifest["content_sha256"].items()
            if Path(name).suffix.lower() in PICTURES and name == Path(name).name}


def verify_render(reference, rendered, *, mode="blender", rendered_mode="blender",
                  deterministic=True, calibration=None):
    """Compare decoded RGBA pixels on every frame. For noise, the maximum channel
    error must be measured against the reference on at least two clean repeats.
    """
    if mode != "blender" or rendered_mode != "blender":
        return False
    try:
        limit = 0
        if not deterministic:
            errors = calibration["clean_max_errors"]
            limit = calibration["max_channel_error"]
            if (len(errors) < 2 or type(limit) is not int or not 0 <= limit < 255
                    or any(type(n) is not int or n < 0 for n in errors) or max(errors) != limit
                    or calibration["reference_sha256"] != digest(reference)):
                return False
        with Image.open(reference) as left, Image.open(rendered) as right:
            if left.size != right.size or left.n_frames != right.n_frames:
                return False
            for index in range(left.n_frames):
                left.seek(index)
                right.seek(index)
                delta = ImageChops.difference(left.convert("RGBA"), right.convert("RGBA"))
                if any(high > limit for low, high in delta.getextrema()):
                    return False
        return True
    except INVALID:
        return False


def _inventory(saved, info):
    external = info.get("external_paths")
    if not isinstance(external, dict) or info["problems"]:
        raise ValueError("incomplete external dependencies")
    if "source.deps.json" in info["files"]:
        data = json.loads((saved / "source.deps.json").read_text(encoding="utf-8"))
        if (data["blend_sha256"].lower() != info["source_sha256"]
                or set(data["libraries"] + data["images"]) != set(external)):
            raise ValueError("stale dependency inventory")
    elif external:
        raise ValueError("missing dependency inventory")
    for name, check in external.items():
        if (not name or Path(name).anchor or ":" in name
                or not re.fullmatch("[0-9a-f]{64}", check)):
            raise ValueError("invalid dependency record")
        path = saved / ("dep-" + check)
        if path.resolve() != path or sha256(path).lower() != check:
            raise ValueError(f"changed dependency: {name}")
    return external


def _bound(visual, info):
    """A game preview requires its own sealed capture and staged frame evidence."""
    from .promote import CAPTURE_MODES, _seal
    capture = visual["capture"]
    if (visual["source_sha256"] != info["source_sha256"]
            or info["files"][visual["file"]] != visual["sha256"]
            or visual["mode"] not in CAPTURE_MODES):
        return False
    if capture is None:
        return visual["mode"] == "blender"
    if (not _same_build(capture["build"], info["build"]) or capture["review_key"] != visual["review_key"]
            or capture["candidate_digest"].lower() != info["source_sha256"]
            or capture["mode"] != visual["mode"] or capture["receipt_sha256"] != _seal(capture)
            or capture["files"][visual["name"]] != visual["sha256"]):
        return False
    return (visual["mode"] == "blender" or
            bool(capture["proof"]["frame_digests"] and capture["proof"]["staged_sha256"]
                 and capture["sheet_digests"] and capture["input_sha256"]))


def _evidence(build, source_hash, saved, info):
    """Recheck the stored bytes and the binding of the successful isolated render."""
    external = _inventory(saved, info)
    proof_file = saved / "reopen.json"
    if proof_file.resolve() != proof_file or digest(proof_file) != info["reopen_sha256"]:
        raise ValueError("changed reopen receipt")
    proof = json.loads(proof_file.read_text(encoding="utf-8"))
    status = "verified-complete" if external else "verified-empty"
    visuals = info["bound_visuals"]
    if (info["bound"] is not True or info["build"] != build or not visuals
            or info["dependencies"] != status or proof["dependencies_status"] != status
            or proof["source_sha256"] != source_hash.lower() or proof["build"] != build
            or proof["external_paths"] != sorted(external) or proof["digests"] != external
            or not proof["blender_version"] or not proof["renderer"] or not proof["render_settings"]
            or not proof["comparisons"] or not all(v in visuals for v in proof["comparisons"])):
        raise ValueError("incomplete restore evidence")
    for visual in visuals:
        if not _bound(visual, info):
            raise ValueError("unbound visual")
        _picture(saved / visual["file"])
    return dict(bound_visuals=visuals, dependencies_status=status, comparisons=proof["comparisons"])


def evidence(build, source_hash):
    """Retirement needs intact evidence across all inventories for these bytes."""
    result = dict(bound_visuals=[], comparisons=[], dependencies_status="verified-empty")
    for saved, info in _copies(build, source_hash):
        proof = _evidence(build, source_hash, saved, info)
        for field in ("bound_visuals", "comparisons"):
            result[field].extend(proof[field])
        if proof["dependencies_status"] == "verified-complete":
            result["dependencies_status"] = "verified-complete"
    return result


def verified(build, source_hash):
    try:
        evidence(build, source_hash)
        return True
    except INVALID:
        return False


def _stage_build(build, root):
    """run.py requires the copy inside its bundle. Stage code and config only."""
    from . import entities
    content = paths.content_root()
    bundle = paths.asset_dir(build)
    destination = root / bundle.relative_to(content)
    destination.mkdir(parents=True)
    shutil.copyfile(content / paths.CONTENT_MANIFEST, root / paths.CONTENT_MANIFEST)
    shutil.copyfile(paths.review_config(build), destination / "review.json")
    config = paths.review_data(build)
    code = entities.source_files(build)
    if config.get("class") == "item":
        style = bundle.parent / "style.json"
        if style.is_file():
            shutil.copyfile(style, destination.parent / style.name)
        # The packer loads the reference declaration to find its scale receipt.
        reference = entities.load(build).ITEM.scale_as
        if reference:
            code.extend(entities.source_files(reference))
    refs = (paths.resolve(bundle, name).resolve()
            for name in (config["brief"], *config.get("design_references", [])))
    for path in (*refs, *code, *(bundle.parent / "_shared").rglob("*.py")):
        if not path.is_relative_to(content) or path.suffix.lower() == ".blend":
            continue
        target = root / path.relative_to(content)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    return destination


def _item_settings(manifest):
    checks = manifest["checks"]
    if (manifest.get("stage") != "full" or checks["item-strip"] != "PASS"
            or checks["item-fit"] not in ("PASS", "NOT-ENFORCED") or checks["library"] != "PASS"
            or not manifest["camera"] or not manifest["framing"]):
        raise ValueError("incomplete item review")
    return dict(samples=128, camera=manifest["camera"], framing=manifest["framing"])


def _render_item(build, source, output, manifest):
    """Pack the restored poses just as item_review does. Acceptance keeps the board."""
    from . import item, item_review
    spec = item_review._spec(build)
    raw = output / "raw"
    item_review._render(build, source, manifest["source_sha256"], raw, output)
    folder = item.output_dir(raw, spec)
    receipt = json.loads((folder / item.RECEIPT).read_text(encoding="utf-8"))
    settings = dict(samples=receipt["samples"], camera=receipt["camera"],
                    framing={name: row["framing"] for name, row in receipt["poses"].items()})
    if receipt["checks"]["item-strip"] or receipt["checks"]["item-fit"].get("problem"):
        raise ValueError("restored item failed its pack checks")
    return dict(blender_version=receipt["blender"], renderer="CYCLES", mode="blender",
                render_settings=settings, file=folder / item.BOARD)


def _render(build, source, output, manifest, *, external=False):
    """Replay the packet's review frames with the same Forge render settings."""
    from . import review_packet, setup, workflow
    item = manifest.get("class") == "item"
    if not item:
        spec = review_packet.entities.load(build).SPEC
        settings = manifest["render_setup"]
        indices = sorted({int(key.rsplit("-", 1)[1]) for key in manifest["samples"]})
        if (settings["samples"] != 128 or settings["shadow_opacity"] != 1.0 or not indices
                or (spec.max_frames > 1 and len(indices) < 2)
                or any(i < 0 or i >= spec.max_frames for i in indices)):
            raise ValueError("unsupported render settings or incomplete motion samples")
    key = manifest["source_sha256"]
    variable = paths.ROOTS["content"]
    staged = str(output.parent / "content")
    if external and not item:
        # Full approval rejects external reads by design. Only compare the frames.
        review_packet._render_frames(build, spec, source, key, output / "raw", indices, env={variable: staged},
                                     what="rollback render")
    else:
        previous_root = os.environ.get(variable)
        try:
            os.environ[variable] = staged
            if item:
                return _render_item(build, source, output, manifest)
            if not review_packet._render(build, spec, source, key, output, indices):
                raise ValueError("restored render failed")
        finally:
            if previous_root is None:
                os.environ.pop(variable, None)
            else:
                os.environ[variable] = previous_root
    if review_packet._runtime_render_setup(spec, output, key) != settings["runtime"]:
        raise ValueError("restored Blender settings changed")
    if review_packet._images(spec, output, indices) != manifest["samples"]:
        raise ValueError("restored render frames changed")
    version = workflow.rendered_blender_version(spec, output / "raw")
    if not version:
        parts = setup.blender_version(review_packet._blender())
        if not parts:
            raise ValueError("unknown Blender version")
        version = ".".join(map(str, parts))
    name = "states.png" if len(manifest["samples"]) > 1 else "game.png"
    return dict(blender_version=version, renderer="CYCLES", mode="blender",
                render_settings=settings, file=output / name)


def reopen(build, source_hash, manifest, *, render=None, deterministic=True, calibration=None):
    """Restore only archived bytes. Require Blender to see exactly the staged reads."""
    matches = [saved for saved, info in _copies(build, source_hash)
               if "external_paths" in info and any(v["review_key"] == manifest["key"]
                                                   for v in info["bound_visuals"])]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous rollback inventory for review")
    return _reopen(build, source_hash, manifest, matches[0], render=render,
                   deterministic=deterministic, calibration=calibration)


def _reopen(build, source_hash, manifest, saved, *, render=None, deterministic=True,
            calibration=None):
    from . import library_assets
    info = _check(saved, source_hash)
    if (info["build"] != build or not _same_build(manifest["build"], build) or not info["bound"]
            or manifest["source_sha256"].lower() != source_hash.lower()):
        raise ValueError("wrong rollback source")
    external = _inventory(saved, info)
    try:
        comparisons = _evidence(build, source_hash, saved, info)["comparisons"]
    except INVALID:
        comparisons = []
    # A failed retry must not leave a previous success in force.
    if info.get("dependencies") != "unverified":
        info["dependencies"] = "unverified"
        _write(saved / "rollback.json", info)
    with tempfile.TemporaryDirectory(prefix="forge-restore-") as stage:
        root = Path(stage).resolve()
        bundle = _stage_build(build, root / "content") if render is None else root
        scene = bundle / "scene"
        depth = max((Path(name).parts.count("..") for name in external), default=0)
        source = scene.joinpath(*(["d"] * depth), "source.blend")
        source.parent.mkdir(parents=True)
        shutil.copyfile(saved / "source.blend", source)
        expected = {}
        for name, check in external.items():
            target = (source.parent / name).resolve()
            if not target.is_relative_to(scene) or target.exists():
                raise ValueError(f"unsafe dependency path: {name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(saved / ("dep-" + check), target)
            expected[target] = check
        path = str(source)
        reads = library_assets.run_blender("rollback", {"blends": [path]})[path]["external_paths"]
        if not isinstance(reads, list) or {Path(p).resolve() for p in reads} != set(expected):
            raise ValueError(f"keep the original and its external dependencies. Copy saved in {saved}")
        output = root / "render"
        output.mkdir()
        settings = (_item_settings(manifest) if manifest.get("class") == "item"
                    else manifest["render_setup"])
        result = (_render(build, source, output, manifest, external=bool(external)) if render is None
                  else render(build, source, output, manifest))
        if (not result["blender_version"] or not result["renderer"] or not result["render_settings"]
                or result["render_settings"] != settings):
            raise ValueError("missing or mismatched render settings")
        if not result["file"].resolve(strict=True).is_relative_to(output):
            raise ValueError("render outside the isolated output")
        visual = next((v for v in info["bound_visuals"] if v["review_key"] == manifest["key"]
                       and v["name"] == result["file"].name and v["mode"] == result["mode"]
                       and _bound(v, info) and (v["mode"] != "blender"
                       or v["sha256"] == manifest["content_sha256"].get(v["name"]))), None)
        if not visual or not verify_render(saved / visual["file"], result["file"],
                mode=visual["mode"], rendered_mode=result["mode"], deterministic=deterministic,
                calibration=calibration):
            raise ValueError("held: no matching calibrated render")
        if (sha256(source).lower() != source_hash.lower()
                or any(sha256(p).lower() != check for p, check in expected.items())
                or _check(saved, source_hash) != info or _inventory(saved, info) != external):
            raise ValueError("rollback changed during reopen")
    status = "verified-complete" if external else "verified-empty"
    if visual not in comparisons:
        comparisons.append(visual)
    proof = dict(build=build, source_sha256=source_hash.lower(), external_paths=sorted(external),
                 digests=external, dependencies_status=status, blender_version=result["blender_version"],
                 renderer=result["renderer"], render_settings=result["render_settings"],
                 comparisons=comparisons, deterministic=deterministic, calibration=calibration)
    _write(saved / "reopen.json", proof)
    info.update(dependencies=status, reopen_sha256=digest(saved / "reopen.json"))
    _write(saved / "rollback.json", info)
    _evidence(build, source_hash, saved, _check(saved, source_hash))
    return saved


def packet_evidence(packet):
    """Validate every attempt against its own request, source and pictures."""
    def local(name):
        path = packet / paths._plain(name)
        if not path.is_file() or path.resolve() != path:
            raise ValueError(f"missing or linked packet file: {name}")
        return path

    manifest = local("manifest.json")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    request = json.loads(local("native-review-request.json").read_text(encoding="utf-8"))
    if (request["manifest_sha256"] != digest(manifest) or request["review_key"] != data["key"]
            or data["asset_id"] != packet.parent.parent.name):
        raise ValueError("review request does not match the packet")
    source = local("source.blend")
    if sha256(source).lower() != data["source_sha256"].lower():
        raise ValueError("review source changed")
    visuals = _visuals(data)
    if not visuals or any(p.name not in visuals for p in packet.iterdir() if p.suffix.lower() in PICTURES):
        raise ValueError("missing or unbound review picture")
    for name, check in data["content_sha256"].items():
        path = packet / name
        if (not path.is_relative_to(packet) or path.resolve() != path or digest(path) != check):
            raise ValueError(f"missing or changed review picture: {name}")
    return data, source, [(local(name), check) for name, check in visuals.items()]


def from_packet(packet, *, deterministic=True, calibration=None):
    """Archive a named packet and compare an isolated render with its review."""
    root = paths.out_dir().resolve()
    packet = packet.resolve(strict=True)
    if (not packet.is_relative_to(root) or len(packet.relative_to(root).parts) != 3
            or packet.parent.name != "review"):
        raise ValueError("choose an existing Forge review attempt inside the output folder")
    data, source, pictures = packet_evidence(packet)
    build, key = data["build"], data["source_sha256"]
    saved = save(build, source, key, pictures, bound=True, review_key=data["key"],
                 original=_origin(build, source, data))
    return _reopen(build, key, data, saved, deterministic=deterministic, calibration=calibration)

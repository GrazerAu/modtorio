"""Save a previous Blender source and its visual before acceptance or promotion replaces them."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
import shutil
import tempfile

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


def save(build, source, expected, pictures, *, bound, review_key=None):
    """Keep one copy per source. Never overwrite a corrupt or partial archive."""
    saved = folder(build, expected)
    if not bound and not saved.exists():
        saved = saved.with_name(saved.name + "-legacy")
    if saved.exists():
        info = _check(saved, expected)
        if bound and (not info["bound"] or not any(n.endswith((".webp", ".gif", ".png")) for n in info["files"])):
            raise ValueError(f"unverified rollback already exists at {saved}")
        return saved
    if sha256(source).lower() != expected.lower():
        raise ValueError("previous Blender source changed before archival")
    saved.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=saved.parent) as stage:
        draft = Path(stage) / "copy"
        draft.mkdir()
        shutil.copyfile(source, draft / "source.blend")
        files = {}
        for image, check in pictures:
            shutil.copyfile(image, draft / image.name)
            files[image.name] = check
        if bound and not files:
            raise ValueError("cannot replace an accepted source without its picture")
        deps = inputs.deps_path(source)
        problems = []
        dependencies = "unverified"
        if deps.is_file():
            files["source.deps.json"] = digest(deps)
            shutil.copyfile(deps, draft / "source.deps.json")
            try:
                reads, problems = inputs.blend_deps(source, build=build)
                dependencies = "missing" if problems else "external" if reads else "none recorded"
            except inputs.DepsMismatch as exc:
                problems = [str(exc)]
                dependencies = "stale"
        info = dict(build=build, source_sha256=expected.lower(), original=str(source),
                   files=files, bound=bound, review_key=review_key,
                   dependencies=dependencies, problems=problems)
        (draft / "rollback.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        _check(draft, expected)
        draft.rename(saved)
    return saved


def previous(build, state, accepted, *, recover=False):
    """Archive before the old acceptance and its capture receipt are replaced."""
    record = state.get("accepted")
    if not record:
        if accepted.exists():
            raise ValueError("previous acceptance has no review state")
        return
    manifest_file = accepted / "manifest.json"
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    if (digest(manifest_file) != record["manifest_sha256"] or manifest["build"] != build
            or manifest["key"] != record["review_key"]
            or manifest["source_sha256"] != record["source_sha256"]):
        raise ValueError("previous acceptance does not match its manifest")
    source = paths.resolve(paths.record_base(build), state["accepted_source"]).resolve()
    if not paths.within(source, paths.asset_dir(build)) or source.suffix.lower() != ".blend":
        raise ValueError("previous source outside the build bundle")
    existing = folder(build, record["source_sha256"])
    if existing.exists():
        info = _check(existing, record["source_sha256"])
        if info["bound"] and any(n.endswith((".webp", ".gif", ".png")) for n in info["files"]):
            return
        raise ValueError(f"previous rollback has no bound picture: {existing}")
    try:
        _pair(build, accepted, record, source, manifest)
    except (ValueError, KeyError, FileNotFoundError, TypeError) as exc:
        reason = str(exc)
        saved = _unbound(build, accepted, record, source, reason, write=recover)
        if saved:
            return saved
        raise ValueError(f"{exc}. Recover the original pair or inspect forge storage "
                             f"--archive-unbound {build}") from exc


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
    from .promote import INGAME, PREVIEWS, _seal
    pictures = []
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
            pictures.append((path if path.is_file() else source.parent / name, expected))
    if not pictures:
        for name in ("game.png", "detail.png"):
            if name in manifest.get("content_sha256", {}) and (accepted / name).is_file():
                pictures.append((accepted / name, manifest["content_sha256"][name]))
                break
    for picture, expected in pictures:
        if digest(picture) != expected:
            raise ValueError(f"rollback file changed: {picture}")
    save(build, source, record["source_sha256"], pictures, bound=True, review_key=record["review_key"])


def verified(build, source_hash):
    """Retirement needs both a bound picture and a successful standalone reopen."""
    saved = folder(build, source_hash)
    try:
        info = _check(saved, source_hash)
        proof = json.loads((saved / "reopen.json").read_text(encoding="utf-8"))
        return (info["bound"] is True and info["build"] == build
                and any(name.endswith((".webp", ".gif", ".png")) for name in info["files"])
                and info["dependencies"] in ("unverified", "none recorded")
                and proof == {"source_sha256": source_hash.lower(), "external_paths": []})
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        return False


def from_packet(packet):
    """Save a compact copy from a named packet and check its dependencies in Blender."""
    from . import library_assets
    root = paths.out_dir().resolve()
    packet = packet.resolve(strict=True)
    if (not packet.is_relative_to(root) or len(packet.relative_to(root).parts) != 3
            or packet.parent.name != "review"):
        raise ValueError("choose an existing Forge review attempt inside the output folder")
    def local(name):
        path = packet / name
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
    build, key = data["build"], data["source_sha256"]
    pictures = data["content_sha256"]
    visual = next((n for n in ("loop.webp", "loop.gif", "game.png", "board.png", "detail.png",
                                "clay-loop.webp", "clay-loop.gif",
                               "clay-strip.png") if n in pictures), None)
    if not visual or digest(local(visual)) != pictures[visual]:
        raise ValueError("no intact review GIF or image")
    if sha256(source).lower() != key.lower():
        raise ValueError("review source changed")
    saved = save(build, source, key, [(local(visual), pictures[visual])],
                 bound=True, review_key=data["key"])
    if not verified(build, key):
        path = str(saved / "source.blend")
        info = _check(saved, key)
        reads = library_assets.run_blender("rollback", {"blends": [path]})[path]
        if reads["external_paths"] or info["dependencies"] not in ("unverified", "none recorded"):
            raise ValueError(f"keep the original and its external dependencies. Copy saved in {saved}")
        _check(saved, key)
        proof = dict(source_sha256=key.lower(), external_paths=[])
        with (saved / "reopen.json").open("x", encoding="utf-8") as stream:
            json.dump(proof, stream)
    return saved

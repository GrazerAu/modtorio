"""`forge migrate --wave 1`: the forge-v3 bundle cleanup (SPEC 6.3, `D8: A`). Dry run by default.

    python scripts/forge.py migrate --wave 1 [--apply] [--only <project/bundle> ...] [--json]
    python scripts/migrate_v3.py --wave 1 [--apply] [--content DIR] [--only ...] [--json]

Every registered bundle of the content root (`forge.paths.content_root()`, a
`<project>/<bundle>/builds/` folder) is found at run time; no bundle list or count is held here.
Each build's review state is read without importing the build: its adapter's one
`expected_sha256` literal is the pin, the call holding it names the master.

A bundle is skipped, and reported, when any of these holds (the pre-flight guards):

- a build has an accepted review whose candidate digest is not the pinned master digest
  (accepted but not promoted);
- `git status` reports a change or an untracked file inside it (only when the content root is in
  a git work tree; read-only, no optional locks);
- a build's state, pin or master cannot be verified (a pin that is not one literal, master bytes
  that differ from the pin, an unreadable state, an interrupted acceptance);
- no build of it is promoted.

In an eligible bundle (clean, every reviewed build promoted) Wave 1:

1. backfills an unset `review.json` `asset_class` from the bundle's `packet.json` only (an item
   review.json takes none: `forge.item_review.CONFIG_KEYS`);
2. strips `construction_parts` when it is exactly the placeholder `forge new` wrote before
   `D2: A` (`PLACEHOLDER_PARTS`), or exactly what `forge.construction.default_parts` declares for
   the master's scene, read in Blender, in a bundle of one build;
3. removes `candidate/*.blend` (and each one's `<stem>.deps.json`) and `*.blend1` / `*.blend2`
   files last saved no later than the bundle's oldest pinned master. Every candidate saved after
   it is work in progress and stays (the newest is reported), as does the candidate a promoted
   review accepted, any file a review state names, and every review snapshot
   (`.*.review-<hash>-<pid>.blend`) whose process still runs; one whose process ended goes.
   When a build of the bundle has no pinned master on disk, its work in progress cannot be
   dated, so no candidate or backup of that bundle goes;
4. slims each promoted build's `review/accepted/`: `raw/`, `parts/` and `blender.log` go, and
   `source.blend` goes once its bytes are the accepted and pinned digest, after the state's
   `accepted_source` is pointed at the master. `manifest.json` is never written; its SHA-256 is
   checked before and after. Every other file stays (unlisted ones are reported).

Only working-tree files are touched; git history is never read or rewritten. `--apply` re-checks
each precondition just before its action. A symbolic link or NTFS junction at, above (inside the
bundle) or under an action's path is never followed or removed: the action is refused.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import convert, entities, paths  # noqa: E402
from forge.hashing import file_sha256 as digest  # noqa: E402

WAVES = (1,)
KEEP_ACCEPTED = frozenset({"manifest.json", "native-review-request.json", "game.png",
                           "detail.png", "context.png", "ingame.json", "owner-acceptance.json",
                           "native-capture.json"})
"""The accepted files the slim allowlist keeps (SPEC 6.2), with `KEEP_PATTERNS`."""
KEEP_PATTERNS = ("preview-*.webp", "preview-*.gif", "preview-*.png", "*-acceptance.json")
DROP_DIRS = ("raw", "parts")
DROP_FILES = ("blender.log",)
ACCEPTED_SOURCE = "source.blend"
BACKUPS = ("*.blend1", "*.blend2")
INTERRUPTED = ("accepted.next", "accepted.old")
PLACEHOLDER_PARTS = [{"id": "body", "kind": "solid",
                      "manufacture": "replace with how this part is made", "objects": ["Body"]}]
"""The `construction_parts` stub `forge new` wrote before `D2: A`; its placeholder text means no
one declared it, so the scene's default parts replace it."""

# Skip reasons, in report order.
UNPROMOTED = "accepted-unpromoted"
DIRTY = "dirty"
UNVERIFIABLE = "unverifiable"
NOT_PROMOTED = "not-promoted"
REASONS = (UNPROMOTED, DIRTY, UNVERIFIABLE, NOT_PROMOTED)


@dataclass
class BuildRow:
    id: str
    status: str
    detail: str | None = None
    state_path: Path | None = None
    accepted_dir: Path | None = None
    master: Path | None = None
    pin: str | None = None
    state: dict | None = None


@dataclass
class Bundle:
    path: Path
    rel: str
    builds: list[BuildRow] = field(default_factory=list)
    skipped: dict[str, list[str]] = field(default_factory=dict)
    actions: list[dict] = field(default_factory=list)
    preserved: list[dict] = field(default_factory=list)
    kept: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ----------------------------------------------------------------------------- discovery


def _pin(adapter: Path, bundle: Path) -> tuple[Path | None, str | None, str | None]:
    """`(master, pin, problem)` read statically from a build adapter: the one `expected_sha256`
    literal (`forge.convert.PIN`) and the `path` its call names, inside the bundle."""
    if adapter.is_dir():
        return None, None, "a package build has no single adapter pin"
    data = adapter.read_bytes()
    literals = {match.group(2).decode().upper() for match in convert.PIN.finditer(data)}
    if not literals:
        return None, None, None
    if len(literals) > 1:
        return None, None, "the adapter holds several different pins"
    sha = literals.pop()
    try:
        tree = ast.parse(data)
    except SyntaxError as exc:
        return None, sha, f"the adapter does not parse: {exc}"
    constants = {target.id: node.value.value for node in tree.body if isinstance(node, ast.Assign)
                 and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                 for target in node.targets if isinstance(target, ast.Name)}
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        keywords = {k.arg: k.value for k in node.keywords if k.arg}
        positional = convert._callee(node.func) == "BlendSource"
        value = keywords.get("expected_sha256") or (
            node.args[1] if positional and len(node.args) > 1 else None)
        if not (isinstance(value, ast.Constant) and isinstance(value.value, str)
                and value.value.upper() == sha):
            continue
        where = keywords.get("path") or (node.args[0] if positional and node.args else None)
        if isinstance(where, ast.Constant) and isinstance(where.value, str):
            names.add(where.value)
        elif isinstance(where, ast.Name) and where.id in constants:
            names.add(constants[where.id])
        else:
            names.add(None)
    if len(names) != 1 or None in names:
        return None, sha, "the pin's path is not one string constant"
    master = (bundle / names.pop()).resolve()
    if not paths.within(master, bundle):
        return None, sha, "the pinned master is outside the bundle"
    return master, sha, None


def _slot(build: entities.Build) -> tuple[Path, Path]:
    """The build's review state file and accepted folder, as `forge.paths.review_state` and
    `accepted_dir` place them, without rescanning the build index."""
    bundle = build.bundle
    if build.id == bundle.name:
        return bundle / "review-state.json", bundle / "review" / "accepted"
    slot = bundle / "review" / build.id
    return slot / "state.json", slot / "accepted"


def _classify(build: entities.Build, sha_cache: dict) -> BuildRow:
    state_path, accepted_dir = _slot(build)
    master, pin, problem = _pin(build.path, build.bundle)
    row = BuildRow(build.id, "unreviewed", state_path=state_path, accepted_dir=accepted_dir,
                   master=master, pin=pin)
    if not state_path.is_file():
        if problem:
            row.detail = problem
        return row
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as exc:
        row.status, row.detail = "invalid-state", f"unreadable review state: {exc}"
        return row
    row.state = state
    accepted = state.get("accepted")
    if not accepted:
        return row
    # A review names its build by id or by its module-style name, as `forge promote` was given.
    if (not isinstance(accepted, dict)
            or str(accepted.get("build") or "").replace("_", "-") != build.id.replace("_", "-")):
        row.status, row.detail = "invalid-state", "the accepted record names another build"
        return row
    accepted_sha = str(accepted.get("source_sha256") or "").upper()
    if pin is None:
        row.status, row.detail = "unresolved", problem or "no pin literal in the adapter"
        return row
    if accepted_sha != pin:
        row.status = UNPROMOTED
        row.detail = f"accepted {accepted_sha[:12]} is not the pinned master {pin[:12]}"
        return row
    if problem:
        row.status, row.detail = "unresolved", problem
        return row
    if master is None or not master.is_file():
        row.status, row.detail = "master-drift", "the pinned master is missing"
        return row
    if master not in sha_cache:
        sha_cache[master] = convert._sha256(master)
    if sha_cache[master] != pin:
        row.status, row.detail = "master-drift", "the master's bytes are not its pin"
        return row
    row.status = "promoted"
    return row


def discover(content: Path, only: tuple[str, ...] = ()) -> list[Bundle]:
    """Every bundle of the content root holding a build, with its builds classified."""
    content = content.resolve()
    by_bundle: dict[Path, list[entities.Build]] = {}
    for build in entities.index().values():
        if build.bundle is None or not paths.within(build.bundle, content):
            continue
        by_bundle.setdefault(build.bundle.resolve(), []).append(build)
    wanted = set(only)
    cache: dict = {}
    bundles = []
    for folder in sorted(by_bundle):
        rel = folder.relative_to(content).as_posix()
        if wanted and rel not in wanted and folder.name not in wanted:
            continue
        bundle = Bundle(folder, rel)
        bundle.builds = [_classify(b, cache) for b in sorted(by_bundle[folder], key=lambda b: b.id)]
        bundles.append(bundle)
    return bundles


# ----------------------------------------------------------------------------- guards


def _guard(bundle: Bundle, changed: list[Path] | None) -> None:
    for row in bundle.builds:
        if row.status == UNPROMOTED:
            bundle.skipped.setdefault(UNPROMOTED, []).append(f"{row.id}: {row.detail}")
        elif row.status in ("invalid-state", "unresolved", "master-drift"):
            bundle.skipped.setdefault(UNVERIFIABLE, []).append(f"{row.id}: {row.detail}")
        if row.accepted_dir is not None:
            for name in INTERRUPTED:
                if (row.accepted_dir.parent / name).exists():
                    bundle.skipped.setdefault(UNVERIFIABLE, []).append(
                        f"{row.id}: interrupted acceptance ({name}) needs recovery")
    if changed is not None:
        hits = convert.dirty(bundle.path, changed)
        if hits:
            bundle.skipped[DIRTY] = hits
    if not any(row.status == "promoted" for row in bundle.builds) and not bundle.skipped:
        bundle.skipped[NOT_PROMOTED] = ["no build of this bundle is promoted"]


# ---------------------------------------------------------------------------- planning


def _is_link(path: Path) -> bool:
    """Whether `path` is a symbolic link or an NTFS junction. Python 3.12's `Path.is_symlink`
    misses a junction, and `os.walk(followlinks=False)` descends into one."""
    path = Path(path)
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def _entries(folder: Path):
    """`(path, kind)` for everything under `folder`, `kind` one of `link`, `dir`, `file`; a link
    or junction is reported and never descended into."""
    stack = [Path(folder)]
    while stack:
        with os.scandir(stack.pop()) as found:
            for entry in found:
                path = Path(entry.path)
                if _is_link(path):
                    yield path, "link"
                elif entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                    yield path, "dir"
                else:
                    yield path, "file"


def _links(path: Path, root: Path) -> list[Path]:
    """Every link or junction at `path`, at a folder between `root` and it, or (for a folder)
    anywhere under it. A path not lexically under `root` is itself returned."""
    path, root = Path(path), Path(root)
    if not path.is_relative_to(root):
        return [path]
    parts = path.relative_to(root).parts
    found = [root.joinpath(*parts[:n]) for n in range(1, len(parts) + 1)
             if _is_link(root.joinpath(*parts[:n]))]
    if not found and path.is_dir():
        found = [p for p, kind in _entries(path) if kind == "link"]
    return found


def _size(path: Path) -> tuple[int, int]:
    """`(files, bytes)` under `path`; a link or junction is skipped, never descended into."""
    if _is_link(path):
        return 0, 0
    if path.is_file():
        return 1, path.stat().st_size
    files = total = 0
    for entry, kind in _entries(path):
        if kind == "file":
            files += 1
            total += entry.lstat().st_size
    return files, total


def _action(bundle: Bundle, kind: str, path: Path, **extra) -> None:
    linked = _links(path, bundle.path)
    if linked:
        bundle.kept.append({"path": path, "why": f"a link or junction ({paths.display(linked[0])}) "
                                                 "is never followed or removed"})
        return
    files, size = _size(path) if path.exists() else (0, 0)
    bundle.actions.append({"kind": kind, "path": path, "files": files, "bytes": size, **extra})


def _json_format(data: bytes):
    """`(ensure_ascii, crlf)` under which `json.dumps(indent=2)` writes `data` back byte for
    byte, or None: a review.json in another layout is edited by hand, not reformatted."""
    try:
        value = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    crlf = b"\r\n" in data
    for ensure_ascii in (False, True):
        if _dump(value, (ensure_ascii, crlf)) == data:
            return ensure_ascii, crlf
    return None


def _dump(value, fmt) -> bytes:
    ensure_ascii, crlf = fmt
    text = json.dumps(value, indent=2, ensure_ascii=ensure_ascii) + "\n"
    return (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")


def _auto_shaped(parts) -> bool:
    """Whether `parts` has the exact shape `forge.construction.default_parts` emits."""
    if not isinstance(parts, list) or not parts:
        return False
    for part in parts:
        if not isinstance(part, dict) or part.get("kind") not in ("solid", "assembly"):
            return False
        kind = part["kind"]
        keys = {"id", "kind", "manufacture", "objects"} | ({"joint_reason"} if kind == "assembly"
                                                          else set())
        if (set(part) != keys or part["id"] != f"auto:{kind}" or part["manufacture"] != "auto"
                or (kind == "assembly" and part["joint_reason"] != "auto")
                or not isinstance(part["objects"], list)):
            return False
    return True


def _normal(parts) -> list:
    return sorted(({**p, "objects": sorted(p["objects"])} for p in parts), key=lambda p: p["id"])


def _is_item_bundle(bundle: Bundle, data: dict) -> bool:
    if data.get("class") == "item":
        return True
    from forge import gates
    try:
        return all(gates.classes_of(row.id) == ("item",) for row in bundle.builds)
    except Exception:  # noqa: BLE001 -- unparsable: not known to be an item
        return False


def _plan_review_json(bundle: Bundle, rows_for) -> None:
    path = bundle.path / "review.json"
    if not path.is_file():
        return
    raw = path.read_bytes()
    fmt = _json_format(raw)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        bundle.kept.append({"path": path, "why": f"review.json does not parse: {exc}"})
        return
    edits: dict = {}
    if not data.get("asset_class"):
        if _is_item_bundle(bundle, data):
            bundle.kept.append({"path": path, "why": "item review.json takes no asset_class"})
        else:
            packet = bundle.path / "packet.json"
            value = None
            if packet.is_file():
                try:
                    value = json.loads(packet.read_text(encoding="utf-8")).get("asset_class")
                except ValueError:
                    value = None
            if isinstance(value, str) and value.strip():
                edits["asset_class"] = value
            else:
                bundle.kept.append({"path": path, "why": "asset_class unset and undetermined "
                                                         "(no packet.json asset_class)"})
    parts = data.get("construction_parts")
    if parts == PLACEHOLDER_PARTS:
        edits["construction_parts"] = None
    elif parts is not None and _auto_shaped(parts):
        promoted = [row for row in bundle.builds if row.status == "promoted"]
        if len(bundle.builds) != 1 or len(promoted) != 1:
            bundle.kept.append({"path": path, "why": "construction_parts kept: the bundle holds "
                                                     "more than one build"})
        else:
            try:
                from forge.construction import default_parts
                rows = rows_for(promoted[0].id, promoted[0].master)
                if _normal(default_parts(rows)) == _normal(parts):
                    edits["construction_parts"] = None
                else:
                    bundle.kept.append({"path": path, "why": "construction_parts differ from "
                                                             "the scene's default parts"})
            except Exception as exc:  # noqa: BLE001 -- unverified: keep the declaration
                bundle.kept.append({"path": path, "why": f"construction_parts kept: defaults "
                                                         f"not verified ({exc})"})
    if not edits:
        return
    if fmt is None:
        bundle.kept.append({"path": path, "why": "review.json layout is not json.dumps(indent=2); "
                                                 f"edit {sorted(edits)} by hand"})
        return
    bundle.actions.append({"kind": "review.json", "path": path, "files": 0, "bytes": 0,
                           "edits": edits, "sha256": convert._sha256(path), "format": fmt})


def _plan_candidates(bundle: Bundle, alive) -> None:
    from forge.promote import _SNAPSHOT

    masters = {row.master for row in bundle.builds if row.master is not None and row.master.is_file()}
    if not masters:
        bundle.kept.append({"path": bundle.path, "why": "no pinned master to date candidates by"})
        return
    cutoff = min(m.stat().st_mtime_ns for m in masters)
    # A build with no pinned master on disk has no date its work in progress can be told by, so
    # nothing the cutoff would remove is safe to remove in its bundle.
    unpinned = sorted(row.id for row in bundle.builds
                      if row.master is None or not row.master.is_file())
    unpinned_why = (f"unpinned sibling build {', '.join(unpinned)}: its work in progress cannot "
                    "be dated by a master")
    protected = set()
    for row in bundle.builds:
        state = row.state or {}
        if state.get("accepted_source"):
            protected.add(paths.resolve(bundle.path, state["accepted_source"]).resolve())
        if row.status == "promoted" and row.accepted_dir is not None:
            try:
                manifest = json.loads((row.accepted_dir / "manifest.json").read_text(encoding="utf-8"))
                protected.add(paths.resolve(bundle.path, manifest["candidate"]).resolve())
            except (OSError, ValueError, KeyError, TypeError):
                pass
    from forge.inputs import deps_path

    folder = bundle.path / "candidate"
    candidates = sorted(p for p in folder.glob("*.blend")
                        if p.is_file() and not p.name.startswith(".")) if folder.is_dir() else []
    newer = [p for p in candidates if p.stat().st_mtime_ns > cutoff]
    newest = max(newer, key=lambda p: p.stat().st_mtime_ns) if newer else None
    for path in newer:
        bundle.preserved.append({"path": path, "why": "WIP: saved after the master"
                                 + (" (newest)" if path == newest else "")})
    for path in candidates:
        if path in newer:
            continue
        if path.resolve() in protected:
            bundle.kept.append({"path": path, "why": "the accepted candidate or a state's "
                                                     "accepted_source"})
            continue
        if unpinned:
            bundle.kept.append({"path": path, "why": unpinned_why})
            continue
        _action(bundle, "candidate", path, cutoff=cutoff)
        record = deps_path(path)
        if record.is_file():
            _action(bundle, "candidate-deps", record, owner=path)
    for pattern in BACKUPS:
        for path in sorted(bundle.path.rglob(pattern)):
            if not path.is_file():
                continue
            if _links(path, bundle.path):
                bundle.kept.append({"path": path, "why": "reached through a link or junction; "
                                                         "never followed or removed"})
            elif path.stat().st_mtime_ns > cutoff:
                bundle.preserved.append({"path": path, "why": "backup saved after the master"})
            elif unpinned:
                bundle.kept.append({"path": path, "why": unpinned_why})
            else:
                _action(bundle, "backup", path, cutoff=cutoff)
    for path in sorted(bundle.path.rglob(".*.review-*.blend")):
        found = _SNAPSHOT.match(path.name)
        if not found or not path.is_file():
            continue
        pid = int(found["pid"])
        if pid == os.getpid() or alive(pid):
            bundle.preserved.append({"path": path, "why": f"review snapshot of running process "
                                                          f"{pid}", "snapshot": True})
        else:
            _action(bundle, "snapshot", path, pid=pid)


def _plan_accepted(bundle: Bundle, row: BuildRow) -> None:
    folder = row.accepted_dir
    if folder is None or not folder.is_dir():
        return
    manifest = folder / "manifest.json"
    accepted = (row.state or {}).get("accepted") or {}
    if not manifest.is_file() or digest(manifest) != accepted.get("manifest_sha256"):
        bundle.kept.append({"path": folder, "why": f"{row.id}: accepted manifest missing or "
                                                   "changed; not slimmed"})
        return
    manifest_sha = convert._sha256(manifest)
    for name in DROP_DIRS:
        path = folder / name
        if path.is_dir() or _is_link(path):  # `_action` keeps a link or junction
            _action(bundle, "accepted", path, build=row.id, manifest=manifest, manifest_sha=manifest_sha)
    for name in DROP_FILES:
        path = folder / name
        if path.is_file() or _is_link(path):
            _action(bundle, "accepted", path, build=row.id, manifest=manifest, manifest_sha=manifest_sha)
    source = folder / ACCEPTED_SOURCE
    if source.is_file():
        if convert._sha256(source) != row.pin:
            bundle.kept.append({"path": source, "why": f"{row.id}: accepted source.blend is not "
                                                       "the pinned bytes"})
        else:
            current = (row.state or {}).get("accepted_source")
            repoint = bool(current) and (paths.resolve(bundle.path, current).resolve()
                                         == source.resolve())
            _action(bundle, "accepted-source", source, build=row.id, manifest=manifest,
                    manifest_sha=manifest_sha, repoint=repoint, master=row.master,
                    state_path=row.state_path, pin=row.pin)
    for entry in sorted(folder.iterdir()):
        if (entry.name in KEEP_ACCEPTED or entry.name in DROP_DIRS or entry.name in DROP_FILES
                or entry.name == ACCEPTED_SOURCE
                or any(entry.match(pattern) for pattern in KEEP_PATTERNS)):
            continue
        files, size = _size(entry)
        bundle.kept.append({"path": entry, "why": f"{row.id}: not on the slim allowlist "
                                                  "(kept; not on the delete list)",
                            "files": files, "bytes": size, "unlisted": True})


def plan(content: Path, *, only: tuple[str, ...] = (), rows_for=None, alive=None,
         status=None) -> tuple[list[Bundle], dict]:
    """The Wave 1 plan for every bundle of `content`, and the git facts it used."""
    from forge.promote import _alive

    rows_for = rows_for or (lambda build, master: convert.run_blender(
        "rows", {"build": build, "master": str(master)})["rows"])
    alive = alive or _alive
    toplevel, changed = (status or convert.git_status)(content)
    bundles = discover(content, only)
    for bundle in bundles:
        _guard(bundle, changed if toplevel is not None else None)
        if bundle.skipped:
            continue
        _plan_review_json(bundle, rows_for)
        _plan_candidates(bundle, alive)
        for row in bundle.builds:
            if row.status == "promoted":
                _plan_accepted(bundle, row)
    return bundles, {"repo": toplevel is not None,
                     "toplevel": str(toplevel) if toplevel else None}


# ------------------------------------------------------------------------------- apply


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)
        path.unlink()


def _remove_tree(path: Path) -> None:
    """Remove the folder `path`. A link or junction at or under it refuses the removal before
    anything goes, and is never followed or removed."""
    path = Path(path)
    linked = [path] if _is_link(path) else [p for p, kind in _entries(path) if kind == "link"]
    if linked:
        raise RuntimeError(f"{linked[0]} is a link or junction; the folder is not removed")

    def remove(folder: Path) -> None:
        with os.scandir(folder) as found:
            entries = list(found)
        for entry in entries:
            child = Path(entry.path)
            if _is_link(child):  # appeared since the scan: stop, never follow it
                raise RuntimeError(f"{child} is a link or junction; the folder is not removed")
            if entry.is_dir(follow_symlinks=False):
                remove(child)
            else:
                _unlink(child)
        folder.rmdir()

    remove(path)


def _check(bundle: Bundle, action: dict, alive) -> str | None:
    """Why `action` must not run now, or None."""
    path = action["path"]
    if not paths.within(path, bundle.path) or _links(path, bundle.path):
        return "outside the bundle or a link"
    kind = action["kind"]
    if kind in ("candidate", "backup") and path.is_file():
        if path.stat().st_mtime_ns > action["cutoff"]:
            return "saved since the plan; now work in progress"
    if kind == "snapshot" and alive(action["pid"]):
        return "its review process is running again"
    if kind == "review.json" and convert._sha256(path) != action["sha256"]:
        return "review.json changed since the plan"
    if kind in ("accepted", "accepted-source"):
        if convert._sha256(action["manifest"]) != action["manifest_sha"]:
            return "the accepted manifest changed"
    if kind == "accepted-source":
        master = action["master"]
        if not master.is_file() or convert._sha256(master) != action["pin"]:
            return "the master is no longer the pinned bytes"
        if path.is_file() and convert._sha256(path) != action["pin"]:
            return "the accepted source.blend is no longer the pinned bytes"
    return None


def _apply_action(bundle: Bundle, action: dict) -> None:
    from forge import review_gate

    path = action["path"]
    kind = action["kind"]
    if kind == "review.json":
        data = json.loads(path.read_bytes().decode("utf-8"))
        for key, value in action["edits"].items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        temporary = path.with_suffix(".json.migrate-tmp")
        temporary.write_bytes(_dump(data, action["format"]))
        os.replace(temporary, path)
        return
    if kind == "accepted-source":
        if action["repoint"]:
            if review_gate.state_path(action["build"]).resolve() != action["state_path"].resolve():
                raise RuntimeError("the build index places this review state elsewhere")
            state = json.loads(action["state_path"].read_text(encoding="utf-8"))
            state["accepted_source"] = paths.record(bundle.path, action["master"])
            review_gate.save_state(action["build"], state)
        state = json.loads(action["state_path"].read_text(encoding="utf-8"))
        current = state.get("accepted_source")
        if current and paths.resolve(bundle.path, current).resolve() == path.resolve():
            raise RuntimeError("the review state still names the accepted source.blend")
    if path.is_dir():
        _remove_tree(path)
    elif path.exists():
        _unlink(path)


def apply(bundles: list[Bundle], *, alive=None) -> None:
    from forge.promote import _alive

    alive = alive or _alive
    for bundle in bundles:
        if bundle.skipped:
            continue
        manifests = {a["manifest"]: a["manifest_sha"] for a in bundle.actions if a.get("manifest")}
        for action in bundle.actions:
            reason = _check(bundle, action, alive)
            if reason:
                action["skipped"] = reason
                continue
            try:
                _apply_action(bundle, action)
                action["done"] = True
            except Exception as exc:  # noqa: BLE001 -- reported; the next action still runs
                bundle.errors.append(f"{paths.display(action['path'])}: {type(exc).__name__}: {exc}")
        for manifest, sha in manifests.items():
            if not manifest.is_file() or convert._sha256(manifest) != sha:
                bundle.errors.append(f"{paths.display(manifest)} changed during the migration")


# ------------------------------------------------------------------------------- report


def summary(bundles: list[Bundle], git: dict, *, applied: bool) -> dict:
    def count(reason):
        return [b.rel for b in bundles if reason in b.skipped]

    eligible = [b for b in bundles if not b.skipped]
    done = (lambda a: a.get("done")) if applied else (lambda a: not a.get("skipped"))
    reclaim = [a for b in eligible for a in b.actions if a["kind"] != "review.json" and done(a)]
    edits = [a for b in eligible for a in b.actions if a["kind"] == "review.json" and done(a)]
    wip = [p for b in eligible for p in b.preserved if not p.get("snapshot")
           and p["why"].startswith("WIP")]
    return {
        "bundles": len(bundles),
        "builds": sum(len(b.builds) for b in bundles),
        "eligible": len(eligible),
        "skipped": len(bundles) - len(eligible),
        "skipped_accepted_unpromoted": count(UNPROMOTED),
        "skipped_dirty": count(DIRTY),
        "skipped_unverifiable": count(UNVERIFIABLE),
        "skipped_not_promoted": len(count(NOT_PROMOTED)),
        "wip_candidates_preserved": len(wip),
        "wip_bundles": sorted({b.rel for b in eligible
                               for p in b.preserved if p["why"].startswith("WIP")}),
        "live_snapshots_protected": sum(1 for b in eligible for p in b.preserved
                                        if p.get("snapshot")),
        "asset_class_backfilled": sum(1 for a in edits if "asset_class" in a["edits"]),
        "construction_parts_stripped": sum(1 for a in edits if "construction_parts" in a["edits"]),
        "accepted_source_repointed": sum(1 for a in reclaim if a["kind"] == "accepted-source"
                                         and a.get("repoint")),
        "files_reclaimed": sum(a["files"] for a in reclaim),
        "bytes_reclaimed": sum(a["bytes"] for a in reclaim),
        "unlisted_accepted_kept_bytes": sum(k.get("bytes", 0) for b in eligible for k in b.kept
                                            if k.get("unlisted")),
        "actions_skipped_at_apply": sum(1 for b in eligible for a in b.actions if a.get("skipped")),
        "errors": [e for b in bundles for e in b.errors],
        "git": git,
    }


def _row(value):
    if isinstance(value, Path):
        return paths.display(value)
    if isinstance(value, dict):
        return {k: _row(v) for k, v in value.items() if k not in ("manifest", "state_path")}
    if isinstance(value, (list, tuple)):
        return [_row(v) for v in value]
    return value


def report(bundles: list[Bundle], git: dict, *, applied: bool, content: Path) -> dict:
    return {"wave": 1, "mode": "apply" if applied else "dry-run",
            "content_root": str(content), "summary": summary(bundles, git, applied=applied),
            "bundles": [{"bundle": b.rel, "eligible": not b.skipped, "skipped": b.skipped,
                         "builds": [{"id": r.id, "status": r.status, "detail": r.detail}
                                    for r in b.builds],
                         "actions": _row(b.actions), "preserved": _row(b.preserved),
                         "kept": _row(b.kept), "errors": b.errors} for b in bundles]}


def text(data: dict, *, verbose: bool = False) -> str:
    s = data["summary"]
    mb = s["bytes_reclaimed"] / 1e6
    verb = "reclaimed" if data["mode"] == "apply" else "would reclaim"
    lines = [f"forge migrate --wave 1 ({data['mode']}) on {data['content_root']}",
             f"  bundles {s['bundles']} (builds {s['builds']}); eligible {s['eligible']}; "
             f"skipped {s['skipped']}",
             f"  skipped accepted-but-unpromoted: {len(s['skipped_accepted_unpromoted'])} "
             f"{s['skipped_accepted_unpromoted']}",
             f"  skipped dirty: {len(s['skipped_dirty'])} {s['skipped_dirty']}"
             + ("" if s["git"]["repo"] else " (content root is not in a git work tree)"),
             f"  skipped unverifiable: {len(s['skipped_unverifiable'])} {s['skipped_unverifiable']}",
             f"  skipped not promoted: {s['skipped_not_promoted']}",
             f"  WIP candidates preserved: {s['wip_candidates_preserved']} {s['wip_bundles']}",
             f"  live review snapshots protected: {s['live_snapshots_protected']}",
             f"  review.json: asset_class backfilled {s['asset_class_backfilled']}, "
             f"construction_parts stripped {s['construction_parts_stripped']}",
             f"  accepted_source repointed to the master: {s['accepted_source_repointed']}",
             f"  {verb}: {s['files_reclaimed']} files, {s['bytes_reclaimed']} bytes ({mb:.1f} MB)",
             f"  unlisted accepted files kept: {s['unlisted_accepted_kept_bytes'] / 1e6:.1f} MB"]
    if s["actions_skipped_at_apply"]:
        lines.append(f"  actions skipped at apply (precondition changed): "
                     f"{s['actions_skipped_at_apply']}")
    for error in s["errors"]:
        lines.append(f"  ERROR {error}")
    if verbose:
        for bundle in data["bundles"]:
            if not bundle["eligible"]:
                continue
            lines.append(f"  {bundle['bundle']}:")
            for action in bundle["actions"]:
                state = ("done" if action.get("done") else
                         f"skipped: {action['skipped']}" if action.get("skipped") else "planned")
                lines.append(f"    {action['kind']} {action['path']} ({action['files']} files, "
                             f"{action['bytes']} bytes) {state}")
            for row in bundle["preserved"]:
                lines.append(f"    keep {row['path']}: {row['why']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------------- CLI


def migrate_arguments(parser: argparse.ArgumentParser) -> None:
    """The `forge migrate` arguments, on an argparse parser."""
    parser.add_argument("--wave", type=int, choices=WAVES, required=True,
                        help="the migration wave; 1 is the bundle cleanup")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="report only (the default)")
    mode.add_argument("--apply", action="store_true", help="carry the plan out")
    parser.add_argument("--only", action="append", default=[], metavar="BUNDLE",
                        help="limit to a bundle, as <project>/<bundle> or its folder name; "
                             "repeatable")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    parser.add_argument("--verbose", action="store_true", help="list each eligible bundle's actions")


def cmd_migrate(args: argparse.Namespace) -> int:
    """`forge migrate --wave 1`: 0 done, 1 an action failed, 2 no content root or no git
    status."""
    try:
        content = paths.content_root()
    except paths.ContentRootError as exc:
        print(exc, file=sys.stderr)
        return 2
    if content is None:
        print("no content root is configured", file=sys.stderr)
        return 2
    try:
        bundles, git = plan(content, only=tuple(args.only))
    except convert.ConvertError as exc:  # git status failed or timed out: nothing was touched
        print(exc, file=sys.stderr)
        return 2
    if args.apply:
        apply(bundles)
    data = report(bundles, git, applied=bool(args.apply), content=content)
    print(json.dumps(data, indent=2) if args.json else text(data, verbose=args.verbose))
    return 1 if data["summary"]["errors"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="migrate_v3", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--content", metavar="PATH", help="the content root (overrides "
                                                          "FORGE_CONTENT and the user config)")
    migrate_arguments(parser)
    args = parser.parse_args(argv)
    if args.content:
        paths.configure(content=args.content)
    return cmd_migrate(args)


if __name__ == "__main__":
    raise SystemExit(main())

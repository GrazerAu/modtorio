"""`forge migrate --wave 1`: metadata-only bundle migration (SPEC 6.3, updated under workspace
`file-lifecycle` `LIFE-D04` on 2026-12-28). Dry run by default.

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

In an eligible bundle (clean, every reviewed build promoted) Wave 1 updates `review.json` only:

1. backfills an unset `review.json` `asset_class` from the bundle's `packet.json` only (an item
   review.json takes none: `forge.item_review.CONFIG_KEYS`);
2. strips `construction_parts` when it is exactly the placeholder `forge new` wrote before
   `D2: A` (`PLACEHOLDER_PARTS`), or exactly what `forge.construction.default_parts` declares for
   the master's scene, read in Blender, in a bundle of one build.

Candidate deletion and `review/accepted/` trimming were removed under `LIFE-D04`: all historical
candidate and review retirement goes through `forge/rollback.py` and the workspace's single frozen
manifest. No files are deleted and git history is never read or rewritten. `--apply` re-checks
each precondition just before its action. A symbolic link or NTFS junction at or above `review.json`
inside the bundle is never followed or replaced.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import convert, entities, paths  # noqa: E402

WAVES = (1,)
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
    if _links(path, bundle.path):
        bundle.kept.append({"path": path, "why": "review.json is reached through a link or junction; "
                                                 "never followed or replaced"})
        return
    if fmt is None:
        bundle.kept.append({"path": path, "why": "review.json layout is not json.dumps(indent=2); "
                                                 f"edit {sorted(edits)} by hand"})
        return
    bundle.actions.append({"kind": "review.json", "path": path, "files": 0, "bytes": 0,
                           "edits": edits, "sha256": convert._sha256(path), "format": fmt})


def plan(content: Path, *, only: tuple[str, ...] = (), rows_for=None, alive=None,
         status=None) -> tuple[list[Bundle], dict]:
    """The metadata-only Wave 1 plan for every bundle of `content`, and the git facts it used.

    `alive` is accepted for call-site compatibility; no files are deleted under `LIFE-D04`.
    """
    del alive
    rows_for = rows_for or (lambda build, master: convert.run_blender(
        "rows", {"build": build, "master": str(master)})["rows"])
    toplevel, changed = (status or convert.git_status)(content)
    bundles = discover(content, only)
    for bundle in bundles:
        _guard(bundle, changed if toplevel is not None else None)
        if bundle.skipped:
            continue
        _plan_review_json(bundle, rows_for)
    return bundles, {"repo": toplevel is not None,
                     "toplevel": str(toplevel) if toplevel else None}


# ------------------------------------------------------------------------------- apply


def _check(bundle: Bundle, action: dict, alive=None) -> str | None:
    """Why `action` must not run now, or None."""
    del alive
    path = action["path"]
    if not paths.within(path, bundle.path) or _links(path, bundle.path):
        return "outside the bundle or a link"
    kind = action["kind"]
    if kind != "review.json":
        return "wave 1 is metadata-only under LIFE-D04; file deletions are disabled"
    if not path.is_file() or convert._sha256(path) != action["sha256"]:
        return "review.json changed since the plan"
    return None


def _apply_action(bundle: Bundle, action: dict) -> None:
    del bundle
    path = action["path"]
    kind = action["kind"]
    if kind != "review.json":
        raise RuntimeError("wave 1 is metadata-only under LIFE-D04; file deletions are disabled")
    data = json.loads(path.read_bytes().decode("utf-8"))
    for key, value in action["edits"].items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    temporary = path.with_suffix(".json.migrate-tmp")
    temporary.write_bytes(_dump(data, action["format"]))
    os.replace(temporary, path)


def apply(bundles: list[Bundle], *, alive=None) -> None:
    for bundle in bundles:
        if bundle.skipped:
            continue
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

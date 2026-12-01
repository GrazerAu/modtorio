"""Forge: author, export, check and accept Factorio entity art from Blender.

One verb per workflow step (BRIEF section 5). Every other script under scripts/ is internal and
runs through one of these.

  set up        setup
  start         new, camera
  find          find
  author        scene, inspect, validate
  export        render (one stage), run (the full pipeline and the production profile)
  check         verify --profile, verify --list
  diagnose      diag <tool>, diag --list
  accept        review, promote, status

Root flags (--content, --output, --store, --blender, --factorio-data, --mcp-config) go before
the verb and override the environment and the user config for this command.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forge import paths  # noqa: E402
from forge.gates import blender, system_python  # noqa: E402

BLENDER = Path(blender())

RUN_STAGES = ("source", "render", "review-render", "preview", "turntable", "lua", "geometry",
              "clearance", "occlusion", "efficiency", "digest", "belt", "belt-geometry",
              "structure", "structure-geometry", "rotated", "rotated-geometry", "item",
              "item-geometry")
"""`run.py --stage` choices; `tests/test_forge_cli.py` holds them equal to run.py's."""

PASSTHROUGH = ("render", "find", "diag", "scene")
"""Verbs whose unrecognised options go on to the internal tool they run."""


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def _run(argv: list[str]) -> int:
    return subprocess.run(argv, cwd=ROOT, check=False).returncode


def _python(script: str, *args: str) -> list[str]:
    return [system_python(), str(ROOT / "scripts" / script), *args]


def _blender_ok() -> bool:
    if BLENDER.is_file():
        return True
    print(f"Blender not found: {BLENDER}. Run `forge setup`, or pass --blender <blender.exe>.",
          file=sys.stderr)
    return False


def _blender_script(script: Path, args: list[str]) -> int:
    if not _blender_ok():
        return 2
    return _run([str(BLENDER), "-b", "--python-exit-code", "1", "-P", str(script), "--", *args])


def _blender(build: str, stage: str, extra: list[str] | None = None) -> int:
    return _blender_script(ROOT / "run.py", ["--build", build, "--stage", stage, *(extra or [])])


# ------------------------------------------------------------------------------- set up

def cmd_setup(args: argparse.Namespace) -> int:
    from forge import setup
    return setup.run(write=not args.check, live=args.live, source=args.source)


# -------------------------------------------------------------------------------- start

BUILD_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")

BRIEF = """# {id}

**Status: DRAFT v1, awaiting approval. No modelling until this is signed off.**

## Role

What the building does in the game, from its prototype, recipe and locale text.

## Footprint and form

{width} x {depth} tiles, about {height} tiles tall. The form its job dictates.

## Materials

The primary ingredient and the surface share it sets; each part's material and form.

## Working state

Describe how the complete building looks idle and working. For layers outside the Forge passes,
add a Shipping composites section to this brief and name the bundle compositor in review.json.

## Neighbours and confusion risks

The two to five vanilla buildings it stands beside (`review.json` vanilla_peers): one for its
height over footprint, one for its dominant surface, and one for each liquid or pipe surface.
Name what each peer demonstrates, including how comparable parts are made and joined.
Name approved mod peers and what the candidate shares with them.

## Detail budget

The details that are modelled. Anything not listed is not.

## References

Files under `references/`, each listed in `review.json` design_references.
"""

REVIEW_EVIDENCE = '''

def review_evidence(spec, frames):
    """Close-up and wireframe stills for `forge review` (review.json construction_evidence).
    Aim particular shots here when the reviewer needs a joint, port or seam."""
    from forge.bl.evidence import construction_stills
    construction_stills(spec)
'''


def _adapter(build: str, tiles: tuple[int, int], height: float, relative: str, sha: str,
             views: str, authorization: str | None, mode: str = "open-scene",
             preservation: str = "preserve", scene: str | None = None,
             collections: tuple[str, ...] = (), doc: str = "", mod: str | None = None) -> str:
    view_type = "CardinalViews" if views == "cardinal" else "FixedView"
    mod_line = f"\n    mod={_mod_name(mod)!r}," if mod else ""
    direction_auth = (f"\n    direction_authorization={authorization!r},"
                      if views == "cardinal" else "")
    replace_auth = (f"\n        replace_authorization={authorization!r},"
                    if preservation == "replace" else "")
    return (f'"""{doc or "Adapter for the approved Blender master; no reconstructed geometry."}"""\n\n'
            "from forge.contract import EntitySpec\nfrom forge.sources import BlendSource\n"
            f"from forge.views import {view_type}\n\nSPEC = EntitySpec(\n    id={build!r},{mod_line}\n"
            f"    tiles=({tiles[0]}, {tiles[1]}),\n    model_height={height},\n"
            f"    source=BlendSource(\n        path={relative!r},\n        expected_sha256={sha!r},\n"
            f"        mode={mode!r},\n        preservation={preservation!r},\n"
            f"        scene={scene!r},\n        collections={collections!r},{replace_auth}\n    ),\n"
            f"    views={view_type}(),{direction_auth}\n)\n")


def _mod_name(mod: str) -> str:
    """`--mod`, with or without its underscores, as the `__<mod-name>__` a spec declares."""
    name = mod.strip("_")
    if not name:
        raise SystemExit("forge new: --mod names the mod, such as my-mod")
    return f"__{name}__"


def _bundle_of(source: Path) -> Path | None:
    """The bundle folder, `<project root>/<project>/<bundle>/`, that holds file `source`."""
    for project in paths._project_dirs():
        try:
            relative = source.relative_to(project.resolve())
        except ValueError:
            continue
        if len(relative.parts) >= 2 and not relative.parts[0].startswith(("_", ".")):
            return project.resolve() / relative.parts[0]
    return None


def _tiles(text: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", text)
    if not match or not all(int(v) > 0 for v in match.groups()):
        raise argparse.ArgumentTypeError("footprint is WxD in whole tiles, such as 3x3")
    return int(match.group(1)), int(match.group(2))


def _authority_problems(args: argparse.Namespace) -> str | None:
    if args.views == "cardinal" and not args.authorization:
        return "cardinal views require --authorization"
    if args.mode == "append-collection" and not args.collection:
        return "append-collection requires --collection"
    if args.preservation == "replace" and not args.authorization:
        return "replace preservation requires --authorization"
    return None


def _new_for_source(args: argparse.Namespace) -> int:
    """An adapter pinned to an existing master inside a bundle."""
    source = Path(args.source).resolve()
    bundle = _bundle_of(source)
    if bundle is None:
        print("source must be inside a bundle, <content>/<project>/<bundle>/", file=sys.stderr)
        return 2
    if not source.is_file() or source.suffix.lower() != ".blend":
        print(f"not a Blender file: {source}", file=sys.stderr)
        return 2
    destination = bundle / "builds" / f"{args.build}.py"
    if destination.exists():
        print(f"refusing to overwrite {destination}", file=sys.stderr)
        return 2
    problem = _authority_problems(args)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    text = _adapter(args.build, args.tiles, args.height, source.relative_to(bundle).as_posix(),
                    _sha(source), args.views, args.authorization, args.mode, args.preservation,
                    args.scene, tuple(args.collection or ()), mod=args.mod)
    destination.parent.mkdir(exist_ok=True)
    destination.write_text(text, encoding="utf-8")
    print(destination)
    return 0


def _new_bundle(args: argparse.Namespace) -> int:
    """A new bundle in the content root: brief, review data, a standard-scene master and an
    adapter pinned to it."""
    content = paths.content_root()
    if content is None:
        print("no content root is configured: run `forge setup --content <folder>` first",
              file=sys.stderr)
        return 2
    if not args.project or not BUILD_ID.match(args.project):
        print("--project names the content project folder, lower-case words joined by hyphens",
              file=sys.stderr)
        return 2
    problem = _authority_problems(args)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    from forge import entities
    try:
        entities.find(args.build)
        print(f"a build named {args.build} already exists", file=sys.stderr)
        return 2
    except entities.UnknownBuild:
        pass
    bundle = content / args.project / args.build
    if bundle.exists():
        print(f"refusing to overwrite {bundle}", file=sys.stderr)
        return 2
    if not _blender_ok():
        return 2
    width, depth = args.tiles
    master = bundle / f"{args.build}.blend"
    (bundle / "builds").mkdir(parents=True)
    (bundle / "references").mkdir()
    code = _blender_script(ROOT / "scripts" / "standard_scene.py",
                           ["--empty", "--build", args.build, "--tiles", str(width), str(depth),
                            "--height", str(args.height), "--out", str(master)])
    if code or not master.is_file():
        shutil.rmtree(bundle, ignore_errors=True)
        print(f"Blender could not write the master {master}; nothing was created",
              file=sys.stderr)
        return code or 2
    (bundle / "brief.md").write_text(BRIEF.format(id=args.build, width=width, depth=depth,
                                                  height=args.height), encoding="utf-8")
    review = {
        "asset_class": "building",
        "brief": "brief.md",
        "design_references": [],
        "runtime_composite": "none",
        "form_body_parts": [],
        "form_proof_parts": [],
        "vanilla_peers": [
            {"label": "Vanilla stone furnace", "role": "masonry, edge breaks and supports",
             "sprite": "base/graphics/entity/stone-furnace/stone-furnace.png",
             "frame": [151, 146], "scale": 0.5, "tiles": [2, 2]},
            {"label": "Vanilla assembling machine 1", "role": "footprint, height and part joins",
             "sprite": "base/graphics/entity/assembling-machine-1/assembling-machine-1-base.png",
             "frame": [198, 184], "scale": 0.5, "tiles": [3, 3]},
        ],
        "construction_evidence": ["close.png", "wireframe.png"],
        "construction_parts": [
            {"id": "body", "kind": "solid", "manufacture": "replace with how this part is made",
             "objects": ["Body"]},
        ],
    }
    (bundle / "review.json").write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    style_path, style_note = _claim_style(content / args.project, args.project, args.build)
    doc = (f"{args.build}: a {width}x{depth} building rendered from its saved master, "
           f"{master.name}.\n\nWritten by `forge new`. The master starts as the standard scene "
           "with no model; author a candidate,\nreview it with `forge review`, and `forge "
           "promote` replaces the master and this pin.")
    text = _adapter(args.build, (width, depth), args.height, master.name, _sha(master),
                    args.views, args.authorization, doc=doc, mod=args.mod) + REVIEW_EVIDENCE
    adapter = bundle / "builds" / f"{args.build}.py"
    adapter.write_text(text, encoding="utf-8")
    print(json.dumps({"bundle": str(bundle), "adapter": str(adapter), "master": str(master),
                      "brief": str(bundle / "brief.md"), "review": str(bundle / "review.json"),
                      "style": str(style_path), "style_change": style_note},
                     indent=2))
    return 0


ITEM_BRIEF = """# {id}

**Status: DRAFT v1, awaiting approval. No modelling until this is signed off.**

## Role

What the item is in the game: its prototype, recipe and locale text, and where a player sees it.

## Form and size

The object, about how large in metres, and the parts that read at 32 px.

## Poses

The icon's yaw, then each belt and ground picture in Lua order. A pose that shows the item lying
down or opened is its own collection in the master (`ITEM` in `builds/{id}.py`).

## Materials

The primary material and the surface share it sets; each part's material.

## Neighbours

The base icons it sits beside in the inventory, and what each shows about size and value.

## References

Files under `references/`, each listed in `review.json` design_references.
"""


def _item_adapter(build: str, relative: str, sha: str, mod: str | None, doc: str) -> str:
    mod_line = f"\n    mod={mod.strip('_')!r}," if mod else ""
    return (f'"""{doc}"""\n\n'
            "from forge.item import ItemSpec, Pose\nfrom forge.sources import BlendSource\n\n"
            f"ITEM = ItemSpec(\n    id={build!r},{mod_line}\n    icon=Pose(yaw_deg=0.0),\n"
            "    pictures=(),\n"
            f"    source=BlendSource(\n        path={relative!r},\n"
            f"        expected_sha256={sha!r},\n    ),\n)\n")


def _new_item(args: argparse.Namespace) -> int:
    """A new item bundle in the content root: brief, item review data, an empty item master
    and an adapter declaring ITEM pinned to it (`forge.item`)."""
    if args.source or args.tiles is not None or args.views != "fixed":
        print("forge new --class item takes no --source, --tiles or --views: an item has no "
              "footprint and one camera", file=sys.stderr)
        return 2
    content = paths.content_root()
    if content is None:
        print("no content root is configured: run `forge setup --content <folder>` first",
              file=sys.stderr)
        return 2
    if not args.project or not BUILD_ID.match(args.project):
        print("--project names the content project folder, lower-case words joined by hyphens",
              file=sys.stderr)
        return 2
    from forge import entities
    try:
        entities.find(args.build)
        print(f"a build named {args.build} already exists", file=sys.stderr)
        return 2
    except entities.UnknownBuild:
        pass
    bundle = content / args.project / args.build
    if bundle.exists():
        print(f"refusing to overwrite {bundle}", file=sys.stderr)
        return 2
    if not _blender_ok():
        return 2
    master = bundle / f"{args.build}.blend"
    (bundle / "builds").mkdir(parents=True)
    (bundle / "references").mkdir()
    code = _blender_script(ROOT / "scripts" / "standard_scene.py",
                           ["--empty", "--item", "--build", args.build, "--out", str(master)])
    if code or not master.is_file():
        shutil.rmtree(bundle, ignore_errors=True)
        print(f"Blender could not write the master {master}; nothing was created",
              file=sys.stderr)
        return code or 2
    (bundle / "brief.md").write_text(ITEM_BRIEF.format(id=args.build), encoding="utf-8")
    review = {"class": "item", "brief": "brief.md", "design_references": []}
    (bundle / "review.json").write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    style_path, style_note = _claim_style(content / args.project, args.project, args.build)
    doc = (f"{args.build}: an item icon and its belt pictures rendered from its saved master, "
           f"{master.name}.\n\nWritten by `forge new --class item`. The master starts with the "
           "item rig and no model; author a candidate,\nreview it with `forge review`, and "
           "`forge promote` replaces the master and this pin.")
    adapter = bundle / "builds" / f"{args.build}.py"
    adapter.write_text(_item_adapter(args.build, master.name, _sha(master), args.mod, doc),
                       encoding="utf-8")
    print(json.dumps({"bundle": str(bundle), "adapter": str(adapter), "master": str(master),
                      "brief": str(bundle / "brief.md"), "review": str(bundle / "review.json"),
                      "style": str(style_path), "style_change": style_note}, indent=2))
    return 0


def _claim_style(project_dir: Path, project: str, build: str) -> tuple[Path, str]:
    """Make the project's style profile claim the new build: write a vanilla-toned profile when
    the project has none, or list the build under `extra_builds` when the profile's prefix does
    not already claim it. The tone gate judges a build only against its own project's band."""
    from forge import style
    path = project_dir / "style.json"
    if not path.is_file():
        project_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(style.scaffold_profile(project, build), indent=2) + "\n",
                        encoding="utf-8")
        return path, "written: a building band at vanilla's tone, to tune for the project"
    profile = json.loads(path.read_text(encoding="utf-8"))
    prefix = str(profile.get("build_prefix") or "").replace("-", "_")
    if prefix and build.replace("-", "_").startswith(prefix):
        return path, "unchanged: its prefix claims the build"
    profile.setdefault("extra_builds", {})[build] = "Added by forge new."
    path.write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path, "build added to extra_builds"


def cmd_new(args: argparse.Namespace) -> int:
    if not BUILD_ID.match(args.build):
        print("a build id is lower-case words joined by hyphens, such as clay-kiln",
              file=sys.stderr)
        return 2
    if getattr(args, "render_class", "building") == "item":
        return _new_item(args)
    if args.tiles is None:
        print("forge new: a building needs --tiles WxD, its footprint", file=sys.stderr)
        return 2
    return _new_for_source(args) if args.source else _new_bundle(args)


# ------------------------------------------------------------------------------- camera

def cmd_camera(args: argparse.Namespace) -> int:
    """`forge camera new|list|show`: the camera profiles in `<content>/cameras/` and the
    built-in `vanilla-45` (`forge.cameras`)."""
    from forge import cameras
    try:
        if args.action == "list":
            if args.name or args.tilt is not None or args.source or args.sun_elevation is not None:
                print("forge camera list takes no name or values", file=sys.stderr)
                return 2
            failed = False
            listed = dict(cameras.available())
            shadowed = cameras.parsed_files().get(cameras.BUILT_IN)
            if shadowed is not None:
                listed[cameras.BUILT_IN + ".toml"] = shadowed
            for name, found in listed.items():
                if isinstance(found, cameras.ProfileError):
                    failed = True
                    print(f"{name:<20} INVALID  {found}")
                    continue
                c = found.camera
                where = "built in" if found.path is None else paths.display(found.path)
                print(f"{name:<20} tilt {c.tilt_deg:g}, sun {c.sun.elevation_deg:g} "
                      f"(disc {c.sun.angle_deg:g})  {where}")
            return 1 if failed else 0
        if not args.name:
            print(f"forge camera {args.action} needs a profile name", file=sys.stderr)
            return 2
        if args.action == "show":
            print("\n".join(cameras.lines(cameras.load(args.name))))
            return 0
        return _camera_new(args, cameras)
    except cameras.ProfileError as error:
        print(error, file=sys.stderr)
        return 2


def _camera_new(args: argparse.Namespace, cameras) -> int:
    if (args.tilt is None) == (args.source is None):
        print("forge camera new takes --tilt <degrees> or --from <file.blend>, one of them",
              file=sys.stderr)
        return 2
    if (problem := cameras.name_problem(args.name)) is not None:
        print(problem, file=sys.stderr)
        return 2
    if not _content_ok():
        return 2
    tilt, note = args.tilt, args.note
    if args.source:
        source = Path(args.source).resolve()
        if not source.is_file() or source.suffix.lower() != ".blend":
            print(f"not a Blender file: {source}", file=sys.stderr)
            return 2
        if not _blender_ok():
            return 2
        tilt = cameras.tilt_from_record(cameras.read_blend(source, str(BLENDER)))
        note = note or f"Read from the active camera of {paths.display(source)}."
    path = cameras.write(args.name, cameras.toml_text(args.name, tilt, args.sun_elevation,
                                                      note=note))
    print(f"wrote {paths.display(path)}")
    print("\n".join(cameras.lines(cameras.load(args.name))))
    return 0


# --------------------------------------------------------------------------------- find

FINDERS = {"--assets": "find_asset.py", "--recipes": "recipe.py"}
"""`forge find` routes: one half of the lookup on its own; with neither flag, both (find.py)."""


def cmd_find(args: argparse.Namespace) -> int:
    rest = list(args.query) + list(args.extra)
    chosen = [flag for flag in FINDERS if flag in rest]
    if len(chosen) > 1:
        print("forge find takes --assets or --recipes, not both", file=sys.stderr)
        return 2
    script = FINDERS[chosen[0]] if chosen else "find.py"
    rest = [item for item in rest if item not in FINDERS]
    return _run(_python(script, *rest))


# ------------------------------------------------------------------------------- author

def _powershell() -> str | None:
    return shutil.which("pwsh") or shutil.which("powershell")


def _content_ok() -> bool:
    try:
        paths.content_root()
    except paths.ContentRootError as exc:
        print(exc, file=sys.stderr)
        return False
    return True


def cmd_scene(args: argparse.Namespace) -> int:
    action, rest = args.action, list(args.rest) + list(args.extra)
    if action in ("standard", "check", "reload") and not _content_ok():
        return 2
    if action == "check":
        if not rest:
            print("forge scene check <build> [--source <candidate.blend>] "
                  "[--defaults <file.json>] [--out <dir>]", file=sys.stderr)
            return 2
        return _blender_script(ROOT / "scripts" / "scene_check.py", ["--build", rest[0], *rest[1:]])
    if action == "standard":
        if not rest:
            print("forge scene standard <build> [--source <candidate.blend>] [--out <file.blend>]",
                  file=sys.stderr)
            return 2
        return _blender_script(ROOT / "scripts" / "standard_scene.py",
                               ["--build", rest[0], *rest[1:]])
    if action == "reap":
        return _reap(report_none=True)
    if action == "gui":
        _reap()
        shell = _powershell()
        if shell is None:
            print("Windows PowerShell is needed to start the Blender GUI", file=sys.stderr)
            return 2
        return _run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                     str(ROOT / "scripts" / "blender_gui.ps1"), *rest])
    if action == "reload":
        return _run(_python("reload_live.py", *rest))
    if action in ("lease", "release"):
        return _agent_lease(action, rest)
    return _run(_python("mcp.py", action, *rest))


def _reap(report_none: bool = False) -> int:
    """End hung Forge-started Blenders (`forge.gui_reap`). A failure warns and never blocks."""
    try:
        from forge import gui_reap
        ended = gui_reap.reap(log=lambda line: print(f"[reap] {line}", file=sys.stderr))
    except Exception as exc:  # noqa: BLE001 - the command it precedes must still run.
        print(f"[reap] WARNING could not check for hung Blenders ({exc})", file=sys.stderr)
        return 0
    if report_none and not ended:
        print("no hung Forge Blender found")
    return 0


def _agent_lease(action: str, rest: list[str]) -> int:
    """`forge scene lease [--label <name>]` prints a new agent port; `release <port>` closes its
    Blender and frees it."""
    from forge import gui_reap, session
    parser = argparse.ArgumentParser(prog=f"forge scene {action}")
    if action == "lease":
        parser.add_argument("--label", help="who took the port, recorded in its lease")
    else:
        parser.add_argument("port", type=int)
        parser.add_argument("--discard", action="store_true",
                            help="close its Blender even when it reports unsaved changes")
    args = parser.parse_args(rest)
    try:
        if action == "lease":
            _reap()
            print(session.lease(args.label))
            return 0
        session.check_agent_lease(args.port)
        closed = gui_reap.close(args.port, discard=args.discard,
                                log=lambda line: print(line, file=sys.stderr))
        listening = session.release(args.port)
    except (session.Unavailable, gui_reap.Refused) as exc:
        print(exc, file=sys.stderr)
        return 2
    print(f"released port {args.port}; {closed}" + (
        "; a Blender still listens and keeps it until it closes" if listening else ""))
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    path = Path(args.path).resolve()
    if not path.is_file() or path.suffix.lower() != ".blend":
        print(f"not a Blender file: {path}", file=sys.stderr)
        return 2
    summary = {"path": str(path), "bytes": path.stat().st_size, "sha256": _sha(path)}
    if args.static:
        print(json.dumps(summary, indent=2))
        return 0
    if not BLENDER.is_file():
        if os.environ.get("FORGE_BLENDER"):
            print(f"Blender not found: {BLENDER}", file=sys.stderr)
            return 2
        print(json.dumps(summary, indent=2))
        return 0
    from forge import inspection
    stamp = inspection.identity(path, BLENDER)
    key = hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest()
    directory = paths.out_dir("inspect") / key
    directory.mkdir(parents=True, exist_ok=True)
    details = directory / "details.json"
    receipt = directory / "identity.json"
    cached = False
    try:
        cached = (not args.refresh and details.is_file()
                  and json.loads(receipt.read_text(encoding="utf-8")) == stamp)
        report = json.loads(details.read_text(encoding="utf-8")) if cached else None
        if cached and not inspection.dependencies_current(report):
            cached = False
    except (OSError, ValueError):
        cached = False
    if not cached:
        receipt.unlink(missing_ok=True)
        details.unlink(missing_ok=True)
        result = subprocess.run(
            [str(BLENDER), "-b", "--python-exit-code", "1", str(path),
             "--python", str(Path(inspection.__file__)), "--", str(details)],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        log = directory / "blender.log"
        log.write_text((result.stdout or "") + (result.stderr or ""), encoding="utf-8", newline="\n")
        if result.returncode or not details.is_file():
            print(f"Inspection failed. Read {log}", file=sys.stderr)
            return result.returncode or 2
        if inspection.identity(path, BLENDER) != stamp:
            print("Source changed during inspection. Save it and inspect again.", file=sys.stderr)
            return 2
        report = json.loads(details.read_text(encoding="utf-8"))
        receipt.write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8", newline="\n")
    try:
        projection = inspection.bounded(report, material=args.material,
                                        object_name=args.object, limit=args.limit)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps({**summary, "cached": cached, "details": str(details),
                      "identity": str(receipt), **projection}, indent=2))
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    return _blender(args.build, "source")


# ------------------------------------------------------------------------------- export

PACKERS = {"render": "pack.py", "belt": "pack_belt.py", "structure": "pack_structure.py",
           "rotated": "pack_rotated.py", "item": "pack_item.py"}
"""The packer that turns each sheet-producing stage's passes into the shipped sheet."""
PACKED = ("item",)
"""Stages `forge render` always packs: the item stills are not an output on their own."""
BAKED_SHADOW = ("belt", "structure")
"""Stages whose sheet has no shadow layer, so the packer bakes the shadow in at engine strength."""


def cmd_render(args: argparse.Namespace) -> int:
    extra = ["--samples", str(args.samples)]
    if args.directions:
        extra.append("--directions")
    if args.pack and args.stage not in PACKERS:
        print(f"--pack follows a sheet stage ({', '.join(PACKERS)}), not {args.stage}",
              file=sys.stderr)
        return 2
    code = _blender(args.build, args.stage, extra + list(args.extra))
    if code or not (args.pack or args.stage in PACKED):
        return code
    out = list(args.extra)
    out = out[out.index("--out"):out.index("--out") + 2] if "--out" in out else []
    if args.stage in BAKED_SHADOW or args.stage in PACKED:
        return _run(_python(PACKERS[args.stage], args.build, *out))
    opacity = _shadow_opacity(args.build, args.shadow_opacity)
    return _run(_python(PACKERS[args.stage], args.build, "--shadow-opacity", str(opacity), *out))


def _shadow_opacity(build: str, given: float | None) -> float:
    """The explicit experiment value, else opaque: the engine sets a shipped shadow's strength."""
    return 1.0 if given is None else given


def cmd_run(args: argparse.Namespace) -> int:
    from forge import pipeline
    for build in args.builds:
        options = pipeline.Options(
            samples=args.samples, directions=args.directions,
            shadow_opacity=_shadow_opacity(build, args.shadow_opacity), force=args.force,
            turntable=args.turntable, full_review=args.full_review, archive=args.archive)
        if pipeline.run([build], options, runner=_run):
            return 1
    return 0


# -------------------------------------------------------------------------------- check

def cmd_verify(args: argparse.Namespace) -> int:
    gate = _python("gate.py")
    if args.show:
        return _run([*gate, "show", args.show])
    if args.list:
        return _run([*gate, "list", "--profile", args.profile, "--set", args.set])
    if args.build is None and args.profile != "maintainer":
        print("forge verify: name a build, or use --profile maintainer or --list", file=sys.stderr)
        return 2
    argv = [*gate, "run", *([args.build] if args.build else []), "--profile", args.profile,
            "--set", args.set]
    tiles, frame = args.tiles, args.frame
    if args.build and (tiles is None or frame is None):
        from forge import entities, pipeline
        try:
            module = entities.load(args.build)
            # an item-only build declares no SPEC and runs no tone gate
            derived = (pipeline.verify_inputs(args.build, module.SPEC) if hasattr(module, "SPEC")
                       else (None, None))
        except Exception as exc:  # the gates report the missing input by name
            print(f"[verify] tone inputs not derived: {exc}", file=sys.stderr)
            derived = (None, None)
        tiles = derived[0] if tiles is None else tiles
        frame = derived[1] if frame is None else frame
    for flag, value in (("--tiles", tiles), ("--frame", frame), ("--stride", args.stride)):
        if value is not None:
            argv += [flag, str(value)]
    argv += ["--dry-run"] if args.dry_run else []
    argv += ["--stream"] if args.full else ["--summary"]
    return _run(argv)


def cmd_diag(args: argparse.Namespace) -> int:
    from forge import diag
    if args.list or not args.tool:
        print(diag.listing())
        return 0 if args.list else 2
    rest = list(args.rest) + list(args.extra)
    source = None
    if "--source" in rest:
        at = rest.index("--source")
        if at + 1 >= len(rest):
            print("--source needs a .blend path", file=sys.stderr)
            return 2
        source = rest[at + 1]
        del rest[at:at + 2]
    tool = diag.BY_NAME.get(args.tool)
    if tool is not None and tool.runs == diag.BLENDER and not _blender_ok():
        return 2
    return diag.run(args.tool, rest, source, runner=_run)


# ------------------------------------------------------------------------------- accept

def cmd_review(args: argparse.Namespace) -> int:
    from forge.review_flow import (ReviewFindings, accept_expert, accept_owner, review,
                                   capture_review, critique_review, preview)
    if args.preview and (not args.source or args.packet):
        raise SystemExit("forge review: --preview renders a --source candidate and binds no packet")
    if args.form and (not args.source or args.packet or args.preview):
        raise SystemExit("forge review: --form requires --source and prepares a critique packet")
    if args.preview:
        result = preview(args.build, Path(args.source))
        _supplied_table(result.get("supplied_geometry"))
        print(json.dumps(result, indent=2))
        return 1 if result.get("findings") else 0
    if args.packet and not (args.accept_owner or args.critique):
        raise SystemExit("forge review: --packet names the packet --accept-owner accepts or "
                         "--critique binds to")
    try:
        if args.accept_owner:
            result = accept_owner(args.build, Path(args.packet) if args.packet else None)
            print(json.dumps(result, indent=2))
            return 0
        if args.critique:
            result = critique_review(args.build, Path(args.critique),
                                     Path(args.packet) if args.packet else None)
            print(json.dumps(result, indent=2))
            return 0
        if args.accept_expert:
            result = accept_expert(args.build)
            print(json.dumps(result, indent=2))
            return 1 if result["not_cleared"] else 0
        if args.capture:
            result = capture_review(args.build, Path(args.capture))
        else:
            result = review(args.build, Path(args.source), form=True) if args.form else review(
                args.build, Path(args.source))
    except ReviewFindings as exc:
        _richness_table(exc.packet)
        _supplied_table(exc.supplied_geometry)
        failed = {"status": "INPUT_FAILURE" if exc.input_failures else "MECHANICAL_FAIL",
                  "packet": str(exc.packet) if exc.packet else None,
                  "findings": exc.findings, "input_failures": exc.input_failures,
                  "advisories": exc.advisories, "timings": exc.timings}
        if exc.supplied_geometry is not None:
            failed["supplied_geometry"] = exc.supplied_geometry
        print(json.dumps(failed, indent=2))
        return 1
    if not args.capture:
        _richness_table(Path(result["packet"]))
        _supplied_table(result.get("supplied_geometry"))
    print(json.dumps(result, indent=2))
    return 0


def _supplied_table(record: dict | None) -> None:
    """The kept, changed and replaced table of `review.json` `supplied_geometry` on stderr, so
    stdout stays one JSON document."""
    if record is not None:
        print(f"Supplied geometry ({record['file']}):\n{record['table']}", file=sys.stderr)


def _richness_table(packet: Path | None) -> None:
    """The packet's richness table on stderr, so stdout stays one JSON document."""
    from forge import richness
    path = packet / richness.NAME if packet else None
    if path is not None and path.is_file():
        print(richness.table(json.loads(path.read_text(encoding="utf-8"))), file=sys.stderr)


def cmd_status(args: argparse.Namespace) -> int:
    from forge.review_flow import status
    consumer = Path(args.consumer) if args.consumer else None
    print(json.dumps(status(args.build, consumer), indent=2))
    return 0


def cmd_promote(args: argparse.Namespace) -> int:
    from forge.review_flow import promote
    print(json.dumps(promote(args.build), indent=2))
    return 0


# --------------------------------------------------------------------------------- main

def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="forge", description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    for name, variable in paths.ROOTS.items():
        top.add_argument("--" + name.replace("_", "-"), dest="root_" + name, metavar="PATH",
                         help=f"overrides {variable} and the user config")
    commands = top.add_subparsers(dest="command", required=True, metavar="<verb>")

    def verb(name: str, func, help: str, *, content: bool = True) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help, description=help)
        sub.set_defaults(func=func, needs_content=content, extra=[])
        return sub

    setup = verb("setup", cmd_setup, "find Blender, Python packages and the live-session "
                 "provider; report export and live-authoring readiness; write the user config",
                 content=False)
    setup.add_argument("--check", action="store_true", help="report only; write nothing")
    setup.add_argument("--live", action="store_true",
                       help="fail unless live authoring is ready too")
    setup.add_argument("--source", help="the .blend the live Blender must have open")

    new = verb("new", cmd_new, "start a build: a bundle in the content root with its brief, "
               "review data, a standard-scene master and a pinned declaration")
    new.add_argument("build", help="the build id, such as clay-kiln")
    new.add_argument("--project", help="the content project folder the bundle goes in")
    new.add_argument("--class", dest="render_class", choices=("building", "item"),
                     default="building", help="building, the default, or item: an item icon "
                     "and its belt pictures (forge.item); an item takes no footprint")
    new.add_argument("--tiles", type=_tiles, help="footprint, WxD tiles; required for a building")
    new.add_argument("--height", type=float, default=1.0, help="model height in tiles")
    new.add_argument("--views", choices=("fixed", "cardinal"), default="fixed")
    new.add_argument("--authorization", help="who approved cardinal views or replace mode")
    new.add_argument("--source", help="declare an existing master inside a bundle instead")
    new.add_argument("--mode", choices=("open-scene", "append-collection"), default="open-scene")
    new.add_argument("--collection", action="append")
    new.add_argument("--scene")
    new.add_argument("--preservation", choices=("preserve", "extend", "replace"),
                     default="preserve")
    new.add_argument("--mod", help="the mod that ships the sheets, such as my-mod: the spec's "
                     "mod=, which its Lua and handoff need")

    find = verb("find", cmd_find, "find an existing recipe, part, material or build to start "
                "from, ranked by applicability; --assets searches parts and materials only; "
                "--recipes search|show|list|check works on the recipe corpus; --materials lists "
                "the material library")
    find.add_argument("query", nargs="*")

    scene = verb("scene", cmd_scene, "the standard scene and the live Blender session: "
                 "standard <build> writes the source in the standard rig to a disposable .blend; "
                 "check <build> compares each view's rigged scene with the scene standard; "
                 "gui starts a visible Blender with the MCP add-on; health [--source <file>], "
                 "reload <build>, code <file> and shot <png> act on the live session; "
                 "lease [--label <name>] prints another port for an agent's own Blender "
                 "(FORGE_MCP_PORT), release <port> [--discard] closes its Blender and frees it, "
                 "and reap ends Forge-started Blenders that have hung for an hour",
                 content=False)
    scene.add_argument("action", choices=("standard", "check", "gui", "health", "reload", "code",
                                          "shot", "lease", "release", "reap"))
    scene.add_argument("rest", nargs=argparse.REMAINDER)

    inspect = verb("inspect", cmd_inspect, "summarize a saved .blend: objects, materials, "
                   "images and dependencies", content=False)
    inspect.add_argument("path")
    inspect.add_argument("--static", action="store_true", help="digest only; do not launch Blender")
    inspect.add_argument("--material", help="exact material name and its object users")
    inspect.add_argument("--object", help="exact object name and its materials")
    inspect.add_argument("--limit", type=int, default=12, help="maximum rows per section")
    inspect.add_argument("--refresh", action="store_true",
                         help="recollect even for unchanged saved bytes")

    validate = verb("validate", cmd_validate, "validate the declared source: paths, pins, "
                    "digests and external dependencies")
    validate.add_argument("build")

    render = verb("render", cmd_render, "run one headless stage for iteration; other run.py "
                  "options pass through")
    render.add_argument("build")
    render.add_argument("--stage", choices=RUN_STAGES, default="render")
    render.add_argument("--directions", action="store_true")
    render.add_argument("--samples", type=int, default=128)
    render.add_argument("--pack", action="store_true",
                        help="pack the stage's sheet afterwards (render, belt, structure, rotated)")
    render.add_argument("--shadow-opacity", type=float, default=None,
                        help="with --pack, for experiments only; shipped shadows pack at 1.0")

    run = verb("run", cmd_run, "the full pipeline per build: plan, model gates, render, pack, "
               "budget, placement, receipt and render gates of the production profile")
    run.add_argument("builds", nargs="+", metavar="build")
    run.add_argument("--directions", action="store_true")
    run.add_argument("--samples", type=int, default=128)
    run.add_argument("--shadow-opacity", type=float, default=None,
                     help="experiments only; shipped shadows pack at 1.0")
    run.add_argument("--force", action="store_true", help="redo every cached step")
    run.add_argument("--turntable", action="store_true")
    run.add_argument("--full-review", action="store_true", help="turntable and game-size context")
    run.add_argument("--archive", action="store_true")

    verify = verb("verify", cmd_verify, "run a verification profile; --list names its gates")
    verify.add_argument("build", nargs="?")
    verify.add_argument("--profile", choices=("production", "expert", "maintainer"),
                        default="production")
    verify.add_argument("--set", choices=("model", "render", "tools", "all"), default="all",
                        help="only the profile's gates at this stage")
    verify.add_argument("--list", action="store_true", help="list the profile's gates, run nothing")
    verify.add_argument("--show", metavar="GATE", help="print one gate's definition")
    verify.add_argument("--dry-run", action="store_true", help="print each gate's command")
    verify.add_argument("--full", action="store_true", help="stream each gate's output")
    verify.add_argument("--tiles", type=int, default=None, help="tone footprint; default the width")
    verify.add_argument("--frame", default=None, help="tone frame; default base frame 0")
    verify.add_argument("--stride", type=int, default=None, help="clearance frame stride")

    diag = verb("diag", cmd_diag, "run a measurement tool that cannot fail; --list names them")
    diag.add_argument("--list", action="store_true")
    diag.add_argument("tool", nargs="?")
    diag.add_argument("rest", nargs=argparse.REMAINDER)

    review = verb("review", cmd_review, "render a saved candidate's review packet and record "
                  "the reviewer's verdict")
    review.add_argument("build")
    mode = review.add_mutually_exclusive_group(required=True)
    mode.add_argument("--source")
    mode.add_argument("--capture", help=argparse.SUPPRESS)
    mode.add_argument("--accept-expert", action="store_true",
                      help="record the owner's acceptance of the parts finish-certified refused, "
                           "where the expert finish evidence clears every reason")
    mode.add_argument("--accept-owner", action="store_true",
                      help="record the owner's acceptance of the latest prepared review packet, "
                           "after they have looked at its board; no reviewer verdict")
    mode.add_argument("--critique", metavar="FILE",
                      help="record an independent critique "
                           "against the latest prepared review packet; advice only")
    review.add_argument("--packet", help="with --accept-owner or --critique: the packet folder")
    review.add_argument("--preview", action="store_true",
                        help="with --source: render output frame 0 of every view and write the "
                             "game-size images and the outline share beside the vanilla peers, "
                             "not a packet; of the checks only review.json supplied_geometry, "
                             "and no review state changes")
    review.add_argument("--form", action="store_true",
                        help="with --source: prepare an independent form critique packet")

    promote = verb("promote", cmd_promote, "replace the master with the accepted candidate")
    promote.add_argument("build")

    status = verb("status", cmd_status, "source pins, accepted review, location and handoff freshness")
    status.add_argument("build")
    status.add_argument("--consumer", help="the consumer folder the receipt's sheets were copied "
                        "into; status compares each sheet's bytes there")

    camera = verb("camera", cmd_camera, "camera profiles: new <name> --tilt <deg> "
                  "[--sun-elevation D] or --from <file.blend> writes <content>/cameras/<name>.toml; "
                  "list names every profile; show <name> prints its resolved values and where "
                  "each came from", content=False)
    camera.add_argument("action", choices=("new", "list", "show"))
    camera.add_argument("name", nargs="?", help="the profile name, such as foundry-30")
    camera.add_argument("--tilt", type=float, help="with new: degrees from vertical, 0 to 90")
    camera.add_argument("--sun-elevation", type=float, dest="sun_elevation",
                        help="with new and --tilt: the sun's elevation for body and shadow; "
                             "default keeps vanilla-45's shadow reach")
    camera.add_argument("--from", dest="source", metavar="FILE",
                        help="with new: read the tilt from this .blend's active scene camera, "
                             "which must be orthographic with no yaw or roll")
    camera.add_argument("--note", help="with new: the profile's note")
    return top


def main(argv: list[str] | None = None) -> int:
    top = parser()
    args, extra = top.parse_known_args(argv)
    if extra:
        if args.command not in PASSTHROUGH:
            top.error(f"unrecognized arguments: {' '.join(extra)}")
        args.extra = extra
    paths.configure(**{name: getattr(args, "root_" + name) for name in paths.ROOTS})
    # The internal tools run as child processes; a root flag reaches them as its variable.
    for name, variable in paths.ROOTS.items():
        if getattr(args, "root_" + name):
            os.environ[variable] = getattr(args, "root_" + name)
    if args.root_blender:
        global BLENDER
        BLENDER = Path(blender())
    # Before any build module is imported: an incompatible content root is refused by name.
    if args.needs_content and not _content_ok():
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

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
  workspace     ingame <loop|batch|connections|heat|inserter>
  accept        review, promote, status, next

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
from forge import worker_admission as workers  # noqa: E402
from forge import paths  # noqa: E402
from forge.gates import blender, system_python  # noqa: E402

BLENDER = Path(blender())

RUN_STAGES = ("source", "render", "review-render", "preview", "turntable", "lua", "geometry",
              "clearance", "occlusion", "efficiency", "digest", "belt", "belt-geometry",
              "structure", "structure-geometry", "rotated", "rotated-geometry", "item",
              "item-geometry", "resource", "resource-geometry")
"""`run.py --stage` choices; `tests/test_forge_cli.py` holds them equal to run.py's."""

NEW_CLASSES = ("building", "item", "resource", "belt", "flora", "robot")
"""`forge new --class` templates (`scripts/standard_scene.py` TEMPLATES). building, belt, flora
and robot are footprints with a pinned `EntitySpec`; item an `ItemSpec`, resource a
`ResourceSpec`."""

INGAME = {"loop": "loop_shot.py", "batch": "batch_shot.py", "connections": "connection_shot.py",
          "heat": "heat_pipe_shot.py", "inserter": "inserter_shot.py"}
"""`forge ingame <tool>`: the in-game capture scripts under `scripts/ingame/`."""

PASSTHROUGH = ("render", "find", "diag", "scene", "ingame", "library")
"""Verbs whose unrecognised options go on to the internal tool they run."""


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def _run(argv: list[str]) -> int:
    return workers.run(argv, executable=BLENDER, cwd=ROOT, check=False).returncode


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

This brief holds current decisions only. Revisions, critique rounds and superseded measurements
go in `log.md`. Tag each decision `[owner YYYY-MM-DD]`, `[project: <source>]` or
`[agent proposal]`; an untagged item is never owner authority.

<!-- plugin-only
Stage 0, before this brief is approved: follow `model-form.md` step 1 to settle the process,
internal material flow, what the body hides, and how each moving part loops behind an occluder.
Draw no miniature conveyors around the perimeter; the game's belts and inserters do that job.
-->

## Role

What the building does in the game, from its prototype, recipe and locale text.

## Footprint and massing

{width} x {depth} tiles, about {height} tiles tall. The two or three masses its job dictates, and
the visual overhang permitted per side.

## Three reads

1. Silhouette: what a player names from its outline alone at game size.
2. Working state: what changes between idle and working.
3. Material: the primary material and the surface share it sets.

## Working cycle

Flow in, process, flow out; each moving part, its job and the opening it works in; loop or
stroke cycle and frame count. A building with no animated or working layer writes "none".

<!-- ## Shipping composites
Only when the building ships a runtime layer outside the Forge passes (smoke, fire, an overlay):
remove this comment's markers, list every shipping state (idle beside working) and name the
bundle compositor in review.json runtime_composite.

| State | Runtime layers | Motion |
|---|---|---|
| idle | none | still |
| working | smoke | loop |
-->

## Detail allow-list

Every visible component; anything not listed is not modelled.

| Component | Job or connection | Game-size read |
|---|---|---|
| Body | replace with its job | replace with what reads at 64 px |

## Technique plan

One row per visible part, named as its objects are named, and one per material role.

| Element | Target | Candidates | Choice | Finish | Proof |
|---|---|---|---|---|---|
| Body | peer feature it must match | two ways to build it | the one that reads closest | profile, material, wear, detail | close-up and game-size crop |

## Neighbours

The two to five vanilla peers in `review.json` vanilla_peers, what each demonstrates, and any
approved mod peers.

## References

Files under `references/`, each listed in `review.json` design_references.
"""

LOG = """# {id} log

History for `brief.md`, which keeps only current decisions. Newest entry first.

## Revisions

| Date | Change | By |
|---|---|---|

## Critique rounds

| Date | Stage | Round | Verdict | Findings acted on |
|---|---|---|---|---|

## Superseded measurements

Measurements and decisions the brief no longer holds, each with its date and what replaced it.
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
    kind = getattr(args, "render_class", "building") or "building"
    code = _blender_script(ROOT / "scripts" / "standard_scene.py",
                           ["--empty", "--build", args.build, "--class", kind,
                            "--tiles", str(width), str(depth),
                            "--height", str(args.height), "--out", str(master)])
    if code or not master.is_file():
        shutil.rmtree(bundle, ignore_errors=True)
        print(f"Blender could not write the master {master}; nothing was created",
              file=sys.stderr)
        return code or 2
    (bundle / "brief.md").write_text(BRIEF.format(id=args.build, width=width, depth=depth,
                                                  height=args.height), encoding="utf-8")
    (bundle / "log.md").write_text(LOG.format(id=args.build), encoding="utf-8")
    review = {
        "asset_class": kind,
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
    }
    (bundle / "review.json").write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    style_path, style_note = _claim_style(content / args.project, args.project, args.build)
    doc = (f"{args.build}: a {width}x{depth} {kind} rendered from its saved master, "
           f"{master.name}.\n\nWritten by `forge new`. The master starts as the standard scene "
           "with no model; author a candidate,\nreview it with `forge review`, and `forge "
           "promote` replaces the master and this pin.")
    text = _adapter(args.build, (width, depth), args.height, master.name, _sha(master),
                    args.views, args.authorization, doc=doc, mod=args.mod) + REVIEW_EVIDENCE
    adapter = bundle / "builds" / f"{args.build}.py"
    adapter.write_text(text, encoding="utf-8")
    print(json.dumps({"bundle": str(bundle), "adapter": str(adapter), "master": str(master),
                      "brief": str(bundle / "brief.md"), "log": str(bundle / "log.md"),
                      "review": str(bundle / "review.json"),
                      "before_review": CONNECTIONS_HINT,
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


def _footprintless_bundle(args: argparse.Namespace, why: str) -> tuple[Path, Path] | int:
    """The content root and the new bundle folder for an item or resource, or the exit code
    after saying why there is none: such a class takes no --source, --tiles or --views."""
    if args.source or args.tiles is not None or args.views != "fixed":
        print(f"forge new --class {args.render_class} takes no --source, --tiles or --views: "
              f"{why}", file=sys.stderr)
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
    return content, bundle


def _new_item(args: argparse.Namespace) -> int:
    """A new item bundle in the content root: brief, item review data, an empty item master
    and an adapter declaring ITEM pinned to it (`forge.item`)."""
    found = _footprintless_bundle(args, "an item has no footprint and one camera")
    if isinstance(found, int):
        return found
    content, bundle = found
    master = bundle / f"{args.build}.blend"
    (bundle / "builds").mkdir(parents=True)
    (bundle / "references").mkdir()
    code = _blender_script(ROOT / "scripts" / "standard_scene.py",
                           ["--empty", "--class", "item", "--build", args.build,
                            "--out", str(master)])
    if code or not master.is_file():
        shutil.rmtree(bundle, ignore_errors=True)
        print(f"Blender could not write the master {master}; nothing was created",
              file=sys.stderr)
        return code or 2
    (bundle / "brief.md").write_text(ITEM_BRIEF.format(id=args.build), encoding="utf-8")
    (bundle / "log.md").write_text(LOG.format(id=args.build), encoding="utf-8")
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
                      "brief": str(bundle / "brief.md"), "log": str(bundle / "log.md"),
                      "review": str(bundle / "review.json"),
                      "style": str(style_path), "style_change": style_note}, indent=2))
    return 0


RESOURCE_BRIEF = """# {id}

**Status: DRAFT v1, awaiting approval. No modelling until this is signed off.**

## Role

The resource: its prototype, what mines it, the ground it is placed on and `stage_counts`.

## Minerals

The host mineral and any accent, their forms at 32 px and how they read on the ground.

## Stages

How the richest row (0) thins to the poorest (7): coverage per row and the depleted fragments.

## Packing

The ground colour, the shadow umber, the grit palette and the accent band (`RESOURCE` in
`builds/{id}.py`).

## References

Files under `references/`, each listed in `review.json` design_references.
"""


def _resource_adapter(build: str, relative: str, sha: str, mod: str | None, doc: str) -> str:
    mod_line = f"\n    mod={mod.strip('_')!r}," if mod else ""
    return (f'"""{doc}"""\n\n'
            "from forge.resource import ResourceSpec\nfrom forge.sources import BlendSource\n\n"
            f"RESOURCE = ResourceSpec(\n    id={build!r},{mod_line}\n"
            f"    source=BlendSource(\n        path={relative!r},\n"
            f"        expected_sha256={sha!r},\n    ),\n)\n")


def _new_resource(args: argparse.Namespace) -> int:
    """A new resource bundle in the content root: brief, review data, the 8x8 template master
    (`Clusters` and 64 `Grid/Cell_s<st>v<vr>` cells) and an adapter declaring RESOURCE pinned to
    it (`forge.resource`)."""
    found = _footprintless_bundle(args, "a resource sheet's cells are 2x2 tiles under one camera")
    if isinstance(found, int):
        return found
    content, bundle = found
    master = bundle / f"{args.build}.blend"
    (bundle / "builds").mkdir(parents=True)
    (bundle / "references").mkdir()
    code = _blender_script(ROOT / "scripts" / "standard_scene.py",
                           ["--empty", "--build", args.build, "--class", "resource",
                            "--out", str(master)])
    if code or not master.is_file():
        shutil.rmtree(bundle, ignore_errors=True)
        print(f"Blender could not write the master {master}; nothing was created",
              file=sys.stderr)
        return code or 2
    (bundle / "brief.md").write_text(RESOURCE_BRIEF.format(id=args.build), encoding="utf-8")
    (bundle / "log.md").write_text(LOG.format(id=args.build), encoding="utf-8")
    review = {"asset_class": "resource", "brief": "brief.md", "design_references": []}
    (bundle / "review.json").write_text(json.dumps(review, indent=2) + "\n", encoding="utf-8")
    style_path, style_note = _claim_style(content / args.project, args.project, args.build)
    doc = (f"{args.build}: an 8x8 resource sheet rendered cell by cell from its saved master, "
           f"{master.name}.\n\nWritten by `forge new --class resource`. Prove the Clusters "
           "pieces with `forge render <id> --stage\nresource-geometry`, fill the 64 cells, then "
           "`forge render <id> --stage resource` packs the sheet.")
    adapter = bundle / "builds" / f"{args.build}.py"
    adapter.write_text(_resource_adapter(args.build, master.name, _sha(master), args.mod, doc),
                       encoding="utf-8")
    print(json.dumps({"bundle": str(bundle), "adapter": str(adapter), "master": str(master),
                      "brief": str(bundle / "brief.md"), "log": str(bundle / "log.md"),
                      "review": str(bundle / "review.json"),
                      "style": str(style_path), "style_change": style_note}, indent=2))
    return 0


def _claim_style(project_dir: Path, project: str, build: str) -> tuple[Path, str]:
    """Make the project's style profile claim the new build: write a vanilla-toned profile when
    the project has none, or list the build under `extra_builds` when the profile's prefix does
    not already claim it. The tone gate judges a build only against its own project's band."""
    from forge.style_scaffold import scaffold_profile

    project_dir.mkdir(parents=True, exist_ok=True)
    materials = project_dir / "materials.toml"
    if not materials.exists() and not (project_dir / "_shared/materials.py").is_file():
        materials.write_text('schema = 1\nextends = "core"\ncore_version = ">=1,<2"\nversion = 1\n',
                             encoding="utf-8")
    path = project_dir / "style.json"
    if not path.is_file():
        path.write_text(json.dumps(scaffold_profile(project, build), indent=2) + "\n",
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
    kind = getattr(args, "render_class", "building") or "building"
    if kind == "item":
        return _new_item(args)
    if kind == "resource":
        return _new_resource(args)
    if args.tiles is None:
        print(f"forge new: a {kind} needs --tiles WxD, its footprint", file=sys.stderr)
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
        result = workers.run(
            [str(BLENDER), "-b", "--python-exit-code", "1", str(path),
             "--python", str(Path(inspection.__file__)), "--", str(details)], stage="inspect",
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
    code = _blender(args.build, "source")
    if code:
        return code
    from forge import library_assets
    return library_assets.refresh_deps_for_validate(args.build)


# ------------------------------------------------------------------------------- export

PACKERS = {"render": "pack.py", "belt": "pack_belt.py", "structure": "pack_structure.py",
           "rotated": "pack_rotated.py", "item": "pack_item.py", "resource": "pack_resource.py",
           "resource-geometry": "pack_resource.py"}
"""The packer that turns each sheet-producing stage's passes into the shipped sheet."""
PACKED = ("item", "resource", "resource-geometry")
"""Stages `forge render` always packs: the item stills, the resource cells and the resource
proof pieces are not an output on their own."""
PACKER_FLAGS = {"resource-geometry": ("--proof",)}
"""Packer flags per stage: the resource proof board."""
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
        return _run(_python(PACKERS[args.stage], args.build,
                            *PACKER_FLAGS.get(args.stage, ()), *out))
    opacity = _shadow_opacity(args.build, args.shadow_opacity)
    code = _run(_python(PACKERS[args.stage], args.build, "--shadow-opacity", str(opacity), *out))
    if not code and args.stage == "render":
        from forge import entities
        from forge.budget import packed_notice
        spec = entities.load(args.build).SPEC
        root = ROOT / out[1] if out else paths.out_dir()
        if text := packed_notice(args.build, spec, root / spec.id):
            print(text)
    return code


def cmd_ingame(args: argparse.Namespace) -> int:
    """Run one in-game capture script under `scripts/ingame/` (`INGAME`) with the rest of the
    command line: its own subcommand and flags, such as `run --project <id> --entity <name>`."""
    script = Path("ingame") / INGAME[args.tool]
    if not (ROOT / "scripts" / script).is_file():
        print(f"forge ingame {args.tool} needs the Factorio workspace capture tools. "
              "For a Blender preview use forge capture <build> --mode blender. "
              "Inspect the installed mod in Factorio for an in-game check.", file=sys.stderr)
        return 2
    return _run(_python(str(script), *args.rest, *args.extra))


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
    from forge.review_flow import (ReviewFindings, accept_owner, review,
                                   capture_review, critique_review, preview)
    fresh, reuse = getattr(args, "fresh", False), getattr(args, "reuse_render", None)
    if (fresh or reuse) and (not args.source or args.preview or args.form or args.packet):
        raise SystemExit("--fresh and --reuse-render require a full source review")
    if args.preview and (not args.source or args.packet):
        raise SystemExit("forge review: --preview renders a --source candidate and binds no packet")
    if args.form and (not args.source or args.packet or args.preview):
        raise SystemExit("forge review: --form requires --source and prepares a critique packet")
    scope = {key: getattr(args, "preview_" + key, None)
             for key in ("facings", "frames", "passes") if getattr(args, "preview_" + key, None)}
    if scope and not args.preview:
        raise SystemExit("review selectors require --preview")
    if args.preview:
        result = preview(args.build, Path(args.source), **scope)
        _supplied_table(result.get("supplied_geometry"))
        _fill_table(result.get("footprint_fill"))
        _tree_table(result.get("tree_shape"))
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
            raise ValueError("--accept-expert is retired with the slow finish checks: use the "
                             "moving version of the material, or name the part in the build's "
                             "FINISH_ALLOW with the reason")
        if args.capture:
            result = capture_review(args.build, Path(args.capture))
        else:
            result = review(args.build, Path(args.source), form=True) if args.form else review(
                args.build, Path(args.source), **({"fresh": True} if fresh else {}),
                **({"reuse_render": Path(reuse)} if reuse else {}))
    except ReviewFindings as exc:
        _richness_table(exc.packet)
        _fill_table(_fill_record(exc.packet))
        _tree_table(_tree_record(exc.packet))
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
        _fill_table(_fill_record(Path(result["packet"])))
        _tree_table(_tree_record(Path(result["packet"])))
        _supplied_table(result.get("supplied_geometry"))
    print(json.dumps(result, indent=2))
    return 0


def _supplied_table(record: dict | None) -> None:
    """The kept, changed and replaced table of `review.json` `supplied_geometry` on stderr, so
    stdout stays one JSON document."""
    if record is not None:
        print(f"Supplied geometry ({record['file']}):\n{record['table']}", file=sys.stderr)


def _fill_record(packet: Path | None) -> dict | None:
    """The packet's footprint-fill record (`forge.review_packet.FILL_REPORT`), or None."""
    from forge.review_packet import FILL_REPORT
    return _packet_record(packet, FILL_REPORT)


def _tree_record(packet: Path | None) -> dict | None:
    """The packet's tree-shape record (`forge.review_packet.TREE_REPORT`), or None."""
    from forge.review_packet import TREE_REPORT
    return _packet_record(packet, TREE_REPORT)


def _packet_record(packet: Path | None, name: str) -> dict | None:
    path = packet / name if packet else None
    if path is None or not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _fill_table(record: dict | None) -> None:
    """The footprint-fill figure of each shipping view on stderr, so stdout stays one JSON
    document. Nothing when the review did not reach the gate."""
    from forge import footprint_fill
    if record is not None:
        print(footprint_fill.table(record), file=sys.stderr)


def _tree_table(record: dict | None) -> None:
    """The crown depth and trunk width of each shipping view on stderr, as `_fill_table` prints
    its figure."""
    from forge import tree_shape
    if record is not None:
        print(tree_shape.table(record), file=sys.stderr)


def _richness_table(packet: Path | None) -> None:
    """The packet's richness table on stderr, so stdout stays one JSON document."""
    from forge import richness
    path = packet / richness.NAME if packet else None
    if path is not None and path.is_file():
        print(richness.table(json.loads(path.read_text(encoding="utf-8"))), file=sys.stderr)


def _review_stage(build: str) -> dict:
    """The build's review stage and critique rounds per stage from `review-state.json`, schema 1
    read as schema 2. Stage `new` when the build has no review state yet."""
    from forge.review_flow import MAX_CRITIQUE_ROUNDS
    from forge.review_gate import read_state, upgrade_state
    stored = read_state(build)
    state = upgrade_state(stored) if stored else {}
    return {"stage": state.get("stage", "new"), "critique_rounds": state.get("critique_rounds"),
            "failures": state.get("failures", 0), "accepted": state.get("accepted"),
            "last_failed": state.get("last_failed"), "cap": MAX_CRITIQUE_ROUNDS}


def _stage_line(row: dict) -> str:
    if row["stage"] == "new":
        return "stage: new (no reviews yet)"
    rounds = ", ".join(f"{name}: {count}/{row['cap']}"
                       for name, count in row["critique_rounds"].items())
    return f"stage: {row['stage']}; critique rounds {rounds}"


def cmd_status(args: argparse.Namespace) -> int:
    from forge.review_flow import status
    from forge.promote import preview_current
    consumer = Path(args.consumer) if args.consumer else None
    result = status(args.build, consumer)
    result["preview_current"] = preview_current(args.build)
    try:
        row = _review_stage(args.build)
    except (ValueError, paths.NoBundle) as exc:
        print(f"stage: unavailable ({exc})", file=sys.stderr)
    else:
        result["stage"] = row["stage"]
        result["critique_rounds"] = row["critique_rounds"]
        # On stderr, so stdout stays one JSON document.
        print(_stage_line(row), file=sys.stderr)
    print(json.dumps(result, indent=2))
    if text := _memory_notice(args.build):
        print(text, file=sys.stderr)
    return 0


def _memory_notice(build: str) -> str | None:
    """The memory checklist of the last packed output (`forge.budget.packed_notice`), None when it
    is under the limit or nothing is packed. It prices the sheets themselves, because an older
    receipt holds no checklist and `render --pack` removes the receipt."""
    from forge import entities
    from forge.budget import packed_notice
    spec = getattr(entities.load(build), "SPEC", None)
    if spec is None:
        return None
    root = paths.out_dir() / spec.id
    if not (root / "sheet-metadata.json").is_file():
        return None
    return packed_notice(build, spec, root)


def _latest_candidate(bundle: Path) -> Path | None:
    """The most recently saved `.blend` under the bundle's `candidate/` folder."""
    folder = bundle / "candidate"
    found = [p for p in folder.rglob("*.blend") if p.is_file()] if folder.is_dir() else []
    return max(found, key=lambda p: p.stat().st_mtime_ns) if found else None


def _packet_for(review_root: Path, build: str, stage: str, source_sha: str) -> Path | None:
    """The newest prepared `stage` packet of `build`, when it was made from `source_sha`."""
    from forge.review_flow import _latest_packet
    try:
        packet = _latest_packet(review_root, build, stage)
        manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return packet if (manifest.get("source_sha256") or "").upper() == source_sha else None


def _packet_verdict(packet: Path, stage: str) -> str | None:
    """The verdict of the critique recorded against the packet as it stands, if any."""
    from forge.review_flow import _critique_name
    from forge.review_gate import digest
    try:
        record = json.loads((packet / _critique_name(stage)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    current = record.get("manifest_sha256") == digest(packet / "manifest.json")
    return record.get("verdict") if current else None


def _receipt(build: str, spec, item: bool, accepted: str | None) -> tuple[bool, str, str]:
    """Whether the build's output receipt is current, why not, and the command that renews it."""
    if item:
        from forge import item_review
        result = item_review.receipt_status(build, spec, paths.out_dir())
        command = f"forge render {build} --stage item"
    else:
        from forge.workflow import handoff
        result = handoff(build, spec, paths.out_dir(), accepted)
        command = f"forge run {build}"
    reason = result.get("reason") or "the receipt no longer matches its sources or outputs"
    return bool(result.get("current")), str(reason), command


CONNECTIONS_HINT = (
    'Check the prototype before review. Set review.json "connections" to [] only for no '
    'fluid or heat ports. Otherwise declare the north-facing connections, rotatable and hosts '
    '(render-contract.md, Review declaration).'
)


def _resource_steps(build: str) -> str:
    return ("Resource stages render the pinned source. For candidate evidence first pin the "
            "candidate in a disposable bundle copy and verify its digest. In that copy use "
            f"forge render {build} --stage resource-geometry "
            f"for the Clusters proof, then forge render {build} --stage resource for the sheet. "
            "Review the packed evidence with the owner before replacing and repinning the master.")


def next_step(build: str) -> dict:
    """The next action for `build` and its command, read from state on disk only: the bundle's
    brief and newest candidate, `review-state.json`, prepared review packets and the output
    receipt. Writes nothing.

    Resources require manual source verification. For packet builds handle escalation,
    promotion and receipt freshness before new reviews. Only entities take form review."""
    from forge import entities
    from forge.review_flow import CRITIQUE_PASSES
    from forge.sources import blend_sources, sha256
    found = entities.find(build)
    module = entities.load(build)
    spec = getattr(module, "SPEC", None)
    item = spec is None and hasattr(module, "ITEM")
    if item:
        spec = module.ITEM
    bundle = found.bundle
    row = _review_stage(build)
    stage, rounds, cap = row["stage"], row["critique_rounds"] or {}, row["cap"]
    result = {"build": found.id, "bundle": paths.display(bundle) if bundle else None,
              "stage": stage, "critique_rounds": row["critique_rounds"], "cap": cap,
              "failures": row["failures"], "candidate": None}

    def step(action: str, reason: str, command: str | None = None) -> dict:
        return {**result, "action": action, "reason": reason, "command": command}

    if bundle is None:
        return step("bundle", f"{build} is in no bundle; review and promotion need one")
    if not (bundle / "brief.md").is_file():
        return step("brief", f"write {paths.display(bundle / 'brief.md')} and have it approved "
                    "before modelling")
    if spec is None:
        if not hasattr(module, "RESOURCE"):
            raise ValueError(f"{build} declares no SPEC, ITEM or RESOURCE")
        candidate = _latest_candidate(bundle)
        result["candidate"] = paths.display(candidate) if candidate else None
        return step("resource", _resource_steps(build))
    if row["failures"] >= 6:
        return step("escalate", f"{row['failures']} failed reviews recorded; stop and revisit "
                    "the brief with the owner")
    if rounds.get(stage, 0) >= cap:
        return step("escalate", f"{stage} critique cap reached ({rounds[stage]}/{cap}) without "
                    "present or approve with fixes; take the open findings to the owner, whose "
                    "acceptance or recorded reset clears the cap")
    pins = {source.expected_sha256.upper() for source in blend_sources(spec.source)}
    accepted = (row["accepted"] or {}).get("source_sha256")
    accepted = accepted.upper() if accepted else None
    promoted = bool(accepted) and (stage == "promoted" or accepted in pins)
    if accepted and not promoted:
        return step("promote", "the accepted candidate has not replaced the master yet",
                    f"forge promote {build}")
    candidate = _latest_candidate(bundle)
    source_sha = sha256(candidate).upper() if candidate else None
    result["candidate"] = paths.display(candidate) if candidate else None
    if promoted:
        current, why, command = _receipt(build, spec, item, accepted)
        if not current:
            return step("run", f"the promoted master's outputs are stale: {why}", command)
        if candidate is None or source_sha in pins:
            return step("up-to-date", "promoted, and its receipt is current")
    review_stage = "full" if item or stage == "full" else "form"
    if candidate is None or source_sha in pins:
        return step("author", f"save a revised .blend in {paths.display(bundle / 'candidate')} "
                    f"(a copy of the master for a revision), then run its {review_stage} review")
    if not item:
        from forge.review_packet import _connections, ReviewFindings
        try:
            config = json.loads(paths.review_config(build).read_text(encoding="utf-8"))
            if not isinstance(config, dict):
                return step("declaration", "review.json must be an object")
            _connections(config, spec)
        except ReviewFindings as exc:
            return step("declaration", " ".join(exc.findings))
        except (OSError, ValueError) as exc:
            return step("declaration", f"Check review.json: {exc}")
    review = (f'forge review {build} --source "{candidate}"'
              + (" --form" if review_stage == "form" else ""))
    if ((row["last_failed"] or {}).get("source") or "").upper() == source_sha:
        return step("revise", "the last review of this candidate failed its checks; fix the "
                    "findings, save the candidate and review it again", review)
    root = (paths.out_dir(build if item else spec.id) / "review").resolve()
    packet = _packet_for(root, build, review_stage, source_sha)
    if packet is None:
        return step(f"{review_stage}-review",
                    f"the newest candidate has no prepared {review_stage} review packet", review)
    verdict = _packet_verdict(packet, review_stage)
    if verdict is None:
        return step("critique", f"an independent critic reviews the {review_stage} packet "
                    f"{paths.display(packet)}; record its critique against that packet",
                    f'forge review {build} --critique <critique.json> --packet "{packet}"')
    if verdict in CRITIQUE_PASSES:
        return step("owner-acceptance", f"critique verdict {verdict}; the owner looks at the "
                    "packet's board and accepts it",
                    f'forge review {build} --accept-owner --packet "{packet}"')
    return step("revise", f"{review_stage} critique verdict {verdict} (round "
                f"{rounds.get(review_stage, 0)}/{cap}); revise the candidate, save it and "
                "review it again", review)


def cmd_next(args: argparse.Namespace) -> int:
    from forge import entities
    try:
        result = next_step(args.build)
    except (entities.UnknownBuild, ValueError, paths.NoBundle) as exc:
        print(f"forge next: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"build: {result['build']}")
    print(_stage_line(result))
    print(f"next: {result['action']}: {result['reason']}")
    if result["command"]:
        print(f"  {result['command']}")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    from forge.promote import cmd_capture as run
    return run(args)


def cmd_library(args: argparse.Namespace) -> int:
    from forge import library_assets
    return library_assets.cmd_library(args)


def cmd_promote(args: argparse.Namespace) -> int:
    from forge import frame_reuse
    from forge.review_flow import promote
    print(json.dumps(frame_reuse.promote(args.build, promote), indent=2))
    return 0


def _migrate_module():
    import importlib.util
    cached = sys.modules.get("migrate_v3")
    if cached is not None:
        return cached
    spec = importlib.util.spec_from_file_location(
        "migrate_v3", Path(__file__).resolve().with_name("migrate_v3.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["migrate_v3"] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop("migrate_v3", None)
        raise
    return module


def cmd_convert_to_blend(args: argparse.Namespace) -> int:
    from forge import convert
    return convert.cmd_convert_to_blend(args)


def cmd_migrate(args: argparse.Namespace) -> int:
    return _migrate_module().cmd_migrate(args)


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

    from forge import storage
    report = verb("storage", storage.command, "inventory output by asset and attempt family or save a rollback copy without deleting files",
                  content=False)
    recovery = report.add_mutually_exclusive_group()
    recovery.add_argument("--archive-unbound", metavar="BUILD",
                          help="preserve an unmatched old acceptance and allow its replacement")
    recovery.add_argument("--save-rollback", type=Path, metavar="PACKET",
                        help="copy a trusted review source and visual, then reopen in Blender to check dependencies")
    report.add_argument("--csv", action="store_true", help="print one row per family, with logical byte counts")

    report.add_argument("--retirement-plan", type=Path, action="append", default=[], metavar="DIR",
                        help="dry run only. Check handoffs in DIR and verify accepted masters. Repeat for more handoffs.")
    report.add_argument("--records", type=Path, action="append", default=[], metavar="DIR",
                        help="with --retirement-plan, check additional documents for explicit references")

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
    new.add_argument("--class", dest="render_class", choices=NEW_CLASSES,
                     default="building", help="the template: building, the default, viewed "
                     "through Khronos PBR Neutral; item, an item icon and its belt pictures in "
                     "the item studio (forge.item); resource, an 8x8 ore sheet's Clusters and 64 "
                     "cells (forge.resource); belt, flora or robot on the standard rig. item and "
                     "resource take no footprint")
    new.add_argument("--tiles", type=_tiles, help="footprint, WxD tiles; required for a building, "
                     "belt, flora or robot")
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
                "the material library; --project <id> or --build <id> lists that project's "
                "material library classes first, with the call a build writes")
    find.add_argument("query", nargs="*")

    scene = verb("scene", cmd_scene, "the standard scene and the live Blender session: "
                 "standard <build> writes the source in the standard rig to a disposable .blend; "
                 "check <build> compares each view's rigged scene with the scene standard; "
                 "gui starts a visible Blender with the MCP add-on; health [--source <file>], "
                 "reload <build>, code <file> and shot <png> act on the live session; "
                 "swap <object> --from <file.blend|mesh> replaces an object's mesh in place, "
                 "keeping its transform, modifiers and materials; import-mesh <glb|obj|fbx> "
                 "--tiles W [--decimate N] [--fill-holes] imports, normalizes and inspects a mesh; "
                 "lease [--label <name>] prints another port for an agent's own Blender "
                 "(FORGE_MCP_PORT), release <port> [--discard] closes its Blender and frees it, "
                 "and reap ends Forge-started Blenders that have hung for an hour",
                 content=False)
    scene.add_argument("action", choices=("standard", "check", "gui", "health", "reload", "code",
                                          "shot", "swap", "import-mesh", "lease", "release",
                                          "reap"))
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
    # Retired; it only says what replaced it, and goes in the next engine series.
    mode.add_argument("--accept-expert", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--accept-owner", action="store_true",
                      help="record the owner's acceptance of the latest prepared review packet, "
                           "after they have looked at its board; no reviewer verdict")
    mode.add_argument("--critique", metavar="FILE",
                      help="record an independent critique "
                           "against the latest prepared review packet; advice only")
    review.add_argument("--packet", help="with --accept-owner or --critique: the packet folder")
    mode = review.add_mutually_exclusive_group()
    mode.add_argument("--fresh", action="store_true", help="new clean review even when a packet is pending")
    mode.add_argument("--reuse-render", metavar="ATTEMPT", help="verify prior raw layers after a footprint exception")
    for key in ("facings", "frames", "passes"):
        review.add_argument("--preview-" + key, help=f"comma-separated preview {key} (frames start at 0)")
    review.add_argument("--preview", action="store_true",
                        help="entities only, with --source: render output frame 0 of every view and write the "
                             "game-size images and the outline share beside the vanilla peers, "
                             "not a packet; of the checks only review.json supplied_geometry, "
                             "and no review state changes")
    review.add_argument("--form", action="store_true",
                        help="entities only, with --source: prepare an independent form critique packet")

    capture = verb("capture", cmd_capture,
                   "save the approval preview from the review packet's Blender pictures, "
                   "without starting the game")
    from forge.promote import capture_arguments
    capture_arguments(capture)

    promote = verb("promote", cmd_promote, "replace the master with the accepted candidate")
    promote.add_argument("build")

    from forge import convert
    convert.convert_arguments(verb(
        "convert-to-blend", cmd_convert_to_blend,
        "convert a procedural build to a pinned .blend master on exact render parity"))
    _migrate_module().migrate_arguments(verb(
        "migrate", cmd_migrate,
        "bundle migration; --wave 1 cleans promoted bundles (dry run unless --apply)"))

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

    step = verb("next", cmd_next, "the next action for a build and its command, read from its "
                "brief, newest candidate, review state, review packets and receipt; writes "
                "nothing")
    step.add_argument("build")
    step.add_argument("--json", action="store_true", help="print the result as JSON")

    ingame = verb("ingame", cmd_ingame, "Factorio workspace only. Capture a machine loop, "
                  "a batch of entities or states, fluid connections, heat pipes or an inserter "
                  "chain in an isolated game. After installation 'loop run --live' films the "
                  "building in the live mod. Pass the tool's arguments after its name.",
                  content=False)
    ingame.add_argument("tool", choices=tuple(INGAME))
    ingame.add_argument("rest", nargs=argparse.REMAINDER)

    library = verb("library", cmd_library, "the .blend model and material libraries: list, index, "
                   "append, init, sets, build-materials")
    library.add_argument("rest", nargs=argparse.REMAINDER)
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
    if args.command in ("review", "capture", "promote", "status"):
        from forge import entities
        try:
            module = entities.load(args.build)
        except entities.UnknownBuild as exc:
            top.error(str(exc))
        if hasattr(module, "RESOURCE") and not hasattr(module, "SPEC"):
            top.error(_resource_steps(args.build))
        if (args.command == "review" and (args.form or args.preview) and
                hasattr(module, "ITEM") and not hasattr(module, "SPEC")):
            top.error(f"Use forge review {args.build} --source <candidate.blend> for an item")
    try:
        return args.func(args)
    except workers.AdmissionTimeout as exc:
        return exc.report()


if __name__ == "__main__":
    raise SystemExit(main())

"""The published Forge interface, the engine's identity and the update compatibility rule (BRIEF section 6).

Published means a compatible update keeps it working: a user's build declarations, bundle
helpers, commands and configuration written against one engine version keep working on every
later version in the same series. Everything else in the engine is internal. An internal module,
function, class or script may change or go in any release, and a skill must not teach it.

The published surface:

- `PUBLISHED`: the build declarations and every geometry, material, part, scene and motion
  helper the skills and recipes teach (`tests/test_api_skills.py` scans them). A name listed
  under a module is published; `"*"` publishes every top-level function and class defined in that
  module that does not start with an underscore, and a re-export only when it is listed by name.
  Unlisted names are internal, even in a listed module.
  `INTERNAL` lists the internal names the skills cite, with the reason each is not taught.
- `BUILD_MODULE`: the names a build module defines for the engine to read.
- `COMMANDS`: the `python scripts/forge.py` verbs, with their flags and positional arguments.
  Every other script under `scripts/` is internal and runs only through a verb.
- `configuration()`: the user configuration keys and per-project tables `forge/paths.py` reads,
  with their environment variables and what each names, and the variable that names the config
  file.
- The content root format: `forge-content.toml` with its `engine` range, and bundles at
  `<content>/<project>/<build-id>/` (`forge/paths.py`).

Versions are `MAJOR.MINOR.PATCH`. The series is the major number, or `0.MINOR` while the major
is 0. An update inside a series is compatible: it may add names, parameters with defaults, verbs
and optional flags. It may not remove a published name, rename, reorder or make positional-only a
parameter, change a default, add a required parameter, remove or rename a verb, flag,
configuration key or environment variable, or change behaviour a user relies on. Any of those
needs a new series, with migration notes in `README.md` under "Migrating from <old> to <new>",
and users keep the previous engine until their content is migrated. Local usage counts never
authorize a removal.

`api-surface.json` records the published surface at the version that recorded it. In the same
series the current surface must be compatible with it (`tests/test_api_compat.py`, and
`scripts/publish_plugin.py` before every publish). `python -m forge.api record` refuses an
incompatible surface inside its series, an older version, and a new series without its README
migration notes.
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from . import __version__

ROOT = Path(__file__).resolve().parents[1]
NAME = "blender-forge"
SURFACE = Path(__file__).with_name("api-surface.json")
README = "README.md"
IDENTITY_FILE = "engine.json"
"""Written into a published package by `scripts/publish_plugin.py`; a checkout has none."""

PUBLISHED: dict[str, tuple[str, ...]] = {
    # Build declarations.
    "forge.contract": ("EntitySpec", "Margins", "Projection", "GlowLight", "TintPass", "CarriedShadow",
                       "TILE_PX"),
    "forge.sources": ("BlendSource", "ProceduralSource", "VariantSource"),
    "forge.state_export": ("phases",),
    "forge.views": ("View", "FixedView", "CardinalViews", "RotatedViews", "CustomViews",
                    "AxisCardinalViews"),
    "forge.belt": ("BeltSpec", "CrossSection", "seam_edges", "start_band"),
    "forge.structure": ("StructureSpec", "Cell"),
    "forge.rotated": ("RotatedSpec",),
    "forge.item": ("ItemSpec", "Pose"),
    # Geometry kit (C8).
    "forge.bl.bm": ("arc_band", "attach", "box", "brick", "brick_ring", "brick_run", "cylinder",
                    "emit", "gear_turns", "log_row", "loft", "loft_rings", "loft_shells",
                    "opening_wall", "perimeter_wall", "prism", "revolve", "revolved_opening_wall", "rivet",
                    "rivet_line", "rock", "set_material", "shade_auto", "spin_driver",
                    "spur_gear", "surge_turns", "transport_frames", "tube", "uv_member",
                    "voussoir", "key_channel"),
    "forge.bl.mod": ("array", "bevel", "displace", "slumped", "subsurf", "worn"),
    "forge.bl.geonodes": ("rivet_rows", "edge_curvature_attr", "ground_grime_attr", "seeded_scatter"),
    "forge.geom": ("arch_outline", "cone", "cylinder_between", "dome", "frustum", "loft_solid",
                   "perimeter_solid", "perimeter_stations", "polygon_ring", "ring_solid"),
    "forge.construction": ("revolution",),
    "forge.bl.heat_pipe": ("socket",),
    # Fluid and heat connections: a brief places them and a kit builds and screens them.
    "forge.connections": ("declare", "build", "screen"),
    # Shared finishes, named project sets and construction parts.
    "forge.core_library": ("material_sets", "resolve_role"),
    "forge.bl.core_materials": ("material",),
    "forge.bl.kit": (
        "riveted_seam", "flange_sizes", "bolted_flange", "wheel_sizes", "handwheel",
        "bolted_strap", "bend_sizes", "seam_end_on_bend", "riveted_bend", "riveted_pipe",
        "gear_sizes", "open_gear", "loop_turns", "pegged_bevel_pair", "laced_belt",
        "belt_travel", "plinth_sizes", "cast_plinth", "valve_sizes", "globe_valve",
        "saddle_sizes", "timber_saddle", "sight_glass",
    ),
    # Materials (C3).
    "forge.bl.mat": ("COPPER", "GRIME_LEAD", "GRIME_VERDIGRIS", "LEAD_WORN", "RADIUM",
                     "anchor_objects", "brass_polished", "canal_ceramic", "copper", "ember",
                     "emissive", "firebrick", "island_ids", "matte", "metal", "mud_plaster",
                     "palm_boards", "pbr", "pbr_uv", "pulse", "rubble_stone", "stone_brick",
                     "surface", "timber", "waterline", "wear_sources", "wood_grain",
                     "worn_metal", "worn_metal_group"),
    "forge.bl.materials": ("get",),
    "forge.bl.materials.roles": ("assign",),
    # Parts (C4); the asset-library references teach each module as a whole.
    "forge.bl.parts.cooperage": ("*", "meshing_phase", "meshing_phase_from"),
    "forge.bl.parts.cordage": ("*",),
    "forge.bl.parts.masonry": ("*",),
    "forge.bl.parts.metal": ("*",),
    "forge.bl.parts.pipework": ("*",),
    "forge.bl.parts.structural": ("*",),
    "forge.bl.parts.timber": ("*",),
    "forge.bl.parts.walls": ("*",),
    "forge.bl.parts.coat": ("cover_alpha", "shell_on"),
    "forge.bl.parts.ground": ("deposit",),
    "forge.bl.parts.makehuman": ("Base", "Fit", "Joints", "SIDES", "CURL", "THUMB", "LIMBS",
                                 "load", "load_obj", "load_target", "macro_weights", "morph",
                                 "skeleton", "bone_weights", "to_rig", "close_hands",
                                 "fit_humanoid", "torso_warp", "bone_map", "skin", "split_points",
                                 "eyes", "transfer_weights", "split_by_height", "keep_group",
                                 "outward", "build"),
    # Scene standard (C2): a kit or review script sets up and checks its scene with these.
    "forge.bl.sources": ("prepare",),
    "forge.bl.standard": ("check", "setup"),
    "forge.scene": ("defaults",),
    # Body grade (C2): an authoring pass makes the base-pass compositor with it.
    "forge.bl.grade": ("build",),
    # The chamber look: an authoring pass loads its build's SPEC and lights and grades its scene
    # with it.
    "forge.entities": ("load",),
    "forge.bl.look": ("chamber", "body_ao"),
    # Motion (C9).
    "forge.gear": ("Gear", "check_pair", "meshing_phase", "meshing_phase_from"),
    "forge.bl.anim": ("fcurves", "overshoot", "shipped_frames", "new_action", "hermite", "cyclic"),
    "forge.bl.pose": ("*",),
    "forge.bl.spring_chain": ("*",),
    # Review evidence a new build starts with (C7, `forge new`).
    "forge.bl.evidence": ("construction_stills",),
    # What a moving part's recipe calls to hold its finish still.
    "forge.bl.finish": ("moving_parts", "finish_groups"),
    "forge.bl.materials.wear": ("localize", "hold_rest"),
    "forge.bl.materials.pin": ("pin_parts",),
    "forge.bl.unbake": ("unbake",),
    # Background Blender launch admission taught to render controllers.
    "forge.gates": ("blender",),
    "forge.worker_admission": ("launch", "run"),
}

INTERNAL: dict[str, str] = {
    "forge.bl.mod.union": "the form page names it as the way to join a machine's main casting "
                          "with crisp edges",
    "forge.sheet.ENGINE_SHADOW_STRENGTH": "packers bake belt and structure shadows at it and "
                                          "composites preview at it; the skill names it as where "
                                          "that strength lives",
    "forge.belt.ground_stretch": "the belt renderer applies it to every belt; the skill names "
                                 "it as where the ground stretch is computed",
    "forge.belt.seam_overlap": "the belt packer reads it; the skill names it for the overlap an "
                               "ending row keeps",
    "forge.belt.takes_shadow": "the renderer and packer apply it to ending rows; the skill names "
                               "it as where that rule lives",
    "forge.belt.seam_lift": "the belt packer cuts a north or south seam along it; the skill "
                            "names it as where that line is computed",
    "forge.belt.seam_shortfall": "seam_overlap reads it; the skill names it for the band an "
                                 "ending row fills",
    "forge.belt.structure_spec": "the renderer, packer and wiring derive the structure start "
                                 "rows from it; the skill names it as where that rule lives",
    "forge.sheet.run_end_band": "pack_belt fills an ending row's shortfall with it; the skill "
                                "names it as where that fill happens",
    "forge.bl.bm.TAU": "math.tau; the primitives table names a full-TAU span, not a forge value",
    "forge.bl.mat._image_pbr": "the private body behind pbr and pbr_uv, named in a design note",
    "forge.bl.mat.grime_check": "the finish check runs it; the graph reference names what it "
                                "refuses",
    "forge.bl.mat.worn_timber_group": "the legacy timber group's builder; the graph reference "
                                      "names it for engine maintenance",
    "forge.bl.materials.group": "materials.get calls it; the graph reference names it as where "
                                "a family group is reused",
    "forge.bl.materials.metal.build": "the family group builder; the graph reference names it "
                                      "for changing a group",
    "forge.bl.materials.timber.build": "the family group builder; the graph reference names it "
                                       "for changing a group",
    "forge.materials.sockets": "materials.get calls it; the graph reference names it as where "
                               "socket values come from",
    "forge.bl.parts.masonry.ARRIS": "the module's default rounding, named in a recipe's history; "
                                    "builds pass coursed_run's arris= instead",
    "forge.scene.BUILDING_KHRONOS": "the building grade reads it; the compositing reference "
                                    "cites it as where the khronos_ao defaults live",
    "forge.scene.ITEM_STUDIO": "the item render builds its four lights from it; the compositing "
                               "reference cites it as where the studio is defined",
    "forge.style.building_grade": "the scene standard reads it; the compositing reference cites "
                                  "it as where a project's building preset is resolved",
    "forge.bl.grade.linear": "the render stages build the D9 compositor with it; the references "
                             "cite it as where that compositor is built",
    "forge.scene.GRADE_PARAMETERS": "the scene check compares these; the scene standard cites "
                                    "them as its grade rows",
    "forge.scene.PROJECT_KEYS": "the scene standard cites it as the list of project keys, which "
                                "the skill also states",
    "forge.scene.engine_defaults": "rig.apply reads it; the scene standard cites it as where "
                                   "the defaults are measured",
    "forge.sheet.clip_belt_to_band": "forge render --pack and the engine's frame loaders apply "
                                     "it; the skill names the single implementation",
    "forge.sheet.pack_belt": "forge render --pack runs it; the skill names it for its refusal",
}
"""Engine names the skills cite without teaching a build to call them, and why. Each may change
in any release; a skill that starts teaching one moves it to `PUBLISHED`."""

BUILD_MODULE = ("SPEC", "build", "BELT", "build_belt", "STRUCTURE", "ROTATED",
                "CLEARANCE_ALLOW", "FINISH_ALLOW", "CAMERA", "ITEM", "build_item", "STATE_EXPORT")
"""What a build module defines: `SPEC` and `build(spec)` for a building, `BELT` with
`build_belt(belt, direction)`, `STRUCTURE`, `ROTATED`, optional `CLEARANCE_ALLOW` and
`FINISH_ALLOW` lists, an optional `STATE_EXPORT` for a building's startup and shutdown sheets, an
optional `CAMERA`, the camera profile that overrides its project's (`forge.cameras`), and `ITEM`
with `build_item(ispec)` for an item's icon and pictures (`forge.item`) in a module of its own."""

COMMANDS = ("storage", "setup", "new", "find", "scene", "inspect", "validate", "render", "run", "verify",
            "diag", "review", "capture", "promote", "convert-to-blend", "migrate", "status",
            "camera", "next", "ingame", "library")

CONFIGURATION = {
    "blender": "the Blender executable",
    "factorio_data": "the game's data folder",
    "store": "the folder for work, live hand-offs and default output",
    "content": "the content root",
    "output": "the folder for regenerable output",
    "mcp_config": "the MCP host registration that names the live-session provider",
}
"""What each configuration key names. A new key in `forge.paths.ROOTS` needs a row here."""
CONFIGURATION_TABLES = {
    "runtime": "each content project's shipping mod folder, by project folder",
}
"""What each per-project table names. A new table in `forge.paths.TABLES` needs a row here."""


def configuration() -> dict:
    """Each user configuration key with its environment variable and what it names
    (`forge.paths.ROOTS`), and the variable that names the config file."""
    from . import paths
    missing = sorted((set(paths.ROOTS) - set(CONFIGURATION))
                     | (set(paths.TABLES) - set(CONFIGURATION_TABLES)))
    if missing:
        raise KeyError(f"forge.api.CONFIGURATION names no meaning for {', '.join(missing)}")
    return {"keys": {key: {"env": env, "meaning": CONFIGURATION[key]}
                     for key, env in paths.ROOTS.items()},
            "tables": {key: {"env": env, "meaning": CONFIGURATION_TABLES[key]}
                       for key, env in paths.TABLES.items()},
            "file": paths.CONFIG_ENV}


class IncompatibleSurface(RuntimeError):
    """The published surface changed incompatibly inside one version series."""


# ---------------------------------------------------------------------------- versions

def version_tuple(text: str) -> tuple[int, int, int]:
    """`(MAJOR, MINOR, PATCH)`: the parser `forge.paths` reads content ranges and the engine
    version with."""
    from .paths import _version
    return _version(text)


def series(version: tuple[int, ...]) -> tuple[int, ...]:
    """The compatibility series: the major number, or `0.MINOR` while the major is 0."""
    return (version[0],) if version[0] else (0, version[1])


def series_name(version: tuple[int, ...]) -> str:
    return ".".join(map(str, series(version)))


def next_series(version: tuple[int, ...]) -> tuple[int, int, int]:
    """The first version of the series after `version`'s."""
    return (version[0] + 1, 0, 0) if version[0] else (0, version[1] + 1, 0)


def migration_notes(readme: Path, old: tuple[int, ...], new: tuple[int, ...]) -> str | None:
    """The README's "Migrating from <old series> to <new series>" section text, or None when the
    heading is missing or has nothing under it."""
    if not readme.is_file():
        return None
    title = rf"^(#+)\s+Migrating from {re.escape(series_name(old))} to " \
            rf"{re.escape(series_name(new))}\s*$"
    text = readme.read_text(encoding="utf-8")
    match = re.search(title, text, re.M)
    if not match:
        return None
    level = len(match.group(1))
    following = re.compile(rf"^#{{1,{level}}}\s", re.M).search(text, match.end())
    body = text[match.end():following.start() if following else len(text)].strip()
    return body or None


# ---------------------------------------------------------------------------- identity

def _commit(root: Path) -> str | None:
    try:
        result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def identity(root: Path = ROOT) -> dict:
    """The engine's name, version and commit, for receipts and published metadata.

    A published package carries `engine.json`, written by the publish from the engine commit it
    copied; a checkout reads its Git HEAD."""
    recorded = root / IDENTITY_FILE
    if recorded.is_file():
        data = json.loads(recorded.read_text(encoding="utf-8"))
        return {"name": data.get("name", NAME), "version": data.get("version", __version__),
                "commit": data.get("commit"), "install": "package"}
    return {"name": NAME, "version": __version__, "commit": _commit(root), "install": "checkout"}


# ---------------------------------------------------------------------------- surface

def _module_file(module: str, root: Path) -> Path:
    base = root.joinpath(*module.split("."))
    package = base / "__init__.py"
    return package if package.is_file() else base.with_suffix(".py")


def _decorator(node: ast.ClassDef, wanted: str) -> ast.expr | None:
    for decorator in node.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if name == wanted:
            return decorator
    return None


def _default(node: ast.expr | None) -> str | None:
    return None if node is None else ast.unparse(node)


def _params(args: ast.arguments) -> list[list]:
    """`[name, kind, has_default, default]` per parameter; kind is posonly, pos, *args, kw or
    **kwargs, and default the default's source text."""
    positional = [(a, "posonly") for a in args.posonlyargs] + [(a, "pos") for a in args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    rows = [[a.arg, kind, d is not None, _default(d)] for (a, kind), d in zip(positional, defaults)]
    if args.vararg:
        rows.append([args.vararg.arg, "*args", True, None])
    rows += [[a.arg, "kw", d is not None, _default(d)]
             for a, d in zip(args.kwonlyargs, args.kw_defaults)]
    if args.kwarg:
        rows.append([args.kwarg.arg, "**kwargs", True, None])
    return rows


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _fields(node: ast.ClassDef, decorator: ast.expr) -> list[list]:
    """A dataclass's `__init__` parameters, from its annotated fields: keyword-only after a
    `KW_ONLY` marker, under `kw_only=True`, or for a `field(kw_only=True)`."""
    all_kw = isinstance(decorator, ast.Call) and _default(_keyword(decorator, "kw_only")) == "True"
    rows, after_marker = [], False
    for item in node.body:
        if not (isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)):
            continue
        annotation = ast.unparse(item.annotation)
        if annotation.endswith("KW_ONLY"):
            after_marker = True
            continue
        if annotation.startswith(("ClassVar", "typing.ClassVar")):
            continue
        value, kw = item.value, all_kw or after_marker
        default = _default(value)
        if (isinstance(value, ast.Call) and getattr(value.func, "id", getattr(value.func, "attr", ""))
                == "field"):
            kw = kw or _default(_keyword(value, "kw_only")) == "True"
            given, factory = _keyword(value, "default"), _keyword(value, "default_factory")
            default = (_default(given) if given is not None
                       else f"factory {_default(factory)}" if factory is not None else None)
        rows.append([item.target.id, "kw" if kw else "pos", default is not None, default])
    return rows


def _signature(node: ast.AST) -> dict:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return {"kind": "function", "params": _params(node.args)}
    if isinstance(node, ast.ClassDef):
        row: dict = {"kind": "class", "methods": {}}
        decorator = _decorator(node, "dataclass")
        if decorator is not None:
            row["fields"] = _fields(node, decorator)
        for item in node.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                    not item.name.startswith("_") or item.name == "__init__"):
                params = _params(item.args)
                row["methods"][item.name] = {"kind": "function", "params": params[1:]}
        return row
    return {"kind": "value"}


def _top_level(tree: ast.Module) -> dict[str, ast.AST]:
    """The module's top-level definitions and assignments, and its re-exports: a name imported
    from another forge module (`from .materials.wear import anchor_objects`) maps to its
    `ImportFrom` node."""
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    found[target.id] = node
        elif isinstance(node, ast.ImportFrom) and (
                node.level or (node.module or "").split(".")[0] == "forge"):
            for alias in node.names:
                found.setdefault(alias.asname or alias.name, node)
    return found


def _source_module(module: str, node: ast.ImportFrom, root: Path) -> str:
    if not node.level:
        return node.module or ""
    package = module.split(".")
    if not _module_file(module, root).name == "__init__.py":
        package = package[:-1]
    package = package[:len(package) - (node.level - 1)]
    return ".".join(package + ([node.module] if node.module else []))


def _definition(module: str, name: str, root: Path, depth: int = 0) -> ast.AST | None:
    """The node that defines `module.name`, following re-exports to the module they come from."""
    path = _module_file(module, root)
    if not path.is_file() or depth > 8:
        return None
    node = _top_level(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))).get(name)
    if isinstance(node, ast.ImportFrom):
        original = next(a.name for a in node.names if (a.asname or a.name) == name)
        source = _source_module(module, node, root)
        if _module_file(f"{source}.{original}", root).is_file():
            return None  # a module, not a member
        return _definition(source, original, root, depth + 1)
    return node


def surface(root: Path = ROOT, published: dict[str, tuple[str, ...]] | None = None) -> dict:
    """`{"module.name": signature}` for every published name, read from source without importing
    it, so Blender modules are read in system Python. A listed name that does not exist raises."""
    out: dict[str, dict] = {}
    for module, names in (published or PUBLISHED).items():
        path = _module_file(module, root)
        nodes = _top_level(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        chosen = [name for name in names if name != "*"]
        if "*" in names:
            chosen += sorted(n for n, node in nodes.items() if not n.startswith("_")
                             and n not in chosen and isinstance(
                                 node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        for name in chosen:
            node = _definition(module, name, root)
            if node is None:
                raise IncompatibleSurface(f"{module}.{name} is published but not defined in "
                                          f"{path.relative_to(root).as_posix()}")
            out[f"{module}.{name}"] = _signature(node)
    return out


# ---------------------------------------------------------------------------- commands

def _accepts(nargs) -> tuple[int, float]:
    """How many values an argument takes, as (fewest, most)."""
    return {None: (1, 1), "?": (0, 1), "*": (0, float("inf")), "+": (1, float("inf")),
            argparse.REMAINDER: (0, float("inf")), 0: (0, 0)}.get(
        nargs, (nargs, nargs) if isinstance(nargs, int) else (1, 1))


def _arguments(parser: argparse.ArgumentParser) -> dict:
    """A parser's flags and positional arguments, and its required mutually exclusive groups."""
    options: dict[str, dict] = {}
    positionals: list[list] = []
    for action in parser._actions:
        if isinstance(action, (argparse._HelpAction, argparse._SubParsersAction)):
            continue
        fewest, most = _accepts(action.nargs)
        row = {"values": [fewest, None if most == float("inf") else most],
               "required": bool(action.required),
               "default": None if action.default is None else repr(action.default),
               "choices": sorted(map(str, action.choices)) if action.choices else None}
        if action.option_strings:
            for option in action.option_strings:
                options[option] = row
        else:
            positionals.append([action.dest, row["values"], row["choices"]])
    groups = sorted(sorted(o for a in group._group_actions for o in a.option_strings)
                    for group in parser._mutually_exclusive_groups if group.required)
    return {"options": options, "positionals": positionals, "required_groups": groups}


def _cli(root: Path) -> argparse.ArgumentParser:
    script = root / "scripts" / "forge.py"
    spec = importlib.util.spec_from_file_location("forge_api_cli", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.parser()


def commands(root: Path = ROOT) -> dict:
    """`{"forge": root flags, verb: its arguments}` for every published verb."""
    top = _cli(root)
    verbs = next(a for a in top._actions if isinstance(a, argparse._SubParsersAction)).choices
    missing = [verb for verb in COMMANDS if verb not in verbs]
    if missing:
        raise IncompatibleSurface(f"published verbs missing from scripts/forge.py: {missing}")
    return {"forge": _arguments(top), **{verb: _arguments(verbs[verb]) for verb in COMMANDS}}


def _range_problem(name: str, old: list, new: list) -> str | None:
    most = lambda v: float("inf") if v is None else v  # noqa: E731
    if new[0] > old[0] or most(new[1]) < most(old[1]):
        return f"{name} took {old} values and takes {new}"
    return None


def _command_problems(old: dict, new: dict) -> list[str]:
    problems = []
    for verb, before in sorted(old.items()):
        after = new.get(verb)
        label = "forge" if verb == "forge" else f"forge {verb}"
        if after is None:
            problems.append(f"command {verb!r} removed")
            continue
        for option, row in sorted(before["options"].items()):
            current = after["options"].get(option)
            if current is None:
                problems.append(f"{label}: flag {option} removed")
                continue
            if (problem := _range_problem(f"{label} {option}", row["values"], current["values"])):
                problems.append(problem)
            if current["required"] and not row["required"]:
                problems.append(f"{label}: flag {option} became required")
            if current["default"] != row["default"]:
                problems.append(f"{label}: flag {option} default {row['default']} became "
                                f"{current['default']}")
            if row["choices"] is not None and not set(row["choices"]) <= set(
                    current["choices"] or row["choices"]):
                gone = sorted(set(row["choices"]) - set(current["choices"]))
                problems.append(f"{label}: flag {option} no longer accepts {gone}")
        for index, (dest, values, choices) in enumerate(before["positionals"]):
            if index >= len(after["positionals"]):
                problems.append(f"{label}: positional argument {dest!r} removed")
                continue
            _, now, now_choices = after["positionals"][index]
            if (problem := _range_problem(f"{label} <{dest}>", values, now)):
                problems.append(problem)
            if choices is not None and not set(choices) <= set(now_choices or choices):
                gone = sorted(set(choices) - set(now_choices))
                problems.append(f"{label} <{dest}> no longer accepts {gone}")
        for dest, values, _ in after["positionals"][len(before["positionals"]):]:
            if values[0]:
                problems.append(f"{label}: new required positional argument {dest!r}")
        for group in after["required_groups"]:
            if not any(set(old_group) <= set(group) for old_group in before["required_groups"]):
                problems.append(f"{label}: now requires one of {group}")
    return problems


def _configuration_problems(old: dict, new: dict) -> list[str]:
    problems = []
    for group, kind in (("keys", "configuration key"), ("tables", "configuration table")):
        for key, before in sorted(old.get(group, {}).items()):
            after = new.get(group, {}).get(key)
            if after is None:
                problems.append(f"{kind} {key!r} removed")
                continue
            if after["env"] != before["env"]:
                problems.append(f"{kind} {key!r} reads {after['env']}, was {before['env']}")
            if after["meaning"] != before["meaning"]:
                problems.append(f"{kind} {key!r} names {after['meaning']!r}, was "
                                f"{before['meaning']!r}")
    if old.get("file") and new.get("file") != old["file"]:
        problems.append(f"the config file variable {old['file']} became {new.get('file')}")
    return problems


# ---------------------------------------------------------------------------- compatibility

def _params_problems(name: str, old: list, new: list) -> list[str]:
    problems = []
    positional = lambda rows: [r for r in rows if r[1] in ("posonly", "pos")]  # noqa: E731
    old_pos, new_pos = positional(old), positional(new)
    if any(i >= len(new_pos) or (row[1] == "pos" and new_pos[i][0] != row[0])
           for i, row in enumerate(old_pos)):
        problems.append(f"{name}: positional parameters "
                        f"{[r[0] for r in old_pos]} became {[r[0] for r in new_pos]}")
    by_name = {row[0]: row for row in new}
    for index, row in enumerate(old):
        if row[1] in ("*args", "**kwargs"):
            if not any(r[1] == row[1] for r in new):
                problems.append(f"{name}: lost {row[1]}")
            continue
        if row[1] == "posonly":
            slot = old_pos.index(row)
            current = new_pos[slot] if slot < len(new_pos) else None
        else:
            current = by_name.get(row[0])
        if current is None:
            if row[1] != "posonly":
                problems.append(f"{name}: parameter {row[0]!r} removed")
            continue
        if row[1] in ("pos", "kw") and current[1] == "posonly":
            problems.append(f"{name}: parameter {row[0]!r} became positional-only")
        if row[2] and not current[2]:
            problems.append(f"{name}: parameter {row[0]!r} lost its default")
        elif row[2] and current[2] and len(row) > 3 and row[3] != current[3]:
            problems.append(f"{name}: parameter {row[0]!r} default {row[3]} became {current[3]}")
    known = {row[0] for row in old if row[1] != "posonly"}
    for row in new:
        if row[2] or row[1] in ("*args", "**kwargs"):
            continue
        if row[1] in ("pos", "kw") and row[0] in known:
            continue
        if row[1] in ("posonly", "pos") and new_pos.index(row) < len(old_pos):
            continue  # an existing positional slot; its name is checked above
        problems.append(f"{name}: new required parameter {row[0]!r}")
    return problems


def incompatibilities(old: dict, new: dict) -> list[str]:
    """What a change from surface `old` to `new` breaks; additions break nothing."""
    problems = []
    for name, before in sorted(old.items()):
        after = new.get(name)
        if after is None:
            problems.append(f"{name}: removed")
            continue
        if after["kind"] != before["kind"]:
            problems.append(f"{name}: a {before['kind']} became a {after['kind']}")
            continue
        if before["kind"] == "function":
            problems += _params_problems(name, before["params"], after["params"])
        elif before["kind"] == "class":
            if "fields" in before:
                problems += _params_problems(name, before["fields"], after.get("fields", []))
            for method, signature in before["methods"].items():
                current = after["methods"].get(method)
                if current is None:
                    problems.append(f"{name}.{method}: removed")
                else:
                    problems += _params_problems(f"{name}.{method}", signature["params"],
                                                 current["params"])
    return problems


def current(root: Path = ROOT, version: str = __version__) -> dict:
    """The surface this engine publishes, in the recorded form."""
    return {"version": version, "build_module": list(BUILD_MODULE), "commands": commands(root),
            "configuration": configuration(), "surface": surface(root)}


def compare(record: dict, now: dict) -> list[str]:
    """What `now` breaks for content written against `record`, both in the recorded form."""
    problems = incompatibilities(record["surface"], now["surface"])
    problems += [f"build module name {name!r} is no longer read"
                 for name in record.get("build_module", []) if name not in now["build_module"]]
    problems += _command_problems(record.get("commands", {}), now["commands"])
    problems += _configuration_problems(record.get("configuration", {}), now["configuration"])
    return problems


def recorded(path: Path = SURFACE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def series_problems(old_version: str, new_version: str, root: Path = ROOT) -> list[str]:
    """Why `new_version` cannot follow `old_version`: an older engine, or a new series without
    its README migration notes."""
    before, now = version_tuple(old_version), version_tuple(new_version)
    if now < before:
        return [f"engine {new_version} is older than {old_version}"]
    if series(now) != series(before) and migration_notes(root / README, before, now) is None:
        return [f"engine {new_version} starts series {series_name(now)}: {README} needs a "
                f"\"Migrating from {series_name(before)} to {series_name(now)}\" section"]
    return []


def check(root: Path = ROOT, version: str = __version__, path: Path = SURFACE) -> list[str]:
    """Problems with the current surface against the recorded one, for this engine version."""
    record = recorded(path)
    if series(version_tuple(version)) != series(version_tuple(record["version"])):
        problems = series_problems(record["version"], version, root)
        return problems or [f"engine {version} starts a new series; record its surface with "
                            "`python -m forge.api record`"]
    return compare(record, current(root, version))


def record(root: Path = ROOT, version: str = __version__, path: Path = SURFACE) -> dict:
    """Write the current surface at `version`. Inside the recorded series it must be compatible;
    a new series needs its README migration notes; an older version is refused."""
    data = current(root, version)
    if path.is_file():
        previous = recorded(path)
        problems = series_problems(previous["version"], version, root)
        if not problems and series(version_tuple(previous["version"])) == series(
                version_tuple(version)):
            problems = compare(previous, data)
            if problems:
                problems.insert(0, "an incompatible change needs a new series:")
        if problems:
            raise IncompatibleSurface("\n  ".join(problems))
    rows = ",\n".join(f"  {json.dumps(name)}: {json.dumps(signature, sort_keys=True)}"
                      for name, signature in sorted(data["surface"].items()))
    verbs = ",\n".join(f"  {json.dumps(verb)}: {json.dumps(row, sort_keys=True)}"
                       for verb, row in data["commands"].items())
    head = {key: data[key] for key in ("version", "build_module", "configuration")}
    text = (json.dumps(head, sort_keys=True)[:-1] + ',\n "commands": {\n' + verbs
            + '\n },\n "surface": {\n' + rows + "\n }}\n")
    path.write_text(text, encoding="utf-8", newline="\n")
    return data


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["record"]:
        try:
            data = record()
        except IncompatibleSurface as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"recorded {len(data['surface'])} published names at {data['version']} in "
              f"{os.path.relpath(SURFACE, ROOT)}")
        return 0
    problems = check()
    for problem in problems:
        print(problem)
    print(json.dumps(identity(), indent=2) if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())

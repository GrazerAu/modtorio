"""The render classes, as typed schemas with defaults.

`BRIEF.md` § 1.3:

    "Building, belt and structure render classes each have a **typed schema with
    defaults** -- directions, passes, animation sampling, frame sizing, sheet
    layout. `forge-render` owns the schema and its implementation; a build
    supplies values against it. Documentation explains the schema; documentation
    is not the contract."

The brief named the three that existed when it was written; `rotated` was added
for the first vehicle. **`CLASSES` below is the list** -- this docstring does not
carry a count or an inventory, because the last one went stale the moment a
fourth arrived, and so did the identical sentence in `forge-render/SKILL.md`.
`python scripts/render_class.py list` prints them.

Each schema is a frozen dataclass with defaults, and each already existed as the
contract for its own asset. What did not exist was anything that said **which
schema a build is declaring against, what it may declare, and what it may not
touch** -- so this module is that, and `declaration_of()` reads a build's source
to answer it. `declares()` and `derived()` read the dataclasses themselves, so
adding a class here cannot leave a stale field list anywhere.

## The boundary this enforces

§ 1.3's two hard boundaries:

* **"Build modules do not invent their own camera or sheet conventions."** A
  build declares what it *is* -- footprint, frame count, passes, directions,
  render class, required metadata -- and `forge-render` interprets it. A build
  that reaches into the rig to make one sprite look better has broken every
  other sprite, and `rig_overrides()` finds that.
* **"`forge-render` owns output mapping, not geometry."** How a belt's swept
  surface is modelled stays `forge-model`. This module names the *render*
  subcontract of a belt and deliberately says nothing about how to build one.

## Why the rule is a scan rather than a type

The one rule that outranks everything is that `scale` and `shift` are **derived,
never hand-tuned** -- `forge/contract.py` computes them in closed form from a
camera pinned to the tile grid. A type cannot express "you may set
`model_height` but not `scale`", because both are just floats on a spec that the
build constructs. So the check is a source scan for the fields a build must not
assign, and it is honest about being one.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import entities, paths as forge_paths


ROOT = Path(__file__).resolve().parents[1]

SPEC_NAMES = frozenset({"spec", "s", "SPEC", "bspec", "sspec", "rspec", "BELT",
                        "STRUCTURE", "ROTATED"})
"""Names a build binds a spec to. An alias outside this set evades the scan."""

BUILDING = "building"
BELT = "belt"
STRUCTURE = "structure"
ROTATED = "rotated"


@dataclass(frozen=True)
class RenderClass:
    """One render class: the schema, what a build declares, what it may not."""

    name: str
    schema: str
    """The dataclass a build supplies values against."""

    module: str
    datum: str
    """The module-level name a build assigns the spec to."""

    builder: str
    """The function a build must define for this class."""

    stages: tuple[str, ...]
    packer: str
    geometry: str
    """The dataclass `forge-render` computes FROM the spec."""

    what: str
    note: str = ""


BUILDING_CLASS = RenderClass(
    name=BUILDING,
    schema="EntitySpec",
    module="forge.contract",
    datum="SPEC",
    builder="build",
    stages=("geometry", "clearance", "preview", "turntable", "render"),
    packer="scripts/pack.py",
    geometry="Geometry",
    what="A standard entity: frames, passes, directions, animation sheets, and "
         "the derived scale/shift.",
    note="`scale` and `shift` are derived in closed form from a camera pinned "
         "to the tile grid. A sprite sitting wrong in game means the SPEC is "
         "wrong -- fix model_height or margins and re-render. A nudged number "
         "in the Lua makes every later render subtly wrong.",
)

BELT_CLASS = RenderClass(
    name=BELT,
    schema="BeltSpec",
    module="forge.belt",
    datum="BELT",
    builder="build_belt",
    stages=("belt-geometry", "belt"),
    packer="scripts/pack_belt.py",
    geometry="BeltGeometry",
    what="The twenty-row belt_animation_set: row order, phase sampling, tile "
         "clipping, ground squaring, baked shadow, final packing.",
    note="Row ORDER and phase are the engine's, not the build's -- the index is "
         "the identity and nothing in the sheet names a row. How the swept "
         "surface is MODELLED is forge-model's, not this class's.",
)

STRUCTURE_CLASS = RenderClass(
    name=STRUCTURE,
    schema="StructureSpec",
    module="forge.structure",
    datum="STRUCTURE",
    builder="build_structure",
    stages=("structure-geometry", "structure"),
    packer="scripts/pack_structure.py",
    geometry="StructureGeometry",
    what="Sprite4Way/Animation4Way semantics: direction mapping, structure "
         "patches, per-facing frame sizes, shadow handling, packed sheets.",
    note="A structure's frame is FIXED and centred on the origin, and the model "
         "turns under a fixed rig. 'The model does not fit' is a spec error, "
         "and --stage structure-geometry catches it in seconds.",
)

ROTATED_CLASS = RenderClass(
    name=ROTATED,
    schema="RotatedSpec",
    module="forge.rotated",
    datum="ROTATED",
    builder="build_rotated",
    stages=("rotated-geometry", "rotated"),
    packer="scripts/pack_rotated.py",
    geometry="RotatedGeometry",
    what="RotatedSprite/RotatedAnimation semantics: an N-yaw sweep, "
         "optionally of time frames sampled from a named action or frame "
         "range, ONE envelope frame and ONE shift for every cell, multi-file "
         "packing, and both prototype emissions of the still or the "
         "animated shape.",
    note="The frame is the ENVELOPE of the silhouette over every yaw and the "
         "shift is that envelope's centre -- the prototype carries one width, "
         "one height and one shift for all N, so a yaw that clips is an "
         "envelope bug and never a per-yaw exception. The shadow gets its own "
         "frame from the same closed form. Direction ORDER is the engine's: "
         "index 0 is north and the sweep runs clockwise, which is what silently "
         "ships a boat pointing the wrong way when it is wrong.",
)

CLASSES: tuple[RenderClass, ...] = (BUILDING_CLASS, BELT_CLASS, STRUCTURE_CLASS,
                                    ROTATED_CLASS)
BY_NAME = {c.name: c for c in CLASSES}


def _load(module: str, name: str):
    return getattr(importlib.import_module(module), name)


def declares(cls: RenderClass) -> tuple[str, ...]:
    """Every field of the spec a build constructs — read from the dataclass.

    **Not a hand-written list.** The first version of this module carried one,
    and roughly half of it was wrong: names were paraphrased (`sheet` for
    `sheet_w`/`sheet_h`, `shift` for `shift_tiles`), `glow` stood in for three
    real fields, and `projection` — a constructor field that *every build in the
    repo* passes explicitly — was listed as derived. Reading the dataclass makes
    that class of error impossible.
    """
    return tuple(f.name for f in dataclasses.fields(_load(cls.module, cls.schema)))


def derived(cls: RenderClass) -> tuple[str, ...]:
    """Everything `forge-render` computes, so nothing a build may set.

    Two sources, both read from the code: the fields of the geometry dataclass
    the renderer produces from the spec, and every `property` on the spec or its
    `Projection` — a property has no setter, so assigning one is an error Python
    itself will raise, and listing it here is what makes the scan able to say
    *why*.
    """
    out = {f.name for f in dataclasses.fields(_load(cls.module, cls.geometry))}
    spec = _load(cls.module, cls.schema)
    out |= {k for k, v in vars(spec).items() if isinstance(v, property)}
    projection = _load("forge.contract", "Projection")
    out |= {k for k, v in vars(projection).items() if isinstance(v, property)}
    # A field name that is BOTH a spec input and a geometry output belongs to
    # the build: `rows` is on Geometry, but a spec that also declares it is
    # declaring, not overriding.
    return tuple(sorted(out - set(declares(cls))))


@dataclass
class Declaration:
    """What one build declares itself to be."""

    build: str
    classes: tuple[str, ...]
    missing_builders: tuple[str, ...] = ()
    overrides: tuple[tuple[str, int, str], ...] = field(default_factory=tuple)

    @property
    def declares_the_rig(self) -> bool:
        return bool(self.overrides)


def _sources(build: str) -> list[Path]:
    return entities.source_files(build)


def _calls(node, name: str) -> bool:
    """Whether `node` is a call to the bare name `name`."""
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == name


def _returns(fn: ast.FunctionDef) -> list:
    """What `fn` itself returns, nested functions, lambdas and classes left out, or nothing when
    its last statement is not a return, so a path can fall through to None."""
    if not fn.body or not isinstance(fn.body[-1], ast.Return):
        return []
    found, todo = [], list(fn.body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.Return):
            found.append(node.value)
        todo.extend(ast.iter_child_nodes(node))
    return found


def declaration_of(build: str) -> Declaration:
    """Which render classes a build declares against, and whether it oversteps.

    Reads the source rather than importing it: a build module pulls in `bpy`, so
    system Python cannot import one. The datum names (`SPEC`, `BELT`,
    `STRUCTURE`) are the declaration.
    """
    paths = _sources(build)
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in paths)
    tree = ast.parse(text)
    # A saved-scene adapter delegates construction to the source loader. Requiring
    # an unused build() here rejects the supported BlendSource workflow. A
    # module-level function whose every return is a BlendSource call stands for
    # that call, as when two scene builds share one pinned master.
    blend_helpers = {
        node.name for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and (returns := _returns(node))
        and all(_calls(value, "BlendSource") for value in returns)
    }
    saved_spec = False
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not any(
            isinstance(target, ast.Name) and target.id == "SPEC" for target in node.targets
        ):
            continue
        call = node.value
        if _calls(call, "EntitySpec"):
            saved_spec = any(
                kw.arg == "source" and isinstance(kw.value, ast.Call)
                and isinstance(kw.value.func, ast.Name)
                and (kw.value.func.id == "BlendSource" or kw.value.func.id in blend_helpers)
                for kw in call.keywords
            )
    classes, missing = [], []
    for cls in CLASSES:
        if re.search(rf"^{cls.datum}\s*=\s*{cls.schema}\(", text, re.MULTILINE):
            classes.append(cls.name)
            if not (cls.name == BUILDING and saved_spec) and not re.search(rf"^def {cls.builder}\b", text, re.MULTILINE):
                missing.append(cls.builder)
    return Declaration(build=build, classes=tuple(classes),
                       missing_builders=tuple(missing),
                       overrides=tuple(rig_overrides(build, paths)))


def rig_overrides(build: str, paths: list[Path] | None = None
                  ) -> list[tuple[str, int, str]]:
    """Assignments to a field `forge-render` derives. `(file, line, field)`.

    § 1.3: "Builds declare intent/specification; they do not alter the rig to
    look better." This finds the assignment, not the reading -- a build may
    freely *read* `spec.scale` to place something; assigning it is the fault.

    Three shapes are checked, because the specs are **frozen** dataclasses and
    the obvious one is therefore the least dangerous:

    * `spec.scale = x` — raises `FrozenInstanceError` at runtime anyway, so this
      is mostly belt-and-braces;
    * `dataclasses.replace(SPEC, projection=Projection(tilt_deg=30))` — the real
      threat. Completely legal, does not crash, and hand-tunes camera tilt and
      pixel density per build, which is exactly what § 1.3 says render owns;
    * `setattr(spec, "scale", x)` — the same fault spelled dynamically.

    Two things it deliberately does not flag: `spec.at_tilt(...)`, the
    calibration sweep's supported entry point, and a keyword to the spec's own
    constructor, because that is where a declaration belongs.

    **What it cannot see**, stated rather than implied: an alias bound to a name
    outside `SPEC_NAMES`, a mutation routed through a helper in another module,
    or a value computed and passed in from elsewhere. It is a source scan and
    it does not do name-binding analysis, so a clean result means "nothing
    obvious", not "guaranteed none".
    """
    fields = {f for cls in CLASSES for f in derived(cls)}
    out: list[tuple[str, int, str]] = []
    for path in paths or _sources(build):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        rel = forge_paths.display(path)
        for node in ast.walk(tree):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, ast.AugAssign):
                targets = [node.target]
            for target in targets:
                if (isinstance(target, ast.Attribute)
                        and target.attr in fields
                        and isinstance(target.value, ast.Name)
                        and target.value.id in SPEC_NAMES):
                    out.append((rel, node.lineno, target.attr))

            if not isinstance(node, ast.Call):
                continue
            func = ast.unparse(node.func)
            if func.endswith("replace") and node.args:
                first = ast.unparse(node.args[0])
                if first in SPEC_NAMES:
                    for kw in node.keywords:
                        if kw.arg in fields:
                            out.append((rel, node.lineno, kw.arg))
                        elif kw.arg == "projection":
                            # Swapping the whole Projection is how tilt and
                            # pixel density get hand-tuned without ever naming
                            # a derived field.
                            out.append((rel, node.lineno, "projection (replaced)"))
            elif func == "setattr" and len(node.args) >= 2:
                who, what = ast.unparse(node.args[0]), node.args[1]
                if (who in SPEC_NAMES and isinstance(what, ast.Constant)
                        and what.value in fields):
                    out.append((rel, node.lineno, str(what.value)))
    return out

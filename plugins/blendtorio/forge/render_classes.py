"""The render classes, as typed schemas with defaults.

`BRIEF.md` § 1.3:

    "Building, belt and structure render classes each have a **typed schema with
    defaults** -- directions, passes, animation sampling, frame sizing, sheet
    layout. `forge-render` owns the schema and its implementation; a build
    supplies values against it. Documentation explains the schema; documentation
    is not the contract."

The brief named the three that existed when it was written; `rotated` was added
for the first vehicle, `item` for modelled item icons and `resource` for 8x8 ore sheets. **`CLASSES` below is the list** -- this docstring does not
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

The item class (`forge.item`) derives no scale or shift. It locks the camera, the light and the
framing, which every item shares so icons from different builds match. `item_overrides()` is its
scan.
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
ITEM = "item"
RESOURCE = "resource"

ITEM_NAMES = frozenset({"ITEM", "ispec"})
"""Names an item build binds its `ItemSpec` to. An alias outside this set evades the scan."""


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

ITEM_CLASS = RenderClass(
    name=ITEM,
    schema="ItemSpec",
    module="forge.item",
    datum="ITEM",
    builder="build_item",
    stages=("item-geometry", "item"),
    packer="scripts/pack_item.py",
    geometry="ItemGeometry",
    what="A modelled item's icon and belt and ground pictures: 120x64 mip strips, "
         "item.lua, the review board and orbit sheet, through the built-in `item` "
         "camera profile.",
    note="The build chooses what the item shows: the model, a yaw and an "
         "optional collection per pose. The camera, the light and the framing "
         "are the engine's, so every item matches. A build that sets a tilt, a "
         "light, a resolution, a fit or a margin has broken that.",
)

RESOURCE_CLASS = RenderClass(
    name=RESOURCE,
    schema="ResourceSpec",
    module="forge.resource",
    datum="RESOURCE",
    builder="build_resource",
    stages=("resource-geometry", "resource"),
    packer="scripts/pack_resource.py",
    geometry="ResourceGeometry",
    what="A placed ore's 8x8 `stages` sheet: rows are richness stages (Factorio's "
         "variation_count), columns variations (frame_count); 256 px cells packed to a 2048 px "
         "master and a 1024 px sheet at size 128, scale 0.5, and resource.lua.",
    note="The build chooses the pieces, the ground, shadow and grit colours and an accent "
         "mineral. The camera, the cell size, the sheet layout and the Lua are the engine's; "
         "stage_counts stays in the consumer's prototype.",
)

ENTITY_CLASSES: tuple[RenderClass, ...] = (BUILDING_CLASS, BELT_CLASS, STRUCTURE_CLASS,
                                           ROTATED_CLASS)
"""The classes whose specs carry the entity contract's derived scale and shift."""

CLASSES: tuple[RenderClass, ...] = ENTITY_CLASSES + (ITEM_CLASS, RESOURCE_CLASS)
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
    if cls in ENTITY_CLASSES:
        projection = _load("forge.contract", "Projection")
        out |= {k for k, v in vars(projection).items() if isinstance(v, property)}
    else:
        # An item's or a resource's camera and frame are the engine's, never declared.
        out |= set(_load(cls.module, "RIG_KEYWORDS"))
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
    # A saved source stands in for the builder of the class whose spec pins it: SPEC's build(),
    # ITEM's build_item() and RESOURCE's build_resource(). Another class beside it still needs its own builder. A
    # VariantSource is saved when it builds BlendSources and no ProceduralSource.
    def saved_source(value) -> bool:
        if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)):
            return False
        if value.func.id == "BlendSource" or value.func.id in blend_helpers:
            return True
        if value.func.id != "VariantSource":
            return False
        called = {n.func.id for n in ast.walk(value)
                  if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        return "ProceduralSource" not in called and bool(called & ({"BlendSource"} | blend_helpers))

    saved = set()
    for node in tree.body:
        for cls in (BUILDING_CLASS, ITEM_CLASS, RESOURCE_CLASS):
            if not isinstance(node, ast.Assign) or not any(
                isinstance(target, ast.Name) and target.id == cls.datum for target in node.targets
            ):
                continue
            call = node.value
            if _calls(call, cls.schema) and any(
                kw.arg == "source" and saved_source(kw.value) for kw in call.keywords
            ):
                saved.add(cls.name)
    classes, missing = [], []
    for cls in CLASSES:
        if re.search(rf"^{cls.datum}\s*=\s*{cls.schema}\(", text, re.MULTILINE):
            classes.append(cls.name)
            if cls.name not in saved and not re.search(rf"^def {cls.builder}\b", text, re.MULTILINE):
                missing.append(cls.builder)
    overrides = rig_overrides(build, paths)
    if ITEM in classes:
        overrides += item_overrides(paths, item_only=classes == [ITEM])
    return Declaration(build=build, classes=tuple(classes),
                       missing_builders=tuple(missing),
                       overrides=tuple(overrides))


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
    fields = {f for cls in ENTITY_CLASSES for f in derived(cls)}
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


ITEM_LOCKED_MODULES: dict[str, tuple[str, ...] | None] = {
    "forge.item": None,
    "forge.cameras": ("ITEM", "ITEM_NAME"),
    "forge.sun": ("VANILLA",),
    "forge.scene": ("SUN_STRENGTH", "SUN_COLOR", "FILL_STRENGTH", "FILL_COLOR", "FILL_SIZE",
                    "FILL_OFFSET", "AMBIENT_STRENGTH", "AMBIENT_SKY", "AMBIENT_HORIZON",
                    "AMBIENT_GROUND", "AMBIENT_HORIZON_AT", "AMBIENT_RANGE", "CAMERA_DISTANCE",
                    "VIEW_TRANSFORM", "EXPOSURE", "GAMMA", "engine_defaults",
                    "LINEAR_VIEW", "KHRONOS_VIEW_TRANSFORM", "KHRONOS_LOOK", "KHRONOS_EXPOSURE",
                    "AO_CURVE", "LINEAR_INTERIOR_ALPHA", "LINEAR_MEAN_FLOOR",
                    "ITEM_VIEW_TRANSFORM", "ITEM_LOOK", "ITEM_EXPOSURE", "ITEM_COMPOSITOR",
                    "ITEM_STUDIO", "ITEM_STUDIO_TUNABLE", "item_look"),
    "forge.bl.rig": ("item_camera", "item_fill", "item_studio", "sun", "render_settings",
                     "observed_sun", "set_view", "viewed", "linear_view", "khronos_view"),
    "forge.bl.grade": ("build_linear", "linear", "linear_graded"),
    "forge.bl.item_render": None,
}
"""What an item's camera, light, view and framing are read from, by module: the names a build may
not rebind, or None for every name (for `forge.item`, every name in `forge.item.LOCKED`).
`forge.cameras` holds the `item` profile, `forge.sun` the vanilla sun it lights by, `forge.scene`
the engine light defaults, the fill's size and offset, the D9: B views (`LINEAR_VIEW`,
`KHRONOS_*`, `ITEM_*`), the item studio and the linear compositor's constants, `forge.bl.rig` the
item camera, studio, fill, sun and view setters, `forge.bl.grade` the linear compositor, and
`forge.bl.item_render` the item render itself."""


def _item_constants() -> frozenset[str]:
    """Upper-case locked names, flagged through any root, since a module reached by another
    name (`importlib.import_module`) is not followed; lower-case names are flagged only through
    an import of their module."""
    from . import item as itemmod

    return frozenset(itemmod.LOCKED) | {n for names in ITEM_LOCKED_MODULES.values() if names
                                        for n in names if n.isupper()}


def _chain(node) -> tuple[str | None, list[str]]:
    """The root name and the attribute names of `a.b.c`, root first."""
    attrs = []
    while isinstance(node, ast.Attribute):
        attrs.append(node.attr)
        node = node.value
    return (node.id if isinstance(node, ast.Name) else None), attrs[::-1]


def _module_aliases(tree) -> dict[str, str]:
    """Each name an import binds, mapped to the dotted name it stands for: `import forge.item`
    binds `forge`, `from forge import item` binds `item` to `forge.item`."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    aliases[head] = head
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                aliases[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return aliases


def _locked(dotted: str) -> bool:
    module, _, name = dotted.rpartition(".")
    if module not in ITEM_LOCKED_MODULES:
        return False
    names = ITEM_LOCKED_MODULES[module]
    if names is None:
        from . import item as itemmod
        return module != "forge.item" or name in itemmod.LOCKED
    return name in names


def _module_target(node) -> tuple[str | None, list[str]] | None:
    """The object `vars(x)` or `x.__dict__` exposes for writing, as a chain; else None."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "vars" and len(node.args) == 1):
        return _chain(node.args[0])
    if isinstance(node, ast.Attribute) and node.attr == "__dict__":
        return _chain(node.value)
    return None


def item_overrides(paths: list[Path], *, item_only: bool = False) -> list[tuple[str, int, str]]:
    """What an item build sets of the item camera, light and framing. `(file, line, field)`.

    One tilt, one light and one fit for every item is the point of the class (`forge.item`).
    Flagged:

    * a keyword to `ItemSpec(...)`, `Pose(...)` or `replace(ITEM, ...)` naming the camera, the
      light or the framing (`forge.item.RIG_KEYWORDS`) or a field the class derives;
    * an assignment or `setattr` on `ITEM` or `ispec` at any depth (`ITEM.camera.tilt_deg = 30`);
    * a write to a name in `ITEM_LOCKED_MODULES` through an import of its module, by assignment,
      `setattr`, `vars(module)[...]`, `module.__dict__[...]` or their `.update(...)`, and to an
      upper-case one of them through any root;
    * a module-level `CAMERA` in an item-only build, since only the `item` profile renders an
      item.

    Like `rig_overrides`, it is a source scan: an alias outside `ITEM_NAMES`, or a value built in
    another module, is not followed.
    """
    from . import item as itemmod

    fields = set(derived(ITEM_CLASS)) | set(itemmod.RIG_KEYWORDS)
    constants = _item_constants()
    out: list[tuple[str, int, str]] = []
    for path in paths:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        rel = forge_paths.display(path)
        aliases = _module_aliases(tree)

        def module_write(line: int, root: str | None, attrs: list[str], name: str) -> None:
            """Flag a write of `name` into the object `root.attrs`."""
            if root is None:
                return
            resolved = ".".join([aliases[root], *attrs, name]) if root in aliases else None
            if (resolved and _locked(resolved)) or name in constants:
                out.append((rel, line, ".".join([root, *attrs, name])))

        if item_only:
            for node in tree.body:
                targets = (node.targets if isinstance(node, ast.Assign)
                           else [node.target] if isinstance(node, ast.AnnAssign) else [])
                if any(isinstance(t, ast.Name) and t.id == "CAMERA" for t in targets):
                    out.append((rel, node.lineno,
                                "CAMERA (an item renders only through the built-in 'item' profile)"))
        for node in ast.walk(tree):
            targets: list[ast.expr] = []
            if isinstance(node, ast.Assign):
                targets = list(node.targets)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                targets = [node.target]
            for target in targets:
                if isinstance(target, ast.Attribute):
                    root, attrs = _chain(target)
                    if root in ITEM_NAMES:
                        if set(attrs) & fields:
                            out.append((rel, node.lineno, ".".join(attrs)))
                        continue
                    module_write(node.lineno, root, attrs[:-1], attrs[-1])
                elif (isinstance(target, ast.Subscript) and isinstance(target.slice, ast.Constant)
                      and isinstance(target.slice.value, str)):
                    owner = _module_target(target.value)
                    if owner:
                        module_write(node.lineno, *owner, target.slice.value)
            if not isinstance(node, ast.Call):
                continue
            name = _callee_name(node.func)
            if name in ("ItemSpec", "Pose"):
                out += [(rel, node.lineno, kw.arg) for kw in node.keywords if kw.arg in fields]
            elif name == "replace" and node.args and ast.unparse(node.args[0]) in ITEM_NAMES:
                out += [(rel, node.lineno, kw.arg) for kw in node.keywords if kw.arg in fields]
            elif name == "setattr" and len(node.args) >= 2:
                root, attrs = _chain(node.args[0])
                what = node.args[1]
                if not (isinstance(what, ast.Constant) and isinstance(what.value, str)):
                    continue
                if root in ITEM_NAMES:
                    if what.value in fields or set(attrs) & fields:
                        out.append((rel, node.lineno, what.value))
                else:
                    module_write(node.lineno, root, attrs, what.value)
            elif name == "update" and isinstance(node.func, ast.Attribute):
                owner = _module_target(node.func.value)
                if owner is None:
                    continue
                keys = [kw.arg for kw in node.keywords if kw.arg]
                for arg in node.args:
                    if isinstance(arg, ast.Dict):
                        keys += [k.value for k in arg.keys
                                 if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                for key in keys:
                    module_write(node.lineno, *owner, key)
    return out


def _callee_name(func) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None

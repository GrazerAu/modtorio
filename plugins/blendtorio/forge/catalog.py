"""Machine-readable inventory and search for reusable Forge assets.

The Blender modules cannot be imported by system Python because they depend on
``bpy``.  This catalog therefore reads their abstract syntax trees.  Function
names, signatures, docstrings and source locations remain the source of truth;
the small metadata map below adds only the vocabulary a modeller is likely to
search for.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Iterable

from . import entities, paths, style
from .text import words


ROOT = Path(__file__).resolve().parents[1]

PARTS = Path("forge/bl/parts")
PART_EXCLUDED = ("__init__.py", "tags.py")
"""`tags.py` is the tagging contract every part writes through, not a part to start from."""

# The primitives, the modifier stacks, the legacy palette, the gear and phase arithmetic and every
# module in the parts folder. Adding a module to `forge/bl/parts/` is the deliberate act that makes
# it reusable; a hand list here missed `pipework` and `leadwork`, the parts a re-author would most
# likely rewrite.
SOURCES = {
    "primitive": Path("forge/bl/bm.py"),
    "modifier": Path("forge/bl/mod.py"),
    "material": Path("forge/bl/mat.py"),
    "motion": Path("forge/gear.py"),
    **{f"part.{path.stem}": PARTS / path.name
       for path in sorted((ROOT / PARTS).glob("*.py")) if path.name not in PART_EXCLUDED},
}

# Project shared code in the content root: every module under `<project>/_shared/`, recorded as
# `<content>/<path>` and imported as `<project>_shared`. A dict of category -> path relative to
# the content root replaces the scan (a test pins one module this way).
CONTENT_SOURCES: dict[str, Path] | None = None
CONTENT_SKIPPED = ("tests", "ingame", "__pycache__")
"""Folders under `_shared/` that hold tests or in-game shot tools, not build parts."""
CONTENT_PREFIX = paths.CONTENT_PREFIX

# Search vocabulary, not a second description of the implementation.
ALIASES = {
    "opening_wall": ("facade", "door", "window", "manifold", "one mesh"),
    "revolved_opening_wall": ("cone wall", "curved wall", "round wall", "arch",
                              "arched opening", "tap hole", "port", "drum",
                              "kiln", "manifold", "one mesh", "no boolean"),
    "arch_outline": ("arch", "arched opening", "round head", "voussoir bore",
                     "opening outline", "tap hole"),
    "loft_shells": ("thatch", "tiles", "courses", "lapped", "one mesh"),
    "brick_run": ("masonry", "blocks", "course"),
    "coursed_run": ("wall", "masonry", "rubble", "varied blocks", "one mesh"),
    "corners_course": ("quoin", "corner stones", "masonry", "one mesh"),
    "revolve": ("lathe", "flywheel", "shaft", "vessel", "pot", "rim"),
    "union": ("boolean", "fuse", "merge", "join", "one solid", "one mesh", "mass", "crisp arris"),
    "spur_gear": ("gear", "involute", "helical", "drive train"),
    "spiral_ribbon": ("spring", "mainspring", "coil", "clockwork"),
    "lash": ("rope", "lashing", "binding", "whipping", "seizing", "frapping",
             "bound joint", "tie", "cord wrap", "sennit", "hank"),
    "coil": ("rope", "rope coil", "flaked rope", "hank", "cordage", "prop",
             "deck prop", "spiral"),
    "reed_rope": ("rope", "cord", "twine", "lashing", "procedural texture"),
    "deposit": ("spill", "spilled", "spoil", "fines", "dust", "smear", "mound", "heap", "pile",
                "ore", "ash", "product", "debris"),
    "shell_on": ("coat", "shell", "coating", "caked", "dust", "dirt", "fines", "slurry", "grime",
                 "film", "moving part", "wheel", "millstone", "roller", "turns with"),
    "cover_alpha": ("coat", "dust", "alpha", "dissolve", "edge", "moving part", "principled"),
    "brace": ("raked timber", "support", "strut", "frame"),
    "raked_x": ("raked plate", "support", "frame"),
    "raked_y": ("raked plate", "support", "frame"),
    "bolt_arc": ("fastener", "bearing", "flange"),
    "bolt_ring": ("fastener", "flange", "repeated", "array"),
    "palm_boards": ("planks", "boarding", "procedural texture", "smart texturing"),
    "wood_grain": ("timber", "directional grain", "procedural texture"),
    "waterline": ("wet", "algae", "moss", "world space"),
    "rubble_stone": ("rock", "masonry", "procedural texture"),
    "stone_brick": ("brick", "masonry", "procedural texture"),
    "pulse": ("animation", "glow", "seamless loop"),
    "spin_driver": ("animation", "rotation", "seamless loop"),

    # Construction vocabulary, added in Phase 4 so an intent finds the asset
    # without knowing the function's name. These are the words a modeller types,
    # not a second description of the implementation -- BRIEF s4.2.
    "loft_rings": ("sweep", "extrude a profile", "swept prism", "ramp",
                   "stair flight", "canal bank", "constant section"),
    "tube": ("pipe", "flue", "chimney", "annulus", "hoop", "ring"),
    "cylinder": ("post", "shaft", "drum", "round column"),
    "band": ("hoop", "iron band", "strap round a barrel"),
    "grate": ("bars", "grille", "vent", "opening cover"),
    "arc_band": ("arch", "voussoir arch", "curved opening"),
    "voussoir": ("arch stone", "wedge block", "keystone"),
    "shingle_ring": ("roof shingles", "tiles", "lapped courses"),
    "plank_run": ("planks", "decking", "boarding", "floorboards"),
    "beam": ("timber", "joist", "lintel", "rafter"),
    "post": ("column", "upright", "pillar"),
    "strut": ("brace", "diagonal", "support"),
    "col_i": ("column", "steel column", "i-beam", "stanchion"),
    "rail_i": ("beam", "steel rail", "i-beam", "girder"),
    "footing": ("foundation", "base course", "plinth"),
    "quoins": ("corner stones", "dressed corner", "quoin"),
    "battered": ("tapered wall", "leaning wall", "batter"),
    "pylon": ("gate tower", "egyptian tower", "pylon"),
    "jacket": ("barrel staves", "cooperage", "stave ring"),
    "hoop": ("barrel band", "iron hoop"),
    "bilge": ("barrel curve", "bulge profile"),
    "riveted_run": ("pipe run", "riveted pipe", "cylinder", "rolled sheet", "lap seam",
                    "collar", "pipe lengths"),
    "wiped_joint": ("lead joint", "plumber's joint", "swelling"),
    "beads": ("burned seam", "lead seam", "bead"),
    "meshing_phase": ("gear phase", "tooth phase", "gear train"),
    "rock": ("boulder", "rubble", "broken stone", "debris"),
    "log_row": ("logs", "timber row", "palisade"),
    "authored": ("wall albedo", "wall", "tier", "authored value", "family colour"),
    "wall_albedos": ("wall albedo", "wall", "orientation", "tier resolve", "orientations"),
    "fit_humanoid": ("human", "character", "figure", "body", "base mesh", "makehuman", "person",
                     "rig", "skinned"),
}

ANIMATION = {"spin_driver", "key_channel", "gear_turns", "pulse"}
UTILITY = {
    "emit", "shade_auto", "set_material", "attach",
    "seeded", "place", "stable_seed", "course_beds", "course_widths",
    "quoin_face", "run_end", "batter_inset", "batter_top",
    "meshing_phase", "meshing_phase_from", "local_angle", "collection",
    "rake_in_mesh", "rake_in_mesh_x", "authored", "wall_albedos",
}

@dataclass(frozen=True)
class Asset:
    """One reusable public Forge function."""

    id: str
    name: str
    category: str
    kind: str
    module: str
    signature: str
    summary: str
    tags: tuple[str, ...]
    source: str
    line: int
    usage: tuple[str, ...] = ()
    end_line: int = 0
    materials: tuple[str, ...] = ()
    """Material ids whose construction tables name this function (`_scope`)."""
    forms: tuple[str, ...] = ()
    context: str = ""
    """The text of those tables: seams, edges and readability, searched like documentation."""

    @property
    def is_part(self) -> bool:
        """A part states its materials through the library; a primitive serves any material."""
        return self.category.startswith("part.")

    def to_dict(self) -> dict:
        value = asdict(self)
        for key in ("tags", "usage", "materials", "forms"):
            value[key] = list(value[key])
        value["preview_key"] = preview_key(self.id)
        return value


def preview_key(asset_id: str) -> str:
    """Windows-safe basename for a preview image of the asset."""
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", asset_id).strip("_")


def _signature(node: ast.FunctionDef) -> str:
    """Return a compact signature without importing the owning module."""
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    rendered: list[str] = []
    for arg, default in zip(positional, defaults):
        text = arg.arg
        if default is not None:
            text += "=" + ast.unparse(default)
        rendered.append(text)
    if args.posonlyargs:
        rendered.insert(len(args.posonlyargs), "/")
    if args.vararg:
        rendered.append("*" + args.vararg.arg)
    elif args.kwonlyargs:
        rendered.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        text = arg.arg
        if default is not None:
            text += "=" + ast.unparse(default)
        rendered.append(text)
    if args.kwarg:
        rendered.append("**" + args.kwarg.arg)
    result = f"{node.name}({', '.join(rendered)})"
    return result + (f" -> {ast.unparse(node.returns)}" if node.returns else "")


def _source_path(source: str, root: Path) -> Path:
    """An asset's recorded source: engine-relative, or `<content>/`-prefixed."""
    if source.startswith(CONTENT_PREFIX):
        content = paths.content_root()
        if content is None:
            raise FileNotFoundError(f"{source}: no content root is configured")
        return content / source[len(CONTENT_PREFIX):]
    return root / source


def _content_sources(content: Path) -> list[tuple[str, Path]]:
    """(`part.<module path>`, path) for every module under each `<project>/_shared/`."""
    found: list[tuple[str, Path]] = []
    for shared in sorted(content.glob("*/_shared")):
        for path in sorted(shared.rglob("*.py")):
            relative = path.relative_to(shared)
            if path.name == "__init__.py" or set(relative.parts[:-1]) & set(CONTENT_SKIPPED):
                continue
            category = "part." + ".".join(relative.with_suffix("").parts)
            found.append((category, path.relative_to(content)))
    return found


def _sources(root: Path):
    """(category, file, module, recorded source) for each catalogued module. A content-root
    module joins the engine's for the engine root when the configured content root holds it."""
    for category, relative in SOURCES.items():
        yield (category, root / relative, relative.with_suffix("").as_posix().replace("/", "."),
               relative.as_posix())
    content = paths.content_root() if root == ROOT else None
    if content is None:
        return
    listed = (CONTENT_SOURCES.items() if CONTENT_SOURCES is not None
              else _content_sources(content))
    for category, relative in listed:
        if not (content / relative).is_file():
            continue
        project, shared, *rest = relative.with_suffix("").parts
        module = ".".join([project.replace("-", "_") + shared, *rest])
        yield category, content / relative, module, CONTENT_PREFIX + relative.as_posix()


def documentation(asset: Asset, *, root: Path = ROOT) -> str:
    """Read one function's contract without importing Blender or returning its body."""
    tree = ast.parse(_source_path(asset.source, root).read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == asset.name)
    return ast.get_docstring(node) or 'No docstring. Read the indicated function range.'


def _tokens(value: str) -> set[str]:
    """Search words through `forge.text`, the repository's one tokeniser: stopwords dropped and
    endings eased, so "lap-seamed" meets a table's "lap seam" and "riveted" meets "rivet"."""
    return words(value)


def _kind(category: str, name: str) -> str:
    if name in ANIMATION:
        return "animation"
    if name in UTILITY:
        return "utility"
    if category == "material":
        return "material"
    return "geometry"


def _label(path: Path, root: Path) -> str:
    """`path` relative to `root`, else as `forge.paths.display` names it (`<content>/...`)."""
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else paths.display(path)


def _usage_index(names: Iterable[str], roots: Iterable[Path], root: Path) -> dict[str, tuple[str, ...]]:
    """Read each consumer once, keeping the first call per function and file. A root is a
    Python file or a folder of them."""
    found = {name: [] for name in names}
    pattern = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
    for consumer_root in roots:
        if not consumer_root.exists():
            continue
        files = [consumer_root] if consumer_root.is_file() else sorted(consumer_root.rglob("*.py"))
        for path in files:
            if path.parts[-2:] == ("forge", "catalog.py"):
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            seen = set()
            for line_no, line in enumerate(lines, 1):
                for name in pattern.findall(line):
                    if name in found and name not in seen:
                        seen.add(name)
                        if len(found[name]) < 8:
                            found[name].append(f"{_label(path, root)}:{line_no}")
    return {name: tuple(sites) for name, sites in found.items()}


# ------------------------------------------------------------------------- material library

LIBRARY = ROOT / "forge" / "materials"
TABLE_TEXT = ("seam", "spacing", "edge", "readable")
"""The prose keys of a `[construction.<form>]` table: how the construction reads."""
_PART_REF = re.compile(r"^([a-z_]\w*)\.(\*|[a-z_]\w*)")


@dataclass(frozen=True)
class Material:
    """One library material (`forge/materials/<id>.toml`) as a starting point."""

    id: str
    family: str
    status: str
    forms: tuple[str, ...]
    parts: tuple[tuple[str, str, str], ...]
    """(form, module stem, function or `*`) for each part its construction tables name."""
    tables: tuple[tuple[str, str], ...]
    """(form, text) for each construction table: its seam, spacing, edge and readable prose."""
    tone_band: tuple[float, ...]
    source: str

    origin: str = "calibration"

    @property
    def part_refs(self) -> list[str]:
        """Each part named once, as written: `pipework.riveted_run`, `masonry.*`."""
        return list(dict.fromkeys(f"{m}.{f}" for _, m, f in self.parts))

    def to_dict(self) -> dict:
        return {"origin": self.origin, "id": self.id, "family": self.family, "status": self.status,
                "forms": list(self.forms), "parts": self.part_refs,
                "tone_band": list(self.tone_band), "source": self.source}


def library(root: Path = LIBRARY) -> list[Material]:
    """Every material file under `root`, read without the family schema check (C3 owns that)."""
    import tomllib

    out = []
    for path in sorted(root.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        tables = data.get("construction", {})
        parts, text = [], []
        for form, table in tables.items():
            for item in re.split(r"[,;]", str(table.get("part", ""))):
                match = _PART_REF.match(item.strip())
                if match:
                    parts.append((form, match.group(1), match.group(2)))
            text.append((form, "; ".join(str(table[key]) for key in TABLE_TEXT if key in table)))
        out.append(Material(
            id=data.get("id", path.stem), family=data.get("family", ""),
            status=data.get("status", ""), forms=tuple(tables), parts=tuple(parts),
            tables=tuple(text), tone_band=tuple(data.get("look", {}).get("tone_band", [])),
            source=_label(path, ROOT)))
    return out


LIBRARY_CALL = ("materials", "material")
"""(module, function) of a project's material library under `<content>/<project>/_shared/`:
`<project>_shared.materials.material(<class>, <variant>, ...)` builds one class's variant."""


@dataclass(frozen=True)
class ProjectMaterial:
    """One class of a project's material library, `materials.classes` in its `style.json`."""

    project: str
    name: str
    default: str | None
    variants: tuple[tuple[str, str], ...]
    """(variant, the palette colour it names, or "") for each variant, in the file's order."""
    text: str
    """The `use` and `note` prose of the palette colours its variants name, searched as words."""
    function: str | None
    """`<module>.<function>` of the library call, None when the project's shared code has none."""
    source: str
    origin: str = "project"

    def call(self, variant: str | None = None) -> str | None:
        """The call a build writes for `variant`, the class's default when None."""
        if self.function is None:
            return None
        chosen = variant or self.default
        if self.function == "forge.bl.core_materials.material" and chosen is None:
            # A class may have no default or its default can belong to a different source.
            if not self.variants:
                return None
            chosen = self.variants[0][0]
        args = f'"{self.name}"' + (f', "{chosen}"' if chosen else "")
        if self.function == "forge.bl.core_materials.material":
            return f'{self.function}({args}, project="{self.project}")'
        return f"{self.function}({args}, ...)"

    def to_dict(self) -> dict:
        return {"project": self.project, "class": self.name, "default": self.default,
                "origin": self.origin,
                "variants": [v for v, _ in self.variants],
                "palette": {v: p for v, p in self.variants if p},
                "call": self.call(), "source": self.source}


def _library_function(project: str) -> str | None:
    """`<project>_shared.materials.material` when the content root's shared code defines it."""
    content = paths.content_root()
    if content is None:
        return None
    module, function = LIBRARY_CALL
    path = content / project / "_shared" / f"{module}.py"
    if not path.is_file():
        return None
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    if not any(isinstance(node, ast.FunctionDef) and node.name == function for node in tree.body):
        return None
    return f"{project.replace('-', '_')}_shared.{module}.{function}"


def project_library(project: str) -> list[ProjectMaterial]:
    """Every class of `project`'s material library: from its generated material library's
    `receipt.json` (`<content>/<project>/_library/materials/`, `forge library build-materials`)
    when there is one, else from its `style.json` `materials.classes`. Empty for neither.
    Raises KeyError for a project with neither a receipt nor a style profile."""
    found = library_materials(project)
    if found is not None:
        return found
    return style_library(project)


def library_materials(project: str) -> list[ProjectMaterial] | None:
    """`project`'s material classes from its material library receipt; None when it has no
    readable receipt (a project not yet generated falls back to `style_library`)."""
    from . import core_library, library_assets

    root = paths.content_root()
    if root is None:
        return None
    declaration = root / project / "materials.toml"
    if declaration.is_file():
        spec = core_library.resolve_project_spec(project, root)
        return _material_rows(project, spec["classes"], "forge.bl.core_materials.material",
                              paths.display(declaration))
    assets, _ = library_assets.scan(root, project=project)
    receipts = {a.project: a for a in assets if a.kind == "material"
                and isinstance(a.receipt.get("classes"), dict)}
    local, shared = receipts.get(project), receipts.get(None)
    if not local and not shared:
        return None
    core_classes = shared.receipt["classes"] if shared else {}
    out = []
    if local:
        function = local.receipt.get("function") or _library_function(project)
        out = _material_rows(project, local.receipt["classes"], function,
                             paths.display(local.receipt_path), core_classes=core_classes)
    else:
        try:
            out = style_library(project)
        except KeyError:
            out = []
    if shared:
        taken = {(row.name, v) for row in out for v, _ in row.variants}
        inherited = _material_rows(project, core_classes, "forge.bl.core_materials.material",
                                   paths.display(shared.receipt_path), origin="core")
        for row in inherited:
            remaining = tuple(v for v in row.variants if (row.name, v[0]) not in taken)
            if remaining:
                out.append(replace(row, variants=remaining,
                                   default=row.default if row.default in dict(remaining) else None))
    return out


def _material_rows(project, classes, function, source, *, origin="project", core_classes=None):
    """Group variants by origin so each search result names one source and callable."""
    out = []
    for name, entry in classes.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("variants"), dict):
            continue
        inherited = (core_classes or {}).get(name, {}).get("variants", {})
        groups = {}
        for variant, row in entry["variants"].items():
            default_origin = "override" if variant in inherited else origin
            tag = (row or {}).get("origin", default_origin)
            groups.setdefault(tag, []).append((variant, str((row or {}).get("palette", ""))))
        for tag, variants in groups.items():
            default = entry.get("default")
            out.append(ProjectMaterial(project, name, default if default in dict(variants) else None,
                                       tuple(variants), str(entry.get("text", "")), function,
                                       source, tag))
    return out


def style_library(project: str) -> list[ProjectMaterial]:
    """Every class of `project`'s material library, read from its `style.json`; empty for a
    profile with no `materials.classes`. Raises KeyError for a project with no style profile."""
    profile = style.consumer(project)
    classes = style.entries((profile.get("materials") or {}).get("classes", {}))
    if not classes:
        return []
    palette = style.entries(profile.get("palette", {}))
    function = _library_function(project)
    source = paths.display(style.consumer_file(project)) + " materials.classes"
    out = []
    for name, entry in classes.items():
        variants = tuple((variant, str(value.get("palette", "")))
                         for variant, value in style.entries(entry.get("variants", {})).items())
        prose = " ".join(str(palette.get(colour, {}).get(key, ""))
                         for colour in dict.fromkeys(p for _, p in variants if p)
                         for key in ("use", "note"))
        out.append(ProjectMaterial(project, name, entry.get("default"), variants, prose,
                                   function, source))
    return out


def material_groups(materials: Iterable[Material]) -> dict[str, tuple[str, ...]]:
    """Material ids by the word a query uses for them: each id's first word ("iron" for
    `iron-pale` and `iron-rusted`), and each id written out ("iron pale")."""
    groups: dict[str, list[str]] = {}
    for material in materials:
        head = material.id.split("-")[0]
        groups.setdefault(head, []).append(material.id)
    return {word: tuple(ids) for word, ids in groups.items()}


def named_materials(phrase: str, materials: Iterable[Material]) -> tuple[str, ...]:
    """The material ids a phrase names. A word that names a group ("iron") names each member
    unless the phrase also names one exactly ("pale iron" names only `iron-pale`)."""
    materials = list(materials)
    found = _tokens(phrase)
    out: set[str] = set()
    for head, ids in material_groups(materials).items():
        if head not in found:
            continue
        exact = [i for i in ids if _tokens(i.replace("-", " ")) <= found and "-" in i]
        out.update(exact or ids)
    return tuple(sorted(out))


@dataclass(frozen=True)
class BuildEntry:
    """One build to start from: its bundle, what it is and the library materials it uses."""

    id: str
    project: str | None
    location: str
    summary: str
    materials: tuple[str, ...]

    def to_dict(self) -> dict:
        return {**asdict(self), "materials": list(self.materials)}


_ID_LITERAL = re.compile(r"""["']([a-z][a-z0-9]*(?:-[a-z0-9]+)*)["']""")
_PALETTE_CALL = re.compile(r"\bmat\.([a-z][a-z0-9_]*)\s*\(")


def _build_summary(build: entities.Build, files: list[Path]) -> str:
    """The bundle README's status line, else the module docstring's first line."""
    readme = build.bundle / "README.md" if build.bundle else None
    if readme and readme.is_file():
        for line in readme.read_text(encoding="utf-8").splitlines():
            if line.startswith("Status:"):
                status = line.removeprefix("Status:").strip()
                return status.split(" -- ", 1)[-1] if status.startswith(build.id) else status
    main = build.path / "__init__.py" if build.path.is_dir() else build.path
    try:
        doc = ast.get_docstring(ast.parse(main.read_text(encoding="utf-8"))) or ""
    except (OSError, SyntaxError):
        doc = ""
    return doc.strip().split("\n", 1)[0]


def builds(materials: Iterable[Material] | None = None) -> list[BuildEntry]:
    """Every build in the engine and the content root, with the library materials its code
    names: an id literal (`materials.get("copper")`, a part tag) or a palette call
    (`mat.copper()`)."""
    known = {m.id for m in (library() if materials is None else materials)}
    out = []
    for build in entities.index().values():
        files = sorted(build.path.rglob("*.py")) if build.path.is_dir() else [build.path]
        text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in files)
        used = {m for m in _ID_LITERAL.findall(text) if m in known}
        used |= {n.replace("_", "-") for n in _PALETTE_CALL.findall(text)} & known
        location = paths.display(build.bundle or build.path)
        out.append(BuildEntry(build.id, build.project, location,
                              _build_summary(build, files), tuple(sorted(used))))
    return sorted(out, key=lambda entry: entry.id)


def _scope(asset: Asset, materials: list[Material]) -> Asset:
    """The materials, forms and table text of every library table naming this function. A
    material the table's own text names counts too: the timber stave table's "iron hoop on the
    bilge" states that `cooperage.hoop` is iron on timber."""
    stem = asset.module.rsplit(".", 1)[-1]
    owners, forms, text = set(), set(), []
    for material in materials:
        prose = dict(material.tables)
        for form, module, function in material.parts:
            if module == stem and function in ("*", asset.name):
                owners.add(material.id)
                forms.add(form)
                text.append(prose.get(form, ""))
    if not owners:
        return asset
    context = " ".join(dict.fromkeys(text))
    owners.update(named_materials(context, materials))
    extra = _tokens(" ".join((*owners, *forms)).replace("-", " "))
    return replace(asset, materials=tuple(sorted(owners)), forms=tuple(sorted(forms)),
                   context=context, tags=tuple(sorted(set(asset.tags) | extra)))


def assets(*, include_usage: bool = True, root: Path = ROOT,
           materials: Iterable[Material] | None = None) -> list[Asset]:
    """Discover every public function in the configured reusable modules, each with the
    library materials that name it (`materials`: the library under `LIBRARY` by default)."""
    result: list[Asset] = []
    # Consumers: every build's Python and shared code, wherever its bundle lives, and the tests.
    usage_roots = [*(entities.all_source_files() if root == ROOT else ()), root / "tests"]
    for category, path, module, source in _sources(root):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith("_"):
                continue
            doc = ast.get_docstring(node) or ""
            summary = doc.strip().split("\n\n", 1)[0].replace("\n", " ").strip()
            aliases = ALIASES.get(node.name, ())
            tags = tuple(sorted(_tokens(" ".join((category, node.name, *aliases)))))
            result.append(Asset(
                id=f"{module}:{node.name}", name=node.name, category=category,
                kind=_kind(category, node.name),
                module=module, signature=_signature(node), summary=summary,
                tags=tags, source=source, line=node.lineno,
                end_line=node.end_lineno or node.lineno,
            ))
    stated = list(library() if materials is None else materials)
    result = [_scope(asset, stated) for asset in result]
    if include_usage:
        usage = _usage_index((asset.name for asset in result), usage_roots, root)
        result = [replace(asset, usage=usage[asset.name]) for asset in result]
    return sorted(result, key=lambda item: (item.category, item.name))


def search(query: str, inventory: Iterable[Asset] | None = None,
           *, limit: int = 12) -> list[tuple[int, Asset]]:
    """Rank assets using exact names, tags, documentation and usage paths."""
    wanted = _tokens(query)
    if not wanted:
        return []
    ranked: list[tuple[int, Asset]] = []
    for asset in inventory or assets():
        name = _tokens(asset.name)
        tags = set(asset.tags)
        docs = _tokens(asset.summary) | _tokens(asset.context)
        paths = _tokens(" ".join(asset.usage))
        score = 12 * len(wanted & name)
        score += 7 * len(wanted & tags)
        score += 3 * len(wanted & docs)
        score += len(wanted & paths)
        phrase = query.lower().strip()
        if phrase and phrase in asset.name.lower().replace("_", " "):
            score += 16
        # Covering the WHOLE intent beats matching one word of it loudly. Without
        # this, "steel column" returns the steel *material* ahead of the steel
        # column, because the material's name carries the louder single word.
        if wanted and wanted <= (name | tags):
            score += 14
        if score:
            ranked.append((score, asset))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].name))
    return ranked[:limit]


# ------------------------------------------------------------------------- .blend model library

@dataclass(frozen=True)
class LibraryModel:
    """One `.blend` model of a content root library (`forge.library_assets`), from its receipt."""

    id: str
    project: str | None
    """The project whose `_library/` holds it; None for the shared `<content>/_library/`."""
    category: str
    catalog: str
    summary: str
    tags: tuple[str, ...]
    donor: str
    ref: str
    """The asset's folder relative to the content root; `forge library append` takes its id."""
    receipt: str
    preview: str | None

    @property
    def append(self) -> str:
        scope = self.project or "_library"
        return f"forge library append {scope}:{self.category}/{self.id}"

    def to_dict(self) -> dict:
        return {**asdict(self), "tags": list(self.tags), "append": self.append}


def library_models(project: str | None = None) -> list[LibraryModel]:
    """Every model in the shared library and, with `project`, that project's library, read
    straight from each asset's `receipt.json`; empty when no content root is configured."""
    from . import library_assets

    try:
        found, _ = library_assets.scan(project=project)
    except library_assets.LibraryError:
        return []
    out = []
    for asset in found:
        if asset.kind != "model" or (asset.project is not None and asset.project != project):
            continue
        data = asset.receipt
        tags = data.get("tags") if isinstance(data.get("tags"), list) else []
        out.append(LibraryModel(
            id=asset.id, project=asset.project, category=asset.category,
            catalog=str(data.get("catalog", "")), summary=str(data.get("summary", "")),
            tags=tuple(str(t) for t in tags), donor=str(data.get("donor", "")),
            ref=asset.ref, receipt=paths.display(asset.receipt_path),
            preview=paths.display(asset.preview) if asset.preview else None))
    return sorted(out, key=lambda m: (m.project is None, m.category, m.id))


def search_library(query: str, models: Iterable[LibraryModel] | None = None,
                   *, project: str | None = None, limit: int = 12
                   ) -> list[tuple[int, LibraryModel]]:
    """Library models ranked by the asset search's weights: the id, then its catalog path, tags
    and category, then its summary and donor."""
    wanted = _tokens(query)
    if not wanted:
        return []
    ranked = []
    for model in library_models(project) if models is None else models:
        name = _tokens(model.id.replace("-", " "))
        tags = _tokens(" ".join((model.catalog.replace("/", " "), model.category, *model.tags)))
        docs = _tokens(f"{model.summary} {model.donor}")
        score = 12 * len(wanted & name) + 7 * len(wanted & tags) + 3 * len(wanted & docs)
        if wanted <= (name | tags):
            score += 14
        if score:
            ranked.append((score, model))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].id))
    return ranked[:limit]


def export_json(path: Path, inventory: Iterable[Asset] | None = None) -> None:
    path.write_text(json.dumps([a.to_dict() for a in inventory or assets()],
                               indent=2) + "\n", encoding="utf-8")


def export_markdown(path: Path, inventory: Iterable[Asset] | None = None) -> None:
    rows = [
        "# Forge asset catalog",
        "",
        "Generated by `python scripts/find_asset.py --export-md PATH`. Do not edit.",
        "",
        "| Asset | Category | Purpose | Source | Examples |",
        "|---|---|---|---|---|",
    ]
    for asset in inventory or assets():
        purpose = asset.summary.replace("|", "\\|") or "—"
        examples = "<br>".join(f"`{site}`" for site in asset.usage[:3]) or "—"
        rows.append(
            f"| `{asset.signature}` | {asset.category} | {purpose} | "
            f"`{asset.source}:{asset.line}` | {examples} |")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------- CLI

CLI_USAGE = """Find existing Forge generators, parts, materials and library models before making
another.

    python scripts/find_asset.py "raked timber support"
    python scripts/find_asset.py --json "procedural brick texture"
    python scripts/find_asset.py "ladder" --project my-mod    # also that project's _library/
    python scripts/find_asset.py --export-json out/forge-assets.json
"""


def cli(argv: list[str] | None = None) -> int:
    """`scripts/find_asset.py`: `.blend` library models first, then the code catalog."""
    import argparse

    parser = argparse.ArgumentParser(description=CLI_USAGE,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("query", nargs="?", help="plain-language asset need")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--json", action="store_true", help="machine-readable results")
    parser.add_argument("--project", help="also search this project's .blend model library")
    parser.add_argument("--export-json", type=Path, metavar="PATH")
    parser.add_argument("--export-md", type=Path, metavar="PATH")
    args = parser.parse_args(argv)

    inventory = assets()
    if args.export_json:
        args.export_json.parent.mkdir(parents=True, exist_ok=True)
        export_json(args.export_json, inventory)
        print(f"[assets] wrote {len(inventory)} records to {args.export_json}")
    if args.export_md:
        args.export_md.parent.mkdir(parents=True, exist_ok=True)
        export_markdown(args.export_md, inventory)
        print(f"[assets] wrote {len(inventory)} records to {args.export_md}")
    if args.query:
        models = search_library(args.query, project=args.project, limit=args.limit)
        matches = search(args.query, inventory, limit=args.limit)
        if args.json:
            print(json.dumps([{"score": score, "kind": "library-model", **model.to_dict()}
                              for score, model in models]
                             + [{"score": score, **asset.to_dict()} for score, asset in matches],
                             indent=2))
        else:
            if models:
                print(f"[assets] {len(models)} library model(s) for {args.query!r}")
                for score, model in models:
                    print(f"\n{score:>3}  {model.id}  [{model.project or '_library'}: "
                          f"{model.catalog or model.category}]")
                    print(f"     {model.summary or '(no summary)'}")
                    print(f"     {model.receipt}; {model.append}")
                print()
            print(f"[assets] {len(matches)} matches for {args.query!r}")
            for score, asset in matches:
                examples = ", ".join(asset.usage[:3]) or "no current consumer"
                print(f"\n{score:>3}  {asset.module}.{asset.signature}")
                print(f"     {asset.summary or '(no docstring)'}")
                print(f"     {asset.source}:{asset.line}; used: {examples}")
        return 0 if matches or models else 1
    if not (args.export_json or args.export_md):
        parser.error("provide a query or an export option")
    return 0

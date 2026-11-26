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

from . import entities, paths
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

    @property
    def part_refs(self) -> list[str]:
        """Each part named once, as written: `pipework.riveted_run`, `masonry.*`."""
        return list(dict.fromkeys(f"{m}.{f}" for _, m, f in self.parts))

    def to_dict(self) -> dict:
        return {"id": self.id, "family": self.family, "status": self.status,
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

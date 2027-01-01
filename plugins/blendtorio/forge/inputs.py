"""Render inputs: the files a build's render reads, found statically.

`forge.workflow` hashes these into the render fingerprint, and `run.py` checks inside Blender
that the prepared scene read no file outside them. This module imports nothing that
Blender's Python lacks (no Pillow), so both can use it.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re

from . import entities, paths
from .contract import EntitySpec
from .sources import paths as source_paths, sha256, validate as validate_source

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL_LITERAL = re.compile(r"['\"]([^'\"]+\.(?:blend|png|jpg|jpeg|tif|tiff|exr|hdr|ttf|otf))['\"]", re.I)


def build_sources(build: str) -> list[Path]:
    return entities.source_files(build)


def _external_input_scan_text(text: str) -> str:
    """Exclude validated consumer output paths from render-input discovery."""
    import ast

    try:
        module = ast.parse(text)
    except SyntaxError:
        return text
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def position(line_number: int, byte_column: int) -> int:
        line = lines[line_number - 1]
        return offsets[line_number - 1] + len(
            line.encode("utf-8")[:byte_column].decode("utf-8")
        )

    ranges = []
    for node in module.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        if len(targets) != 1 or not isinstance(targets[0], ast.Name):
            continue
        value = node.value
        if targets[0].id == "STATE_EXPORT" and isinstance(value, ast.Dict):
            sheets = [v for k, v in zip(value.keys, value.values)
                      if isinstance(k, ast.Constant) and k.value == "sheets"]
            if len(sheets) != 1 or not isinstance(sheets[0], (ast.Tuple, ast.List)):
                continue
            value = sheets[0]
            if all(isinstance(item, ast.Constant) and isinstance(item.value, str)
                   and re.fullmatch(r"[a-zA-Z0-9_-]+\.png", item.value) for item in value.elts):
                ranges.append((position(value.lineno, value.col_offset),
                               position(value.end_lineno, value.end_col_offset)))
            continue
        if targets[0].id != "CONSUMER_ICON_PATHS":
            continue
        if not isinstance(value, (ast.Tuple, ast.List)):
            continue
        if not all(isinstance(item, ast.Constant) and isinstance(item.value, str)
                   and re.fullmatch(r"graphics/(?:technology/)?icons/[A-Za-z0-9_/-]+\.png", item.value)
                   and ".." not in Path(item.value).parts for item in value.elts):
            continue
        ranges.append((position(value.lineno, value.col_offset),
                       position(value.end_lineno, value.end_col_offset)))
    for start, end in reversed(ranges):
        text = text[:start] + "".join("\n" if c == "\n" else " "
                                     for c in text[start:end]) + text[end:]
    return text


def _names_known(literal: str, bases: tuple[Path, ...], known: list[Path]) -> bool:
    """Whether `literal` names one of the `known` render inputs (library textures).

    It does when its path parts end a known file's path, as a texture a build composes from
    `textures_dir() / <set> / <file>` does, and no file of that relative path exists under
    `bases` (the build's source folder and bundle). A bundle-local `textures/brick_diff_1k.jpg`
    is not the library's `brick/brick_diff_1k.jpg`, whatever their file names share."""
    parts = tuple(p.lower() for p in PurePosixPath(literal.replace("\\", "/")).parts)
    if not parts or any((base / literal).is_file() for base in bases):
        return False
    return any(tuple(p.lower() for p in file.parts[-len(parts):]) == parts for file in known)


def external_inputs(spec: EntitySpec, sources: list[Path], root: Path | None = None,
                    known: list[Path] = (), generated: tuple[str, ...] = ()
                    ) -> tuple[list[Path], list[str]]:
    """Declared external inputs, and problems. `known` files are already render inputs
    (library textures), so a literal that resolves to one is not untracked; one that only
    shares a known file's name is. A literal whose file name is in `generated`, a file the
    build writes, is no input."""
    root = root or ROOT
    declared = list(source_paths(spec.source, root))
    declared.extend(paths.resolve(root, item).resolve() for item in spec.external_inputs)
    declared = list(dict.fromkeys(declared))
    problems = [f"declared external input missing: {p}" for p in declared if not p.is_file()]
    problems.extend(validate_source(spec.source, root))
    declared_names = {p.name.lower() for p in declared}
    generated_names = {
        "animation.png", "shadow.png", spec.mechanism_filename.lower(),
        spec.glow_filename.lower(), spec.tint_filename.lower(),
        spec.smoke_filename.lower(), *(t.file.lower() for t in spec.tints),
        *(name.lower() for name in generated),
    }
    for source in sources:
        text = source.read_text(encoding="utf-8", errors="replace")
        for match in EXTERNAL_LITERAL.findall(_external_input_scan_text(text)):
            name = Path(match).name.lower()
            if name in declared_names or name in generated_names:
                continue
            if not _names_known(match, (source.parent, root), known):
                try:
                    source_label = str(source.relative_to(ROOT))
                except ValueError:
                    source_label = str(source)
                problems.append(
                    f"untracked external input literal {match!r} in "
                    f"{source_label}; declare it in SPEC.external_inputs"
                )
    return declared, sorted(set(problems))


def _imports(path: Path, shared: dict[str, Path]) -> set[Path]:
    """Files `path` imports, at module level or inside functions, that the closure follows."""
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    found: set[Path] = set()

    def add(name: str) -> None:
        file = entities.module_file(name, shared)
        if file:
            found.add(file)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                for i in range(1, len(parts) + 1):
                    add(".".join(parts[:i]))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = path.parent
                for _ in range(node.level - 1):
                    base = base.parent
                target = base.joinpath(*(node.module or "").split(".")) if node.module else base
                for stem in [target] + [target / alias.name for alias in node.names]:
                    for candidate in (stem / "__init__.py", stem.with_suffix(".py")):
                        if candidate.is_file():
                            found.add(candidate)
                continue
            add(node.module)
            for alias in node.names:
                add(f"{node.module}.{alias.name}")
    found.update(_loaded_builds(tree))
    return found


def _loaded_builds(tree) -> set[Path]:
    """Source files of the builds a module loads by literal id through `forge.entities.load`.

    A build that takes another's SPEC or parts with `entities.load("<id>")` renders from that
    build's files, which no import statement names. A non-literal id is not followed."""
    import ast

    modules = {"forge.entities"}   # names bound to the forge.entities module
    functions: set[str] = set()     # names bound to forge.entities.load
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "forge.entities" and alias.asname:
                    modules.add(alias.asname)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                if node.module == "forge" and alias.name == "entities":
                    modules.add(alias.asname or "entities")
                elif node.module == "forge.entities" and alias.name == "load":
                    functions.add(alias.asname or "load")
    found: set[Path] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            continue
        func = node.func
        if isinstance(func, ast.Name):
            hit = func.id in functions
        elif isinstance(func, ast.Attribute) and func.attr == "load":
            hit = ast.unparse(func.value) in modules
        else:
            hit = False
        if hit:
            try:
                found.update(entities.source_files(node.args[0].value))
            except entities.UnknownBuild:
                pass
    return found


def import_closure(sources: list[Path]) -> list[Path]:
    """Every engine and `_shared` module the sources import, transitively."""
    shared = entities._shared_dirs()
    seen = {p.resolve() for p in sources}
    queue = list(sources)
    closure: list[Path] = []
    while queue:
        for file in sorted(_imports(queue.pop(), shared)):
            file = file.resolve()
            if file not in seen:
                seen.add(file)
                closure.append(file)
                queue.append(file)
    return sorted(closure)


def library_inputs(modules: list[Path], root: Path) -> list[Path]:
    """Material and texture files that imported modules name by a literal that resolves."""
    content = paths.content_root()
    found: set[Path] = set()
    for module in modules:
        text = module.read_text(encoding="utf-8", errors="replace")
        for match in EXTERNAL_LITERAL.findall(text):
            for base in (module.parent, root, paths.REPO, paths.library_dir(), content):
                if base is not None and (base / match).is_file():
                    found.add((base / match).resolve())
                    break
    return sorted(found)


MATERIALS = ROOT / "forge" / "materials"


def material_inputs(modules: list[Path]) -> list[Path]:
    """The material library's files when an imported module is its loader: a build that takes a
    material by id reads its TOML, and the family schema shapes how the builder reads it."""
    loader = (MATERIALS / "__init__.py").resolve()
    if loader not in {m.resolve() for m in modules}:
        return []
    return sorted(p.resolve() for p in (*MATERIALS.glob("*.toml"),
                                        *(MATERIALS / "schema").glob("*.toml")))


def core_material_inputs(modules: list[Path], root: Path) -> list[Path]:
    """Track data read by the Core resolver, including overrides in this build's project."""
    import tomllib

    if ROOT / "forge" / "core_library.py" not in modules:
        return []
    core = ROOT / "library" / "core"
    files = [core / "materials-spec.json", core / "extra-materials.json"]
    content = paths.content_root()
    if content is None:
        return files
    project = root.resolve().parent
    sets = {"core-timber-sawn"}
    settings = project / "materials.toml"
    if project.parent == content.resolve() and settings.is_file():
        files.append(settings)
        config = tomllib.loads(settings.read_text(encoding="utf-8-sig"))
        for section in ("override", "add"):
            for row in config.get(section, {}).values():
                photo = row.get("args", {}).get("photo")
                if isinstance(photo, str) and re.fullmatch(r"[A-Za-z0-9_-]+", photo):
                    sets.add(photo)
    for name in sorted(sets):
        folder = content / "textures" / name
        for suffix in ("diff", "rough", "disp"):
            image = folder / f"{name.replace('-', '_')}_{suffix}_1k.png"
            if image.is_file():
                files.append(image)
    return files


def project_material_inputs(modules: list[Path]) -> list[Path]:
    """`materials-spec.json` of each project whose material loader,
    `<content>/<project>/_shared/materials.py`, is an imported module. The loader takes its
    numbers from that file, beside it or in the project folder above, by a path that no literal
    scan here follows."""
    content = paths.content_root()
    if content is None:
        return []
    found: set[Path] = set()
    for module in {m.resolve() for m in modules}:
        shared, project = module.parent, module.parent.parent
        if (module.name, shared.name, project.parent) == ("materials.py", "_shared", content.resolve()):
            found.update(p for p in (shared / "materials-spec.json", project / "materials-spec.json")
                         if p.is_file())
    return sorted(found)


IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".hdr")


def texture_inputs(modules: list[Path]) -> list[Path]:
    """Library texture files that the modules can read.

    Builds compose a texture path as `paths.textures_dir() / <set> / f"<set>_diff_1k.jpg"`,
    so often no literal names the file. A string constant that names a texture set (a folder
    under `<content>/textures/`, alone or as a path part) takes every image in that set, and one
    whose last path part names a texture file takes that file. Over-inclusion only costs a
    re-render. `unfingerprinted` is the check that the render reads nothing outside this."""
    import ast

    try:
        textures = paths.textures_dir()
    except paths.ContentRootError:
        return []
    if not textures.is_dir():
        return []
    sets = {d.name: d for d in textures.iterdir() if d.is_dir()}
    by_name: dict[str, list[Path]] = {}
    for file in textures.rglob("*"):
        if file.is_file() and file.suffix.lower() in IMAGE_SUFFIXES:
            by_name.setdefault(file.name, []).append(file)
    found: set[Path] = set()
    for module in modules:
        try:
            tree = ast.parse(module.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            parts = re.split(r"[\\/]", node.value)
            for part in parts:
                if part in sets:
                    found.update(p for p in sets[part].rglob("*")
                                 if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
            found.update(by_name.get(parts[-1], ()))
    return sorted(p.resolve() for p in found)


CORE = ("run.py", "forge/contract.py", "forge/sources.py", "forge/views.py", "forge/lights.py",
        "forge/bl/look.py", "forge/scene.py", "forge/bl/building_fit.py",
        "forge/bl/render.py", "forge/bl/grade.py", "forge/bl/gen3.py", "forge/bl/line_shaft.py", "forge/bl/rig.py", "forge/bl/sources.py", "forge/sun.py")


def evidence_names(build: str) -> tuple[str, ...]:
    """The construction stills `forge review` has the build write: its bundle's `review.json`
    `construction_evidence`. Empty for a build outside a bundle or without a readable list."""
    try:
        data = json.loads(paths.review_config(build).read_text(encoding="utf-8"))
    except (paths.NoBundle, OSError, ValueError):
        return ()
    names = data.get("construction_evidence") if isinstance(data, dict) else None
    return tuple(n for n in names if isinstance(n, str)) if isinstance(names, list) else ()


DEPS_SUFFIX = ".deps.json"
DEPS_SCHEMA = 1
"""`<stem>.deps.json` beside a `.blend`: the files the saved file reads from outside itself, as
`forge validate` found them in Blender (`forge.library_assets.write_blend_deps`):
`{"schema", "blend", "blend_sha256", "images": [...], "libraries": [...]}`, each path relative
to the `.blend`'s folder. System Python cannot open a `.blend`, so this record is how the render
fingerprint learns of an unpacked texture a master reads."""


class DepsMismatch(RuntimeError):
    """A `<stem>.deps.json` that no longer describes its `.blend`: the file changed after
    `forge validate` recorded what it reads, so the fingerprint would miss a texture it adds."""


def deps_path(blend: Path) -> Path:
    """Where `blend`'s dependency record lives: `<stem>.deps.json` beside it."""
    blend = Path(blend)
    return blend.with_name(blend.stem + DEPS_SUFFIX)


def blend_deps(blend: Path, *, build: str | None = None) -> tuple[list[Path], list[str]]:
    """`(files, problems)` from `blend`'s `<stem>.deps.json`: every image and linked library it
    records, resolved against the `.blend`'s folder. No record is no files and no problem (a
    master with packed or no textures, or one `forge validate` has not inspected yet).

    Raises `DepsMismatch` when the record's `blend_sha256` is not the `.blend`'s current digest,
    or the record cannot be read: a saved file that gained a texture after the record was
    written would otherwise render from a file the fingerprint does not hash."""
    blend = Path(blend)
    record = deps_path(blend)
    if not record.is_file() or not blend.is_file():
        return [], []
    refresh = (f"run `python scripts/forge.py validate {build}`" if build
               else "run `forge validate` on the build") + " to record it again"
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DepsMismatch(f"{paths.display(record)} is unreadable ({exc}); {refresh}") from exc
    if not isinstance(data, dict) or data.get("schema") != DEPS_SCHEMA:
        raise DepsMismatch(f"{paths.display(record)} is not a schema-{DEPS_SCHEMA} dependency "
                           f"record; {refresh}")
    recorded = str(data.get("blend_sha256") or "").upper()
    actual = sha256(blend)
    if recorded != actual:
        raise DepsMismatch(
            f"{paths.display(record)} was recorded for {blend.name} at {recorded[:12] or '?'}, "
            f"but the file is now {actual[:12]}: it changed after its texture dependencies were "
            f"recorded, so the render fingerprint could miss a texture it reads; {refresh}")
    files: list[Path] = []
    problems: list[str] = []
    for key in ("images", "libraries"):
        listed = data.get(key, [])
        if not isinstance(listed, list) or not all(isinstance(p, str) and p for p in listed):
            raise DepsMismatch(f"{paths.display(record)} {key} must be a list of paths; {refresh}")
        for item in listed:
            path = (blend.parent / item).resolve()
            if not path.is_file():
                problems.append(f"{paths.display(record)}: recorded {key[:-1]} missing: {item}")
            files.append(path)
    return files, problems


def render_inputs(build: str, spec: EntitySpec) -> tuple[list[Path], list[str]]:
    """`(files, problems)`: every file the render fingerprint hashes, and input warnings. The
    stills the review writes (`evidence_names`) are outputs, not untracked inputs. Each saved
    `.blend` source adds the images and libraries its `<stem>.deps.json` records (`blend_deps`,
    which raises `DepsMismatch` for a record of another version of the file)."""
    sources = build_sources(build)
    root = entities.source_root(build)
    core = [ROOT.joinpath(*name.split("/")) for name in CORE]
    modules = import_closure(sources + core)
    textures = texture_inputs(sources + modules)
    externals, problems = external_inputs(spec, sources, root, known=textures,
                                          generated=evidence_names(build))
    recorded: list[Path] = []
    for blend in source_paths(spec.source, root):
        files, missing = blend_deps(blend, build=build)
        recorded += files
        problems += missing
    files = list(dict.fromkeys(p.resolve() for p in sources + core + modules
                               + library_inputs(modules, root) + material_inputs(modules)
                               + core_material_inputs(modules, root)
                               + project_material_inputs(modules) + textures + externals + recorded))
    return files, problems


def scene_reads(images, libraries, abspath) -> list[Path]:
    """The files a prepared scene loaded: each unpacked file-backed image and each library in
    `libraries`, which the caller passes as `forge.bl.sources.linked_libraries()` so an
    append-only weak reference, which loads nothing, does not count. `abspath` is
    `bpy.path.abspath`."""
    reads = [Path(abspath(image.filepath)) for image in images
             if image.source in {"FILE", "SEQUENCE", "TILED"} and image.filepath
             and not image.packed_file]
    return reads + [Path(abspath(library.filepath)) for library in libraries]


LIBRARY_DIR = "_library"
"""A content root's asset library folder: `<content>/_library/` and `<content>/<project>/_library/`
(`forge.library_assets`). The leading underscore keeps it from reading as a project."""


def unfingerprinted(build: str, spec: EntitySpec, reads: list[Path]) -> list[Path]:
    """The files among `reads` (what a prepared scene loaded) that the fingerprint misses,
    wherever they are: a library or texture-set file, and as much a texture beside the master,
    which only its `<stem>.deps.json` (`forge validate`) or a declared external input puts in the
    fingerprint. A read whose file is missing counts too: the file could appear later and change
    the render without changing the fingerprint. Raises `DepsMismatch` as `render_inputs` does."""
    loaded = {p.resolve() for p in reads}
    if not loaded:
        return []
    return sorted(loaded - set(render_inputs(build, spec)[0]))

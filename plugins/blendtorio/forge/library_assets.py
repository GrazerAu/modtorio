"""Native `.blend` model and material libraries, and the dependency record of a saved `.blend`.

    forge library list [--project P] [--json]
    forge library index [--project P] [--static] [--json]
    forge library append <asset> [--project P] [--at x,y,z] [--into <file.blend>]
    forge library init [--force]
    forge library build-materials <project> | --core
    forge library sets --project P [--json]
    forge library append [asset] --material <class>[.<variant>] [--project P] [--moving]
    forge library append --project P --set NAME --role ROLE [--moving]

A library is a folder of one-asset `.blend` files in the content root, read only from there so
an installed plugin and a source checkout find the same assets:

    <content>/_library/models/<cat>/<id>/{<id>.blend, receipt.json, preview.png}
    <content>/_library/materials/forge-materials-core.blend (+ receipt.json)
    <content>/<project>/_library/models/<cat>/<id>/{<id>.blend, receipt.json, preview.png}
    <content>/<project>/_library/materials/<project>-materials.blend + receipt.json

Each asset's `receipt.json` is its record and is read directly: there is no cached index and no
Asset Browser catalog file to fall out of step. `index` checks every receipt against its file
(schema, digest, unpacked relative textures, the UV maps and attributes it `requires`, a project
material library's version). `append` copies an asset into a scene, never links it, with
`bpy.data.libraries.load(..., link=False, reuse_local_id=True)`: Blender 5.2 then reuses the mesh,
material and image datablocks of an earlier append of the same file instead of adding `.001`
copies, while each append still gets its own collection and objects to place.

`write_blend_deps` is what `forge validate` runs for a build: it opens each saved source `.blend`
in Blender without saving it, and records the unpacked images and linked libraries it reads in
`<stem>.deps.json` with the file's SHA-256 (`forge.inputs.blend_deps` reads it into the render
fingerprint and refuses a record of another version of the file).

Blender-side code runs through `blender_main`, in a headless Blender this module starts; the
`APPEND` snippet is self-contained so the live session can run it too (`append_source`).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from . import worker_admission as workers
import subprocess
import sys
import tempfile

from . import core_library, inputs, paths
from .sources import BlendSource, blend_sources, sha256 as file_sha256

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = inputs.LIBRARY_DIR
MODELS = "models"
MATERIALS = "materials"
RECEIPT = "receipt.json"
PREVIEW = "preview.png"
CORE_MATERIALS = "forge-materials-core.blend"
RECEIPT_SCHEMA = 1
SHARED = "_library"
"""The scope label of the content root's shared library, `<content>/_library/`."""
STAMP = "forge_asset"
"""The custom property an appended datablock carries: `<library ref>@<sha256>`."""
MATERIALS_MODULE = ("materials", "material", "version", "classes", "variants")
"""A project's material library code, `<project>/_shared/materials.py`, and the functions
`build-materials` calls: `material(cls, variant, moving=...)`, `version()`, `classes()`,
`variants(cls)`."""
MODEL_KEYS = ("sha256", "donor", "catalog", "origin", "bounds_tiles", "ground_contact",
              "moving_safe", "requires")
MATERIAL_KEYS = ("sha256", "blend", "classes")
_HEX64 = re.compile(r"[0-9A-Fa-f]{64}\Z")


class LibraryError(ValueError):
    """A library request that cannot be met: an unknown asset, a refused target, a failed run."""


# ------------------------------------------------------------------------------ discovery

@dataclass(frozen=True)
class LibraryAsset:
    """One library entry: a model `.blend`, or a material library `.blend`, with its receipt."""

    kind: str
    """`model` or `material`."""
    id: str
    project: str | None
    """The project whose `_library/` holds it; None for the shared `<content>/_library/`."""
    category: str
    """A model's `<cat>` folder; `materials` for a material library."""
    folder: Path
    blend: Path
    receipt: dict
    receipt_path: Path

    @property
    def scope(self) -> str:
        return SHARED if self.project is None else f"{self.project}/{LIBRARY}"

    @property
    def ref(self) -> str:
        """The asset's folder (a material library's `.blend` stem) relative to the content root."""
        if self.kind == "model":
            return f"{self.scope}/{MODELS}/{self.category}/{self.id}"
        return f"{self.scope}/{MATERIALS}/{self.blend.stem}"

    @property
    def sha256(self) -> str:
        return str(self.receipt.get("sha256") or "").upper()

    @property
    def stamp(self) -> str:
        return f"{self.ref}@{self.sha256}"

    @property
    def collection(self) -> str | None:
        return self.receipt.get("collection") or None

    @property
    def object(self) -> str | None:
        return self.receipt.get("object") or None

    @property
    def preview(self) -> Path | None:
        found = self.folder / PREVIEW
        return found if found.is_file() else None

    def to_dict(self) -> dict:
        return {"kind": self.kind, "id": self.id, "project": self.project,
                "category": self.category, "ref": self.ref, "stamp": self.stamp,
                "blend": paths.display(self.blend), "receipt": paths.display(self.receipt_path),
                "preview": paths.display(self.preview) if self.preview else None,
                "catalog": self.receipt.get("catalog"), "summary": self.receipt.get("summary", ""),
                "collection": self.collection, "object": self.object}


def _content(content: Path | None = None) -> Path:
    content = content or paths.content_root()
    if content is None:
        raise LibraryError("no content root is configured; libraries live in <content>/_library/ "
                           "and <content>/<project>/_library/")
    return Path(content)


def library_roots(content: Path | None = None) -> list[tuple[str | None, Path]]:
    """`(project, folder)` for each library that exists: the shared one first (project None),
    then each project folder's `_library/`, by name."""
    content = _content(content)
    found: list[tuple[str | None, Path]] = []
    if (content / LIBRARY).is_dir():
        found.append((None, content / LIBRARY))
    for project in sorted(content.iterdir()):
        if (project.is_dir() and not project.name.startswith(("_", "."))
                and (project / LIBRARY).is_dir()):
            found.append((project.name, project / LIBRARY))
    return found


def _read_json(path: Path) -> tuple[dict | None, str | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"{paths.display(path)}: not read ({exc})"
    if not isinstance(data, dict):
        return None, f"{paths.display(path)}: not a JSON object"
    return data, None


def scan(content: Path | None = None, *, project: str | None = None
         ) -> tuple[list[LibraryAsset], list[str]]:
    """Every library asset, read from its receipt, and the problems finding them. With
    `project`, only the shared library and that project's."""
    assets: list[LibraryAsset] = []
    problems: list[str] = []
    for owner, root in library_roots(content):
        if project is not None and owner not in (None, project):
            continue
        models = root / MODELS
        for category in sorted(p for p in models.glob("*") if p.is_dir()) if models.is_dir() else ():
            for folder in sorted(p for p in category.iterdir() if p.is_dir()):
                receipt_path = folder / RECEIPT
                if not receipt_path.is_file():
                    problems.append(f"{paths.display(folder)}: no {RECEIPT}")
                    continue
                data, error = _read_json(receipt_path)
                if error:
                    problems.append(error)
                    continue
                assets.append(LibraryAsset("model", folder.name, owner, category.name, folder,
                                           folder / f"{folder.name}.blend", data, receipt_path))
        materials = root / MATERIALS
        if materials.is_dir():
            receipt_path = materials / RECEIPT
            default = CORE_MATERIALS if owner is None else f"{owner}-materials.blend"
            if receipt_path.is_file():
                data, error = _read_json(receipt_path)
                if error:
                    problems.append(error)
                    continue
                blend = materials / str(data.get("blend") or default)
                assets.append(LibraryAsset("material", blend.stem, owner, MATERIALS, materials,
                                           blend, data, receipt_path))
            elif any(materials.glob("*.blend")):
                problems.append(f"{paths.display(materials)}: a material library .blend with no "
                                f"{RECEIPT}; run `forge library build-materials`")
    return assets, problems


def resolve_library_asset(name: str, project: str | None = None,
                          content: Path | None = None) -> LibraryAsset:
    """The asset `name` names: `<id>`, `<cat>/<id>`, `<project>:<id>` or `_library:<id>`
    (the shared library), or a material library by its `.blend` stem. A project's own asset
    wins over a shared one of the same id when `project` is given; otherwise a name two
    libraries hold is ambiguous. Raises `LibraryError`."""
    if name == "core":
        name = f"{SHARED}:{MATERIALS}/{Path(CORE_MATERIALS).stem}"
    scope, _, rest = name.partition(":") if ":" in name else (None, "", name)
    if scope is not None:
        project = None if scope == SHARED else scope
    category, _, ident = rest.rpartition("/")
    assets, _ = scan(content, project=project)
    found = [a for a in assets if a.id == ident and (not category or a.category == category)]
    if scope is not None:
        found = [a for a in found if a.project == project]
    if len(found) > 1 and project is not None:
        own = [a for a in found if a.project == project]
        found = own or found
    if not found:
        known = sorted(f"{a.scope}:{a.category}/{a.id}" for a in assets)
        raise LibraryError(f"no library asset {name!r}; known: {known or 'none'}")
    if len(found) > 1:
        raise LibraryError(f"{name!r} names {len(found)} library assets "
                           f"({', '.join(sorted(a.ref for a in found))}); name it as "
                           "<project>:<id> or _library:<id>, or pass --project")
    return found[0]


# ------------------------------------------------------------------------------ receipts

def _numbers(value, count: int) -> bool:
    return (isinstance(value, list) and len(value) == count
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value))


def _names(value) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def receipt_problems(asset: LibraryAsset) -> list[str]:
    """The receipt's schema and its digest against the file, without Blender."""
    where = paths.display(asset.receipt_path)
    data = asset.receipt
    keys = MODEL_KEYS if asset.kind == "model" else MATERIAL_KEYS
    problems = [f"{where}: missing {key!r}" for key in keys if key not in data]
    if not _HEX64.match(str(data.get("sha256", ""))) and "sha256" in data:
        problems.append(f"{where}: sha256 is not a 64-digit hex digest")
    if asset.kind == "model":
        if "id" in data and data["id"] != asset.id:
            problems.append(f"{where}: id {data['id']!r} is not its folder's {asset.id!r}")
        for key in ("donor", "catalog"):
            if key in data and not (isinstance(data[key], str) and data[key]):
                problems.append(f"{where}: {key} must be a non-empty string")
        if "origin" in data and not _numbers(data["origin"], 3):
            problems.append(f"{where}: origin must be [x, y, z] (plan centre, z = 0)")
        bounds = data.get("bounds_tiles")
        if "bounds_tiles" in data and not (
                _numbers(bounds, 3) or (isinstance(bounds, dict) and _numbers(bounds.get("min"), 3)
                                        and _numbers(bounds.get("max"), 3))):
            problems.append(f"{where}: bounds_tiles must be [w, d, h] or {{min: [..], max: [..]}}")
        for key in ("ground_contact", "moving_safe"):
            if key in data and not isinstance(data[key], bool):
                problems.append(f"{where}: {key} must be true or false")
        requires = data.get("requires")
        if "requires" in data and not (isinstance(requires, dict)
                                       and set(requires) <= {"uv", "attributes"}
                                       and _names(requires.get("uv", []))
                                       and _names(requires.get("attributes", []))):
            problems.append(f"{where}: requires must be {{uv: [names], attributes: [names]}}")
        for key in ("collection", "object"):
            if key in data and not (isinstance(data[key], str) and data[key]):
                problems.append(f"{where}: {key} must be a non-empty string")
    else:
        if "classes" in data and not isinstance(data["classes"], dict):
            problems.append(f"{where}: classes must map class names to their variants")
        if asset.project is not None and not isinstance(data.get("version"), int):
            problems.append(f"{where}: version must be the project materials.version() it was "
                            "built from")
    if not asset.blend.is_file():
        problems.append(f"{where}: its file {paths.display(asset.blend)} is missing")
    elif _HEX64.match(str(data.get("sha256", ""))):
        actual = file_sha256(asset.blend)
        if actual != str(data["sha256"]).upper():
            problems.append(f"{where}: sha256 {str(data['sha256'])[:12]} is not "
                            f"{asset.blend.name}'s {actual[:12]}; the file changed after its "
                            "receipt was written")
    return problems


def project_materials_version(project: str, content: Path | None = None) -> int:
    """`<project>/_shared/materials.py` `version()`, imported as `<project>_shared.materials`.
    Raises `LibraryError` when the project has no such module or it cannot be read."""
    import importlib

    from . import entities

    content = _content(content)
    module_file = content / project / "_shared" / f"{MATERIALS_MODULE[0]}.py"
    if not module_file.is_file():
        raise LibraryError(f"{project} has no material library code at "
                           f"{paths.display(module_file)}")
    entities.register_shared()
    name = f"{project.replace('-', '_')}_shared.{MATERIALS_MODULE[0]}"
    try:
        module = importlib.import_module(name)
        return int(getattr(module, MATERIALS_MODULE[2])())
    except Exception as exc:  # noqa: BLE001 -- any failure is "cannot read the version"
        raise LibraryError(f"{name}.version() could not be read: {exc}") from exc


# ------------------------------------------------------------------------------ Blender

BOOT = ("import sys; sys.path.insert(0, {root!r}); "
        "from forge import library_assets; library_assets.blender_main()")


def _blender_exe() -> str:
    from .gates import blender
    return blender()


def run_blender(op: str, job: dict, *, timeout: float | None = None) -> dict:
    """Run `op` (`blender_main`) in a headless factory-startup Blender and return its result.
    Raises `LibraryError` with Blender's output when it fails."""
    with tempfile.TemporaryDirectory(prefix="forge-library-") as scratch:
        job_path = Path(scratch) / "job.json"
        result_path = Path(scratch) / "result.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")
        argv = [_blender_exe(), "-b", "--factory-startup", "--python-exit-code", "1",
                "--python-expr", BOOT.format(root=str(ROOT)), "--", op, str(job_path),
                str(result_path)]
        try:
            done = workers.run(argv, stage="library", cwd=ROOT, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
        except workers.AdmissionTimeout:
            raise
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LibraryError(f"Blender did not run {op}: {exc}") from exc
        if done.returncode != 0 or not result_path.is_file():
            tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-25:])
            raise LibraryError(f"Blender {op} failed (exit {done.returncode}):\n{tail}")
        return json.loads(result_path.read_text(encoding="utf-8"))


def _relative(path: str | Path, base: Path) -> tuple[str, bool]:
    """`path` relative to `base` (posix), and whether it could be made relative at all."""
    try:
        return Path(os.path.relpath(Path(path), base)).as_posix(), True
    except ValueError:
        return Path(path).as_posix(), False


# ------------------------------------------------------------------------------ index

def index(*, project: str | None = None, content: Path | None = None,
          blender: bool = True) -> dict:
    """Check every library asset: its receipt (`receipt_problems`), a project material
    library's version against its `materials.version()`, and, with `blender`, the file itself in
    Blender (`_inspect`): no packed image, every image relative and present, no linked
    library, the receipt's `requires` UV maps and attributes on every mesh, every UV map a
    material reads on the mesh and declared, and a grounded asset's lowest point at z = 0.

    Asset and declaration problems fail the index. Duplicate warnings stay advisory."""
    assets, problems = scan(content, project=project)
    root = _content(content)
    warnings = []
    declared = {}
    projects = [root / project] if project else paths._projects(root)
    for folder in projects:
        if (not (folder / "materials.toml").is_file()
                or not folder.resolve().is_relative_to(root.resolve())):
            continue
        owner = folder.name
        try:
            errors, notes = core_library.lint_project_materials(owner, root)
            warnings.extend(f"{owner}: {note}" for note in notes)
            problems.extend(f"{owner}: {error}" for error in errors)
            if errors:
                continue
            version = core_library.resolve_project_spec(owner, root)["version"]
            declared[owner] = version
            if (folder / "_shared/materials.py").is_file():
                legacy = project_materials_version(owner, root)
                if legacy != version:
                    problems.append(f"{owner}: materials.py version {legacy} disagrees with "
                                    f"materials.toml effective version {version}")
        except (OSError, ValueError) as exc:
            problems.append(f"{owner}: {exc}")
    by_ref = {asset.ref: asset for asset in assets}
    rows: dict[str, dict] = {}
    jobs = []
    for asset in assets:
        found = receipt_problems(asset)
        if asset.kind == "material":
            recorded = asset.receipt.get("version")
            owner = asset.project
            current = None
            if owner is None:
                current = core_library.core_version()
            elif (root / owner / "materials.toml").is_file():
                current = declared.get(owner)
            else:
                try:
                    current = project_materials_version(owner, root)
                except LibraryError as exc:
                    found.append(str(exc))
            if current is not None and recorded != current:
                found.append(f"{paths.display(asset.receipt_path)}: built from materials "
                             f"version {recorded}, but {owner or 'Core'}'s version is {current}; "
                             f"run `forge library build-materials {owner or '--core'}`")
        rows[asset.ref] = {**asset.to_dict(), "problems": found}
        if blender and asset.blend.is_file():
            requires = asset.receipt.get("requires") if asset.kind == "model" else None
            jobs.append({"key": asset.ref, "kind": asset.kind, "blend": str(asset.blend),
                         "collection": asset.collection,
                         "requires": requires if isinstance(requires, dict) else {},
                         "ground_contact": asset.receipt.get("ground_contact") is True,
                         "materials": _receipt_material_names(asset.receipt)})
    if jobs:
        inspected = run_blender("inspect", {"assets": jobs})
        for key, result in inspected.items():
            rows[key]["problems"] += [f"{rows[key]['blend']}: {p}" for p in result["problems"]]
            rows[key]["measured"] = result.get("bounds")
            rows[key]["images"] = [_relative(p, by_ref[key].blend.parent)[0]
                                   for p in result.get("images", [])]
        core_graphs = {}
        for key, result in inspected.items():
            if by_ref[key].project is None:
                core_graphs.update({h: n for n, h in result.get("graphs", {}).items()})
        for key, result in inspected.items():
            if by_ref[key].project:
                for name, digest in result.get("graphs", {}).items():
                    if digest in core_graphs:
                        warnings.append(f"W1 {key}: {name} duplicates {core_graphs[digest]}")
    return {"assets": list(rows.values()), "problems": problems, "warnings": warnings}


def _receipt_material_names(receipt: dict) -> list[str]:
    """Every material name a material library receipt lists, moving twins included."""
    return list(_stored_picks(receipt))


def index_clean(report: dict) -> bool:
    return not report["problems"] and not any(row["problems"] for row in report["assets"])


# ------------------------------------------------------------------------------ deps

def build_blends(build: str) -> list[Path]:
    """The saved `.blend` files a build's sources name (its SPEC's, ITEM's and RESOURCE's),
    resolved."""
    from . import entities

    module = entities.load(build)
    root = entities.source_root(build)
    found: list[Path] = []
    for name in ("SPEC", "ITEM", "RESOURCE"):
        spec = getattr(module, name, None)
        source = getattr(spec, "source", None)
        if source is None:
            continue
        found += [(root / item.path).resolve() for item in blend_sources(source)
                  if isinstance(item, BlendSource)]
    return list(dict.fromkeys(found))


def write_blend_deps(blends: list[Path], *, inspected: dict | None = None) -> list[dict]:
    """Record what each saved `.blend` reads from outside itself in `<stem>.deps.json`, from
    Blender (`forge.bl.sources.image_dependencies`), opening each file read only. A file that
    reads nothing outside itself has no record (a stale one is removed). Refuses, before
    writing anything for it, a file whose bytes change while it is inspected.

    Returns one report per file: `{blend, deps, written, images, libraries, warnings}`."""
    blends = [Path(b).resolve() for b in blends]
    missing = [b for b in blends if not b.is_file()]
    if missing:
        raise LibraryError("no such .blend: " + ", ".join(paths.display(b) for b in missing))
    before = {str(b): file_sha256(b) for b in blends}
    if inspected is None:
        inspected = run_blender("deps", {"blends": [str(b) for b in blends]})
    reports = []
    for blend in blends:
        if file_sha256(blend) != before[str(blend)]:
            raise LibraryError(f"{paths.display(blend)} changed while it was inspected; "
                               "nothing recorded for it")
        found = inspected[str(blend)]
        warnings = [f"stores image {Path(p).name} as an absolute path; make paths relative"
                    for p, rel in found.get("relative", {}).items() if not rel]
        images, libraries = [], []
        for key, out in (("images", images), ("libraries", libraries)):
            for item in found.get(key, []):
                text, ok = _relative(item, blend.parent)
                if not ok:
                    warnings.append(f"{key[:-1]} {text} is on another drive and cannot be "
                                    "recorded relative to the .blend")
                out.append(text)
        record_path = inputs.deps_path(blend)
        written = bool(images or libraries)
        if written:
            record = {"schema": inputs.DEPS_SCHEMA, "blend": blend.name,
                      "blend_sha256": before[str(blend)], "images": sorted(set(images)),
                      "libraries": sorted(set(libraries))}
            record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        elif record_path.is_file():
            record_path.unlink()
        reports.append({"blend": paths.display(blend), "deps": paths.display(record_path),
                        "written": written, "images": sorted(set(images)),
                        "libraries": sorted(set(libraries)),
                        "packed": found.get("packed", []), "warnings": warnings})
    return reports


def refresh_deps_for_validate(build: str) -> int:
    """`forge validate <build>`'s dependency step: write each source `.blend`'s
    `<stem>.deps.json` and print what it records. 0 when done, 1 when refused."""
    from .entities import UnknownBuild

    try:
        blends = build_blends(build)
        reports = write_blend_deps(blends) if blends else []
    except (LibraryError, UnknownBuild) as exc:
        print(f"[forge] deps: {exc}", file=sys.stderr)
        return 1
    for report in reports:
        state = (f"{len(report['images'])} image(s), {len(report['libraries'])} library(ies) -> "
                 f"{report['deps']}" if report["written"] else "reads nothing outside itself")
        print(f"[forge] deps {report['blend']}: {state}")
        if report["images"]:
            print("[forge] deps warning: a building or item review refuses unpacked images; "
                  "pack them into the candidate (File > External Data > Pack Resources)")
        for warning in report["warnings"]:
            print(f"[forge] deps warning: {warning}")
    return 0


# ------------------------------------------------------------------------------ append

APPEND = r'''
import bpy
from pathlib import Path
from mathutils import Vector

path = str(Path(ARGS["blend"]).resolve())
want = ARGS.get("collection")
picked = ARGS.get("materials")
scene = bpy.context.scene
KINDS = [k for k in ("objects", "meshes", "materials", "images", "node_groups", "collections",
                     "curves", "armatures", "actions", "textures", "lights", "cameras",
                     "lattices", "metaballs", "fonts", "grease_pencils", "pointclouds",
                     "volumes", "hair_curves") if hasattr(bpy.data, k)]
before = {i.as_pointer() for k in KINDS for i in getattr(bpy.data, k)}


def _added():
    return [i for k in KINDS for i in getattr(bpy.data, k) if i.as_pointer() not in before]


with bpy.data.libraries.load(path, link=False, reuse_local_id=True) as (source, loaded):
    if picked:
        missing = [n for n in picked if n not in source.materials]
        if missing:
            raise ValueError(f"{Path(path).name} has no material(s) {missing}")
        loaded.materials = list(picked)
    else:
        names = list(source.collections)
        if want:
            if want not in names:
                raise ValueError(f"{Path(path).name} has no collection {want!r}; it has {names}")
            loaded.collections = [want]
        elif len(names) == 1:
            loaded.collections = names
        elif not names:
            loaded.objects = list(source.objects)
        else:
            raise ValueError(f"{Path(path).name} holds collections {names}; its receipt must "
                             "name the one to append (collection)")
packed = sorted(i.name for i in bpy.data.images
                if i.as_pointer() not in before and i.packed_file is not None)
if packed:
    bpy.data.batch_remove(_added())
    raise ValueError(f"{Path(path).name} brought packed image(s) {packed}; a library keeps "
                     "textures unpacked, so nothing was appended")
used = {}
roots, objects, offset = [], [], Vector((0.0, 0.0, 0.0))
if picked:
    for m in loaded.materials:
        if m is not None:
            # Blender clears fake users on append. Keep loose picks through save and reopen.
            m.use_fake_user = True
            used[m.as_pointer()] = m
else:
    if loaded.collections:
        roots = [c for c in loaded.collections if c is not None]
        for c in roots:
            if c.name not in scene.collection.children:
                scene.collection.children.link(c)
        objects = list(dict.fromkeys(o for c in roots for o in c.all_objects))
    else:
        objects = [o for o in loaded.objects if o is not None]
        holder = bpy.data.collections.new(ARGS.get("name") or Path(path).stem)
        scene.collection.children.link(holder)
        for o in objects:
            holder.objects.link(o)
        roots = [holder]
    if not objects:
        raise ValueError(f"{Path(path).name} appended no objects")
    bpy.context.view_layer.update()
    offset = Vector(ARGS.get("at") or (0.0, 0.0, 0.0))
    solid = [o for o in objects if o.type in {"MESH", "CURVE", "SURFACE", "META", "FONT"}]
    if ARGS.get("ground", True) and solid:
        offset.z -= min((o.matrix_world @ Vector(c)).z for o in solid for c in o.bound_box)
    for o in objects:
        if o.parent is None or o.parent not in objects:
            o.location = o.location + offset
    for o in objects:
        if o.data is not None:
            used[o.data.as_pointer()] = o.data
        for slot in o.material_slots:
            if slot.material is not None:
                used[slot.material.as_pointer()] = slot.material
new_by_kind = {}
for k in KINDS:
    for i in getattr(bpy.data, k):
        if i.as_pointer() not in before:
            used[i.as_pointer()] = i
            new_by_kind.setdefault(k, []).append(i.name)
for i in used.values():
    i[ARGS["stamp"]["key"]] = ARGS["stamp"]["value"]
fresh = [i for i in bpy.data.images if i.as_pointer() not in before]
absolute = sorted(i.name for i in fresh if i.filepath and not i.filepath.startswith("//"))
warnings = []
if absolute:
    warnings.append(f"image(s) {absolute} hold absolute paths; save the file and make paths "
                    "relative")
result = {"collections": [c.name for c in roots], "objects": [o.name for o in objects],
          "materials": [m.name for m in loaded.materials if m is not None] if picked else [],
          "new": new_by_kind, "stamped": len(used), "stamp": ARGS["stamp"]["value"],
          "offset": list(offset), "absolute_images": absolute,
          "warnings": warnings}
'''
"""Inside Blender: append one library asset into the open scene (`forge library append`). Needs
`ARGS = {"blend", "collection", "materials", "at", "ground", "name", "stamp": {"key", "value"}}`;
sets `result`. An asset that brings a packed image is refused and everything it added removed
first. With `materials`, only those materials of a material library are appended.
Otherwise the asset's collection (or its loose objects, in a new collection) is linked to the
scene collection and its top objects moved by `at`, and, for a grounded asset, so its lowest
point sits at `at`'s z. Every datablock the append added, and the data and materials its objects
use, carry `forge_asset`."""


def _parse_at(text: str | None) -> list[float] | None:
    if text is None:
        return None
    parts = [p for p in text.replace(" ", "").split(",") if p != ""]
    if len(parts) != 3:
        raise LibraryError(f"--at takes x,y,z, not {text!r}")
    try:
        return [float(p) for p in parts]
    except ValueError as exc:
        raise LibraryError(f"--at takes three numbers, not {text!r}") from exc


def _stored_picks(receipt: dict) -> dict[str, tuple[str, str, bool]]:
    """Look up Blender names through the receipt, including projects with custom prefixes."""
    names = {}
    for cls, entry in (receipt.get("classes") or {}).items():
        variants = entry.get("variants", {}) if isinstance(entry, dict) else {}
        for variant, row in variants.items() if isinstance(variants, dict) else ():
            if isinstance(row, dict):
                for field in ("material", "moving"):
                    if isinstance(row.get(field), str):
                        names[row[field]] = (cls, variant, field == "moving")
    return names


def material_names(asset: LibraryAsset, wanted: list[str], *, moving: bool = False) -> list[str]:
    """The material library names `wanted` picks: `<class>` (its default variant),
    `<class>.<variant>`, or a material's full name, through the receipt's class index; with
    `moving`, each pick's `|moving` twin. Raises `LibraryError` for an unknown pick or a look
    that has no moving twin."""
    classes = asset.receipt.get("classes") or {}
    stored = _stored_picks(asset.receipt)
    out = []
    for pick in wanted:
        if pick in stored:
            cls, variant, explicit_moving = stored[pick]
            if explicit_moving or not moving:
                out.append(pick)
                continue
        else:
            cls, _, variant = pick.partition(".")
        entry = classes.get(cls)
        if not isinstance(entry, dict):
            raise LibraryError(f"{asset.ref} has no material class {cls!r}; known: "
                               f"{sorted(classes)[:30]}")
        variants = entry.get("variants") or {}
        variant = variant or entry.get("default")
        declarative = (asset.project is None
                       or asset.receipt.get("function") == "forge.bl.core_materials.material"
                       or (asset.folder.parent.parent / "materials.toml").is_file())
        if declarative and variant not in variants:
            raise LibraryError(f"{asset.ref}: choose an explicit variant for {cls!r}; "
                               f"available here: {sorted(variants)}")
        variant = variant or next(iter(variants), None)
        row = variants.get(variant)
        if not isinstance(row, dict):
            raise LibraryError(f"{asset.ref} class {cls!r} has no variant {variant!r}; known: "
                               f"{sorted(variants)}")
        name = row.get("moving") if moving else row.get("material")
        if not name:
            raise LibraryError(f"{cls}.{variant} has no moving twin: "
                               f"{row.get('moving_refused') or 'none was built'}")
        out.append(name)
    return out


def material_selections(project: str | None, wanted: list[str], *, moving: bool = False,
                        content: Path | None = None) -> list[tuple[LibraryAsset, list[str]]]:
    """Resolve the complete order before appending, keeping each material with its source."""
    root = _content(content)
    if project and (project.startswith((".", "_")) or Path(project).name != project):
        raise LibraryError(f"expected a project id, got {project!r}")
    assets, _ = scan(root, project=project)
    libraries = {asset.project: asset for asset in assets
                 if asset.kind == "material" and asset.project in (None, project)}
    spec = (core_library.resolve_project_spec(project, root)
            if project and (root / project / "materials.toml").is_file() else None)
    groups = {}
    stored = {}
    for owner in dict.fromkeys((project, None)):
        if owner in libraries:
            for name, (cls, variant, _) in _stored_picks(libraries[owner].receipt).items():
                stored.setdefault(name, (owner, cls, variant))
    for pick in wanted:
        if pick in stored:
            owner, cls, variant = stored[pick]
            if spec:
                row = spec["classes"].get(cls, {}).get("variants", {}).get(variant)
                if not row or (row["origin"] == "core") != (owner is None):
                    raise LibraryError(f"unknown, hidden or overridden material {pick!r}")
            selected = material_names(libraries[owner], [pick], moving=moving)
            groups.setdefault(owner, []).extend(selected)
            continue
        cls, _, variant = pick.partition(".")
        if spec:
            entry = spec["classes"].get(cls, {})
            variant = variant or entry.get("default")
            if entry and not variant:
                raise LibraryError(f"{cls!r} needs an explicit variant; known: "
                                   f"{sorted(entry['variants'])}")
            row = entry.get("variants", {}).get(variant)
            if not row:
                raise LibraryError(f"unknown or hidden material {pick!r} in {project}; "
                                   f"known: {sorted(entry.get('variants', {}))}")
            pick = f"{cls}.{variant}"
            owner = None if row["origin"] == "core" else project
        else:
            owner = None
            if project in libraries:
                local = libraries[project].receipt
                entry = (local.get("classes") or {}).get(cls, {})
                if entry and (not variant or variant in entry.get("variants", {})):
                    owner = project
        asset = libraries.get(owner)
        if asset is None:
            raise LibraryError(f"missing library for {pick!r}; run forge library build-materials "
                               f"{owner or '--core'}")
        names = material_names(asset, [pick], moving=moving)
        groups.setdefault(owner, []).extend(names)
    for owner in groups:
        if owner is None or spec:
            current = spec["version"] if owner else core_library.core_version()
            if libraries[owner].receipt.get("version") != current:
                raise LibraryError(f"stale library for {owner or 'Core'}; run forge library "
                                   f"build-materials {owner or '--core'}")
    return [(libraries[owner], list(dict.fromkeys(names))) for owner, names in groups.items()]


def append_args(asset: LibraryAsset, at: list[float] | None = None,
                materials: list[str] | None = None) -> dict:
    """The `APPEND` snippet's `ARGS` for `asset`. A model whose receipt says it does not touch
    the ground keeps its origin at `at`; every other is grounded. A material library appends
    only the `materials` named (`material_names`), and needs at least one."""
    if not asset.blend.is_file():
        raise LibraryError(f"{asset.ref}: its file {paths.display(asset.blend)} is missing")
    if asset.kind == "material" and not materials:
        raise LibraryError(f"{asset.ref} is a material library; name the materials to append "
                           "(--material <class>[.<variant>])")
    if asset.kind == "model" and materials:
        raise LibraryError(f"{asset.ref} is a model; --material applies to a material library")
    return {"blend": str(asset.blend.resolve()), "collection": asset.collection, "at": at,
            "materials": list(materials or []) or None,
            "ground": asset.receipt.get("ground_contact", True) is not False,
            "name": asset.id, "stamp": {"key": STAMP, "value": asset.stamp}}


def append_source(asset: LibraryAsset, at: list[float] | None = None,
                  materials: list[str] | None = None) -> str:
    """The `APPEND` snippet with its arguments, for the live session (`scripts/mcp.py call`)."""
    args = append_args(asset, at, materials)
    return f"import json\nARGS = json.loads({json.dumps(args)!r})\n" + APPEND


def _master_blends() -> set[Path]:
    """Every saved `.blend` a known build's source pins (`build_blends` over `entities.index`)."""
    from . import entities

    found: set[Path] = set()
    try:
        builds = list(entities.index())
    except Exception:  # noqa: BLE001 -- no content root or index: no build pins anything here
        return found
    for build in builds:
        try:
            found.update(build_blends(build))
        except Exception:  # noqa: BLE001 -- a build that does not load is not checked here
            continue
    return found


def refuse_target(target: Path) -> str | None:
    """Why `target` may not take an append, or None: a master (a `.blend` beside a `builds/`
    folder, or any a build's source pins) or an accepted review copy is never edited in place,
    and a library asset is pinned by its receipt. Revise a candidate copy instead."""
    target = Path(target).resolve()
    if target.suffix.lower() != ".blend":
        return f"{target.name} is not a .blend"
    if (target.parent / "builds").is_dir():
        return (f"{paths.display(target)} sits at a bundle's root, where its master lives; "
                "append into a candidate copy (candidate/<name>.blend)")
    parts = {part.lower() for part in target.parts}
    if "review" in parts or LIBRARY.lower() in parts:
        return (f"{paths.display(target)} is an accepted review copy or a library asset; "
                "append into a candidate copy")
    if target in _master_blends():
        return (f"{paths.display(target)} is a build's pinned master; append into a candidate "
                "copy (candidate/<name>.blend)")
    return None


def append_into(asset: LibraryAsset, target: Path, at: list[float] | None = None,
                materials: list[str] | None = None) -> dict:
    """Append `asset` into the saved `target` headlessly and save it Zstd compressed, with
    every appended image relative. Refuses a master, review copy or library file
    (`refuse_target`) and an asset with packed images."""
    return _into(target, {"args": append_args(asset, at, materials)})


def _into(target: Path, job: dict) -> dict:
    target = Path(target).resolve()
    reason = refuse_target(target)
    if reason:
        raise LibraryError(reason)
    if not target.is_file():
        raise LibraryError(f"no such .blend: {target}")
    return run_blender("append", {"target": str(target), **job})


# ------------------------------------------------------------------------------ materials

def _project_classes(project: str) -> dict:
    """Palette prose for each palette colour of `project`'s style profile, `{colour: text}`."""
    from . import style

    try:
        profile = style.consumer(project)
    except KeyError:
        return {}
    palette = style.entries(profile.get("palette", {}))
    return {name: " ".join(str(entry.get(k, "")) for k in ("use", "note")).strip()
            for name, entry in palette.items() if isinstance(entry, dict)}


def init_library(content: Path | None = None, *, force: bool = False) -> dict:
    """Install bundled textures and build Core. Preserve local edits unless --force is given."""
    content = _content(content)
    shipped = ROOT / "library/core/textures"
    textures = content / "textures"
    for src in sorted(shipped.rglob("*")):
        if not src.is_file():
            continue
        dst = textures / src.relative_to(shipped)
        if not dst.resolve().is_relative_to(content.resolve()):
            raise LibraryError(f"texture destination lies outside the content root: {dst}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst == textures / "ATTRIBUTION.md":
            credit = src.read_text(encoding="utf-8").strip()
            existing = dst.read_text(encoding="utf-8") if dst.exists() else ""
            if credit and credit not in existing:
                with dst.open("a", encoding="utf-8") as stream:
                    stream.write(("\n\n" if existing else "") + credit + "\n")
        elif force or not dst.exists():
            dst.write_bytes(src.read_bytes())
    return build_materials(None, content)


def build_materials(project: str | None = None, content: Path | None = None) -> dict:
    """Build Core, a project's declared changes or its legacy Python library."""
    content = _content(content)
    if project is not None:
        if (not project or project.startswith(("_", ".")) or Path(project).name != project
                or not (content / project).is_dir()):
            raise LibraryError(f"no project folder {project!r} in the content root")
        if not (content / project / "materials.toml").is_file():
            return _legacy_materials(project, content)
        errors, _ = core_library.lint_project_materials(project, content)
        if errors:
            raise LibraryError("\n".join(errors))
    folder = (content / (project or "")) / LIBRARY / MATERIALS
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / (f"{project}-materials.blend" if project else CORE_MATERIALS)
    return run_blender("core_materials", {"project": project, "out": str(out),
                                           "content": str(content)})


def _legacy_materials(project: str, content: Path) -> dict:
    """Generate `<project>/_library/materials/<project>-materials.blend` from the project's
    `_shared/materials.py` (every class's every variant, and its `|moving` twin where the look
    allows one), saved Zstd compressed with relative unpacked textures, and its `receipt.json`:
    the class index `forge.catalog` reads. Returns the receipt."""
    project_dir = content / project
    module_file = project_dir / "_shared" / f"{MATERIALS_MODULE[0]}.py"
    if not module_file.is_file():
        raise LibraryError(f"{project} has no material library code at "
                           f"{paths.display(module_file)}")
    folder = project_dir / LIBRARY / MATERIALS
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{project}-materials.blend"
    module = f"{project.replace('-', '_')}_shared.{MATERIALS_MODULE[0]}"
    built = run_blender("materials", {"module": module, "out": str(out)})
    prose = _project_classes(project)
    classes: dict[str, dict] = {}
    for row in built["materials"]:
        entry = classes.setdefault(row["class"], {"default": row.get("default"), "variants": {}})
        variant = {"palette": row.get("palette") or "", "material": row["name"],
                   "moving": row.get("moving")}
        if row.get("moving_refused"):
            variant["moving_refused"] = row["moving_refused"]
        entry["variants"][row["variant"]] = variant
    for entry in classes.values():
        colours = dict.fromkeys(v["palette"] for v in entry["variants"].values() if v["palette"])
        entry["text"] = " ".join(prose.get(c, "") for c in colours).strip()
    receipt = {"kind": "material-library", "schema": RECEIPT_SCHEMA, "project": project,
               "version": built["version"], "blend": out.name, "sha256": file_sha256(out),
               "function": f"{module}.{MATERIALS_MODULE[1]}", "blender": built["blender"],
               "classes": classes,
               "images": sorted(_relative(p, folder)[0] for p in built.get("images", []))}
    (folder / RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


# ------------------------------------------------------------------------------ Blender side

def _uv_reads(tree, seen=None) -> set[str]:
    """UV map names a node tree (and the groups it uses) reads by name."""
    seen = set() if seen is None else seen
    if tree is None or tree.as_pointer() in seen:
        return set()
    seen.add(tree.as_pointer())
    found: set[str] = set()
    for node in tree.nodes:
        kind = node.bl_idname
        if kind == "ShaderNodeUVMap" and node.uv_map:
            found.add(node.uv_map)
        elif kind == "ShaderNodeNormalMap" and node.space == "TANGENT" and node.uv_map:
            found.add(node.uv_map)
        elif kind == "ShaderNodeTangent" and node.direction_type == "UV_MAP" and node.uv_map:
            found.add(node.uv_map)
        elif kind == "ShaderNodeGroup":
            found |= _uv_reads(node.node_tree, seen)
    return found


def _inspect(job: dict) -> dict:
    """Inside Blender: one library file's problems, opened and never saved."""
    import bpy
    from mathutils import Vector

    from forge.bl.sources import image_dependencies

    bpy.ops.wm.open_mainfile(filepath=job["blend"], load_ui=False)
    deps = image_dependencies()
    problems = [f"packed image {name!r}: a library keeps its textures unpacked and relative"
                for name in deps["packed"]]
    problems += [f"image {Path(p).name} is stored as an absolute path; make paths relative"
                 for p, relative in deps["relative"].items() if not relative]
    problems += [f"missing image {p}" for p in deps["images"] if not Path(p).is_file()]
    problems += [f"links library {p}: a library asset is self-contained (append, never link)"
                 for p in deps["libraries"]]
    bounds = None
    if job["kind"] == "model":
        name = job.get("collection")
        collection = bpy.data.collections.get(name) if name else None
        if name and collection is None:
            problems.append(f"no collection {name!r}")
        objects = list(collection.all_objects) if collection else list(bpy.data.objects)
        meshes = [o for o in objects if o.type == "MESH"]
        if not meshes:
            problems.append("no mesh object to append")
        requires = job.get("requires") or {}
        declared = set(requires.get("uv", []))
        for ob in meshes:
            uvs = {layer.name for layer in ob.data.uv_layers}
            attributes = {a.name for a in ob.data.attributes}
            for uv in requires.get("uv", []):
                if uv not in uvs:
                    problems.append(f"{ob.name}: requires UV map {uv!r}; the mesh has "
                                    f"{sorted(uvs)}")
            for attribute in requires.get("attributes", []):
                if attribute not in attributes:
                    problems.append(f"{ob.name}: requires attribute {attribute!r}; the mesh "
                                    "lacks it")
            for slot in ob.material_slots:
                material = slot.material
                if material is None or material.node_tree is None:
                    continue
                for uv in sorted(_uv_reads(material.node_tree)):
                    if uv not in uvs:
                        problems.append(f"{ob.name}: material {material.name!r} reads UV map "
                                        f"{uv!r}, which the mesh lacks (it has {sorted(uvs)})")
                    elif uv not in declared:
                        problems.append(f"{ob.name}: material {material.name!r} reads UV map "
                                        f"{uv!r}; declare it in the receipt's requires.uv")
        if meshes:
            bpy.context.view_layer.update()
            corners = [ob.matrix_world @ Vector(c) for ob in meshes for c in ob.bound_box]
            low = [min(c[i] for c in corners) for i in range(3)]
            high = [max(c[i] for c in corners) for i in range(3)]
            bounds = {"min": [round(v, 4) for v in low], "max": [round(v, 4) for v in high]}
            if job.get("ground_contact") and abs(low[2]) > 1e-3:
                problems.append(f"lowest point at z = {low[2]:.4f}; a grounded asset's origin "
                                "sits on its base (z = 0)")
    else:
        missing = [n for n in job.get("materials", []) if n not in bpy.data.materials]
        if missing:
            problems.append(f"{len(missing)} material(s) its receipt lists are not in the file: "
                            f"{missing[:5]}")
    graphs = {}
    if job["kind"] == "material":
        from forge.bl.core_materials import node_graph_hash

        graphs = {name: node_graph_hash(bpy.data.materials[name])
                  for name in job["materials"] if name in bpy.data.materials}
    return {"problems": problems, "images": deps["images"], "bounds": bounds, "graphs": graphs}


def _deps(job: dict) -> dict:
    import bpy

    from forge.bl.sources import image_dependencies

    out = {}
    for blend in job["blends"]:
        bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False)
        out[blend] = image_dependencies()
    return out


def _relative_images(images, folder: Path) -> list[str]:
    """Make each unpacked file image's path relative to the open file (`//`), where it can be."""
    import bpy

    stuck = []
    for image in images:
        if image.packed_file is not None or not image.filepath:
            continue
        if not image.filepath.startswith("//"):
            try:
                image.filepath = bpy.path.relpath(bpy.path.abspath(image.filepath),
                                                  start=str(folder))
            except ValueError:
                stuck.append(image.name)
    return stuck


def _append_single(args: dict) -> dict:
    scope = {"ARGS": args}
    exec(compile(APPEND, "forge.library_assets.APPEND", "exec"), scope)  # noqa: S102
    return scope["result"]


def _append_batch(batch: list[dict]) -> dict:
    """Load picks from several origins in one live checkpoint or headless save."""
    import bpy

    before = {item.as_pointer() for item in bpy.data.user_map()}
    try:
        results = [_append_single(args) for args in batch]
    except Exception:
        bpy.data.batch_remove([item for item in bpy.data.user_map()
                               if item.as_pointer() not in before])
        raise
    return {"sources": results, "materials": [n for r in results for n in r["materials"]],
            "warnings": [w for r in results for w in r["warnings"]]}


def _append(job: dict) -> dict:
    import bpy

    target = Path(job["target"])
    bpy.ops.wm.open_mainfile(filepath=str(target), load_ui=False)
    before = {i.as_pointer() for i in bpy.data.images}
    result = _append_batch(job["batch"]) if "batch" in job else _append_single(job["args"])
    added = [i for i in bpy.data.images if i.as_pointer() not in before]
    stuck = _relative_images(added, target.parent)
    if stuck:
        result["warnings"].append(f"image(s) {stuck} are on another drive and stay absolute")
    bpy.ops.wm.save_mainfile(filepath=str(target), compress=True, relative_remap=True)
    result["saved"] = str(target)
    return result


def _core_materials(job: dict) -> dict:
    from forge.bl.core_materials import build_blend

    return build_blend(Path(job["out"]), project=job["project"], content_root=Path(job["content"]))


def _materials(job: dict) -> dict:
    import importlib

    import bpy

    from forge import entities

    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
    entities.register_shared()
    module = importlib.import_module(job["module"])
    material = getattr(module, MATERIALS_MODULE[1])
    spec = getattr(module, "spec", None)
    rows, failed = [], []
    for cls in getattr(module, MATERIALS_MODULE[3])():
        default = None
        if spec is not None:
            try:
                default = spec(cls)["variant"]
            except Exception:  # noqa: BLE001 -- the default is advisory
                default = None
        for variant in getattr(module, MATERIALS_MODULE[4])(cls):
            row = {"class": cls, "variant": variant, "default": default}
            try:
                built = material(cls, variant)
            except Exception as exc:  # noqa: BLE001 -- reported per material, then refused
                failed.append(f"{cls}.{variant}: {exc}")
                continue
            row["name"] = built.name
            if spec is not None:
                try:
                    row["palette"] = spec(cls, variant).get("palette") or ""
                except Exception:  # noqa: BLE001
                    row["palette"] = ""
            try:
                twin = material(cls, variant, moving=True)
            except Exception as exc:  # noqa: BLE001 -- a look that reads the scene has no twin
                row["moving"] = None
                row["moving_refused"] = str(exc).splitlines()[0][:300]
            else:
                row["moving"] = twin.name
            rows.append(row)
    if failed:
        raise RuntimeError("material(s) failed to build, nothing saved:\n  " + "\n  ".join(failed))
    for item in bpy.data.materials:
        item.use_fake_user = True
        item.asset_mark()
    packed = [i.name for i in bpy.data.images if i.packed_file is not None]
    if packed:
        raise RuntimeError(f"packed image(s) {packed}: a material library keeps textures "
                           "unpacked, so nothing was saved")
    out = Path(job["out"])
    # The second save below would otherwise leave a `.blend1` backup beside the library.
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True, relative_remap=True)
    stuck = _relative_images(list(bpy.data.images), out.parent)
    if stuck:
        raise RuntimeError(f"image(s) {stuck} cannot be made relative to {out.parent}")
    bpy.ops.wm.save_mainfile(filepath=str(out), compress=True, relative_remap=True)
    images = [str(Path(bpy.path.abspath(i.filepath)).resolve()) for i in bpy.data.images
              if i.packed_file is None and i.filepath and i.source in {"FILE", "SEQUENCE", "TILED"}]
    return {"materials": rows, "version": int(getattr(module, MATERIALS_MODULE[2])()),
            "images": sorted(set(images)), "blender": bpy.app.version_string}


def _inspect_all(job: dict) -> dict:
    return {item["key"]: _inspect(item) for item in job["assets"]}


def _rollback(job: dict) -> dict:
    """Open a saved copy in isolation and reject unresolved as well as live file references."""
    import bpy

    out = {}
    for blend in job["blends"]:
        if "FINISHED" not in bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False):
            raise LibraryError("Blender did not open the rollback source")
        # `bpy.utils.blend_paths` also lists the file each appended part came from, which Blender
        # never opens again. A linked block's own paths start from its library's folder.
        external = {str(Path(bpy.path.abspath(p, library=block.library)).resolve())
                    for block, used in bpy.data.file_path_map().items() for p in used if p}
        if bpy.data.cache_files or bpy.data.volumes or bpy.data.movieclips:
            external.add("scene uses caches, volumes or clips")
        out[blend] = {"external_paths": sorted(external)}
    return out


BLENDER_OPS = {"rollback": _rollback, "inspect": _inspect_all, "deps": _deps, "append": _append,
               "materials": _materials, "core_materials": _core_materials}


def blender_main(argv: list[str] | None = None) -> None:
    """Inside Blender: `-- <op> <job.json> <result.json>`."""
    argv = list(sys.argv if argv is None else argv)
    op, job_path, result_path = argv[argv.index("--") + 1:][:3]
    if op not in BLENDER_OPS:
        raise SystemExit(f"unknown library op {op!r}")
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    result = BLENDER_OPS[op](job)
    Path(result_path).write_text(json.dumps(result), encoding="utf-8")


# ------------------------------------------------------------------------------ CLI

def _print_rows(rows: list[dict]) -> None:
    for kind, heading in (("model", "MODELS"), ("material", "MATERIALS")):
        group = [r for r in rows if r["kind"] == kind]
        if not group:
            continue
        print(heading)
        for row in group:
            where = row["project"] or SHARED
            print(f"  {row['category']}/{row['id']:<28} [{where}]  {row.get('catalog') or ''}")
            if row.get("summary"):
                print(f"      {row['summary']}")


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="forge library", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("list", help="the models and materials in every library")
    listing.add_argument("--project", help="only the shared library and this project's")
    listing.add_argument("--json", action="store_true")
    checking = sub.add_parser("index", help="check every receipt against its file")
    checking.add_argument("--project", help="only the shared library and this project's")
    checking.add_argument("--static", action="store_true",
                          help="receipts and digests only, without opening Blender")
    checking.add_argument("--json", action="store_true")
    adding = sub.add_parser("append", help="append an asset into the live scene, or a file")
    adding.add_argument("asset", nargs="?", help="<id>, <cat>/<id>, <project>:<id> or _library:<id>")
    adding.add_argument("--project", help="prefer this project's library")
    adding.add_argument("--at", help="x,y,z of the asset's origin (default 0,0,0)")
    adding.add_argument("--into", type=Path, help="a saved candidate .blend to append into "
                        "headlessly (saved Zstd compressed); default the live session")
    adding.add_argument("--material", action="append", default=[],
                        help="from a material library: <class>[.<variant>] or a full name "
                             "(repeatable)")
    adding.add_argument("--moving", action="store_true",
                        help="with --material: each material's |moving twin")
    adding.add_argument("--set", dest="set_name", help="one project material set")
    adding.add_argument("--role", action="append", default=[], help="role from --set (repeatable)")
    sets = sub.add_parser("sets", help="list a project's material sets and roles")
    sets.add_argument("--project", required=True)
    sets.add_argument("--json", action="store_true")
    init = sub.add_parser("init", help="install Core textures and build its shared library")
    init.add_argument("--force", action="store_true", help="refresh existing Core textures")
    making = sub.add_parser("build-materials", help="generate a project or Core material library")
    making.add_argument("project", nargs="?")
    making.add_argument("--core", action="store_true", help="generate the shared Core library")
    args = parser.parse_args(argv)
    try:
        if args.action == "list":
            assets, problems = scan(project=args.project)
            rows = [a.to_dict() for a in assets]
            if args.json:
                print(json.dumps({"assets": rows, "problems": problems}, indent=2))
            else:
                _print_rows(rows)
                for problem in problems:
                    print(f"[library] {problem}")
            return 0
        if args.action == "index":
            report = index(project=args.project, blender=not args.static)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                for row in report["assets"]:
                    state = "ok" if not row["problems"] else f"{len(row['problems'])} problem(s)"
                    print(f"[library] {row['ref']}: {state}")
                    for problem in row["problems"]:
                        print(f"    {problem}")
                for problem in report["problems"]:
                    print(f"[library] {problem}")
                for warning in report["warnings"]:
                    print(f"[library] warning: {warning}")
                print(f"[library] {len(report['assets'])} asset(s) indexed")
            return 0 if index_clean(report) else 1
        if args.action == "sets":
            roles = core_library.material_sets(args.project, _content())
            if args.json:
                print(json.dumps(roles, indent=2))
            else:
                for name, entries in roles.items():
                    print(name)
                    for role, finish in entries.items():
                        print(f"  {role} = {finish}")
            return 0
        if args.action == "append":
            print(json.dumps(_append_picks(args), indent=2))
            return 0
        if args.action == "init":
            receipt = init_library(force=args.force)
        else:
            if bool(args.project) == args.core:
                raise LibraryError("build-materials takes either a project or --core")
            receipt = build_materials(args.project)
        print(f"[library] {receipt['blend']}: {len(receipt['classes'])} classes, materials "
              f"version {receipt['version']}, sha256 {receipt['sha256'][:12]}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"[library] {exc}", file=sys.stderr)
        return 1


def _append_picks(args: argparse.Namespace) -> dict:
    at = _parse_at(args.at)
    if args.set_name or args.role:
        if not (args.project and args.set_name and args.role) or args.asset:
            raise LibraryError("select roles with --project P --set NAME --role ROLE and no asset")
        args.material.extend(core_library.resolve_role(args.project, args.set_name, role, _content())
                             for role in args.role)
    if args.asset:
        asset = resolve_library_asset(args.asset, args.project)
        picked = (material_names(asset, args.material, moving=args.moving)
                  if args.material else None)
    else:
        if not args.material:
            raise LibraryError("append needs an asset, --material, or --set with --role")
        groups = material_selections(args.project, args.material, moving=args.moving)
        if len(groups) > 1:
            batch = [append_args(asset, at, names) for asset, names in groups]
            if args.into:
                return _into(args.into, {"batch": batch})
            return _live_source("from forge.library_assets import _append_batch\n"
                                f"result = _append_batch({batch!r})")
        asset, picked = groups[0]
    if args.into:
        return append_into(asset, args.into, at, picked)
    return _live_append(asset, at, picked)


def _live_append(asset: LibraryAsset, at: list[float] | None,
                 materials: list[str] | None = None) -> dict:
    """Append into the live session through `scripts/mcp.py` (checkpointed as a mutating call)."""
    return _live_source(append_source(asset, at, materials))


def _live_source(source: str) -> dict:
    import importlib.util

    module = sys.modules.get("mcp")
    if module is None or not hasattr(module, "call"):
        spec = importlib.util.spec_from_file_location("forge_mcp_client",
                                                      ROOT / "scripts" / "mcp.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    try:
        module.require_session()
        reply = module.call(source, strict_json=True, mutating=True)
    except (OSError, RuntimeError, TimeoutError) as exc:
        raise LibraryError(f"live append failed: {exc}; pass --into <candidate.blend> to "
                           "append into a saved file instead") from exc
    if hasattr(module, "_report_checkpoint"):
        module._report_checkpoint(reply)
    return reply.get("result")


def cmd_library(args: argparse.Namespace) -> int:
    """`forge library ...` from `scripts/forge.py`: the verb's remaining arguments."""
    return cli(list(getattr(args, "rest", []) or []) + list(getattr(args, "extra", []) or []))


if __name__ == "__main__":
    raise SystemExit(cli())

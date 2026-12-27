"""`forge convert-to-blend <build>`: turn a legacy procedural build into a pinned `.blend` master
(forge-v3 SPEC 6.3, Wave 3, `D7: A`), and the bundle helpers `forge migrate` shares.

    python scripts/forge.py convert-to-blend <build> [--dry-run] [--allow-dirty] [--json]
        [--samples N] [--directions] [--staging DIR] [--keep-staging] [--keep-authoring]
        [--repeat-check] [--allow-absolute-textures]

A build qualifies when its `SPEC.source` is a `ProceduralSource`, or a `VariantSource` whose every
variant is one. The conversion:

1. Builds each variant with `forge.bl.sources.prepare`, each in its own headless Blender, and
   saves it; then merges them into one Zstd-compressed (`compress=True`) `.blend`, one scene per
   variant (a single procedural source keeps its one scene). Image paths are made relative to the
   bundle, and a packed image, or one whose pixels exist only in memory, is refused. An image on
   another drive, which no relative path reaches, is refused unless `--allow-absolute-textures`.
2. Renders the procedural build and the converted file with the same `run.py --stage render`, in
   two Blender processes of this one engine (its `*.py` fingerprint is taken before the first and
   after the second render), into a staging folder outside the bundle. Each render records which
   sources it loaded, so a converted render that fell back to the procedural builder is refused.
3. Compares every file the two renders wrote: every image pixel for pixel, `render-setup.json`
   without the source digest it records and with each block name the merge had to suffix
   (`World.001` for a second variant's `World`) read as its variant's name, everything else byte
   for byte. Any difference refuses the conversion and leaves the bundle as it was, keeping the
   staging folder as evidence. `--repeat-check` then renders the procedural source once more and
   reports whether the engine repeats itself exactly; it never relaxes parity.
4. On exact parity (`D7: A`) it installs: the converted file becomes `<bundle>/<build>.blend`,
   the adapter's `SPEC` gains the pinned `BlendSource` (a `VariantSource` of its scenes), the
   master's `<build>.deps.json` is written when it reads images (`library_assets.write_blend_deps`),
   a fresh Blender loads the adapter and validates the pin, and the bundle's `authoring/*.py`
   move to `authoring/archive/`. The master and its deps record are checked absent again just
   before the install. Any failure restores every earlier step. `--dry-run` stops before
   installing.

The merged file is written beside the master as a hidden review-style snapshot
(`.<build>.review-<16 hex>-<pid>.blend`, `forge.review_packet._snapshot`), so its bundle-relative
image paths resolve during the render, git ignores it, and `forge.promote._orphan_snapshots` or
`forge migrate` removes one a killed run leaves. Nothing else is written into the bundle before
parity. A bundle with uncommitted changes is refused unless `--allow-dirty`.

`git_status` and `dirty` are the read-only git checks `scripts/migrate_v3.py` shares; the Blender
`rows` op gives it the construction rows of a master (`forge.bl.construction.rows`).
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from . import worker_admission as workers
import subprocess
import sys
import tempfile

from . import paths

ROOT = Path(__file__).resolve().parents[1]
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"
"""The first bytes of a Zstd frame: a `.blend` saved with `compress=True`."""
PIN = re.compile(rb"expected_sha256\s*=\s*(['\"])([0-9a-fA-F]{64})\1")
"""An adapter's pin literal, as `forge.promote._promote_pin` rewrites it."""
IMAGE_SUFFIXES = frozenset({".png", ".exr", ".tif", ".tiff", ".jpg", ".jpeg", ".webp", ".bmp"})
IDENTITY_KEYS = frozenset({"source_sha256"})
"""Keys a render's JSON records that name its source rather than describe its pixels."""
RENAMED_KINDS = ("objects", "meshes", "materials", "worlds", "cameras", "lights", "collections",
                 "node_groups", "images", "textures", "actions", "curves", "armatures",
                 "grease_pencils", "lightprobes", "particles", "shape_keys", "volumes")
"""The `bpy.data` collections whose append renames the merge records."""
SAMPLES = 128
"""`forge run`'s production sample count (`forge.pipeline.Options`)."""
ARCHIVE = "archive"
MASTER_NAME = "CONVERTED_MASTER"
"""The module constant a converted variant adapter pins its one master with, so the adapter keeps
the one `expected_sha256` literal promotion rewrites."""
BOOT = ("import sys; sys.path.insert(0, {root!r}); "
        "from forge import convert; convert.blender_main()")


class ConvertError(ValueError):
    """A conversion refused or failed; the message says why and what to do."""


# ------------------------------------------------------------------------------------ git


def git_status(root: Path) -> tuple[Path | None, list[Path]]:
    """`(toplevel, paths)`: the git work tree holding `root` and every path `git status` reports
    changed or untracked under it, absolute; `(None, [])` outside a work tree or without git. Any
    other `rev-parse` failure (a timeout, a `safe.directory` refusal) is a `ConvertError`, never
    read as no repository. Read-only: it takes no optional locks, so the index is never refreshed
    or written."""
    # LC_ALL=C keeps git's "not a git repository" message in English for the check below.
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    root = Path(root).resolve()

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, env=env,
                              check=False, timeout=600)

    try:
        top = git("rev-parse", "--show-toplevel")
    except FileNotFoundError:  # no git installed
        return None, []
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ConvertError(f"git rev-parse did not finish in {root}: {exc}") from exc
    if top.returncode != 0:
        error = top.stderr.decode("utf-8", "replace").strip()
        if "not a git repository" in error.lower():
            return None, []
        raise ConvertError(f"git rev-parse failed in {root}: {error}")
    toplevel = Path(top.stdout.decode("utf-8").strip()).resolve()
    try:
        done = git("status", "--porcelain=v1", "-z", "--untracked-files=normal", "--", ".")
    except (OSError, subprocess.TimeoutExpired) as exc:
        # Inside a work tree an unknown status is never read as clean.
        raise ConvertError(f"git status did not finish in {root}: {exc}") from exc
    if done.returncode != 0:
        raise ConvertError(f"git status failed in {root}: {done.stderr.decode('utf-8', 'replace')}")
    found: list[Path] = []
    fields = done.stdout.decode("utf-8", "surrogateescape").split("\0")
    index = 0
    while index < len(fields):
        entry = fields[index]
        index += 1
        if len(entry) < 4:
            continue
        code, name = entry[:2], entry[3:]
        found.append((toplevel / name).resolve())
        if "R" in code or "C" in code:
            # A rename or copy is followed by its original path.
            if index < len(fields) and fields[index]:
                found.append((toplevel / fields[index]).resolve())
            index += 1
    return toplevel, found


def dirty(bundle: Path, changed: list[Path]) -> list[str]:
    """The changed paths inside `bundle`, or an untracked folder that holds it, as posix strings
    relative to the bundle (`.` for a folder that holds the whole bundle)."""
    bundle = Path(bundle).resolve()
    hits = []
    for path in changed:
        if path == bundle or path.is_relative_to(bundle):
            hits.append(path.relative_to(bundle).as_posix() if path != bundle else ".")
        elif bundle.is_relative_to(path):
            hits.append(".")
    return sorted(set(hits))


# ------------------------------------------------------------------------------- blender


def run_blender(op: str, job: dict, *, log: Path | None = None,
                timeout: float | None = None) -> dict:
    """Run `op` (`blender_main`) in a headless Blender, launched as `forge run` launches
    `run.py`, and return its result. Its output goes on to `log`. Raises ConvertError with the
    tail of Blender's output when it fails."""
    from .gates import blender

    with tempfile.TemporaryDirectory(prefix="forge-convert-") as scratch:
        job_path = Path(scratch) / "job.json"
        result_path = Path(scratch) / "result.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")
        argv = [blender(), "-b", "--python-exit-code", "1", "--python-expr",
                BOOT.format(root=str(ROOT)), "--", op, str(job_path), str(result_path)]
        try:
            done = workers.run(argv, stage="convert-render" if op == "render" else "convert", cwd=ROOT, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
        except workers.AdmissionTimeout:
            raise
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ConvertError(f"Blender did not run {op}: {exc}") from exc
        if log is not None:
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a", encoding="utf-8") as handle:
                handle.write(f"==== {op} (exit {done.returncode})\n{done.stdout}\n{done.stderr}\n")
        if done.returncode != 0 or not result_path.is_file():
            tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-25:])
            raise ConvertError(f"Blender {op} failed (exit {done.returncode}):\n{tail}")
        return json.loads(result_path.read_text(encoding="utf-8"))


def _module(build: str):
    from . import entities
    return entities.load(build, reload=True)


def _image_problems() -> list[str]:
    """Images a saved file would lose or carry inside itself: packed, or with pixels that exist
    only in memory (painted or generated and changed)."""
    import bpy

    problems = []
    for image in bpy.data.images:
        if image.users == 0 or image.source in {"VIEWER"} or image.type == "RENDER_RESULT":
            continue
        if image.packed_file is not None:
            problems.append(f"image {image.name!r} is packed; masters keep textures unpacked")
        elif image.is_dirty:
            problems.append(f"image {image.name!r} has pixels only in memory, which a saved "
                            "file loses")
    return problems


def _op_inspect(job: dict) -> dict:
    from . import entities
    from .sources import ProceduralSource, VariantSource

    found = entities.find(job["build"])
    module = _module(job["build"])
    spec = getattr(module, "SPEC", None)
    out = {"build": found.id, "adapter": str(found.path), "package": found.path.is_dir(),
           "bundle": str(found.bundle) if found.bundle else None, "has_spec": spec is not None,
           "item": hasattr(module, "ITEM"), "resource": hasattr(module, "RESOURCE")}
    if spec is None:
        return out
    source = spec.source
    if isinstance(source, ProceduralSource):
        kind, variants = "procedural", [None]
    elif (isinstance(source, VariantSource) and source.variants
          and all(isinstance(child, ProceduralSource) for _, child in source.variants)):
        kind, variants = "variant", [name for name, _ in source.variants]
    else:
        kind, variants = type(source).__name__, []
    out.update(spec_id=spec.id, kind=kind, variants=variants)
    return out


def _op_prepare(job: dict) -> dict:
    import bpy

    from . import entities
    from .bl import sources as loader

    module = _module(job["build"])
    spec = module.SPEC
    loader.prepare(module, spec, entities.source_root(module), variant=job.get("variant"))
    problems = _image_problems()
    if len(bpy.data.scenes) != 1:
        problems.append(f"the builder left scenes {sorted(s.name for s in bpy.data.scenes)}; "
                        "a converted variant is one scene")
    if problems:
        raise ConvertError("; ".join(problems))
    if job.get("scene"):
        bpy.context.scene.name = job["scene"]
    names = sorted(ob.name for ob in bpy.context.scene.objects)
    Path(job["out"]).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=job["out"], compress=True)
    return {"scene": bpy.context.scene.name, "objects": names}


def _stem(name: str) -> str:
    """A block name without the `.NNN` suffix Blender adds to make it unique."""
    return re.sub(r"\.\d{3,}$", "", name)


def _op_merge(job: dict) -> dict:
    import bpy

    from .bl.sources import linked_libraries

    files = job["files"]
    bpy.ops.wm.open_mainfile(filepath=files[0]["path"], load_ui=False)
    # {scene: {kind: {merged name: name in its variant}}}: a block whose name the file already
    # held takes a `.NNN` suffix on append. Renders compare their JSON through this map.
    renamed: dict[str, dict[str, dict[str, str]]] = {}
    kinds = [kind for kind in RENAMED_KINDS if hasattr(bpy.data, kind)]
    for row in files[1:]:
        before = {kind: set(getattr(bpy.data, kind).keys()) for kind in kinds}
        with bpy.data.libraries.load(row["path"], link=False) as (available, loaded):
            if row["scene"] not in available.scenes:
                raise ConvertError(f"{row['path']} holds no scene {row['scene']!r}")
            offered = {kind: set(getattr(available, kind, ())) for kind in kinds}
            loaded.scenes = [row["scene"]]
        scene = loaded.scenes[0]
        if scene is None or scene.name != row["scene"]:
            raise ConvertError(f"scene {row['scene']!r} was renamed on merge")
        for kind in kinds:
            for name in set(getattr(bpy.data, kind).keys()) - before[kind]:
                # Only an unambiguous origin is mapped: one offered name with this stem, which
                # the file already held. Anything else stays unmapped, so compares strictly.
                origin = [o for o in offered[kind] if _stem(o) == _stem(name)]
                if len(origin) == 1 and origin[0] != name and origin[0] in before[kind]:
                    renamed.setdefault(row["scene"], {}).setdefault(kind, {})[name] = origin[0]
        if len(scene.objects) != len(row["objects"]):
            raise ConvertError(f"scene {row['scene']!r} holds {len(scene.objects)} objects after "
                               f"the merge, not its {len(row['objects'])}")
    if linked_libraries():
        raise ConvertError("the merged file links a library; a master is self-contained")
    for library in list(bpy.data.libraries):
        bpy.data.libraries.remove(library)
    problems = _image_problems()
    if problems:
        raise ConvertError("; ".join(problems))
    target = job["target"]
    # Every path is made absolute (from the staged file), then each image's relative to the
    # target, before the target's one save without remapping: saving it a second time would leave
    # Blender's `.blend1` version backup beside the master.
    bpy.ops.file.make_paths_absolute()
    folder = str(Path(target).parent)
    absolute = []
    for image in bpy.data.images:
        if (image.source not in {"FILE", "SEQUENCE", "TILED"} or not image.filepath
                or image.packed_file is not None):
            continue
        try:
            image.filepath = bpy.path.relpath(bpy.path.abspath(image.filepath), start=folder)
        except ValueError:  # another drive: no relative path exists
            absolute.append(image.name)
    if Path(target).exists():
        raise ConvertError(f"{target} already exists")
    bpy.ops.wm.save_as_mainfile(filepath=target, compress=True, relative_remap=False)
    return {"renamed": renamed, "absolute": sorted(absolute),
            "scenes": sorted(scene.name for scene in bpy.data.scenes)}


def _converted_source(row: dict):
    from .sources import BlendSource, VariantSource

    if not row.get("variants"):
        return BlendSource(row["path"], row["sha256"])
    return VariantSource(tuple((name, BlendSource(row["path"], row["sha256"], scene=name))
                               for name in row["variants"]))


def _op_render(job: dict) -> dict:
    """`run.py --stage render` into `job["out"]`, the build's source swapped for the converted
    file when the job names one; returns every source the render loaded."""
    from dataclasses import replace
    import importlib.util

    from .bl import sources as loader

    loaded = []
    real_load = loader.load

    def traced(source, root, *, variant=None):
        selected = real_load(source, root, variant=variant)
        loaded.append({"kind": type(selected).__name__, "path": getattr(selected, "path", None),
                       "scene": getattr(selected, "scene", None), "variant": variant})
        return selected

    loader.load = traced
    spec = importlib.util.spec_from_file_location("forge_convert_run", ROOT / "run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    if job.get("source"):
        converted = _converted_source(job["source"])
        real_build = run.load_build

        def load_build(name):
            module = real_build(name)
            module.SPEC = replace(module.SPEC, source=converted)
            return module

        run.load_build = load_build
    sys.argv = ["blender", "--", "--build", job["build"], "--stage", "render", "--out",
                job["out"], "--samples", str(job["samples"]),
                *(["--directions"] if job.get("directions") else [])]
    run.main()
    return {"loaded": loaded}


def _op_verify(job: dict) -> dict:
    from . import entities
    from .sources import VariantSource, master, validate

    module = _module(job["build"])
    source = module.SPEC.source
    pinned = master(source)
    return {"problems": validate(source, entities.source_root(module)),
            "path": pinned.path if pinned else None,
            "sha256": pinned.expected_sha256.upper() if pinned else None,
            "mode": pinned.mode if pinned else None,
            "variants": ([[name, child.scene] for name, child in source.variants]
                         if isinstance(source, VariantSource) else None),
            "scene": None if isinstance(source, VariantSource) or pinned is None else pinned.scene}


def _op_rows(job: dict) -> dict:
    """The `forge.construction.default_parts` rows of the build's saved master, as the
    construction check reads them."""
    import bpy

    from .bl import sources as loader
    from .bl.construction import rows

    module = _module(job["build"])
    spec = getattr(module, "SPEC", None)
    source = spec.source if spec is not None else None
    variant = loader.check_variant(spec) if spec is not None else None
    loader.open_whole(source, Path(job["master"]), variant=variant)
    visible = {ob.name: ob for ob in bpy.context.scene.objects
               if ob.type == "MESH" and not ob.hide_render}
    out = []
    for row in rows(visible):
        out.append({"name": row["name"], "collections": list(row["collections"]),
                    "tag": None if row["tag"] is None else str(row["tag"]),
                    "effect_only": bool(row["effect_only"])})
    return {"rows": out}


def _op_deps(job: dict) -> dict:
    from .library_assets import _deps
    return _deps(job)


BLENDER_OPS = {"inspect": _op_inspect, "prepare": _op_prepare, "merge": _op_merge,
               "render": _op_render, "verify": _op_verify, "rows": _op_rows, "deps": _op_deps}


def blender_main(argv: list[str] | None = None) -> None:
    """Inside Blender: `-- <op> <job.json> <result.json>`."""
    argv = list(sys.argv if argv is None else argv)
    op, job_path, result_path = argv[argv.index("--") + 1:][:3]
    if op not in BLENDER_OPS:
        raise SystemExit(f"unknown convert op {op!r}")
    job = json.loads(Path(job_path).read_text(encoding="utf-8"))
    result = BLENDER_OPS[op](job)
    Path(result_path).write_text(json.dumps(result), encoding="utf-8")


# ---------------------------------------------------------------------------------- parity


def _normalised_json(path: Path, aliases: dict[str, str] | None = None):
    """The JSON at `path` without `IDENTITY_KEYS`, each string equal to an `aliases` key read as
    its value (a block the merge renamed, read by its variant's name)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    aliases = aliases or {}

    def strip(value):
        if isinstance(value, dict):
            return {k: strip(v) for k, v in value.items() if k not in IDENTITY_KEYS}
        if isinstance(value, list):
            return [strip(v) for v in value]
        if isinstance(value, str):
            return aliases.get(value, value)
        return value

    return strip(data)


def _pixels(left: Path, right: Path) -> dict:
    """`{equal, max_diff, pixels, differing}` for two images, decoded; byte equality for a
    format Pillow cannot read."""
    import numpy as np
    from PIL import Image

    try:
        with Image.open(left) as a, Image.open(right) as b:
            if a.mode != b.mode or a.size != b.size:
                return {"equal": False, "max_diff": None, "pixels": a.size[0] * a.size[1],
                        "differing": None,
                        "reason": f"{a.mode} {a.size} against {b.mode} {b.size}"}
            frames_a = getattr(a, "n_frames", 1)
            if frames_a != getattr(b, "n_frames", 1):
                return {"equal": False, "max_diff": None, "pixels": 0, "differing": None,
                        "reason": "frame counts differ"}
            max_diff = 0
            differing = 0
            pixels = 0
            for frame in range(frames_a):
                a.seek(frame)
                b.seek(frame)
                one = np.asarray(a).astype(np.int64)
                two = np.asarray(b).astype(np.int64)
                delta = np.abs(one - two)
                if delta.size:
                    max_diff = max(max_diff, int(delta.max()))
                changed = delta if delta.ndim == 2 else delta.max(axis=-1)
                differing += int(np.count_nonzero(changed))
                pixels += int(changed.size)
            return {"equal": differing == 0, "max_diff": max_diff, "pixels": pixels,
                    "differing": differing}
    except (OSError, ValueError):
        equal = left.read_bytes() == right.read_bytes()
        return {"equal": equal, "max_diff": 0 if equal else None, "pixels": 0,
                "differing": 0 if equal else None, "reason": "compared as bytes"}


def compare_trees(left: Path, right: Path, aliases: dict[str, str] | None = None) -> dict:
    """Exact parity between two render folders: the same files; every image pixel-identical,
    each JSON equal without `IDENTITY_KEYS` (the right side's `aliases` names read as the left's),
    every other file byte-identical. `exact` also needs at least one image, so an empty render
    proves nothing."""
    left, right = Path(left), Path(right)
    names_l = {p.relative_to(left).as_posix() for p in left.rglob("*") if p.is_file()}
    names_r = {p.relative_to(right).as_posix() for p in right.rglob("*") if p.is_file()}
    failures = []
    images = pixels = 0
    max_diff = 0
    for name in sorted(names_l & names_r):
        a, b = left / name, right / name
        suffix = a.suffix.lower()
        if suffix in IMAGE_SUFFIXES:
            row = _pixels(a, b)
            images += 1
            pixels += row["pixels"]
            if row["max_diff"]:
                max_diff = max(max_diff, row["max_diff"])
            if not row["equal"]:
                failures.append({"file": name, **{k: v for k, v in row.items() if k != "equal"}})
        elif suffix == ".json":
            try:
                same = _normalised_json(a) == _normalised_json(b, aliases)
            except ValueError:
                same = a.read_bytes() == b.read_bytes()
            if not same:
                failures.append({"file": name, "reason": "JSON differs beyond the source digest"})
        elif a.read_bytes() != b.read_bytes():
            failures.append({"file": name, "reason": "bytes differ"})
    only_left = sorted(names_l - names_r)
    only_right = sorted(names_r - names_l)
    exact = not failures and not only_left and not only_right and images > 0
    return {"exact": exact, "files": len(names_l | names_r), "images": images, "pixels": pixels,
            "max_diff": max_diff, "failures": failures,
            "first_failure": failures[0]["file"] if failures else None,
            "only_procedural": only_left, "only_converted": only_right}


def engine_identity() -> dict:
    """The engine that rendered: its commit, whether its tree had changes, and a fingerprint of
    `run.py` and every `forge/**/*.py`, which both renders must share."""
    digest = hashlib.sha256()
    files = sorted([ROOT / "run.py", *(ROOT / "forge").rglob("*.py")])
    for path in files:
        if "__pycache__" in path.parts:
            continue
        digest.update(path.relative_to(ROOT).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    commit = None
    changed = None
    try:
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=False, timeout=30)
        commit = head.stdout.strip() or None
        status = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--",
                                 "forge", "run.py"], capture_output=True, text=True,
                                check=False, timeout=60,
                                env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        changed = bool(status.stdout.strip()) if status.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"commit": commit, "uncommitted": changed, "fingerprint": digest.hexdigest()}


# ----------------------------------------------------------------------------- declaration


def _callee(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _bound(tree: ast.Module) -> dict[str, str]:
    """Each top-level name and what binds it: `forge.sources` for an import from there."""
    names: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names[alias.asname or alias.name] = node.module or ""
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names[(alias.asname or alias.name).split(".")[0]] = "import"
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names[node.name] = "def"
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        names[sub.id] = "assign"
    return names


def rewrite_declaration(data: bytes, *, master: str, sha: str,
                        variants: list[str] | None = None) -> bytes:
    """The adapter `data` with its `SPEC = EntitySpec(...)` pinned to the converted `master`
    (`<build>.blend`, bundle-relative) at `sha`: a `BlendSource`, or for `variants` a
    `VariantSource` of one scene each over a `CONVERTED_MASTER` constant, so the adapter holds
    exactly one `expected_sha256` literal for promotion to rewrite. A `source=` keyword is
    replaced; otherwise the keyword goes before the first one. Refuses an adapter it cannot
    rewrite exactly."""
    sha = sha.upper()
    if not re.fullmatch(r"[0-9A-F]{64}", sha):
        raise ConvertError(f"not a sha256: {sha!r}")
    if PIN.search(data):
        raise ConvertError("the adapter already holds an expected_sha256 pin")
    try:
        tree = ast.parse(data)
    except SyntaxError as exc:
        raise ConvertError(f"the adapter does not parse: {exc}") from exc
    newline = b"\r\n" if b"\r\n" in data else b"\n"
    lines = data.splitlines(keepends=True)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))

    def offset(lineno: int, col: int) -> int:
        return starts[lineno - 1] + col

    assigns = [node for node in tree.body
               if (isinstance(node, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == "SPEC" for t in node.targets))
               or (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
                   and node.target.id == "SPEC")]
    if len(assigns) != 1:
        raise ConvertError("the adapter needs exactly one top-level SPEC = EntitySpec(...)")
    assign = assigns[0]
    call = assign.value
    if not isinstance(call, ast.Call) or _callee(call.func) != "EntitySpec":
        raise ConvertError("SPEC is not a literal EntitySpec(...) call in the adapter; "
                           "convert it by hand")
    bound = _bound(tree)
    needed = ["BlendSource"] + (["VariantSource"] if variants else [])
    for name in needed:
        if name in bound and bound[name] != "forge.sources":
            raise ConvertError(f"the adapter binds {name} to something other than forge.sources")
    if variants and MASTER_NAME in bound:
        raise ConvertError(f"the adapter already defines {MASTER_NAME}")
    pin = f'BlendSource(path={master!r}, expected_sha256="{sha}")'
    if variants:
        expr = (f"VariantSource(tuple((name, BlendSource({MASTER_NAME}.path, "
                f"{MASTER_NAME}.expected_sha256, scene=name)) for name in {tuple(variants)!r}))")
    else:
        expr = pin
    edits: list[tuple[int, int, bytes]] = []
    keyword = next((k for k in call.keywords if k.arg == "source"), None)
    if keyword is not None:
        value = keyword.value
        edits.append((offset(value.lineno, value.col_offset),
                      offset(value.end_lineno, value.end_col_offset), expr.encode()))
    else:
        if not call.keywords:
            raise ConvertError("SPEC = EntitySpec(...) takes no keywords; convert it by hand")
        first = call.keywords[0]
        at = offset(first.lineno, first.col_offset)
        line = lines[first.lineno - 1]
        lead = line[:first.col_offset]
        separator = (newline + lead) if not lead.strip() else b" "
        edits.append((at, at, b"source=" + expr.encode() + b"," + separator))
    if variants:
        at = starts[assign.lineno - 1]
        edits.append((at, at, (f"# The master `forge convert-to-blend` wrote; each source variant "
                               f"is one of its scenes.").encode() + newline
                      + f"{MASTER_NAME} = {pin}".encode() + newline + newline))
    missing = [name for name in needed if name not in bound]
    if missing:
        imports = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
        line = f"from forge.sources import {', '.join(missing)}".encode() + newline
        if imports:
            at = starts[imports[-1].end_lineno]
        else:
            first_body = tree.body[0] if tree.body else None
            docstring = (first_body is not None and isinstance(first_body, ast.Expr)
                         and isinstance(first_body.value, ast.Constant)
                         and isinstance(first_body.value.value, str))
            at = starts[first_body.end_lineno] if docstring else 0
        edits.append((at, at, line))
    out = data
    for start, end, text in sorted(edits, key=lambda row: (row[0], row[1]), reverse=True):
        out = out[:start] + text + out[end:]
    try:
        ast.parse(out)
    except SyntaxError as exc:
        raise ConvertError(f"the rewritten adapter does not parse: {exc}") from exc
    pins = PIN.findall(out)
    if len(pins) != 1 or pins[0][1].decode().upper() != sha:
        raise ConvertError("the rewritten adapter does not hold exactly one pin")
    return out


# ------------------------------------------------------------------------------- convert


@dataclass
class _Undo:
    steps: list

    def add(self, name: str, action) -> None:
        self.steps.append((name, action))

    def run(self) -> list[str]:
        errors = []
        for name, action in reversed(self.steps):
            try:
                action()
            except Exception as exc:  # noqa: BLE001 -- every undo step is attempted
                errors.append(f"{name}: {type(exc).__name__}: {exc}")
        return errors


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def _archive_authoring(bundle: Path, undo: _Undo) -> list[str]:
    """Move `<bundle>/authoring/*.py` into `authoring/archive/`; the moved names."""
    folder = bundle / "authoring"
    scripts = sorted(p for p in folder.glob("*.py") if p.is_file()) if folder.is_dir() else []
    if not scripts:
        return []
    target = folder / ARCHIVE
    clashes = [p.name for p in scripts if (target / p.name).exists()]
    if clashes:
        raise ConvertError(f"authoring/{ARCHIVE}/ already holds {clashes}")
    created = not target.exists()
    target.mkdir(exist_ok=True)
    if created:
        undo.add("remove archive folder", lambda: target.rmdir() if target.is_dir()
                 and not any(target.iterdir()) else None)
    moved = []
    for path in scripts:
        destination = target / path.name
        os.replace(path, destination)
        undo.add(f"restore {path.name}", lambda d=destination, p=path: os.replace(d, p))
        moved.append(path.name)
    return moved


def aliases(renamed: dict) -> dict[str, str]:
    """`{merged name: variant name}` from the merge's renames (`_op_merge`), leaving out a merged
    name that two blocks would read differently."""
    out: dict[str, str] = {}
    clashes = set()
    for kinds in renamed.values():
        for names in kinds.values():
            for new, old in names.items():
                if out.get(new, old) != old:
                    clashes.add(new)
                out[new] = old
    return {new: old for new, old in out.items() if new not in clashes}


def convert(build: str, *, dry_run: bool = False, allow_dirty: bool = False,
            samples: int = SAMPLES, directions: bool = False, staging: Path | None = None,
            keep_staging: bool = False, keep_authoring: bool = False,
            repeat_check: bool = False, allow_absolute_textures: bool = False,
            blender=run_blender) -> dict:
    """Convert `build` (module docstring). Returns the report; raises ConvertError when the
    build cannot be converted. A parity mismatch is not an error: it returns
    `status: refused` with the parity report and leaves the bundle as it was."""
    from . import entities, library_assets
    from .inputs import deps_path

    found = entities.find(build)
    content = paths.content_root()
    bundle = found.bundle
    if bundle is None or content is None or not paths.within(bundle, content):
        raise ConvertError(f"{build} is not in a bundle of the content root")
    if found.path.is_dir():
        raise ConvertError(f"{build} is a package; a pinned build needs one adapter file")
    report: dict = {"build": found.id, "bundle": paths.display(bundle), "dry_run": dry_run,
                    "samples": samples}
    toplevel, changed = git_status(content)
    report["git"] = {"repo": toplevel is not None}
    if toplevel is not None:
        hits = dirty(bundle, changed)
        report["git"]["changes"] = hits
        if hits and not allow_dirty:
            raise ConvertError(f"{paths.display(bundle)} has uncommitted changes {hits[:8]}; "
                               "commit them or pass --allow-dirty")
    master = bundle / f"{found.id}.blend"
    if master.exists() or deps_path(master).exists():
        raise ConvertError(f"{paths.display(master)} already exists; convert-to-blend writes a "
                           "new master and never replaces one")
    siblings = [b.id for b in entities.index().values() if b.bundle == bundle]
    staging = Path(staging) if staging else Path(tempfile.mkdtemp(prefix=f"forge-convert-{found.id}-"))
    staging.mkdir(parents=True, exist_ok=True)
    log = staging / "blender.log"
    report["staging"] = str(staging)
    hidden = bundle / f".{found.id}.review-{'0' * 16}-{os.getpid()}.blend"
    keep = keep_staging
    installed = False
    try:
        inspected = blender("inspect", {"build": found.id}, log=log)
        if not inspected.get("has_spec"):
            raise ConvertError(f"{build} declares no SPEC; convert-to-blend converts building "
                               "builds (an ITEM or RESOURCE build is converted by hand)")
        if inspected["kind"] not in ("procedural", "variant"):
            raise ConvertError(f"{build}'s source is {inspected['kind']}, not procedural; "
                               "nothing to convert")
        variants = inspected["variants"] if inspected["kind"] == "variant" else None
        original = found.path.read_bytes()
        rewrite_declaration(original, master=master.name, sha="0" * 64, variants=variants)
        report.update(kind=inspected["kind"], variants=variants, spec_id=inspected["spec_id"],
                      master=paths.display(master))
        engine = engine_identity()
        report["engine"] = engine

        prepared = []
        for index, variant in enumerate(variants or [None]):
            out = staging / "variants" / f"{index:02d}.blend"
            row = blender("prepare", {"build": found.id, "variant": variant, "scene": variant,
                                      "out": str(out)}, log=log)
            prepared.append({"path": str(out), "scene": row["scene"], "objects": row["objects"]})
        merged = blender("merge", {"files": prepared, "target": str(hidden)}, log=log)
        if not hidden.read_bytes()[:4] == ZSTD_MAGIC:
            raise ConvertError("the merged .blend is not Zstd-compressed")
        sha = _sha256(hidden)
        report.update(sha256=sha, size=hidden.stat().st_size, renamed=merged["renamed"],
                      absolute_images=merged["absolute"], scenes=merged["scenes"])
        if merged["absolute"] and not allow_absolute_textures:
            raise ConvertError(f"images {merged['absolute']} have no path relative to the bundle "
                               "(another drive); a master with absolute texture paths loads on "
                               "this machine only. Move the textures into the content root, or "
                               "pass --allow-absolute-textures")

        spec_id = inspected["spec_id"]
        base = {"build": found.id, "samples": samples, "directions": directions}
        procedural = blender("render", {**base, "out": str(staging / "procedural")}, log=log)
        source = {"path": hidden.name, "sha256": sha, "variants": variants}
        converted = blender("render", {**base, "out": str(staging / "converted"),
                                       "source": source}, log=log)
        if not procedural["loaded"] or any(row["kind"] != "ProceduralSource"
                                           for row in procedural["loaded"]):
            raise ConvertError(f"the procedural render loaded {procedural['loaded']}")
        if not converted["loaded"] or any(row["kind"] != "BlendSource" or row["path"] != hidden.name
                                          for row in converted["loaded"]):
            raise ConvertError("the converted render did not load only the converted file: "
                               f"{converted['loaded']}")
        if engine_identity()["fingerprint"] != engine["fingerprint"]:
            raise ConvertError("the engine changed between the two renders; run again")
        parity = compare_trees(staging / "procedural" / spec_id, staging / "converted" / spec_id,
                               aliases(merged["renamed"]))
        report["parity"] = parity
        if not parity["exact"]:
            keep = True
            report["status"] = "refused"
            report["reason"] = ("no exact pixel parity: "
                                + (f"{len(parity['failures'])} file(s) differ, first "
                                   f"{parity['first_failure']}, max diff {parity['max_diff']}"
                                   if parity["failures"] else
                                   "the renders wrote different files or no image"))
            if repeat_check:
                # A second procedural render tells engine noise from conversion drift; it never
                # relaxes the exact-parity rule.
                blender("render", {**base, "out": str(staging / "procedural-repeat")}, log=log)
                repeat = compare_trees(staging / "procedural" / spec_id,
                                       staging / "procedural-repeat" / spec_id)
                report["procedural_repeat"] = {k: repeat[k] for k in
                                               ("exact", "images", "max_diff", "first_failure")}
                report["procedural_repeat"]["files_differing"] = len(repeat["failures"])
                if not repeat["exact"]:
                    report["reason"] += (f"; the procedural render does not repeat itself (max "
                                         f"diff {repeat['max_diff']} in "
                                         f"{len(repeat['failures'])} file(s)), so this engine "
                                         "cannot show exact parity for this build")
            return report
        archive = not keep_authoring and siblings == [found.id]
        report["authoring"] = ("archive" if archive else
                               "kept" + (" (--keep-authoring)" if keep_authoring else
                                         f" (bundle also holds {sorted(set(siblings) - {found.id})})"))
        if dry_run:
            report["status"] = "parity"
            return report

        undo = _Undo([])
        try:
            # The renders took minutes: a master or deps record written since the first check
            # is someone's, and os.replace would overwrite it.
            if master.exists() or deps_path(master).exists():
                raise ConvertError(f"{paths.display(master)} appeared during the conversion; "
                                   "convert-to-blend never replaces a master")
            os.replace(hidden, master)
            undo.add("remove master", lambda: master.unlink(missing_ok=True))
            if _sha256(master) != sha:
                raise ConvertError("the installed master's bytes differ from the rendered file")
            new = rewrite_declaration(original, master=master.name, sha=sha, variants=variants)
            temporary = found.path.with_suffix(".py.convert-tmp")
            temporary.write_bytes(new)
            os.replace(temporary, found.path)
            undo.add("restore adapter", lambda: found.path.write_bytes(original))
            record = deps_path(master)
            undo.add("remove deps record", lambda: record.unlink(missing_ok=True))
            deps = library_assets.write_blend_deps(
                [master], inspected=blender("deps", {"blends": [str(master.resolve())]}, log=log))
            report["deps"] = deps[0]
            verified = blender("verify", {"build": found.id}, log=log)
            expected_variants = [[name, name] for name in variants] if variants else None
            if (verified["problems"] or verified["path"] != master.name
                    or verified["sha256"] != sha or verified["variants"] != expected_variants
                    or verified["mode"] != "open-scene"):
                raise ConvertError(f"the rewritten adapter does not load the pin: {verified}")
            report["archived"] = _archive_authoring(bundle, undo) if archive else []
            installed = True
        except BaseException as exc:
            errors = undo.run()
            if errors:
                raise ConvertError(f"install failed ({exc}) and could not be undone: {errors}") from exc
            raise
        report["status"] = "converted"
        return report
    except ConvertError as exc:
        raise ConvertError(f"{exc}\n(staging folder and Blender log kept: {staging})") from exc
    finally:
        if not installed:
            hidden.unlink(missing_ok=True)
        hidden.with_name(hidden.name + "1").unlink(missing_ok=True)  # a version backup, if any
        if not keep and report.get("status") in ("parity", "converted"):
            shutil.rmtree(staging, ignore_errors=True)
            report["staging"] = None


# ----------------------------------------------------------------------------------- CLI


def convert_arguments(parser: argparse.ArgumentParser) -> None:
    """The `forge convert-to-blend` arguments, on an argparse parser."""
    parser.add_argument("build", help="a building build whose source is procedural")
    parser.add_argument("--dry-run", action="store_true",
                        help="build and render both sources and report parity; change nothing")
    parser.add_argument("--allow-dirty", action="store_true",
                        help="convert a bundle that has uncommitted changes")
    parser.add_argument("--samples", type=int, default=SAMPLES,
                        help=f"render samples for both renders (default {SAMPLES}, as forge run)")
    parser.add_argument("--directions", action="store_true",
                        help="permit an authorized multi-facing body, as forge run --directions")
    parser.add_argument("--staging", help="the folder both renders go in; default a new "
                                          "temporary folder, removed after a parity pass")
    parser.add_argument("--keep-staging", action="store_true",
                        help="keep the staging folder after a parity pass")
    parser.add_argument("--keep-authoring", action="store_true",
                        help="leave authoring/*.py in place")
    parser.add_argument("--repeat-check", action="store_true",
                        help="on a parity refusal, render the procedural source again to report "
                             "whether the engine repeats itself exactly (never relaxes parity)")
    parser.add_argument("--allow-absolute-textures", action="store_true",
                        help="install a master whose images on another drive keep absolute "
                             "paths (refused by default)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")


def _text(report: dict) -> str:
    lines = [f"{report['build']}: {report.get('status', 'failed')}"]
    if report.get("reason"):
        lines.append(f"  {report['reason']}")
    parity = report.get("parity")
    if parity:
        lines.append(f"  parity: {'exact' if parity['exact'] else 'NO'}; {parity['images']} "
                     f"image(s), {parity['pixels']} pixels, max diff {parity['max_diff']}")
        for row in parity["failures"][:10]:
            lines.append(f"    {row['file']}: {row.get('reason') or ''} "
                         f"differing {row.get('differing')} max {row.get('max_diff')}")
    for key in ("master", "sha256", "authoring", "staging"):
        if report.get(key):
            lines.append(f"  {key}: {report[key]}")
    repeat = report.get("procedural_repeat")
    if repeat:
        lines.append(f"  procedural repeat: {'exact' if repeat['exact'] else 'NOT exact'}; "
                     f"max diff {repeat['max_diff']} in {repeat['files_differing']} file(s)")
    if report.get("renamed"):
        lines.append(f"  blocks renamed on merge (scene: kind: merged -> variant): "
                     f"{report['renamed']}")
    if report.get("absolute_images"):
        lines.append(f"  images kept absolute: {report['absolute_images']}")
    return "\n".join(lines)


def cmd_convert_to_blend(args: argparse.Namespace) -> int:
    """`forge convert-to-blend <build>`: 0 converted or (dry run) parity, 1 refused."""
    try:
        report = convert(args.build, dry_run=args.dry_run, allow_dirty=args.allow_dirty,
                         samples=args.samples, directions=args.directions,
                         staging=Path(args.staging) if args.staging else None,
                         keep_staging=args.keep_staging, keep_authoring=args.keep_authoring,
                         repeat_check=args.repeat_check,
                         allow_absolute_textures=args.allow_absolute_textures)
    except ConvertError as exc:
        report = {"build": args.build, "status": "failed", "reason": str(exc)}
    print(json.dumps(report, indent=2) if args.json else _text(report))
    return 0 if report.get("status") in ("converted", "parity") else 1

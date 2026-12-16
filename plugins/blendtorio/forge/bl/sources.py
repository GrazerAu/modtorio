"""Load declarative Forge sources into a disposable Blender scene."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import bpy

from ..sources import BlendSource, ProceduralSource, Source, VariantSource, select
from ..contract import source_render_metadata_problems
from ..lights import PASS_MEMBERSHIP, pass_names


def _append(source: BlendSource, path: Path) -> None:
    with bpy.data.libraries.load(str(path), link=False) as (available, loaded):
        missing = sorted(set(source.collections) - set(available.collections))
        if missing:
            raise ValueError(f"{source.path} is missing collections {missing}")
        loaded.collections = list(source.collections)
    for collection in loaded.collections:
        if collection is not None and collection.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(collection)


def load(source: Source, root: Path, *, variant: str | None = None) -> BlendSource | ProceduralSource:
    """Resolve and load one source. The caller owns scene cleanup and yaw."""
    selected = select(source, variant)
    if isinstance(selected, ProceduralSource):
        return selected
    if not isinstance(selected, BlendSource):
        raise TypeError("nested VariantSource must resolve to a concrete source")
    path = (root / selected.path).resolve()
    if selected.mode == "open-scene":
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
        if selected.scene:
            scene = bpy.data.scenes.get(selected.scene)
            if scene is None:
                raise ValueError(f"{selected.path} is missing scene {selected.scene!r}")
            bpy.context.window.scene = scene
        elif len(bpy.data.scenes) > 1:
            # Without a declaration the file's saved active scene would render.
            names = sorted(scene.name for scene in bpy.data.scenes.values())
            raise ValueError(f"{selected.path} holds scenes {names}; declare scene= on its "
                             "open-scene BlendSource to name the one that renders")
    elif selected.mode == "append-collection":
        _append(selected, path)
    else:
        raise ValueError(f"unknown blend load mode {selected.mode!r}")
    return selected


def check_variant(spec) -> str | None:
    """The variant a scene check loads: the first view's, since a variant source loads one scene
    at a time; None for a source without variants."""
    if not isinstance(spec.source, VariantSource):
        return None
    from ..views import resolve
    return resolve(spec.views, spec.directions)[0].source_variant


def open_whole(source: Source | None, path: Path, *, variant: str | None = None) -> None:
    """Open the whole .blend at `path` for a scene check: in the scene an open-scene `source`
    renders, as `load` selects it (a variant source's `variant`); any other source, or none,
    opens the file as saved."""
    if isinstance(source, VariantSource):
        source = select(source, variant)
    if isinstance(source, BlendSource) and source.mode == "open-scene":
        load(replace(source, path=str(Path(path).resolve())), Path(path).parent)
    else:
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)


def apply_render_metadata(spec) -> None:
    """Register exact render visibility/pass names after disposable source loading.

    Resolve and validate every target before changing anything. This deliberately
    permits only light visibility and the renderer's existing pass ID property.
    """
    problems = source_render_metadata_problems(spec)
    if problems:
        raise ValueError("invalid source render metadata: " + "; ".join(problems))
    objects = bpy.context.scene.objects
    excluded = []
    registered = []
    for name in spec.source_light_exclusions:
        ob = objects.get(name)
        if ob is None or ob.type != "LIGHT":
            raise ValueError(f"source light exclusion must resolve to an exact scene LIGHT: {name!r}")
        # A keyed/driver visibility would undo the exclusion during frame_set.
        if ob.animation_data is not None:
            raise ValueError(f"source light exclusion cannot alter animated light visibility: {name!r}")
        excluded.append(ob)
    for name, passes in spec.source_pass_membership:
        ob = objects.get(name)
        if ob is None or ob.type not in {"MESH", "CURVE", "SURFACE"}:
            raise ValueError(f"source pass member must resolve to exact scene geometry: {name!r}")
        existing = pass_names(ob.get(PASS_MEMBERSHIP))
        if existing and existing != frozenset(passes):
            raise ValueError(f"source pass declaration conflicts with authored metadata: {name!r}")
        registered.append((ob, passes))
    for ob in excluded:
        ob.hide_render = True
    for ob, passes in registered:
        ob[PASS_MEMBERSHIP] = ",".join(passes)


def clean_scene() -> None:
    """Empty the scene. Headless Blender starts with a cube, light and camera."""
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for block in (bpy.data.meshes, bpy.data.cameras, bpy.data.lights):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


def prepare(module, spec, root: Path, *, variant: str | None = None):
    """Load the build's source into an emptied scene, as the render does; a variant source with
    no `variant` given loads the scene check's (`check_variant`)."""
    clean_scene()
    selected = load(spec.source, root, variant=variant if variant is not None else check_variant(spec))
    if isinstance(selected, ProceduralSource):
        builder = getattr(module, selected.builder, None)
        if builder is None:
            raise AttributeError(
                f"procedural source names missing builder {selected.builder!r}"
            )
        builder(spec)
        return
    if selected.preservation == "extend":
        hook = getattr(module, "extend_source", None)
        if hook is None:
            raise AttributeError("extend source requires extend_source(spec) in the build adapter")
        hook(spec)
    apply_render_metadata(spec)


def linked_libraries() -> list:
    """Actual linked IDs, excluding append-only library weak references."""
    actual = {block.library for block in bpy.data.user_map() if block.library is not None}
    return [library for library in bpy.data.libraries if library in actual]


FILE_SOURCES = {"FILE", "SEQUENCE", "TILED"}


def image_dependencies() -> dict:
    """What the open file reads from outside itself, read only: `images`, each unpacked
    file-backed image's absolute path; `relative`, whether the file stores that path relative
    (`//`); `packed`, the names of packed images; `libraries`, each linked library's absolute
    path (`linked_libraries`). Nothing in the file changes, so this is safe on a pinned master."""
    images: list[str] = []
    relative: dict[str, bool] = {}
    packed: list[str] = []
    for image in bpy.data.images:
        if image.packed_file is not None:
            packed.append(image.name)
            continue
        if image.source not in FILE_SOURCES or not image.filepath:
            continue
        path = str(Path(bpy.path.abspath(image.filepath)).resolve())
        if path not in relative:
            images.append(path)
        relative[path] = relative.get(path, True) and image.filepath.startswith("//")
    libraries = [str(Path(bpy.path.abspath(library.filepath)).resolve())
                 for library in linked_libraries()]
    return {"images": images, "relative": relative, "packed": sorted(packed),
            "libraries": libraries}


def dependency_problems() -> list[str]:
    """Missing file-backed images and linked libraries in the loaded scene."""
    problems: list[str] = []
    for image in bpy.data.images:
        if image.source != "FILE" or image.packed_file or not image.filepath:
            continue
        path = Path(bpy.path.abspath(image.filepath))
        if not path.is_file():
            problems.append(f"missing image {image.name!r}: {path}")
    for library in linked_libraries():
        path = Path(bpy.path.abspath(library.filepath))
        if not path.is_file():
            problems.append(f"missing linked library: {path}")
    return problems

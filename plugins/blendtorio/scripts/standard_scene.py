"""Write a build's source in the standard scene to a disposable .blend for authoring.

    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --build calib_tank
        [--source <candidate.blend>] [--out <file.blend>] [--samples N]
    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --empty --build clay-kiln
        --tiles 3 3 [--height 1.5] --out <bundle>/clay-kiln.blend
    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --empty --class item --build jar
        --out <bundle>/jar.blend
    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --empty --class resource
        --build iron-deposit --out <bundle>/iron-deposit.blend

Internal; run it through `forge scene standard`, and `--empty` through `forge new --class
<building|item|resource|belt|flora|robot>`, which writes a new build's first master: the class's
rig and starter collections and no model (`TEMPLATES`):

- building: the standard rig for the footprint, viewed through Khronos PBR Neutral at +0.22 EV,
  the D9: B building body's view (`forge.scene.KHRONOS_*`), with Forge's sun, fill and world;
- item: the item camera and the D9: B studio (`rig.item_studio`) on a 1 m box, viewed through
  the item look (`forge.scene.ITEM_*`);
- resource: the standard rig on a 2 x 2 tile cell, a `Clusters` collection for the hero pieces
  and `Grid` with 64 `Cell_s<st>v<vr>` collections, each with a `cell_origin.s<st>v<vr>` empty
  (`forge.resource`), the camera on cell s0v0;
- belt, flora, robot: the standard rig for the footprint on the scene standard's view, the
  profile those classes stay calibrated on.

`--item` is the older spelling of `--class item`. Otherwise it loads the build's source, or a saved candidate
inside its bundle, the way the render stages load the first view, applies the standard rig
(`forge.bl.rig.apply`: camera, sun, fill, world, ground and render settings, all `FORGE_*`
objects) and saves the result. Open that file to author against the camera and light the sprite
renders with, then save the work as a candidate in the bundle for `forge review`.

The output never replaces a declared source or the candidate it was made from. The default is
`<store>/work/<id>/standard-scene.blend`, which each run replaces. Every file it writes is saved
Zstd compressed (`compress=True`).
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import os
from pathlib import Path
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import bpy  # noqa: E402

import run  # noqa: E402
from forge import entities, paths  # noqa: E402
from forge.bl import rig  # noqa: E402
from forge.sources import (  # noqa: E402
    ProceduralSource, master as source_master, paths as source_paths, sha256, with_master)
from forge.views import resolve as resolve_views  # noqa: E402


CLASS = "forge_class"
"""The scene property a template records its class in."""

TEMPLATES: dict[str, tuple[str, ...]] = {
    "building": ("Body", "Moving", "Props", "Glow"),
    "item": ("Item",),
    "resource": (),
    "belt": ("Body", "Moving"),
    "flora": ("Body", "Props"),
    "robot": ("Body", "Moving", "Glow"),
}
"""Each `forge new --class` template's starter collections, which `forge.construction`'s default
parts read: Body and Moving solid, Props and Glow assembly. A resource's are its layout."""


def _collection(name: str, parent=None):
    collection = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(collection)
    return collection


def _starters(kind: str) -> None:
    for name in TEMPLATES[kind]:
        _collection(name)
    bpy.context.scene[CLASS] = kind


def _save(out: Path, build: str, what: str) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out), compress=True)
    print(f"[scene] {build}: empty {what} written to {out}")
    return 0


def _empty_item(a: argparse.Namespace, out: Path) -> int:
    """A new item master (`forge new --class item`): the item camera and the D9: B studio
    (`rig.item_studio`) framed on a 1 m box at the origin, the item look's view, an `Item`
    collection and no model. The render frames and lights every pose on its own subject."""
    from forge import cameras, item as itemmod, scene as standard

    bpy.ops.wm.read_factory_settings(use_empty=True)
    camera = cameras.ITEM.camera
    look = standard.item_look()
    corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (0.0, 1.0)]
    rig.item_studio((0.0, 0.0, 0.5), 1.0, 0.0, look["studio"], light=camera.sun)
    rig.render_settings(None, samples=a.samples, res=(itemmod.RESOLUTION, itemmod.RESOLUTION))
    view = look["view"]
    rig.set_view(bpy.context.scene, view["view_transform"], view["look"], view["exposure"],
                 view["gamma"])
    rig.item_camera(corners, 0.0, camera.tilt_deg, itemmod.MARGIN)
    _starters("item")
    return _save(out, a.build, "item scene")


def _empty_resource(a: argparse.Namespace, out: Path) -> int:
    """A new resource master (`forge new --class resource`): the standard rig on a 2 x 2 tile
    cell, `Clusters`, and `Grid` with the 64 cells and their origin empties at
    `forge.resource.cell_origin`; the camera on cell s0v0 at the cell render's frame."""
    import mathutils

    from forge import resource, scene as standard

    spec = resource.ResourceSpec(id=a.build)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig.apply(resource.entity_spec(spec), samples=a.samples)
    _collection(resource.CLUSTERS)
    grid = _collection(resource.GRID)
    for st, vr in resource.cells():
        cell = _collection(resource.cell_name(st, vr), grid)
        origin = bpy.data.objects.new(resource.origin_name(st, vr), None)
        origin.empty_display_type = "CUBE"
        origin.empty_display_size = resource.CELL_TILES / 2.0
        origin.location = resource.cell_origin(st, vr)
        cell.objects.link(origin)
    view, _ = resource.view_vectors()
    camera = bpy.data.objects[rig.CAM]
    camera.data.ortho_scale = resource.CELL_TILES
    camera.data.shift_x = camera.data.shift_y = 0.0
    centre = mathutils.Vector(resource.cell_origin(0, 0))
    camera.location = centre - mathutils.Vector(view) * standard.CAMERA_DISTANCE
    for ob in rig.fills():
        ob.location += centre
    ground = bpy.data.objects.get(rig.GROUND)
    if ground is not None:
        ground.location += centre
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = resource.MASTER_CELL_PX
    scene[CLASS] = "resource"
    return _save(out, a.build, "resource scene")


def _empty(a: argparse.Namespace) -> int:
    from forge import scene as standard
    from forge.contract import EntitySpec

    kind = "item" if a.item else a.render_class
    if not a.out:
        raise SystemExit("[scene] --empty needs --out")
    out = Path(a.out).resolve()
    if out.exists():
        raise SystemExit(f"[scene] refusing to replace {out}")
    if kind == "item":
        return _empty_item(a, out)
    if kind == "resource":
        return _empty_resource(a, out)
    if not a.tiles:
        raise SystemExit(f"[scene] --empty --class {kind} needs --tiles W D")
    spec = EntitySpec(id=a.build, tiles=tuple(a.tiles), model_height=a.height)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig.apply(spec, samples=a.samples)
    if kind == "building":
        # D9: B: the building body renders through Khronos under `khronos_ao`; author against it.
        rig.set_view(bpy.context.scene, standard.KHRONOS_VIEW_TRANSFORM, standard.KHRONOS_LOOK,
                     standard.KHRONOS_EXPOSURE)
    _starters(kind)
    return _save(out, a.build, f"{kind} standard scene")


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="standard_scene")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a saved candidate .blend inside the build's bundle")
    ap.add_argument("--out", help="the .blend to write")
    ap.add_argument("--samples", type=int, default=128)
    ap.add_argument("--empty", action="store_true", help="no source: the rig alone, for a new master")
    ap.add_argument("--tiles", type=int, nargs=2, metavar=("W", "D"))
    ap.add_argument("--height", type=float, default=1.0)
    ap.add_argument("--item", action="store_true", help="with --empty: --class item")
    ap.add_argument("--class", dest="render_class", choices=tuple(TEMPLATES), default="building",
                    help="with --empty: the template's class")
    a = ap.parse_args(tail)
    if a.empty:
        return _empty(a)

    mod = run.load_build(a.build)
    spec = mod.SPEC
    root = entities.source_root(mod).resolve()
    protected = {p.resolve() for p in source_paths(spec.source, root)}
    if a.source:
        if source_master(spec.source) is None:
            raise SystemExit("[scene] --source needs a build with one saved .blend source")
        candidate = Path(a.source).resolve()
        if candidate.suffix.lower() != ".blend" or not candidate.is_file():
            raise SystemExit(f"[scene] not a saved .blend: {candidate}")
        try:
            relative = candidate.relative_to(root).as_posix()
        except ValueError:
            raise SystemExit(f"[scene] the candidate must be inside the bundle {root}")
        spec = replace(spec, source=with_master(spec.source, relative, sha256(candidate)))
        protected.add(candidate)
    out = Path(a.out).resolve() if a.out else paths.work_dir(spec.id) / "standard-scene.blend"
    if out in protected:
        raise SystemExit(f"[scene] refusing to save over a source: {out}")

    # As run.py's save path: a procedural build without authored views builds once; any other
    # build loads its first view's source.
    run.clean_scene()
    if spec.views is None and isinstance(spec.source, ProceduralSource):
        run._prepare(mod, spec)
    else:
        run._prepare(mod, spec, resolve_views(spec.views, spec.directions)[0])
    rig.apply(spec, samples=a.samples)
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out), copy=True, compress=True)
    print(f"[scene] {spec.id}: standard scene written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

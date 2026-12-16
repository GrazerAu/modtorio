"""Render the resource class (`forge.resource`) in Blender: the layout check and Clusters proof
(`resource-geometry`) and the 64 isolated cells (`resource`).

The source holds a `Clusters` collection of hero pieces and a `Grid` collection of 64
`Cell_s<st>v<vr>` collections, each with a `cell_origin.s<st>v<vr>` empty on the ground at the
cell's centre (`forge new --class resource` writes that layout). Rows `st` are richness stages and
columns `vr` variations, as `forge.resource` lays out the sheet.

Each cell renders alone: every other cell and Clusters are hidden from render (`hide_render`),
which on a 64-cell ore build of about 940 objects rendered about four times faster than leaving
them in the scene (skills/forge/references/class-ore-patches.md). The standard rig (`rig.apply` on the
2 x 2 tile `forge.resource.entity_spec`) lights the scene once; the camera, the fill and the
shadow-catcher ground then move to each cell's origin, the camera `CELL_TILES` wide at
`MASTER_CELL_PX`. `scripts/pack_resource.py` packs the cells in system Python.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import time

import bpy
import mathutils
import numpy as np

from .. import resource
from ..sources import BlendSource, ProceduralSource
from . import gpu_queue, rig
from . import sources as source_loader

RENDERS = ("MESH", "CURVE", "SURFACE", "META", "FONT", "POINTCLOUD", "VOLUME", "CURVES")
OVERRUN = 1e-3
"""Tiles a cell's geometry may pass its frame edge by before the frame clips it."""
TIGHT_PX = resource.EDGE
"""Pixels of a master cell's edge the geometry should leave clear; nearer is reported."""


def _clean() -> None:
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for collection in list(bpy.data.collections):
        bpy.data.collections.remove(collection)


def prepare(module, spec: resource.ResourceSpec, root: Path) -> None:
    """Load the source in a clean scene, or run the build's `build_resource(spec)`."""
    _clean()
    selected = source_loader.load(spec.source, root)
    if isinstance(selected, ProceduralSource):
        builder = getattr(module, selected.builder, None)
        if builder is None:
            raise AttributeError(f"procedural source names missing builder {selected.builder!r}")
        builder(spec)


# ----------------------------------------------------------------------------------- layout

def _parents() -> dict:
    """Each collection under the scene, by name, mapped to its parent collection's name."""
    out, todo = {}, [bpy.context.scene.collection]
    while todo:
        parent = todo.pop()
        for child in parent.children:
            out[child.name] = parent.name
            todo.append(child)
    return out


def _owner(ob, parents: dict, owners: dict):
    """The cell key `(st, vr)`, `resource.CLUSTERS`, or None, that object `ob` belongs to."""
    for collection in ob.users_collection:
        name = collection.name
        while name is not None:
            if name in owners:
                return owners[name]
            name = parents.get(name)
    return None


def _renders(ob, layer) -> bool:
    return (ob.name in layer.objects and not ob.hide_render
            and not (ob.users_collection and all(c.hide_render for c in ob.users_collection)))


def _instancer(ob) -> bool:
    return ob.type == "EMPTY" and ob.instance_type == "COLLECTION" and ob.instance_collection


def _origin(collection):
    found = [ob for ob in collection.objects
             if ob.type == "EMPTY" and ob.name.startswith(resource.ORIGIN)]
    return found[0].matrix_world.translation.copy() if len(found) == 1 else None, len(found)


def layout() -> dict:
    """The source's Clusters pieces, cells and their origins, and what is wrong with them:
    `problems` stop a stage; `notes` are reported."""
    problems, notes = [], []
    clusters = bpy.data.collections.get(resource.CLUSTERS)
    grid = bpy.data.collections.get(resource.GRID)
    pieces = []
    if clusters is None:
        problems.append(f"no {resource.CLUSTERS!r} collection holds the hero pieces")
    else:
        pieces = [(c.name, c) for c in clusters.children] or [
            (ob.name, ob) for ob in clusters.objects if ob.type in RENDERS or _instancer(ob)]
    if grid is None:
        problems.append(f"no {resource.GRID!r} collection holds the {len(resource.cells())} cells")
    cells, missing, no_origin = {}, [], []
    for st, vr in resource.cells():
        collection = bpy.data.collections.get(resource.cell_name(st, vr))
        if collection is None:
            missing.append(resource.cell_name(st, vr))
            continue
        origin, count = _origin(collection)
        if origin is None:
            no_origin.append(f"{collection.name} ({count} origins)")
        cells[(st, vr)] = (collection, origin)
    if missing:
        problems.append(f"missing cell collections {missing}")
    if no_origin:
        problems.append(f"each cell needs exactly one {resource.ORIGIN}.s<st>v<vr> empty: "
                        f"{no_origin}")
    if grid is not None:
        stray = [c.name for c, _ in cells.values() if c.name not in {k.name for k in grid.children}]
        if stray:
            notes.append(f"cells outside {resource.GRID}: {stray}")
    return {"clusters": clusters, "pieces": pieces, "grid": grid, "cells": cells,
            "problems": problems, "notes": notes}


def _points(objects_of) -> dict:
    """World points of the evaluated geometry each owner renders, `{owner: (N, 3) array}`.
    `objects_of(instance)` names an instance's owner, or None to skip it."""
    dg = bpy.context.evaluated_depsgraph_get()
    out: dict = {}
    for inst in dg.object_instances:
        ob = inst.object
        if ob.type not in RENDERS or ob.name.startswith(rig.PREFIX):
            continue
        owner = objects_of(inst)
        if owner is None:
            continue
        matrix = np.array(inst.matrix_world, np.float64)
        if ob.type == "MESH" and len(ob.data.vertices):
            co = np.empty(len(ob.data.vertices) * 3, np.float64)
            ob.data.vertices.foreach_get("co", co)
            local = co.reshape(-1, 3)
        else:
            local = np.array([tuple(c) for c in ob.bound_box], np.float64)
        world = local @ matrix[:3, :3].T + matrix[:3, 3]
        out.setdefault(owner, []).append(world)
    return {k: np.concatenate(v) for k, v in out.items()}


def _screen(points, centre):
    """Screen offsets in tiles, `(u, v)` right and up, of `points` from ground point `centre`."""
    _, up = resource.view_vectors()
    d = points - np.asarray(tuple(centre), np.float64)
    return d[:, 0], d @ np.asarray(up)


def measure(found: dict) -> dict:
    """Which cells are populated, renderable objects that belong to no cell or piece, and each
    populated cell's extent in its frame."""
    layer = bpy.context.view_layer
    parents = _parents()
    owners = {c.name: key for key, (c, _) in found["cells"].items()}
    if found["clusters"] is not None:
        owners[found["clusters"].name] = resource.CLUSTERS
    stray = []
    for ob in bpy.context.scene.objects:
        if ob.name.startswith(rig.PREFIX) or not (ob.type in RENDERS or _instancer(ob)):
            continue
        if _renders(ob, layer) and _owner(ob, parents, owners) is None:
            stray.append(ob.name)

    def owner_of(inst):
        source = inst.parent if inst.is_instance and inst.parent is not None else inst.object
        original = bpy.data.objects.get(source.name)
        if original is None or not _renders(original, layer):
            return None
        return _owner(original, parents, owners)

    points = _points(owner_of)
    half = resource.CELL_TILES / 2.0
    edge = TIGHT_PX / resource.MASTER_CELL_PX * resource.CELL_TILES
    extents, overrun, tight = {}, [], []
    for key, (collection, origin) in found["cells"].items():
        if key not in points or origin is None:
            continue
        u, v = _screen(points[key], origin)
        reach = float(max(np.abs(u).max(), np.abs(v).max()))
        extents[key] = {"u": [round(float(u.min()), 4), round(float(u.max()), 4)],
                        "v": [round(float(v.min()), 4), round(float(v.max()), 4)]}
        if reach > half + OVERRUN:
            overrun.append(f"{collection.name} reaches {reach:.3f} tiles from its origin, "
                           f"past the frame's {half:g}")
        elif reach > half - edge:
            tight.append(collection.name)
    populated = sorted(k for k in found["cells"] if k in points)
    return {"stray": sorted(stray), "populated": populated, "extents": extents,
            "overrun": overrun, "tight": tight, "points": points}


def check(found: dict, measured: dict, *, require_cells, require_pieces: bool) -> list[str]:
    problems = list(found["problems"])
    if measured["stray"]:
        problems.append(f"objects outside every cell and {resource.CLUSTERS} would render in "
                        f"every cell: {measured['stray'][:20]}")
    problems += measured["overrun"]
    if require_pieces and not found["pieces"]:
        problems.append(f"{resource.CLUSTERS} holds no hero pieces to prove")
    empty = [resource.cell_name(*k) for k in require_cells if k not in measured["populated"]]
    if empty:
        problems.append(f"empty cells {empty}")
    return problems


# ----------------------------------------------------------------------------------- render

@contextmanager
def _isolated(shown, found: dict):
    """Only `shown` (a collection or an object) renders of the cells and Clusters pieces."""
    switches = [c for c, _ in found["cells"].values()]
    switches += [p for _, p in found["pieces"]]
    if found["clusters"] is not None:
        switches.append(found["clusters"])
    kept = [(item, item.hide_render) for item in switches]
    try:
        for item in switches:
            item.hide_render = item is not shown
        if found["clusters"] is not None and any(shown is p for _, p in found["pieces"]):
            found["clusters"].hide_render = False
        yield
    finally:
        for item, hidden in kept:
            item.hide_render = hidden


def _rig(spec: resource.ResourceSpec, samples: int) -> dict:
    """The standard rig for the 2 x 2 tile cell, once. Returns where the movable parts rest."""
    espec = resource.entity_spec(spec)
    rig.apply(espec, samples=samples)
    rest = {"fills": [(ob, ob.location.copy()) for ob in rig.fills()]}
    ground = bpy.data.objects.get(rig.GROUND)
    rest["ground"] = (ground, ground.location.copy()) if ground is not None else None
    return rest


def _aim(rest: dict, centre, width: float, px: int) -> None:
    """Camera, fills and ground on ground point `centre`, `width` tiles across at `px`."""
    view, _ = resource.view_vectors()
    scene = bpy.context.scene
    camera = bpy.data.objects[rig.CAM]
    camera.data.ortho_scale = width
    camera.data.shift_x = camera.data.shift_y = 0.0
    from .. import scene as standard

    camera.location = mathutils.Vector(centre) - mathutils.Vector(view) * standard.CAMERA_DISTANCE
    offset = mathutils.Vector((centre[0], centre[1], 0.0))
    for ob, at in rest["fills"]:
        ob.location = at + offset
    if rest["ground"] is not None:
        ob, at = rest["ground"]
        ob.location = at + offset
    scene.render.resolution_x = scene.render.resolution_y = px
    scene.render.resolution_percentage = 100


def _render(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    bpy.context.scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def _source_record(spec: resource.ResourceSpec) -> dict:
    if isinstance(spec.source, BlendSource):
        return {"kind": "blend", "path": spec.source.path,
                "sha256": spec.source.expected_sha256.upper()}
    return {"kind": "procedural", "builder": spec.source.builder}


def _record(spec, samples: int, rest_view: dict) -> dict:
    scene = bpy.context.scene
    vs = scene.view_settings
    return {"id": spec.id, "blender": bpy.app.version_string, "samples": samples,
            "source": _source_record(spec), "tilt_deg": resource.TILT_DEG,
            "device": scene.cycles.device,
            "view": {"view_transform": vs.view_transform, "look": vs.look,
                     "exposure": vs.exposure, "gamma": vs.gamma},
            "sun": rig.observed_sun(), **rest_view}


def geometry_set(module, spec: resource.ResourceSpec, root: Path, out, *,
                 samples: int = 64) -> Path:
    """Check the layout and every populated cell's frame, then render each Clusters piece alone
    at `PROOF_PX` into `<out>/<id>/resource/proof/` with `proof.json`. Raises SystemExit on a
    problem, before any render. Returns the proof folder."""
    prepare(module, spec, root)
    found = layout()
    measured = measure(found)
    problems = check(found, measured, require_cells=(), require_pieces=True)
    for note in found["notes"]:
        print(f"[resource] {spec.id}: {note}")
    count = len(found["pieces"])
    if count and not 6 <= count <= 12:
        print(f"[resource] {spec.id}: {count} Clusters pieces; the proof wants 6 to 12")
    print(f"[resource] {spec.id}: {len(measured['populated'])} of {len(resource.cells())} cells "
          f"populated; {count} Clusters pieces")
    if measured["tight"]:
        print(f"[resource] {spec.id}: within {TIGHT_PX} px of the frame edge, which packing "
              f"slides or shrinks: {measured['tight']}")
    if problems:
        raise SystemExit(f"[resource] {spec.id} layout rejected:\n  " + "\n  ".join(problems))
    proof = resource.output_dir(out, spec) / resource.PROOF_DIR
    proof.mkdir(parents=True, exist_ok=True)
    for stale in proof.glob("*.png"):
        stale.unlink()
    rest = _rig(spec, samples)
    rows = []
    gpu_queue.expect(count, f"{spec.id} resource proof")
    for name, piece in found["pieces"]:
        with _isolated(piece, found):
            dg = bpy.context.evaluated_depsgraph_get()
            dg.update()
            members = ({ob.name for ob in piece.all_objects} if isinstance(piece, bpy.types.Collection)
                       else {piece.name})

            def mine(inst, members=members):
                source = inst.parent if inst.is_instance and inst.parent is not None else inst.object
                return name if source.name in members else None

            pts = _points(mine).get(name)
            if pts is None:
                raise SystemExit(f"[resource] {spec.id}: Clusters piece {name!r} shows no geometry")
            lo, hi = pts.min(0), pts.max(0)
            centre = ((lo[0] + hi[0]) / 2.0, (lo[1] + hi[1]) / 2.0, 0.0)
            u, v = _screen(pts, centre)
            width = max(resource.PROOF_MIN_TILES,
                        2.3 * float(max(np.abs(u).max(), np.abs(v).max())))
            width = round(width, 3)
            _aim(rest, centre, width, resource.PROOF_PX)
            file = f"{len(rows):02d}-{bpy.path.clean_name(name)}.png"
            _render(proof / file)
            rows.append({"piece": name, "file": file, "centre": [round(c, 4) for c in centre],
                         "width_tiles": width,
                         "inset_px": resource.proof_inset_px(width)})
    record = _record(spec, samples, {"proof_px": resource.PROOF_PX, "pieces": rows,
                                     "populated": [resource.cell_name(*k)
                                                   for k in measured["populated"]]})
    (proof / "proof.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"[resource] {spec.id}: {len(rows)} proof pieces in {proof}")
    return proof


def render_set(module, spec: resource.ResourceSpec, root: Path, out, *, samples: int = 64,
               rows: tuple[int, ...] | None = None) -> Path:
    """Render every cell of `rows` (all eight when None) alone at `MASTER_CELL_PX`, 2 x 2 tiles,
    into `<out>/<id>/resource/cells/s<st>v<vr>.png`, with `render.json`. Raises SystemExit on a
    layout problem or an empty cell, before any render. Returns the cells folder."""
    started = time.time()
    prepare(module, spec, root)
    found = layout()
    measured = measure(found)
    wanted = [k for k in resource.cells() if rows is None or k[0] in rows]
    problems = check(found, measured, require_cells=wanted, require_pieces=False)
    if problems:
        raise SystemExit(f"[resource] {spec.id} layout rejected:\n  " + "\n  ".join(problems))
    if measured["tight"]:
        print(f"[resource] {spec.id}: within {TIGHT_PX} px of the frame edge, which packing "
              f"slides or shrinks: {measured['tight']}")
    folder = resource.output_dir(out, spec) / resource.CELLS_DIR
    folder.mkdir(parents=True, exist_ok=True)
    rest = _rig(spec, samples)
    gpu_queue.expect(len(wanted), f"{spec.id} resource cells")
    cells_record = {}
    for st, vr in wanted:
        collection, origin = found["cells"][(st, vr)]
        with _isolated(collection, found):
            _aim(rest, tuple(origin), resource.CELL_TILES, resource.MASTER_CELL_PX)
            _render(folder / resource.cell_file(st, vr))
        cells_record[resource.cell_name(st, vr)] = {
            "file": resource.cell_file(st, vr), "origin": [round(c, 4) for c in origin],
            "extent": measured["extents"].get((st, vr))}
    record = _record(spec, samples, {
        "cell_px": resource.MASTER_CELL_PX, "ortho_scale": resource.CELL_TILES,
        "rows": sorted({k[0] for k in wanted}), "cells": cells_record,
        "seconds": round(time.time() - started, 1)})
    path = folder / "render.json"
    if rows is not None and path.is_file():
        old = json.loads(path.read_text(encoding="utf-8"))
        merged = {**old.get("cells", {}), **cells_record}
        record["cells"] = dict(sorted(merged.items()))
        record["rows"] = sorted(set(old.get("rows", [])) | set(record["rows"]))
    path.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"[resource] {spec.id}: {len(wanted)} cells in {folder} "
          f"({time.time() - started:.1f} s)")
    return folder

"""Measure a scene's render-visible meshes for `forge.richness`.

`main` runs in headless Blender (`forge.richness.measure_scene`): it opens a saved candidate, or
prepares a build's declared source, evaluates every render-visible mesh with its modifiers and
writes what `forge.richness.summarise` reads. Rig objects (`FORGE_*`), objects hidden from render
or the camera, and the cutters a BOOLEAN modifier names are left out. Nothing is saved.

Each material records its `forge_look` tag and whether the engine owns it, and each holdout,
shadow catcher, glow-only or smoke-only object why the material library check exempts it
(`forge.richness.material_library`).

Each shader node that reads a mesh attribute under a Cycles standard attribute name is listed
(`forge.bl.finish.reserved_attribute_reads`).

`parts_main` opens the scene the same way and renders the review packet's part close-ups.
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import bpy
import numpy as np

from .. import richness as R

SHOWN = {"MESH", "CURVE", "SURFACE", "FONT", "META"}


def _cutters(scene) -> set[str]:
    names = set()
    for ob in scene.objects:
        for modifier in ob.modifiers:
            if modifier.type != "BOOLEAN":
                continue
            if getattr(modifier, "operand_type", "OBJECT") == "COLLECTION":
                if modifier.collection is not None:
                    names |= {o.name for o in modifier.collection.all_objects}
            elif modifier.object is not None:
                names.add(modifier.object.name)
    return names


def _hidden_collections(scene) -> set:
    """Collections hidden from render, themselves or through a parent."""
    hidden = set()

    def visit(collection, parent_hidden):
        off = parent_hidden or collection.hide_render
        if off:
            hidden.add(collection)
        for child in collection.children:
            visit(child, off)

    for child in scene.collection.children:
        visit(child, False)
    return hidden


def _upstream(tree, sockets, seen=None) -> set[str]:
    """Node types feeding `sockets`, a group's nodes included."""
    seen = set() if seen is None else seen
    types = set()
    stack = [link.from_node for socket in sockets for link in socket.links]
    while stack:
        node = stack.pop()
        if node.as_pointer() in seen:
            continue
        seen.add(node.as_pointer())
        types.add(node.type)
        if node.type == "GROUP" and node.node_tree is not None:
            types |= {n.type for n in node.node_tree.nodes}
        stack += [link.from_node for socket in node.inputs for link in socket.links]
    return types


def _normal_bevels(tree, seen=None) -> list[float | None]:
    """The radius of each Bevel node that bends a shader's normal in `tree` or a group it uses:
    one reached back from a shader node's `Normal` input. A Bevel whose output only feeds colour,
    as a mask of where the edges are, rounds nothing. A radius fed by a link is None."""
    seen = set() if seen is None else seen
    if tree.as_pointer() in seen:
        return []
    seen.add(tree.as_pointer())
    radii: list[float | None] = []
    shaders = [n for n in tree.nodes if any(o.type == "SHADER" for o in n.outputs)]
    stack = [link.from_node for n in shaders for s in n.inputs if s.name == "Normal"
             for link in s.links]
    visited = set()
    while stack:
        node = stack.pop()
        if node.as_pointer() in visited:
            continue
        visited.add(node.as_pointer())
        if node.type == "BEVEL":
            radius = node.inputs["Radius"]
            radii.append(None if radius.is_linked else float(radius.default_value))
        if node.type == "GROUP" and node.node_tree is not None:
            radii += [r for n in node.node_tree.nodes if n.type == "BEVEL"
                      for r in [None if n.inputs["Radius"].is_linked
                                else float(n.inputs["Radius"].default_value)]]
        stack += [link.from_node for socket in node.inputs for link in socket.links]
    for node in tree.nodes:
        if node.type == "GROUP" and node.node_tree is not None:
            radii += _normal_bevels(node.node_tree, seen)
    return radii


def _material(material) -> dict:
    """Whether a material varies over its surface, whether its shader rounds edges, the library
    look it was drawn from and whether the engine owns it. The shader rounds edges when a Bevel
    bends its normal over a radius that reads at game size (`forge.richness.rounds_at_game_size`);
    `bevel_radius` is the largest such Bevel's radius, None without one."""
    from .render import SURFACE_VIEW

    look = material.get(R.LOOK) if material is not None else None
    tags = {"look": look if isinstance(look, str) and look else None,
            "engine": material is not None and (material.name.startswith(R.ENGINE_PREFIX)
                                                or material.get(SURFACE_VIEW) is not None)}
    tree = getattr(material, "node_tree", None) if material is not None else None
    if tree is None:
        return {"varies": False, "rounds_edges": False, "bevel_radius": None, **tags}
    outputs = [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL"]
    active = [n for n in outputs if n.is_active_output] or outputs
    sockets = [s for n in active for s in n.inputs if s.name in ("Surface", "Displacement")]
    types = _upstream(tree, sockets)
    radii = [r for r in _normal_bevels(tree) if r is not None]
    radius = max(radii) if radii else None
    return {"varies": R.varies(types), "rounds_edges": R.rounds_at_game_size(radius),
            "bevel_radius": radius, **tags}


def _slot_materials(ob, mesh) -> list:
    """The material each of `mesh`'s slots draws with: the object's own where its slot links to
    the object, else the mesh's. An empty mesh list is one empty slot."""
    found = list(mesh.materials) or [None]
    for i, slot in enumerate(ob.material_slots):
        if i < len(found) and slot.link == "OBJECT":
            found[i] = slot.material
    return found


def _library_exempt(ob) -> str | None:
    """Why the material library check skips `ob`, a pass object of Forge's: a holdout draws no
    surface, a shadow catcher only the ground's shadow, a glow-only object only light and a
    smoke-only object only its effect's volume."""
    from ..lights import GLOW_ONLY, SMOKE_ONLY

    if ob.is_holdout:
        return "holdout"
    if getattr(ob, "is_shadow_catcher", False):
        return "shadow catcher"
    if ob.get(GLOW_ONLY, False):
        return "glow only"
    if ob.get(SMOKE_ONLY, False):
        return "smoke only"
    return None


def _bevel_weights(mesh) -> dict:
    attribute = mesh.attributes.get("bevel_weight_edge")
    if attribute is None or attribute.domain != "EDGE" or not len(mesh.edges):
        return {}
    values = np.empty(len(mesh.edges))
    attribute.data.foreach_get("value", values)
    edges = np.empty(len(mesh.edges) * 2, dtype=np.int64)
    mesh.edges.foreach_get("vertices", edges)
    edges = np.sort(edges.reshape(-1, 2), axis=1)
    return {(int(a), int(b)): float(w) for (a, b), w in zip(edges, values) if w > 0}


def measure(scene=None, tilt_deg: float = 45.0) -> dict:
    """The scene's objects and materials as `forge.richness.summarise` reads them. Each
    object's projected area is through the shipping camera at `tilt_deg`."""
    from . import clearance, finish

    scene = scene or bpy.context.scene
    layer = bpy.context.view_layer
    # Evaluate render-enabled geometry hidden in the viewport, with its render modifiers.
    dg = clearance._source_depsgraph(clearance._source_viewport_settings(scene, layer))
    cutters, hidden = _cutters(scene), _hidden_collections(scene)
    skipped = {"rig": [], "hidden": [], "cutters": []}
    looks: dict[str, dict] = {}
    objects, materials, measured = [], {}, []
    for ob in sorted(scene.objects, key=lambda o: o.name):
        if ob.type not in SHOWN:
            continue
        if ob.name.startswith("FORGE_"):
            skipped["rig"].append(ob.name)
            continue
        if ob.name in cutters:
            skipped["cutters"].append(ob.name)
            continue
        if (ob.hide_render or not getattr(ob, "visible_camera", True)
                or ob.name not in layer.objects
                or (ob.users_collection and all(c in hidden for c in ob.users_collection))):
            skipped["hidden"].append(ob.name)
            continue
        evaluated = ob.evaluated_get(dg)
        mesh = evaluated.to_mesh()
        try:
            count = len(mesh.vertices)
            if not count or not len(mesh.polygons):
                continue
            local = np.empty(count * 3)
            mesh.vertices.foreach_get("co", local)
            local = local.reshape(-1, 3)
            matrix = np.array(evaluated.matrix_world)
            world = local @ matrix[:3, :3].T + matrix[:3, 3]
            faces = [tuple(p.vertices) for p in mesh.polygons]
            slots = np.empty(len(mesh.polygons), dtype=np.int64)
            mesh.polygons.foreach_get("material_index", slots)
            drawn = _slot_materials(ob, mesh)
            names = [m.name if m is not None else None for m in drawn]
            for name, material in zip(names, drawn):
                if name not in looks:
                    looks[name] = _material(material)
            rounded = [i for i, slot in enumerate(slots)
                       if looks[names[min(slot, len(names) - 1)]]["rounds_edges"]]
            row = R.edge_sharpness(world, faces, _bevel_weights(mesh), rounded)
            row["name"] = ob.name
            row["primitive"] = R.primitive(local, faces) if count <= 20000 else None
            row["projected_area"] = R.projected_area(world, faces, tilt_deg)
            row["box_like"] = R.box_like_share(world, faces)
            used = sorted({names[min(int(slot), len(names) - 1)] for slot in slots},
                          key=lambda name: name or "")
            row["materials"] = [name or "(no material)" for name in used]
            row["flat"] = not any(looks[name]["varies"] for name in used)
            _, areas, _ = R._face_geometry(world, faces)
            for slot, area in zip(slots, areas):
                name = names[min(int(slot), len(names) - 1)]
                key = name or "(no material)"
                entry = materials.setdefault(key, {"area": 0.0, "varies": looks[name]["varies"],
                                                   "look": looks[name]["look"],
                                                   "bevel_radius": looks[name]["bevel_radius"],
                                                   "engine": looks[name]["engine"]})
                entry["area"] += float(area)
            exempt = _library_exempt(ob)
            if exempt:
                row["library_exempt"] = exempt
            objects.append(row)
            measured.append(ob)
        finally:
            evaluated.to_mesh_clear()
    found = {"objects": objects, "materials": materials, "reserved_attributes": [],
             "skipped": {k: v for k, v in skipped.items() if v}}
    try:
        found["reserved_attributes"] = finish.reserved_attribute_reads(measured, dg)
    except Exception as exc:  # an advisory that cannot measure never stops the measurement
        found["reserved_attributes_error"] = f"{type(exc).__name__}: {exc}"
    return found


def _open(build: str | None, source: str | None):
    """Open `source`, else prepare `build`'s declared source, and return the build's spec, or
    None without a build."""
    from .. import entities
    from . import sources

    if build is None:
        bpy.ops.wm.open_mainfile(filepath=source, load_ui=False)
        return None
    module = entities.load(build)
    spec = module.SPEC
    root = entities.source_root(module)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if source is not None:
        from ..sources import BlendSource
        if not isinstance(spec.source, BlendSource):
            bpy.ops.wm.open_mainfile(filepath=source, load_ui=False)
            return spec
        # The candidate loads the way the declared master does: its scene or its collections.
        spec = replace(spec, source=replace(spec.source, path=str(Path(source).resolve())))
    sources.prepare(module, spec, root)
    bpy.context.view_layer.update()
    return spec


def main(out: str, build: str | None, source: str | None) -> None:
    spec = _open(build, source)
    tilt = spec.projection.tilt_deg if spec is not None else 45.0
    Path(out).write_text(json.dumps(measure(tilt_deg=tilt)), encoding="utf-8")


def parts_main(out: str, build: str, source: str | None, groups: str, receipt: str,
               focus: str | None = None) -> None:
    """Render the part close-ups `groups` (a JSON file of `{slug: [object names]}`) into `out`,
    each narrowed by its `focus` row (a JSON file of `review.json` `part_focus`), and write what
    each did to `receipt` (`forge.bl.evidence.part_closeups`)."""
    from .evidence import part_closeups

    spec = _open(build, source)
    wanted = json.loads(Path(groups).read_text(encoding="utf-8"))
    aims = json.loads(Path(focus).read_text(encoding="utf-8")) if focus else None
    rows = part_closeups(spec, wanted, Path(out), focus=aims)
    Path(receipt).write_text(json.dumps(rows), encoding="utf-8")

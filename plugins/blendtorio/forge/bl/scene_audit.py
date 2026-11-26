"""Runtime scene-efficiency measurements for an already-built Blender scene."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict

import bpy


def _mesh_fingerprint(mesh) -> str:
    """Stable local-space geometry fingerprint; object transforms stay reusable."""
    digest = hashlib.sha256()
    digest.update(f"v{len(mesh.vertices)}p{len(mesh.polygons)}".encode())
    for vertex in mesh.vertices:
        digest.update(("%.6f,%.6f,%.6f;" % tuple(vertex.co)).encode())
    for polygon in mesh.polygons:
        digest.update((",".join(str(index) for index in polygon.vertices) + ";").encode())
    return digest.hexdigest()


def _value(value):
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    try:
        return tuple(round(float(item), 6) for item in value)
    except (TypeError, ValueError):
        return repr(value)


_DEPTH = 4
"""How far a node's nested settings are read: a curve node's `mapping.curves[i].points[j]`."""


def _node_base() -> set[str]:
    """The settings every node has that do not change what it renders: its name, place, size,
    selection, sockets (read separately) and frame. `mute` and `label` are kept: a muted node
    passes its input through, and a label marks Forge's surface emission."""
    return {p.identifier for p in bpy.types.Node.bl_rna.properties} - {"mute", "label"}


def _setting(value, depth: int, trees: dict):
    """One node setting as plain data: an ID by what it renders (a node group by its own
    fingerprint, an image by its file and colour space, a text by its contents), a nested
    struct or collection by its settings down to `depth`, anything else by `_value`."""
    if isinstance(value, bpy.types.NodeTree):
        return ("tree", _tree_fingerprint(value, trees))
    if isinstance(value, bpy.types.Image):
        return ("image", value.name, value.filepath_raw, value.source,
                value.colorspace_settings.name)
    if isinstance(value, bpy.types.Text):
        return ("text", hashlib.sha256(value.as_string().encode()).hexdigest())
    if isinstance(value, bpy.types.ID):
        return (type(value).__name__, value.name)
    if isinstance(value, bpy.types.bpy_struct):
        return _settings(value, depth - 1, trees) if depth > 0 else type(value).__name__
    if isinstance(value, bpy.types.bpy_prop_collection):
        return tuple(_setting(item, depth, trees) for item in value) if depth > 0 else len(value)
    return _value(value)


def _settings(struct, depth: int, trees: dict, skip=frozenset()) -> tuple:
    out = []
    for prop in struct.bl_rna.properties:
        name = prop.identifier
        if name == "rna_type" or name in skip:
            continue
        try:
            value = getattr(struct, name)
        except (AttributeError, RuntimeError):
            continue
        out.append((name, _setting(value, depth, trees)))
    return tuple(out)


def _tree_fingerprint(tree, trees: dict) -> str:
    """What makes a node tree render: each node's type, settings and socket values, the links
    between them, and each node group it uses, by the same fingerprint."""
    key = tree.as_pointer()
    if key in trees:
        return trees[key] or "cycle"
    trees[key] = None
    base = _node_base()
    nodes = []
    for node in sorted(tree.nodes, key=lambda item: item.name):
        if node.bl_idname == "NodeFrame":
            continue
        sockets = tuple((side, socket.identifier, _value(socket.default_value))
                        for side, group in (("in", node.inputs), ("out", node.outputs))
                        for socket in group if hasattr(socket, "default_value"))
        nodes.append((node.name, node.bl_idname, _settings(node, _DEPTH, trees, base), sockets))
    links = sorted((link.from_node.name, link.from_socket.identifier,
                    link.to_node.name, link.to_socket.identifier, link.is_muted)
                   for link in tree.links)
    trees[key] = hashlib.sha256(repr((nodes, links)).encode()).hexdigest()
    return trees[key]


def _material_fingerprint(material, trees: dict | None = None) -> str:
    """Two materials with one fingerprint render alike: the same node graph with the same
    settings, socket values, images and node groups. `trees` caches node group fingerprints."""
    if not material.use_nodes or not material.node_tree:
        return f"plain:{tuple(material.diffuse_color)}"
    trees = {} if trees is None else trees
    return hashlib.sha256(repr((_tree_fingerprint(material.node_tree, trees),
                                material.displacement_method)).encode()).hexdigest()


def inspect_scene(*, object_budget: int = 90, triangle_budget: int = 61_000,
                  material_budget: int = 24) -> dict:
    """Return metrics and warnings without mutating the scene."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    meshes = [ob for ob in bpy.context.scene.objects if ob.type == "MESH"]
    triangles = 0
    modifiers = 0
    geometry_groups = defaultdict(list)
    for ob in meshes:
        modifiers += len(ob.modifiers)
        geometry_groups[_mesh_fingerprint(ob.data)].append(ob)
        evaluated = ob.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        mesh.calc_loop_triangles()
        triangles += len(mesh.loop_triangles)
        evaluated.to_mesh_clear()

    materials = sorted({slot.material for ob in meshes for slot in ob.material_slots
                        if slot.material is not None}, key=lambda item: item.name)
    material_groups = defaultdict(list)
    trees: dict = {}
    for material in materials:
        material_groups[_material_fingerprint(material, trees)].append(material.name)

    duplicate_geometry = [
        {"count": len(group), "objects": [ob.name for ob in group[:12]],
         "shared_datablock": len({ob.data.name for ob in group}) == 1}
        for group in geometry_groups.values() if len(group) >= 4
    ]
    duplicate_materials = [names for names in material_groups.values() if len(names) >= 2]
    warnings = []
    if len(meshes) > object_budget:
        warnings.append({
            "code": "OBJECT_BUDGET", "value": len(meshes), "limit": object_budget,
            "message": "Mesh-object count exceeds the reference hero-scene budget."})
    if triangles > triangle_budget:
        warnings.append({
            "code": "TRIANGLE_BUDGET", "value": triangles, "limit": triangle_budget,
            "message": "Evaluated triangle count exceeds the game-size reference budget."})
    if len(materials) > material_budget:
        warnings.append({
            "code": "MATERIAL_BUDGET", "value": len(materials), "limit": material_budget,
            "message": "Material count is high; prefer variation inside procedural materials."})
    for group in duplicate_geometry:
        if not group["shared_datablock"]:
            warnings.append({
                "code": "DUPLICATE_MESH_DATA", "value": group["count"],
                "objects": group["objects"],
                "message": "Identical geometry is stored in independent mesh datablocks; "
                           "consider linked instances, an Array modifier or one aggregate bmesh."})
    for names in duplicate_materials:
        warnings.append({
            "code": "DUPLICATE_NODE_TREE", "value": len(names), "materials": names,
            "message": "Materials have equivalent node graphs; share one material unless "
                       "independent animation requires copies."})

    return {
        "metrics": {
            "mesh_objects": len(meshes),
            "unique_mesh_datablocks": len({ob.data.name for ob in meshes}),
            "evaluated_triangles": triangles,
            "materials": len(materials),
            "modifiers": modifiers,
        },
        "duplicate_geometry": duplicate_geometry,
        "duplicate_materials": duplicate_materials,
        "warnings": warnings,
    }


def report(**kwargs) -> dict:
    result = inspect_scene(**kwargs)
    print("[efficiency] " + ", ".join(
        f"{name}={value}" for name, value in result["metrics"].items()))
    for warning in result["warnings"]:
        print(f"[efficiency] WARNING {warning['code']}: {warning['message']} "
              f"({warning.get('value', '?')})")
    print("[efficiency-json] " + json.dumps(result, sort_keys=True))
    return result

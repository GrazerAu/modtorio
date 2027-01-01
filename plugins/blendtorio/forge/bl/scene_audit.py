"""Runtime scene-efficiency measurements for an already-built Blender scene."""

from __future__ import annotations

import hashlib
import json
import re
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


# A copied finish can wrap the old shader and still keep its original name at
# the end. Require a complete ID so e.g. CC_Brass_WheelA stays a separate finish.
_FINISH = re.compile(
    r"(?:^|\s)(CC_\w+|[\w-]+\|\w+\.\w+(?:\|fx-[a-f0-9]{12})?(?:\|moving)?)"
    r"(?:\.\d{3,})?$")


def _finish_id(material):
    """Match authored variants and layer recipes separately, including moving twins."""
    match = _FINISH.search(material.name)
    look = material.get("forge_look")
    variant = material.get("forge_variant")
    # LS saves look and variant alone. A trailing role like "| sliding"
    # deliberately changes the finish; preserve it as a distinct assignment.
    if look and variant and (match or "|" not in material.name):
        return (f"{look}.{variant}", material.get("forge_spec"), material.get("forge_layers"),
                "|moving" in material.name, material.get("forge_grade_role"))
    if match:
        return (match[1],)
    return None


def _material_forks(assignments, trees):
    """Flag possible edits to one finish. Equivalent graphs already have their own warning."""
    families = defaultdict(list)
    for mat in assignments:
        key = _finish_id(mat)
        if key:
            families[key].append(mat)
    for key, members in families.items():
        # Two bespoke finishes can inherit the same library tags (for example
        # polished blade tips and rubbed pump steel). Require a named reference.
        if len(members) < 2 or not any(_FINISH.search(m.name) for m in members):
            continue
        if len({_material_fingerprint(m, trees) for m in members}) < 2:
            continue
        names = {m.name: sorted(assignments[m]) for m in sorted(members, key=lambda m: m.name)}
        sample = next((m for m in names if m != key[0]), next(iter(names)))
        obj, slot = names[sample][0]
        yield {
            "code": "POSSIBLE_MATERIAL_FORK", "value": len(names), "finish": key[0],
            "materials": list(names), "assignments": names,
            "message": f"Check {key[0]} finishes with different shaders. "
                       f"{obj} slot {slot} uses {sample}. Review before sharing a material."}


def inspect_scene(*, object_budget: int = 90, triangle_budget: int = 61_000,
                  material_budget: int = 24) -> dict:
    """Return metrics and warnings without mutating the scene."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    from .materials.roles import rendered
    from .richness import _hidden_collections, _slot_materials

    scene = bpy.context.scene
    meshes = [ob for ob in scene.objects if ob.type == "MESH"]
    hidden = _hidden_collections(scene)
    assignments = defaultdict(list)
    triangles = 0
    modifiers = 0
    geometry_groups = defaultdict(list)
    for ob in scene.objects:
        visible = (rendered(ob) and ob.visible_camera and ob.name in bpy.context.view_layer.objects
                   and not (ob.users_collection and all(c in hidden for c in ob.users_collection)))
        if ob.type == "MESH":
            modifiers += len(ob.modifiers)
            geometry_groups[_mesh_fingerprint(ob.data)].append(ob)
        elif not visible:
            continue
        evaluated = ob.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            if ob.type == "MESH":
                mesh.calc_loop_triangles()
                triangles += len(mesh.loop_triangles)
            if visible and mesh is not None:
                slots = _slot_materials(ob, mesh)
                for i in sorted({min(face.material_index, len(slots) - 1) for face in mesh.polygons}):
                    if slots[i] is not None:
                        # Evaluated meshes return evaluated IDs for data-linked
                        # slots. The same material can also be an object override.
                        assignments[slots[i].original].append((ob.name, i))
        finally:
            evaluated.to_mesh_clear()

    materials = {slot.material for ob in meshes for slot in ob.material_slots if slot.material}
    materials.update(assignments)
    material_groups = defaultdict(list)
    trees: dict = {}
    for material in sorted(materials, key=lambda item: item.name):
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

    warnings.extend(_material_forks(assignments, trees))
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

"""Saved-source diagnostics and bounded projections, without importing bpy here."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest().upper()


def identity(source: Path, executable: Path) -> dict:
    """Invalidate on source, collector or Blender executable changes."""
    stat = executable.stat() if executable.exists() else None
    return {"path": str(source), "sha256": digest(source),
            "bytes": source.stat().st_size,
            "collector": digest(Path(__file__)),
            "blender": str(executable),
            "blender_stat": [stat.st_size, stat.st_mtime_ns] if stat else None}


def dependency_state(paths) -> list[dict]:
    states = []
    for name in sorted(set(paths)):
        path = Path(name)
        stat = path.stat() if path.is_file() else None
        states.append({"path": name, "stat": [stat.st_size, stat.st_mtime_ns] if stat else None})
    return states


def dependencies_current(report: dict) -> bool:
    states = report.get("dependencies", [])
    return states == dependency_state(row["path"] for row in states)


def bounded(report: dict, *, material: str | None = None,
            object_name: str | None = None, limit: int = 12) -> dict:
    """Keep relevant rows and name omissions rather than silently truncating."""
    if limit < 1:
        raise ValueError("limit must be positive")
    objects = report["objects"]
    materials = report["materials"]
    if object_name is not None:
        objects = [row for row in objects if row["name"] == object_name]
        if not objects:
            raise ValueError(f"object not found: {object_name}")
        names = {name for row in objects for name in row["materials"]}
        materials = [row for row in materials if row["name"] in names]
    if material is not None:
        materials = [row for row in materials if row["name"] == material]
        if not materials:
            raise ValueError(f"material not found in selection: {material}")
        objects = [row for row in objects if material in row["materials"]]

    def rows(values):
        return {"count": len(values), "items": values[:limit],
                "omitted": max(0, len(values) - limit)}

    def tree(value):
        if material is None and object_name is None:
            return {"node_count": len(value["nodes"]), "link_count": len(value["links"]),
                    "node_types": rows(sorted({node["type"] for node in value["nodes"]}))}
        return {"node_count": len(value["nodes"]),
                "nodes": rows(value["nodes"]), "links": rows(value["links"])}

    material_rows = []
    for value in materials[:limit]:
        item = {key: value[key] for key in ("name", "settings", "anomalies")}
        item["users"] = rows(value["users"])
        item["graph"] = tree(value["graph"])
        material_rows.append(item)
    scenes = []
    for value in report["scenes"][:limit]:
        item = {key: value[key] for key in ("name", "camera", "frame_range", "render", "color_management")}
        item["lights"] = rows(value["lights"])
        item["world"] = tree(value["world"])
        item["compositor"] = tree(value["compositor"])
        scenes.append(item)
    return {"active_scene": report["active_scene"],
            "scenes": {"count": len(report["scenes"]), "items": scenes,
                       "omitted": max(0, len(report["scenes"]) - limit)},
            "objects": rows(objects),
            "materials": {"count": len(materials), "items": material_rows,
                          "omitted": max(0, len(materials) - limit)},
            **{key: rows(report[key]) for key in
               ("collections", "images", "libraries", "actions")},
            "node_groups": {"count": len(report["node_groups"]),
                            "items": [{"name": value["name"], "graph": tree(value["graph"])}
                                      for value in report["node_groups"][:limit]],
                            "omitted": max(0, len(report["node_groups"]) - limit)}}


def _value(value):
    if isinstance(value, (str, bool, int, float)) or value is None:
        return value
    try:
        return list(value)
    except TypeError:
        return str(value)


def _settings(owner, names):
    return {name: _value(getattr(owner, name)) for name in names if hasattr(owner, name)}


def _graph(owner):
    graph = (getattr(owner, "compositing_node_group", None)
             or getattr(owner, "node_tree", None))
    if graph is None:
        return {"nodes": [], "links": []}
    nodes = []
    for node in graph.nodes:
        nodes.append({"name": node.name, "type": node.bl_idname,
                      "settings": _settings(node, ("operation", "blend_type", "mute", "uv_map", "attribute_name")),
                      "group": node.node_tree.name if getattr(node, "node_tree", None) else None,
                      "image": node.image.name if getattr(node, "image", None) else None,
                      "inputs": [{"name": socket.name, "identifier": socket.identifier,
                                  "value": _value(socket.default_value)} for socket in node.inputs
                                 if not socket.is_linked and hasattr(socket, "default_value")]})
    links = [{"from": [link.from_node.name, link.from_socket.name, link.from_socket.identifier],
              "to": [link.to_node.name, link.to_socket.name, link.to_socket.identifier]} for link in graph.links]
    # Output and shader nodes first so the default projection contains the main chain.
    nodes.sort(key=lambda row: ("Output" not in row["type"],
                               "Bsdf" not in row["type"], row["name"]))
    return {"nodes": nodes, "links": links}


def collect(bpy) -> dict:
    """Read datablocks only. Never save, rebuild or alter the opened source."""
    objects = []
    for obj in sorted(bpy.data.objects, key=lambda value: value.name):
        row = {"name": obj.name, "type": obj.type,
               "materials": [slot.material.name for slot in obj.material_slots if slot.material],
               "parent": obj.parent.name if obj.parent else None,
               "dimensions": list(obj.dimensions),
               "modifiers": [{"name": mod.name, "type": mod.type} for mod in obj.modifiers],
               "nla_tracks": [track.name for track in obj.animation_data.nla_tracks] if obj.animation_data else []}
        if obj.type == "MESH":
            mesh = obj.data
            active = mesh.uv_layers.active
            uv = [loop.uv for loop in active.data] if active else []
            row["uv"] = {"layers": [layer.name for layer in mesh.uv_layers],
                         "active": active.name if active else None,
                         "loops": len(mesh.loops), "mapped_loops": len(uv),
                         "bounds": [[min(v[i] for v in uv), max(v[i] for v in uv)] for i in (0, 1)] if uv else None,
                         "degenerate_faces": sum(
                             abs(sum(uv[a][0] * uv[b][1] - uv[b][0] * uv[a][1]
                                     for a, b in zip(poly.loop_indices, list(poly.loop_indices[1:]) + [poly.loop_indices[0]]))) < 1e-12
                             for poly in mesh.polygons if poly.loop_total >= 3) if uv else None}
        objects.append(row)
    materials = []
    for mat in sorted(bpy.data.materials, key=lambda value: value.name):
        users = [row["name"] for row in objects if mat.name in row["materials"]]
        graph = _graph(mat)
        anomalies = []
        if mat.use_nodes and not any(node["type"] == "ShaderNodeOutputMaterial" for node in graph["nodes"]):
            anomalies.append("missing material output")
        if mat.use_nodes and not any(link["to"][1] == "Surface" for link in graph["links"]):
            anomalies.append("unconnected surface")
        if any(row["type"] == "MESH" and not row["uv"]["active"] for row in objects if row["name"] in users):
            anomalies.append("mesh user without an active UV layer")
        materials.append({"name": mat.name, "users": users, "graph": graph,
                          "settings": _settings(mat, ("use_nodes", "diffuse_color", "surface_render_method", "use_backface_culling")),
                          "anomalies": anomalies})
    scenes = []
    for scene in bpy.data.scenes:
        scenes.append({"name": scene.name,
                       "camera": scene.camera.name if scene.camera else None,
                       "frame_range": [scene.frame_start, scene.frame_end],
                       "render": _settings(scene.render, ("engine", "resolution_x", "resolution_y", "resolution_percentage", "film_transparent")),
                       "color_management": _settings(scene.view_settings, ("view_transform", "look", "exposure", "gamma")),
                       "lights": [{"name": obj.name, "location": list(obj.location),
                                   **_settings(obj.data, ("type", "energy", "color", "size"))}
                                  for obj in scene.objects if obj.type == "LIGHT"],
                       "world": _graph(scene.world), "compositor": _graph(scene)})
    images = []
    dependencies = [bpy.path.abspath(library.filepath, library=library.parent)
                    for library in bpy.data.libraries]
    for image in bpy.data.images:
        resolved = bpy.path.abspath(image.filepath, library=image.library) if image.filepath else ""
        if resolved and not image.packed_file and image.source in ("FILE", "MOVIE", "SEQUENCE"):
            dependencies.append(resolved)
        images.append({"name": image.name, "path": image.filepath,
                       "color_space": image.colorspace_settings.name,
                       "packed": bool(image.packed_file), "source": image.source,
                       "missing": image.source == "FILE" and not image.packed_file and not Path(resolved).is_file()})
    return {"blender_version": bpy.app.version_string,
            "dependencies": dependency_state(dependencies),
            "active_scene": bpy.context.scene.name, "scenes": scenes,
            "objects": objects, "materials": materials, "images": images,
            "collections": [value.name for value in bpy.data.collections],
            "libraries": [value.filepath for value in bpy.data.libraries],
            "actions": [value.name for value in bpy.data.actions],
            "node_groups": [{"name": group.name, "graph": _graph_tree(group)} for group in bpy.data.node_groups]}


def _graph_tree(group):
    from types import SimpleNamespace
    return _graph(SimpleNamespace(node_tree=group))


if __name__ == "__main__":
    import sys
    import bpy

    destination = Path(sys.argv[sys.argv.index("--") + 1])
    destination.write_text(json.dumps(collect(bpy), indent=2) + "\n", encoding="utf-8", newline="\n")

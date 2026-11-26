"""Per-object fingerprints of saved `.blend` files, for `review.json` `supplied_geometry`.

`forge.review_flow` compares each object of the owner's supplied file with the candidate's object
of the same name. An object's fingerprint has three parts, kept apart so a finding can say which
one changed:

* its data: a mesh by `scene_audit._mesh_fingerprint` (local space, so a moved object does not
  also read as an edited mesh) and a curve by `_curve_fingerprint`;
* its evaluated world matrix at the scene's first frame, with its location, rotation and scale;
* its modifiers in stack order, each with its own settings and the datablocks it points at.
"""

from __future__ import annotations

import hashlib

import bpy

from .scene_audit import _mesh_fingerprint, _tree_fingerprint, _value

CURVE_TYPES = ("CURVE", "SURFACE", "FONT")

_UI = {"rna_type", "name", "type", "is_active", "show_expanded", "persistent_uid",
       "is_override_data", "execution_time", "show_on_cage", "show_in_editmode",
       "show_group_selector", "is_bound"}
"""Modifier properties that change the panel or are runtime state, not the geometry it makes."""


def _curve_fingerprint(curve) -> str:
    """Stable local-space fingerprint of a curve's control points and the settings that shape
    its geometry. Selection and edit-mode visibility are not part of it."""
    digest = hashlib.sha256()
    shape = [getattr(curve, name, None) for name in (
        "dimensions", "resolution_u", "resolution_v", "render_resolution_u", "twist_mode",
        "twist_smooth", "fill_mode", "offset", "extrude", "bevel_mode", "bevel_depth",
        "bevel_resolution", "use_fill_caps", "use_map_taper", "taper_radius_mode",
        "body", "size", "shear", "space_character", "space_word", "space_line", "align_x",
        "align_y")]
    shape += [getattr(getattr(curve, name, None), "name", None)
              for name in ("bevel_object", "taper_object", "font")]
    digest.update(repr([_value(value) for value in shape]).encode())
    for spline in curve.splines:
        digest.update(repr((spline.type, spline.use_cyclic_u, spline.use_cyclic_v,
                            spline.use_smooth, spline.resolution_u, spline.resolution_v,
                            spline.order_u, spline.order_v, spline.use_endpoint_u,
                            spline.use_endpoint_v, spline.use_bezier_u,
                            spline.use_bezier_v)).encode())
        for point in spline.bezier_points:
            digest.update(repr((_value(point.co), _value(point.handle_left),
                                _value(point.handle_right), _value(point.radius),
                                _value(point.tilt))).encode())
        for point in spline.points:
            digest.update(repr((_value(point.co), _value(point.radius), _value(point.tilt),
                                _value(point.weight))).encode())
    return digest.hexdigest()


def _curves_fingerprint(curves) -> str:
    """Stable local-space fingerprint of a hair-style curves object: its curve sizes and points."""
    digest = hashlib.sha256()
    digest.update(repr([curve.points_length for curve in curves.curves]).encode())
    for point in curves.points:
        digest.update(repr(_value(point.position)).encode())
    return digest.hexdigest()


def _data(ob) -> dict:
    data = ob.data
    if ob.type == "MESH":
        return {"data": _mesh_fingerprint(data), "vertices": len(data.vertices),
                "faces": len(data.polygons)}
    if ob.type in CURVE_TYPES:
        return {"data": _curve_fingerprint(data), "splines": len(data.splines)}
    if ob.type == "CURVES":
        return {"data": _curves_fingerprint(data), "splines": len(data.curves)}
    return {"data": None}


def _plain(value):
    """A modifier setting as JSON: a set of flags sorted, a vector as a list, else the value."""
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    value = _value(value)
    return list(value) if isinstance(value, tuple) else value


def _modifier(mod, trees: dict) -> dict:
    """A modifier's own settings and the datablocks it points at. A node group is its fingerprint;
    a geometry nodes input is read from the modifier's custom properties. Nested structures, such as
    a falloff curve mapping or a bake list, are not read."""
    settings = {}
    for prop in mod.bl_rna.properties:
        name = prop.identifier
        if name in _UI or name.startswith("open_") or prop.type == "COLLECTION":
            continue
        try:
            value = getattr(mod, name)
        except (AttributeError, RuntimeError):
            continue
        if isinstance(value, bpy.types.NodeTree):
            settings[name] = "tree:" + _tree_fingerprint(value, trees)
        elif isinstance(value, bpy.types.ID):
            settings[name] = f"{type(value).__name__}:{value.name}"
        elif isinstance(value, bpy.types.bpy_struct):
            continue
        else:
            settings[name] = _plain(value)
    try:
        keys = mod.keys()
    except TypeError:  # only a geometry nodes modifier holds custom properties
        keys = ()
    for key in keys:
        value = mod[key]
        settings["input:" + key] = (f"{type(value).__name__}:{value.name}"
                                    if isinstance(value, bpy.types.ID) else _plain(value))
    return {"name": mod.name, "type": mod.type, "settings": settings}


def objects() -> dict[str, dict]:
    """The fingerprint of every object the open file holds, by name. Linked library objects are
    not the file's own and are left out."""
    scene = bpy.context.scene
    scene.frame_set(scene.frame_start)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    trees: dict = {}
    rows = {}
    for ob in sorted(bpy.data.objects, key=lambda item: item.name):
        if ob.library is not None:
            continue
        world = ob.evaluated_get(depsgraph).matrix_world.copy()
        location, rotation, scale = world.decompose()
        rows[ob.name] = {"type": ob.type, **_data(ob),
                         "matrix": [value for row in world for value in row],
                         "location": list(location), "rotation": list(rotation),
                         "scale": list(scale),
                         "modifiers": [_modifier(mod, trees) for mod in ob.modifiers]}
    return rows


def fingerprints(files: list[str]) -> list[dict[str, dict]]:
    """`objects()` of each file, opened in turn with its scripts left off (`--factory-startup`)."""
    rows = []
    for path in files:
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
        rows.append(objects())
    return rows

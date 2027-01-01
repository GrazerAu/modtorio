"""What a finish reads, and whether that holds still on a moving part (`forge.bl.finish` checks).

A procedural finish that reads the scene as rendered, through occlusion, a ray cast up to the lip
above, or each point's height and facing, changes on a part as the part or a neighbour moves, so
its grime slides over the metal while every geometric and loop check passes.

A part is checked when it moves or bends and the surface of one of its materials takes a finish
group's shader or reads the world directly, outside a finish group (`world_reads`,
`WORLD_READS`). A read built from the world that still holds still on the part, such as a ray cast
at the part alone along its own axis, is no world read (`frame_kind`). A read that holds still on a
rigid part but slides over one that bends is a `bend_reads`.

Standard library and numpy only, so tests import it as Blender does.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
import functools
import math

import numpy as np
import hashlib
from pathlib import Path

CHECKER_FILES = ('forge/bl/finish.py', 'forge/bl/unbake.py', 'forge/finish.py',
                 'scripts/finish_check.py')


def check_identity(root, source) -> dict:
    """Capture the saved source and native checker inputs before and after a run."""
    def sha(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()
    source = Path(source).resolve()
    return {'source': str(source), 'source_sha256': sha(source),
            'checker_sha256': {name: sha(Path(root) / name) for name in CHECKER_FILES}}


# --- What a material reads of the world ----------------------------------------------------------

# The surface's Principled BSDF inputs that carry a finish.
MEASURED = ("Base Color", "Roughness", "Metallic")

# Cycles' standard attribute names in Blender 5.2: the strings `Attribute::standard_name` returns
# in intern/cycles/scene/attribute.cpp (blender-v5.2-release). `AttributeRequestSet::add_standard`
# maps a shader's attribute name that equals one exactly, case-sensitively, to that standard
# attribute, so an Attribute node of type Geometry reading a mesh attribute of the same name gets
# Cycles' own value: a mesh's `heat` renders 0 where `mound_heat` and `Heat` render (probed on
# 5.2.2). `reserved_attribute_note` says how to fix one.
CYCLES_STANDARD_ATTRIBUTES = frozenset((
    "P", "radius", "N", "uv", "generated", "generated_transform", "tangent", "tangent_sign",
    "undisplaced_tangent", "undisplaced_tangent_sign", "vertex_color", "undeformed",
    "undisplaced", "undisplaced_N", "particle", "curve_intercept", "curve_length",
    "curve_random", "point_random", "ptex_face_id", "ptex_uv", "density", "color", "flame",
    "heat", "temperature", "velocity", "velocity_x", "velocity_y", "velocity_z", "pointiness",
    "random_per_island", "shadow_transparency",
))


def reserved_attribute_note(row: dict) -> str:
    """The advisory for one row of `forge.bl.finish.reserved_attribute_reads`."""
    where = f" group {row['group']}" if row.get("group") else ""
    return (f"material {row['material']}{where} node {row['node']!r} reads mesh attribute "
            f"{row['attribute']!r}, a Cycles standard attribute name, so Cycles renders its own "
            f"{row['attribute']!r} there, not the mesh's; rename the attribute where it is "
            f"written and read (objects: {', '.join(row['objects'])})")


# Blender 5.2 shader node outputs whose value at a point on a rigid part changes as the part moves
# through the world, by node type; None is every output. Node types not named here read only the
# part itself (UV, object or generated coordinates, its mesh attributes, its object's constants),
# or read the view (Fresnel, Layer Weight, Incoming, Backfacing, Reflection, View Vector, Light
# Path), which change with the camera on any surface and are not a slide.
WORLD_READS = {
    "AMBIENT_OCCLUSION": None,      # other objects round the point, unless `only_local`
    "MATERIAL_RAYCAST": None,       # a world-space ray; `only_local` along a turning one reads the part
    "SCRIPT": None,                 # OSL reads P and N and can trace(); its source is opaque here
    "NEW_GEOMETRY": ("Position", "Normal", "Tangent", "True Normal"),
    "TEX_COORD": ("Camera", "Window"),          # and Object, from another object (`object`)
    "OBJECT_INFO": ("Location",),
    "CAMERA": ("View Z Depth", "View Distance"),
    # World-space normals and tangents: against a fixed axis, such as up for top dust, they turn
    # with the part.
    "BUMP": ("Normal",), "NORMAL_MAP": ("Normal",), "BEVEL": ("Normal",), "TANGENT": ("Tangent",),
    "VECT_TRANSFORM": None,         # between object space and world or camera space, either way
    "ATTRIBUTE": None,              # an object attribute that names the object's transform
}
TRANSFORM_PROPERTIES = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle",
                        "scale", "matrix_world", "matrix_basis", "matrix_local", "delta_location",
                        "delta_rotation_euler", "delta_rotation_quaternion", "delta_scale")


def reads_world(kind: str, output: str, props: dict, attached=()) -> bool:
    """Whether output `output` of a shader node of type `kind` changes as a rigid part moves.

    `props` holds the node's `only_local`, `object` (a name or None), `convert_from`,
    `convert_to`, `attribute_type` and `attribute_name`, where it has them. Object coordinates
    from an object named in `attached`, the part itself or one that moves rigidly with it
    (`forge.bl.finish.attached_objects`), read only the part."""
    if kind == "AMBIENT_OCCLUSION":
        return not props.get("only_local", False)
    if kind == "TEX_COORD" and output == "Object":
        return bool(props.get("object")) and props["object"] not in attached
    if kind == "VECT_TRANSFORM":
        spaces = {props.get("convert_from"), props.get("convert_to")}
        return "OBJECT" in spaces and bool(spaces & {"WORLD", "CAMERA"})
    if kind == "ATTRIBUTE":
        name = str(props.get("attribute_name") or "")
        return (props.get("attribute_type") == "OBJECT"
                and name.split(".")[0].split("[")[0] in TRANSFORM_PROPERTIES)
    if kind not in WORLD_READS:
        return False
    outputs = WORLD_READS[kind]
    return outputs is None or output in outputs


def _pointer(x):
    return x.as_pointer() if hasattr(x, "as_pointer") else id(x)


def _node_props(node) -> dict:
    target = getattr(node, "object", None) if node.type == "TEX_COORD" else None
    props = {"object": getattr(target, "name", None)}
    for name in ("only_local", "convert_from", "convert_to", "attribute_type", "attribute_name",
                 "space", "vector_type", "direction_type"):
        if hasattr(node, name):
            props[name] = getattr(node, name)
    return props


_index = None
"""Links by the pointer of the input they feed, by tree, while an `_indexed` walk runs."""


def _indexed(walk):
    """`walk` with `links_into` reading each tree's links from an index built once per tree, for
    a walk that changes no tree. Blender's `NodeSocket.links` scans every link in the tree."""
    @functools.wraps(walk)
    def run(*args, **kwargs):
        global _index
        if _index is not None:
            return walk(*args, **kwargs)
        _index = {}
        try:
            return walk(*args, **kwargs)
        finally:
            _index = None
    return run


def links_into(sock):
    """The links into input `sock`, as `sock.links` gives them."""
    if not getattr(sock, "is_linked", True):
        return ()
    tree = getattr(sock, "id_data", None)
    if _index is None or not hasattr(tree, "links"):
        return sock.links
    by = _index.get(_pointer(tree))
    if by is None:
        by = _index[_pointer(tree)] = {}
        for link in tree.links:
            by.setdefault(_pointer(link.to_socket), []).append(link)
        for links in by.values():
            links.sort(key=lambda x: x.multi_input_sort_id, reverse=True)
    return by.get(_pointer(sock), ())


def feeder(sock):
    """The node and output socket that drive input `sock`, past reroutes, or None when nothing
    does. A muted link connects nothing. Takes bpy sockets, or any objects with the same
    attributes."""
    passed = set()
    while True:
        link = next((x for x in links_into(sock) if not getattr(x, "is_muted", False)
                     and getattr(x, "is_valid", True)), None)
        if link is None:
            return None
        node = link.from_node
        if node.type != "REROUTE":
            return node, link.from_socket
        if _pointer(node) in passed:
            return None
        passed.add(_pointer(node))
        sock = node.inputs[0]


# The inputs that bound how far a world read looks at other geometry, in world metres whatever the
# object's scale: occlusion within its Distance, and a ray cast from the shading point along the
# normal for its Length. The ray runs Length times Direction's length from Position, so a fed
# Position or Direction leaves it unbounded (codification-followup-2026-10-14/finish in the
# evidence store). The other reads in WORLD_READS read the part's own pose or the view, and Bevel
# samples only the part itself.
NEIGHBOUR_BOUNDS = {"AMBIENT_OCCLUSION": ("Distance", ()),
                    "MATERIAL_RAYCAST": ("Length", ("Position", "Direction"))}


def neighbour_reach(nodes) -> float:
    """How far from a point the world reads `nodes` look at other geometry, in metres: the largest
    bounding input's value (`NEIGHBOUR_BOUNDS`), 0 when none looks past the part, and inf when
    something feeds a bounding input or a node is an OSL script, which can trace() anywhere."""
    reach = 0.0
    for node in nodes:
        if node.type == "SCRIPT":
            return math.inf
        bound = NEIGHBOUR_BOUNDS.get(node.type)
        if bound is None or getattr(node, "only_local", False):
            continue
        value, fixed = bound
        if any(feeder(node.inputs[name]) is not None for name in (value, *fixed)):
            return math.inf
        reach = max(reach, float(node.inputs[value].default_value))
    return reach


# --- Reads attached to the part ------------------------------------------------------------------
#
# A world position or direction is a world read, but some arithmetic over them reads the part
# alone: the dot product of two normals, a normal carried into the part's own space, or a ray
# cast against the part only along a direction that turns with it. `frame_kind` tells what a
# value does as the part moves rigidly: POINT and DIRECTION move with it as a world point or
# direction does, SCALAR and LOCAL (a vector in the part's own frame, constants included) hold
# still on it, and None follows the world. A consumer whose value holds still is no world read.

SCALAR, LOCAL = "scalar", "local"
INVARIANT = (SCALAR, LOCAL)
REST_POSITION, REST_SWITCH = "rest_position", "add_rest_position_attribute"
"""Blender's attribute of each point's place in the object before shape keys and modifiers, and
the object setting that writes it, which the moving version of a material reads as an object
attribute to choose it over Object coordinates (`forge.bl.materials.wear.Wire.position`)."""
CONSUMERS = ("VECT_MATH", "VECT_TRANSFORM", "MATERIAL_RAYCAST", "AMBIENT_OCCLUSION")
"""Nodes whose output can hold still on the part while world reads feed them (`frame_kind`): a
local occlusion's normal, say, carried from the part's frame to the world."""
ATTACHED_SAMPLERS = ("AMBIENT_OCCLUSION",)
"""Reads of the part's own geometry (`own_read`) that read only the part and whose expected
value is the same in every pose. On a block turning once about a level axis, baked at 96
texels, a local occlusion moved 0.68 mean at 8 node and 16 bake samples and 0.07 at 64 and
128: an unbiased estimate, whose change between poses is sampling noise that samples remove."""
BEVEL_ATTACHED_SAMPLES = 64
"""The fewest samples at which a Bevel normal is attached (`attached_sampler`). Its few samples
lie on a basis that faces the world, so on the same block an 8-sample Bevel moved 5.5 mean and
44.7 p99 at 128 bake samples, and a 64-sample one 0.21 and 2.5."""


def attached_sampler(node) -> bool:
    """Whether a read of the part's own geometry (`own_read`) holds still on the part in every
    pose: a local occlusion (`ATTACHED_SAMPLERS`), or a Bevel of `BEVEL_ATTACHED_SAMPLES` or
    more samples."""
    return node.type in ATTACHED_SAMPLERS or (
        node.type == "BEVEL" and getattr(node, "samples", 0) >= BEVEL_ATTACHED_SAMPLES)


def _kind_of_unlinked(sock) -> str:
    return LOCAL if getattr(sock, "type", "VALUE") in ("VECTOR", "RGBA") else SCALAR


def _source_of(sock, ctx):
    """(node, output, ctx) driving input `sock` inside group nodes `ctx`, past reroutes and
    through groups both ways; `False` when nothing does; None when a group input is met outside
    every group, whose value this walk cannot see."""
    seen = set()
    while True:
        hit = feeder(sock)
        if hit is None:
            return False
        node, out = hit
        key = (_pointer(out), tuple(map(_pointer, ctx)))
        if key in seen:
            return None
        seen.add(key)
        if node.type == "GROUP_INPUT":
            if not ctx:
                return None
            sock, ctx = by_identifier(ctx[-1].inputs, out.identifier), ctx[:-1]
        elif node.type == "GROUP":
            if node.node_tree is None:
                return None
            sock, ctx = group_output_input(node, out), (*ctx, node)
        else:
            return node, out, ctx
        if sock is None:
            return False


def frame_kind(sock, ctx=(), attached=(), own: list | None = None, memo: dict | None = None):
    """What the value feeding input `sock` (inside group nodes `ctx`) does as the part moves:
    POINT, DIRECTION, SCALAR, LOCAL or None (see above). Each read of the part's own geometry
    met is appended to `own`. `attached` names the objects whose Object coordinates read the part
    (`reads_world`)."""
    memo = {} if memo is None else memo
    src = _source_of(sock, tuple(ctx))
    if src is False:
        return _kind_of_unlinked(sock)
    if src is None:
        return None
    return _output_kind(*src, attached, own, memo)


def _output_kind(node, out, ctx, attached, own, memo):
    key = (_pointer(node), out.identifier, tuple(map(_pointer, ctx)))
    if key in memo:
        kind, found = memo[key]
        if own is not None:
            own.extend(n for n in found if n not in own)
        return kind
    found: list = []
    kind = _compute_kind(node, out, ctx, attached, found, memo)
    memo[key] = (kind, found)
    if own is not None:
        own.extend(n for n in found if n not in own)
    return kind


def _compute_kind(node, out, ctx, attached, own, memo):
    t, name = node.type, out.name
    vector_out = getattr(out, "type", "VALUE") in ("VECTOR", "RGBA")

    def of(sock):
        return frame_kind(sock, ctx, attached, own, memo)

    def named(key):
        sock = next((s for s in node.inputs if s.name == key), None)
        return _kind_of_unlinked(sock) if sock is None else of(sock)

    if getattr(node, "mute", False):
        return None
    if t == "NEW_GEOMETRY":
        if name == "Position":
            return POINT
        if name in ("Normal", "True Normal", "Tangent"):
            return DIRECTION
    if t in ("BEVEL", "AMBIENT_OCCLUSION"):
        # A fed normal must turn with the part; an unfed one is the shading normal.
        bound = "Radius" if t == "BEVEL" else "Distance"
        if t == "AMBIENT_OCCLUSION" and not getattr(node, "only_local", False):
            return None
        if named(bound) != SCALAR or (_linked(node, "Normal") and named("Normal") != DIRECTION):
            return None
        own.append(node)
        if t == "BEVEL":
            return DIRECTION if name == "Normal" else None
        return SCALAR if name == "AO" else (LOCAL if named("Color") in INVARIANT else None)
    if t == "MATERIAL_RAYCAST":
        if not getattr(node, "only_local", False):
            return None
        if named("Position") != POINT or named("Direction") != DIRECTION \
                or named("Length") != SCALAR:
            return None
        return {"Hit Position": POINT, "Hit Normal": DIRECTION}.get(name, SCALAR)
    if t == "TEX_COORD":
        if name == "Object":
            target = getattr(getattr(node, "object", None), "name", None)
            return LOCAL if target is None or target in attached else None
        return LOCAL if name in ("Generated", "UV", "Normal") else None
    if t == "VECT_TRANSFORM":
        pair = (getattr(node, "convert_from", None), getattr(node, "convert_to", None))
        point = getattr(node, "vector_type", "VECTOR") == "POINT"
        k = of(node.inputs[0])
        if pair == ("OBJECT", "WORLD"):
            return (POINT if point else DIRECTION) if k == LOCAL else None
        if pair == ("WORLD", "OBJECT"):
            return LOCAL if k == (POINT if point else DIRECTION) else None
        return k if pair[0] == pair[1] else None
    if t == "VECT_MATH":
        op = getattr(node, "operation", "ADD")
        a, b = of(node.inputs[0]), of(node.inputs[1]) if len(node.inputs) > 1 else LOCAL
        pair = {a, b}
        if op == "ADD":
            return (POINT if pair == {POINT, DIRECTION} else DIRECTION if pair == {DIRECTION}
                    else LOCAL if pair <= {LOCAL} else None)
        if op == "SUBTRACT":
            return {(POINT, DIRECTION): POINT, (POINT, POINT): DIRECTION,
                    (DIRECTION, DIRECTION): DIRECTION, (LOCAL, LOCAL): LOCAL}.get((a, b))
        if op == "SCALE":
            return a if a in (DIRECTION, LOCAL) and named("Scale") == SCALAR else None
        if op == "NORMALIZE":
            return a if a in (DIRECTION, LOCAL) else None
        if op == "CROSS_PRODUCT":
            return a if a == b and a in (DIRECTION, LOCAL) else None
        if op == "DOT_PRODUCT":
            return SCALAR if a == b and a in (DIRECTION, LOCAL) else None
        if op == "LENGTH":
            return SCALAR if a in (DIRECTION, LOCAL) else None
        if op == "DISTANCE":
            return SCALAR if a == b and a in (POINT, LOCAL) else None
    if reads_world(t, name, _node_props(node), attached):
        return None
    for s in node.inputs:
        if of(s) not in INVARIANT:
            return None
    return LOCAL if vector_out else SCALAR


def _linked(node, key) -> bool:
    sock = next((s for s in node.inputs if s.name == key), None)
    return sock is not None and feeder(sock) is not None


@_indexed
def world_reads(starts, skip_trees=(), met: list | None = None,
                readers: list | None = None, own: list | None = None,
                attached=()) -> set[str]:
    """`<node type>:<output>` of every world read (`reads_world`) upstream of the sockets `starts`.

    Follows links back through reroutes and into node groups, and leaves a group by its input
    sockets for the group node's own. A group in `skip_trees`, a finish group, is not entered
    through its `Shader` output, which is judged with the group itself, and is
    appended to `met`, when given, each time it is met there. Through any other output it is
    walked as any group is. A muted node passes every input on. Each reading node is appended to
    `readers`, when given, and each read of the part's own geometry (`own_read`), a world read or
    not, to `own`. A shader node's Normal inputs are walked by `normal_reads`, so a Bump or Bevel
    shading normal under Mix or Add shaders is no world read. A start may be a (socket, group
    nodes) pair for a socket inside groups, innermost last. Takes bpy sockets, or any objects
    with the same attributes.

    A consumer (`CONSUMERS`) whose value holds still on the part (`frame_kind`) is not walked:
    what feeds it is read through the part alone. A Bevel normal under it is still listed, as
    `BEVEL:Normal`, unless it is an attached read (`attached_sampler`). `attached` names the
    objects whose Object coordinates read the part (`reads_world`)."""
    skip = {_pointer(t) for t in skip_trees}
    found, seen, memo = set(), set(), {}
    stack = [s if isinstance(s, tuple) else (s, ()) for s in starts]
    while stack:
        sock, groups = stack.pop()
        for link in links_into(sock):
            if getattr(link, "is_muted", False) or not getattr(link, "is_valid", True):
                continue
            node, out = link.from_node, link.from_socket
            key = (_pointer(node), out.identifier, tuple(_pointer(g) for g in groups))
            if key in seen:
                continue
            seen.add(key)
            if node.type == "GROUP":
                tree = node.node_tree
                if tree is None:
                    continue
                if _pointer(tree) in skip and out.name == "Shader":
                    if met is not None:
                        met.append(tree)
                    continue
                inner = next((n for n in tree.nodes
                              if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
                socket = inner and next((s for s in inner.inputs
                                         if s.identifier == out.identifier), None)
                if socket is not None:
                    stack.append((socket, (*groups, node)))
                continue
            if node.type == "GROUP_INPUT":
                if groups:
                    socket = next((s for s in groups[-1].inputs
                                   if s.identifier == out.identifier), None)
                    if socket is not None:
                        stack.append((socket, groups[:-1]))
                continue
            if node.type in CONSUMERS and not getattr(node, "mute", False):
                inside: list = []
                if _output_kind(node, out, groups, attached, inside, memo) in INVARIANT:
                    for n in inside:
                        if not attached_sampler(n):
                            found.add(f"{n.type}:Normal")
                            if readers is not None:
                                readers.append(n)
                        if own is not None and n not in own:
                            own.append(n)
                    continue
                if own_read(node, out) and _output_kind(
                        node, node.outputs["AO"], groups, attached, [], memo) is None:
                    # A local occlusion about a normal or reach that does not hold still on
                    # the part, such as a fixed world axis, looks a different way as it turns.
                    found.add(f"{node.type}:AO")
                    if readers is not None:
                        readers.append(node)
            if node.type != "REROUTE" and not getattr(node, "mute", False) and reads_world(
                    node.type, out.name, _node_props(node), attached):
                found.add(f"{node.type}:{out.name}")
                if readers is not None:
                    readers.append(node)
            if (own is not None and not getattr(node, "mute", False) and own_read(node, out)
                    and node not in own):
                own.append(node)
            if getattr(out, "type", None) == "SHADER":
                # A shader's shading normal turns with the part when a Bump or Bevel feeds it;
                # `normal_reads` walks it, as `forge.bl.finish._shader_paths` does.
                for s in node.inputs:
                    if "Normal" in s.name:
                        found |= normal_reads(s, groups, readers=readers, own=own,
                                              attached=attached)
                    else:
                        stack.append((s, groups))
                continue
            stack.extend((s, groups) for s in node.inputs)
    return found


def _rest_choice(node) -> bool:
    """Whether `node` mixes Object coordinates and rest positions by the object's own setting."""
    if node.type != "MIX" or getattr(node, "data_type", "") != "VECTOR":
        return False
    fed = feeder(node.inputs[0])
    return bool(fed) and (fed[0].type == "ATTRIBUTE"
                          and getattr(fed[0], "attribute_type", "") == "OBJECT"
                          and getattr(fed[0], "attribute_name", "") == REST_SWITCH)


PLACES = (("NEW_GEOMETRY", "Position"), ("MATERIAL_RAYCAST", "Hit Position"))
"""Outputs that give a position in the world."""


@_indexed
def bend_reads(starts, held: bool = False) -> set[str]:
    """`<node type>:<output>` of every read upstream of the sockets `starts` that holds still on a
    rigid part but slides over a surface that bends: a point's place, as Object coordinates, a
    point a transform carries into an object's frame, or a position in the world, the surface's own
    or where a ray lands.

    UV and generated coordinates, mesh attributes and constants stay with the surface. The part's
    own occlusion, Bevel, rays and facing follow its bent shape, and are left out, with the point a
    ray starts from. `held` is
    whether the object carries rest positions, which the moving version then reads in place of
    Object coordinates (`_rest_choice`)."""
    found, seen = set(), set()
    stack = [(s, ()) for s in starts]
    while stack:
        sock, groups = stack.pop()
        for link in links_into(sock):
            if getattr(link, "is_muted", False) or not getattr(link, "is_valid", True):
                continue
            node, out = link.from_node, link.from_socket
            key = (_pointer(node), out.identifier, tuple(_pointer(g) for g in groups))
            if key in seen:
                continue
            seen.add(key)
            mute = getattr(node, "mute", False)
            if node.type == "GROUP" and not mute:
                inner = group_output_input(node, out)
                if inner:
                    stack.append((inner, (*groups, node)))
            elif node.type == "GROUP_INPUT":
                outer = groups and by_identifier(groups[-1].inputs, out.identifier)
                if outer:
                    stack.append((outer, groups[:-1]))
            elif node.type == "TEX_COORD":
                if out.name == "Object":
                    found.add("TEX_COORD:Object")
            elif not mute and (node.type, out.name) in PLACES:
                found.add(f"{node.type}:{out.name}")
            elif node.type == "MATERIAL_RAYCAST" and not mute:
                stack.extend((s, groups) for s in node.inputs if s.name != "Position")
            elif held and not mute and _rest_choice(node):
                stack.append((node.inputs[MIX_AB["VECTOR"][1]], groups))
            elif (node.type == "VECT_TRANSFORM" and not mute and node.convert_to == "OBJECT"
                    and node.convert_from != "OBJECT" and node.vector_type == "POINT"):
                found.add("VECT_TRANSFORM:Vector")
            else:
                stack.extend((s, groups) for s in node.inputs)
    return found


def _turns_with_part(node, output) -> bool:
    """Whether a normal node's output turns with a rigid part, as its geometric normal does:
    Geometry's normals, Bump, Bevel (it samples only its own object) and a tangent- or
    object-space Normal Map."""
    if node.type == "NEW_GEOMETRY":
        return output.name in ("Normal", "True Normal")
    if output.name != "Normal":
        return False
    if node.type == "NORMAL_MAP":
        return getattr(node, "space", "TANGENT") in ("TANGENT", "OBJECT", "BLENDER_OBJECT")
    return node.type in ("BUMP", "BEVEL")


@_indexed
def normal_reads(sock, groups=(), *, readers: list | None = None, own: list | None = None,
                 attached=()) -> set[str]:
    """World reads (`world_reads`) reaching the shading-normal input `sock`.

    A normal that turns with the part (`_turns_with_part`) reaching `sock` unchanged, past
    reroutes and through groups, is not a world read: the shading normal turns with a rigid part
    whatever drives it. Its own normal input is walked the same way and its other inputs as any
    world read. Anything else between that normal and `sock` is walked as `world_reads` walks it.
    `readers`, `own` and `attached` are `world_reads`' and reach each walk it makes; a Bevel
    taken as a normal that turns with the part is still an own read (`own_read`)."""
    def walk(start) -> set[str]:
        return world_reads([start], readers=readers, own=own, attached=attached)

    found = set()
    stack, seen = [(sock, tuple(groups))], set()
    while stack:
        sock, groups = stack.pop()
        if (_pointer(sock), tuple(_pointer(g) for g in groups)) in seen:
            continue
        seen.add((_pointer(sock), tuple(_pointer(g) for g in groups)))
        link = next((x for x in links_into(sock) if not getattr(x, "is_muted", False)
                     and getattr(x, "is_valid", True)), None)
        if link is None:
            continue
        node, out = link.from_node, link.from_socket
        if node.type == "REROUTE":
            stack.append((node.inputs[0], groups))
        elif node.type == "GROUP_INPUT" and groups:
            inner = next((s for s in groups[-1].inputs if s.identifier == out.identifier), None)
            if inner is not None:
                stack.append((inner, groups[:-1]))
        elif node.type == "GROUP" and node.node_tree is not None:
            gout = next((n for n in node.node_tree.nodes
                         if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
            inner = gout and next((s for s in gout.inputs if s.identifier == out.identifier),
                                  None)
            if inner is not None:
                stack.append((inner, (*groups, node)))
        elif not getattr(node, "mute", False) and _turns_with_part(node, out):
            if own is not None and own_read(node, out) and node not in own:
                own.append(node)
            for s in node.inputs:
                if s.name == "Normal":
                    stack.append((s, groups))
                else:
                    found |= walk((s, groups))
        else:
            found |= walk((sock, groups))
    return found


def loop_of(spec) -> tuple[int, int]:
    """A spec's rest frame and its loop's length in source frames: `source_frame_range`, else
    frames 0 to `frames` - 1."""
    if spec.source_frame_range is not None:
        start, end = spec.source_frame_range
        return start, end - start + 1
    return 0, max(1, spec.frames)


def scan_step(loop: int) -> int:
    """Frames between scanned frames: a sixteenth of the loop, at least 1."""
    return max(1, loop // 16)


def scan_frames(rest: int, loop: int) -> range:
    """The frames motion is read at: every sixteenth of the loop after rest (4, 8 ... 60 of 64)."""
    step = scan_step(loop)
    return range(rest + step, rest + loop, step)


def pick_frames(travel: dict[str, np.ndarray], frames, pick: int) -> tuple[int, ...]:
    """The `pick` frames that together carry each part's motion furthest.

    `travel` maps a part to its largest corner travel from rest at each of `frames`. Each part's
    travel is scaled to its own peak, and frames are taken greedily, each adding the most coverage
    summed over the parts."""
    if not travel:
        return ()
    share = np.array([t / t.max() for t in travel.values()])
    picked, covered = [], np.zeros(len(share))
    for _ in range(pick):
        gain = np.maximum(share, covered[:, None]).sum(0)
        best = int(gain.argmax())
        picked.append(frames[best])
        covered = np.maximum(covered, share[:, best])
    return tuple(sorted(set(picked)))


# --- Why a part is refused (BRIEF C6) -------------------------------------------------------------
#
# Production certifies a moving part's finish by what it reads: every read holds still on the part,
# and on its surface where the part bends. A part it cannot certify is refused with a reason from
# REASONS. Nothing is baked, and a baked texture does not pass.


BAKED = "baked"
"""No `FINISH_ALLOW` entry can allow it."""
NOT_PINNED = "not-pinned"
DIRECT_READ = "direct-read"
DEFORMS = "deforms"
TOPOLOGY = "topology"
ANIMATED_MATERIAL = "animated-material"
SHADER_PATH = "shader-path"
"""Reported as `shader-path:<input>`, naming the shader input besides colour, roughness and metal."""

REASONS = {
    BAKED: "it carries a texture bake from before Forge 0.6; take it off with forge.bl.unbake.unbake, then pin the part",
    NOT_PINNED: "its finish reads the world, so it slides as the part moves; pin it to the part",
    DIRECT_READ: "a material outside a finish group reads the world; pin it to the part",
    DEFORMS: "it bends or stretches under a pattern that is not attached to its surface, or its scale changes; use the moving version and call wear.hold_rest on it",
    TOPOLOGY: "its evaluated topology changes",
    ANIMATED_MATERIAL: "a material or image it reads is animated",
    SHADER_PATH: "a shader input besides colour, roughness and metal reads the world",
}
RETIRED = {"not-baked": NOT_PINNED, **dict.fromkeys((
    "stale", "animated-uv", "animated-selector", "live-faces", "atlas-hole", "coverage",
    "overlapping-islands"))}
"""Reasons from before 0.6, when a rest bake passed, that a `FINISH_ALLOW` entry may still name: to
what each now means, None where only a bake gave it."""


def reason_kind(reason: str) -> str:
    """The REASONS key of `reason`: `shader-path:Normal` is a SHADER_PATH."""
    return reason.split(":", 1)[0]


def fix(reasons) -> str:
    """The one thing to do first about a part refused for `reasons`."""
    kinds = {reason_kind(r) for r in reasons}
    if BAKED in kinds:
        return ("take the old texture bake off with forge.bl.unbake.unbake, then pin the part "
                "(technique-machine-grime.md, Moving parts)")
    if kinds == {DEFORMS}:
        return ("use the moving version of its material and call wear.hold_rest on it; a part "
                "whose scale changes needs a FINISH_ALLOW entry "
                "(technique-machine-grime.md, Moving parts)")
    if TOPOLOGY in kinds:
        return ("keep its vertex count the same through the loop, or name it in FINISH_ALLOW if "
                "its look must change")
    return ("use the moving version of its material, wear.localize, or pin.pin_parts for a group "
            "no builder made (technique-machine-grime.md, Moving parts)")


def exceptions(entries, refused: dict) -> tuple[dict, list]:
    """The parts of `refused` ({part: reasons}) that a build's `FINISH_ALLOW` `entries` allow, each
    with why, and the entries that match no refused part.

    An entry is (part name pattern, reason kinds, one line of reason), its kinds one key of
    `REASONS` or several. A part is allowed when its entries cover every reason it is refused for.
    Raises ValueError for a malformed entry."""
    rows = []
    for e in entries:
        if (not isinstance(e, (tuple, list)) or len(e) != 3
                or not str(e[0]).strip() or not str(e[2]).strip()):
            raise ValueError(f"FINISH_ALLOW entry {e!r} needs (part name pattern, reason kinds, "
                             "reason) and none may be blank")
        kinds = {e[1]} if isinstance(e[1], str) else set(e[1])
        if not kinds or kinds - (set(REASONS) - {BAKED}) - set(RETIRED):
            raise ValueError(f"FINISH_ALLOW entry {e!r} names no reason kind a build can allow; use "
                             f"{', '.join(k for k in REASONS if k != BAKED)}")
        rows.append((e, {RETIRED.get(k, k) for k in kinds} - {None}))
    allowed, used = {}, set()
    for part, reasons in refused.items():
        need = {reason_kind(r) for r in reasons}
        hits = [i for i, (e, kinds) in enumerate(rows)
                if fnmatchcase(part, e[0]) and kinds & need]
        used.update(hits)
        if hits and need <= set().union(*(rows[i][1] for i in hits)):
            allowed[part] = [rows[i][0][2] for i in hits]
    return allowed, [e for i, (e, _) in enumerate(rows) if i not in used]


# --- Node trees ----------------------------------------------------------------------------------

POINT, DIRECTION = "point", "direction"
MIX_AB = {"FLOAT": (2, 3), "VECTOR": (4, 5), "RGBA": (6, 7)}
"""ShaderNodeMix's A and B input indices by `data_type`."""
MIX_OUT = {"FLOAT": 0, "VECTOR": 1, "RGBA": 2}


def own_read(node, out) -> bool:
    """Whether output `out` of `node` samples the part's own geometry round the point: a Bevel
    normal or a local occlusion. Its expected value turns with a rigid part; its samples do not."""
    return ((node.type == "BEVEL" and out.name == "Normal")
            or (node.type == "AMBIENT_OCCLUSION" and getattr(node, "only_local", False)))


def by_identifier(sockets, identifier):
    return next((s for s in sockets if s.identifier == identifier), None)


def group_output_input(node, out):
    """The input of group node `node`'s active Group Output that drives its output `out`."""
    tree = node.node_tree
    gout = tree and next((n for n in tree.nodes
                          if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
    return gout and by_identifier(gout.inputs, out.identifier)


def srgb(linear: np.ndarray) -> np.ndarray:
    """Linear colour encoded as sRGB, for an 8-bit image Blender decodes as sRGB."""
    lin = np.clip(linear, 0.0, 1.0)
    return np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)

"""The numbers behind a moving part's finish holding still on it (`forge.bl.finish` bakes).

A procedural finish that reads the scene as rendered, through occlusion, a ray cast up to the lip
above, or each point's height and facing, changes on a part as the part or a neighbour moves, so
its grime slides over the metal while every geometric and loop check passes. The checks bake each
moving part's finish to UVs of its own at the rest frame and at later frames, and measure the
change of each texel both bakes cover as its largest channel difference in 0 to 255 levels:

- texture swim: the shaded albedo, red, green and blue, at every sixteenth of the loop
  (`scan_step`) or at every frame;
- wear hold: colour value, roughness and metal at every scan frame, or at the two frames that
  carry the loop's motion furthest (`pick_frames`) for a quicker look that supports no
  acceptance.

A part fails when the mean of that change passes the check's mean limit or its 99th percentile
passes the p99 limit.

A part is checked when it moves and the surface of one of its materials takes a finish group's
shader or reads the world directly, outside a finish group, into the inputs the checks bake
(`world_reads`, `WORLD_READS`). A read built from the world that still holds still on the part,
such as a ray cast at the part alone along its own axis, is no world read (`frame_kind`).

Standard library and numpy only, so tests import it as Blender does.
"""

from __future__ import annotations

import functools
import math

import numpy as np
import hashlib
import heapq
from pathlib import Path

CHECKER_FILES = ('forge/bl/finish.py', 'forge/finish.py', 'scripts/finish_check.py')


def check_identity(root, source) -> dict:
    """Capture the saved source and native checker inputs before and after a run."""
    def sha(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()
    source = Path(source).resolve()
    return {'source': str(source), 'source_sha256': sha(source),
            'checker_sha256': {name: sha(Path(root) / name) for name in CHECKER_FILES}}


def keyed_samples(parts, rest, compared, keyed_out) -> dict | None:
    """Each part's frames of `compared` that hold a sample, given the (part, frame) pairs a check
    recorded as keyed out of the render, or None when a pair is not one of the check's own.

    A part holds no sample where keys hide it. A part keyed out at `rest` compares with the first
    frame it shows at, so that frame holds no sample either. A part no frame samples is left
    out."""
    frames, pairs = (rest, *compared), set()
    for pair in keyed_out:
        if (not isinstance(pair, (list, tuple)) or len(pair) != 2 or pair[0] not in parts
                or type(pair[1]) is not int or pair[1] not in frames or tuple(pair) in pairs):
            return None
        pairs.add(tuple(pair))
    out = {}
    for p in parts:
        shown = [f for f in compared if (p, f) not in pairs]
        if (p, rest) in pairs:
            shown = shown[1:]
        if shown:
            out[p] = shown
    return out


def report_errors(report, root, source, parts, rest, loop, stride, *, require_source_path=False):
    """Reject stale, incomplete or differently scoped native finish evidence.

    A part keyed out of the render at a frame holds no sample there (`keyed_samples`). The pairs
    each check records must name its own parts and frames, both checks must agree on the frames
    they share, and the swim rows, when the report keeps them, must be exactly the samples left."""
    errors = []
    current = check_identity(root, source)
    before, after = report.get('identity', {}), report.get('identity_after', {})
    if before != after:
        errors.append('Source or checker changed during the native check.')
    if (before.get('source_sha256') != current['source_sha256']
            or before.get('checker_sha256') != current['checker_sha256']):
        errors.append('Native source/checker identities do not match current inputs.')
    survey = report.get('survey', {})
    if require_source_path and (before.get('source') != current['source']
            or str(Path(survey.get('source', '')).resolve()) != current['source']):
        errors.append('Native report was run on a different source path.')
    names = sorted(parts)
    wear_frames = survey.get('wear_frames', [])
    if (survey.get('rest') != rest or survey.get('loop') != loop
            or survey.get('stride') != stride or survey.get('part_names') != names
            or survey.get('moving_parts') != len(names)
            or len(wear_frames) < 2 or wear_frames[0] != rest
            or not set(wear_frames[1:]).issubset(scan_frames(rest, loop))):
        errors.append('Native survey does not cover the required loop and moving parts.')
    keyed = {}
    for name, limits, frames in (
            ('texture_swim', (SWIM_MEAN, SWIM_P99), list(swim_frames(rest, loop, stride))),
            ('wear_hold', (WEAR_MEAN, WEAR_P99), wear_frames)):
        result = report.get('results', {}).get(name, {})
        measured = result.get('measurements', {})
        compared_frames = frames[1:] if name == 'wear_hold' else frames
        samples = keyed_samples(names, rest, compared_frames, measured.get('keyed_out', []))
        if samples is None:
            errors.append(name + ' records keyed-out samples outside its parts and frames.')
            continue
        keyed[name] = ({rest, *compared_frames}, {tuple(p) for p in measured.get('keyed_out', [])})
        if (result.get('status') != 'PASS' or measured.get('frames') != frames
                or measured.get('moving_parts') != len(names)
                or measured.get('measured_parts') != sorted(samples)
                or measured.get('sample_count') != sum(len(s) for s in samples.values())
                or measured.get('limits') != {'mean': limits[0], 'p99': limits[1]}
                or measured.get('failures') != {} or measured.get('unbaked') != []):
            errors.append(name + ' does not contain a complete passing measurement.')
        rows = report.get('swim_rows')
        if name == 'texture_swim' and rows is not None and (
                len(rows) != measured.get('sample_count')
                or {(r[0], r[1]) for r in rows} != {(p, f) for p, s in samples.items() for f in s}):
            errors.append('texture_swim rows are not the samples it reports.')
    if len(keyed) == 2:
        (swim_at, swim_off), (wear_at, wear_off) = keyed['texture_swim'], keyed['wear_hold']
        shared = swim_at & wear_at
        if {p for p in swim_off if p[1] in shared} != {p for p in wear_off if p[1] in shared}:
            errors.append('The checks disagree on which parts the render keys out.')
    return errors

# Limits in 0-255 levels, from the contact chamber: v6 bakes every moving part's finish at rest,
# and on v5 wear hold failed 126 of the 152 moving parts (docs/evidence/contact-chamber-v6).
# Wear hold: v6 largest 0.23 / 6.5; v5's least failure 1.66 / 14.2.
WEAR_MEAN, WEAR_P99 = 1.5, 24.0
# Texture swim at every fourth frame (store:_workspace/evidence/codification-2026-10-11/finish):
# v6 largest 0.28 / 4.1 (0.30 / 4.6 with ten parts at every frame); v5's 126 from 0.56 mean.
# The mean limit sits between the two. They also fail 17 v5 parts wear hold passed: the disc and
# its 8 hoppers, worst at frame 60, and 8 arm parts.
SWIM_MEAN, SWIM_P99 = 0.4, 8.0

COVERED = 0.5          # a texel with alpha over this was baked
MIN_COVER = 20         # a part covering under 1/20 of its image did not bake


# --- What a material reads of the world ----------------------------------------------------------

# The surface's Principled BSDF inputs the checks bake: texture swim the colour, wear hold the
# colour's value, the roughness and the metal.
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
# Path). A check bake looks straight down the normal (bake `view_from` ABOVE_SURFACE), so the view
# reads bake the same at every frame and no check could fail on them.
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


def kept_box(lo, hi, reach: float, rise: float, far: float) -> tuple[np.ndarray, np.ndarray]:
    """The box about a neighbourhood's bounds `lo` to `hi` outside which the checks hide the scene
    while it bakes: `reach` round and `rise` above for its finish groups, and `far`, its direct
    readers' `neighbour_reach`, every way. An unbounded `far` keeps the whole scene."""
    side, up = max(reach, far), max(rise, far)
    return np.asarray(lo, float) - side, np.asarray(hi, float) + (side, side, up)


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
CONSUMERS = ("VECT_MATH", "VECT_TRANSFORM", "MATERIAL_RAYCAST", "AMBIENT_OCCLUSION")
"""Nodes whose output can hold still on the part while world reads feed them (`frame_kind`): a
local occlusion's normal, say, carried from the part's frame to the world."""
ATTACHED_SAMPLERS = ("AMBIENT_OCCLUSION",)
"""Reads of the part's own geometry (`own_read`) that read only the part and whose expected
value is the same in every pose. On a block turning once about a level axis, wear hold at
96 texels moved a local occlusion 0.68 mean at 8 node and 16 bake samples and 0.07 at 64 and
128: an unbiased estimate, whose change between poses is sampling noise that samples remove."""
BEVEL_ATTACHED_SAMPLES = 64
"""The fewest samples at which a Bevel normal is attached (`attached_sampler`). Its few samples
lie on a basis that faces the world, so on the same block an 8-sample Bevel moved 5.5 mean and
44.7 p99 at 128 bake samples, and a 64-sample one 0.21 and 2.5 (`FINE_CHECK_SAMPLES`)."""
FINE_CHECK_SAMPLES = 128
"""The bake samples the hold checks give a part that reads an attached Bevel: at 16, the
64-sample Bevel above moved 0.78 mean and 10.0 p99, past the swim limit, from bake noise."""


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
    through its `Shader` output, the branch its own bake measures with all that feeds it, and is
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
    world read; a turned splice's live side and the normal it bends with are walked as that
    normal and the rest as any world read. Anything else between that normal and `sock` is walked as `world_reads` walks it.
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
        elif _turned(node):
            stack.append((node.inputs[MIX_AB["VECTOR"][0]], groups))
            for s, _, mode in _read_inputs(node, groups):
                if mode == TURNING:
                    stack.append((s, groups))
                else:
                    found |= walk((s, groups))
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


def swim_frames(rest: int, loop: int, stride: int = 1) -> range:
    """Every `stride`th frame of the loop after rest."""
    return range(rest + stride, rest + loop, stride)


def change(a: np.ndarray, b: np.ndarray) -> tuple[float, float] | None:
    """Mean and 99th percentile, in 0-255 levels, of each texel's largest colour channel change
    between two RGBA bakes of shape (n, 4), over the texels both cover; None when they share none."""
    both = (a[:, 3] > COVERED) & (b[:, 3] > COVERED)
    if not both.any():
        return None
    d = np.abs(a[both, :3] - b[both, :3]).max(axis=1) * 255
    return round(float(d.mean()), 2), round(float(np.percentile(d, 99)), 1)


def baked(a: np.ndarray, size: int) -> bool:
    """Whether an RGBA bake of a `size` square image covers enough texels to measure."""
    return int((a[:, 3] > COVERED).sum()) >= size * size // MIN_COVER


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


def worst_by_mean(rows) -> dict[str, tuple[float, float, int]]:
    """Each part's row with the largest mean change: `rows` is (part, frame, mean, p99) in bake
    order, and a tie keeps the earlier row."""
    worst: dict[str, tuple[float, float, int]] = {}
    for name, frame, mean, p99 in rows:
        if name not in worst or mean > worst[name][0]:
            worst[name] = (mean, p99, frame)
    return worst


def worst_by_limit(rows, mean_limit: float, p99_limit: float) -> dict[str, tuple[float, float, int]]:
    """Each part's row nearest failing, or furthest past it: the largest of mean over its limit
    and p99 over its limit. A tie keeps the earlier row."""
    worst: dict[str, tuple[float, float, int]] = {}
    score: dict[str, float] = {}
    for name, frame, mean, p99 in rows:
        s = max(mean / mean_limit, p99 / p99_limit)
        if name not in worst or s > score[name]:
            worst[name], score[name] = (mean, p99, frame), s
    return worst


def failures(worst: dict[str, tuple[float, float, int]], mean_limit: float,
             p99_limit: float) -> dict[str, tuple[float, float, int]]:
    """The parts whose row passes either limit, by name."""
    return {n: v for n, v in sorted(worst.items()) if v[0] > mean_limit or v[1] > p99_limit}


def largest(worst: dict[str, tuple[float, float, int]], count: int = 16) -> dict[str, tuple[float, float, int]]:
    """The `count` parts with the largest mean change, largest first; a tie keeps bake order."""
    return dict(sorted(worst.items(), key=lambda kv: -kv[1][0])[:count])


def order(turn: np.ndarray, limit: int = 48, tol: float = 1e-3) -> int | None:
    """The fewest loops after which a part turned by `turn` each loop is back in place, or None."""
    return next((m for m in range(1, limit + 1)
                 if np.abs(np.linalg.matrix_power(turn, m) - np.eye(4)).max() < tol), None)


def dilate(have: np.ndarray, values: dict[str, np.ndarray], depth: int) -> np.ndarray:
    """Grow baked texels `depth` texels into the empty ones round them, in place.

    `have` is the (res, res) baked mask and each value a (res, res, 3) image. Each empty texel next
    to a baked one takes the mean of its baked neighbours across and up, one ring per step. Returns
    the grown mask."""
    res = have.shape[0]
    grid = have.copy()
    for _ in range(depth):
        acc = {k: np.zeros((res, res, 3), np.float32) for k in values}
        n = np.zeros((res, res), np.float32)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            src = np.zeros_like(grid)
            to = (slice(max(dy, 0), res + min(dy, 0)), slice(max(dx, 0), res + min(dx, 0)))
            frm = (slice(max(-dy, 0), res + min(-dy, 0)), slice(max(-dx, 0), res + min(-dx, 0)))
            src[to] = grid[frm]
            n += src
            for k, v in values.items():
                shifted = np.zeros_like(v)
                shifted[to] = v[frm]
                acc[k] += shifted * src[..., None]
        grow = ~grid & (n > 0)
        for k, v in values.items():
            v[grow] = acc[k][grow] / n[grow][:, None]
        grid = grid | grow
    return grid


def srgb(linear: np.ndarray) -> np.ndarray:
    """Linear colour encoded as sRGB, for an 8-bit image Blender decodes as sRGB."""
    lin = np.clip(linear, 0.0, 1.0)
    return np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)


# --- The certified rest bake (BRIEF C6) ----------------------------------------------------------
#
# Production certifies a moving part's baked finish without baking: the part moves rigidly, its
# evaluated mesh, UVs and selector stay put, every face reads the atlas, every filter tap a face
# can take lands on a finished texel, no other face's island shares its texels, no world read
# reaches a measured input except through the bake's splices, and nothing the bake read has
# changed since. A part it cannot certify is refused with a reason from REASONS.

BAKE_VERSION = 5
"""Bumped whenever `forge.bl.finish.bake_world_reads` changes what it bakes or writes, which
stales every earlier bake."""
PROVENANCE = "forge_rest_bake"
"""The scene property holding the bake's provenance, JSON written by `bake_world_reads`."""

NOT_BAKED = "not-baked"
STALE = "stale"
DIRECT_READ = "direct-read"
DEFORMS = "deforms"
TOPOLOGY = "topology"
ANIMATED_UV = "animated-uv"
ANIMATED_SELECTOR = "animated-selector"
ANIMATED_MATERIAL = "animated-material"
LIVE_FACES = "live-faces"
ATLAS_HOLE = "atlas-hole"
COVERAGE = "coverage"
OVERLAP = "overlapping-islands"
SHADER_PATH = "shader-path"
"""Reported as `shader-path:<input>`, naming the shader input the bake does not replace."""

REASONS = {
    NOT_BAKED: "its finish reads the world with no rest bake; pin it with wear.localize or bake it at rest",
    STALE: "a bake input changed since the bake",
    DIRECT_READ: "a material outside a finish group reads the world with no rest bake; pin it to the part or bake it at rest",
    DEFORMS: "its evaluated vertices move on the part",
    TOPOLOGY: "its evaluated topology changes",
    ANIMATED_UV: "its baked UVs change",
    ANIMATED_SELECTOR: "which faces read the atlas changes",
    ANIMATED_MATERIAL: "a material or image it reads is animated",
    LIVE_FACES: "faces keep the live finish",
    ATLAS_HOLE: "a texel inside a face was never baked",
    COVERAGE: "a face's filter footprint reaches an unfinished texel",
    OVERLAP: "another island shares its texels at a point over a texel away",
    SHADER_PATH: "a shader input the bake does not replace reads the world",
}

BAKED_CHANNELS = ("color", "roughness", "metallic")
"""The inputs whose world reads the rest bake replaces, and what texture swim (colour) and wear
hold (roughness and metal) measure."""


def reason_kind(reason: str) -> str:
    """The REASONS key of `reason`: `shader-path:Normal` is a SHADER_PATH."""
    return reason.split(":", 1)[0]


def channels_needed(reason: str) -> tuple[str, ...]:
    """The channels an expert measurement must cover to clear `reason`. A shader path needs the
    input it names, which no expert measurement takes, so it cannot be cleared."""
    if reason_kind(reason) == SHADER_PATH:
        return (reason.split(":", 1)[1].lower(),)
    return BAKED_CHANNELS


DEEP = 0.01
"""Texels: a texel centre this close to a triangle edge can fall either way under the bake's
rasterization, so only one further inside counts as a hole or a shared texel."""
FLAT = 1e-6
"""Texels squared: twice the area under which a triangle in the atlas is a point or a line. A
modifier's copy of a face the bake snapped to one texel centre keeps about 1e-4 texel of float
noise."""
SAME_UV = 1e-5
"""UV units, 0.02 texel at 2048: corners closer than this are one corner. A copy's evaluated UVs
can differ from its original's in the last float bits, and differently from run to run."""
BATCH = 2_000_000


def _cross(ax, ay, bx, by):
    return ax * by - ay * bx


def _expand(lo_i, hi_i, lo_j, hi_j):
    """Every (triangle, i, j) with i and j inside each triangle's inclusive index ranges."""
    w = np.maximum(hi_i - lo_i + 1, 0)
    h = np.maximum(hi_j - lo_j + 1, 0)
    n = w * h
    t = np.repeat(np.arange(len(n)), n)
    k = np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)
    return t, lo_i[t] + k % np.maximum(w[t], 1), lo_j[t] + k // np.maximum(w[t], 1)


def _batches(cost):
    """Index runs over `cost` whose summed cost stays within BATCH, at least one item each."""
    run = np.cumsum(cost)
    start = 0
    while start < len(cost):
        base = run[start - 1] if start else 0
        stop = max(int(np.searchsorted(run, base + BATCH, side="right")), start + 1)
        yield np.arange(start, stop)
        start = stop


def _area2(A, B, C):
    return _cross(B[:, 0] - A[:, 0], B[:, 1] - A[:, 1], C[:, 0] - A[:, 0], C[:, 1] - A[:, 1])


def safe_cells(covered: np.ndarray) -> np.ndarray:
    """Which bilinear cells read only finished texels, for a (size, size) `covered` mask.

    Cell (i, j), stored at [j + 1, i + 1] for i and j from -1 to size - 1, is the open square
    between texel centres (i + 0.5, j + 0.5) and (i + 1.5, j + 1.5) in texel units. A Linear,
    EXTEND lookup there weighs texels i and i + 1 by j and j + 1, clamped to the image."""
    size = covered.shape[0]
    idx = np.clip(np.arange(-1, size + 1), 0, size - 1)
    c = covered[np.ix_(idx, idx)]
    return c[:-1, :-1] & c[:-1, 1:] & c[1:, :-1] & c[1:, 1:]


def footprint_faults(A, B, C, safe: np.ndarray) -> np.ndarray:
    """Per triangle (texel-unit corners A, B, C), whether any point of it lies in a bilinear cell
    that is not `safe` (`safe_cells`): a lookup there gives an unfinished texel a weight above 0.

    Exact, not sampled: a cell counts when its open square meets the triangle, by the separating
    axes of a triangle and a box. A triangle of no area in the atlas (`FLAT`) is
    `degenerate_faults`'s."""
    T = len(A)
    out = np.zeros(T, bool)
    size = safe.shape[0] - 1
    area = _area2(A, B, C)
    xs, ys = np.stack([A[:, 0], B[:, 0], C[:, 0]], 1), np.stack([A[:, 1], B[:, 1], C[:, 1]], 1)
    lo_i = np.clip(np.floor(xs.min(1) - 1.5).astype(np.int64) + 1, -1, size - 1)
    hi_i = np.clip(np.ceil(xs.max(1) - 0.5).astype(np.int64) - 1, -1, size - 1)
    lo_j = np.clip(np.floor(ys.min(1) - 1.5).astype(np.int64) + 1, -1, size - 1)
    hi_j = np.clip(np.ceil(ys.max(1) - 0.5).astype(np.int64) - 1, -1, size - 1)
    live = np.flatnonzero(np.abs(area) > FLAT)
    cost = (np.maximum(hi_i - lo_i + 1, 0) * np.maximum(hi_j - lo_j + 1, 0))[live]
    for run in _batches(cost):
        idx = live[run]
        t, i, j = _expand(lo_i[idx], hi_i[idx], lo_j[idx], hi_j[idx])
        bad = ~safe[j + 1, i + 1]
        t, i, j = t[bad], i[bad], j[bad]
        x0, y0 = i + 0.5, j + 0.5
        sg = np.sign(area[idx])[t]
        meets = np.ones(len(t), bool)
        for p, q in ((0, 1), (1, 2), (2, 0)):
            px, py = xs[idx, p][t], ys[idx, p][t]
            ex, ey = xs[idx, q][t] - px, ys[idx, q][t] - py
            # The box corner furthest into the edge's inner side.
            cx = np.where(sg * -ey > 0, x0 + 1, x0)
            cy = np.where(sg * ex > 0, y0 + 1, y0)
            meets &= sg * _cross(ex, ey, cx - px, cy - py) > 0
        out[idx[np.unique(t[meets])]] = True
    return out


def degenerate_faults(A, B, C, covered: np.ndarray, tol: float = 1e-3) -> np.ndarray:
    """Per triangle of no area in the atlas (`FLAT`; texel-unit corners A, B, C), whether a Linear,
    EXTEND lookup anywhere in its corners' box gives a texel `covered` leaves unfinished a weight
    over `tol`; False for a triangle with area, which `footprint_faults` takes.

    Cycles still shades such a triangle where it has area on the mesh, and reads the atlas at its
    UVs: a face the bake snaps to one texel centre reads that texel alone."""
    size = covered.shape[0]
    out = np.zeros(len(A), bool)
    xs, ys = np.stack([A[:, 0], B[:, 0], C[:, 0]], 1), np.stack([A[:, 1], B[:, 1], C[:, 1]], 1)
    for t in np.flatnonzero(np.abs(_area2(A, B, C)) <= FLAT):
        # Texel k weighs a point x over `tol` when |x - (k + 0.5)| < 1 - tol.
        i0, i1 = (int(np.clip(v, 0, size - 1)) for v in
                  (np.floor(xs[t].min() - 1.5 + tol) + 1, np.ceil(xs[t].max() + 0.5 - tol) - 1))
        j0, j1 = (int(np.clip(v, 0, size - 1)) for v in
                  (np.floor(ys[t].min() - 1.5 + tol) + 1, np.ceil(ys[t].max() + 0.5 - tol) - 1))
        out[t] = not covered[j0:j1 + 1, i0:i1 + 1].all()
    return out


def _inside_centres(A, B, C, size: int, depth: float):
    """Every (triangle, i, j) whose texel centre lies inside the triangle further than `depth`
    texels from each edge, over triangles with area."""
    area = _area2(A, B, C)
    xs, ys = np.stack([A[:, 0], B[:, 0], C[:, 0]], 1), np.stack([A[:, 1], B[:, 1], C[:, 1]], 1)
    lo_i = np.clip(np.ceil(xs.min(1) - 0.5), 0, size - 1).astype(np.int64)
    hi_i = np.clip(np.floor(xs.max(1) - 0.5), 0, size - 1).astype(np.int64)
    lo_j = np.clip(np.ceil(ys.min(1) - 0.5), 0, size - 1).astype(np.int64)
    hi_j = np.clip(np.floor(ys.max(1) - 0.5), 0, size - 1).astype(np.int64)
    live = np.flatnonzero(np.abs(area) > 1e-12)
    cost = (np.maximum(hi_i - lo_i + 1, 0) * np.maximum(hi_j - lo_j + 1, 0))[live]
    for run in _batches(cost):
        idx = live[run]
        t, i, j = _expand(lo_i[idx], hi_i[idx], lo_j[idx], hi_j[idx])
        px, py, sg = i + 0.5, j + 0.5, np.sign(area[idx])[t]
        keep = np.ones(len(t), bool)
        for p, q in ((0, 1), (1, 2), (2, 0)):
            ax, ay = xs[idx, p][t], ys[idx, p][t]
            ex, ey = xs[idx, q][t] - ax, ys[idx, q][t] - ay
            keep &= sg * _cross(ex, ey, px - ax, py - ay) > depth * np.hypot(ex, ey)
        yield idx[t[keep]], i[keep], j[keep]


def holes(A, B, C, have: np.ndarray, depth: float = DEEP) -> np.ndarray:
    """Per triangle, whether a texel centre further than `depth` inside it was never baked
    (`have` false): an atlas hole the margin's dilation filled with a neighbour's value."""
    out = np.zeros(len(A), bool)
    for t, i, j in _inside_centres(A, B, C, have.shape[0], depth):
        out[np.unique(t[~have[j, i]])] = True
    return out


def overlaps(A, B, C, island: np.ndarray, size: int, depth: float = DEEP, world=None,
             reach: float = 0.0) -> np.ndarray:
    """Per triangle, whether a texel centre further than `depth` inside it is also inside a
    triangle of another island. `island` labels each triangle; faces an indexing set's turn
    carries onto each other read one face's texels by design and share a label. With `world`,
    each triangle's corners at rest, (T, 3, 3), a shared texel counts only where two islands'
    points at its centre lie further apart than `reach`: nearer, as where a modifier folds a
    face's bevel back over it, the texel holds what the filter blends there anyway."""
    texel, label, tri = [], [], []
    for t, i, j in _inside_centres(A, B, C, size, depth):
        texel.append(j * size + i)
        label.append(island[t])
        tri.append(t)
    out = np.zeros(len(A), bool)
    if not texel:
        return out
    texel, label, tri = (np.concatenate(x) for x in (texel, label, tri))
    pairs = np.unique(np.stack([texel, label], 1), axis=0)
    repeat = pairs[1:, 0] == pairs[:-1, 0]
    shared = pairs[:, 0][np.r_[repeat, False] | np.r_[False, repeat]]
    hit = np.flatnonzero(np.isin(texel, shared))
    if world is None:
        out[np.unique(tri[hit])] = True
        return out
    t, lab, at = tri[hit], label[hit], texel[hit]
    px, py = at % size + 0.5, at // size + 0.5
    a, b, c = A[t], B[t], C[t]
    area = _area2(a, b, c)
    wb = _cross(px - a[:, 0], py - a[:, 1], c[:, 0] - a[:, 0], c[:, 1] - a[:, 1]) / area
    wc = _cross(b[:, 0] - a[:, 0], b[:, 1] - a[:, 1], px - a[:, 0], py - a[:, 1]) / area
    w = np.asarray(world, float)[t]
    point = (1 - wb - wc)[:, None] * w[:, 0] + wb[:, None] * w[:, 1] + wc[:, None] * w[:, 2]
    order = np.argsort(at, kind="stable")
    for g in np.split(order, np.flatnonzero(np.diff(at[order])) + 1):
        far = ((lab[g][:, None] != lab[g][None])
               & (np.linalg.norm(point[g][:, None] - point[g][None], axis=2) > reach))
        out[t[g][far.any(1)]] = True
    return out


def _same_corners(a: np.ndarray, b: np.ndarray, tol: float) -> bool:
    """Whether corner sets `a` and `b` match, each corner within `tol` of one of the other's."""
    d = np.abs(a[:, None, :] - b[None, :, :]).max(2)
    return bool(d.min(1).max() <= tol and d.min(0).max() <= tol)


def islands(uv_faces, tol: float = SAME_UV) -> np.ndarray:
    """A label per face from its corner UVs as a set: faces an indexing set's turn copies onto one
    face's texels get that face's corners, each within `tol`, and its label. A face is matched
    against the first face of each label whose corner centroid is within a cell of its own, so a
    rounding step cannot split a copy from its original."""
    cell = 4 * tol
    firsts: dict[tuple, list] = {}
    out = np.empty(len(uv_faces), np.int64)
    count = 0
    for k, f in enumerate(uv_faces):
        c = np.asarray(f, np.float64).reshape(-1, 2)
        gx, gy = (int(x) for x in np.floor(c.mean(0) / cell))
        near = (first for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                for first in firsts.get((len(c), gx + dx, gy + dy), ()))
        out[k] = next((label for label, r in near if _same_corners(c, r, tol)), -1)
        if out[k] < 0:
            out[k] = count
            firsts.setdefault((len(c), gx, gy), []).append((count, c))
            count += 1
    return out


def digest(payload) -> str:
    """A stable hash of JSON-able `payload`, for the bake's provenance and a part's fingerprint."""
    import json
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def stale_inputs(recorded: dict, current: dict) -> list[str]:
    """The provenance keys whose recorded and current values differ, for a part's `stale`
    reason: `version`, `scene`, `mesh`, `motion`, `trees` and `images`."""
    return sorted(k for k in set(recorded) | set(current) if recorded.get(k) != current.get(k))


# --- What the rest bake replaces (BRIEF C6) ------------------------------------------------------
#
# The rest bake (`forge.bl.finish.bake_world_reads`) leaves a moving part's finish live and
# replaces only what it reads of the world. Occlusion and ray casts, with the arithmetic over them
# alone, it bakes at rest into the atlas and splices in where that arithmetic meets anything else.
# A point's world position and facing it replaces with their values in the part's rest frame; on
# an indexing set, the rest frame of each face's orbit representative (`orbit_powers`). A Bevel
# normal or a local occlusion samples the part's own geometry round the point, and its samples land
# differently as the part turns, so with few of them it changes from frame to frame: the bake
# renders it at rest too, on the parts set apart, and turns a Bevel normal with the part
# (`own_read`). With enough samples it holds still and needs no bake (`attached_sampler`).
# `plan_rest_reads` finds all three from the measured inputs and refuses what none covers.

SEEDS = ("AMBIENT_OCCLUSION", "MATERIAL_RAYCAST")
"""Nodes that read the scene round the point, which the bake renders at rest."""
CUT = (("MATERIAL_RAYCAST", "Self Hit"),)
"""Seed outputs the bake corrects before anything reads them: on its joined stand-in every part is
the ray's own object."""
PURE = frozenset({
    "MATH", "MAP_RANGE", "CLAMP", "MIX", "MIX_RGB", "VECT_MATH", "COMBXYZ", "SEPXYZ",
    "COMBINE_COLOR", "SEPARATE_COLOR", "COMBRGB", "SEPRGB", "VALTORGB", "RGBTOBW", "INVERT",
    "GAMMA", "BRIGHTCONTRAST", "HUE_SAT", "CURVE_FLOAT", "CURVE_RGB", "CURVE_VEC"})
"""Nodes whose outputs depend on their inputs alone."""
CONSTANT = ("VALUE", "RGB")
OWN_BOUNDS = {"BEVEL": "Radius", "AMBIENT_OCCLUSION": "Distance"}
"""The input that bounds how far a read of the part's own geometry samples round the point."""
POINT, DIRECTION = "point", "direction"
LIVE, SEED, OWN, TURNING, FIXED = "live", "seed", "own", "turning", "fixed"
TAG = "forge_rest:"
"""The name prefix of every node and group socket the bake adds."""
SPLICE = TAG + "splice"
"""The name prefix of a splice's Mix: the live value in A, the baked one in B, the selector in the
factor."""
TURN = SPLICE + ":turn"
"""The name prefix of a splice that turns a baked Bevel normal with the part: B carries its rest
value from the face's rest frame to the object's and out to the world as the object stands, then
bends it by the least rotation that carries the baked rest normal, carried the same way, onto the
live normal, which follows a surface that bends with its object still."""
MIX_AB = {"FLOAT": (2, 3), "VECTOR": (4, 5), "RGBA": (6, 7)}
"""ShaderNodeMix's A and B input indices by `data_type`."""
MIX_OUT = {"FLOAT": 0, "VECTOR": 1, "RGBA": 2}


def own_read(node, out) -> bool:
    """Whether output `out` of `node` samples the part's own geometry round the point: a Bevel
    normal or a local occlusion. Its expected value turns with a rigid part; its samples do not."""
    return ((node.type == "BEVEL" and out.name == "Normal")
            or (node.type == "AMBIENT_OCCLUSION" and getattr(node, "only_local", False)))


def _turned(node) -> bool:
    return node.type == "MIX" and getattr(node, "name", "").startswith(TURN)


def geo_read(node, out) -> str | None:
    """POINT or DIRECTION when output `out` of shader node `node` is a geometric world read: a
    point's position in the world or in a named object's frame (Object texture coordinates), or a
    world direction that turns with a rigid part, a turned splice's included; else None."""
    kind, name = node.type, out.name
    if _turned(node):
        return DIRECTION
    if kind == "TEX_COORD":
        return POINT if name == "Object" and getattr(node, "object", None) is not None else None
    if kind == "NEW_GEOMETRY":
        return (POINT if name == "Position"
                else DIRECTION if name in ("Normal", "True Normal", "Tangent") else None)
    if kind == "OBJECT_INFO":
        return POINT if name == "Location" else None
    if kind == "VECT_TRANSFORM":
        if (getattr(node, "convert_from", None), getattr(node, "convert_to", None)) != ("OBJECT", "WORLD"):
            return None
        return POINT if getattr(node, "vector_type", "VECTOR") == "POINT" else DIRECTION
    if kind == "TANGENT":
        return DIRECTION if name == "Tangent" else None
    if kind in ("BUMP", "BEVEL") or (kind == "NORMAL_MAP" and getattr(node, "space", "TANGENT")
                                     in ("TANGENT", "OBJECT", "BLENDER_OBJECT")):
        return DIRECTION if name == "Normal" else None
    return None


def _object_relative(node, out) -> bool:
    """Whether output `out` of `node` reads the shaded object itself, its view or an opaque
    script: under a seed or a read of the part's own geometry, which the bake renders on a
    stand-in joined from the parts, it would read the stand-in."""
    kind = node.type
    if kind == "TEX_COORD":
        return out.name in ("Generated", "Normal", "Reflection", "Camera", "Window") or (
            out.name == "Object" and getattr(node, "object", None) is None)
    if kind in ("OBJECT_INFO", "CAMERA", "SCRIPT"):
        return True
    if kind == "ATTRIBUTE":
        return getattr(node, "attribute_type", "GEOMETRY") in ("OBJECT", "INSTANCER")
    if kind == "VECT_TRANSFORM":
        return bool({getattr(node, "convert_from", None), getattr(node, "convert_to", None)}
                    & {"OBJECT", "CAMERA"})
    if kind == "TANGENT":
        return getattr(node, "direction_type", None) == "RADIAL"
    if kind == "NORMAL_MAP":
        return getattr(node, "space", "TANGENT") in ("OBJECT", "BLENDER_OBJECT")
    if kind.startswith("TEX_") and kind != "TEX_IMAGE":
        vec = next((s for s in node.inputs if s.name == "Vector"), None)
        return vec is not None and feeder(vec) is None
    return False


def by_identifier(sockets, identifier):
    return next((s for s in sockets if s.identifier == identifier), None)


def group_output_input(node, out):
    """The input of group node `node`'s active Group Output that drives its output `out`."""
    tree = node.node_tree
    gout = tree and next((n for n in tree.nodes
                          if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
    return gout and by_identifier(gout.inputs, out.identifier)


def resolve(sock, ctx=()):
    """The node, output and group nodes that drive input `sock` inside group nodes `ctx`
    (innermost last), past reroutes and through groups both ways, or None when nothing does."""
    ctx, seen = tuple(ctx), set()
    while True:
        hit = feeder(sock)
        if hit is None:
            return None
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
            sock, ctx = group_output_input(node, out), (*ctx, node)
        else:
            return node, out, ctx
        if sock is None:
            return None


def held_value(sock, ctx=()) -> float | None:
    """The number input `sock` inside group nodes `ctx` holds: its own value, or that of the group
    input or Value node it is wired to, past reroutes and through groups; None when a node
    computes it."""
    while True:
        hit = feeder(sock)
        if hit is None:
            value = getattr(sock, "default_value", None)
            return None if value is None else float(value)
        node, out = hit
        if node.type == "VALUE":
            return float(out.default_value)
        if node.type != "GROUP_INPUT" or not ctx:
            return None
        sock, ctx = by_identifier(ctx[-1].inputs, out.identifier), ctx[:-1]
        if sock is None:
            return None


def group_paths(tree, target) -> list[tuple]:
    """Each chain of group nodes, innermost last, through which `tree` holds the tree `target`:
    [()] when `target` is `tree`."""
    if _pointer(tree) == _pointer(target):
        return [()]
    return [(node, *rest) for node in getattr(tree, "nodes", ())
            if node.type == "GROUP" and node.node_tree is not None
            and not getattr(node, "mute", False)
            for rest in group_paths(node.node_tree, target)]


def _turn_inputs(node, ctx):
    """Where the walk goes from turned splice `node`: its factor live; past the bake's own nodes
    (`TAG`) feeding B, what each object-to-world transform takes, which must read no world, and
    the live normal the turn bends with, which must turn with the part; anything else there
    fixed."""
    found, stack, seen = [(node.inputs[0], ctx, LIVE)], [node.inputs[MIX_AB["VECTOR"][1]]], set()
    while stack:
        sock = stack.pop()
        hit = feeder(sock)
        if hit is None:
            continue
        up = hit[0]
        tagged = getattr(up, "name", "").startswith(TAG)
        if up.type == "VECT_TRANSFORM":
            found.append((up.inputs[0], ctx, FIXED))
        elif tagged and up.type == "NEW_GEOMETRY":
            found.append((sock, ctx, TURNING))
        elif tagged and _pointer(up) not in seen:
            seen.add(_pointer(up))
            stack.extend(up.inputs)
        elif not tagged:
            found.append((sock, ctx, FIXED))
    return found


def _read_inputs(node, ctx):
    """Where the walk goes from a geometric read: a normal fed to Bump must itself turn with the
    part, what an object-to-world transform takes must read no world, and a turned splice goes
    where `_turn_inputs` sends it."""
    if _turned(node):
        return _turn_inputs(node, ctx)
    turning = "Normal" if node.type == "BUMP" else None
    mode = FIXED if node.type == "VECT_TRANSFORM" else LIVE
    return [(s, ctx, TURNING if s.name == turning else mode) for s in node.inputs]


def label(node, sock=None) -> str:
    tree = getattr(getattr(node, "id_data", None), "name", None)
    name = getattr(node, "name", node.type)
    return (f"{tree}:" if tree else "") + name + (f".{sock.name}" if sock is not None else "")


def width(sock) -> int:
    """The channels a socket's value takes: 3 for a vector or colour, else 1."""
    return 3 if getattr(sock, "type", "VALUE") in ("VECTOR", "RGBA") else 1


@_indexed
def plan_rest_reads(materials) -> dict:
    """What the rest bake replaces in `materials`, and what it cannot.

    `materials` holds (key, tree, measured, other) per material: a key naming it, its node tree,
    its surface Principled BSDF's measured inputs (`MEASURED`) and the roots of its shading paths
    the bake leaves live (that BSDF's other inputs, the output's volume and displacement, the AOV
    outputs a view layer receives), each a (socket, group nodes) pair with the innermost group
    last.

    The walk runs upstream from the measured inputs, through reroutes and groups, in five modes.
    Live, on a measured path: a seed (`SEEDS`) is rendered by the bake, and is walked on in seed
    mode; a read of the part's own geometry (`own_read`) is rendered too, wherever the walk meets
    it, and is walked on in own mode; a geometric read (`geo_read`) takes its rest-frame value
    where it meets a node; a world to object transform of a geometric read of its own kind and a
    dot product of two directions that turn with the part read the part alone; any other world
    read (`reads_world`) is refused. Seed, under a seed: the bake renders world reads on its
    stand-in, which keeps neither the part's object space nor its view, so those reads
    (`_object_relative`) are refused, and so is a read of the part's own geometry, which would
    take every part there as its own. Own, under a read of the part's own geometry: the bake
    renders it on the parts set apart, so a scene read, an object-relative read and a world
    position are refused. Turning, a Bump normal: only a direction that turns with the part, or
    nothing, may feed it. Fixed, under an object-to-world transform: no world read may feed it.

    Returns:
    - `scene`: {(tree, socket) pointers: splice} for each output where seeds and arithmetic over
      seeds alone (`PURE`) meet anything else: `tree`, `node`, `socket`, `width` (1 or 3
      channels), `inputs` ({pointer: input} to splice) and `contexts` ({material key: group
      nodes});
    - `geo`: one splice per input a geometric read feeds: `tree`, `input`, `source` (the output
      feeding it in its own tree), `kind`, `object` (the object whose frame a point is read in,
      or None for the world) and `contexts`;
    - `trees`: {material key: tree pointers with scene splices}, for `pack_slots`;
    - `own`: {(tree, socket) pointers: splice} for each read of the part's own geometry, spliced
      where it is made, so every material holding its tree reads the splice: `tree`, `node`,
      `socket`, `width`, `kind` (DIRECTION for a Bevel normal, which the bake turns with the part,
      else None) and `contexts` for each such material;
    - `own_trees`: {material key: tree pointers with own splices}, for `pack_slots`;
    - `own_reach`: the farthest, in metres, any own read samples round the point (`OWN_BOUNDS`);
    - `refusals`: what none covers, sorted.

    A ray cast at the part alone along a direction that turns with it (`frame_kind`) is left
    live in live mode, and only its Length is walked.

    A splice on an input a live shading path also reads is refused, as is a tree reaching one
    output through two group paths in one material, an input one place reaches with a geometric
    read and another with something else, and an own read whose bound a node computes."""
    refusals: set[str] = set()
    scene: dict = {}
    own_reads: dict = {}
    uses: dict = {}
    dots: dict = {}
    trees: dict = {}
    state: dict = {}

    def kind_of(node):
        """'seeded' for a seed or arithmetic over seeds alone, 'constant' for arithmetic over
        nothing, else 'other'."""
        k = _pointer(node)
        if k not in state:
            state[k] = "other"
            if getattr(node, "mute", False):
                pass
            elif node.type in SEEDS:
                state[k] = "other" if getattr(node, "only_local", False) else "seeded"
            elif node.type in CONSTANT:
                state[k] = "constant"
            elif node.type in PURE:
                got = set()
                for s in node.inputs:
                    hit = feeder(s)
                    if hit is None:
                        continue
                    n, o = hit
                    got.add("other" if n.type in ("GROUP", "GROUP_INPUT")
                            or (n.type, o.name) in CUT else kind_of(n))
                state[k] = ("other" if "other" in got else
                            "seeded" if "seeded" in got else "constant")
        return state[k]

    def own(node, out, ctx, at):
        """Record `node`'s read of the part's own geometry in material `at`, (key, tree), and walk
        what it takes in own mode."""
        key, mtree = at
        tree = ctx[-1].node_tree if ctx else mtree
        entry = own_reads.setdefault((_pointer(tree), _pointer(out)), {
            "tree": tree, "node": node, "socket": out, "width": width(out),
            "kind": geo_read(node, out), "contexts": {}})
        entry["contexts"].setdefault(key, ctx)
        return [(s, ctx, OWN) for s in node.inputs]

    def visit(node, out, ctx, mode, at):
        if getattr(node, "mute", False):
            return [(s, ctx, mode) for s in node.inputs]
        if _turned(node):
            return _read_inputs(node, ctx)
        if (node.type == "MIX" and getattr(node, "name", "").startswith(SPLICE)
                and getattr(node, "data_type", None) in MIX_AB):
            return [(node.inputs[0], ctx, mode), (node.inputs[MIX_AB[node.data_type][1]], ctx, mode)]
        if (mode == LIVE and node.type == "MATERIAL_RAYCAST" and getattr(node, "only_local", False)
                and _output_kind(node, out, ctx, (), [], {}) in INVARIANT):
            # A ray cast at the part alone along a direction that turns with it: left live.
            return [(node.inputs["Length"], ctx, mode)]
        mine = own_read(node, out)
        if mine and mode == LIVE:
            return own(node, out, ctx, at)
        if mine and mode == OWN:
            return [(s, ctx, OWN) for s in node.inputs]
        if mine or (node.type in SEEDS and getattr(node, "only_local", False)):
            refusals.add(f"{label(node)}: a local {node.type} read on the bake's joined stand-in "
                         "would see every part as its own object")
            return []
        if node.type in SEEDS:
            if mode == OWN:
                refusals.add(f"{label(node)} reads the scene under a read of the part's own "
                             "geometry, which the bake renders on the parts set apart")
                return []
            return [(s, ctx, SEED) for s in node.inputs]
        if mode == SEED:
            if _object_relative(node, out):
                refusals.add(f"{label(node)}.{out.name} feeds a scene read but reads the shaded "
                             "object, its view or a script, which the bake's stand-in does not keep")
                return []
            return [(s, ctx, SEED) for s in node.inputs]
        if mode == OWN:
            if _object_relative(node, out) or geo_read(node, out) == POINT:
                refusals.add(f"{label(node)}.{out.name} feeds a read of the part's own geometry "
                             "but reads the shaded object, its place, its view or a script, "
                             "which the bake's parts set apart do not keep")
                return []
            return [(s, ctx, OWN) for s in node.inputs]
        if geo_read(node, out):
            return _read_inputs(node, ctx)
        if node.type == "VECT_TRANSFORM" and (getattr(node, "convert_from", None),
                                               getattr(node, "convert_to", None)) == ("WORLD", "OBJECT"):
            want = POINT if getattr(node, "vector_type", "VECTOR") == "POINT" else DIRECTION
            src = resolve(node.inputs[0], ctx)
            if (src is None or getattr(src[0], "mute", False) or src[0].type == "TEX_COORD"
                    or geo_read(src[0], src[1]) != want):
                refusals.add(f"{label(node)} takes a fixed world vector into the part's own space")
                return []
            return own(*src, at) if own_read(src[0], src[1]) else _read_inputs(src[0], src[2])
        if node.type == "VECT_MATH" and getattr(node, "operation", None) == "DOT_PRODUCT":
            srcs = [resolve(s, ctx) for s in list(node.inputs)[:2]]
            turns = all(x is not None and not getattr(x[0], "mute", False)
                        and geo_read(x[0], x[1]) == DIRECTION for x in srcs)
            dots.setdefault(_pointer(node), (node, set()))[1].add(turns)
            if turns:
                return [p for x in srcs for p in (own(*x, at) if own_read(x[0], x[1])
                                                  else _read_inputs(x[0], x[2]))]
            return [(s, ctx, LIVE) for s in node.inputs]
        if reads_world(node.type, out.name, _node_props(node)):
            refusals.add(f"{label(node)}.{out.name} reads the world in a way the rest bake "
                         "cannot replace")
            return []
        return [(s, ctx, LIVE) for s in node.inputs]

    def walk(key, mtree, stack) -> dict:
        """Walk `stack` upstream in material `key`, whose tree is `mtree`. Returns the scene
        splices it reached by group path."""
        reached, seen, at = {}, set(), (key, mtree)
        while stack:
            sock, ctx, mode = stack.pop()
            ck = tuple(map(_pointer, ctx))
            if (_pointer(sock), ck, mode) in seen:
                continue
            seen.add((_pointer(sock), ck, mode))
            if mode == FIXED:
                found = world_reads([(sock, ctx)])
                if found:
                    refusals.add(f"{label(sock.node, sock)} turns {', '.join(sorted(found))} "
                                 "from object space to world")
                continue
            if mode == TURNING:
                src = resolve(sock, ctx)
                muted = src is not None and getattr(src[0], "mute", False)
                if src is not None and not muted and own_read(src[0], src[1]):
                    stack.extend(own(*src, at))
                elif src is not None and (muted or geo_read(src[0], src[1]) != DIRECTION):
                    refusals.add(f"{label(sock.node, sock)} takes a computed vector, "
                                 "not a normal that turns with the part")
                elif src is not None:
                    stack.extend(_read_inputs(src[0], src[2]))
                continue
            hit = feeder(sock)
            if hit is None:
                continue
            node, out = hit
            tree = ctx[-1].node_tree if ctx else mtree
            consumer = sock.node
            if consumer.type not in ("GROUP", "GROUP_OUTPUT"):
                src = resolve(sock, ctx)
                kind = (geo_read(src[0], src[1])
                        if src is not None and not getattr(src[0], "mute", False) else None)
                use = uses.setdefault(_pointer(sock), {"tree": tree, "input": sock, "source": out,
                                                       "answers": set(), "frames": {},
                                                       "contexts": {}})
                use["answers"].add((kind, mode))
                if kind and mode == LIVE:
                    use["contexts"].setdefault(key, ctx)
                    frame = getattr(src[0], "object", None) if src[0].type == "TEX_COORD" else None
                    use["frames"][_pointer(frame)] = frame
            if (mode == LIVE and node.type not in ("GROUP", "GROUP_INPUT")
                    and kind_of(node) == "seeded"
                    and not (consumer.type in PURE and kind_of(consumer) == "seeded")):
                fk = (_pointer(tree), _pointer(out))
                entry = scene.setdefault(fk, {"tree": tree, "node": node, "socket": out,
                                              "width": width(out), "inputs": {}, "contexts": {}})
                entry["inputs"][_pointer(sock)] = sock
                entry["contexts"].setdefault(key, ctx)
                reached.setdefault(fk, {})[ck] = ctx
            if node.type == "GROUP_INPUT":
                up = by_identifier(ctx[-1].inputs, out.identifier) if ctx else None
                if up is not None:
                    stack.append((up, ctx[:-1], mode))
            elif node.type == "GROUP":
                inner = group_output_input(node, out)
                if inner is not None:
                    stack.append((inner, (*ctx, node), mode))
            else:
                stack.extend(visit(node, out, ctx, mode, at))
        return reached

    other_inputs = set()
    for key, mtree, measured, other in materials:
        reached = walk(key, mtree, [(s, tuple(c), LIVE) for s, c in measured])
        for fk, ctxs in reached.items():
            if len(ctxs) > 1:
                refusals.add(f"{key} reaches {label(scene[fk]['node'], scene[fk]['socket'])} "
                             f"through {len(ctxs)} group paths, which one baked channel cannot hold")
        trees[key] = {fk[0] for fk in reached}
        other_inputs |= _reached_inputs(other)
    for key, mtree, _, _ in materials:
        for e in own_reads.values():
            paths = group_paths(mtree, e["tree"])
            if len(paths) > 1:
                refusals.add(f"{key} holds {label(e['node'], e['socket'])} through {len(paths)} "
                             "group paths, which one baked channel cannot hold")
            elif paths and key not in e["contexts"]:
                e["contexts"][key] = paths[0]
                walk(key, mtree, [(s, paths[0], OWN) for s in e["node"].inputs])
    reach = 0.0
    for e in own_reads.values():
        bound = OWN_BOUNDS[e["node"].type]
        for ctx in e["contexts"].values():
            held = held_value(e["node"].inputs[bound], ctx)
            if held is None:
                refusals.add(f"{label(e['node'])} computes its {bound.lower()}, so the bake cannot "
                             "set the parts far enough apart that it reads no other")
            else:
                reach = max(reach, held)

    for node, answers in dots.values():
        if len(answers) > 1:
            refusals.add(f"{label(node)} takes two turning directions in one place and not "
                         "in another")
    geo = []
    for use in uses.values():
        kinds = {k for k, _ in use["answers"]}
        if kinds == {None}:
            continue
        if len(kinds) > 1:
            refusals.add(f"{label(use['input'].node, use['input'])} takes a geometric read in "
                         "one place and something else in another")
        elif len(use["frames"]) > 1:
            refusals.add(f"{label(use['input'].node, use['input'])} takes a point in one frame "
                         "in one place and in another frame in another")
        elif any(m == LIVE for _, m in use["answers"]):
            geo.append({"tree": use["tree"], "input": use["input"], "source": use["source"],
                        "kind": kinds.pop(), "object": next(iter(use["frames"].values())),
                        "contexts": use["contexts"]})
    spliced = [s for e in scene.values() for s in e["inputs"].values()] + [g["input"] for g in geo]
    for s in spliced:
        if _pointer(s) in other_inputs:
            refusals.add(f"{label(s.node, s)} feeds a measured input and a shading path the "
                         "bake leaves live")
    own_trees = {key: {fk[0] for fk, e in own_reads.items() if key in e["contexts"]}
                 for key, *_ in materials}
    return {"scene": scene, "geo": geo, "trees": trees, "own": own_reads, "own_trees": own_trees,
            "own_reach": reach, "refusals": sorted(refusals)}


def _reached_inputs(starts) -> set:
    """Pointers of every input upstream of the (socket, group nodes) `starts`, the starts
    included, through reroutes and groups both ways."""
    found, seen = set(), set()
    stack = [(s, tuple(c)) for s, c in starts]
    while stack:
        sock, ctx = stack.pop()
        key = (_pointer(sock), tuple(map(_pointer, ctx)))
        if key in seen:
            continue
        seen.add(key)
        found.add(_pointer(sock))
        hit = feeder(sock)
        if hit is None:
            continue
        node, out = hit
        if node.type == "GROUP_INPUT":
            up = by_identifier(ctx[-1].inputs, out.identifier) if ctx else None
            if up is not None:
                stack.append((up, ctx[:-1]))
        elif node.type == "GROUP":
            inner = group_output_input(node, out)
            if inner is not None:
                stack.append((inner, (*ctx, node)))
        else:
            stack.extend((s, ctx) for s in node.inputs)
    return found


def pack_slots(scene: dict, trees: dict) -> tuple[dict, int]:
    """A first channel for each scene splice of `plan_rest_reads`, and the channels all take.

    A tree's splices take one run of channels, in the order the walk met them. Trees that never
    shade one material together share channels; the widest runs are placed first."""
    runs: dict = {}
    for fk, e in scene.items():
        runs.setdefault(fk[0], []).append((fk, e["width"]))
    clash = {t: set() for t in runs}
    for members in trees.values():
        for t in members:
            clash[t] |= set(members) - {t}
    placed, offset = {}, {}
    for t in sorted(runs, key=lambda t: -sum(w for _, w in runs[t])):
        need, start = sum(w for _, w in runs[t]), 0
        for lo, hi in sorted(placed[u] for u in clash[t] if u in placed):
            if start + need <= lo:
                break
            start = max(start, hi)
        placed[t] = (start, start + need)
        for fk, w in runs[t]:
            offset[fk], start = start, start + w
    return offset, max((hi for _, hi in placed.values()), default=0)


def orbit_powers(image, pairs) -> tuple[np.ndarray, np.ndarray]:
    """Each face's representative and power under an indexing set's loop turn, which carries face
    i onto face `image[i]`: the power is the turns that carry the representative onto the face.
    `pairs` are (face, face, cost) for faces that share an edge. The representatives grow from a
    seed face across shared edges, cheapest first, so the faces of one power form connected
    regions and a mesh is cut between powers only where it wraps the turn's axis, on its dearest
    edges."""
    n = len(image)
    orbit, rings = np.full(n, -1), []
    for i in range(n):
        if orbit[i] < 0:
            ring, j = [], i
            while orbit[j] < 0:
                orbit[j] = len(rings)
                ring.append(j)
                j = image[j]
            rings.append(ring)
    nbr = [[] for _ in range(n)]
    for a, b, cost in pairs:
        nbr[int(a)].append((float(cost), int(b)))
        nbr[int(b)].append((float(cost), int(a)))
    rep, power = np.full(n, -1), np.full(n, -1)
    for seed in range(n):
        heap = [(0.0, seed)]
        while heap:
            d, f = heapq.heappop(heap)
            if power[f] >= 0:
                continue
            ring = rings[orbit[f]]
            k = ring.index(f)
            for s, g in enumerate(ring[k:] + ring[:k]):
                rep[g], power[g] = f, s
            for cost, g in nbr[f]:
                if power[g] < 0:
                    heapq.heappush(heap, (d + cost, g))
    return rep, power


# --- Expert acceptance (BRIEF C6) ----------------------------------------------------------------
#
# A part `certify` refuses can still ship on an owner decision over expert evidence: texture swim
# and wear hold measured it, passed, over every scan frame and every channel its reasons need, on
# exactly the inputs certify read. The decision lives in the build's bundle, bound to those
# inputs, and a later certify reports the part ACCEPTED_EXPERT only while they hold.

ACCEPTANCE = "finish-acceptance.json"
"""The owner decisions, in the build's bundle beside the evidence they rest on."""
EVIDENCE_DIR = "finish-evidence"
ACCEPTED_MARKER = "ACCEPTED_EXPERT"
SWIM_CHANNELS = ("color",)
WEAR_CHANNELS = ("value", "roughness", "metallic")
"""What texture swim and wear hold measure: the albedo, and its value with roughness and metal."""


def evidence_parts(result: dict, rows, channels, keyed_out=()) -> dict:
    """Per part of a texture swim or wear hold `result`, whether it passed, the frames it was
    measured or keyed out at, and `channels`: what an acceptance reads from the evidence."""
    m = result["measurements"]
    bad = set(m["failures"]) | set(m["unbaked"]) | set(m["unmeasured"])
    frames: dict[str, set] = {}
    for row in rows:
        frames.setdefault(row[0], set()).add(int(row[1]))
    for name, f in keyed_out:
        frames.setdefault(name, set()).add(int(f))
    return {name: {"pass": name not in bad, "frames": sorted(fs), "channels": list(channels)}
            for name, fs in frames.items()}


def _binding(record: dict, part: str) -> dict:
    """What an acceptance binds a part to in a certify result or a piece of evidence."""
    fp = record.get("fingerprints") or {}
    return {"part": (fp.get("parts") or {}).get(part), "scene": fp.get("scene"),
            "checker": (record.get("identity") or {}).get("checker_sha256"),
            "blender": record.get("blender")}


def measured(part: str, certified: dict, e: dict) -> set[str]:
    """The channels evidence record `e` measured `part` passing on over every scan frame, taken on
    the inputs `certified` (the certify result) read with the same checker files and Blender;
    empty when it does not count for the part."""
    want = _binding(certified, part)
    scan = set(certified.get("scan") or ())
    if want["part"] is None or not scan or _binding(e, part) != want:
        return set()
    have = set()
    for check in (e.get("checks") or {}).values():
        entry = (check.get("parts") or {}).get(part)
        if entry and entry["pass"] and scan <= set(entry["frames"]):
            have.update(entry["channels"])
    return have


def cleared(part: str, reasons, certified: dict, evidence) -> tuple[list[str], list[str]]:
    """The `reasons` of `part` the `evidence` (evidence records) clears, and those it does not:
    a reason clears when what the evidence `measured` covers every channel it needs
    (`channels_needed`); a shader path never does."""
    have = set().union(*(measured(part, certified, e) for e in evidence))
    ok, left = [], []
    for r in reasons:
        need = set(channels_needed(r))
        (ok if reason_kind(r) != SHADER_PATH and need <= have else left).append(r)
    return ok, left


def decide(certified: dict, evidence: dict, evidence_sha: dict,
           when: str) -> tuple[dict, dict]:
    """Owner decisions for every refused part of `certified` the `evidence` ({file name: record},
    each file's sha256 in `evidence_sha`) clears in full, and the refused parts it does not, with
    the reasons left."""
    decisions, left = {}, {}
    for part, reasons in sorted((certified.get("parts") or {}).items()):
        used = [name for name, e in evidence.items() if measured(part, certified, e)]
        ok, rest = cleared(part, reasons, certified, list(evidence.values()))
        if rest:
            left[part] = rest
            continue
        decisions[part] = {**_binding(certified, part), "reasons": sorted(ok),
                           "evidence": sorted(used),
                           "evidence_sha256": {f: evidence_sha[f] for f in sorted(used)},
                           "decided": when}
    return decisions, left


def accepted(certified: dict, decisions: dict, evidence_sha: dict) -> dict:
    """The refused parts of `certified` a recorded decision still accepts: bound to the same
    inputs, checker files and Blender, naming every reason the part is refused for now, and
    resting on evidence whose files `evidence_sha` ({file name: sha256 or None}) still holds."""
    out = {}
    for part, reasons in (certified.get("parts") or {}).items():
        d = decisions.get(part)
        if (d and {k: d.get(k) for k in ("part", "scene", "checker", "blender")}
                == _binding(certified, part) and set(reasons) <= set(d.get("reasons", ()))
                and all(SHADER_PATH != reason_kind(r) for r in reasons)
                and d.get("evidence") and all(evidence_sha.get(f) == s
                                              for f, s in d.get("evidence_sha256", {}).items())
                and set(d.get("evidence_sha256", {})) == set(d["evidence"])):
            out[part] = sorted(reasons)
    return out

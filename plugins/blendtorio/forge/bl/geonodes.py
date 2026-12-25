"""Geometry Nodes builders, written in Python so no binary `.blend` node pack ships.

Each builder adds one Geometry Nodes modifier to an object and returns it, the way
`forge.bl.mod` adds a stock modifier: data API only, no operators, no context, so it evaluates
the same in `blender -b`. The node group is built fresh per call and named `FORGE_<builder>`;
its values are set on the nodes, not exposed as modifier inputs, so a saved `.blend` carries the
whole setup and a rebuild reproduces it.

* `rivet_rows` places domed rivet heads along a host's sharp edges, or along the edges of a
  vertex group, at a fixed pitch, and realizes them.
* `edge_curvature_attr` stores the signed edge angle in a named float attribute for an edge-wear
  mask in the shader.
* `ground_grime_attr` stores a 0 to 1 height-from-ground mask for base grime.
* `seeded_scatter` scatters a collection's pieces over the faces with a fixed seed and realizes
  them.
* `flipbook` makes its own object: one mesh that holds a shape for every frame of a loop, such as a
  simulated liquid, and shows each on its own frame alone.

Instances are always realized (`GeometryNodeRealizeInstances`): the construction, clearance and
digest checks read the evaluated mesh, and unrealized instances escape them.

The constants and `check_*` validators at the top are pure Python, so `tests/` checks them
without bpy. Sizes are in tiles (one Blender unit is one tile); at 32 px per tile one pixel is
about 0.031 tile, so the defaults stay at or above `DEFAULT_BEVEL_TILES`.
"""

from __future__ import annotations

from math import pi, radians
import re

DEFAULT_BEVEL_TILES = 0.03
"""The smallest arris or detail that reads at 32 px per tile, about one pixel."""

DEFAULT_RIVET_RADIUS = 0.03
DEFAULT_RIVET_PITCH = 0.14
MIN_RIVET_RADIUS = 0.015
"""Below this a rivet head is under half a pixel at 32 px per tile and renders as noise."""
DEFAULT_EDGE_ANGLE_DEG = 60.0

DEFAULT_CURVATURE_ATTR = "forge_curvature"
DEFAULT_GRIME_ATTR = "forge_ground_grime"
DEFAULT_GRIME_HEIGHT = 0.35

FLIPBOOK_ATTR = "forge_loop_frame"

DEFAULT_SCATTER_DENSITY = 20.0
DEFAULT_SCALE_RANGE = (0.8, 1.2)

RESERVED_CYCLE_ATTRS = frozenset({
    # Volume and smoke grids Cycles maps by name.
    "density", "color", "flame", "heat", "temperature", "velocity",
    # Geometry names the Attribute node and Cycles resolve as built-ins.
    "generated", "normal", "uv", "tangent", "pointiness", "random_per_island", "orco",
    # Mesh built-in attributes Blender owns.
    "position", "material_index", "sharp_face", "sharp_edge", "id", "radius",
    "crease_edge", "crease_vert", "bevel_weight_edge", "bevel_weight_vert",
    "uv_seam", "edge_verts", "face_offsets", "corner_vert", "corner_edge",
})
"""Attribute names a builder refuses: Cycles or Blender already reads them as something else, so
a stored mask would be shadowed or would overwrite real data: a `heat` mask reads as a smoke
grid."""

MAX_ATTR_LEN = 63
_ATTR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# ------------------------------------------------------------------ pure-Python validation

def check_attr_name(name: str) -> str:
    """`name` when a builder may store a mask under it; ValueError naming the reason otherwise."""
    if not isinstance(name, str) or not name:
        raise ValueError("an attribute name is a non-empty string")
    if name.startswith("."):
        raise ValueError(f"attribute {name!r}: a leading dot is Blender's internal namespace")
    if not _ATTR_NAME.match(name):
        raise ValueError(f"attribute {name!r}: use letters, digits and underscores only")
    if len(name) > MAX_ATTR_LEN:
        raise ValueError(f"attribute {name!r}: longer than {MAX_ATTR_LEN} characters")
    if name.lower() in RESERVED_CYCLE_ATTRS:
        raise ValueError(f"attribute {name!r} is reserved by Blender or Cycles; "
                         f"use a prefixed name such as 'forge_{name.lower()}'")
    return name


def check_rivets(pitch: float, radius: float, height: float | None = None,
                 angle_deg: float = DEFAULT_EDGE_ANGLE_DEG) -> dict:
    """Validated rivet row sizes: `{"pitch", "radius", "height", "angle"}` (angle in radians)."""
    if radius < MIN_RIVET_RADIUS:
        raise ValueError(f"rivet radius {radius} is under {MIN_RIVET_RADIUS} tile and will not "
                         f"read at 32 px per tile")
    if pitch < 2.0 * radius:
        raise ValueError(f"rivet pitch {pitch} is under one head diameter ({2.0 * radius}); "
                         f"the heads would merge")
    height = 0.6 * radius if height is None else height
    if height <= 0.0:
        raise ValueError("rivet height must be positive")
    if not 0.0 < angle_deg < 180.0:
        raise ValueError(f"edge angle {angle_deg} is outside 0 to 180 degrees")
    return {"pitch": float(pitch), "radius": float(radius), "height": float(height),
            "angle": radians(angle_deg)}


def check_grime(height: float) -> float:
    if height <= 0.0:
        raise ValueError(f"grime height {height} must be positive")
    return float(height)


def check_scatter(density: float, seed: int, scale_range) -> tuple[float, int, tuple[float, float]]:
    """Validated `(density, seed, (lo, hi))`. A seed is a fixed integer, never left to chance."""
    if density <= 0.0:
        raise ValueError(f"scatter density {density} must be positive")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"scatter seed {seed!r} must be a fixed integer")
    lo, hi = scale_range
    if not 0.0 < lo <= hi:
        raise ValueError(f"scale range {scale_range!r} must be positive and ordered")
    return float(density), seed, (float(lo), float(hi))


def check_flipbook(meshes) -> list[tuple]:
    """`meshes` as `(points, faces, {attribute: values})` rows; ValueError naming the frame at fault."""
    rows = [(m[0], m[1], dict(m[2]) if len(m) > 2 else {}) for m in meshes]
    if not any(len(points) for points, _, _ in rows):
        raise ValueError("a flipbook needs at least one frame with a shape in it")
    names = set().union(*(attrs for points, _, attrs in rows if len(points)))
    for name in names:
        if check_attr_name(name) == FLIPBOOK_ATTR:
            raise ValueError(f"attribute {name!r} is the flipbook's own")
    for i, (points, faces, attrs) in enumerate(rows):
        if not len(points):
            if len(faces):
                raise ValueError(f"flipbook frame {i}: faces without points")
            continue
        if set(attrs) != names:
            raise ValueError(f"flipbook frame {i}: attributes {sorted(attrs)}, "
                             f"others have {sorted(names)}")
        if any(len(values) != len(points) for values in attrs.values()):
            raise ValueError(f"flipbook frame {i}: an attribute needs one value for each of its "
                             f"{len(points)} points")
        if any(not 0 <= v < len(points) for f in faces for v in f):
            raise ValueError(f"flipbook frame {i}: a face names a point the frame does not have")
    return rows


# ------------------------------------------------------------------ node plumbing

def _socket(sockets, name: str, kind: str | None = None):
    """The first available socket called `name` (and of `kind`); nodes repeat names per type."""
    for s in sockets:
        if s.name != name or (kind and s.type != kind):
            continue
        if getattr(s, "is_unavailable", False) or not getattr(s, "enabled", True):
            continue
        return s
    raise KeyError(f"no available socket {name!r}" + (f" of type {kind}" if kind else ""))


def _group(name: str):
    import bpy

    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gi = ng.nodes.new("NodeGroupInput")
    go = ng.nodes.new("NodeGroupOutput")
    gi.location, go.location = (-800.0, 0.0), (800.0, 0.0)
    return ng, gi, go


def _attach(ob, ng, name: str):
    m = ob.modifiers.new(name, "NODES")
    m.node_group = ng
    return m


def _math(ng, op: str, a=None, b=None):
    n = ng.nodes.new("ShaderNodeMath")
    n.operation = op
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = float(v)
        else:
            ng.links.new(v, n.inputs[i])
    return n.outputs[0]


def _store(ng, geometry, value, attr: str, domain: str = "POINT"):
    st = ng.nodes.new("GeometryNodeStoreNamedAttribute")
    st.data_type = "FLOAT"
    st.domain = domain
    _socket(st.inputs, "Name").default_value = attr
    ng.links.new(geometry, _socket(st.inputs, "Geometry"))
    ng.links.new(value, _socket(st.inputs, "Value", "VALUE"))
    return st.outputs[0]


# ------------------------------------------------------------------ builders

def rivet_rows(ob, *, pitch: float = DEFAULT_RIVET_PITCH, radius: float = DEFAULT_RIVET_RADIUS,
               height: float | None = None, angle_deg: float = DEFAULT_EDGE_ANGLE_DEG,
               group: str | None = None, material=None, segments: int = 10,
               name: str = "RivetRows"):
    """Domed rivet heads along `ob`'s edges at `pitch`, realized into the evaluated mesh.

    Edges are chosen by face angle above `angle_deg` (the host's arrises), or, with `group`, by
    the edges of that vertex group (weight above 0.5) instead. A bevelled host splits each arris
    into shallow segments, so give it a vertex group rather than lowering the angle. Each head
    is a flattened sphere `radius` across and `height` proud, half sunk into the arris and turned
    to the vertex normal there. `material` assigns the heads their own material; without it they
    take the host's first. Returns the modifier.
    """
    size = check_rivets(pitch, radius, height, angle_deg)
    ng, gi, go = _group("FORGE_rivet_rows")
    n, link = ng.nodes.new, ng.links.new

    if group:
        attr = n("GeometryNodeInputNamedAttribute")
        attr.data_type = "FLOAT"
        _socket(attr.inputs, "Name").default_value = group
        cmp = n("FunctionNodeCompare")
        cmp.data_type, cmp.operation = "FLOAT", "GREATER_THAN"
        link(_socket(attr.outputs, "Attribute"), _socket(cmp.inputs, "A", "VALUE"))
        _socket(cmp.inputs, "B", "VALUE").default_value = 0.5
    else:
        angle = n("GeometryNodeInputMeshEdgeAngle")
        cmp = n("FunctionNodeCompare")
        cmp.data_type, cmp.operation = "FLOAT", "GREATER_THAN"
        link(_socket(angle.outputs, "Unsigned Angle"), _socket(cmp.inputs, "A", "VALUE"))
        _socket(cmp.inputs, "B", "VALUE").default_value = size["angle"] - 1e-4
    selection = _socket(cmp.outputs, "Result")

    # The vertex normal rides the edges into the curve as a captured field, so each head turns
    # to the bisector of the two faces it sits between.
    cap = n("GeometryNodeCaptureAttribute")
    cap.domain = "POINT"
    cap.capture_items.new("VECTOR", "Normal")
    link(gi.outputs[0], _socket(cap.inputs, "Geometry"))
    link(_socket(n("GeometryNodeInputNormal").outputs, "Normal"), _socket(cap.inputs, "Normal"))

    curve = n("GeometryNodeMeshToCurve")
    link(_socket(cap.outputs, "Geometry"), _socket(curve.inputs, "Mesh"))
    link(selection, _socket(curve.inputs, "Selection"))

    points = n("GeometryNodeCurveToPoints")
    points.mode = "LENGTH"
    link(_socket(curve.outputs, "Curve"), _socket(points.inputs, "Curve"))
    _socket(points.inputs, "Length").default_value = size["pitch"]

    # Edge runs that meet at a corner each end there: one head, not three stacked.
    merge = n("GeometryNodeMergeByDistance")
    link(_socket(points.outputs, "Points"), _socket(merge.inputs, "Geometry"))
    _socket(merge.inputs, "Distance").default_value = size["radius"]

    head = n("GeometryNodeMeshUVSphere")
    _socket(head.inputs, "Segments").default_value = max(6, int(segments))
    _socket(head.inputs, "Rings").default_value = max(3, int(segments) // 2)
    _socket(head.inputs, "Radius").default_value = size["radius"]

    align = n("FunctionNodeAlignRotationToVector")
    align.axis = "Z"
    link(_socket(cap.outputs, "Normal"), _socket(align.inputs, "Vector"))

    inst = n("GeometryNodeInstanceOnPoints")
    link(_socket(merge.outputs, "Geometry"), _socket(inst.inputs, "Points"))
    link(_socket(head.outputs, "Mesh"), _socket(inst.inputs, "Instance"))
    link(_socket(align.outputs, "Rotation"), _socket(inst.inputs, "Rotation"))
    _socket(inst.inputs, "Scale").default_value = (1.0, 1.0, size["height"] / size["radius"])

    real = n("GeometryNodeRealizeInstances")
    link(_socket(inst.outputs, "Instances"), _socket(real.inputs, "Geometry"))
    heads = _socket(real.outputs, "Geometry")
    if material is not None:
        setm = n("GeometryNodeSetMaterial")
        link(heads, _socket(setm.inputs, "Geometry"))
        _socket(setm.inputs, "Material").default_value = material
        heads = setm.outputs[0]

    join = n("GeometryNodeJoinGeometry")
    link(gi.outputs[0], join.inputs[0])
    link(heads, join.inputs[0])
    link(join.outputs[0], go.inputs[0])
    return _attach(ob, ng, name)


def edge_curvature_attr(ob, attr: str = DEFAULT_CURVATURE_ATTR, *, normalize: bool = True,
                        name: str = "EdgeCurvature"):
    """Store the signed edge angle on `ob`'s points as float attribute `attr`.

    Convex arrises are positive and concave creases negative; a point takes the mean of its
    edges. With `normalize` the value is the angle over pi, so a right-angled arris stores 0.5
    and the shader's Attribute node feeds an edge-wear mask without a remap; without it the
    value is radians. Returns the modifier.
    """
    check_attr_name(attr)
    ng, gi, go = _group("FORGE_edge_curvature")
    angle = _socket(ng.nodes.new("GeometryNodeInputMeshEdgeAngle").outputs, "Signed Angle")
    value = _math(ng, "MULTIPLY", angle, 1.0 / pi) if normalize else angle
    link = ng.links.new
    link(_store(ng, gi.outputs[0], value, attr), go.inputs[0])
    return _attach(ob, ng, name)


def ground_grime_attr(ob, attr: str = DEFAULT_GRIME_ATTR, height: float = DEFAULT_GRIME_HEIGHT,
                      *, ground: float = 0.0, name: str = "GroundGrime"):
    """Store a base-grime mask on `ob`'s points as float attribute `attr`.

    The mask is 1 at world height `ground` and falls linearly to 0 at `ground + height`,
    clamped, from each point's Z. Position in Geometry Nodes is object space, so `ground` is
    converted through the object's current Z location and scale; a part rotated about X or Y
    needs its mask built before the rotation. Returns the modifier.
    """
    check_attr_name(attr)
    check_grime(height)
    sz = ob.matrix_world.to_scale().z or 1.0
    local0 = (ground - ob.matrix_world.translation.z) / sz
    local1 = local0 + height / sz

    ng, gi, go = _group("FORGE_ground_grime")
    n, link = ng.nodes.new, ng.links.new
    xyz = n("ShaderNodeSeparateXYZ")
    link(_socket(n("GeometryNodeInputPosition").outputs, "Position"), xyz.inputs[0])
    rng = n("ShaderNodeMapRange")
    rng.data_type, rng.clamp = "FLOAT", True
    link(_socket(xyz.outputs, "Z"), _socket(rng.inputs, "Value", "VALUE"))
    _socket(rng.inputs, "From Min", "VALUE").default_value = local0
    _socket(rng.inputs, "From Max", "VALUE").default_value = local1
    _socket(rng.inputs, "To Min", "VALUE").default_value = 1.0
    _socket(rng.inputs, "To Max", "VALUE").default_value = 0.0
    link(_store(ng, gi.outputs[0], _socket(rng.outputs, "Result"), attr), go.inputs[0])
    return _attach(ob, ng, name)


def seeded_scatter(ob, collection, *, density: float = DEFAULT_SCATTER_DENSITY, seed: int = 0,
                   scale_range=DEFAULT_SCALE_RANGE, selection_attr: str | None = None,
                   name: str = "Scatter"):
    """Scatter `collection`'s pieces over `ob`'s faces, `density` per square tile, realized.

    The seed is fixed, so every render scatters the same; the pieces take a random yaw and a
    uniform scale in `scale_range`, each from its own seed derived from `seed`. With
    `selection_attr`, only faces where that float attribute or vertex group exceeds 0.5 receive
    pieces. Model the pieces with their origin at their base and exclude their collection from
    the view layer. Returns the modifier.
    """
    density, seed, (lo, hi) = check_scatter(density, seed, scale_range)
    ng, gi, go = _group("FORGE_seeded_scatter")
    n, link = ng.nodes.new, ng.links.new

    dist = n("GeometryNodeDistributePointsOnFaces")
    dist.distribute_method = "RANDOM"
    link(gi.outputs[0], _socket(dist.inputs, "Mesh"))
    _socket(dist.inputs, "Density").default_value = density
    _socket(dist.inputs, "Seed").default_value = seed
    if selection_attr:
        attr = n("GeometryNodeInputNamedAttribute")
        attr.data_type = "FLOAT"
        _socket(attr.inputs, "Name").default_value = selection_attr
        cmp = n("FunctionNodeCompare")
        cmp.data_type, cmp.operation = "FLOAT", "GREATER_THAN"
        link(_socket(attr.outputs, "Attribute"), _socket(cmp.inputs, "A", "VALUE"))
        _socket(cmp.inputs, "B", "VALUE").default_value = 0.5
        link(_socket(cmp.outputs, "Result"), _socket(dist.inputs, "Selection"))

    info = n("GeometryNodeCollectionInfo")
    _socket(info.inputs, "Collection").default_value = collection
    _socket(info.inputs, "Separate Children").default_value = True
    _socket(info.inputs, "Reset Children").default_value = True

    scale = n("FunctionNodeRandomValue")
    scale.data_type = "FLOAT"
    _socket(scale.inputs, "Min", "VALUE").default_value = lo
    _socket(scale.inputs, "Max", "VALUE").default_value = hi
    _socket(scale.inputs, "Seed").default_value = seed + 1

    yaw = n("FunctionNodeRandomValue")
    yaw.data_type = "FLOAT"
    _socket(yaw.inputs, "Min", "VALUE").default_value = 0.0
    _socket(yaw.inputs, "Max", "VALUE").default_value = 2.0 * pi
    _socket(yaw.inputs, "Seed").default_value = seed + 2
    euler = n("ShaderNodeCombineXYZ")
    link(_socket(yaw.outputs, "Value", "VALUE"), _socket(euler.inputs, "Z"))

    inst = n("GeometryNodeInstanceOnPoints")
    link(_socket(dist.outputs, "Points"), _socket(inst.inputs, "Points"))
    link(_socket(info.outputs, "Instances"), _socket(inst.inputs, "Instance"))
    _socket(inst.inputs, "Pick Instance").default_value = True
    link(euler.outputs[0], _socket(inst.inputs, "Rotation"))
    link(_socket(scale.outputs, "Value", "VALUE"), _socket(inst.inputs, "Scale"))

    real = n("GeometryNodeRealizeInstances")
    link(_socket(inst.outputs, "Instances"), _socket(real.inputs, "Geometry"))
    join = n("GeometryNodeJoinGeometry")
    link(gi.outputs[0], join.inputs[0])
    link(_socket(real.outputs, "Geometry"), join.inputs[0])
    link(join.outputs[0], go.inputs[0])
    return _attach(ob, ng, name)


def flipbook(name: str, meshes, *, first: int, material=None, collection=None):
    """An object that shows `meshes[0]` on frame `first`, each next one a frame later, and then
    starts again: the loop is as long as the list. `first` must be the loop's first source frame,
    or the liquid runs early or late against the parts that move it: 0, or the start of the build's
    `source_frame_range` when it sets one.

    For a surface made afresh for every frame, whose shapes share no points, such as a simulated
    liquid. Each mesh is `(points, faces)` or `(points, faces, {attribute: one value a point})`, in
    the object's space, and an empty one shows nothing on its frame. The modifier deletes the other
    frames' points, so the construction, clearance and digest checks see one frame's shape. Between
    two whole frames the nearer one shows. Shapes are smooth shaded. Returns the object.
    """
    import bpy

    rows = check_flipbook(meshes)
    points, faces, frames, values = [], [], [], {}
    for i, (pts, fcs, attrs) in enumerate(rows):
        start = len(points)
        points += [tuple(float(c) for c in p) for p in pts]
        faces += [tuple(int(v) + start for v in f) for f in fcs]
        frames += [float(i)] * len(pts)
        if len(pts):
            for key, vals in attrs.items():
                values.setdefault(key, []).extend(float(v) for v in vals)
    me = bpy.data.meshes.new(name)
    me.from_pydata(points, [], faces)
    for key, vals in {**values, FLIPBOOK_ATTR: frames}.items():
        me.attributes.new(key, "FLOAT", "POINT").data.foreach_set("value", vals)
    me.shade_smooth()
    if material is not None:
        me.materials.append(material)
    ob = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(ob)

    ng, gi, go = _group("FORGE_flipbook")
    n, link = ng.nodes.new, ng.links.new
    now = _socket(n("GeometryNodeInputSceneTime").outputs, "Frame")
    whole = _math(ng, "FLOOR", _math(ng, "ADD", now, 0.5 - first))
    shown = _math(ng, "FLOORED_MODULO", whole, len(rows))
    own = n("GeometryNodeInputNamedAttribute")
    own.data_type = "FLOAT"
    _socket(own.inputs, "Name").default_value = FLIPBOOK_ATTR
    other = n("FunctionNodeCompare")
    other.data_type, other.operation = "FLOAT", "NOT_EQUAL"
    link(_socket(own.outputs, "Attribute"), _socket(other.inputs, "A", "VALUE"))
    link(shown, _socket(other.inputs, "B", "VALUE"))
    _socket(other.inputs, "Epsilon").default_value = 0.25
    drop = n("GeometryNodeDeleteGeometry")
    drop.domain = "POINT"
    link(gi.outputs[0], _socket(drop.inputs, "Geometry"))
    link(_socket(other.outputs, "Result"), _socket(drop.inputs, "Selection"))
    link(drop.outputs[0], go.inputs[0])
    _attach(ob, ng, "Flipbook")
    return ob

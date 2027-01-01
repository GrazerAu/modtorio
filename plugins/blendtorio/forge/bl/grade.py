"""Body grade: an ambient-occlusion and normal-mask compositor for the base pass.

Ported from the item compositor a contributor applied to the contact chamber
(`composite-item-oktober-2026`, docs/evidence/contact-chamber-composite-2026-10-09
in the control workspace). Each stage reads a Cycles pass rather than the image,
so it adds form the lighting alone does not give a 64 px tile:

  ao        multiply by the AO pass through a curve that darkens its midtones;
            every crevice and contact line goes dark. Most of the effect.
  side      overlay and darken from the normal pass X channel, so one side of
            every rounded form falls off.
  grey      darken by a high-contrast grey of the normal pass.
  height    dodge by the Position pass Z, so high parts read lighter.
  edge      darken along depth discontinuities. Off by default. The depth range
            is the subject's own span along the camera axis, not a fixed 6-7 m.
  lights    two overlay "fake lights" from the normal pass against fixed world
            directions, blurred, the second tinted cool.
  finish    box sharpen, saturation and exposure in stops, which holds the body's tone
            when a stage above changes how much it darkens; the view's exposure would
            move the glow and tint layers with it.

The grade belongs to the body only: declare `source_compositor_passes=("base",)`
so the shadow, glow and tint layers stay linear. The normal and position masks
are world-space, so the grade suits a fixed view; a rotated view would turn the
model under fixed fake-light directions. A surface that writes 1 to the
`UNGRADED` AOV keeps its rendered colour: the vanilla heat pipe's pixels on a
building's tubes (`forge.bl.heat_pipe`) already are the game's.

The ao stage needs the world's occlusion distance at the size of the contacts it
should darken, never Blender's default 10 m, at which the pass measures how
enclosed a surface is (skills/forge/references/render-compositing.md, step 5). `build`
refuses a world still at that default unless the caller names a distance, and
`require_occlusion` is the same check for a render.

The D9: B standard (2026-12-15) adds a second, much smaller compositor beside the body grade:
`linear` / `linear_graded`, about eighteen nodes on float scene-linear pixels (To Straight, the
same 4-point AO curve multiplied in, a coverage-aware interior unsharp mask, Replace Alpha, To
Premultiplied). Every item still renders through it under Khronos PBR Neutral, and so does a
building's base pass under the `khronos_ao` preset (`forge.style.building_grade`). It reads the
AO pass alone, so it has no fake lights to swing and no world-space masks to go stale.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import math

import bpy
import mathutils

from ..scene import AO_CURVE, GRADE_PARAMETERS, LINEAR_INTERIOR_ALPHA, LINEAR_MEAN_FLOOR

GROUP = "FORGE_Grade"
TREE = "FORGE_Compositor"
UNGRADED = "forge_ungraded"
# The grade group's record of itself and of the mask geometry it was built from, so a scene that
# renames its grade keeps it found and `rebuild` reproduces it.
MARK = "forge_grade_geometry"
# Blender's default world occlusion distance, in metres, and the group's record of a distance its
# caller chose, which is the only way the grade accepts that default.
BLENDER_OCCLUSION_M = 10.0
OCCLUSION = "forge_grade_occlusion_m"

# Tunable inputs exposed on the group node, with the contributor's values: the scene
# standard's default grade (`forge.scene`).
PARAMETERS = GRADE_PARAMETERS

# Fixed geometry of the masks. `facing` and `depth` are derived per scene by
# `build`; the values here are the contributor's, for reproducing his output.
AUTHORED = {
    "height_top": 10.0,
    "facing": (0.0, -3.3748, 5.8454),
    "depth": (6.0, 7.0),
    "light_a": (-50.0, 0.0, -20.0),
    "light_a_blur": 8.0,
    "light_b": (20.0, 20.0, -40.0),
    "light_b_colour": (0.5225, 0.7921, 1.0, 1.0),
    "alpha_floor": None,
}


def enable_passes(view_layer) -> None:
    for attr in ("use_pass_ambient_occlusion", "use_pass_normal", "use_pass_position", "use_pass_z"):
        setattr(view_layer, attr, True)


def subject_depth(scene, objects) -> tuple[float, float]:
    """Nearest and farthest subject points along the camera axis, in metres."""
    cam = scene.camera
    inv = cam.matrix_world.inverted()
    depths = [-(inv @ (ob.matrix_world @ mathutils.Vector(c))).z
              for ob in objects if ob.type == "MESH" for c in ob.bound_box]
    return min(depths), max(depths)


def camera_facing(scene, magnitude: float = 6.75) -> tuple[float, float, float]:
    """Direction toward the camera at the contributor's dot-product scale."""
    toward = scene.camera.matrix_world.to_3x3() @ mathutils.Vector((0.0, 0.0, 1.0))
    return tuple(magnitude * toward.normalized())


class _Graph:
    def __init__(self, tree):
        self.tree = tree

    def node(self, kind, **inputs):
        n = self.tree.nodes.new(kind)
        for key, value in inputs.items():
            self.set(n, key, value)
        return n

    def set(self, n, key, value):
        socket = n.inputs[key] if isinstance(key, int) else n.inputs.get(key)
        if socket is None:
            raise KeyError(f"{n.bl_idname} has no input {key!r}")
        if isinstance(value, bpy.types.NodeSocket):
            self.tree.links.new(value, socket)
        else:
            socket.default_value = value

    def mix(self, blend, a, b, factor=1.0, clamp_result=False):
        n = self.node("ShaderNodeMix")
        n.data_type = "RGBA"
        n.blend_type = blend
        n.clamp_result = clamp_result
        for socket, value in zip([s for s in n.inputs if s.enabled], (factor, a, b)):
            if isinstance(value, bpy.types.NodeSocket):
                self.tree.links.new(value, socket)
            else:
                socket.default_value = value
        return next(s for s in n.outputs if s.enabled)

    def curve(self, image, r=None, g=None, b=None, c=None, tone="STANDARD"):
        n = self.node("CompositorNodeCurveRGB", Image=image)
        n.mapping.tone = tone
        for index, points in enumerate((r, g, b, c)):
            if points is None:
                continue
            curve = n.mapping.curves[index]
            while len(curve.points) > len(points):
                curve.points.remove(curve.points[-1])
            while len(curve.points) < len(points):
                curve.points.new(0.5, 0.5)
            for point, location in zip(curve.points, points):
                point.location = location
        n.mapping.update()
        return n.outputs[0]

    def ramp(self, factor, stops):
        n = self.node("ShaderNodeValToRGB", Factor=factor)
        elements = n.color_ramp.elements
        while len(elements) < len(stops):
            elements.new(0.5)
        for element, (position, colour) in zip(elements, stops):
            element.position = position
            element.color = colour
        return n.outputs["Color"]

    def bright_contrast(self, image, bright, contrast):
        return self.node("CompositorNodeBrightContrast", Image=image, Brightness=bright,
                         Contrast=contrast).outputs[0]

    def grey(self, image):
        return self.node("CompositorNodeHueSat", Image=image, Hue=0.5, Saturation=0.0, Value=1.0,
                         Factor=1.0).outputs[0]

    def masked(self, image, alpha):
        return self.node("CompositorNodeSetAlpha", Image=image, Alpha=alpha,
                         Type="Apply Mask").outputs[0]

    def denoise(self, image, normal=None, quality="Follow Scene"):
        n = self.node("CompositorNodeDenoise", Image=image, HDR=True, Prefilter="Accurate",
                      Quality=quality)
        if normal is not None:
            self.set(n, "Normal", normal)
        return n.outputs[0]

    def blur(self, image, size):
        return self.node("CompositorNodeBlur", Image=image, Size=size, Type="Gaussian",
                         **{"Extend Bounds": False}, Separable=True).outputs[0]

    def threshold(self, mask):
        return self.node("CompositorNodeDilateErode", Mask=mask, Size=2, Type="Threshold",
                         **{"Falloff Size": 2.5}, Falloff="Smooth").outputs[0]

    def dot(self, normal, direction):
        n = self.node("ShaderNodeVectorMath")
        n.operation = "DOT_PRODUCT"
        self.set(n, 0, normal)
        self.set(n, 1, direction)
        return n.outputs["Value"]

    def math(self, operation, a, b=0.0):
        n = self.node("ShaderNodeMath")
        n.operation = operation
        self.set(n, 0, a)
        self.set(n, 1, b)
        return n.outputs[0]


BLACK, WHITE = (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)


def _grey(v):
    return (v, v, v, 1.0)


def _unit(v):
    length = math.sqrt(sum(c * c for c in v))
    return tuple(c / length for c in v) if length > 1e-9 else tuple(v)


def build_group(geometry: dict, taps: dict | None = None) -> bpy.types.NodeTree:
    """(Re)build the grade group from mask geometry; tunables stay group inputs.

    `taps`, when given, receives each stage's output socket for diagnosis.
    """
    taps = {} if taps is None else taps
    old = bpy.data.node_groups.get(GROUP)
    if old is not None:
        bpy.data.node_groups.remove(old)
    tree = bpy.data.node_groups.new(GROUP, "CompositorNodeTree")
    face = tree.interface
    face.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    for name, kind in (("Image", "NodeSocketColor"), ("Alpha", "NodeSocketFloat"),
                       ("AO", "NodeSocketColor"), ("Normal", "NodeSocketVector"),
                       ("Position", "NodeSocketVector"), ("Depth", "NodeSocketFloat"),
                       ("Ungraded", "NodeSocketFloat")):
        face.new_socket(name, in_out="INPUT", socket_type=kind)
    for name, value in PARAMETERS:
        socket = face.new_socket(name, in_out="INPUT", socket_type="NodeSocketFloat")
        socket.default_value = value
    g = _Graph(tree)
    gi = tree.nodes.new("NodeGroupInput")
    go = tree.nodes.new("NodeGroupOutput")
    p = {s.name: s for s in gi.outputs if s.name}
    image, alpha, normal = p["Image"], p["Alpha"], p["Normal"]

    # ao: the curve sinks the AO midtones before the multiply.
    ao = g.denoise(g.curve(p["AO"], c=((0, 0), (0.373, 0.135), (0.836, 0.62), (1, 1))))
    out = g.mix("MULTIPLY", image, ao, p["AO Strength"], clamp_result=True)
    taps["ao"] = out

    # side: a mask from normal X below a third, grey, cut to the silhouette.
    side = g.curve(normal, r=((0, 1), (0.333, 0)), g=((0, 0), (1, 0)), b=((0, 0), (1, 0)))
    overlay = g.ramp(g.masked(g.grey(g.bright_contrast(side, -100.0, -0.2)), alpha),
                     ((0.0, BLACK), (1.0, WHITE)))
    out = g.mix("OVERLAY", out, overlay, p["Side Overlay"])
    taps["side_overlay"] = out
    darken = g.curve(g.grey(g.bright_contrast(side, -100.0, -69.0)),
                     r=((0, 1), (0.333, 0)), g=((0, 0), (1, 0)), b=((0, 0), (1, 0)),
                     c=((0, 0), (0.044, 0), (0.591, 1)), tone="FILMLIKE")
    out = g.mix("DARKEN", out, g.denoise(g.masked(darken, alpha), quality="High"), p["Side Darken"])
    taps["side_darken"] = out

    # grey: the whole normal pass at high contrast.
    grey = g.denoise(g.grey(g.bright_contrast(g.curve(normal), 39.0, 93.8)), normal, quality="High")
    out = g.mix("DARKEN", out, grey, p["Grey Darken"])
    taps["grey"] = out

    # height: Position Z over the building's height.
    sep = g.node("ShaderNodeSeparateXYZ", Vector=p["Position"])
    rise = g.node("ShaderNodeMapRange", Value=sep.outputs["Z"], **{"From Min": 0.0},
                  **{"From Max": geometry["height_top"]})
    height = g.ramp(rise.outputs["Result"], ((0.0, BLACK), (0.075, BLACK), (1.0, _grey(0.7627))))
    lift = g.bright_contrast(height, 0.0, 20.0)
    out = g.mix("DODGE", out, lift, p["Height Dodge"])
    taps["height"] = out

    # edge: depth Sobel, lightened by grazing normals and height.
    near, far = geometry["depth"]
    span = g.node("ShaderNodeMapRange", Value=p["Depth"], **{"From Min": near}, **{"From Max": far})
    sobel = g.node("CompositorNodeFilter", Image=span.outputs["Result"], Factor=1.0, Type="Sobel")
    edges = g.ramp(g.blur(sobel.outputs[0], (6.0, 6.0)), ((0.2, WHITE), (0.8, BLACK)))
    grazing = g.ramp(g.math("SUBTRACT", 4.2, g.math("ABSOLUTE", g.dot(normal, geometry["facing"]))),
                     ((0.0, BLACK), (1.0, WHITE)))
    edge = g.masked(g.mix("LIGHTEN", lift, g.mix("LIGHTEN", grazing, edges)), alpha)
    out = g.mix("MULTIPLY", out, edge, p["Edge"])
    out = g.mix("OVERLAY", out, g.ramp(edge, ((0.0, BLACK), (1.0, _grey(0.5)))), p["Edge"])
    taps["edge"] = out

    # lights: A on the lower faces toward light_a, B a cool rim lower still.
    smooth = bool(geometry.get("smooth_lights", False))
    low_a = g.ramp(height, ((0.0, WHITE), (0.647, BLACK)))
    if smooth:
        a = g.math("MAXIMUM", g.dot(normal, _unit(geometry["light_a"])), 0.0)
        a = g.mix("MULTIPLY", a, low_a, clamp_result=True)
        a = g.curve(g.denoise(a, normal), c=((0, 0.51), (1, 1)))
    else:
        a = g.mix("MULTIPLY", g.dot(normal, geometry["light_a"]), low_a)
        a = g.blur(g.threshold(g.denoise(a, normal)), (4.0, 4.0))
        a = g.mix("MULTIPLY", g.mix("MULTIPLY", a, WHITE), low_a)
        size = geometry["light_a_blur"]
        a = g.curve(g.blur(a, (size, size)), c=((0, 0.51), (1, 1)))
    out = g.mix("OVERLAY", out, g.masked(a, alpha), p["Light A"])
    taps["light_a"] = out
    low_b = g.ramp(height, ((0.495, WHITE), (0.647, BLACK)))
    if smooth:
        b = g.math("MAXIMUM", g.dot(normal, _unit(geometry["light_b"])), 0.0)
        b = g.mix("MULTIPLY", b, low_b, clamp_result=True)
        b = g.mix("MULTIPLY", b, geometry["light_b_colour"])
        b = g.curve(g.denoise(b, normal), c=((0, 0.505), (1, 1)))
    else:
        b = g.mix("MULTIPLY", g.dot(normal, geometry["light_b"]), low_b)
        b = g.blur(g.threshold(g.denoise(b)), (20.0, 20.0))
        b = g.mix("MULTIPLY", g.mix("MULTIPLY", b, geometry["light_b_colour"]), low_b)
        b = g.curve(g.blur(b, (1.0, 1.0)), c=((0, 0.505), (1, 1)))
    out = g.mix("OVERLAY", out, b, p["Light B"])
    taps["light_b"] = out

    # finish.
    out = g.node("CompositorNodeFilter", Image=out, Factor=p["Sharpen"], Type="Box Sharpen").outputs[0]
    out = g.node("CompositorNodeHueSat", Image=out, Hue=0.5, Saturation=p["Saturation"], Value=1.0,
                 Factor=1.0).outputs[0]
    out = g.node("CompositorNodeExposure", Image=out, Exposure=p["Exposure"]).outputs[0]
    floor = geometry["alpha_floor"]
    if floor is not None:
        out = g.masked(out, g.ramp(alpha, ((floor, BLACK), (1.0, WHITE))))
    out = g.mix("MIX", out, image, p["Ungraded"])
    tree.links.new(out, go.inputs["Image"])
    tree[MARK] = json.dumps(geometry, default=list)
    return tree


def occlusion_problem(scene, chosen: float | None = None) -> str | None:
    """Why `scene`'s AO pass would not measure contacts, or None. `chosen` is a distance the
    grade's caller named, which accepts even Blender's default."""
    world = getattr(scene, "world", None)
    if world is None:
        return f"scene {scene.name!r} has no world to hold the AO pass's occlusion distance"
    distance = world.light_settings.distance
    if distance == BLENDER_OCCLUSION_M and chosen != distance:
        return (f"scene {scene.name!r} keeps Blender's default occlusion distance of 10 m, so the "
                "grade's AO stage darkens whatever is enclosed, not its contacts; set "
                "world.light_settings.distance to the contacts' size first, or pass "
                "grade.build(..., distance=<metres>)")
    return None


def _occlusion(scene, distance: float | None) -> float | None:
    """Set the occlusion distance the caller named, or refuse the world's default."""
    if distance is None:
        problem = occlusion_problem(scene)
        if problem:
            raise ValueError(problem)
        return None
    distance = float(distance)
    if not math.isfinite(distance) or distance <= 0:
        raise ValueError(f"occlusion distance must be finite and positive, not {distance!r}")
    if getattr(scene, "world", None) is None:
        raise ValueError(occlusion_problem(scene))
    scene.world.light_settings.distance = distance
    return distance


def build(scene, subjects, values: dict | None = None, *, distance: float | None = None,
          **geometry) -> bpy.types.NodeTree:
    """Grade `scene`'s body: passes on, group built, scene compositor wired.

    `values` sets the group node's tunable inputs; `geometry` overrides mask
    geometry, which otherwise follows the scene's camera and subject. `distance`
    sets the world's occlusion distance in metres; without it a world still at
    Blender's default 10 m raises.
    """
    chosen = _occlusion(scene, distance)
    shape = dict(AUTHORED)
    shape["facing"] = camera_facing(scene)
    shape["depth"] = subject_depth(scene, subjects)
    shape.update(geometry)
    for view_layer in scene.view_layers:
        enable_passes(view_layer)
    group = build_group(shape)
    if chosen is not None:
        group[OCCLUSION] = chosen
    old = bpy.data.node_groups.get(TREE)
    if old is not None:
        bpy.data.node_groups.remove(old)
    tree = bpy.data.node_groups.new(TREE, "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    layers = tree.nodes.new("CompositorNodeRLayers")
    layers.scene = scene
    node = tree.nodes.new("CompositorNodeGroup")
    node.node_tree = group
    for source, target in (("Image", "Image"), ("Alpha", "Alpha"), ("Ambient Occlusion", "AO"),
                           ("Normal", "Normal"), ("Position", "Position"), ("Depth", "Depth")):
        tree.links.new(layers.outputs[source], node.inputs[target])
    for name, value in (values or {}).items():
        node.inputs[name].default_value = value
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(node.outputs["Image"], out.inputs["Image"])
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    link_ungraded(scene)
    return tree


def _group_node(scene):
    """The scene compositor's forge grade node, under any name: marked, or named from `GROUP` by a
    build before the mark."""
    tree = getattr(scene, "compositing_node_group", None)
    if tree is None:
        return None
    return next((n for n in tree.nodes if n.type == "GROUP" and n.node_tree is not None
                 and (n.node_tree.get(MARK) is not None or n.node_tree.name.startswith(GROUP))), None)


def rebuild(scene, subjects, *, distance: float | None = None, **geometry) -> bpy.types.NodeTree:
    """Rebuild the scene's grade at its group node's current values and the mask geometry it was
    built from, for a grade built before the group had an input it now needs. `geometry`
    overrides; a grade built before it recorded its geometry needs all of it given. `distance`
    is `build`'s, and defaults to the distance the grade recorded while the world still holds it."""
    node = _group_node(scene)
    if node is None:
        raise ValueError("the scene has no forge grade to rebuild")
    recorded = node.node_tree.get(MARK)
    if recorded is None and not geometry:
        raise ValueError(f"{node.node_tree.name} predates its geometry record; pass the geometry it "
                         "was built with, or build it again with grade.build")
    if json.loads(recorded or "{}").get("kind") == "linear":
        raise ValueError(f"{node.node_tree.name} is the linear compositor, not the body grade; "
                         "build it again with grade.linear")
    names = dict(PARAMETERS)
    values = {s.name: s.default_value for s in node.inputs if s.name in names}
    shape = {**json.loads(recorded or "{}"), **geometry}
    kept = node.node_tree.get(OCCLUSION)
    world = getattr(scene, "world", None)
    if distance is None and kept is not None and world is not None \
            and world.light_settings.distance == kept:
        distance = kept
    return build(scene, subjects, values, **({} if distance is None else {"distance": distance}),
                 **shape)


# ------------------------------------------------------------------ the D9: B linear compositor

LINEAR = "FORGE_Linear"
"""The shared linear compositor's group (`linear`). Its `MARK` record carries `"kind": "linear"`
so `_group_node`, `require_occlusion` and `link_ungraded` find it as they find the body grade."""
LINEAR_PARAMETERS: tuple[tuple[str, float], ...] = (("AO Strength", 0.45), ("Sharpen", 0.90))


def build_linear(blur_px: float, clamp: tuple[float, float],
                 interior: float = LINEAR_INTERIOR_ALPHA,
                 taps: dict | None = None) -> bpy.types.NodeTree:
    """(Re)build the linear compositor group on float, scene-linear pixels:

      To Straight -> the Forge 4-point AO curve multiplied in at `AO Strength` -> a
      coverage-aware interior unsharp mask: the luma over its local mean
      blur(luma * alpha) / blur(alpha), a Gaussian of `blur_px`, held inside `clamp` and
      multiplied in at `Sharpen` only where alpha > `interior`, so no edge pixel and no
      transparent neighbour moves -> the `Ungraded` AOV's surfaces back to the straight
      render -> Replace Alpha with the render's own alpha -> To Premultiplied.

    Nothing clamps the colour, so the view transform (Khronos PBR Neutral) rolls off what the
    lights put above 1. `taps` receives each stage's output socket for diagnosis."""
    taps = {} if taps is None else taps
    old = bpy.data.node_groups.get(LINEAR)
    if old is not None:
        bpy.data.node_groups.remove(old)
    tree = bpy.data.node_groups.new(LINEAR, "CompositorNodeTree")
    face = tree.interface
    face.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    for name, kind in (("Image", "NodeSocketColor"), ("Alpha", "NodeSocketFloat"),
                       ("AO", "NodeSocketColor"), ("Ungraded", "NodeSocketFloat")):
        face.new_socket(name, in_out="INPUT", socket_type=kind)
    for name, value in LINEAR_PARAMETERS:
        socket = face.new_socket(name, in_out="INPUT", socket_type="NodeSocketFloat")
        socket.default_value = value
    g = _Graph(tree)
    gi = tree.nodes.new("NodeGroupInput")
    go = tree.nodes.new("NodeGroupOutput")
    p = {s.name: s for s in gi.outputs if s.name}
    alpha = p["Alpha"]

    straight = g.node("CompositorNodePremulKey", Image=p["Image"], Type="To Straight").outputs[0]
    taps["straight"] = straight
    out = g.mix("MULTIPLY", straight, g.curve(p["AO"], c=AO_CURVE), p["AO Strength"])
    taps["ao"] = out

    luma = g.node("CompositorNodeRGBToBW", Image=out).outputs[0]
    size = (float(blur_px), float(blur_px))
    mean = g.math("DIVIDE", g.blur(g.math("MULTIPLY", luma, alpha), size),
                  g.math("MAXIMUM", g.blur(alpha, size), 0.001))
    ratio = g.math("DIVIDE", luma, g.math("MAXIMUM", mean, LINEAR_MEAN_FLOOR))
    ratio = g.math("MINIMUM", g.math("MAXIMUM", ratio, float(clamp[0])), float(clamp[1]))
    gate = g.math("MULTIPLY", g.math("GREATER_THAN", alpha, float(interior)), p["Sharpen"])
    out = g.mix("MULTIPLY", out, ratio, gate)
    taps["sharpen"] = out

    out = g.mix("MIX", out, straight, p["Ungraded"])
    out = g.node("CompositorNodeSetAlpha", Image=out, Alpha=alpha,
                 Type="Replace Alpha").outputs[0]
    out = g.node("CompositorNodePremulKey", Image=out, Type="To Premultiplied").outputs[0]
    tree.links.new(out, go.inputs["Image"])
    tree[MARK] = json.dumps({"kind": "linear", "blur_px": float(blur_px),
                             "clamp": [float(c) for c in clamp], "interior": float(interior)})
    return tree


def linear(scene, *, ao_strength: float, sharpen: float, blur_px: float,
           clamp: tuple[float, float], distance: float) -> bpy.types.NodeTree:
    """Composite `scene` through the shared linear compositor (`build_linear`): the AO pass on,
    the world's occlusion distance `distance` metres, the group wired between the render layers
    and the output, and the `UNGRADED` AOV linked when a view layer has it."""
    chosen = _occlusion(scene, distance)
    for view_layer in scene.view_layers:
        view_layer.use_pass_ambient_occlusion = True
    group = build_linear(blur_px, clamp)
    group[OCCLUSION] = chosen
    old = bpy.data.node_groups.get(TREE)
    if old is not None:
        bpy.data.node_groups.remove(old)
    tree = bpy.data.node_groups.new(TREE, "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    layers = tree.nodes.new("CompositorNodeRLayers")
    layers.scene = scene
    node = tree.nodes.new("CompositorNodeGroup")
    node.node_tree = group
    for source, target in (("Image", "Image"), ("Alpha", "Alpha"), ("Ambient Occlusion", "AO")):
        tree.links.new(layers.outputs[source], node.inputs[target])
    node.inputs["AO Strength"].default_value = float(ao_strength)
    node.inputs["Sharpen"].default_value = float(sharpen)
    out = tree.nodes.new("NodeGroupOutput")
    tree.links.new(node.outputs["Image"], out.inputs["Image"])
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    link_ungraded(scene)
    return tree


@contextmanager
def linear_graded(scene, **settings):
    """`linear(scene, **settings)` while the block runs. On exit the compositing switch and node
    group, the world's occlusion distance and the view layers' AO pass flags are what they were,
    and the compositor's node groups are gone."""
    kept = (scene.render.use_compositing, scene.compositing_node_group)
    world = scene.world
    distance = world.light_settings.distance if world is not None else None
    flags = [(layer, layer.use_pass_ambient_occlusion) for layer in scene.view_layers]
    # A saved building can already own both names. Keep its nodes and links alive.
    saved = [(name, bpy.data.node_groups.get(name)) for name in (TREE, LINEAR)]
    try:
        for name, tree in saved:
            if tree is not None:
                tree.name = name + ".source"
        linear(scene, **settings)
        yield
    finally:
        scene.render.use_compositing, scene.compositing_node_group = kept
        for name in (TREE, LINEAR):
            tree = bpy.data.node_groups.get(name)
            if tree is not None and all(tree != old for _, old in saved):
                bpy.data.node_groups.remove(tree)
        for name, tree in saved:
            if tree is not None:
                tree.name = name
        if world is not None:
            world.light_settings.distance = distance
        for layer, flag in flags:
            layer.use_pass_ambient_occlusion = flag


def require_occlusion(scene) -> None:
    """Raise when the scene's grade, compositing on, reads an AO pass at Blender's default 10 m
    that its caller did not choose. A render calls this on the base pass."""
    node = _group_node(scene) if getattr(getattr(scene, "render", None), "use_compositing", False) else None
    if node is None:
        return
    problem = occlusion_problem(scene, node.node_tree.get(OCCLUSION))
    if problem:
        raise ValueError(f"{node.node_tree.name}: {problem}")


def link_ungraded(scene) -> bool:
    """Feed the view layers' `UNGRADED` AOV to the scene's grade. `build` calls this, and so does
    a material that writes the AOV once it has added it, so either may come first. False when the
    scene has no grade or no view layer has the AOV; raises on a grade too old to take it
    (`rebuild`)."""
    node = _group_node(scene)
    if node is None:
        return False
    tree = scene.compositing_node_group
    layers = next((n for n in tree.nodes if n.type == "R_LAYERS"), None)
    source = layers.outputs.get(UNGRADED) if layers else None
    if source is None:
        return False
    target = node.inputs.get("Ungraded")
    if target is None:
        raise ValueError(f"{node.node_tree.name} predates its Ungraded input; rebuild it (grade.rebuild)")
    tree.links.new(source, target)
    return True


def require_ungraded(scene, materials) -> None:
    """Raise when one of `materials` writes the `UNGRADED` AOV and the scene's grade, compositing
    on, does not take it: the grade would repaint that surface."""
    node = _group_node(scene) if getattr(getattr(scene, "render", None), "use_compositing", False) else None
    if node is None:
        return
    writers = sorted({m.name for m in materials if m.node_tree is not None and any(
        n.bl_idname == "ShaderNodeOutputAOV" and n.aov_name == UNGRADED for n in m.node_tree.nodes)})
    target = node.inputs.get("Ungraded")
    if writers and (target is None or not target.is_linked):
        raise ValueError(f"{', '.join(writers)} keep their colour through the grade's Ungraded input, "
                         f"which {node.node_tree.name} lacks or nothing feeds; call grade.link_ungraded")

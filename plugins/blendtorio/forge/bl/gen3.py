"""Finish building bodies inside their existing Cycles render.

The five-machine study fitted display-space adjustments to individual parts. Use its
role coefficients here, never its material indices or screen rectangles. Keep one
response per material across poses. Building fits use the finished PNG of pose zero.
"""
from contextlib import contextmanager
import os
import re


# Midtones, highlights, detail suppression, chroma, cool shift, recess.
# The study's seventh control blended back to the original. Here the original
# Forge grade is already the starting image, so there is no second image to mix.
PROFILES = {
    "lead":    (.2511, -.1364, .0237, -.2808, .1834, .0274),
    "paint":   (-.3595, .6025, .5983, -.0866, .5560, .4737),
    "bronze":  (-.1811, -.1485, -.0382, -.3868, .4971, -.1344),
    "copper":  (-.0289, -.2977, -.0034, -.2398, .2251, .0445),
    "drive":   (-.2145, .6739, -.0949, -.0607, -.0032, .4450),
    "gear":    (-.2694, -.4657, .2180, -.3516, .2324, .0975),
    "steel":   (.1274, -.0309, -.0315, -.1587, .0980, .0577),
    "frame":   (-.5450, -.1325, .0237, -.1933, .0017, .1731),
    "trim":    (-.1134, -.2690, .0781, -.3055, .0689, .2060),
    "roller":  (.0650, .0972, -.0693, -.0698, -.0053, .0774),
    "shank":   (.3849, .3683, -.1736, -.2656, -.0007, .1640),
    "impact":  (1.1629, .4430, -.2800, -.8891, .7918, .4227),
    "timber":  (.10, .18, -.12, .04, 0., .04),
    "masonry": (.08, .05, -.12, .04, 0., .02),
    "clay":    (.04, .08, -.18, .05, 0., 0.),
    "shell":   (0., .08, -.20, .12, 0., 0.),
}

# Specific parts take precedence over generic metal names.
RULES = (
    ("impact", "impact striker struck"),
    ("shank", "shank"),
    ("paint", "paint painted enamel"),
    ("drive", "crank flywheel drive piston screw"),
    ("roller", "roller rollers"),
    ("gear", "gear gears pinion cog"),
    ("lead", "lead leaden pewter"),
    ("bronze", "bronze brass"),
    ("copper", "copper"),
    ("timber", "timber wood oak"),
    ("clay", "clay mud terracotta"),
    ("masonry", "brick firebrick marl"),
    ("shell", "reactorshell"),
    ("frame", "underframe plinth chassis"),
    ("trim", "trim rivet rivets bolts"),
    ("steel", "steel iron"),
)
PROTECTED = set("tint glow light lamp emission emissive flame fire smoke glass pane water fluid fx steam salts hot".split())
BUILDING_PROTECTED = PROTECTED | {"flames", "ember", "embers", "liquid", "meniscus", "aeration"}
BUILDING_ROLES = {"timber", "clay", "masonry", "shell"}
CHANNELS = ("ForgeTone", "ForgeFinish", "ForgeMask")


def coefficients(key, tuning=None):
    """Adjust the building response without changing the shared item coefficients."""
    profile = PROFILES[key]
    if tuning is None:
        return profile
    if key in tuning:
        return tuning[key]
    return tuple(v * factor for v, factor in zip(profile, tuning["scales"], strict=True))


def role(name, override=None, *, building=True):
    """Return a supported material role, or leave an unknown finish alone."""
    if override is not None:
        if override == "hold":
            return None
        if override not in PROFILES:
            raise ValueError(f"{name}: unknown forge_grade_role {override!r}")
        return override
    # Split CarbonSteel and CCViewportGlass before checking for protected effects.
    tokens = name
    if building:
        tokens = re.sub(r"([A-Z])([A-Z][a-z])", r"\1 \2", tokens)
        tokens = re.sub(r"([a-z])([A-Z])", r"\1 \2", tokens)
    words = set(re.findall("[a-z]+", tokens.lower()))
    if words & (BUILDING_PROTECTED if building else PROTECTED) or ("struck" in words and "steel" not in words):
        return None
    if building:
        if {"bright", "tread"} <= words or {"burnished", "plate"} <= words:
            return "trim"
        if {"reactor", "shell"} <= words or {"rolled", "bands"} <= words:
            return "shell"
        if {"wiped", "saddle"} <= words or {"blackened", "guard"} <= words:
            return "steel"
    key = next((key for key, names in RULES if (building or key not in BUILDING_ROLES)
                and words.intersection(names.split())), None)
    if "moving" in words and key in {"copper", "steel", "gear", "bronze"}:
        return "drive"
    return key


def _materials(scene, ungraded, tuning=None):
    used = {slot.material for obj in scene.objects for slot in obj.material_slots if slot.material}
    for mat in sorted(used, key=lambda m: m.name):
        tree = mat.node_tree
        if not tree or not tree.is_editable:
            continue
        outputs = {n.aov_name for n in tree.nodes if n.bl_idname == "ShaderNodeOutputAOV"}
        if ungraded in outputs:
            continue
        key = role(mat.name, mat.get("forge_grade_role"), building=tuning is not None)
        if os.environ.get("FORGE_GEN3_DIAGNOSTICS") == "1":
            print(f"[gen3] {mat.name} -> {key or 'hold'} {coefficients(key, tuning) if key else ''}")
        if key:
            yield tree, key


def _finish(g, layers, image, *, gain=None, controls=None):
    """Work in straight scene-linear RGB. Keep the original coverage and HDR whites."""
    def grey(c):
        return g.node("CompositorNodeRGBToBW", Image=c).outputs[0]

    def mul(a, b):
        return g.math("MULTIPLY", a, b)

    def sub(a, b):
        return g.math("SUBTRACT", a, b)

    def add(a, b):
        return g.math("ADD", a, b)

    def soft(v):
        x = g.math("MINIMUM", 1., g.math("MAXIMUM", 0., v))
        return mul(mul(x, x), sub(3., mul(2., x)))

    def channels(name):
        return g.node("ShaderNodeSeparateXYZ", Vector=layers[name]).outputs

    alpha = layers["Alpha"]
    base = g.node("CompositorNodePremulKey", Image=image, Type="To Straight").outputs[0]
    v = grey(base)
    mask = layers["ForgeMask"]
    # Colour sockets store positive coefficients biased by one. Subtract their
    # sample coverage, not 1, so the response vanishes outside written pixels.
    mid, high, recess = (sub(x, mask) for x in channels("ForgeTone"))
    detail, chroma, cool = (sub(x, mask) for x in channels("ForgeFinish"))
    ao = grey(layers["Ambient Occlusion"])
    # Approximate display luminance for the study's shadow and highlight gates.
    y = g.math("SQRT", g.math("MAXIMUM", 0., v))
    room = mul(soft(mul(y, 12.)), soft(mul(sub(.93, y), 4.4)))
    lit = mul(room, add(.47, mul(.53, ao)))
    shape = soft(mul(sub(y, .14), 2.4))
    spec = soft(mul(grey(layers["Glossy Direct"]), 8.))
    size = (3., 3.)
    avg = g.math("DIVIDE", g.blur(mul(v, mask), size),
                 g.math("MAXIMUM", .001, g.blur(mask, size)))
    delta = sub(avg, v)
    edge = soft(mul(delta, -12.))
    peak = add(mul(.40, shape), add(mul(.35, spec), mul(.25, edge)))
    # The fit was in display levels. Scale by the local slope of y², and
    # attenuate it for a generic material instead of a hand-picked part.
    lift = mul(lit, add(mul(.094, mid), mul(.157, mul(peak, high))))
    shade = mul(mul(sub(1., ao), soft(mul(sub(.45, y), 2.8))), mul(.055, recess))
    shift = mul(y, sub(lift, mul(room, shade)))
    limit = mul(.18, v)
    fine = g.math("MAXIMUM", mul(-1., limit), g.math("MINIMUM", limit, delta))
    shift = add(shift, mul(mul(room, detail), fine))
    color = g.mix("SUBTRACT", base, v)
    out = g.mix("ADD", base, g.mix("MULTIPLY", color, mul(.30, chroma)))
    tint = g.mix("MULTIPLY", (-.76, .125, 1., 1.), mul(mul(y, lit), mul(.031, cool)))
    out = g.mix("ADD", g.mix("ADD", out, shift), tint)
    if gain is not None:
        # Fade the material correction out of the deepest shadows and mixed edges.
        strength = mul(soft(mul(y, 5.)), soft(mask))
        out = g.mix("MULTIPLY", out, add(sub(1., mask), gain), strength)
    if controls is not None:
        # Linear interpolation through ordered luma knots preserves shading.
        # The toe cannot darken, and black and HDR whites stay fixed.
        from .building_fit import KNOTS
        level = g.math("MAXIMUM", 0., grey(out))
        divisor = g.math("MAXIMUM", .0000001, level)
        scale = 1.
        for left, centre, right in zip(KNOTS, KNOTS[1:], KNOTS[2:]):
            up = mul(sub(level, left), 1. / (centre - left))
            down = mul(sub(right, level), 1. / (right - centre))
            weight = g.math("MAXIMUM", 0., g.math("MINIMUM", up, down))
            band = g.math("DIVIDE", mul(centre, weight), divisor)
            adjust = mul(band, 0.)
            controls.append(adjust.node.inputs[1])
            scale = add(scale, adjust)
        out = g.mix("MULTIPLY", out, scale, soft(mask))
        # Work in approximate display light so a reflection beside a dark
        # part does not dominate its local mean. Ignore glass and empty space.
        light = g.math("SQRT", g.math("MAXIMUM", 0., grey(out)))
        radius = (6., 6.)
        local = g.math("DIVIDE", g.blur(mul(light, mask), radius),
                       g.math("MAXIMUM", .001, g.blur(mask, radius)))
        diff = g.math("DIVIDE", sub(light, local), add(local, .055))
        # Lift small ridges inside recesses. Only allow the darker side of a
        # transition to deepen above the toe. Ease out before specular whites.
        floor = mul(-.19, soft(mul(sub(light, .165), 10.)))
        contrast = g.math("MAXIMUM", floor, g.math("MINIMUM", .50, mul(1.45, diff)))
        fade = mul(soft(mul(sub(.60, light), 4.)), soft(mask))
        response = mul(sub(1., mul(.4, detail)), contrast)
        adjustment = mul(mul(response, fade), 0.)
        controls.append(adjustment.node.inputs[1])
        out = g.mix("MULTIPLY", out, add(1., adjustment))
    out = g.node("CompositorNodeSetAlpha", Image=out, Alpha=alpha, Type="Replace Alpha").outputs[0]
    out = g.node("CompositorNodePremulKey", Image=out, Type="To Premultiplied").outputs[0]
    return g.mix("MIX", image, out, g.math("GREATER_THAN", alpha, .995))


def _grime_inputs(shader, key, tuning):
    """Leave linked fields and shaders outside the building palette alone."""
    scale = (tuning or {}).get("grime", {}).get(key)
    if scale is None:
        return
    for node in shader.nodes:
        if node.type != "GROUP" or node.inputs.get("Bare Color") is None:
            continue
        socket = node.inputs.get("Grime")
        if socket is not None and not socket.is_linked and socket.type == "VALUE":
            yield socket, socket.default_value * scale


def _soften_reflections(g, layers):
    """Reduce bright direct reflections before the body grade measures the image."""
    base = layers["Image"]
    destinations = [link.to_socket for link in base.links]
    gloss = g.mix("MULTIPLY", layers["Glossy Direct"], layers["Glossy Color"])
    light = g.node("CompositorNodeRGBToBW", Image=base).outputs[0]
    ramp = g.math("MULTIPLY", g.math("SUBTRACT", light, .105), 2.)
    strength = g.math("MINIMUM", .44, g.math("MAXIMUM", 0., ramp))
    softened = g.mix("SUBTRACT", base, gloss, strength)
    for dest in destinations:
        g.tree.links.new(softened, dest)


@contextmanager
def optimised(scene, *, tuning=None):
    """Add temporary material outputs to the active Forge body compositor only."""
    source = getattr(scene, "compositing_node_group", None)
    if not (source and getattr(source, "nodes", None) and scene.render.use_compositing):
        yield
        return
    import bpy
    from . import grade

    if not grade._group_node(scene):
        yield
        return
    output = next((n for n in source.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
    layers = [n for n in source.nodes if n.type == "R_LAYERS"]
    if (len(layers) != 1 or layers[0].scene != scene or not output
            or not output.inputs.get("Image") or not output.inputs["Image"].is_linked):
        yield
        return
    layer = scene.view_layers.get(layers[0].layer) or bpy.context.view_layer
    materials = list(_materials(scene, grade.UNGRADED, tuning))
    if not materials:
        yield
        return
    gains = (tuning or {}).get("gain", {})
    channels = CHANNELS + (("ForgeGain",) if gains else ())
    if any(layer.aovs.get(name) for name in channels):
        raise ValueError(f"Gen 3 needs unused view-layer AOV names {channels}")
    active, glossy = layer.active_aov_index, layer.use_pass_glossy_direct
    soften = tuning is not None and scene.get("forge_soften_reflections", False)
    glossy_color = layer.use_pass_glossy_color
    passes, writers, selected, grime = [], [], [], []
    tree = source.copy()
    try:
        scene.compositing_node_group = tree
        layer.use_pass_glossy_direct = True
        if soften:
            layer.use_pass_glossy_color = True
        for name in channels:
            entry = layer.aovs.add()
            passes.append(entry)
            entry.name = name
            entry.type = "VALUE" if name in ("ForgeMask", "ForgeGain") else "COLOR"
        for shader, key in materials:
            selected.append((shader, shader.nodes.active))
            for socket, value in _grime_inputs(shader, key, tuning):
                grime.append((socket, socket.default_value))
                socket.default_value = value
            mid, high, detail, chroma, cool, recess = coefficients(key, tuning)
            for name, values in zip(channels, ((mid, high, recess), (detail, chroma, cool), None, None)):
                node = shader.nodes.new("ShaderNodeOutputAOV")
                writers.append((shader, node))
                node.aov_name = name
                if values is None:
                    node.inputs["Value"].default_value = gains.get(key, 1.) if name == "ForgeGain" else 1.
                else:
                    node.inputs["Color"].default_value = tuple(1. + x for x in values) + (1.,)
        layer.update_render_passes()
        layer.update()
        sockets = tree.nodes[layers[0].name].outputs
        target = tree.nodes[output.name].inputs["Image"]
        controls = [] if tuning is not None else None
        result = _finish(grade._Graph(tree), sockets, target.links[0].from_socket,
                         gain=sockets["ForgeGain"] if gains else None, controls=controls)
        tree.links.new(result, target)
        if soften:
            _soften_reflections(grade._Graph(tree), sockets)
        yield controls
    finally:
        for socket, value in reversed(grime):
            socket.default_value = value
        scene.compositing_node_group = source
        bpy.data.node_groups.remove(tree)
        for shader, node in reversed(writers):
            shader.nodes.remove(node)
        for shader, node in selected:
            shader.nodes.active = node
        for entry in reversed(passes):
            layer.aovs.remove(entry)
        layer.active_aov_index = active
        layer.use_pass_glossy_direct = glossy
        if soften:
            layer.use_pass_glossy_color = glossy_color
        layer.update_render_passes()
        layer.update()

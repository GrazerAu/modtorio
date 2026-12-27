"""Build reusable Core finishes and project overrides in Blender.

Use material() for a scene. Run build_blend() only in a disposable library worker.
"""
from __future__ import annotations

import json
from pathlib import Path

from forge import core_library, paths


def _engine_metal(name, args, moving):
    """`args` are look and wear keys of Forge's metal schema, `runs` ("rust", "verdigris" or
    "none") and `grime` among them. `inputs` sets group inputs the schema has no key for by their
    socket name, such as `Per Part`."""
    from forge.bl import materials as engine

    # Every look and wear key is given, so the base record only names the family.
    keys = {**args.pop("_common"), **args}
    inputs = keys.pop("inputs", {})
    m = engine.get("lead", name, **keys)
    _set(next(n for n in m.node_tree.nodes if n.type == "GROUP"
              and n.node_tree.get("forge_family") == "metal"), inputs)
    return _twin(m) if moving else m


def _edge_worn(name, args, moving):
    """Polish convex edges with the worn bronze colour. Noise breaks up the rubbed border."""
    from forge.bl.materials.wear import Wire, anchored

    m = _bronze_cast(name, args["body"], moving)
    rubbed = args["rubbed"]
    nt = m.node_tree
    shader = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    w = Wire(nt, local=moving)
    p = anchored(w)
    inside = w.node("ShaderNodeAmbientOcclusion", samples=16, inside=True, only_local=True)
    inside.inputs["Distance"].default_value = args["reach"]
    near = w.remap(w.sub(1.0, inside.outputs["AO"]), 0.0, 0.5)
    handled = w.remap(w.noise(p, args["stretch"], 2.0), 0.42, 0.58, smooth=True)
    fray = w.mul(w.sub(w.noise(p, args["nick"], 3.0, 0.6), 0.5), args["fray"])
    least = w.mix_float(handled, args["spared"], args["worn"])
    mask = w.mul(w.remap(w.sub(w.add(near, fray), least), 0.0, args["soft"], smooth=True),
                 args["amount"])
    colour = shader.inputs["Base Color"]
    nt.links.new(w.mix_color(mask, colour.links[0].from_socket, rubbed), colour)
    rough = shader.inputs["Roughness"]
    nt.links.new(w.mix_float(mask, rough.default_value, args["rough"]), rough)
    return _certified(m) if moving else m


def _twin(m, build=None):
    """Point `m` at its group's twin in the part's own coordinates."""
    from forge.bl.materials import wear

    # Rebuilding the same local family for every finish clears and rewires its shared graph.
    import bpy

    tree = m.node_tree.get_output_node("CYCLES").inputs["Surface"].links[0].from_node.node_tree
    twin = bpy.data.node_groups.get(tree.name + wear.LOCAL_SUFFIX)
    if twin and twin.get("forge_coordinates") == "local" and twin.get("forge_family") == tree.get("forge_family"):
        build = lambda: twin
    wear.localize(m, build=build)
    return _certified(m)


def _certified(m):
    """`m`, or an error when it still reads the scene, as Forge's `finish-certified` gate would
    refuse it."""
    from forge import finish

    readers, own = [], []
    finish.world_reads([m.node_tree.get_output_node("CYCLES").inputs["Surface"]],
                       readers=readers, own=own)
    bad = {n.name for n in readers} | {n.name for n in own if not finish.attached_sampler(n)}
    if bad:
        raise ValueError(f"{m.name} still reads the scene through {', '.join(sorted(bad))}")
    return m


def _new(name):
    """An empty material `name`: its tree, Principled shader and output."""
    import bpy

    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    shader = nt.nodes.new("ShaderNodeBsdfPrincipled")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    nt.links.new(shader.outputs["BSDF"], out.inputs["Surface"])
    return m, nt, shader, out


def _set(node, values):
    for socket, value in values.items():
        node.inputs[socket].default_value = (*value, 1.0) if isinstance(value, list) else value


def _bump(nt, shader, noise, values):
    bump = nt.nodes.new("ShaderNodeBump")
    _set(bump, values)
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], shader.inputs["Normal"])


def _bumped(name, args, moving):
    """One flat colour under a fine noise bump, with a matte surface. The noise reads
    the part's generated coordinates, so the same graph serves a moving part."""
    m, nt, shader, _ = _new(name)
    _set(shader, args["bsdf"])
    noise = nt.nodes.new("ShaderNodeTexNoise")
    _set(noise, args["noise"])
    _bump(nt, shader, noise, args["bump"])
    return m


def _pane(name, args, moving):
    """Glass that is clear but for the small `opaque` share of a smoky transmissive shader."""
    m, nt, shader, out = _new(name)
    _set(shader, args["bsdf"])
    clear = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = args["opaque"]
    nt.links.new(clear.outputs[0], mix.inputs[1])
    nt.links.new(shader.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    m.surface_render_method = "BLENDED"
    return m


def _oily(name, args, moving):
    """A mottled finish, darker in recesses, with a fine grain: oily rubber, or with `spots` the
    aged ivory of a gauge face. Its noise samples world position: the source samples an empty that
    stands at the world origin."""
    if moving:
        raise ValueError(f"{name.partition('|moving')[0]} reads world position and scene occlusion, "
                         "so its texture would slide on a moving part")
    m, nt, shader, _ = _new(name)
    _set(shader, args["bsdf"])
    position = nt.nodes.new("ShaderNodeNewGeometry").outputs["Position"]
    mottle, grain = (nt.nodes.new("ShaderNodeTexNoise") for _ in range(2))
    for node, values in ((mottle, args["mottle"]), (grain, args["grain"])):
        _set(node, values)
        nt.links.new(position, node.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    for stop, (at, colour) in zip(ramp.color_ramp.elements, args["ramp"], strict=True):
        stop.position, stop.color = at, (*colour, 1.0)
    occlusion = nt.nodes.new("ShaderNodeAmbientOcclusion")
    occlusion.samples = args["occlusion"]["samples"]
    occlusion.inputs["Distance"].default_value = args["occlusion"]["Distance"]
    shade = nt.nodes.new("ShaderNodeMix")
    shade.data_type, shade.blend_type = "RGBA", "MULTIPLY"
    shade.inputs[0].default_value = args["occlusion"]["Factor"]
    nt.links.new(mottle.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], shade.inputs[6])
    nt.links.new(occlusion.outputs["AO"], shade.inputs[7])
    nt.links.new(shade.outputs[2], shader.inputs["Base Color"])
    if "spots" in args:
        _spotted(nt, shader, position, args["spots"])
    _bump(nt, shader, grain, args["bump"])
    return m


def _spotted(nt, shader, position, values):
    """Lay `colour` over the shader's base colour where the `noise` passes the grey `ramp`."""
    noise = nt.nodes.new("ShaderNodeTexNoise")
    _set(noise, values["noise"])
    nt.links.new(position, noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    for stop, (at, grey) in zip(ramp.color_ramp.elements, values["ramp"], strict=True):
        stop.position, stop.color = at, (grey, grey, grey, 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    spots = nt.nodes.new("ShaderNodeMixRGB")
    socket = shader.inputs["Base Color"]
    nt.links.new(ramp.outputs["Color"], spots.inputs[0])
    nt.links.new(socket.links[0].from_socket, spots.inputs[1])
    spots.inputs[2].default_value = (*values["colour"], 1.0)
    nt.links.new(spots.outputs[0], socket)


def _glowing(name, args, moving):
    """One flat colour that gives off its own light. The strength is a steady middle value: a build
    keys any flicker on its own copy and lists the part in Forge's glow pass."""
    m, _, shader, _ = _new(name)
    _set(shader, args["bsdf"])
    return m


class _Graph:
    """Terse wiring: every argument may be an output socket or a constant."""

    def __init__(self, tree, shader, moving=False):
        self.tree, self.shader = tree, shader
        if moving:
            from .materials.wear import Wire
            self.position = Wire(tree, local=True).position()
        else:
            self.position = self.node("ShaderNodeTexCoord").outputs["Object"]

    def node(self, kind, **props):
        n = self.tree.nodes.new(kind)
        for key, value in props.items():
            setattr(n, key, value)
        return n

    def feed(self, socket, value):
        if hasattr(value, "is_linked"):
            self.tree.links.new(value, socket)
        elif socket.type == "RGBA":
            socket.default_value = (*value, 1.0)
        else:
            socket.default_value = value

    def mix(self, a, b, factor=1.0, blend="MULTIPLY"):
        n = self.node("ShaderNodeMixRGB", blend_type=blend)
        for socket, value in zip(n.inputs, (factor, a, b)):
            self.feed(socket, value)
        return n.outputs[0]

    def noise(self, scale, detail, rough, stretch=None):
        vector = self.position
        if stretch:
            n = self.node("ShaderNodeVectorMath", operation="MULTIPLY")
            self.feed(n.inputs[0], vector)
            self.feed(n.inputs[1], stretch)
            vector = n.outputs[0]
        n = self.node("ShaderNodeTexNoise")
        for key, value in (("Vector", vector), ("Scale", scale), ("Detail", detail), ("Roughness", rough)):
            self.feed(n.inputs[key], value)
        return n.outputs[0]

    def ramp(self, value, *stops):
        n = self.node("ShaderNodeValToRGB")
        self.feed(n.inputs[0], value)
        elements = n.color_ramp.elements                 # a new ramp has two
        for i, (at, colour) in enumerate(stops):
            element = elements[i] if i < len(elements) else elements.new(at)
            element.position = at
            element.color = (*colour, 1.0)
        return n.outputs[0]

    def bump(self, height, strength, distance, normal=None):
        n = self.node("ShaderNodeBump")
        for key, value in (("Height", height), ("Strength", strength), ("Distance", distance), ("Normal", normal)):
            if value is not None:
                self.feed(n.inputs[key], value)
        return n.outputs[0]


def _painted(g, name, neutral):
    """The mesh's own `name` colour, or `neutral` where the mesh has none.

    A missing attribute reads black, so the Attribute node's Factor (the mean of its channels) tells;
    its alpha is 1 either way."""
    paint = g.node("ShaderNodeAttribute", attribute_name=name)
    absent = g.node("ShaderNodeMath", operation="LESS_THAN")
    g.feed(absent.inputs[0], paint.outputs["Factor"])
    g.feed(absent.inputs[1], 1e-4)
    return g.mix(paint.outputs["Color"], neutral, absent.outputs[0], "MIX")


def _flue(name, args, moving):
    """Grained stone or lime with grain, block tone, runoff, rain streaks and salt.

    A build may paint three colour attributes: `fired_batch`, each block's own tone; `runoff`, rain
    darkening; `salt_zone`, where salt blooms. A mesh without the first two takes `neutral`, and one
    without `salt_zone` has no salt. Never paint `fired_batch` or `runoff` fully black: that reads as
    absent. Moving grain follows the part through bends."""
    m, nt, shader, _ = _new(name)
    g = _Graph(nt, shader, moving)
    neutral, bumps = args["neutral"], args["bumps"]
    coarse = g.noise(args["grain"], 5.0, 0.74)
    col = g.ramp(coarse, (0.22, args["dark"]), (0.78, args["light"]))
    for paint in ("fired_batch", "runoff"):
        col = g.mix(col, _painted(g, paint, neutral[paint]))
    if "wash" in args:
        col = g.mix(col, args["wash"])
    streak = g.noise(8.0, 4.0, 0.645, (1.68, 1.68, 0.19))
    col = g.mix(col, g.ramp(streak, (0.348, (0.55, 0.53, 0.505)), (0.66, (1.11, 1.09, 1.035))), args["streaks"])
    patches = g.noise(9.0, 4.0, 0.645, (1.29, 1.29, 0.38))
    salt = g.mix(g.node("ShaderNodeAttribute", attribute_name="salt_zone").outputs["Color"],
                 g.ramp(patches, (0.5, (0.0, 0.0, 0.0)), (0.65, (0.87, 0.87, 0.87))))
    col = g.mix(col, (0.52, 0.436, 0.32), salt, "MIX")
    for shade in args.get("bed", ()):
        col = g.mix(col, shade)
    normal = g.bump(g.noise(282.0, 2.0, 0.5), 0.48, bumps[0])
    normal = g.bump(coarse, 0.52, bumps[1], normal)
    normal = g.bump(g.noise(74.0, 4.0, 0.645), 0.42, 0.005, normal)
    g.feed(g.shader.inputs["Base Color"], col)
    g.feed(g.shader.inputs["Roughness"], args["rough"])
    g.feed(g.shader.inputs["Normal"], normal)
    return _certified(m) if moving else m


def _quarrel(name, args, moving):
    """Warm sandstone with grain anchored to the part."""
    m, nt, shader, _ = _new(name)
    g = _Graph(nt, shader, moving)
    grain = g.noise(24.0, 5.0, 0.5)
    g.feed(g.shader.inputs["Base Color"],
           g.ramp(grain, (0.0, (0.1911, 0.14651, 0.09457)), (1.0, (0.585, 0.4485, 0.2895))))
    g.feed(g.shader.inputs["Roughness"], 0.8)
    g.feed(g.shader.inputs["Normal"], g.bump(grain, 0.42, 0.009))
    return _certified(m) if moving else m


def _unweathered(name, args, moving):
    """Uniform timber stays the same shade as shafts and gears turn."""
    return _timber_photo(name, {**args, "spread": 0.0}, moving)


def _over(m, moving=False):
    """A `_Graph` on `m`, its shader, and the socket that feeds the shader's base colour."""
    shader = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    return _Graph(m.node_tree, shader, moving), shader, shader.inputs["Base Color"].links[0].from_socket


def _math(g, operation, *values):
    n = g.node("ShaderNodeMath", operation=operation)
    for socket, value in zip(n.inputs, values):
        g.feed(socket, value)
    return n.outputs[0]


def _range(g, value, low, high):
    n = g.node("ShaderNodeMapRange")
    for key, v in (("Value", value), ("From Min", low), ("From Max", high)):
        g.feed(n.inputs[key], v)
    return n.outputs["Result"]


def _faded(g, timber, args):
    """The timber under the paint, bleached for owner paint."""
    n = g.node("ShaderNodeHueSaturation")
    for key, value in (("Saturation", args["saturation"]), ("Value", args["value"]), ("Color", timber)):
        g.feed(n.inputs[key], value)
    return n.outputs[0]


def _coat(g):
    """1 where the part takes paint. A build leaves wood bare by setting the mesh's `owner_bare`
    attribute to 1 there; a mesh without the attribute is painted all over."""
    bare = g.node("ShaderNodeAttribute", attribute_name="owner_bare")
    return _math(g, "SUBTRACT", 1.0, bare.outputs["Factor"])


def _mask_out(g, coverage, aov):
    """Send the paint's coverage to the render pass `aov`, which a tint sheet is cut from."""
    g.feed(g.node("ShaderNodeOutputAOV", aov_name=aov).inputs["Value"], coverage)


def _mill_paint(name, args, moving):
    """Paint for the owner's colour: brushed and sun-faded, chipped through and worn off convex
    edges, over bleached timber. `paint` is the neutral grey its bundle renders with, so the game's
    tint gives the colour through the coverage that `aov` carries. `owner_bare` places the coat."""
    m = _unweathered(name, args, moving)
    g, shader, timber = _over(m, moving)
    detail, rough = args["detail"], args["rough"]
    brush = g.noise(args["brush"], detail, rough, args["brush_stretch"])
    chips, patches, sun = (g.noise(args[k], detail, rough) for k in ("chips", "patches", "sun"))
    pointed = g.node("ShaderNodeNewGeometry").outputs["Pointiness"]
    edge = _math(g, "MULTIPLY", 0.17, _range(g, pointed, 0.5, 0.58))
    body = _math(g, "ADD", _math(g, "MULTIPLY", 0.63, chips), _math(g, "MULTIPLY", 0.37, patches))
    body = _math(g, "ADD", body, _math(g, "MULTIPLY", 0.24, _math(g, "SUBTRACT", brush, 0.5)))
    left = _math(g, "SUBTRACT", body, _math(g, "ADD", edge, args["scuff"]))
    coverage = _math(g, "MULTIPLY", _range(g, left, *args["worn"]), _coat(g))
    shade = _math(g, "ADD", 0.155, _math(g, "ADD", _math(g, "MULTIPLY", 0.55, brush),
                                         _math(g, "MULTIPLY", 0.75, sun)))
    colour = g.node("ShaderNodeRGB", name="Player colour", label="Player colour")
    colour.outputs[0].default_value = (*args["paint"], 1.0)
    paint = g.mix(colour.outputs[0], shade)
    paint = g.mix(paint, args["chalk"], _math(g, "MULTIPLY", 0.125, _range(g, sun, 0.38, 0.8)), "MIX")
    paint = g.mix(paint, _faded(g, timber, args["bleach"]), args["grain_through"])
    g.feed(shader.inputs["Base Color"], g.mix(timber, paint, coverage, "MIX"))
    _mask_out(g, coverage, args["aov"])
    return _certified(m) if moving else m


def _contact(g, plain):
    """How far a tooth's wood is rubbed: 0 at its dark root, 1 on its working face. The mesh's Float attribute
    `tooth_contact` says so from -1 to 1. Its 0 is `plain` wood, so a mesh without it is plain all over."""
    touch = g.node("ShaderNodeAttribute", attribute_name="tooth_contact").outputs["Factor"]
    rubbed = _math(g, "MULTIPLY", 1.0 - plain, _math(g, "MAXIMUM", touch, 0.0))
    root = _math(g, "MULTIPLY", plain, _math(g, "MINIMUM", touch, 0.0))
    return _math(g, "ADD", plain, _math(g, "ADD", rubbed, root))


def _toned(name, args, moving):
    """The unweathered timber `body` in successive tints, taken in the order of `steps`:

    - ["tint", colour] multiplies the wood by a colour;
    - ["hsv", saturation, value] scales its saturation and its value;
    - ["ramp", factor, stops] multiplies in a ramp read from the tooth's contact (`_contact`).

    `rough` is the roughness at contact 0 and its change up to contact 1. Without it the grain keeps its
    own. Blotches and knots that a master places in the part's own space are left out: they would ride
    round with the wheel."""
    if "plain" not in args and ("rough" in args or any(step[0] == "ramp" for step in args["steps"])):
        raise ValueError(f"{name}: a ramp step and `rough` read the tooth's contact, so the row needs `plain`")
    m = _unweathered(name, args, moving)
    g, shader, colour = _over(m)
    contact = _contact(g, args["plain"]) if "plain" in args else None
    for kind, *values in args["steps"]:
        if kind == "tint":
            colour = g.mix(colour, values[0])
        elif kind == "hsv":
            colour = _faded(g, colour, dict(zip(("saturation", "value"), values)))
        elif kind == "ramp":
            colour = g.mix(colour, g.ramp(contact, *values[1]), values[0])
        else:
            raise ValueError(f"{name}: no tint step {kind!r}; use tint, hsv or ramp")
    g.feed(shader.inputs["Base Color"], colour)
    if "rough" in args:
        at_root, change = args["rough"]
        g.feed(shader.inputs["Roughness"], _math(g, "MULTIPLY_ADD", contact, change, at_root))
    return _certified(m) if moving else m


def _laced_hide(name, args, moving):
    """A drive belt's dark hide: paler cut edges, and light lacing in a row of X marks that runs with the belt.

    The mesh carries three Float attributes, as `construction.laced_belt` writes them: `belt_run` counts
    lacing pitches round the loop, `belt_across` runs from -1 to 1 across the two wide faces, and
    `belt_edge` is 1 on the narrow side faces. A mesh with none of them is plain hide; one with only some of them is
    wrong, so write all three or none. The object's own
    property `belt_travel` is how many pitches the belt has run, so one material serves every belt. The
    grain reads the part's own coordinates, fine across its X axis, so lay X across the belt. Moving
    grain follows the belt through bends."""
    m, nt, shader, _ = _new(name)
    _set(shader, args["bsdf"])
    g = _Graph(nt, shader, moving)
    run, across, edge = (g.node("ShaderNodeAttribute", attribute_name=k).outputs["Factor"]
                         for k in ("belt_run", "belt_across", "belt_edge"))
    travel = g.node("ShaderNodeAttribute", attribute_type="OBJECT", attribute_name="belt_travel").outputs["Factor"]
    across, lace = _math(g, "ABSOLUTE", across), args["lace"]
    along = _math(g, "FRACT", _math(g, "SUBTRACT", run, travel))
    from_cross = _math(g, "ABSOLUTE", _math(g, "SUBTRACT", along, 0.5))
    line = _math(g, "ABSOLUTE", _math(g, "SUBTRACT", from_cross, _math(g, "MULTIPLY", across, lace["slope"])))
    # Without the attributes every point reads run 0, and the whole part would flash pale as the travel changes.
    marked = _math(g, "GREATER_THAN", _math(g, "ADD", run, _math(g, "ADD", across, edge)), 1e-4)
    laced = _math(g, "MULTIPLY", marked, _range(g, line, *lace["fade"]))
    grain = args["grain"]
    grain = g.noise(grain["scale"], grain["detail"], grain["rough"], grain["stretch"])
    colour = g.mix(g.ramp(grain, *args["hide"]), lace["colour"], laced, "MIX")
    colour = g.mix(colour, args["edge"], edge, "MIX")
    colour = g.mix(colour, args["edge_lace"], _math(g, "MULTIPLY", edge, laced), "MIX")
    g.feed(shader.inputs["Base Color"], colour)
    g.feed(shader.inputs["Normal"], g.bump(grain, args["bump"]["strength"], args["bump"]["distance"]))
    return _certified(m) if moving else m


def _chipped_enamel(name, args, moving):
    """A dielectric enamel coat chipped at convex edges and wear patches over seasoned `iron.cast`.

    Uses `FORGE_Metal` (`iron.cast`) as the real bare/rusted substrate and lays a matte-satin
    enamel Principled BSDF on top via `ShaderNodeMixShader`, driven by local inside-facing AO
    plus coarse noise under the 16 cells/tile ceiling. Works identically on static and `moving`
    parts (`finish-certified`)."""
    from forge.bl.materials.wear import Wire, anchored

    m = _engine_metal(name, args.pop("_substrate"), moving)
    nt = m.node_tree
    out = nt.get_output_node("CYCLES")
    substrate = out.inputs["Surface"].links[0].from_socket
    w = Wire(nt, local=moving)
    p = anchored(w)

    inside = w.node("ShaderNodeAmbientOcclusion", samples=16, inside=True, only_local=True)
    inside.inputs["Distance"].default_value = args["reach"]
    near = w.remap(w.sub(1.0, inside.outputs["AO"]), 0.0, 0.5)
    stretch = w.remap(w.noise(p, args["stretch"], 2.0), 0.38, 0.62, smooth=True)
    fray = w.mul(w.sub(w.noise(p, args["fray_scale"], 3.0, 0.6), 0.5), args["fray"])
    flakes = w.remap(w.noise(p, args["flake_scale"], 3.0, 0.55), args["flake_lo"], args["flake_hi"], smooth=True)
    edge_chip = w.remap(w.sub(w.add(near, fray), w.mix_float(stretch, args["spared"], args["worn"])),
                        0.0, args["soft"], smooth=True)
    chipped = w.clamp(w.math("MAXIMUM", edge_chip, w.mul(flakes, args["flake_amount"])))
    coverage = w.sub(1.0, chipped)

    fade = w.remap(w.noise(p, 3.2, 2.0, 0.5), 0.25, 0.75, smooth=True)
    coat_col = w.mix_color(fade, args["dark"], args["coat"])
    rough = w.add(args["roughness"], w.mul(w.sub(fade, 0.5), 0.10))
    enamel = w.node("ShaderNodeBsdfPrincipled")
    w.feed(enamel.inputs["Base Color"], coat_col)
    w.feed(enamel.inputs["Metallic"], 0.0)
    w.feed(enamel.inputs["Roughness"], rough)
    w.feed(enamel.inputs["Specular IOR Level"], 0.36)
    bump = w.node("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    bump.inputs["Distance"].default_value = 0.004
    w.feed(bump.inputs["Height"], coverage)
    nt.links.new(bump.outputs["Normal"], enamel.inputs["Normal"])

    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(coverage, mix.inputs[0])
    nt.links.new(substrate, mix.inputs[1])
    nt.links.new(enamel.outputs["BSDF"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return _certified(m) if moving else m


def _bronze_cast(name, args, moving):
    """Coated, polished bronze with a dark falloff on rounded faces and cool white glints."""
    m, nt, bsdf, _ = _new(name)
    g = _Graph(nt, bsdf)
    facing = g.node("ShaderNodeLayerWeight")
    facing.inputs["Blend"].default_value = args["deep_blend"]
    body = g.mix(args["body"], args["deep"], facing.outputs["Facing"], "MIX")
    occlusion = g.node("ShaderNodeAmbientOcclusion", samples=16, only_local=True)
    occlusion.inputs["Distance"].default_value = 0.04
    g.feed(bsdf.inputs["Base Color"], g.mix(body, occlusion.outputs["Color"], args["ao_dark"]))
    _set(bsdf, {"Metallic": args["metallic"], "Roughness": args["rough"],
                "Specular IOR Level": args["specular"], "Specular Tint": args["spec_tint"],
                "Coat Weight": args["clear"], "Coat IOR": args["clear_ior"],
                "Coat Roughness": args["clear_rough"], "Coat Tint": args["clear_tint"]})
    return m


def _texture_files(root, photo):
    """Only a single directory under the content texture root can be a photo set."""
    import re

    if not isinstance(photo, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_-]*", photo):
        raise ValueError(f"Expected a texture set name, got {photo!r}")
    if root is None:
        return []
    textures = Path(root).resolve() / "textures"
    folder = textures / photo
    files = [folder / f"{photo.replace('-', '_')}_{part}_1k.png" for part in ("diff", "rough", "disp")]
    if not textures.resolve().is_relative_to(Path(root).resolve()) or any(
            not p.resolve().is_relative_to(textures.resolve()) for p in files):
        raise ValueError(f"Texture set {photo!r} leaves the content texture root")
    return files if all(p.is_file() for p in files) else []


def _timber_photo(name, args, moving):
    """Use the part's Grain UVs for a three-map set and object-local timber when maps are absent."""
    import bpy
    from forge.bl import materials
    from forge.bl.materials import wear

    target = args["target"]
    spread = args.get("spread", 0.36)
    files = args["_files"]
    if not files:
        m = materials.get("timber", name)
        group = next(n for n in m.node_tree.nodes if n.type == "GROUP")
        _set(group, {"Brown Color": target, "Grey Color": [v * 0.8 for v in target],
                     "Plank Variation": spread, "Weathering": 0.0 if spread == 0 else 0.4})
        if moving:
            _twin(m)
        # A private copy exposes the grain for contact wear and paint, keeping the family untouched.
        tree = group.node_tree.copy()
        group.node_tree = tree
        shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
        output = next(n for n in tree.nodes if n.type == "GROUP_OUTPUT")
        g = _Graph(m.node_tree, None)
        bsdf = g.node("ShaderNodeBsdfPrincipled")
        for key, kind in (("Base Color", "Color"), ("Normal", "Vector"), ("Roughness", "Float")):
            source = shader.inputs[key]
            if source.is_linked:
                tree.interface.new_socket(name=key, in_out="OUTPUT", socket_type="NodeSocket" + kind)
                tree.links.new(source.links[0].from_socket, output.inputs[key])
                g.feed(bsdf.inputs[key], group.outputs[key])
            else:
                bsdf.inputs[key].default_value = source.default_value
        bsdf.inputs["Specular IOR Level"].default_value = 0.35
        g.feed(m.node_tree.get_output_node("CYCLES").inputs["Surface"], bsdf.outputs["BSDF"])
        m["forge_textures"] = "procedural-fallback"
        return m

    m, nt, shader, _ = _new(name)
    g = _Graph(nt, shader)
    uv = g.node("ShaderNodeUVMap", uv_map="Grain").outputs["UV"]
    vector = g.node("ShaderNodeVectorMath", operation="SCALE")
    g.feed(vector.inputs[0], uv)
    g.feed(vector.inputs["Scale"], args.get("repeats", 1.5))
    maps = []
    for i, path in enumerate(files):
        image = bpy.data.images.load(str(path), check_existing=True)
        if i:
            image.colorspace_settings.name = "Non-Color"
        tex = g.node("ShaderNodeTexImage", image=image)
        g.feed(tex.inputs["Vector"], vector.outputs["Vector"])
        maps.append(tex.outputs["Color"])
    low, high = wear.luminance_range(maps[0].node.image)
    lum = g.node("ShaderNodeRGBToBW")
    g.feed(lum.inputs["Color"], maps[0])
    normalized = _range(g, lum.outputs[0], low, max(high, low + 1e-5))
    gain = _math(g, "MULTIPLY_ADD", normalized, 1.35, 0.325)
    if spread:
        island = g.node("ShaderNodeNewGeometry").outputs["Random Per Island"]
        gain = _math(g, "MULTIPLY", gain, _math(g, "MULTIPLY_ADD", island, spread, 1.0 - spread / 2))
    g.feed(shader.inputs["Base Color"], g.mix(target, gain))
    g.feed(shader.inputs["Roughness"], maps[1])
    g.feed(shader.inputs["Normal"], g.bump(maps[2], 0.4, 0.008))
    shader.inputs["Specular IOR Level"].default_value = 0.25
    m["forge_textures"] = "photo"
    return m


METHODS = {"bronze_cast": _bronze_cast, "timber_photo": _timber_photo,
           "engine_metal": _engine_metal, "chipped_enamel": _chipped_enamel,
           "edge_worn": _edge_worn, "bumped": _bumped, "pane": _pane, "oily": _oily, "flue": _flue,
           "quarrel": _quarrel, "glowing": _glowing, "unweathered": _unweathered,
           "mill_paint": _mill_paint, "toned": _toned, "laced_hide": _laced_hide}


def node_graph_hash(mat):
    """Compare a finish's visible graph, including shared groups, independent of the asset name."""
    from .scene_audit import _material_fingerprint

    return _material_fingerprint(mat)


def _args(table, row, root):
    args = dict(row["args"])
    if row["method"] == "engine_metal":
        args["_common"] = table["engine_common"]
    if row["method"] == "chipped_enamel" or args.get("family") == "paint":
        args["_substrate"] = {"_common": table["engine_common"],
                              **core_library.load_core_spec()["classes"]["iron"]["variants"]["cast"]["args"]}
    if row["method"] in ("timber_photo", "unweathered", "toned", "mill_paint"):
        args["_files"] = _texture_files(root, args.get("photo", "core-timber-sawn"))
    return args


def _build(table, cls, variant, moving, root):
    import bpy
    from hashlib import sha256

    entry = table["classes"].get(cls)
    if entry is None:
        raise KeyError(f"Unknown material class {cls!r}. Choose from {sorted(table['classes'])}")
    if variant is None:
        variant = entry["default"]
    if variant not in entry["variants"]:
        raise KeyError(f"{cls} needs a variant from {sorted(entry['variants'])}, got {variant!r}")
    row = entry["variants"][variant]
    if moving and not row.get("moving", True):
        raise ValueError(f"{cls}.{variant} requires a fixed part because it samples the scene")
    core = row["origin"] == "core"
    prefix = "Core" if core else table["prefix"]
    version = table["core_version"] if core else table["version"] // 1000
    name = f"{prefix}|{cls}.{variant}" + ("|moving" if moving else "")
    if len(name.encode()) > 63:
        raise ValueError(f"Material name {name!r} exceeds Blender's 63-byte limit")
    look = f"{prefix.lower()}/{cls}@{version}"
    args = _args(table, row, root)
    # A project edit or newly available texture set should refresh an existing scene material.
    # Invalidate pre-rest moving twins (including layered copies) without replacing stills.
    spec = [row["method"], args]
    if moving:
        spec.append("rest_position")
    key = sha256(json.dumps(spec, sort_keys=True, default=str).encode()).hexdigest()
    mat = bpy.data.materials.get(name)
    if mat and mat.get("forge_look") == look and mat.get("forge_spec") == key:
        return mat
    if row["method"] == "extra":
        from .extra_materials import build
    else:
        build = METHODS[row["method"]]
    result = build(name, args, moving)
    if moving:
        _certified(result)
    result["forge_look"] = look
    result["forge_variant"] = variant
    result["forge_method"] = row["method"]
    result["forge_family_name"] = args.get("family", "")
    result["forge_spec"] = key
    return result


def material(cls, variant=None, *, moving=False, project=None, content_root=None, layers=None):
    """Build a named finish. Moving parts get object-local twins. Layers use independent copies."""
    from .surface_layers import apply_layers

    root = Path(content_root) if content_root is not None else paths.content_root()
    table = core_library.resolve_project_spec(project, root)
    return apply_layers(_build(table, cls, variant, moving, root), layers, moving=moving)


def build_blend(out_path, *, project=None, content_root=None):
    """In a factory-startup worker, write a compressed library and its relative-path receipt."""
    import bpy
    from forge import library_assets as assets

    if not bpy.app.background:
        raise RuntimeError("Build material libraries through a factory-startup worker")
    path = Path(out_path).resolve()
    root = Path(content_root) if content_root is not None else paths.content_root()
    table = core_library.resolve_project_spec(project, root)
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)
    classes = {}
    textures = set()
    for cls, entry in table["classes"].items():
        for variant, row in entry["variants"].items():
            if project and row["origin"] == "core":
                continue
            mat = _build(table, cls, variant, False, root)
            if mat.get("forge_textures"):
                textures.add(mat["forge_textures"])
            item = {"material": mat.name, "palette": row.get("palette", ""), "moving": None}
            if row.get("moving", True):
                twin = _build(table, cls, variant, True, root)
                item["moving"] = twin.name
                twin.use_fake_user = True
                twin.asset_mark()
            else:
                item["moving_refused"] = "Reads the scene and requires a stationary part"
            mat.use_fake_user = True
            mat.asset_mark()
            group = classes.setdefault(cls, {"default": entry["default"], "variants": {}, "text": ""})
            group["variants"][variant] = item

    # A project receipt lists its physical assets. Core supplies any inherited default.
    for group in classes.values():
        if group["default"] not in group["variants"]:
            group["default"] = None
    path.parent.mkdir(parents=True, exist_ok=True)
    images = [i for i in bpy.data.images if i.source == "FILE" and i.filepath]
    if any(i.packed_file for i in images) or assets._relative_images(images, path.parent):
        raise RuntimeError("Material libraries require external images relative to the library")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, relative_remap=False)
    receipt = {"kind": "material-library", "schema": assets.RECEIPT_SCHEMA,
               "project": project or assets.SHARED, "version": table["version"], "blend": path.name,
               "sha256": assets.file_sha256(path), "function": "forge.bl.core_materials.material",
               "blender": bpy.app.version_string, "classes": classes,
               "textures": "procedural-fallback" if "procedural-fallback" in textures else
                           "photo" if textures else "none",
               "images": sorted(i.filepath.removeprefix("//").replace(chr(92), "/") for i in images)}
    (path.parent / assets.RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt

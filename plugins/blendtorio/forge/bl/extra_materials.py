"""Build industrial finishes from Core records or an effective project override.

The catalog supplies linear colours. Existing Forge groups own their masks and local twins.
Spangles and warp/weft modulate the exposed group inputs so cavity and soot stay on top.
"""
from __future__ import annotations

import math


def group_inputs(args: dict) -> dict:
    """Validate native family parameters in system Python as well as Blender."""
    from forge import materials

    family = args["family"]
    keys = {k: v for k, v in args.items() if k != "family"}
    if family == "glass":
        keys.pop("opaque", None)
    if family == "metal":
        keys.pop("spangle", None)
    if family == "fibre":
        keys.pop("weave", None)
    return materials.sockets({"id": "extra", "family": family}, keys)["group"]


def _pattern(w, position, args):
    """Galvanising grows flat zinc crystals. Cloth crosses threads in the part's frame."""
    from .materials import family as fam

    if "spangle" in args:
        cells = fam.voronoi(w, position, args["spangle"])
        facet = fam.grey(w, cells.outputs["Color"])
        return fam.span(w, w.remap(facet, .18, .81), .58, 1.33)

    # A three-axis basket weave also covers hoses and bends without a UV seam.
    phase = w.vec("SCALE", position, scale=math.tau * args["weave"])
    ridges = w.vec("COSINE", phase)
    return w.add(.91, w.vec("DOT_PRODUCT", ridges, (.09, .09, .09)))


def _group(name, args, moving):
    import bpy
    from forge import materials

    from . import materials as engine
    from .materials import wear

    family = args["family"]
    inputs = group_inputs(args)
    masks = materials.schema(family)["masks"]
    if moving:
        # Identical parts exchanging places in a loop must also exchange identical tones.
        for key in ("Per Part", "Variation", "Block Variation"):
            if key in inputs or (family == "metal" and key == "Per Part"):
                inputs[key] = 0.0
    sources = None if moving else bpy.data.node_groups.get(wear.WEAR_SOURCES_GROUP)
    m = wear.group_material(name, engine.group(family), inputs, masks, sources)
    if moving:
        wear.localize(m)
    if family == "glass":
        from .materials.glass import finish_material

        finish_material(m, {})
        # A fully refractive pane shadows its own dial. Let light through both faces
        # while retaining the glass group's reflection, tint and handling marks.
        tree = m.node_tree
        surface = tree.get_output_node("CYCLES").inputs["Surface"]
        glass = surface.links[0].from_socket
        clear = tree.nodes.new("ShaderNodeBsdfTransparent")
        clear.inputs["Color"].default_value = (*[v ** 0.5 for v in inputs["Tint"][:3]], 1.0)
        mix = tree.nodes.new("ShaderNodeMixShader")
        mix.inputs[0].default_value = args.get("opaque", 0.06)
        tree.links.new(clear.outputs[0], mix.inputs[1])
        tree.links.new(glass, mix.inputs[2])
        tree.links.new(mix.outputs[0], surface)
        m.surface_render_method = "BLENDED"

    if "spangle" in args or "weave" in args:
        tree = m.node_tree
        group = tree.get_output_node("CYCLES").inputs["Surface"].links[0].from_node
        w = wear.Wire(tree, local=moving)
        scale = _pattern(w, wear.anchored(w), args)
        socket = group.inputs["Bare Color" if family == "metal" else "Base Color"]
        w.feed(socket, w.vec("SCALE", socket.default_value[:3], scale=scale))
    return m


def _solid(name, args, moving):
    """Moulded polymers and carbon solids use a close-grained body with a contact mask.

    These have neither the oxide film of the metal group nor a fired ceramic skin.
    Charcoal breaks along cell walls. Graphite carries a directional polished sheen.
    """
    from .core_materials import _new
    from .materials import family as fam
    from .materials.wear import Wire, anchored

    m, tree, shader, _ = _new(name)
    w = Wire(tree, local=moving)
    p = anchored(w)
    grain = w.noise(p, 9.0, 3.0, .56)
    tone = w.remap(grain, .32, .68, smooth=True)
    height = grain
    if "fracture" in args:
        splits = fam.voronoi(w, p, args["fracture"], "DISTANCE_TO_EDGE")
        wall = w.remap(splits.outputs["Distance"], .0, .062)
        tone = w.mul(tone, wall)
        height = w.mix_float(.58, grain, wall)
    form = w.mix_color(tone, args["shade"], args["base"])
    cavity = fam.cavity(w, .085)
    color = w.mix_color(cavity, form, (.46, .40, .35), "MULTIPLY")
    rough = w.add(args["roughness"], w.mul(w.sub(grain, .5), .14))
    w.feed(shader.inputs["Base Color"], color)
    w.feed(shader.inputs["Roughness"], w.clamp(w.mix_float(cavity, rough, .96)))
    w.feed(shader.inputs["Specular IOR Level"], args["specular"])
    w.feed(shader.inputs["Normal"], fam.bump(w, height, .43, args["relief"]))
    w.feed(shader.inputs["Coat Weight"], args.get("coat", 0.0))
    if "anisotropy" in args:
        # Brushed graphite catches a narrow highlight along its polished face.
        w.feed(shader.inputs["Metallic"], .36)
        for socket in shader.inputs:
            if socket.name in ("Anisotropic", "Anisotropic IOR Level", "Anisotropic Weight", "Anisotropy"):
                w.feed(socket, args["anisotropy"])
                break
    return m


def build(name: str, args: dict, moving: bool = False):
    """Make one industrial finish. The caller supplies the common iron under safety paint."""
    from .core_materials import _chipped_enamel

    if args["family"] == "paint":
        return _chipped_enamel(name, dict(args), moving)
    if args["family"] == "solid":
        return _solid(name, args, moving)
    return _group(name, args, moving)

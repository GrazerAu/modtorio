"""Wear primitives the worn-surface graphs and every material family share (BRIEF C3).

Moved from `forge.bl.mat` (forge-product 8.2) so the legacy worn groups and the library's family
groups (`forge.bl.materials.<family>`) build from one implementation. `forge.bl.mat` re-exports
every name under its old spelling, so approved builds keep their graphs node for node.

`Wire` is terse node wiring. `wear_basis` and `weather_fields` are the cause masks; the `grime_*`
helpers are the vanilla grime layer; `wear_sources` compiles `SRC_<KIND>_<name>` empties into
`FORGE_WearSources` and connects every worn or family group; `source_soot` is the source soot
every family takes. `anchor_objects`, `set_part_offsets` and `island_ids` write the per-part data
the groups read, and `group_material` points a material at a group and writes its mask AOVs.
"""

from __future__ import annotations

import contextlib
import random
from types import SimpleNamespace

import bpy
import mathutils

from ... import finish as ff

# --------------------------------------------------------------------------
# Layered worn surfaces: one shared group per substance, wear placed by cause
#
# `mat.metal()` builds a fresh graph per material, so seven copper materials on
# one building become seven graphs that drift apart. A library material
# (`forge.bl.materials.get`) and the legacy `mat.worn_metal` and `mat.worn_timber`
# point every material of a substance at ONE group and vary only its socket
# values, and one material per substance is the goal. A per-part difference (a
# darker fitting, a fresher plank) is data the group reads: `forge_tone_offset`,
# `forge_tarnish_offset` and `forge_weather_offset` as object custom properties,
# or as FACE attributes when one mesh holds several parts (`set_part_offsets`).
# Re-running converges, because groups and named materials are rebuilt in place.
#
# Every mask is computed per pixel, so none of it needs UVs, vertex colours or a
# bake, and none of it is limited by mesh density:
#
#   edge     the Bevel normal against the shading normal. The same Bevel normal
#            feeds the BSDF, which gives a flange its rim highlight.
#   rim      a second, wide Bevel (Rim Radius): the border band of each plate
#            or plank. Thicker oxide gathers there, unevenly, and the centre
#            lifts, so a plate reads brighter in the middle. Rim grime takes the
#            band along a side face's lower edges only; the legacy
#            worn groups keep it round every border.
#   cavity   scene AO, so it sees the gap between two separate objects. It
#            multiplies what lies beneath, so crevice verdigris stays teal.
#   shelter  AO looking straight up: high under a lip or flange, where runoff
#            starts. It gates the drip streaks.
#   up/base  world normal Z and world height, for dust, ground dirt and tar.
#   soot, heat, patina, leak, sweat
#            placed by the asset, not by noise. `SRC_<KIND>_<name>` empties are
#            ellipsoids whose SCALE is their radius; `wear_sources()` compiles
#            them into `FORGE_WearSources`. Noise only breaks a mask's boundary;
#            it never decides where wear is. A leak source marks a joint that
#            weeps: water runs down from the part's top edge inside it. A sweat
#            source marks a water film over every face it reaches, such as a
#            condenser's cold end or the shell below a weeping seam; one
#            source fades across part joints where `forge_sweat_offset` would
#            step at them. Heat dries:
#            inside a heat source no water stands, so no verdigris forms.
#
# Bare metal stays Metallic 1.0. Tarnish and heat tint are oxide films on metal
# and stay metallic; patina, grime, runoff, soot, dirt and dust are deposits and
# take metallic to 0. A global Metallic near 0.7 is the "CG metal" look. A
# thick dull oxide, such as weathered lead's, is a deposit: its preset sets
# Tarnish Metallic 0, or the part reads as chrome.
# Metal stays satin (roughness 0.5 to 0.7); glossy copper reads as new plastic.
# Verdigris is a teal-grey film that follows water: it fills crevices and fades
# out of them, and on wet parts runs down from a leaking top edge in tongues.
# It keeps off ledges and lower edges, which belong to dust and dirt. Crisp
# thresholded spots read as green paint. Soot saturates to black near its source rather than
# speckling.
#
# Timber reads at game size through the plank, not the grain: each connected
# island (`island_ids`) gets its own weathering and value, AO darkens the gaps,
# and edges wear light. Grain from an image is detail inside the plank.
#
# Noise respects the frequency ceiling in `references/model-materials.md`:
# nothing here is finer than about 6 cells per tile, and the only bump is the
# broad shallow hollows of `Dents`.
# Noise samples Object coordinates offset by the object's `forge_anchor`
# property (its rest location, set by `anchor_objects`), so adjacent parts share
# one continuous field and moving parts do not swim.
#
# Over the wear lies the grime layer every vanilla 2.0 machine carries: rust
# and soot runs hanging from whatever overhangs a side face, dirt packed into
# corners, a dulling film, soot settled on the upper faces and splashed up the
# lowest metre and a half, and near-black bases. `metal.build` builds it in. An asset whose own weathering group composes it around per-part finishes,
# as the contact chamber's does, calls `weather_fields` and the `grime_*`
# helpers instead. The review fails a worn metal without it (`mat.grime_check`).
# --------------------------------------------------------------------------

WORN_METAL_GROUP = "FORGE_WornMetal"
WORN_TIMBER_GROUP = "FORGE_WornTimber"
WEAR_SOURCES_GROUP = "FORGE_WearSources"
WEAR_SOURCE_KINDS = ("SOOT", "HEAT", "PATINA", "LEAK", "SWEAT")

# --------------------------------------------------------------------------
# Local coordinates for moving parts
#
# The graphs above read the world: each point's height and facing, occlusion
# of the scene round it and rays cast up at whatever overhangs it. On a part
# that moves those change, so its grime slides. A group built under
# `local_coordinates()` reads the part instead: height and facing in the
# part's own frame (anchored object coordinates, whose Z is the rest-pose
# height of a part with no rotation or scale at rest, and the object-space
# normal), occlusion and rays of the part alone (`only_local`), and rays cast
# along the part's own axes, carried to the world as the part stands. Those
# reads hold still on the part, so the finish-certified gate certifies it
# (`forge.finish.frame_kind`). It sees no neighbour: no
# gap occlusion and no lip of another object. A Bevel takes at least
# `forge.finish.BEVEL_ATTACHED_SAMPLES` samples, at which its normal holds
# still on the part too (`forge.finish.attached_sampler`); the world group
# keeps its 8.
#
# Object coordinates slide over a surface that bends, so on a part whose rest
# positions are switched on (`hold_rest`) the patterns and height are read from
# Blender's `rest_position` attribute, each point's place in the object before
# shape keys and modifiers. Elsewhere they read Object coordinates, which are
# the same thing on a part that does not bend. Facing, occlusion and rays still
# follow the bent shape.
#
# The local group is a twin, `<group> Local`, built by the same builder, so the
# world group and every material on it stay node for node as they were.
# `localize(material)` points one material at the twin; give a moving part a
# material of its own first. A group no builder made cannot have a twin built:
# `forge.bl.materials.pin.pin_parts` rewires a copy of it.
# --------------------------------------------------------------------------

LOCAL_SUFFIX = " Local"
_local = False


@contextlib.contextmanager
def local_coordinates():
    """Build groups in local coordinates: inside it `fresh_group(name)` makes or empties the twin
    `name + LOCAL_SUFFIX`, tagged `forge_coordinates` "local", and every `Wire` reads the part
    rather than the world."""
    global _local
    was, _local = _local, True
    try:
        yield
    finally:
        _local = was


def rgba(color):
    """Accept a 3- or 4-tuple. Blender colour sockets always want 4 components,
    and passing 3 fails with an opaque 'sequences of dimension 0' error."""
    c = tuple(color)
    return c if len(c) == 4 else c + (1.0,)


class Wire:
    """Terse wiring for the worn-surface graphs. Every argument may be a socket
    or a constant, and every method returns an output socket."""

    def __init__(self, nt, local=None):
        self.nt = nt
        self.count = 0
        self.local = _local if local is None else local

    def node(self, kind, **props):
        if self.local and kind in ("ShaderNodeAmbientOcclusion", "ShaderNodeRaycast"):
            props["only_local"] = True
        if self.local and kind == "ShaderNodeBevel":
            props["samples"] = max(props.get("samples", 0), ff.BEVEL_ATTACHED_SAMPLES)
        n = self.nt.nodes.new(kind)
        for key, value in props.items():
            setattr(n, key, value)
        n.location = (self.count // 14 * 220 - 2400, -(self.count % 14) * 170)
        self.count += 1
        return n

    def feed(self, socket, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.nt.links.new(value, socket)
        elif socket.type == "RGBA":
            socket.default_value = rgba(value)
        else:
            socket.default_value = value

    def math(self, op, a, b=0.0):
        n = self.node("ShaderNodeMath", operation=op)
        self.feed(n.inputs[0], a)
        self.feed(n.inputs[1], b)
        return n.outputs[0]

    def mul(self, a, b):
        return self.math("MULTIPLY", a, b)

    def add(self, a, b):
        return self.math("ADD", a, b)

    def sub(self, a, b):
        return self.math("SUBTRACT", a, b)

    def clamp(self, a):
        return self.math("MINIMUM", self.math("MAXIMUM", a, 0.0), 1.0)

    def remap(self, value, lo, hi, smooth=False):
        n = self.node("ShaderNodeMapRange", clamp=True,
                      interpolation_type="SMOOTHSTEP" if smooth else "LINEAR")
        self.feed(n.inputs["Value"], value)
        self.feed(n.inputs["From Min"], lo)
        self.feed(n.inputs["From Max"], hi)
        return n.outputs["Result"]

    def noise(self, vec, scale, detail=2.0, rough=0.5):
        n = self.node("ShaderNodeTexNoise")
        self.feed(n.inputs["Vector"], vec)
        self.feed(n.inputs["Scale"], scale)
        n.inputs["Detail"].default_value = detail
        n.inputs["Roughness"].default_value = rough
        return n.outputs["Fac"]

    def vec(self, op, a, b=None, scale=None):
        n = self.node("ShaderNodeVectorMath", operation=op)
        self.feed(n.inputs[0], a)
        if b is not None:
            self.feed(n.inputs[1], b)
        if scale is not None:
            self.feed(n.inputs["Scale"], scale)
        return n.outputs["Value" if op in ("DOT_PRODUCT", "LENGTH") else "Vector"]

    def position(self):
        """The point's place in the part: Object coordinates, and in local coordinates its rest
        position where the object has them switched on (`hold_rest`), so a pattern holds still
        on a part that bends."""
        here = self.node("ShaderNodeTexCoord").outputs["Object"]
        if not self.local:
            return here
        held = self.node("ShaderNodeAttribute", attribute_type="OBJECT",
                         attribute_name=ff.REST_SWITCH)
        rest = self.node("ShaderNodeAttribute", attribute_type="GEOMETRY",
                         attribute_name=ff.REST_POSITION)
        mix = self.node("ShaderNodeMix", data_type="VECTOR")
        a, b = ff.MIX_AB["VECTOR"]
        self.feed(mix.inputs[0], held.outputs["Fac"])
        self.feed(mix.inputs[a], here)
        self.feed(mix.inputs[b], rest.outputs["Vector"])
        return mix.outputs[ff.MIX_OUT["VECTOR"]]

    def axis(self, vector, name):
        """One component of `vector`; in local coordinates, of `vector` in the part's frame
        (`to_part`)."""
        if self.local:
            vector = self.to_part(vector)
        n = self.node("ShaderNodeSeparateXYZ")
        self.feed(n.inputs[0], vector)
        return n.outputs[name]

    def to_part(self, vector):
        """A world position or direction in the part's own frame: a Geometry position as
        the anchored position in the part (`anchored`), a Geometry normal as the object-space normal,
        and any other computed direction, such as a Bevel normal, through a world-to-object
        transform. A constant, a texture coordinate or a transform's output is returned as it
        is."""
        if not isinstance(vector, bpy.types.NodeSocket) or vector.type != "VECTOR":
            return vector
        node = vector.node
        if node.bl_idname in ("ShaderNodeTexCoord", "ShaderNodeVectorTransform"):
            return vector
        if node.bl_idname == "ShaderNodeNewGeometry" and vector.name == "Position":
            return anchored(self)
        if node.bl_idname == "ShaderNodeNewGeometry" and vector.name == "Normal":
            return self.node("ShaderNodeTexCoord").outputs["Normal"]
        n = self.node("ShaderNodeVectorTransform", vector_type="NORMAL",
                      convert_from="WORLD", convert_to="OBJECT")
        self.feed(n.inputs[0], vector)
        return n.outputs[0]

    def to_world(self, vector, normalize=True):
        """A direction in the part's own frame carried to the world as the part stands, of unit
        length when `normalize`: in local coordinates a ray's direction, which a ray cast takes
        in world space. In world coordinates `vector` is already the world direction."""
        if not self.local:
            return vector
        n = self.node("ShaderNodeVectorTransform", vector_type="VECTOR",
                      convert_from="OBJECT", convert_to="WORLD")
        self.feed(n.inputs[0], vector)
        return self.vec("NORMALIZE", n.outputs[0]) if normalize else n.outputs[0]

    def mix_color(self, fac, a, b, blend="MIX"):
        n = self.node("ShaderNodeMix", data_type="RGBA", blend_type=blend)
        self.feed(n.inputs[0], fac)
        self.feed(n.inputs[6], a)
        self.feed(n.inputs[7], b)
        return n.outputs[2]

    def mix_float(self, fac, a, b):
        n = self.node("ShaderNodeMix", data_type="FLOAT")
        self.feed(n.inputs[0], fac)
        self.feed(n.inputs[2], a)
        self.feed(n.inputs[3], b)
        return n.outputs[0]

    def ao(self, distance, normal=None):
        n = self.node("ShaderNodeAmbientOcclusion", samples=8, only_local=False)
        n.inputs["Distance"].default_value = distance
        if normal is not None:
            # A given axis is the part's own in local coordinates (`to_world`).
            self.feed(n.inputs["Normal"], self.to_world(normal))
        return n.outputs["AO"]

    def part_offset(self, name):
        """The object custom property plus the FACE attribute `name`; a
        missing one reads 0, so parts without an offset need nothing."""
        obj = self.node("ShaderNodeAttribute", attribute_type="OBJECT",
                        attribute_name=name)
        face = self.node("ShaderNodeAttribute", attribute_type="GEOMETRY",
                         attribute_name=name)
        return self.add(obj.outputs["Fac"], face.outputs["Fac"])


def fresh_group(name):
    """Group `name` emptied of nodes. Its interface is kept, so materials
    already using the group keep their links and input values; builders
    declare the sockets through `interface`. Under `local_coordinates()` it is
    the twin `name + LOCAL_SUFFIX`."""
    if _local and not name.endswith(LOCAL_SUFFIX):
        name += LOCAL_SUFFIX
    ng = bpy.data.node_groups.get(name)
    if ng is None:
        ng = bpy.data.node_groups.new(name, "ShaderNodeTree")
    else:
        ng.nodes.clear()
    if _local:
        ng["forge_coordinates"] = "local"
    return ng


def local_twin(group, build=None):
    """`group`'s twin in local coordinates, built by `build()` under `local_coordinates()`; a
    library family group's builder is found by its `forge_family` tag. A twin is its own twin."""
    if group.get("forge_coordinates") == "local":
        return group
    if build is None:
        family = group.get("forge_family")
        if family is None:
            raise ValueError(f"{group.name}: no family tag; pass the builder that made it, or give "
                             "its parts to forge.bl.materials.pin.pin_parts when none did")
        from . import _module
        build = _module(family).build
    with local_coordinates():
        twin = build()
    if twin is None or twin.name != group.name + LOCAL_SUFFIX:
        raise ValueError(f"{group.name}: its builder made {getattr(twin, 'name', None)!r}, "
                         f"not {group.name + LOCAL_SUFFIX!r}")
    return twin


def localize(material, group=None, build=None):
    """Point `material`'s group nodes on `group` (default: the group feeding its surface) at its
    local twin (`local_twin`), keeping each input's value and every link by socket name. Returns
    the twin."""
    nt = material.node_tree
    if group is None:
        out = nt.get_output_node("CYCLES")
        link = out and next(iter(out.inputs["Surface"].links), None)
        group = link and link.from_node.type == "GROUP" and link.from_node.node_tree
        if not group:
            raise ValueError(f"{material.name}: no group feeds its surface")
    twin = local_twin(group, build)
    for node in [n for n in nt.nodes if n.type == "GROUP" and n.node_tree == group]:
        values = {s.name: s.default_value[:] if hasattr(s.default_value, "__len__")
                  else s.default_value for s in node.inputs if hasattr(s, "default_value")}
        ins = [(x.from_socket, x.to_socket.name) for x in nt.links if x.to_node == node]
        outs = [(x.from_socket.name, x.to_socket) for x in nt.links if x.from_node == node]
        node.node_tree = twin
        for s in node.inputs:
            if s.name in values:
                s.default_value = values[s.name]
        for src, name in ins:
            if name in node.inputs and not node.inputs[name].is_linked:
                nt.links.new(src, node.inputs[name])
        for name, dst in outs:
            if name in node.outputs and not dst.is_linked:
                nt.links.new(node.outputs[name], dst)
    return twin


def interface(ng, sockets):
    """Make `ng`'s interface exactly `sockets`, rows of `(name, in_out,
    socket_type, default)`. A socket that already matches is reused rather
    than recreated: recreating it drops every link and value on the group
    nodes that use it."""
    want = {(name, io): kind for name, io, kind, _ in sockets}
    have = {}
    for item in list(ng.interface.items_tree):
        if item.item_type != "SOCKET":
            continue
        key = (item.name, item.in_out)
        if want.get(key) != item.socket_type or key in have:
            ng.interface.remove(item)
        else:
            have[key] = item
    for name, io, kind, default in sockets:
        sock = have.get((name, io)) or ng.interface.new_socket(
            name=name, in_out=io, socket_type=kind)
        if default is not None:
            sock.default_value = default


def worn_interface(ng, inputs, masks):
    interface(ng, [
        *((name, "INPUT", "NodeSocketColor", rgba(value)) if isinstance(value, tuple)
          else (name, "INPUT", "NodeSocketFloat", value) for name, value in inputs),
        ("Shader", "OUTPUT", "NodeSocketShader", None),
        *((mask.title(), "OUTPUT", "NodeSocketFloat", None) for mask in masks)])


def wear_basis(w, i, cavity_distance, shelter="ao"):
    """The cause masks both substances share, as a dict of sockets.

    `shelter` "ray" places the shelter under an overhang a ray cast up meets (`ray_shelter`);
    "ao" is the legacy groups' AO looking up, which misses a lip and fires below the top edge
    of every closed solid.
    """
    geo = w.node("ShaderNodeNewGeometry")
    p = anchored(w)
    bevel = w.node("ShaderNodeBevel", samples=8)
    w.feed(bevel.inputs["Radius"], i["Bevel Radius"])
    normal = bevel.outputs["Normal"]
    # A wide Bevel bends the normal across a band about Rim Radius wide inside
    # every edge, convex or concave: the plate's border, which grime rims.
    wide = w.node("ShaderNodeBevel", samples=8)
    w.feed(wide.inputs["Radius"], i["Rim Radius"])
    rim_dev = w.sub(1.0, w.vec("DOT_PRODUCT", wide.outputs["Normal"], geo.outputs["Normal"]))
    up_axis = w.node("ShaderNodeCombineXYZ")
    up_axis.inputs["Z"].default_value = 1.0
    nz = w.axis(geo.outputs["Normal"], "Z")
    stretch = w.node("ShaderNodeMapping")
    stretch.inputs["Scale"].default_value = (7.0, 7.0, 0.6)
    w.feed(stretch.inputs["Vector"], p)
    return {
        "p": p,
        "cells": lambda k: w.mul(i["Noise Scale"], k),
        "normal": normal,
        "edge_raw": w.remap(w.sub(1.0, w.vec("DOT_PRODUCT", normal,
                                             geo.outputs["Normal"])), 0.003, 0.04),
        "rim_dev": rim_dev,
        "rim_raw": w.remap(rim_dev, 0.002, 0.06, smooth=True),
        # Near a lower edge the wide normal tips down: where grime gathers. A top face's border
        # tips its normal down as well, toward the side below it, so a lower edge is `rim_low`
        # on a side face (`side`).
        "rim_low": w.clamp(w.mul(w.sub(nz, w.axis(wide.outputs["Normal"], "Z")), 6.0)),
        # Metres below the part's top (`forge_top`, set by `anchor_objects`).
        "drop": w.sub(w.node("ShaderNodeAttribute", attribute_type="OBJECT",
                             attribute_name="forge_top").outputs["Fac"],
                      w.axis(geo.outputs["Position"], "Z")),
        "stretched": stretch.outputs["Vector"],
        "cavity_raw": w.remap(w.ao(cavity_distance), 0.92, 0.45),
        "shelter": (ray_shelter(w, geo, up_axis.outputs["Vector"]) if shelter == "ray"
                    else w.remap(w.ao(0.5, up_axis.outputs["Vector"]), 0.55, 0.15)),
        "up": w.remap(nz, 0.55, 0.9, smooth=True),
        "side": w.sub(1.0, w.remap(nz, 0.35, 0.7)),
        "z": w.axis(geo.outputs["Position"], "Z"),
        "streak": w.remap(w.noise(stretch.outputs["Vector"], i["Noise Scale"], 2.0),
                          0.56, 0.68),
    }


def stack(w, base_color, base_rough, base_metal, layers):
    """Composite (mask, colour, roughness, metallic[, blend]) layers bottom to
    top. A MULTIPLY layer shades what is beneath instead of covering it."""
    color, rough, metal = base_color, base_rough, base_metal
    for mask, layer_color, layer_rough, layer_metal, *blend in layers:
        color = w.mix_color(mask, color, layer_color, *blend)
        rough = w.mix_float(mask, rough, layer_rough)
        if layer_metal is not None:
            metal = w.mix_float(mask, metal, layer_metal)
    return color, rough, metal


def weather_fields(w, p, per_part, clean_prop):
    """The cause masks a weathering layer reads, as a namespace of sockets.

    `p` is the anchored position. `per_part` is 1 where each part samples the
    noise at its own offset, so neighbours differ, and 0 on a turning
    assembly, whose parts swap places over the loop. `clean_prop` names the
    object property that marks a part wiped clean. `stretched(sx, sz,
    offset)` is the part's noise position scaled `sx` across and `sz` up.
    """
    def prop(name):
        return w.node("ShaderNodeAttribute", attribute_type="OBJECT",
                      attribute_name=name).outputs["Fac"]

    geo = w.node("ShaderNodeNewGeometry")
    nz = w.axis(geo.outputs["Normal"], "Z")
    z = w.axis(geo.outputs["Position"], "Z")
    sky = w.node("ShaderNodeCombineXYZ")
    sky.inputs["Z"].default_value = 1.0
    rand = w.add(0.5, w.mul(w.sub(w.node("ShaderNodeObjectInfo").outputs["Random"], 0.5), per_part))
    q = w.vec("ADD", p, w.vec("SCALE", (37.1, 13.7, 23.3), scale=w.mul(rand, per_part)))
    clean = w.clamp(prop(clean_prop))

    def stretched(sx, sz, offset=(0.0, 0.0, 0.0)):
        m = w.node("ShaderNodeMapping")
        m.inputs["Location"].default_value = offset
        m.inputs["Scale"].default_value = (sx, sx, sz)
        w.feed(m.inputs["Vector"], q)
        return m.outputs["Vector"]

    return SimpleNamespace(
        geo=geo, nz=nz, z=z, sky=sky.outputs["Vector"], rand=rand, q=q, clean=clean,
        keep=w.sub(1.0, clean), stretched=stretched,
        up=w.remap(nz, 0.45, 0.9, smooth=True),
        side=w.sub(1.0, w.remap(nz, 0.35, 0.75)),
        under=w.remap(nz, -0.2, -0.75),
        # Metres below the part's top (`forge_top`, set by `anchor_objects`).
        drop=w.sub(prop("forge_top"), z),
        crevice=w.remap(w.ao(0.10), 0.95, 0.35),
        # Dirt packs a hand's width into the corners, not only the tight joints.
        corner=w.remap(w.ao(0.24), 0.85, 0.35))


def grime_runs(w, f, color, rough, metal, *, runs, soot, run_color, run_light,
               grime_color, per_part):
    """Rust and soot runs over `color`, `rough` and `metal`. Returns the three
    and a dict of masks; `from_top` is the reach below the part's top, for
    water that follows it.

    Water drips off whatever overhangs a side face, the flange, band, bolt or
    nozzle a ray cast straight up meets, and in places off the part's top
    edge, and runs down. A run takes the width of what it drips from,
    wanders, breaks and narrows over its own reach and ends there. The lines
    and reaches vary across the surface only, so a run hangs unbroken. A run
    narrower than 2 px at game size is lost to antialiasing, and runs on
    fewer than about a tenth of the pixels do not read. A turning part's
    coordinates turn with it, so its runs would not hang: `per_part` 0 gates
    them off. Rust runs take `run_color`; soot runs, on their own lines,
    `grime_color`.
    """
    geo = f.geo.outputs
    ray = w.node("ShaderNodeRaycast", only_local=False)
    w.feed(ray.inputs["Position"], w.vec("ADD", geo["Position"],
                                         w.vec("SCALE", geo["Normal"], scale=0.004)))
    w.feed(ray.inputs["Direction"], w.to_world(f.sky))
    ray.inputs["Length"].default_value = 1.9
    lip_gap = ray.outputs["Hit Distance"]
    # A lip is one the face reaches: just under it a short ray back toward
    # the face meets material, as it does under a band and not under a pipe
    # passing overhead. The part's own curve close above is not a lip.
    # In local coordinates horizontal and down are the part's own, carried to the world.
    facing = w.to_part(geo["Normal"]) if w.local else geo["Normal"]
    inward = w.to_world(w.vec("SCALE", w.vec("NORMALIZE", w.vec("MULTIPLY", facing, (1.0, 1.0, 0.0))),
                              scale=-1.0), normalize=False)
    back = w.node("ShaderNodeRaycast", only_local=False)
    drop = w.to_world((0.0, 0.0, 0.01), normalize=False) if w.local else (0.0, 0.0, 0.01)
    w.feed(back.inputs["Position"], w.vec("SUBTRACT", ray.outputs["Hit Position"], drop))
    w.feed(back.inputs["Direction"], inward)
    back.inputs["Length"].default_value = 0.035
    lip = w.mul(w.mul(ray.outputs["Is Hit"], back.outputs["Is Hit"]),
                w.sub(1.0, w.mul(ray.outputs["Self Hit"], w.math("LESS_THAN", lip_gap, 0.05))))
    wander = w.node("ShaderNodeTexNoise")
    w.feed(wander.inputs["Vector"], f.stretched(2.0, 3.0, (4.4, 6.6, 1.2)))
    wander.inputs["Detail"].default_value = 1.0
    # Sideways only: a shift in depth would change the line it samples and break it.
    warp = w.vec("MULTIPLY", w.vec("SUBTRACT", wander.outputs["Color"], (0.5, 0.5, 0.5)), (1.0, 1.0, 0.0))

    def lines(offset, lo, hi):
        return w.remap(w.noise(w.vec("ADD", f.stretched(6.0, 0.0, offset), warp), 1.0, 3.0, 0.5), lo, hi)

    reach = w.add(0.5, w.mul(w.noise(f.stretched(6.0, 0.0, (3.1, 7.3, 0.0)), 1.0, 2.0), 1.4))
    from_top = w.remap(f.drop, reach, 0.0)
    run_len = w.add(0.25, w.mul(w.remap(w.noise(f.stretched(6.0, 0.0, (3.1, 7.3, 0.0)), 1.0, 2.0),
                                        0.35, 0.65), 1.4))
    off_top = w.math("GREATER_THAN", w.noise(f.stretched(1.2, 0.0, (2.7, 8.1, 0.0)), 1.0, 2.0), 0.53)
    along = w.math("MINIMUM", w.mix_float(lip, 9.0, w.math("DIVIDE", lip_gap, run_len)),
                   w.mix_float(off_top, 9.0, w.math("DIVIDE", f.drop, w.mul(run_len, 0.7))))
    breaks = w.add(0.4, w.mul(w.remap(w.noise(f.stretched(4.0, 0.6, (6.2, 0.4, 9.9)), 1.0, 2.0),
                                      0.35, 0.6), 0.6))
    source = w.mul(w.mul(w.mul(f.side, w.remap(along, 1.0, 0.35)), w.mul(f.keep, per_part)), breaks)
    lo = w.add(0.46, w.mul(w.clamp(along), 0.09))
    hi = w.add(lo, 0.05)
    rust = w.clamp(w.mul(w.mul(w.mul(lines((0.0, 0.0, 0.0), lo, hi), source), runs), 2.0))
    color = w.mix_color(w.mul(rust, 0.9), color, w.mix_color(0.6, run_color, run_light))
    rough = w.mix_float(rust, rough, 0.85)
    metal = w.mix_float(rust, metal, 0.0)
    soot_runs = w.clamp(w.mul(w.mul(w.mul(lines((17.3, 2.9, 5.1), lo, hi), source), soot), 2.0))
    color = w.mix_color(w.mul(soot_runs, 0.85), color, grime_color)
    rough = w.mix_float(soot_runs, rough, 0.95)
    metal = w.mix_float(soot_runs, metal, 0.0)
    return color, rough, metal, {"runs": rust, "soot_runs": soot_runs, "source": source,
                                 "lip": lip, "from_top": from_top}


def grime_deposits(w, f, color, rough, metal, *, grime, grime_color):
    """Grime packed into hollows, corners and undersides, a dulling dirt film,
    soot settled on the upper faces and splashed up the lowest parts, over
    `color`, `rough` and `metal`. Returns the three and a dict of masks. A
    part wiped clean keeps half the packed grime and none of the rest."""
    packed = w.mul(w.clamp(w.add(w.add(w.mul(f.crevice, 1.1), w.mul(f.corner, 0.7)), w.mul(f.under, 0.6))),
                   w.mul(grime, w.sub(1.0, w.mul(f.clean, 0.5))))
    color = w.mix_color(w.mul(packed, 0.85), color, grime_color)
    rough = w.mix_float(packed, rough, 0.95)
    metal = w.mix_float(packed, metal, 0.0)
    # A dirt film over everything not wiped: duller and a little darker, unevenly.
    dirt = w.mul(w.mul(w.add(0.4, w.mul(w.noise(f.q, 0.8, 2.0), 0.6)), grime), f.keep)
    color = w.vec("SCALE", color, scale=w.sub(1.0, w.mul(dirt, 0.22)))
    rough = w.add(rough, w.mul(dirt, 0.22))
    metal = w.mul(metal, w.sub(1.0, w.mul(dirt, 0.3)))
    # Soot settled on the upper faces in broken patches, dulling the sunlit tops.
    settled = w.mul(w.mul(f.up, w.remap(w.noise(f.q, 2.2, 3.0, 0.6), 0.42, 0.62)), w.mul(grime, f.keep))
    color = w.mix_color(w.mul(settled, 0.5), color, grime_color)
    rough = w.mix_float(settled, rough, 0.9)
    metal = w.mix_float(settled, metal, 0.0)
    # Soot and yard dirt splashed up the lower parts, broken, thinning with height.
    splash = w.remap(w.add(f.z, w.mul(w.sub(w.noise(f.q, 3.0, 3.0, 0.6), 0.5), 0.9)), 1.5, 0.1)
    splash = w.mul(w.mul(splash, grime), f.keep)
    color = w.mix_color(w.mul(splash, 0.75), color, grime_color)
    rough = w.mix_float(splash, rough, 0.95)
    metal = w.mix_float(splash, metal, 0.0)
    return color, rough, metal, {"grime": packed, "dirt": dirt, "settled": settled, "splash": splash}


def grime_ground(w, f, color, weather):
    """Values rising from the ground over `color`: near-black bases and
    brighter, more saturated tops above 2 m. Returns the colour and a dict of
    masks."""
    ground = w.remap(w.add(f.z, w.mul(w.sub(w.noise(f.q, 1.6, 3.0, 0.6), 0.5), 0.8)), 1.9, 0.0, smooth=True)
    lift = w.mul(w.remap(f.z, 2.0, 5.0), weather)
    rise = w.node("ShaderNodeHueSaturation")
    w.feed(rise.inputs["Saturation"], w.add(1.0, w.mul(lift, 0.25)))
    w.feed(rise.inputs["Value"], w.mul(w.add(1.0, w.mul(lift, 0.05)),
                                       w.sub(1.0, w.mul(ground, w.mul(weather, 0.7)))))
    w.feed(rise.inputs["Color"], color)
    return rise.outputs["Color"], {"ground": ground}


def luminance_range(image, low=5.0, high=95.0):
    """The `low` and `high` percentiles of `image`'s luminance as the shader
    samples it (linear), so any grain scan normalises to the same swing."""
    import numpy as np
    px = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(px)
    rgb = px.reshape(-1, image.channels)[:, :3]
    if not image.is_float and image.colorspace_settings.name == "sRGB":
        rgb = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    return float(np.percentile(lum, low)), float(np.percentile(lum, high))


def wear_sources(prefix: str = "SRC_"):
    """Compile `SRC_<KIND>_<name>` empties into `FORGE_WearSources`.

    Each empty is an ellipsoid field: full strength inside half its scale,
    falling smoothly to zero at its scale, times its `forge_strength` custom
    property (default 1). Fields of one kind combine by maximum. Rebuild after
    moving or adding a source; the group is rebuilt in place, and every
    material on `FORGE_WornMetal` or a family group (`forge_family`) gets its fields
    connected.
    """
    ng = fresh_group(WEAR_SOURCES_GROUP)
    interface(ng, [(kind.title(), "OUTPUT", "NodeSocketFloat", None)
                    for kind in WEAR_SOURCE_KINDS])
    w = Wire(ng)
    out = w.node("NodeGroupOutput")
    out.location = (600, 0)
    for kind in WEAR_SOURCE_KINDS:
        tag = f"{prefix}{kind}_"
        total = None
        for ob in sorted((o for o in bpy.data.objects
                          if o.type == "EMPTY" and o.name.startswith(tag)),
                         key=lambda o: o.name):
            tex = w.node("ShaderNodeTexCoord", object=ob)
            dist = w.vec("LENGTH", tex.outputs["Object"])
            reach = w.sub(1.0, w.remap(dist, 0.5, 1.0, smooth=True))
            reach = w.mul(reach, float(ob.get("forge_strength", 1.0)))
            total = reach if total is None else w.math("MAXIMUM", total, reach)
        if total is None:
            out.inputs[kind.title()].default_value = 0.0
        else:
            ng.links.new(total, out.inputs[kind.title()])
    for material in bpy.data.materials:
        nt = material.node_tree
        for node in (list(nt.nodes) if nt else ()):
            if (node.type == "GROUP" and node.node_tree
                    and (node.node_tree.name == WORN_METAL_GROUP
                         or "forge_family" in node.node_tree)):
                connect_sources(nt, node, ng)
    return ng


def connect_sources(nt, node, sources):
    """Feed group `node`'s `<Kind> Field` inputs from `sources`, adding its
    node to tree `nt` once. A sources group a saved file compiled before a
    kind existed has no output for it and compiled no source of it, so that
    field keeps its default of no wear until `wear_sources` recompiles it."""
    src = next((n for n in nt.nodes
                if n.type == "GROUP" and n.node_tree == sources), None)
    if src is None:
        src = nt.nodes.new("ShaderNodeGroup")
        src.node_tree = sources
        src.location = (-260, -200)
    for kind in WEAR_SOURCE_KINDS:
        field = node.inputs.get(f"{kind.title()} Field")
        output = src.outputs.get(kind.title())
        if field is not None and output is not None and not field.is_linked:
            nt.links.new(output, field)


def anchor_objects(objects):
    """Store each object's current world location as `forge_anchor`, so the
    worn-surface noise is continuous across neighbours and fixed to moving
    parts, and the world height of its top as `forge_top`, which water
    leaking over the part runs down from. A part that bends gets its rest
    positions switched on (`hold_rest`). Call at the rest frame."""
    objects = list(objects)
    hold_rest(ob for ob in objects if _bends(ob))
    for ob in objects:
        ob["forge_anchor"] = tuple(ob.matrix_world.translation)
        ob["forge_top"] = max((ob.matrix_world @ mathutils.Vector(c)).z
                              for c in ob.bound_box)


_BENDS = frozenset(("ARMATURE", "CLOTH", "HOOK", "LATTICE", "MESH_DEFORM", "SOFT_BODY",
                    "SURFACE_DEFORM", "WAVE"))
"""Modifiers that are there to bend a mesh over time."""
_SHAPES = frozenset(("CAST", "CORRECTIVE_SMOOTH", "CURVE", "DISPLACE", "LAPLACIANDEFORM",
                     "SHRINKWRAP", "SIMPLE_DEFORM", "SMOOTH", "WARP"))
"""Modifiers that usually shape a mesh once, and bend it only when something animates them."""


def _animates(idb, path=""):
    """Whether an action, driver or NLA track of `idb` changes a property under `path`."""
    from .. import anim

    ad = getattr(idb, "animation_data", None)
    if ad is None:
        return False
    curves = [*(anim.fcurves(ad.action) if ad.action else ()), *ad.drivers]
    return bool(len(ad.nla_tracks)) or any(c.data_path.startswith(path) for c in curves)


def _travels(ob):
    """Whether `ob` or a parent is animated or constrained."""
    while ob is not None:
        if _animates(ob) or len(ob.constraints):
            return True
        ob = ob.parent
    return False


def _bends(ob):
    """Whether `ob` is a mesh that bends over time: animated shape keys, a deforming parent or
    modifier, or a shaping modifier that is animated or aims at an object while either moves.
    A mesh only shaped by its modifiers keeps the pattern of its finished shape. The quick check
    names a part that bends some other way."""
    if ob.type != "MESH":
        return False
    if _animates(ob.data.shape_keys) or ob.parent_type in ("ARMATURE", "LATTICE"):
        return True
    for m in ob.modifiers:
        if m.type in _BENDS:
            return True
        if m.type in _SHAPES:
            if _animates(ob, f'modifiers["{bpy.utils.escape_identifier(m.name)}"]'):
                return True
            aims = [getattr(m, p.identifier) for p in m.bl_rna.properties if p.type == "POINTER"]
            aims = [a for a in aims if isinstance(a, bpy.types.Object)]
            if aims and any(_travels(a) for a in (ob, *aims)):
                return True
    return False


def hold_rest(objects):
    """Switch on Blender's rest positions for mesh `objects`, so the moving version of a material
    holds still on them as they bend (`Wire.position`). Blender writes the attribute itself, from
    the mesh before shape keys and modifiers. Apply a Mirror or Array first, or each copy shows
    the pattern of the piece it was copied from."""
    for ob in objects:
        if ob.type != "MESH":
            raise ValueError(f"{ob.name}: only a mesh has rest positions; convert it first")
        ob.add_rest_position_attribute = True


def set_part_offsets(ob, offsets):
    """Record per-part offsets on `ob` so its slots can share one material.

    `offsets` maps material-slot index to {property: value}, e.g.
    `{0: {"forge_tone_offset": -0.1}}`. One distinct entry becomes object
    custom properties. Several become FACE attributes on the mesh, read by each
    face's material index; faces of unlisted slots get 0. Returns "object" or
    "face".
    """
    distinct = {tuple(sorted(v.items())) for v in offsets.values()}
    if len(distinct) == 1:
        for key, value in next(iter(offsets.values())).items():
            ob[key] = value
        return "object"
    me = ob.data
    for name in sorted({k for v in offsets.values() for k in v}):
        attr = me.attributes.get(name)
        if attr is not None and attr.domain != "FACE":
            me.attributes.remove(attr)
            attr = None
        if attr is None:
            attr = me.attributes.new(name, "FLOAT", "FACE")
        attr.data.foreach_set("value", [
            offsets.get(poly.material_index, {}).get(name, 0.0)
            for poly in me.polygons])
    return "face"


def island_ids(objects):
    """Write FACE attribute `forge_island`: one deterministic random in [0, 1)
    per connected island, so a mesh holding many planks varies per plank.
    Seeded by mesh name; a shared mesh is written once."""
    done = set()
    for ob in objects:
        me = ob.data
        if me.name in done:
            continue
        done.add(me.name)
        parent = list(range(len(me.vertices)))

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for poly in me.polygons:
            first = find(poly.vertices[0])
            for v in poly.vertices[1:]:
                root = find(v)
                if root != first:
                    parent[root] = first
        rng = random.Random(me.name)
        islands, values = {}, []
        for poly in me.polygons:
            root = find(poly.vertices[0])
            if root not in islands:
                islands[root] = rng.random()
            values.append(islands[root])
        attr = me.attributes.get("forge_island")
        if attr is not None:
            me.attributes.remove(attr)
        me.attributes.new("forge_island", "FLOAT", "FACE").data.foreach_set(
            "value", values)


def group_material(name, group, values, masks, sources=None):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    node = nt.nodes.new("ShaderNodeGroup")
    node.node_tree = group
    for key, value in values.items():
        socket = node.inputs[key]
        socket.default_value = rgba(value) if isinstance(value, tuple) else value
    if sources is not None:
        connect_sources(nt, node, sources)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (300, 0)
    nt.links.new(node.outputs["Shader"], out.inputs["Surface"])
    for row, mask in enumerate(masks):
        aov = nt.nodes.new("ShaderNodeOutputAOV")
        aov.aov_name = f"wear_{mask}"
        aov.location = (300, -140 - row * 110)
        nt.links.new(node.outputs[mask.title()], aov.inputs["Value"])
    return mat


def ray_shelter(w, geo, up, reach=0.5):
    """1 just under an overhang, fading to 0 at `reach` below it, where runoff starts.

    A ray cast straight up from just off the face meets the lip, flange or band above. AO looking
    up cannot place this: from a wall half its hemisphere enters the solid, so a lip lowers it
    from 0.94 to only 0.65 while the solid's own top face, hit from inside, lowers it to 0.61
    below every top edge (probe, forge-product 8.5). The part's own surface close above is not a
    lip, as in `grime_runs`.
    """
    ray = w.node("ShaderNodeRaycast", only_local=False)
    w.feed(ray.inputs["Position"], w.vec("ADD", geo.outputs["Position"],
                                         w.vec("SCALE", geo.outputs["Normal"], scale=0.004)))
    w.feed(ray.inputs["Direction"], w.to_world(up))
    ray.inputs["Length"].default_value = reach
    gap = ray.outputs["Hit Distance"]
    own = w.mul(ray.outputs["Self Hit"], w.math("LESS_THAN", gap, 0.05))
    return w.mul(w.mul(ray.outputs["Is Hit"], w.sub(1.0, own)), w.remap(gap, reach, 0.0))


def anchored(w):
    """The point's place in the part (`Wire.position`) offset by the object's `forge_anchor`:
    neighbours share one continuous field and moving parts do not swim."""
    here = w.position()
    anchor = w.node("ShaderNodeAttribute", attribute_type="OBJECT",
                    attribute_name="forge_anchor")
    return w.vec("ADD", here, anchor.outputs["Vector"])


def source_soot(w, i, p, cells=lambda k: k):
    """Soot placed by `SRC_SOOT_<name>` sources (layer `source_soot`): the `Soot Field` input
    times `Soot`, saturating near the source; noise only breaks its boundary."""
    return w.math("MINIMUM", w.mul(w.mul(i["Soot Field"], i["Soot"]), w.add(
        0.75, w.mul(w.remap(w.noise(p, cells(4.0), 3.0, 0.55), 0.3, 0.7), 0.5))), 1.0)


def finish(ng, out, shader, masks, family):
    """Wire `shader` and each `masks` socket to the group output and tag the group with its
    family, which `wear_sources` and the grime check read."""
    ng.links.new(shader, out.inputs["Shader"])
    for mask, socket in masks.items():
        ng.links.new(socket, out.inputs[mask.title()])
    ng["forge_family"] = family
    return ng

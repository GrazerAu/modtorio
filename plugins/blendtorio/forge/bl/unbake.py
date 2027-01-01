"""Take an old texture bake off a model, so its moving parts can be pinned instead.

Forge no longer bakes a finish. Models approved before 0.6 may still carry a rest bake: images of
what each moving part's finish read of the world, spliced into its materials. Run `unbake` on the
open model, then `forge.bl.materials.pin.pin_parts` on the parts it returns.

Delete this module when no saved model carries the scene property `RECORD`.
"""

from __future__ import annotations

import json

import bpy

from .. import finish as ff
from . import finish

RECORD = "forge_rest_bake"
"""The scene property in which the bake recorded what it did."""
_TAG = "forge_rest:"
"""The name prefix of every node and group socket the bake added."""
_SPLICE = _TAG + "splice"
"""The name prefix of a splice's Mix: the live value in A, the baked one in B."""
_ATLAS_NODES = ("ATTRIBUTE", "TEX_IMAGE", "UVMAP", "SEPARATE_COLOR", "SEPRGB")


def _atlas_splices(tree) -> list:
    """Splices that mix a whole colour, roughness or metal input of `tree`'s Principled BSDF from an
    atlas: a Mix whose factor is a geometry Attribute and whose B is an Image Texture read through
    a UV Map, directly or through a Separate Color. Found by shape, not by name. Returns (mix, BSDF
    input) for each."""
    found = []
    for pb in (n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"):
        for name in ff.MEASURED:
            fed = ff.feeder(pb.inputs[name])
            if fed is None or fed[0].type != "MIX" or fed[0].data_type not in ff.MIX_AB:
                continue
            mix = fed[0]
            fac, src = ff.feeder(mix.inputs[0]), ff.feeder(mix.inputs[ff.MIX_AB[mix.data_type][1]])
            if not (fac and fac[0].type == "ATTRIBUTE" and fac[0].attribute_type == "GEOMETRY"):
                continue
            if src and src[0].type in ("SEPARATE_COLOR", "SEPRGB"):
                src = ff.feeder(src[0].inputs[0])
            vec = src and src[0].type == "TEX_IMAGE" and ff.feeder(src[0].inputs["Vector"])
            if vec and vec[0].type == "UVMAP":
                found.append((mix, pb.inputs[name]))
    return found


def _strip_atlas_splices(tree) -> int:
    spliced, upstream = _atlas_splices(tree), set()
    for mix, inp in spliced:
        a, b = ff.MIX_AB[mix.data_type]
        stack = [mix.inputs[0], mix.inputs[b]]
        while stack:
            fed = ff.feeder(stack.pop())
            if fed is not None and fed[0].type in _ATLAS_NODES and fed[0].name not in upstream:
                upstream.add(fed[0].name)
                stack.extend(fed[0].inputs)
        live = ff.feeder(mix.inputs[a])
        if live is not None:
            tree.links.new(live[1], inp)
        else:
            for link in list(inp.links):
                tree.links.remove(link)
            inp.default_value = mix.inputs[a].default_value
        tree.nodes.remove(mix)
    while True:
        idle = [n for n in (tree.nodes.get(x) for x in upstream)
                if n is not None and not any(s.links for s in n.outputs)]
        if not idle:
            return len(spliced)
        for n in idle:
            upstream.discard(n.name)
            tree.nodes.remove(n)


def strip_rest_bake(tree) -> int:
    """Take every rest bake off `tree`: each splice (`_SPLICE`) gives what it feeds back its live
    side, and the bake's other nodes and group outputs (`_TAG`) go. On a finish group it also
    takes off splices that mix a whole BSDF input from an atlas (`_atlas_splices`). Returns the
    splices taken off."""
    count = 0
    for mix in [n for n in tree.nodes if n.name.startswith(_SPLICE)]:
        a = ff.MIX_AB[mix.data_type][0] if mix.type == "MIX" and mix.data_type in ff.MIX_AB else None
        live = ff.feeder(mix.inputs[a]) if a is not None else None
        fed = [lk.to_socket for out in mix.outputs for lk in out.links]
        tree.nodes.remove(mix)
        if live is not None:
            for sock in fed:
                tree.links.new(live[1], sock)
        count += 1
    for n in [n for n in tree.nodes if n.name.startswith(_TAG)]:
        tree.nodes.remove(n)
    for item in [i for i in tree.interface.items_tree
                 if i.item_type == "SOCKET" and i.name.startswith(_TAG)]:
        tree.interface.remove(item)
    if not tree.is_embedded_data and finish._principled(tree):
        count += _strip_atlas_splices(tree)
    return count


def _record(sc) -> dict:
    """The scene's bake record, over the defaults for what it leaves out. The first versions named
    no frame attribute, and a part appended from a baked model brings no record."""
    record = json.loads(sc.get(RECORD) or "null")
    return {"rest": sc.frame_current, "loop": sc.frame_end - sc.frame_start + 1, "parts": {},
            "images": [], "uv": "forge_rest", "on": "forge_rest_on", "frame": "forge_rest_frame",
            **(record if isinstance(record, dict) else {})}


def _spliced(ob) -> bool:
    """Whether a material of `ob` still has a splice."""
    return ob.type == "MESH" and any(
        n.name.startswith(_SPLICE) for t in finish._node_trees(ob) for n in t.nodes)


def baked_parts(scene=None) -> set:
    """The names of the parts on the open model that carry an old rest bake: those its record
    names, and any other that still shows one: a material of it has a splice, and its mesh the
    face attribute by which the splice picks its baked side."""
    sc = scene or bpy.context.scene
    record = _record(sc)
    return set(record["parts"]) | {ob.name for ob in sc.objects if ob.type == "MESH"
                                   and record["on"] in ob.data.attributes and _spliced(ob)}


def parts_on_baked_materials(scene=None) -> set:
    """`baked_parts`, and every part that shares a material with one and shows its live side."""
    sc = scene or bpy.context.scene
    return baked_parts(sc) | {ob.name for ob in sc.objects if _spliced(ob)}


def unbake(scene=None) -> dict:
    """Take the rest bake off the open model: its splices, images, UV map, face attributes and
    record. Leaves the scene at the rest frame the bake used. Returns {"parts": the baked parts,
    "rest", "loop", "splices", "images": how many were removed}, or {} when there is no bake. With
    no record, the rest is the current frame and the loop the scene's range."""
    sc = scene or bpy.context.scene
    names, record = baked_parts(sc), _record(sc)
    if not names and RECORD not in sc:
        return {}
    sc.frame_set(record["rest"])
    parts = [ob for ob in bpy.data.objects if ob.name in names]
    trees = list(finish._trees_from([m.node_tree for m in bpy.data.materials if m.node_tree]))
    images = {n.image for t in trees for n in t.nodes
              if n.type == "TEX_IMAGE" and n.name.startswith(_TAG) and n.image is not None}
    images |= {i for i in bpy.data.images
               if i.name in record["images"] or i.name.startswith(record["uv"] + "_rest")}
    splices = sum(strip_rest_bake(t) for t in trees)
    for image in images:
        bpy.data.images.remove(image)
    for me in {ob.data for ob in parts}:
        layer = me.uv_layers.get(record["uv"])
        if layer is not None:
            me.uv_layers.remove(layer)
        for name in [a.name for a in me.attributes if a.name == record["on"]
                     or a.name.startswith(record["frame"] + "_")]:
            me.attributes.remove(me.attributes[name])
    if RECORD in sc:
        del sc[RECORD]
    return {"parts": parts, "rest": record["rest"], "loop": record["loop"],
            "splices": splices, "images": len(images)}

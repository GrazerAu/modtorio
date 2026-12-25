"""Scaffolding the new family groups share: a group whose interface is its schema (BRIEF C3).

`start(family)` empties group `FORGE_<Family>` and gives it one input per schema socket, with the
schema's default, plus one `<Kind> Field` per wear-source kind its layers read (always including
`Soot Field`), and the `Shader` and mask outputs.
The schema is the one place a family's levers and defaults are stated, so the group cannot drift
from the files that set it. Metal and timber keep the worn graphs' own interfaces.
"""

from __future__ import annotations

from forge import materials as library

from .wear import Wire, fresh_group, interface, rgba

KINDS = {"rgb": "NodeSocketColor", "float": "NodeSocketFloat"}


def inputs(family: str) -> list[tuple]:
    """The group's input rows `(name, "INPUT", socket_type, default)`, schema order."""
    schema = library.schema(family)
    rows = []
    for _key, (_section, spec) in library.fields(schema).items():
        if "socket" not in spec:
            continue  # a node field sets a node in the material, not the group
        default = spec.get("default")
        if spec["kind"] == "rgb" and default is not None:
            default = rgba(default)
        rows.append((spec["socket"], "INPUT", KINDS[spec["kind"]], default))
    # Wire every cause-empty field the family's layers read (always keeping Soot Field first).
    contract = library.layers()
    fields = ["SOOT"]
    for layer in schema["layers"]:
        src = contract[layer]["source"]
        if src == "geometry":
            continue
        for kind in (tok.strip() for tok in src.split(",")):
            if kind and kind not in fields:
                fields.append(kind)
    for kind in fields:
        rows.append((f"{kind.title()} Field", "INPUT", "NodeSocketFloat", 0.0))
    return rows


def start(family: str):
    """`(ng, w, i, out)`: the emptied group, its wiring, its input sockets and its output node."""
    schema = library.schema(family)
    ng = fresh_group(schema["group"])
    interface(ng, [*inputs(family), ("Shader", "OUTPUT", "NodeSocketShader", None),
                   *((mask.title(), "OUTPUT", "NodeSocketFloat", None)
                     for mask in schema["masks"])])
    w = Wire(ng)
    i = w.node("NodeGroupInput").outputs
    out = w.node("NodeGroupOutput")
    out.location = (1400, 0)
    return ng, w, i, out


def span(w, x, lo, hi):
    """`x` in 0 to 1 carried onto `lo` to `hi`; either end may be a socket."""
    return w.add(lo, w.mul(x, w.sub(hi, lo)))


def bsdf(w, color, rough, normal=None, specular=None, metallic=0.0):
    """A Principled BSDF fed `color`, `rough` and optionally a normal and specular level."""
    node = w.node("ShaderNodeBsdfPrincipled")
    node.location = (1150, 0)
    w.feed(node.inputs["Base Color"], color)
    w.feed(node.inputs["Roughness"], rough)
    w.feed(node.inputs["Metallic"], metallic)
    if normal is not None:
        w.feed(node.inputs["Normal"], normal)
    if specular is not None:
        w.feed(node.inputs["Specular IOR Level"], specular)
    return node


def bump(w, height, strength, distance, normal=None, invert=False):
    node = w.node("ShaderNodeBump", invert=invert)
    w.feed(node.inputs["Height"], height)
    w.feed(node.inputs["Strength"], strength)
    w.feed(node.inputs["Distance"], distance)
    if normal is not None:
        w.feed(node.inputs["Normal"], normal)
    return node.outputs["Normal"]


def voronoi(w, vec, scale, feature="F1", randomness=1.0):
    node = w.node("ShaderNodeTexVoronoi", feature=feature)
    w.feed(node.inputs["Vector"], vec)
    w.feed(node.inputs["Scale"], scale)
    node.inputs["Randomness"].default_value = randomness
    return node


def grey(w, color):
    """A colour's value. Voronoi's Color output is RGB: fed to a factor it gives confetti."""
    node = w.node("ShaderNodeRGBToBW")
    w.feed(node.inputs[0], color)
    return node.outputs[0]


def cavity(w, distance, lo=0.92, hi=0.45, samples=8):
    """Scene AO as a 0-to-1 cavity mask: 1 where the hemisphere is closed."""
    ao = w.node("ShaderNodeAmbientOcclusion", samples=samples, only_local=False)
    ao.inputs["Distance"].default_value = distance
    return w.remap(ao.outputs["AO"], lo, hi)

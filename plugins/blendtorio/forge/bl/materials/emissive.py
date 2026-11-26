"""The emissive family group `FORGE_Emissive`: coal and luminous paint (BRIEF C3).

After `forge.bl.mat.ember`. A plain emission shader renders in the base pass too, since emission
needs no lights, so a firebox would glow in the idle sprite. The group is therefore only the cold
surface, a rough dark BSDF; `finish_material` adds the light as an Emission node on the material,
added to the group's shader. The base pass mutes every Emission node (`forge.bl.render`), leaving
the cold surface, the glow pass keeps only the light, and `mat.pulse` keyframes its strength.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, rgba, source_soot

GROUP = "FORGE_Emissive"
FAMILY = "emissive"
EMISSION = "emission"
"""The schema's node name for the material-level Emission node."""


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)
    soot = source_soot(w, i, p)
    color = w.mix_color(soot, i["Surface Color"], i["Soot Color"])
    shader = fam.bsdf(w, color, i["Roughness"])
    return finish(ng, out, shader.outputs["BSDF"], {"soot": soot}, FAMILY)


def finish_material(mat, nodes):
    """Add the Emission node `nodes["emission"]` sets beside the group's cold surface."""
    nt = mat.node_tree
    group = next(n for n in nt.nodes if n.type == "GROUP" and n.node_tree.name == GROUP)
    output = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    light = nt.nodes.new("ShaderNodeEmission")
    light.name = light.label = EMISSION
    light.location = (0, -200)
    for socket, value in nodes[EMISSION].items():
        light.inputs[socket].default_value = rgba(value) if isinstance(value, tuple) else value
    add = nt.nodes.new("ShaderNodeAddShader")
    add.location = (150, 0)
    nt.links.new(group.outputs["Shader"], add.inputs[0])
    nt.links.new(light.outputs["Emission"], add.inputs[1])
    nt.links.new(add.outputs["Shader"], output.inputs["Surface"])

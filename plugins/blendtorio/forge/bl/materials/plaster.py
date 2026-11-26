"""The plaster family group `FORGE_Plaster`: mud and lime render (BRIEF C3).

`forge.bl.mat.mud_plaster`'s treatment with its levers as inputs. Render over mud brick is
patched for its whole life, so coarse Voronoi patches at about two cells per tile go pale; a
limewash, off at `Wash` 0, survives as a few large islands whose cell walls a noise warps; hollows
go to a dark multiple of the body. The albedo spread is authored, not lit: under the standard rig
a convex mass shows the light a roof and walls, and the fill closes most of the gap. Relief runs
off the meso octave only, since the micro octave is under a shipped pixel.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, source_soot, stack

GROUP = "FORGE_Plaster"
FAMILY = "plaster"


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)
    meso = w.noise(p, i["Scale"], 8.0, 0.55)
    micro = w.noise(p, w.mul(i["Scale"], 7.5), 2.0, 0.4)

    warp = w.node("ShaderNodeTexNoise")
    w.feed(warp.inputs["Vector"], p)
    w.feed(warp.inputs["Scale"], w.mul(i["Wash Scale"], 1.8))
    warp.inputs["Detail"].default_value = 3.0
    warped = w.vec("ADD", p, w.vec("SCALE", w.vec("SUBTRACT", warp.outputs["Color"],
                                                  (0.5, 0.5, 0.5)), scale=i["Wash Warp"]))
    wash = fam.voronoi(w, warped, i["Wash Scale"])
    wash = w.mul(w.remap(fam.grey(w, wash.outputs["Color"]), i["Wash Low"], i["Wash High"]),
                 i["Wash"])
    body = w.mix_color(wash, i["Base Color"], i["Wash Color"])

    patches = fam.voronoi(w, p, i["Patch Scale"], "F1", 0.95)
    patch = w.mul(w.remap(fam.grey(w, patches.outputs["Color"]), 0.30, 0.76), i["Patch"])
    pale = w.vec("ADD", w.vec("SCALE", i["Base Color"], scale=i["Pale"]), _lift(w, i))
    pale = w.mix_color(1.0, pale, (1.0, 1.0, 1.0), "DARKEN")  # clamped at white
    deep = w.vec("SCALE", i["Base Color"], scale=i["Deep"])
    cavity = w.mul(fam.cavity(w, 0.18, 0.94, 0.30), i["Cavity"])
    soot = source_soot(w, i, p)
    rough = fam.span(w, micro, i["Roughness Min"], i["Roughness Max"])
    color, rough, _ = stack(w, body, rough, 0.0, (
        (patch, pale, i["Roughness Min"], None),
        (cavity, deep, i["Roughness Max"], None),
        (soot, i["Soot Color"], 0.95, None),
    ))
    relief = fam.bump(w, meso, i["Relief"], i["Relief Distance"])
    shader = fam.bsdf(w, color, rough, relief, i["Specular"])
    return finish(ng, out, shader.outputs["BSDF"], {"cavity": cavity, "soot": soot}, FAMILY)


def _lift(w, i):
    """`Pale Lift` as a grey vector, to add to every channel."""
    node = w.node("ShaderNodeCombineXYZ")
    for axis in "XYZ":
        w.feed(node.inputs[axis], i["Pale Lift"])
    return node.outputs["Vector"]

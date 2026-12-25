"""The brick family group `FORGE_Brick`: fired brick in a running bond (BRIEF C3).

New, after `forge.bl.mat.firebrick`. The bond is `Brick Width` by `Row Height` tiles with thin
joints, nudged by a little noise so courses are hand-laid. It reads object coordinates, or at
`UV Bond` 1 the UV map in tile units, so courses register to authored masonry. Firing variation,
aggregate, splash, runs and soot read anchored object coordinates and world height, so they stay
on the part as it turns. Splash rises from the ground to `Splash Height`; runs fall from under
whatever shelters the face; soot comes only from a source.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, ray_shelter, source_soot, stack

GROUP = "FORGE_Brick"
FAMILY = "brick"


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)

    def cells(k):
        return w.mul(i["Noise Scale"], k)

    tex = w.node("ShaderNodeTexCoord")
    bond = w.node("ShaderNodeMix", data_type="VECTOR")
    w.feed(bond.inputs[0], i["UV Bond"])
    w.feed(bond.inputs[4], p)
    w.feed(bond.inputs[5], tex.outputs["UV"])
    jitter = w.node("ShaderNodeTexNoise")
    w.feed(jitter.inputs["Vector"], p)
    jitter.inputs["Scale"].default_value = 18.0
    jitter.inputs["Detail"].default_value = 3.0
    offset = w.vec("SCALE", w.vec("SUBTRACT", jitter.outputs["Color"], (0.5, 0.5, 0.5)),
                   scale=0.003)
    brick = w.node("ShaderNodeTexBrick")
    w.feed(brick.inputs["Vector"], w.vec("ADD", bond.outputs[1], offset))
    brick.inputs["Scale"].default_value = 1.0
    brick.inputs["Mortar Smooth"].default_value = 0.35
    brick.inputs["Bias"].default_value = 0.0
    for socket, name in (("Mortar Size", "Mortar Size"), ("Brick Width", "Brick Width"),
                         ("Row Height", "Row Height"), ("Color1", "Clay Color"),
                         ("Color2", "Clay Dark Color"), ("Mortar", "Mortar Color")):
        w.feed(brick.inputs[socket], i[name])

    # Sharp-sand aggregate at 13 cells per tile, about 2.6 shipped px a lump.
    grit = w.node("ShaderNodeTexNoise")
    w.feed(grit.inputs["Vector"], p)
    w.feed(grit.inputs["Scale"], cells(13.0))
    grit.inputs["Detail"].default_value = 6.0
    color = w.mix_color(i["Aggregate"], brick.outputs["Color"], grit.outputs["Color"], "OVERLAY")

    variation = w.noise(p, cells(7.0), 3.0, 0.62)
    irregular = w.add(0.62, w.mul(variation, 0.48))
    firing = w.mul(w.remap(w.noise(p, cells(2.6), 2.0, 0.56), 0.34, 0.76, smooth=True),
                   i["Firing"])

    geo = w.node("ShaderNodeNewGeometry")
    z = w.axis(geo.outputs["Position"], "Z")
    nz = w.axis(geo.outputs["Normal"], "Z")
    splash = w.mul(w.clamp(w.mul(w.add(w.remap(z, i["Splash Height"], 0.04),
                                       w.mul(brick.outputs["Fac"], 0.42)), i["Splash"])),
                   irregular)
    up = w.node("ShaderNodeCombineXYZ")
    up.inputs["Z"].default_value = 1.0
    shelter = ray_shelter(w, geo, up.outputs["Vector"])
    side = w.sub(1.0, w.remap(nz, 0.35, 0.7))
    stretch = w.node("ShaderNodeMapping")
    stretch.inputs["Scale"].default_value = (5.0, 5.0, 0.45)
    w.feed(stretch.inputs["Vector"], p)
    streak = w.remap(w.noise(stretch.outputs["Vector"], cells(2.0), 1.0), 0.48, 0.72)
    drip = w.mul(w.mul(w.mul(shelter, side), streak), i["Drip"])
    cavity = w.mul(fam.cavity(w, 0.14), i["Cavity"])
    soot = source_soot(w, i, p, cells)
    heat = w.mul(w.mul(i["Heat Field"], i["Heat"]),
                 w.remap(w.noise(p, cells(3.0), 2.0), 0.3, 0.6))
    dry = w.sub(1.0, w.clamp(i["Heat Field"]))
    salt_attr = w.node("ShaderNodeAttribute", attribute_name="salt_zone").outputs["Factor"]
    salt_src = w.math("MAXIMUM", w.math("MAXIMUM", i["Patina Field"], i["Leak Field"]), salt_attr)
    salt_patch = w.remap(w.noise(p, cells(4.5), 3.0, 0.62), 0.32, 0.68, smooth=True)
    salt = w.clamp(w.mul(w.mul(w.mul(salt_src, dry), salt_patch), i["Salt"]))

    rough = w.add(i["Roughness"], w.mul(variation, 0.18))
    color, rough, _ = stack(w, color, rough, 0.0, (
        (firing, i["Firing Color"], 0.80, None),
        (heat, i["Heat Color"], 0.84, None),
        (splash, i["Splash Color"], 0.92, None),
        (drip, i["Drip Color"], 0.88, None),
        (salt, i["Salt Color"], 0.96, None),
        (cavity, i["Cavity Shade"], 0.95, None, "MULTIPLY"),
        (soot, i["Soot Color"], 0.95, None),
    ))
    relief = fam.bump(w, brick.outputs["Fac"], i["Relief"], 0.010, invert=True)
    relief = fam.bump(w, grit.outputs["Fac"], 0.18, 0.006, relief)
    shader = fam.bsdf(w, color, rough, relief, i["Specular"])
    return finish(ng, out, shader.outputs["BSDF"],
                  {"cavity": cavity, "dirt": splash, "drip": drip, "soot": soot,
                   "heat": heat, "salt": salt}, FAMILY)

"""The masonry family group `FORGE_Masonry`: quarried and dressed stone (BRIEF C3).

New, after `forge.bl.mat.rubble_stone`: per-cell tone, a tone per block, a pitted face and dark
joints. The joint is the deepest concavity on a building, so cavity is strong: if it does not go
dark the courses stop separating and a wall reads as one lump with a pattern on it. Arrises
lighten where weather rounds them (layer `edge_wear`, cause proposed); soot comes only from a
source. The pocking runs off its own coarse octave, under the 16 cells per tile ceiling; the fine
octave only roughens.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, source_soot, stack

GROUP = "FORGE_Masonry"
FAMILY = "masonry"


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)

    def cells(k):
        return w.mul(i["Noise Scale"], k)

    geo = w.node("ShaderNodeNewGeometry")
    bevel = w.node("ShaderNodeBevel", samples=8)
    w.feed(bevel.inputs["Radius"], i["Bevel Radius"])
    normal = bevel.outputs["Normal"]
    edge_raw = w.remap(w.sub(1.0, w.vec("DOT_PRODUCT", normal, geo.outputs["Normal"])),
                       0.003, 0.04)

    # Per-cell tone, then one tone per block: each block is its own object in the masonry parts.
    cell = fam.voronoi(w, p, cells(i["Cell Scale"]))
    tone = w.mul(w.remap(fam.grey(w, cell.outputs["Color"]), 0.28, 0.74), i["Variation"])
    color = w.mix_color(tone, i["Base Color"], i["Pale Color"])
    info = w.node("ShaderNodeObjectInfo")
    block = w.add(1.0, w.mul(w.sub(info.outputs["Random"], 0.5), w.mul(i["Block Variation"], 2.0)))
    color = w.vec("SCALE", color, scale=block)

    micro = w.noise(p, cells(w.mul(i["Cell Scale"], 6.75)), 2.0, 0.4)
    rough = w.clamp(w.add(w.sub(i["Roughness"], 0.06), w.mul(micro, 0.12)))
    cavity = w.mul(fam.cavity(w, 0.14, 0.94, 0.30), i["Cavity"])
    edge = w.mul(w.mul(edge_raw, w.remap(w.noise(p, cells(6.0), 2.0, 0.6), 0.25, 0.55)),
                 i["Edge Wear"])
    soot = source_soot(w, i, p, cells)
    heat = w.mul(w.mul(i["Heat Field"], i["Heat"]),
                 w.remap(w.noise(p, cells(3.0), 2.0), 0.3, 0.6))
    dry = w.sub(1.0, w.clamp(i["Heat Field"]))
    salt_attr = w.node("ShaderNodeAttribute", attribute_name="salt_zone").outputs["Factor"]
    salt_src = w.math("MAXIMUM", w.math("MAXIMUM", i["Patina Field"], i["Leak Field"]), salt_attr)
    salt_patch = w.remap(w.noise(p, cells(4.5), 3.0, 0.62), 0.32, 0.68, smooth=True)
    salt = w.clamp(w.mul(w.mul(w.mul(salt_src, dry), salt_patch), i["Salt"]))
    color, rough, _ = stack(w, color, rough, 0.0, (
        (heat, i["Heat Color"], 0.84, None),
        (salt, i["Salt Color"], 0.96, None),
        (cavity, i["Cavity Color"], 0.95, None),
        (edge, i["Pale Color"], 0.85, None),
        (soot, i["Soot Color"], 0.95, None),
    ))

    pock = w.noise(p, cells(i["Pit Scale"]), 5.0, 0.7)
    relief = fam.bump(w, pock, i["Relief"], 0.02, normal)
    relief = fam.bump(w, micro, w.mul(i["Grit"], 0.35), 0.006, relief)
    shader = fam.bsdf(w, color, rough, relief)
    return finish(ng, out, shader.outputs["BSDF"],
                  {"edge": edge, "cavity": cavity, "soot": soot, "heat": heat, "salt": salt},
                  FAMILY)

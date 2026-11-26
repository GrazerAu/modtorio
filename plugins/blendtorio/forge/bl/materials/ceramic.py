"""The ceramic family group `FORGE_Ceramic`: worn fired clay (BRIEF C3).

`forge.bl.mat.canal_ceramic`'s treatment with its levers as inputs. The failure designed against
is plastic: uniform roughness and a smooth normal. So the body mottles at three scales, crazing
gathers into patches (unmasked it reads as crazy paving), sparse chips expose raw body and dent
the surface, roughness follows the grit and is never smooth, and relief has a coarse forming
octave and real tooth. The canal's height bands and arris brightening are its own placements, not
the material's.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, source_soot, stack

GROUP = "FORGE_Ceramic"
FAMILY = "ceramic"


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)
    macro = w.noise(p, 3.4, 4.0, 0.68)
    meso = w.noise(p, 8.0, 4.0, 0.55)
    micro = w.noise(p, 26.0, 2.0, 0.45)

    craze = fam.voronoi(w, p, i["Craze Scale"], "DISTANCE_TO_EDGE")
    line = w.mul(w.sub(1.0, w.remap(craze.outputs["Distance"], 0.0, i["Craze Width"])),
                 i["Craze"])
    crazing = w.mul(line, w.remap(macro, 0.42, 0.62))

    chip = fam.voronoi(w, p, 5.5, "F1", 0.95)
    cell = w.mul(w.remap(chip.outputs["Distance"], 0.055, 0.020), i["Chip"])
    shift = w.mul(i["Chip"], 0.24)
    chips = w.mul(cell, w.remap(meso, w.sub(0.74, shift), w.sub(0.94, shift)))

    color = w.mix_color(w.remap(macro, 0.34, 0.70), i["Body Color"], i["Dark Color"])
    color = w.mix_color(w.remap(meso, 0.38, 0.74), color,
                        w.vec("SCALE", i["Body Color"], scale=1.30))
    # The pale fired skin survives in broad patches where the body is lightest.
    skin = w.mul(w.remap(meso, 0.36, 0.66), w.remap(macro, 0.45, 0.70))
    color = w.mix_color(skin, color, i["Rim Color"])
    cavity = w.mul(fam.cavity(w, 0.20, 0.96, 0.40, samples=12), i["Cavity"])
    soot = source_soot(w, i, p)
    rough = fam.span(w, w.remap(micro, 0.30, 0.70), i["Roughness Min"], i["Roughness Max"])
    color, rough, _ = stack(w, color, rough, 0.0, (
        (chips, i["Raw Color"], i["Roughness Max"], None),
        (crazing, w.vec("SCALE", i["Body Color"], scale=0.46), i["Roughness Max"], None),
        (cavity, i["Cavity Color"], i["Roughness Max"], None),
        (soot, i["Soot Color"], 0.95, None),
    ))

    relief = fam.bump(w, macro, 0.55, i["Form"])
    relief = fam.bump(w, chips, 0.85, 0.030, relief, invert=True)
    relief = fam.bump(w, micro, 0.80, i["Grit"], relief)
    relief = fam.bump(w, crazing, 0.45,
                      w.math("MAXIMUM", w.math("DIVIDE", 0.104, i["Craze Scale"]), 0.008),
                      relief, invert=True)
    shader = fam.bsdf(w, color, rough, relief, i["Specular"])
    return finish(ng, out, shader.outputs["BSDF"], {"cavity": cavity, "soot": soot}, FAMILY)

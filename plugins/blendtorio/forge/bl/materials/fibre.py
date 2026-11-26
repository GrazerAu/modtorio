"""The fibre family group `FORGE_Fibre`: rope, cord and reed (BRIEF C3).

`forge.bl.mat.reed_rope`'s treatment with its levers as inputs. A cord at game size is 2 to 4
shipped px across, so its twist is sub-pixel; what reads is that it is fibrous and matte against
what it binds: fine directionless grain, a strong bump and almost no sheen. `Lay` is a grain
frequency, not a pitch. Each object takes its own tone, so sixteen lashings are sixteen cords.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, source_soot, stack

GROUP = "FORGE_Fibre"
FAMILY = "fibre"


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)
    fine = w.noise(p, i["Lay"], 4.0, 0.62)
    grit = w.noise(p, w.mul(i["Lay"], 3.2), 2.0, 0.50)
    info = w.node("ShaderNodeObjectInfo")
    tone = fam.span(w, info.outputs["Random"], w.sub(1.0, i["Variation"]),
                    w.add(1.0, i["Variation"]))
    half = w.mul(i["Fibre"], 0.5)
    band = w.remap(fine, w.sub(0.5, half), w.add(0.5, half))
    color = w.mix_color(band, w.vec("SCALE", i["Base Color"], scale=0.55),
                        w.vec("SCALE", i["Base Color"], scale=1.45))
    color = w.vec("SCALE", color, scale=tone)
    cavity = w.mul(fam.cavity(w, 0.10), i["Cavity"])
    soot = source_soot(w, i, p)
    rough = w.add(w.mul(grit, 0.10), w.sub(i["Roughness"], 0.05))
    color, rough, _ = stack(w, color, rough, 0.0, (
        (cavity, i["Cavity Shade"], 0.97, None, "MULTIPLY"),
        (soot, i["Soot Color"], 0.97, None),
    ))
    shader = fam.bsdf(w, color, rough, fam.bump(w, grit, i["Fuzz"], 0.001), i["Specular"])
    return finish(ng, out, shader.outputs["BSDF"], {"cavity": cavity, "soot": soot}, FAMILY)

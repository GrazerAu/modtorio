"""The glass family group `FORGE_Glass`: sight glasses, lids and viewports (BRIEF C3).

`forge.bl.mat.glass`'s treatment with its levers as inputs. Perfectly clear glass renders as
nothing at render density, the contents with no lid, so the glass stays slightly rough and
smudged and keeps the ring of specular that says there is a cover. Handling smudges raise the
roughness by up to `Smudge`; soot from a source darkens it and stops the light through it.
"""

from __future__ import annotations

from . import family as fam
from .wear import anchored, finish, source_soot

GROUP = "FORGE_Glass"
FAMILY = "glass"


def build():
    ng, w, i, out = fam.start(FAMILY)
    p = anchored(w)
    smudge = w.noise(p, i["Smudge Scale"], 5.0, 0.55)
    rough = w.math("MINIMUM", w.add(i["Roughness"], w.mul(smudge, i["Smudge"])), 0.6)
    soot = source_soot(w, i, p)
    color = w.mix_color(soot, i["Tint"], i["Soot Color"])
    shader = fam.bsdf(w, color, w.mix_float(soot, rough, 0.9))
    w.feed(shader.inputs["IOR"], i["IOR"])
    w.feed(shader.inputs["Transmission Weight"], w.sub(1.0, soot))
    return finish(ng, out, shader.outputs["BSDF"], {"smudge": smudge, "soot": soot}, FAMILY)


def finish_material(mat, nodes):
    """Glass is seen from inside a vessel too, so both faces render."""
    mat.use_backface_culling = False

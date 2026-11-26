---
name: finish/verdigris
kind: finish
status: candidate
intents: verdigris, patina, green copper, green brass, copper patina, teal stains, green runs, aged copper, weathered brass, carbonate, white lead bloom, lead patina, chalky lead joints, oxidised copper green
impl: forge/bl/materials/metal.py
last_verified: 2026-10-19 (against the patina term and Run Water mix in metal.py, the copper, brass, brass-old and lead library files, layers.toml verdigris and carbonate, and the mixer's stage 11 and 16 sources)
summary: The patina layer coloured per metal; it follows water (crevices, leaks, weeps, sweat), never edges or hot metal. Copper and brass green, lead goes chalky.
---

# Verdigris and carbonate

WHAT
: The deposit water leaves on copper and brass (verdigris, green) and on lead
  (carbonate, pale and chalky). It forms where water stands, in crevices,
  leaks and weeps and on sweating faces, and never on rubbed edges or hot
  metal.

APPLIES WHEN
: Copper, brass and lead parts: library materials `copper`, `brass`,
  `brass-old` and `lead`.

DO NOT APPLY
: Iron and steel. The same layer is coloured rust brown there
  ([finish/rust](finish-rust.md)). A copper part that is hot all over, such as
  a still head or firebox jacket: put a `HEAT` source on it and it stays brown.

## PREFERRED METHOD

Set up the part as in [finish/library-material](finish-library-material.md),
then decide where the water is ([finish/water](finish-water.md)).

| Material | `patina_color` | `patina` | Runs from lips |
|---|---|---|---|
| copper | teal (schema default 0.11, 0.26, 0.21) | 0.35 | verdigris, green only where wet |
| brass | olive | 0.25 | verdigris |
| brass-old | olive | 0.45 | verdigris |
| lead | pale carbonate | 0.35 | none |

On brass the olive patina sits on an olive-brown body, so a brass leak reads as
a darker stain, not green. Put a joint that must read green on copper.

```python
from forge.bl import mat, materials

kettle = materials.get("copper", "MY_Kettle")
greener = materials.get("brass-old", "MY_Valves", patina=0.6)
source("PATINA", "seam tee", seam_tee, (0.24, 0.24, 0.66), 0.8)
source("LEAK", "seam tee", seam_tee, (0.2, 0.2, 0.66), 0.75)
source("HEAT", "firebox", firebox_top, (1.2, 1.2, 0.8), 0.9)   # dries the copper above the fire
mat.wear_sources()
```

- With no source, the default `patina` fills crevices only: AO within 0.16 m
  times the amount. Faces spill, weep and streak only where a source or offset
  makes the part wet (above 0.6; see [finish/water](finish-water.md)).
- Verdigris runs from lips (`runs = "verdigris"`, `Run Water` 1) take the green
  only where the part is wet or sweating; elsewhere the same run is a dark oxide
  streak. So a dry copper building has dark runs and green only at its leaks.
- Where it forms the patina is opaque and metallic 0. A strong, saturated
  patina over large faces reads as mint paint at game size; the mixer dulled
  copper's teal toward grey-green and kept the film a little over half strength.
- On lead, the patina is the carbonate: put `PATINA` sources at wiped joints and
  below vents, where water and vapour reach the lead.

REUSABLE IMPL
: `forge/bl/materials/metal.py` (patina, Run Water); `forge/materials/copper.toml`,
  `brass.toml`, `brass-old.toml`, `lead.toml`.

LOCAL EXEMPLAR
: A copper mixer's aged-finish pass
  (stage 11) puts `LEAK` and `PATINA` pairs at four wiped joints and a patina
  bloom under the relief vent; its copper-runs pass puts a `HEAT` source
  under the mixer bowl so the fired copper stays brown. Prior art on the legacy
  group.

AVOID BY DEFAULT
: Raising `patina` on the whole material to get green. It fills every crevice
  of every part at once and reads as paint; place sources instead.
: Verdigris on top faces, ledges or edges. Water runs off them; the shader
  already keeps it off edges.

EXCEPTIONS
: Heavily aged architectural copper, such as a roof, where green over every
  face is the brief: raise `patina` and add `sweat`, and say so in the brief.

VERIFY
: Render `patina` and sample the joint, flange face or crevice: at least 0.1
  where the part is wet (a flat face reads lower; see
  [finish/water](finish-water.md)), at most 0.02 inside a
  heat source and at most 0.02 on a rubbed edge (`tests/test_materials_placement.py`,
  `verdigris`, `test_verdigris_keeps_off_rubbed_edges`). At game size, green
  appears at the joints and leaks the brief names and nowhere else, and the
  copper body still reads brown.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production copper build places its verdigris by
  sources on library materials and passes review.

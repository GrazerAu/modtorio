---
name: finish/soot
kind: finish
status: candidate
intents: soot, sooty, blackened, smoke stains, soot around a firebox, soot above a flue, soot on a chimney, scorched, black stains near a vent, fire marks, soot runs, settled soot
impl: forge/bl/materials/wear.py
last_verified: 2026-10-19 (against wear.py wear_sources and source_soot, the soot term in metal.py, every family schema's soot keys, and the placement test's source_soot row)
summary: SOOT empties at fireboxes, flues and vents blacken every family inside their reach; ambient settled soot and soot runs come with the metal grime layer.
---

# Soot

WHAT
: Black combustion deposit: saturated near a firebox mouth, flue or vent and
  fading with distance (source soot), plus the light settled soot on tops and
  in runs that every worn metal carries (ambient soot).

APPLIES WHEN
: Source soot: any part of any family near a fire, flue, exhaust or vent.
  It is the one layer every family has.

DO NOT APPLY
: A building with no combustion: ambient soot comes with the grime layer and
  needs nothing from you ([finish/grime-and-dust](finish-grime-and-dust.md)).

## PREFERRED METHOD

Set up the parts as in [finish/library-material](finish-library-material.md),
then put one `SOOT` empty at each cause.

```python
from forge.bl import mat

source("SOOT", "firebox mouth", (0.0, -0.95, 0.35), (0.5, 0.35, 0.7), 0.9)
source("SOOT", "flue cap", flue_top, (0.45, 0.45, 0.4), 0.75)
mat.wear_sources()
```

- Shape the empty to the plume, not a sphere: taller than wide above a mouth,
  so the soot climbs the face above the opening. Full strength inside half the
  scale, gone at the scale.
- Size the plume to the wall the camera sees. At the 45 degree camera a
  vertical face shows at 0.7 of its height, so a lintel or band just above the
  mouth hides a short plume; add a second, tall `SOOT` empty above the mouth
  (scale z about 0.75) to carry it past them.
- On a face that leans back as it climbs, such as a dome or a battered wall,
  measure the plume's height along the face, not in plan from the fire. A
  plume sized in plan stops short on the retreating face and draws a level
  belt or a sharp line instead of soot that climbs and fades.
- Settled soot on tops reads grey, not black.
- Amount per material: `soot` (default 1), colour `soot_color`. On metal the
  layer is the field times `soot` over noise (0.75 to 1.25 of it, at most 1),
  with up to 60 % less on rubbed edges.
- Glass takes soot by losing transmission, so a sooted window darkens.
- Ambient soot on metal is the `settled` mask (tops, scaled by `grime` and
  `weather`) and soot runs, which follow the rust runs on their own lines
  ([finish/rust](finish-rust.md)).

REUSABLE IMPL
: `forge/bl/materials/wear.py` (`wear_sources`, `source_soot`);
  `forge/bl/materials/metal.py`; the `soot` keys in every
  `forge/materials/schema/<family>.toml`.

LOCAL EXEMPLAR
: A copper mixer's aged-finish pass
  (stage 11) places `SRC_SOOT_relief` round the relief vent's mouth at scale
  (0.45, 0.45, 0.4), strength 0.75. `tests/fixtures/materials_placement_scene.py`
  places one low on a block face and samples inside and outside it. Prior art
  and a test scene, not APIs.

AVOID BY DEFAULT
: A dark noise patch for soot; it reads as dirt, and has no cause.
: One huge soot source over the whole building. Soot saturates near its cause;
  a building black all over loses the value steps that make it read.

EXCEPTIONS
: A part blackened by its own process, such as a firebox interior, is a dark
  material choice (`steel-blackened`), not soot.

VERIFY
: Render `soot`: at least 0.5 inside the source and at most 0.01 outside it
  (`tests/test_materials_placement.py`, `source_soot`). Move the empty in a
  disposable copy and the soot must move with it. At game size the soot is a
  readable dark plume at the opening, not a smudge.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production build sources its soot this way and
  passes review.

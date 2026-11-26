---
name: finish/edge-wear
kind: finish
status: candidate
intents: edge wear, worn edges, bright edges, rubbed metal, polished edges, chipped edges, scuffs, silvered timber edges, weathered arrises, corners catch the light, bare metal on corners
impl: forge/bl/materials/metal.py
exemplar: tests/fixtures/materials_placement_scene.py
last_verified: 2026-10-19 (against forge/bl/materials/metal.py edge and polish terms, schema metal/timber/masonry edge keys, and tests/test_materials_placement.py edge_wear row)
summary: Bevel-normal nicks and wide-bevel scuffs on convex edges; tune Edge Color, Edge Polish and Bevel Radius, model real edges.
---

# Edge wear

WHAT
: Hands and tools rub convex metal edges bare and bright; weather silvers
  timber and masonry arrises.

APPLIES WHEN
: A metal, timber or masonry part with exposed convex edges: plate borders,
  flange rims, band edges, handles, steps, beam arrises.

DO NOT APPLY
: Brick, ceramic, plaster, fibre and glass: their families have no edge layer.
  A machined part that should read bright all over is a material choice
  (`steel-polished`, or `forge_clean`), not more edge wear.

## PREFERRED METHOD

Set up the part as in [finish/library-material](finish-library-material.md).
Edge wear needs no source; the geometry places it.

1. Model the edge. The shader finds it where the Bevel node's rounded normal
   leaves the shading normal, so it needs a real crease between faces. A smooth
   shaded cylinder with no end cap edge, or an edge already rounded by a large
   mesh bevel, gives nothing to find.
2. Tune it with the family's keys:

| Family | Keys | Defaults |
|---|---|---|
| metal | `edge` (rubbed colour, required), `edge_polish`, `bevel_radius` | polish 0.85, radius 0.04 m |
| timber | `edge` (arris colour, required), `edge_wear`, `bevel_radius` | 0.75, 0.012 m |
| masonry | `pale` (arris colour, required), `edge_wear`, `bevel_radius` | 0.20, 0.011 m |

```python
from forge.bl import materials

bright = materials.get("brass", "MY_HandrailBrass", edge_polish=1.0, bevel_radius=0.02)
dull = materials.get("iron-rusted", "MY_StandIron", edge_polish=0.4)
```

- The metal mask is nicks where the Bevel normal departs 0.003 to 0.04, plus
  scuffs where the wide bevel departs 0.05 to 0.18, broken by noise into chips.
  The colour layer is the mask times `edge_polish`, so 0 turns it off without
  changing other layers.
- Rubbed metal is metallic 1 at `bare roughness - 0.22 x edge_polish`, never
  below 0.25.
- Edge wear subtracts from other layers: tarnish loses 0.7 of the edge mask,
  verdigris none where the edge is worn, and soot and splash up to 60 %.
- `bevel_radius` sets how wide the band reads: as wide as the part allows,
  just under half its thinnest plate, or the plate's two edges merge into one
  band. Keep the default 0.04 m on parts 0.08 m or thicker; 0.015 m is for
  0.05 m flange plates. At game size a band under about two shipped pixels is
  lost, so never go narrower than the plate requires.

REUSABLE IMPL
: `forge/bl/materials/metal.py`, `timber.py`, `masonry.py`; keys in
  `forge/materials/schema/<family>.toml`.

LOCAL EXEMPLAR
: `tests/fixtures/materials_placement_scene.py` samples the `edge` region on the
  block's vertical corner (`bevel_radius` 0.12 so the band spans pixels). A
  test scene, not an API.

AVOID BY DEFAULT
: A brighter `bare` colour to make edges read; it brightens every face.
: A mesh bevel wider than the shader's `bevel_radius`, which removes the crease
  the shader looks for.

EXCEPTIONS
: Steel and brass linkage that is meant to read machined takes
  `steel-polished` or `edge_polish` 1.0 with `forge_clean` 0.85 on the part.

VERIFY
: Render the `edge` output (see [finish/library-material](finish-library-material.md),
  Seeing a mask): it is at least 0.05 on convex edges and at most 0.01 mid-face
  (`tests/test_materials_placement.py`, `edge_wear`). Expect 0.35 to 0.8 on a
  convex edge depending on the material (`steel-dark` about 0.4, iron and brass
  about 0.75); count `edge` of 0.2 or more as rubbed. At game size the rubbed
  edges should read as thin bright lines on the silhouette's corners, not as a
  halo on every face.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production build tunes edge wear through these keys
  and passes review.

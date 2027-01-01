---
name: finish/tarnish
kind: finish
status: candidate
intents: tarnish, oxide film, oxidised metal, dull metal, aged copper, brown copper, darkened brass, grey lead oxide, metal looks too shiny, metal reads as plastic, metal reads as paint, mottled oxide
impl: forge/bl/materials/metal.py
last_verified: 2026-10-19 (against forge/bl/materials/metal.py tarnish term, schema metal.toml tarnish keys, forge/materials/*.toml metal entries, and the mixer's stage 11 docstring)
summary: The oxide film over bare metal; thicker in cavities, thinner on rubbed edges; metallic on copper and brass, a deposit on iron, steel and lead.
---

# Tarnish

WHAT
: The oxide film every metal grows, which turns bright metal brown, grey or
  black and is thicker where air and hands do not reach.

APPLIES WHEN
: Every metal part. It is on by default in every metal library material.

DO NOT APPLY
: Non-metal families. Bright machined parts take less tarnish, not none: lower
  `tarnish` or use `steel-polished`.

## PREFERRED METHOD

Set up the part as in [finish/library-material](finish-library-material.md).
Tarnish needs no source.

| Key | Effect |
|---|---|
| `tarnish` | amount, 0 to 3 |
| `tarnish_color`, `tarnish_dark_color` | the film, mixed by oxide noise |
| `tarnish_roughness` | the film's roughness |
| `tarnish_metallic` | 1: a thin film that stays metal (copper, brass). 0: a thick oxide that is a deposit (iron, steel, lead) |
| `mottle` | how blotchy the film is |
| `forge_tarnish_offset` | per-part property, added to the amount |

```python
from forge.bl import materials

kettle = materials.get("copper", "MY_KettleCopper", tarnish=0.9, mottle=0.4)
for ob in old_patch_plates:
    ob["forge_tarnish_offset"] = 0.25     # older plates, darker
```

- The mask is the amount over oxide and mottle noise, plus 0.35 of the cavity
  mask and 0.25 of the lower-edge rim band, minus 0.7 of the edge mask.
- Pick the library material for the metal before tuning: list the available
  metal ids with `forge find --materials` (or check Core and project overrides
  per [model-materials.md](../../forge/references/model-materials.md#pick-the-right-material-source)).
- Step neighbouring parts apart in value with `forge_tarnish_offset` or
  `forge_tone_offset` before adding other wear, so the building does not read as
  one casting ([model-materials.md](../../forge/references/model-materials.md#liquids-and-grime)).

REUSABLE IMPL
: `forge/bl/materials/metal.py`; keys in `forge/materials/schema/metal.toml`.

LOCAL EXEMPLAR
: A copper mixer's aged-finish pass
  (stage 11): copper that read as glossy orange paint, 10 % of lit pixels bright
  and saturated against vanilla's 3.3 %, was given a broad brown oxide with
  bright rubbed edges. Prior art on the legacy group; the keys have the same
  names.

AVOID BY DEFAULT
: Lowering `bare` to make metal darker. The oxide is a layer over metal; a dark
  bare colour removes the bright edges and worn patches that show it is metal.
: `tarnish_metallic` 1 on iron or steel: rust is not shiny.

EXCEPTIONS
: Heat tint lies directly over tarnish and is also a film
  ([finish/heat-tint](finish-heat-tint.md)).

VERIFY
: Render the `tarnish` output, averaging at least ten pixels on an upper convex
  edge (a low edge, or a high-`mottle` material such as `iron-pale`, reads more
  tarnished): the concave corner exceeds that rubbed edge by more than 0.2 (`tests/test_materials_placement.py`,
  `test_tarnish_is_thicker_in_cavities_than_on_rubbed_edges`). Measure the
  shipped frame with the tone check (`forge verify <build> --set render`, or the
  `tone` findings of `forge review`); a metal still too bright and saturated
  needs more tarnish, not a darker key. A `hot_saturated` miss on a copper or
  brass build is this case: raise `tarnish` or lower `edge_polish` on the
  material that covers the most surface, and rerun the review.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production build tunes tarnish through these keys and
  passes the tone check.

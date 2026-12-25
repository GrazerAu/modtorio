---
name: finish/heat-tint
kind: finish
status: candidate
intents: heat tint, heat discolouration, temper colours, blued steel, hot metal colour, heat marks, fire-heated copper, hot pipe, firebox heat, dry hot metal, keep verdigris off hot parts
impl: forge/bl/materials/metal.py
last_verified: 2026-10-19 (against the heat and dry terms in metal.py, heat_color in the metal library files, the placement test's heat_tint and verdigris rows, and the mixer's stage 16 heat source)
summary: HEAT empties tint metal in the material's own heat colour and dry it, so no verdigris, leak or sweat forms in their reach.
---

# Heat tint

WHAT
: The colour metal takes from sustained heat, and the dryness that comes with
  it: a hot part carries no verdigris, leak or sweat.

APPLIES WHEN
: Metal near a fire or carrying hot fluid (firebox jackets, still heads, the
  hot end of a condenser, vapour lines, exhausts), and `brick` or `masonry`
  surfaces exposed to radiant heat (kiln arches, firebox throats, flues).

DO NOT APPLY
: Families without a `heat` mask (`timber`, `ceramic`, `plaster`, `fibre`,
  `glass`, `emissive`). A part that glows: that is emission
  ([model-glow.md](../../forge/references/model-glow.md)), or
  [cooling metal](finish-cooling-metal.md) when it was just cast or heated.

## PREFERRED METHOD

Set up the parts as in [finish/library-material](finish-library-material.md),
then put one `HEAT` empty over each hot zone.

```python
from forge.bl import mat, materials

jacket = materials.get("copper", "MY_Jacket", heat=0.5)   # half tint; full reads as rose paint
source("HEAT", "fire", (0.0, 0.0, 0.3), (1.2, 1.2, 0.8), 0.9)
mat.wear_sources()
```

- `heat_color` is required on every metal material and set by each library
  file; there is no family default. `heat` (default 0.8) is the amount.
- The tint is a film: metallic 1, roughness 0.55, lying directly over tarnish,
  so every later layer (edges, grime, soot) covers it. It is patchy by noise
  inside the field, not a uniform flood.
- Every heat source also dries: patina, leak and sweat are multiplied by 1
  minus the heat field. Use a heat source with `heat` 0 on the material to dry
  a part without tinting it.
- On copper, full tint read as rose paint on the mixer; it runs at half.

REUSABLE IMPL
: `forge/bl/materials/metal.py` (heat and dryness);
  `forge/bl/materials/wear.py` (`wear_sources`).

LOCAL EXEMPLAR
: A copper mixer's copper-runs pass puts `SRC_HEAT_mixer fire` under the bowl;
  its wet-condenser pass moves
  the condenser's heat source to its vapour inlet so the inlet end stays brown
  while the cold end greens. Prior art on the legacy group.

AVOID BY DEFAULT
: A coloured material for "hot metal". It cannot dry the verdigris, and it
  tints the cold half of the part too.

EXCEPTIONS
: Blued or tempered steel that is the part's made finish, not its working
  heat, is a material choice.

VERIFY
: Render `heat`. The mask is patchy by noise: its mean inside the source is
  about 0.3 x `heat` x `forge_strength`, and its brightest patches about twice
  that: at the example's 0.5 and 0.9, about 0.13 mean and 0.27 at the brightest
  patch. Pass at least half the expected mean inside and at most 0.01 outside.
  The placement test's floor of 0.3 (`tests/test_materials_placement.py`,
  `heat_tint`) is a patch at the centre of a full-strength source at the
  default `heat` 0.8; `patina` at most 0.02 in
  the same zone (`verdigris` row). At game size the tint reads as a shift in
  the oxide's hue, not as paint; on copper it is a dark rose and subtle. Make
  the source reach the shell face the camera sees, not only the opening.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production build sources its heat this way and
  passes review.

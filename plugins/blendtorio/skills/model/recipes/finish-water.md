---
name: finish/water
kind: finish
status: candidate
intents: water stains, drip runs, drips under a lip, runoff, leak, leaking joint, weeping seam, leak stain, wet metal, sweating pipe, condensation, condenser, cold end, damp, water marks below a sill, water streaks
impl: forge/bl/materials/metal.py
last_verified: 2026-10-19 (against metal.py drip, wet, spill, weep and sweat terms, the LEAK, PATINA and SWEAT fields in wear.py wear_sources, and the mixer's stage 16 sources and probes)
summary: Drip runs fall from lips by geometry; LEAK, PATINA and SWEAT empties mark where water stands, and the metal's patina colour shows it.
---

# Water: drips, leaks and sweat

WHAT
: Where water runs and stands. Rain runs off lips in streaks the lip's width.
  A leaking joint wets the part below it in tongues. A cold part sweats a film
  over every face. On metal the wet places take the patina colour: verdigris on
  copper and brass, wet rust on iron and steel, carbonate on lead.

APPLIES WHEN
: Drip runs: any metal, timber or brick face under a lip. Leak and sweat
  sources: metal parts with a known wet cause, such as a weeping flange, a
  drain, a condensate outlet or a condenser's cold end.

DO NOT APPLY
: Hot parts. Heat dries water: inside a `HEAT` source the patina, leak,
  efflorescence (`salt`) and sweat layers vanish ([finish/heat-tint](finish-heat-tint.md)).
  `brick` and `masonry` read `PATINA` and `LEAK` for lime-salt efflorescence;
  other non-metal families take drip runs only and read `SOOT` alone.

## PREFERRED METHOD

Set up the part as in [finish/library-material](finish-library-material.md).

### Drip runs (geometry)

Model the lip: a sill, band, ledge or flange that overhangs the face. The
`drip` mask is 1 just under something a ray finds within 0.5 m above the face,
fading with the gap, along vertical streaks, on side faces only. Amount `drip`,
colour `drip_color`.

### Leaks and wet joints (sources)

```python
from forge.bl import mat

mat.anchor_objects(parts)                 # forge_top: where leaking water starts
lo, hi = bounds(flange)                    # world bounding box of the weeping joint
mid = (lo + hi) / 2
source("LEAK", "outlet flange", mid, (0.38, 0.38, 0.48), 0.65)
source("PATINA", "outlet flange", mid, (0.55, 0.55, 0.6), 0.7)
mat.wear_sources()
```

- `bounds` finds the joint only when it is its own object. On a part that is
  one mesh with its flange, use the joint's world position from the model's
  profile and placement.
- How much water a point has: `patina + 0.8 x max(PATINA field, LEAK field) +
  forge_patina_offset`, times dryness (1 minus the heat field). The part is wet
  where that passes 0.6. Copper's default `patina` is 0.35, so a source needs a
  field above about 0.3 where you want the wet look.
- Wet faces take crevice fill, tongues spilling down from the part's top edge
  (`forge_top`) a short way, and weeps under lips. A `LEAK` field narrows the
  spill into a few tongues, which suits a joint on a narrow pipe.
- Put the `LEAK` empty at the joint and a slightly larger `PATINA` empty round
  it: the leak gives the tongues, the patina the wet crevices around them.
  Strengths 0.6 to 0.85 are the mixer's range; use 0.8 to 0.85 where a flat
  face beside the joint must read wet. A flat copper wall under the leak reads
  a patina of about 0.10 at 0.65 and 0.70, and about 0.14 at 0.85. Crevices and
  flange faces read far higher, about 0.5.
- Tongues spill from the owning part's `forge_top`, the world height in metres
  of its top that `anchor_objects` writes, and reach only 0.06 to 0.28 m below
  it. A leak low on a tall part therefore spills nothing at the joint. To start
  the spill at the joint, set the part's top there after anchoring:
  `wall["forge_top"] = joint_z` (a float, world Z in metres). Every leak and
  own-top rust run on that part then starts at that height.

### Sweat (a wet film over every face)

Use a `SWEAT` source, `sweat` on the material (default 0), or
`forge_sweat_offset` on a part. The film runs in long vertical streaks and
keeps less on top faces. Scale the empty along the part so the field fades
across its joints instead of stepping at a part boundary.

```python
source("SWEAT", "condenser cold end", cold_end, (3.0, 1.3, 1.3), 0.65)
source("HEAT", "condenser inlet", inlet, (1.9, 0.95, 0.95), 0.9)   # dries the hot end
mat.wear_sources()
```

REUSABLE IMPL
: `forge/bl/materials/metal.py` (drip, patina, spill, weep, sweat);
  `forge/bl/materials/wear.py` (`wear_sources`, `anchor_objects`, `ray_shelter`).

LOCAL EXEMPLAR
: A copper mixer's wet-condenser pass
  (stage 16): a heat source at the vapour inlet, sweat and patina sources over
  the cold end and a leak at the condensate outlet. Its `field()` function
  re-computes each source's strength at probe points and asserts the hot end
  is dry and the cold end wet before anything renders. Prior art on the legacy
  group, which reads the same sources.

AVOID BY DEFAULT
: A per-part patina or sweat offset over a whole assembly. Every part then wears
  the same film, the hot end as wet as the cold end; the mixer replaced exactly
  this with sources (stage 16).
: Decal planes for leak stains.

EXCEPTIONS
: A single small part wet all over, such as a drain cup, may take
  `forge_sweat_offset` instead of a source.

VERIFY
: Probe the fields before rendering, as the mixer's stage 16 does:

  ```python
  def field(src, p):
      d = (src.matrix_world.inverted() @ p).length     # distance in the empty's scaled axes
      t = min(max((d - 0.5) / 0.5, 0.0), 1.0)
      return src["forge_strength"] * (1 - t * t * (3 - 2 * t))
  ```

  Wetness is `patina + 0.8 x max(PATINA, LEAK) + forge_patina_offset`, times 1
  minus the heat field; above 0.6 is wet. Then render the masks
  (see [finish/library-material](finish-library-material.md), Seeing a mask):
  `drip` at least 0.01 under the lip and at most 0.002 beside it, averaged over
  at least 300 pixels in a row under the lip; `patina` at least 0.1 at the
  joint, flange face or crevice where the part is wet and at most 0.02 inside a heat source and on
  a rubbed edge (`tests/test_materials_placement.py`, `drip_runs`, `verdigris`
  and `test_verdigris_keeps_off_rubbed_edges`).
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production build places its water by sources on
  library materials and passes review.

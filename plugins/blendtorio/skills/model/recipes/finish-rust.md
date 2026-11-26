---
name: finish/rust
kind: finish
status: candidate
intents: rust, rusty iron, rusted steel, rust runs, rust streaks, rust stains, rust drips, orange streaks under bolts, wet rust, corroded iron, rusty tank, rust under a lip
impl: forge/bl/materials/metal.py
last_verified: 2026-10-19 (against the metal schema's runs choices, grime_runs in forge/bl/materials/wear.py, the patina term in metal.py, iron and steel library files, and the placement test's rust row)
summary: Iron and steel library materials run rust from every lip a ray finds above a side face; water sources turn the patina layer into wet rust.
---

# Rust

WHAT
: Wet oxidation of iron and steel: streaks hanging from each lip above a side
  face, rust packed in crevices, and wet rust where a joint leaks or a surface
  sweats.

APPLIES WHEN
: Iron and steel parts: library materials `iron-pale`, `iron-rusted`,
  `steel-dark`, `steel-polished`, `steel-blackened`. All take `runs = "rust"`.

DO NOT APPLY
: Copper and brass, which run verdigris, and lead, which runs nothing
  ([finish/verdigris](finish-verdigris.md)). A part painted over iron: the
  paint is a coating patch
  ([modelling-materials.md](../../forge/references/modelling-materials.md)),
  and rust shows only where the patch leaves the body bare.

## PREFERRED METHOD

Set up the part as in [finish/library-material](finish-library-material.md).

1. Pick the iron or steel material. `iron-rusted` is heavy rust throughout
   (tarnish 1.3, roughness 0.92); `iron-pale` is weathered cast iron;
   `steel-dark` and `steel-blackened` are dark steel with rust only in runs and
   cavities.
2. Model the lips. A run starts only where a ray cast 1.9 m straight up from a
   side face finds a band, flange, bolt head, ledge or nozzle, and a short ray
   back confirms the face reaches under it. The lip must overhang the face; a
   shelf touching only the face's top edge is not a lip. A pipe passing
   overhead does not count. A run takes the width of the lip it drips from, so
   a lip under about two shipped pixels wide gives a run that disappears.
   Some runs also start at the part's own top edge (`forge_top`, written by
   `anchor_objects`) and can cover a short face, 0.25 m or so, with no lip at
   all.
3. Tune the amount: `materials.get(..., weather=1.2)` scales runs with the
   other grime; the run colours come from the `rust` choice.
4. For wet rust at a joint or under a dripping fitting, add `LEAK` or `PATINA`
   sources there; on iron and steel the patina colour is a rust brown, so the
   water-placed layer reads as wet rust
   ([finish/water](finish-water.md)).

```python
from forge.bl import mat, materials

tank = materials.get("iron-pale", "MY_TankIron")
legs = materials.get("steel-dark", "MY_Legs")
mat.anchor_objects(parts)                       # at the rest frame
source("LEAK", "drain cock", drain.location, (0.25, 0.25, 0.4), 0.8)   # see library-material
mat.wear_sources()
```

- Runs are on side faces only. A top face carries settled soot and dust
  instead ([finish/grime-and-dust](finish-grime-and-dust.md)).
- `forge_clean` and turning parts on `Per Part` 0 carry no runs.
- Rust in cavities comes from the tarnish and cavity layers; on iron the thick
  oxide is a deposit (`tarnish_metallic` 0) ([finish/tarnish](finish-tarnish.md)).

REUSABLE IMPL
: `forge/bl/materials/wear.py` `grime_runs`; `forge/bl/materials/metal.py`;
  the `runs` choices in `forge/materials/schema/metal.toml`.

LOCAL EXEMPLAR
: A contact chamber's weathering pass places
  iron runs under bands and nozzles through the legacy group, whose runs are
  the same `grime_runs`. Prior art, not an API.

AVOID BY DEFAULT
: Rust streaks from noise alone or from stretched noise: they read as a barcode
  of straight lines. Runs start at geometry.
: Decal planes for rust stains; they float off when parts move.
: Making the whole part orange. Rust at game size reads in runs and cavities
  over a darker body.

EXCEPTIONS
: A part shown freshly made or machined takes `forge_clean`; a part matched to
  vanilla takes `weather=0`.

VERIFY
: Render the `runs` output, averaged over at least 300 pixels: at least 0.1
  under a lip and at most 0.02 beside it (`tests/test_materials_placement.py`,
  `rust`). Own-top runs reach about 0.25 m, so test a lip on a face with no
  own-top runs, or 0.4 m or more below the part's top. Hide the lip in a
  disposable copy and the runs under it must go.
: Coverage: in a side view, the share of the part's opaque pixels with `runs`
  at least 0.1 should be about a tenth or more, or the runs do not read. Each
  run must be at least two shipped pixels wide at game size. Coverage passes
  while the runs do not show when they are the body's colour: rust on
  tarnished steel needs the steel greyer (`tarnish` about 0.3) and `weather`
  about 1.5.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production iron build is authored on library
  materials and passes review.

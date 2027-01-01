---
name: construction/wall-tier-fired-brick
kind: construction
status: canonical
intents: fired brick wall, fired clay wall, brick tier wall, kiln brick wall, tier 2 wall, crisp brick wall, header band, thin brick coursing
impl: forge/bl/parts/masonry.py
last_verified: 2026-08-13 (masonry.coursed_run now takes arris/arris_profile/weather, all defaulting to the module's stone-scale constants; a workshop family built at its fired-clay tier calls it at block 0.115 / arris 0.0028 / profile 0.92 / weather 0.22, judged at --stage preview and measured with scripts/tone.py against its project's building band)
summary: coursed_run IS the brick generator once its arris is a parameter -- the fixed stone-scale bevel was the gap, it is exposed now, and the crisp read was confirmed by eye and by band measurement on a brick workshop.
---

# The fired-clay-tier wall

WHAT
: The fired-clay tier's wall (`style.json` `tiers.fired_clay`): first kiln
  products, where "edges get crisp".

APPLIES WHEN
: A wall whose material is `fired_ceramic`, forming the second step of the
  tier arc — after mud, before dressed stone.

DO NOT APPLY
: A mud tier's wall — slumped, soft-arrised, no coursing in the mesh (its material draws soft brick coursing, mostly under a mud plaster).
: `construction/wall-tier-dressed-stone` — block-scaled coursed stone at the
  module's own default arris, on level beds, with quoins and a flush coping.

## What closed this recipe

It was `candidate` on one gap: **`masonry.ARRIS` was a module constant and not
a per-call parameter**, and 0.011 is tuned to round a quarried block into
weathered rubble. A course is bevelled top and bottom, so a 0.145 brick course
loses over an eighth of its height to its own pair of bed arrises — the tier's
one read, "fired is darker, redder and has an ARRIS on it", was being bevelled
away by the generator meant to produce it.

`coursed_run` now takes `arris`, `arris_profile` and `weather`, **all
defaulting to the constants it used before**, so every existing caller and
digest is unchanged (proved on a crusher build: the evaluated-geometry
digest over 324 objects and 5 frames is byte-identical before and after).
`arris` also drives the joint width, the `min_lap` floor, the gallet floor and
the sliver-course refusal; `arris_profile` toward 1.0 closes the groove to a
line, a kiln arris rather than a quarry one; `weather` scales both displace
fields and the per-block taper. And `coursed_run` now **refuses** a `block`
whose smallest drawable unit is under `3 * arris`, naming the fix.

## PREFERRED METHOD

Build the mass and openings as a mud tier does — a battered mass, and
`bm.opening_wall` for openings, never a boolean plug — then face it.

**Face only what projects.** At 45° with `u = x`, a face whose normal is ±x
projects to zero width, so the sprite is the −y and +z faces: coursing a flank
is triangles for no pixels, and the tier's three signatures all land where the
camera is — the CORNER (the mass's silhouette edges), the HEAD and the BASE.

Course the visible face with `coursed_run`, one call per course, each fed
`below=` the previous course's `joints` so the perpends stagger. Measured
working parameters, from a workshop's tier shell:

* course ~0.145 tiles — 4.6 shipped px, thin against the stone tier's ~0.25 and
  above the ~2 px floor where a course stops being a course;
* `block` ~0.115 (a 0.23 m brick), `arris` 0.0028, `arris_profile` 0.92,
  `weather` 0.22;
* `header_rate` ~0.22 with `header_w` left as the facing's thickness — the
  brief's header band, for one branch;
* `gallets=False`: a gallet wedges an uneven stone, and a moulded brick has
  nothing to take up.

Equal course depths, unlike `masonry.course_beds`'s unequal ones — the mould is
the gauge; the variety comes from the width draw and the stagger.

## The geometric tier signature — what has to read at 64 px

**Confirmed at 64 px on a brick workshop, not assumed.** Downscaled beside
t1 and t3: the CORNER goes from no vertical arris (t1) to one crisp straight
one (t2) to quoin steps (t3); the HEAD from a slumped band to a ruled eave
course to a wider square course standing visibly proud; the BASE from an eroded
foot to a level plinth, the cheapest of the three to read. The coursing itself
is texture at that size — it separates t2 from t3 at 96 px, not either from t1.

## Material

The project's `style.json` `tiers.fired_clay.wall`, `"edge": "crisp"`,
resolved by `walls.wall_albedos()`. Do not restate the numbers.
`"status": "unmeasured"` **still stands**: the block was calibrated at
`--stage preview` and measured against the band, and the workshop's brief
asks for a shipping render before the status drops.

AVOID BY DEFAULT
: Arrayed brick courses (`mod.array`) — `references/model-buildings.md`: "No arrayed
  masonry anywhere." A course is one bmesh per run.
: A boolean plug per opening. Course around it: every course below an opening's
  head is two runs, one per pier.
: `coursed_run` at its default `block`, `spread` **and `arris`** — the defaults
  are stone, and a small `block` with the arris left alone is the exact mistake
  this recipe was written about.
: A material that redraws the coursing procedurally over real blocks —
  `mat.py`'s "a procedural pitch must be REGISTERED to the geometry".

EXCEPTIONS
: A single decorative crisp course over an otherwise mud surface.

VERIFY
: `forge render <build> --stage preview` — the crispness
  question is a GUI question first.
: `forge verify <build> --set render --frame out/<entity>/preview.png`, its tone check.
: Select affected tests through [verification](../../forge/references/engine-checks.md#checks).
: `forge verify <build> --set model`.

PROMOTE
: Already `canonical`. It promoted the first time a build rendered this tier:
  a workshop family built at its fired-clay tier exercises the exposed
  arris, and the material side of the question was answered in `style.json` in
  the same change.

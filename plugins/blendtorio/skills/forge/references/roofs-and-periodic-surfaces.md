# Roofs and periodic surfaces

Split out of the `modelling-*` references — thatch, boarding, tiling and anything else whose
relief is driven by a regular structure underneath (purlins, joists, battens).

## Build a thatched or bundled roof

1. Do not model it as a displaced plane. A displaced plane has no arris, so it
   always reads as fabric regardless of hue, amplitude or noise.
2. Use `bm.loft_shells` — overlapping half-round bundles as N shells in ONE
   mesh, each lapping the one in front.
3. Size the lap: exposed band per course clears the comb floor (~8 shipped px
   of v), each course stands ≥1.8 shipped px of v proud of the tail it laps.
4. Section rolls over: crest at ~20% of the bundle's depth, taper hard behind
   it. A profile that holds full height across the exposed band reads as
   clapboard.
5. Assert both size numbers beside the geometry, plus the **shell count** on
   the evaluated mesh (union-find over its edges) — this is the only check
   that catches a later "simplification" back to one sheet before a render
   does.

## A flat roof on a low building is the LARGEST surface in the sprite

`v = 0.707*(y + z)`, so a building's roof deck occupies screen area in
proportion to its DEPTH, not its height — and at 45 degrees the key lands on
+Z. Put those together and a single-storey block on a 4x4 footprint gives the
deck roughly half the sprite, all of it the one orientation the sun reaches
square.

**It therefore gets its own albedo, and a build that carries deck and facade on
one extrusion has to break that.** `bm.opening_wall` with `thickness = depth`
makes a mass whose top face and front face are one mesh and one material, which
is convenient everywhere except here: an albedo authored for a facade the key
never reaches, applied to the brightest plane in the frame, ships as a pale pan.
The cheap fix is a thin slab standing a few millimetres proud of the mass's top,
on the wall head's own plan so it tucks under the coping with no seam — one
extra object for the orientation split `building-doctrine.md § What the band teaches` requires.

Author it DOWN, not up: a used flat roof is swept, patched and walked on, and
the doctrine's "darker and more saturated than looks right alone" is at its
strongest on the surface the key hits hardest.

## Build any periodic surface (boarding, tiles, render over lath)

A surface whose relief is driven by a regular structure underneath ships as
corrugated sheet unless all three of these are applied — lowering the
amplitude alone only makes it a fainter corrugated sheet:

1. **Seed the depth per bay**, floor low enough some bays barely move and
   merge with a neighbour (0.12 of nominal, not 0.42).
2. **Vary the depth along the sweep** — a bay with constant depth draws a
   dead-straight line at any amplitude, and that is the failure that actually
   matters.
3. **Bias the section** with an exponent under 1 on distance from the support,
   so the crest is a narrow ridge, not half the bay. Then displace at a size
   that does not divide the pitch, or it beats.

## The rules

- **A large field that keeps reading as CLOTH is a FORM failure. Stop
  re-texturing it and build the courses as solids.** One temple build's thatch
  shipped three times as a displaced plane and rendered, in order, a corrugated
  sheet, a green market awning and a grey tarpaulin — three surface treatments
  for one cause. A displaced plane has no arris, so it has neither cue that
  separates a course from the one below: the bright rim where the key catches an
  edge, and the shadow dropped into the joint under it. Without that pair *any*
  treatment reads as fabric, whatever its hue, amplitude or noise. The fix is
  `bm.loft_shells` — overlapping half-round bundles as N shells in ONE mesh,
  each lapping the one in front, the lap being the joint. Two numbers size it:
  the exposed band per course must clear the comb floor (~8 shipped px of v;
  rev 4 runs 10.5), and the course must stand **≥1.8 shipped px of v proud** of
  the tail it laps, which is what makes the rim and the corner exist at all.
  Assert both beside the geometry, and assert the **shell count** on the
  evaluated mesh — a union-find over its edges is the only check that catches a
  later "simplification" back to one sheet before a render does.
  - The relief is the section, so the section must **roll over**: put the crest
    at ~20% of the bundle's depth and taper hard behind it. A profile that
    stays near full height across the exposed band gives a flat band with a dark
    line under it, which is clapboard.
  - A ladder assert over seeded courses compares the **median over columns** of
    each course's crest, never the max. Per-bundle lump amplitude is larger than
    the rise between courses, so max-to-max compares noise with signal and fails
    on a correct build.
- **A board along Y projects to a vertical strip** — boards on a slope run
  **down** it or the slope reads as a fence.
- **A PERIODIC surface reads as manufactured, and the lever is the period, not
  the amplitude.** Sagging thatch between purlins, boarding over joists,
  render over lath, tiles on battens — anything whose relief is driven by a
  regular structure underneath. Modelled as one profile repeated at the
  structure's pitch it ships as corrugated sheet, and *lowering* the amplitude
  only makes it faint corrugated sheet: on one temple build a raised cosine
  at 0.10 tiles and again at 0.075 both read as a ribbed awning at game size.
  Three cheap moves take the period out and all three are needed:
  **(1) seed the depth per bay** with a floor low enough that some bays barely
  move and their neighbours merge (0.12 of nominal, not 0.42);
  **(2) vary the depth ALONG the sweep** — a bay whose depth is constant draws
  a dead-straight line whatever its amplitude, and N straight lines at one
  pitch *is* a profile, so this is the one that mattered;
  **(3) bias the section** with an exponent under 1 on the distance from the
  support, so the crest is a narrow ridge instead of half the bay. Then add a
  displace at a size that does **not** divide the pitch, or it beats.

# Walls and masonry

Split out of the `modelling-*` references — every rule specific to building a wall: coursing,
battering, raking and the footprint/coping insets that stack on top of them.
General geometry rules (displace, one mesh per surface, live-session tools) stay in
`modelling-house-rules.md`.

## Build a wall

1. Footprint from the prototype (`tile_width`/`tile_height`, else
   `ceil(selection_box)`).
2. A building's walls are one solid: `bm.perimeter_wall` round the plan outline,
   with parapet steps as spans and openings on any side. Its coping is a second
   call on the same outline. Two volumes are two outlines; the lower one is an
   open outline butting the taller one's plumb side. A single straight run with
   holes is `bm.opening_wall`. Never a boolean plug per opening, never a slab
   per side: battered slabs cannot share a corner, so they lap and clip.
3. Constant-section wall: `taper_ends=False`. Only pass `taper_ends=True` on a
   genuine MASS (see below) — passing it on a thin skin is a sign error.
4. Masonry wall: solid geometry with mapped brick textures and bump/normal
   relief. Geometric courses are optional when requested or needed at an outline.
5. Raking a wall: cost the plan (`keep + run + rail_runout`, not just
   `rise/tan θ`) before choosing the rake, and consider 90° instead of a
   second steeper rake.
6. Gate: `--stage clearance`, then `--stage occlusion` for the batter/coping
   inset stack.

## The rules

- **`bm.opening_wall(taper_ends=True)` says "this is a MASS", not "this
  batters".** The flag re-shears the far face the *opposite* way so a solid
  block's back leans in as its front does. On a thin skin that is a sign error
  with a 2× lever: a 0.10 flank panel on a 3.5-tile wall shipped its inner face
  0.35 the wrong way and crossed the tile edge by 0.25, while every authored
  number said it was inside. A wall of **constant section** takes
  `taper_ends=False` — the plain shear already leans both faces together — and
  then its run-axis ends stay square, so keep it short enough to die inside the
  mass it is laid on rather than running the full span.
- **When geometric courses are requested, use one bmesh per course run.**
  An array cannot vary block width, and width is the most legible property of
  masonry. Courses overlap (`h = ch * 1.10`); halve setback on flank runs.
  `mod.array` is for things that genuinely are one part repeated: bolt rings,
  rungs, balusters, treads. No arrayed masonry anywhere, quoins included.
- **A raked board's bearing face is `T·sin(rake)` further out than its top
  edge.** Derive the seat and assert it beside the geometry.
- **A raked wall costs more plan than its own run.** Budgeting `rise/tan θ`
  and stopping is the trap: the raked wall leans out, so the two walls beside
  it must be cut on a hip that follows it out, and the rail carrying THEIR
  outboard ends must run out past that too. The real bill is
  `keep + run + rail_runout`. Cost it before choosing the rake — a wall that
  fits by its own run and misses by the hip is a wall you find at the rail's
  assert, two derivations away from the one you edited. Where the budget does
  not close, take the wall to **90°** rather than to a second, steeper rake:
  a vertical face's normal is horizontal, which is the one orientation square
  to this camera, and it costs a hip rather than the "propped trapezoid" read
  two different rakes give.
- **A raked plate is the worst occluder this camera has.** Bound it in y
  against the specific *feature* behind it — the thing a viewer would miss —
  never against another part's bbox. Disjointness in u is sufficient but not
  necessary; structure legitimately occludes, only decoration reading as a
  stray line is a defect. And `y + z` is never a *clearance* test — it is draw
  order, not contact.
- **ANYTHING MEANT TO BE SEEN INSIDE A REVEAL IS PLACED AGAINST THE DARK
  PLUG'S FRONT FACE, NEVER AGAINST THE BACK OF THE REVEAL.** A wall's openings
  are capped by ONE dark solid so every hole looks into the same room (per
  `bm.opening_wall`'s reveals), and that solid has a thickness — so "the back of
  the reveal" is its CENTRE line, and a leaf, a grille, a shutter or a lamp
  seated a few millimetres behind it is *inside* the plug and the plug draws
  over it. The symptom is a hole that renders as flat near-black with the
  accent completely absent, which looks exactly like an albedo that is too
  dark, so the first three fixes attempted are all albedo. Publish the plug's
  half-thickness as a datum and seat everything against
  `back(z) - half_thickness`.

- **A COURSE THAT STANDS PROUD MOVES THE WALL PLAN OFF THE FOOTPRINT BOUND.**
  A footing, a plinth or a string course is by definition wider than what it
  carries, so if the containment bound is written about the wall the *course*
  ships outside it. Pin the outermost SOLID to the bound and inset the wall by
  the projection. The same arithmetic compounds upward and it compounds more
  than once: on a battered building with a coping, the clear area of the roof
  is inset by the course's projection, **then by the batter over the wall's
  full rise**, then by the coping's thickness — three insets, of which the
  batter is usually the largest. Deriving a deck's clear area from the
  footprint alone put a dovecote's perches through a parapet that every
  intermediate number said they cleared.

Stone material rules (`stone_brick` vs `rubble_stone`, coating-as-mask,
wash_scale) are in `modelling-materials.md § Materials` — they apply to more than walls.

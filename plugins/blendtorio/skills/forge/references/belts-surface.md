# Belts — the moving surface

Periodicity, phase, speed, UVs, material and tone for anything animated down a
run. Siblings: `belts-workflow.md`, `belts-rows.md`, `belts-geometry.md`,
`belts-ends.md`.
Evidence: grep `docs/history/learnings/belts.md`.

## The two constraints buildings never have

1. **Spatial periodicity.** Drawn content repeats with period exactly one tile
   along flow. Anything aperiodic — a leaf, a crack, a patch of moss — appears
   in *every* tile of the run at once and marches in lockstep. This is not a
   tuning problem; there is no mechanism in `belt_animation_set` for per-tile
   variation. Ambient irregularity belongs in terrain decoratives beside the
   belt, never in the belt sheet.
2. **Phase lock.** Frame *k* must be frame 0 translated downstream by exactly
   `k/frames` of one pattern period. Factorio picks the frame index from the
   transport line, so every belt of one prototype is on the same frame on the
   same tick — continuity down a run is a *geometry* guarantee, not a runtime
   one, and it is free if and only if the phase closes.

   **Every drawn water surface takes the one global phase.** A `starting_*` /
   `ending_*` patch is drawn OVER the animated straight, so a patch whose water
   is static — or advancing at any other rate — reads as reversed flow on the
   first tile of every run. One `Phase` driver, subtracted before the wrap and
   shared by every water/foam material (`_water_material` is the single
   constructor on a canal belt), is what makes that impossible by construction.

   **Measure flow with `forge verify <b> --set render`, never with an
   inline script.** Every ad-hoc method tried first was wrong somewhere: a
   correlation whose mask includes geometry-pinned water (the meniscus against
   a dam is legitimately static) locks onto the static feature and reads a
   correct row as 0.00 px/frame; a mixed mask splits the difference; raw
   luminance under semi-transparent water correlates with the static *bed*,
   not the water. The script carries the working method — diff-image mask,
   per-pixel temporal mean removed, sign calibrated on a synthetic `np.roll`
   every run — and prints PASS/FAIL per row against each row's true
   downstream. Run it before believing, or briefing anyone on, any
   flow-direction report.

## How far the art travels per cycle, measured

Cross-correlating consecutive frames of `__base__/graphics/entity/transport-belt/
transport-belt.png` (east row, belt band only, sub-pixel parabolic peak fit):

| | measured |
|---|---|
| pattern travel per frame | **1.98 source px** |
| travel over the 16-frame cycle | **31.7 px ~ 32 px** |
| at 64 source px per tile | **0.500 tile per cycle** |

So the **basic (yellow) belt advances its art exactly half a tile per animation
cycle**, which at 0.03125 tiles/tick is one frame per tick. Any belt-class asset
whose pattern has a 0.5-tile spatial period, advanced one full period across its
16 frames, therefore moves at exactly yellow-belt speed — and closes at both
the tile seam and the frame wrap. That is `periods_per_tile = 2`.

Re-derive it the same way before trusting it for a different tier; the faster
belts ship 32 frames and the ratio is not the same.

## Getting texture to repeat: wrap the flow axis onto a circle

Procedural noise sampled on a raw coordinate is aperiodic and will show at every
tile boundary. Map the flow coordinate onto a circle of circumference `period`
— `x -> (cos 2pi x/period, sin 2pi x/period) * period/2pi` — and any 3D texture
evaluated on the result is exactly `period`-periodic in x by construction. Scale
the radius as shown and a texture's `Scale` still means cells per tile. `period`
must divide one tile exactly.

The same wrap gives the animation for free: an input phase **subtracted** from x
before the wrap slides the pattern downstream, and advancing it one full period
lands back on itself, so the frame wrap is seamless too.

**Subtracted, and the sign is the whole point.** A phase *added* to the sample
coordinate runs the flow backwards: a feature sitting at texture coordinate `c`
is drawn wherever `x + phase == c`, which is `x = c - phase`, so it walks
upstream as the phase grows. **Nothing static can catch this** — a one-frame
revision has no sign to be wrong — so run `measure_flow.py` on the rendered
frames before believing the flow direction.

## Sweeps need arc-length UVs, or every texture is stretched

Object coordinates cannot texture a swept solid. A sample vector built from the
flow axis and the across-flow axis is constant down every vertical face — the
walls get one smeared streak each — and `y` is not arc length, so even the
parts that vary are squashed by the wall's slope.

Write a UV layer of `(x, s)` in the sweep, where `s` is cumulative distance
**along the profile polyline**, and sample that instead. It is isometric with
`x`, so one unit of UV is one tile of surface in both directions and a texture's
`Scale` finally means the same thing on the bed, the wall and the crest. The
profile is a closed loop, so `s` wraps on exactly one quad — put that quad on
the underside. A belt build should assert the
v-range against the profile perimeter so a missing layer fails at
`--stage geometry` rather than rendering one flat colour.

**Anything sampling object coordinates has to move to a UV before curves
exist.** Object x is a straight line through an arc, so ripples sampled on it
run straight through the corner while the channel turns underneath. On a
straight the UV is object x and y exactly, which is how the change is verified
to have altered nothing.

## Curves: normalised path position, and they run slower

Texture a curve on **normalised** path position, not true arc length. A quarter
turn is `π/4` tiles; texturing by true length leaves the pattern mid-period
where it meets the straight it joins and puts a seam on every corner in the
factory. Normalising costs a 27% stretch along flow and is what makes a curve's
pattern genuinely move 21% slower. Vanilla does the same and it is invisible.
Lengthening the curve's pattern to "fix" it breaks the seam with the straight
it joins.

## Apparent speed is bought with the spatial period, never the frame rate

The engine will not let a belt's animation rate be set independently of its
speed. The only lever is `periods_per_tile`: a pattern with *m* periods per tile
advances `1/m` tile over the full loop and reads at `1/m` belt speed, while
still closing at both the tile seam and the frame wrap.

## A short period makes distinctive detail legible as a repeat

The two constraints fight each other. `periods_per_tile = 2` is what buys
yellow-belt speed, so the drawn pattern repeats every half tile — and any detail
*recognisable enough to be named* then reads as the same motif stamped down the
run. A Voronoi edge network at four cells per period put the same little
right-angled hook six times across a three-tile review render.

The period cannot be lengthened; it is the speed. Make the pattern
unrecognisable instead: use **contours of a noise field** — the thin band where
a noise crosses its own mid level — rather than a cell structure, and run it
fine enough that one period holds a dozen threads. Contours are curved,
branching and unequal, which is also what vanilla's wave crests look like.
Periodicity is untouched; only the *readability* of the repeat changes.

Corollary for review: judge a repeat on the multi-tile run, never on one tile,
and judge it after the detail is at final contrast — a faint pattern hides its
own period.

## Match vanilla's tail, not its percentiles

Fitting a material to a vanilla asset's median and p95 is how you get a flat
slab. Vanilla water's p50 and p95 are eleven levels apart — but its p99.9 is
sRGB (34, 138, 168) against a median of (26, 89, 104), a bright cyan carried by
thin broken threads over about **one percent** of the surface. That one percent
is the entire reason it reads as water, and a p95 fit throws it away. Measure
p99, p99.5 and p99.9, and measure what *fraction* of pixels sit above a
luminance threshold, before authoring anything meant to sit beside vanilla art.

Where vanilla's variation lives matters too, not just how much: across the water
texture, blue moves 17% while red moves 4.7x. Its pattern is warm-and-cool, not
light-and-dark.

## Nothing below a pixel exists

Shipped relief and shipped detail have a hard floor at roughly one pixel of the
**final** sprite. A grit bump of half a source pixel reads as injection-moulded
plastic; glint threads whose cells land under a screen pixel are erased by
antialiasing entirely, and the mask that should peak at 1 peaks at 0.28.
Convert every distance and every feature size to shipped pixels before
believing in it, and remember the 45 degree camera costs across-flow detail a
further `cos 45`.

Related: **two masks multiplied peak at 1 only where both peak**, which is
almost nowhere. Re-map the product through a `MapRange` so the layer controls
coverage rather than quietly controlling intensity too.

## Belt-class assets have their own tonal band

Belts sit in the same midtone band as buildings but roughly 60 points lower at
p95, because a belt is a surface that transported items must read *against*.
The measured numbers and the band belong in the project's `style.json` belt band;
treat p95 as a **ceiling**, not a target, and check it in context.

**A belt-class asset has no massing to buy darks with**, so albedo goes almost
straight to the top of the histogram: a form a tenth of a tile tall sits near
full key on every surface, and a pale treatment authored at the palette's own
limestone value overshoots the ceiling by forty points — not a near miss.
Author the whole colour family down by a *scale* (0.55× settled it), then buy
the pale read back by **raising the darks toward the body**, which lifts the
median without touching the highlights. Chasing it with the highlight instead
fails twice: it breaches the ceiling and the flanks read as rubble.

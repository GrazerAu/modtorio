---
name: technique/steam-loop
kind: technique
status: candidate
intents: steam, steam wisp, vent plume, safety valve steam, steam leak, smoke volume, looping smoke, puff, smoke pass, rising noise loop
impl: none
last_verified: 2026-10-11 (against the exemplar's `steam`)
summary: A box-domain volume whose noise rises in two layers half a loop apart, crossfaded so each wraps at zero weight, drawn alone in the smoke pass under its own top margin.
---

# A looping steam or smoke wisp

WHAT
: A wisp, plume, jet or puff that loops with the building's animation in the smoke pass.

APPLIES WHEN
: A building shows steam or smoke as a rendered working visualisation.

DO NOT APPLY
: Smoke the engine draws from the prototype's own `smoke` sources. Fire and lamps: the glow pass
  ([glow-and-emissive.md](../../forge/references/glow-and-emissive.md)).

## PREFERRED METHOD

1. Each wisp is a box mesh domain with a Principled Volume, tagged `forge_smoke_only`, its local Z
   up the plume. Density is an envelope times thresholded noise: radius r0 at the root to r1 at
   the tip, faded inside 1/12 of each box face.
2. Two noise layers sample the domain offset along Z by `-rise * ((u + j/2) % 1)`, for j 0 and 1
   and loop phase u: half a loop apart. Mix them by `sin(pi*u)^2`, so each layer wraps where its
   weight is zero and frame N matches frame 0. The chamber's noise moves at most 0.38 of a noise
   cell a frame.
3. A puff is a Gaussian along Z whose centre and size are keyed per frame. The chamber's tower
   puff leaves on frame 1 with the strike and is spent by frame 22.
4. Place a leak where the camera sees the joint with open air above it, by rays from the game
   camera. The chamber's first flange sat behind the product line.
5. Give the smoke pass its own `smoke_margins`: steam rises above the body's frame. The chamber's
   tower puff rises 1.5 tiles over the vent and needed a top margin of 1.6; the first run clipped
   it. Keep `smoke_role="working"` so it draws only while the machine runs.

REUSABLE IMPL
: none

LOCAL EXEMPLAR
: A contact chamber's motion pass, `steam()`. Prior art: it uses the
  chamber's helpers (`mesh`, `frame`, `box_local`) and its `FRAMES` and `LOOP`.

AVOID BY DEFAULT
: One noise layer scrolled through the loop. It jumps where it wraps.
: Judging steam on a graded render. The body grade darkens volumes to black, so judge close-ups
  with the compositor off and keep the grade on the base pass alone
  (`source_compositor_passes=("base",)`).

EXCEPTIONS
: A puff spent within the loop needs no crossfade.

VERIFY
: The smoke frames at 4x: nothing clipped at the frame top, and frame N against frame 0. Then
  the building working in game at game speed, by day and by night
  ([mod-handoff.md](../../forge/references/mod-handoff.md)).

PROMOTE
: Move `steam()` into `forge/bl` when a second building renders steam.

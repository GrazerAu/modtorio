# Projection — framing

## Framing

[spec-render-contract.md](spec-render-contract.md#building-frames) derives the frame, shift and
margins from the declaration. The frame is built round the world origin, so centre the
footprint on `(0, 0)` with its base at z = 0. The camera's distance and clip planes are in
[spec-scene.md](spec-scene.md#invariants); a model far from the origin renders empty. An object
in a collection the view layer excludes does not render either.

**Keep the building inside its footprint.** Art above the north edge covers the inserters and
belts on the row behind; art below the south edge covers the walkable tile in front; side
overhang covers the neighbouring machine. Only narrow members, such as a pennant, mast, chimney
or tree crown, may cross the north edge, within the band's ceilings
(`building-doctrine.md § Size`).

A compound's plot is not the footprint's square. Give it a rounded, irregular outline that nearly
fills the footprint and leaves the corners to terrain.

**Turning a part moves its back corner up the screen.** A building rotated in plan carries a
corner further back, so re-check `y + z` on its evaluated vertices after every turn. When the
turn breaches the bound, move the building forward or lower the part that sets it, and report a
turn that cannot fit. Do not scale a building to make it fit unless the owner asked for a smaller
one.

The game's tile grid is square, but the camera foreshortens ground depth to 0.707
(`projection-contract.md`). With the footprint, `F` tiles deep, centred on the origin, a point
at plan `y` and height `z` draws `0.707 * (y + z) - r` tiles above the entity's centre, where
the registration `r = 0.293 * F / 2` (`forge/contract.py`) puts the plan's front edge,
`y = -F/2`, on the footprint's south edge.

**The plan's `y = +F/2` is not the footprint's north edge.** Ground there draws only 0.707 of the
way up the footprint and leaves its top 0.29 bare on screen. The north edge is
`y + z = 0.914 * F` (1.83 on a 2-tile footprint, 6.40 on a 7-tile one). Ground that fills the
footprint runs back to `y = 0.914 * F`, a plan 1.414 F deep, and a part standing at the back is
bounded by its height: `y_back <= 0.914 * F - z_top`. Every full-width part keeps under that
bound. When the owner asks for more of the footprint filled, run the plan back to it before
adding height or new members.

At the form checkpoint and after a footprint or proportion change, inspect each affected
shipping view at game size with its base sprite on the registered tile grid. Compare bare
strips inside the footprint, including behind the silhouette, with the occupied areas in the
brief. Fix unintended gaps and rerender before handoff. Record deliberately open areas and
their purpose in the brief.

`model_height` only affects framing. Approximate is fine; tighten after the
first preview if there is dead space at the top.

### Each side margin pads its own side

The frame centres on the padded box, not on the entity origin: `left=0.56, right=0.25` on a
4-tile footprint holds `[-2.56, +2.25]` and, at 64 px/tile, emits a horizontal `shift` of
-10 px (-0.156 tiles). Size each side's margin to the content on that side.

Code that maps a sheet pixel to the scene, such as a probe or a measurement, starts from
`geometry(spec).u_centre` and `v_centre`, never from the entity origin. `forge/bl/occlusion.py`
left out `u_centre` and sampled 16 px off on a copper mixer from contract v3 until
`1139b40`.

And check it rather than deriving it — `scripts/framing_probe.py` walks every
frame over evaluated vertices and prints the clearance at all four edges.

### Measure the framing, never recall it

```powershell
forge diag framing <build>
```

Prints `u`/`v` extremes over **every frame** with the object and frame that set
each, then solves `cos45*D/2 + sin45*H = v_max` for the model height the content
actually needs and tabulates the dead band each candidate leaves.

Three traps it exists to close, all of which have cost this repo a revision:

- **Frame 0 is not the extreme.** A rotating tooth, a sliding bearing and a
  shaking chassis each peak somewhere else. The crusher's `v_max` is on
  `SpringBarrel` at **frame 33**; framing off frame 0 clips it on frame 33 and
  the still looks perfect.
- **`bound_box` is not the mesh.** It overstates a rotated gear by ~0.05 tiles,
  which is 7 px of sheet bought for nothing. Read evaluated vertices.
- **A number in two places goes stale in one of them.** The probe prints it; the
  spec quotes what it printed and says which commit it came from.
- **AN ARGUMENT ABOUT WHICH PART IS HIGHEST IS NOT A MEASUREMENT.** `v =
  0.707*(y+z)` makes "the thing at the back must win" a tempting derivation and
  it is frequently wrong: the mud-brick house's spec reasoned that its blind
  north parapet at `y` 1.94 had to be the crown, and the probe found a **palm
  frond** 0.32 tiles above it. Write the comment as *re-run the probe*, never
  as *re-run the argument*.

**Sprite height is not a target to buy above the north edge.** Height at the back counts
twice (`y` and `z` both feed `v`), so the back is the first part to cross the edge. A building
that reads short beside vanilla raises parts south of the edge, or one narrow member at the
back: the mud-brick house went 1.04x to 1.12x by raising a date palm's trunk 0.45 tiles, a
narrow crown the ceilings allow. A roof or wall the building's width never crosses the edge.

### The frame is the hard bound. The selection box is a soft one

Two test files disagreed about this and each was enforcing its own rule, so the
policy is stated here once and both now point at it.

- **The rendered frame is the hard bound.** It holds `W + left + right` in `u`
  and the padded `v` range in height, plus up to 3 px of pixel-grid rounding.
  Geometry outside it is not drawn — it is *clipped*, silently, and no amount
  of Lua fixes it. Assert this on anything that reaches outward.
- **The selection box is a soft bound.** Vanilla entities overhang theirs
  routinely; the box governs mouse picking and placement, not what the sprite is
  allowed to cover. A part outside it is a composition decision, not an error.
- **But overhang is a cost, not free.** It draws over a neighbour's tile and
  over player paths. Past the selection box by more than **0.25 tiles** the part
  must be justified **in the build module, inline, next to the geometry**, in a
  comment naming what it overhangs and why. The tests assert the 0.25 bound;
  they cannot read the comment, which is the point of writing it beside the
  number that would otherwise be walked back.

Spend any overhang on narrow members, north or sideways into nothing, in preference to
downward: bottom overhang lands on the walkable tile in front of the building, and a
full-width member above the north edge hides the row behind it.

No test enforces this now: the crusher and kettle build tests that did were removed in d1b639a.
Evidence: `docs/history/learnings/projection-and-occlusion.md`, 2026-07-31.

**It is a framing number, not the model's height.** The frame's top is measured
at `(y = +D/2, z = model_height)` — the *back* of the footprint. A building whose
highest screen point is somewhere else entirely (a barrel hung out at the front,
say — depth buys `v` at the same rate height does) is framed by solving
`cos(t)*D/2 + sin(t)*H = v_max` for `H` against a **measured** `v_max`, not by
typing in the model's tallest point. Measure it with a per-collection screen
bbox over the built scene — ten lines of arithmetic over
`matrix_world @ bound_box` — and leave under about 0.3 tiles of dead band above
the content.

### Solve the `v` budget before you walk a clearance arc

A part hung off a mesh partner is confined to a circle about that partner, so
its whole reachable `v` range is fixed by the partner's position and the two
pitch radii — **before a single clearance candidate is tested**. Compute it
first:

```
v_max(part) = cos(t) * (extent_y + radius) + ... = 0.7071 * (y_max + r + z_c)
z_c ranges over [z_partner - CD, z_partner + CD]        (CD = pitch sum)
```

If the *best case* — the bottom of that circle, every clearance ignored — still
misses the height band, no amount of clearance work will find a placement, and
neither will shrinking whatever is blocking the arc. Walking 3600 candidates to
discover that is minutes of work answering a question two lines of arithmetic
answer. A crusher build's rev. 19 spent a revision on it: the blocker was
believed to be a neighbouring wheel, the arithmetic said the driving shaft's own
height was 0.029 tiles too high for the part to fit **anywhere** on its circle.

The corollary is about which part to shrink. "Shrink the part with the worst
sprite-area-per-tile" is the wrong instinct: the only part whose size changes
the frame is **the one that sets `v_max`**, and the only part whose size changes
`u` is the one at the `u` extreme. Everything else is free to be large. Read the
per-object `v_max` table off the built scene and shrink from the top of it, not
from the bottom of the occlusion table.

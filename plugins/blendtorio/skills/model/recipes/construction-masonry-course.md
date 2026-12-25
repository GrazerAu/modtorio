---
name: construction/masonry-course
kind: construction
status: canonical
intents: masonry, coursed masonry, stone course, coursed rubble, stone wall, brick course, quoins, ashlar, rubble, footing, blocks, round drum, tower, curved wall, cistern, well, round stone tank, cylinder coursing
impl: forge/bl/parts/masonry.py
last_verified: 2026-08-13 (against forge/bl/parts/masonry.py and tests/test_masonry.py)
summary: Solid masonry with mapped brick textures by default; optional helpers for explicitly requested geometric blocks.
---

# A coursed masonry wall

WHAT
: Stone or brick laid in courses, with the stagger, the quoins and the joint.

APPLIES WHEN
: A wall that is genuinely coursed and reads as individual stones at shipped
  size.

DO NOT APPLY
: A mud-plaster or rendered wall. A mud-brick house and a plastered temple
  are not coursed masonry at all — they are `bm.opening_wall` plus
  `mod.slumped`/`mod.displace`, and they touch `masonry.py` only for
  `stable_seed`. Do not course a wall that should be plastered.
: Thatch, boarding or any lapped periodic surface — different recipe, and
  different numbers (see below).

## PREFERRED METHOD

Use solid masonry forms with mapped brick textures and bump/normal relief.
Individual bricks are optional when requested or needed for an exposed outline.
Building size alone does not justify modelling every brick.

**Round, curved, or compound plans.** Default to solid masonry with mapped
brick/stone textures and bump/normal relief; add geometric relief only where
the silhouette needs it. Defer to a project's own approved brickwork helper
when one exists (for example, `_shared/brickwork.py`).

- **One course gauge per building.** Pick one `(brick_length, course_height,
  mortar_width)` gauge and snap adjoining wall heights and arch springlines to
  exact integer multiples of `course_height`, so bed joints align across drums,
  tunnels, flues, and chimneys.
- **Non-circular curves and barrel vaults.** Parameterise by physical arc
  length in tile units, never by polar angle (which stretches straight runs and
  compresses corners). On a barrel-vault tunnel, run cross-section UVs
  continuously from side wall over the vault to avoid a springline seam.
- **Tapering domes.** Never decrement integer brick counts by 1 every course
  (`N -> N - 1`) with a rear seam: half a turn opposite the seam, the `0.5`
  phase drift cancels the running-bond stagger right on the camera-facing front.
  Group courses into multi-row zones of constant even `N` (keeping a locked 50%
  bond inside each zone) separated by single half-width header-brick courses to
  absorb the taper. For fired brick keep an exact 50% running bond; reserve
  random per-course phase shifts and block-length waves for irregular stone.
- **Geometric relief options.** When real surface depth is needed on a curve:
  (a) a smooth revolved/swept solid with Geometry Nodes normal displacement
  (coarsened to ~`0.03` tile / ~1 shipped px rather than `0.01`, which inflates
  a 3×3 kiln past 200k triangles), or (b) Blender 5.2 Simple Adaptive
  Subdivision (`use_adaptive_subdivision=True`, `adaptive_space="OBJECT"`,
  `levels=0`) with Cycles material displacement (`displacement_method="BOTH"`)
  gated by a vertex `disp_mask` attribute (`0` on `Z=0` and sharp corner
  chamfers so corners never pinch). **Warning:** Forge geometry gates
  (`clearance`, `holdout-ties`, `shadow-reach`, `construction`, `clean-source`)
  and `scene_audit` read only the undisplaced depsgraph cage, so leave margin
  for render-time displacement next to moving or held-out parts.
- **Openings, sills, and coping.** On a wall pier narrower than `2 * brick_length`,
  use one framing system (one integral arch ring, or one contrasting stone/iron
  frame)—never stack inner and outer arches or double quoin columns. Build
  brick coping at full course thickness seated in a recessed dark mortar bed,
  or use a contrasting dressed stone or metal cap; never place a thin unbroken
  brick-coloured slab as a threshold sill. No shared curved-wall helper exists
  yet: the first accepted non-project build's functions move into a shared
  module when the owner promotes them.

## Optional geometric-block helpers

**Separate block objects:** `masonry.course_square`, `footing`,
`quoins`, `pinning`, `pinning_ring`, `corbel_dome` — built from `bm.brick`,
`bm.brick_run`, `bm.brick_ring`. Used by a stone igniter build.

**One bmesh per course run:** `masonry.coursed_run`,
`corners_course`, plus the pure-arithmetic layout helpers `course_beds`,
`course_widths`, `quoin_face`, `run_end`, `stable_seed`. Used by a
crusher build's masonry module.

**Dressed-block finish:** `masonry.crown_and_arris` bevels the blocks in a bmesh twice: a wide
crown on the edges `top_edges` picks, or on edges the caller picks, then a fine arris on the
rest. Used by a pyramid site's authoring pass (its blocks, the wall
coping, the capstone).

These helpers are available for geometric detail; they do not require its use.

## Numbers that DO govern this

- `ARRIS = 0.011` — the joint/bevel width.
- Course overlap ~1.10 of the block depth (`h = depth * 1.10`).
- The `min_lap` stagger constraint inside `course_widths`.
- Seeds come from `stable_seed` (CRC32), **never** `hash(str)` — Python salts
  that per interpreter, so a `hash`-seeded wall is a different wall every run.

## Numbers that do NOT govern this, despite living next door

**≥1.8 shipped px proud per course, ≥8 px exposed band, crest rollover at ~20%
depth** belong to **thatch and lapped periodic surfaces**, not stone coursing.
They were asserted for a thatch roof by a retired temple build. Nothing in `masonry.py` enforces them, and applying them to stone would be
importing a rule from the wrong surface. See
`recipes/construction-roof-thatch.md`.

AVOID BY DEFAULT
: **Accumulating block widths to fill a run.** Drawing widths and accumulating
  silently shipped short on 43% of runs — mean 15 px, worst 41 px — through an
  augmented-assignment-through-a-negative-index bug. Draw, then normalise to the
  target length. `course_widths` does this and `tests/test_masonry.py` pins it.
: A perpend (vertical joint) sitting directly over the joint below it.
: `hash(str)` for a seed.

EXCEPTIONS
: A single decorative course on an otherwise smooth wall — `quoins` or
  `pinning` alone is legitimate without a full coursed run.

VERIFY
: Select affected tests through [verification](../../forge/references/render-output.md#checks).
  `tests/test_masonry.py` exercises the
  **arithmetic** half without `bpy`: widths sum exactly to the run length, no
  block is ever ≤0 or under the minimum, the draw is skewed short, a coarser
  block yields fewer stones, no perpend runs over the joint below it across a
  200-joint sweep, beds land exactly, quoin faces alternate. It does **not**
  test `coursed_run`, `corner_block` or `stone()` — the bmesh half is unverified
  by pytest and needs the Blender-side gates.
: `forge diag integrity <build>` for the geometry.

PROMOTE
: Already `canonical` for both halves. They are reusable APIs with real call
  sites; the choice between them is the decision this recipe exists to make.

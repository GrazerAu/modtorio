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

**Round or curved plan.** A drum, tower, well or curved wall is one revolved
solid, dense enough for the relief (about 0.01 between vertices), shaded
smooth. One coursing pattern, built from position in any node tree, gives
each point its block: the angle round the axis times the course's block count,
each course set round by half a block plus a random share, block lengths varied
by a smooth wave of a whole number of periods so the pattern closes on itself;
the course from height. It returns a random per block and the distance to the
nearest joint in tiles. A Geometry Nodes modifier offsets each point along its
normal by that pattern: the block proud of its joints, eased over the arris,
its own offset and tilt, the arrises chipped in patches. The material reads the
same pattern for the tone per block, the joints in shadow, a lit top arris and
a joint bump over its own. A coping is a revolved ring with rounded arrises
and its slabs from the same pattern, one course. No shared helper yet: the
first such build's functions move into a shared module when the owner accepts
it.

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

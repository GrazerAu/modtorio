---
name: construction/wall-tier-dressed-stone
kind: construction
status: canonical
intents: dressed stone wall, limestone wall, tier 3 wall, quarried dressed wall, dressed stone tier, square coping, flush coping, level bed joints, ashlar facing
impl: forge/bl/parts/masonry.py
last_verified: 2026-11-21 (the first dressed-stone building: coursed_run levelled course by course, corners_course corner stones, a flush coping and a level plinth; shipped, and its authoring pass rerun from the bundle reproduces the master)
summary: coursed_run levelled course by course, plus corners_course, plus a flush square coping, on construction/masonry-course's "big building" API — the tier read is coursing itself, crisp and in the mesh, which the mud and fired-brick tiers deliberately withhold.
---

# The dressed-stone-tier wall

WHAT
: The dressed-stone tier's wall (`style.json` `tiers.dressed_stone`):
  quarried, squared, coursed limestone (and granite as an accent).

APPLIES WHEN
: A wall whose material is `limestone`/`granite`, the third step of the tier
  arc, genuinely reading as individual dressed stones at shipped size.

DO NOT APPLY
: A mud tier's wall (no coursing in the mesh, soft brick coursing drawn by its material under a mud plaster) or
  `construction/wall-tier-fired-brick` (thin, crisp, un-coursed-scale
  brick). This tier is the one where coursing itself is the signature, and
  applying it to the other two tiers would give them a read the style
  reserves for dressed stone.
: A round or curved plan: a drum, tower, well or cistern. `coursed_run` lays
  straight runs only. Build one revolved solid whose coursing pattern, measured
  round the plan, drives both a Geometry Nodes relief and the material's block
  tone and joints (`construction/masonry-course`, Round or curved plan). Never
  `bm.brick_ring` or `course_square` blocks on a wall-sized body [owner
  2026-11-25, of a drum built from `brick_ring` wedges: "why ... have you made it
  out of individual bricks instead of a cylinder with textures, geometry nodes
  and compositors and effects"].

## PREFERRED METHOD

This is `construction/masonry-course`'s "big building" API, applied to a
dressed-stone tier rather than restated: **`masonry.coursed_run`
for one course of one wall as a single bmesh**, `masonry.corners_course` for
the four corner stones of that course, both fed `below=` the previous
course's `joints` so perpends can never form a running joint. See
`construction/masonry-course` for the full contract (`stable_seed`,
`course_beds`, `course_widths`) — it is not restated here.

**Level every course.** Dress each stone of a course to the course's bed and
top, with the bed joint open 0.009, and to one face, so each bed reads as one
level line across the face and the corner stones are the only proud stones.
Cut each opening square through the courses, with a sill stone and a head
stone on the nearest bed; a door's lintel is one stone the full course high.
`coursed_run` gives each stone its own bed and face, so levelling is a pass
over its output: a `level()` pass local to the first building, with no shared implementation yet.

**The coping is flush.** Square stones from the wall head to a flat top over
the parapet, mitred at the corners, a tone a stone, each face just behind the
facing's (0.004 on the first building), so no lip overhangs the wall. A proud
coping shades the head course, which can carry a painted band. Never a cavetto
curve at this size.
The owner adopted both rules as the tier's standard on 2026-11-21 ("Do
both"), after "Remove that lip overhang it's darkening the front wall of the
building" on the first dressed-stone building.

## The proud course, in practice

The plinth and the facing still stand proud, and `references/model-buildings.md` states
the consequence: "A COURSE THAT STANDS PROUD MOVES THE WALL PLAN OFF THE
FOOTPRINT BOUND... Pin the outermost SOLID to the bound and inset the wall by
the projection." **Inset the wall on every face a proud course returns over,
not only the faces on the bound** — insetting only the bounded ones leaves the
mass wider in outline than the tier below, so the tier changes the SHAPE and not
the shell; insetting all four keeps the outermost proud course on the plan the
lower tiers' wall occupies, so the crown, `model_height` and the sheet size match
across the arc. A
straight RUN is the exception: its cap stops flush at the run's ends. And where
several courses project (plinth, the facing itself), **the inset is the
LARGEST of them, once** — three insets is three chances to disagree about where
the outer plan is.

## The geometric tier signature — what has to read at 64 px

Visible bed and perpend joints from the `ARRIS` bevel groove — a real
coursed pattern, staggered (`min_lap`), never a running joint. Quoins
(`corners_course`) at every corner, alternating long-and-short
(`quoin_face`). Level bed lines. A flush square coping at the head. Coursing shadows from the
bevel groove itself, not a painted line. This is the one tier allowed to
read by banding; mud and fired-brick both withhold it deliberately.

## Material

The project's `style.json` `tiers.dressed_stone.wall` —
`"edge": "coursed"`, `"status": "unmeasured"` (calibrated at preview on a
retired masonry workshop; the first building's pass sets its own stone
tones and does not read the block). `forge/bl/parts/walls.py`'s `wall_albedos()` resolves it
against the `limestone` family. Do not restate the sink/warm numbers here,
and re-measure against the calibration build before dropping `"status"`.

AVOID BY DEFAULT
: **Arrayed masonry, quoins included.** `references/model-buildings.md`: "No arrayed
  masonry anywhere." `masonry.py`'s `corners_course` exists specifically to
  retire the arrayed quoin — its docstring names the two reasons: an array
  can only repeat the block it is handed, and it stands beside the run
  rather than in it, so a short run opens a void instead of butting real
  stone.
: `course_square`'s one-object-per-block API on anything wall-sized — right
  for a small building, wrong for a big one; see `construction/masonry-course`.
: A boolean plug per opening — course the run around the opening the way
  `bm.opening_wall` partitions a panel, never cut a hole after the fact.
: `hash(str)` as a seed — `stable_seed` (CRC32) only.

EXCEPTIONS
: A single decorative course (`quoins` or `pinning` alone) on an otherwise
  plain mass — `construction/masonry-course`'s own exception, unchanged
  here.

VERIFY
: Select affected tests through [verification](../../forge/references/engine-checks.md#checks).
  `tests/test_masonry.py` covers the coursing
  arithmetic without `bpy`.
: `forge diag integrity <build>` for the bmesh half.
: `forge render <build> --stage occlusion` for the
  plinth's and facing's proud-course inset against the footprint bound
  (`references/model-buildings.md`).

PROMOTE
: Already `canonical`. The first dressed-stone building exercises `coursed_run` and
  `corners_course` on this tier's palette, with `level()` local to its pass.
  On the second dressed-stone building, promote `level()` into
  `forge/bl/parts/masonry.py`, and give the project's `worked_metal` look
  `metallic`, `fine` and `detail`
  parameters to replace the pass's `cast_bronze`, which edits the look's node
  tree afterwards and finds its fine noise by the literal scale 60.0.
  `"unmeasured"` stays until a shipping render is measured against the block,
  a measurement question rather than a construction one.

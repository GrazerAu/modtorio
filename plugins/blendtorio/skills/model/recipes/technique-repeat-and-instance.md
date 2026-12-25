---
name: technique/repeat-and-instance
kind: technique
status: canonical
intents: array, repeat geometry, many copies, instancing, duplicate, a row of, a ring of, planks, palings, tiles
impl: forge/bl/bm.py
last_verified: 2026-08-13 (exemplar repointed 2026-11-08 after reading shed.py:264; against bm.loft_shells / bm.log_row / bm.brick_run and forge/build_audit.py)
summary: One aggregate mesh or one repeat modifier holding many units, not one modified object per unit. In code, a generator loop. In a live session, Array, linked duplicates or a scatter.
---

# Repeat and instance

WHAT
: Making N of something — courses, planks, palings, bolts, tiles, teeth.

APPLIES WHEN
: A visual unit recurs. Which is most of a building.

DO NOT APPLY
: To something that only looks repeated. Four walls of one hopper are four
  surfaces at four angles to the key, not one wall four times.
: Masonry courses — use `construction/masonry-course`; never use Array or
  Curve/Simple Deform modifiers to bend or repeat rigid brick or stone units.

## PREFERRED METHOD in code: one aggregate mesh, built in a loop inside the generator

In a build module, the repo's real pattern is a bmesh generator that loops over stations *inside*
one `bm.new()` and emits a **single object** holding every unit:

| Generator | Makes |
|---|---|
| `bm.loft_shells(groups, ...)` | N disjoint shells in one object — thatch courses, tiles |
| `bm.log_row(stations, ...)` | a row of logs as one object |
| `bm.revolve(...)`, `bm.spur_gear(...)` | a ring of segments or teeth in one object |

**One object per unit is correct only when a real per-unit variable demands it.**
`bm.brick_run` and `bm.brick_ring` do emit one object per brick, because block
*width* has to vary along the run and no repeat mechanism can vary the block it
is handed. That is the exception with a reason, not the default.

## PREFERRED METHOD in a live session

The rule is the same, one repeat per visual run. The tools on a visible `.blend`:

- An Array modifier for identical units at a fixed step: Count, Relative
  Offset or Constant Offset, Merge Vertices where units touch. It stays
  editable. Apply it only when units must differ.
- Linked duplicates (Alt D) for units placed by hand. They share one mesh, so
  an edit to one edits all. Object > Apply > Scale refuses shared mesh data, as
  `technique-origins-transforms-parenting.md` records.
- `technique-geometry-nodes-scatter.md` for loose units at random.

Then run the efficiency stage under VERIFY.

## The ARRAY modifier exists and has never been used in code

`forge.bl.mod.array(ob, count, offset=(0,0,0))` is a real reusable API — a
`FIXED_COUNT` array with a constant offset. **No build calls it.** Verified
2026-10-17: zero call sites across `library/` and the content root.

So it is the sanctioned tool for truly identical repeats, and it is also
untested ground in this repository. If you are the first to use it, verify the
result rather than assuming, and say in the build's comment why the aggregate
mesh was not the answer.

AVOID BY DEFAULT
: **One independently modified object per visual unit.** `forge/build_audit.py`
  flags it: `LARGE_OBJECT_LOOP` fires on a literal loop of ≥32 iterations
  containing geometry calls, and `REPEATED_LITERAL_CALL` fires on an identical
  call appearing three or more times. Each object costs its own modifier stack.
: Building 18 loose cubes where one lofted solid was wanted. That is the
  improvisation this whole recipe corpus exists to displace.

EXCEPTIONS
: A per-unit variable the repeat cannot carry — width, as in `brick_run`.
: A unit that has to be animated or occluded independently.

VERIFY
: `forge diag audit <build>` — the static audit is the gate here,
  and it reads the source rather than the scene.
: `forge render <build> --stage efficiency` — evaluated
  triangle, object and material counts, plus independently duplicated meshes.
  It is advisory: it prints and exits 0, so read the numbers.

## The one rule that outranks the rest here

**Anything patterned that also turns must fold a whole number of times over the
loop.** A fold-1 feature on a rotating part multiplies the sheet's frame count
by the fold you were exploiting — on the noria, one replaced board took 24
frames to 192. Put the repair story on the parts that do not turn.
`../forge/references/model-mechanisms.md` owns the arithmetic.

PROMOTE
: Already `canonical` for the aggregate-mesh path. The ARRAY modifier stays
  `candidate`-grade until a build actually ships one.

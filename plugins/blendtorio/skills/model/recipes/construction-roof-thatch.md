---
name: construction/roof-thatch
kind: construction
status: canonical
intents: roof, thatch, thatched roof, tiles, roof tiles, shingles, lapped courses, periodic surface, boarding, reads as cloth, corrugated
impl: forge/bl/bm.py
last_verified: 2026-11-08 (a workshop shed's roof read; bm.loft_shells last checked 2026-08-13)
summary: N disjoint solid shells in ONE object. A displaced plane has no arris, so any treatment on it reads as cloth.
---

# A roof, thatch, or any lapped periodic surface

WHAT
: A surface built from overlapping courses — thatch bundles, tiles, shingles,
  boarding.

APPLIES WHEN
: The surface's identity comes from the repetition of a solid unit that laps
  the one in front of it.

DO NOT APPLY
: A smooth render, a plastered roof, a sheet-metal roof — those genuinely have
  no arris and should not be given one.

## PREFERRED METHOD

```python
bm.loft_shells(groups, *, closed=True, caps=True, name="Loft", collection=None)
```

Consecutive rings **within** a group are bridged into a tube; rings are never
bridged **between** groups. So N groups give N disjoint solid shells inside one
mesh and one object — which is the whole point, because a procedural material
samples per object, and courses split across objects are courses that do not
match.

```python
# a workshop shed's roof
reed = bm.loft_shells([_course_rings(i) for i in range(L.ROOF_COURSES)],
                      closed=True, caps=True, name="ShedReed", ...)
```

`bm.loft_rings` is the single-group case of the same function.

## THE RULE: a large field that keeps reading as CLOTH is a FORM failure

**A displaced flat plane has no arris**, so it has no lit-rim-plus-shadow pair,
so *any* surface treatment on it reads as fabric — regardless of the texture.
A retired procedural temple roof shipped three times under three different treatments
and rendered, in order, a corrugated sheet, a green market awning and a grey
tarpaulin. The cause was form, not texture, all three times.

The numbers that make a course read. A retired temple build asserted
them; no live build asserts them, so they are targets to measure at game size. A workshop
shed's layout made the same decisions
for its four-course roof (pitch 13.5 shipped px, lap 1.18 of the pitch):

| Bound | Why |
|---|---|
| `COURSE_STEP * 0.7071 * SHIP_PPT > 1.8` | ≥1.8 **shipped** px proud of the course it laps — under that there is no rim |
| `8 < COURSE_BAND_PX < 16` | the exposed band of each course |
| crest at ~18–20% of depth (`COURSE_CREST_T = 0.18`) | the section must **roll over**, or it is clapboard |

**These numbers are thatch's, not masonry's.** Stone coursing governs itself
differently — see `recipes/construction-masonry-course.md`.

AVOID BY DEFAULT
: **A displaced plane.** It is the failure above.
: **Tuning amplitude to fix corrugation.** A raised-cosine sag at the purlin
  pitch was *more* corrugated than flat, and dropping amplitude 0.10 → 0.075
  only made the corrugation fainter. The fix is breaking the **period** — seed
  depth per bay, vary along the sweep, bias the section — not the amplitude.
: One object per course.

EXCEPTIONS
: Boarding, in this repo, is a **material** and not geometry: `mat.palm_boards`
  draws the board pattern on a surface. No build models literal planks. If a
  build needs real modelled boards, that is new ground.

VERIFY
: **Count the shells on the evaluated mesh.** A retired temple roof ran a union-find
  over the evaluated thatch mesh's edges and asserted the shell count equals the course
  count; it would have caught revisions 1 to 3: *a single shell is a slab with a texture
  on it.* No live build carries that assert, so add it when
  building a lapped roof; it is the one that distinguishes the failure from the fix.
: Select affected tests through [verification](../../forge/references/render-output.md#checks).
  Add a focused build test when changing the proud/band numbers or
  the section crest position; the historical asset-specific test was retired.
: Judge at **game size** with `forge diag context <build>`, never at 4x —
  a 4x preview under-reports periodicity because the ribs are far apart in it.

PROMOTE
: `bm.loft_shells` is a generic primitive and already `canonical`. Its call sites
  include a shed roof, a kiln and a reed boat's hull.

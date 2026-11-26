---
name: construction/wall-opening
kind: construction
status: canonical
intents: wall opening, door, doorway, window, port, hole in a wall, opening in a wall, jamb, reveal, lintel opening, a wall with holes
impl: forge/bl/bm.py
last_verified: 2026-11-08 (a workshop shed's walls read; bm.opening_wall last checked 2026-08-13)
summary: One mesh with the holes already in it — the cells inside an opening are never emitted, so every reveal comes from one extrusion.
---

# A wall with openings in it

WHAT
: A whole wall, with its doors and windows, as one manifold solid.

APPLIES WHEN
: Any wall with an opening. Also the right answer for a wall with none, because
  `openings=()` is legal and you get the batter for free.

DO NOT APPLY
: An arch — `bm.arc_band` builds that as an overlapping band.
: A wall whose openings must animate or open.

## PREFERRED METHOD

```python
bm.opening_wall(u0, u1, z0, z1, openings=(), *, thickness, plane="x", at=0.0,
                batter=0.0, sign=1.0, taper_ends=False, name="Wall",
                collection=None)
```

`openings` is `((u_centre, width, z0, z1), ...)`. What it actually does, in
order: builds grid lines from the panel bounds plus every opening's own edges;
marks the cells that fall inside an opening; lays a vertex grid, shearing depth
by `sign * batter * (z - z0)`; **emits faces only for the non-hole cells**;
extrudes that face region through `thickness`, which drags the hole rims along
and produces jambs, head and sill for free.

**No boolean.** The hole is a face that was never emitted. Exact rather than
approximate.

**`batter` is a TANGENT, not an angle.** Callers pass `tan(radians(deg))`.

## `taper_ends` is a MASS flag, and on a skin it is a 2x error

**A MASS leans on all four faces; a WALL leans on one pair.** `taper_ends=True`
adds a u-shift on the two extreme columns and re-shears the far face by
`-2 * sign * batter * dz`, so front and back converge as height rises.

Set it on a constant-section **skin** and that far-face correction pushes the
inner face outward instead. This happened in a retired temple build: its cella flank skin
(0.10 thick, holed) was built with `taper_ends=True` and shipped **0.25 tiles
past the tile edge** while every authored number said it was inside. Caught by
the containment walk at `--stage clearance`, not by eye. The fix in the code
today is `taper_ends=False` on constant-section skins ("One solid per run, constant section,
`taper_ends=False`").

## A CURVED wall, or an opening that is not a rectangle

`bm.opening_wall` is a flat panel partitioned into rectangles, and both halves of
that are limits. A tap-hole or firing port is an **arch** through a **cone** —
wrong on both axes — and it is what used to reach for a cutter prism and an
applied `DIFFERENCE`.

```python
bm.revolved_opening_wall(profile, openings=(), *, thickness, u0=0.0, u1=TAU,
                         segments=48, name="Wall", collection=None)
```

`profile` is the `(r, z)` lathe profile `bm.revolve` takes and describes the
inner surface; `thickness` is added **radially**, which is how brick is laid —
horizontal beds of a constant depth, not a shell offset along the cone's normal.
`openings` are closed `(u, z)` outlines with **`u` in radians**;
`forge.geom.arch_outline(half_width, sill, axis, radius=, centre=)` authors the
round-headed one and converts tile widths to angles against the wall's radius —
skip that conversion and the head ships as an ellipse.

The mechanism is `opening_wall`'s, one level up: the rows bounding an opening
**bend onto its outline**, so the arch's curve is a real mesh edge and the cells
beside it stay quads, and the surviving region is extruded once. Same guarantee —
reveals for free, one manifold solid, no boolean.

Four things it refuses rather than approximates, each because it ships as
geometry that looks plausible and measures wrong: an outline that is not
u-monotone or that pinches to nothing at its extremes (a circle — give it jambs);
one that leaves the panel; a profile station trapped inside an opening's height
band, which would leave T-junctions down the rim; and two openings overlapping in
`u`. A full-`TAU` span stitches its own seam, and an opening authored round the
other way is shifted a whole turn rather than rejected — but one that *straddles*
the seam is refused, and the fix is to rotate `u0`.

AVOID BY DEFAULT
: **A wall assembled from piers, sills and heads as separate solids.** The
  function's own docstring names the three defects: every internal joint between
  overlapping slabs is a seam that a `displace` opens into a visible crack,
  because the two solids wander independently; a procedural material reads
  per-object, so a facade in twelve pieces is twelve slightly different walls;
  and twelve objects cost twelve draw items and twelve modifier stacks for one
  surface.
: A boolean. See `recipes/technique-boolean-cut.md` — the repo has never used
  one.

EXCEPTIONS
: An opening that must animate.
: A wall whose openings are genuinely in separate structural masses — then it
  is two walls, and `opening_wall` twice.

VERIFY
: `forge render <build> --stage clearance` with a containment
  assert beside the geometry, walking the **evaluated** bbox. That is what
  caught the skin incident, and it is why the assert has to be in the build.
: `forge diag integrity <build>` — the extrusion should
  leave one manifold solid.

PROMOTE
: Already `canonical`, with five call sites across two builds.

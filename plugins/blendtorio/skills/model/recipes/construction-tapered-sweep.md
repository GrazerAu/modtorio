---
name: construction/tapered-sweep
kind: construction
status: candidate
intents: tapered member, swept solid along a curve, reed bundle, bundle, sheaf, horn, spar, punt pole, mast, cable, cord run, rope run, sapling, springy pole, tapering pipe, curved member, stalk, thatch bundle, tusk, tapered tube, sweep a circle along a path
impl: forge/bl/bm.py
last_verified: 2026-08-15 (against bm.loft, bm.transport_frames and bm.loft_shells, and a reed boat's hull)
summary: bm.loft sweeps a per-point radius along a curved path with parallel-transport frames. For N such members in ONE object, take the frames and hand rings to bm.loft_shells.
---

# A member that follows a curve and changes thickness along it

WHAT
: A solid swept along an arbitrary 3D path, with its own radius at every
  station: a reed bundle, a horn, a flue that bends, a springy pole, a cord run,
  a tapering spar.

APPLIES WHEN
: The section is round (or an ellipse of a fixed orientation) but the **path
  curves** and/or the **radius varies**. That is the case `bm.revolve` cannot
  reach at all and `bm.log_row` answers only for straight, parallel, untapered
  members with flat sawn caps.

DO NOT APPLY
: A constant round section about one axis — that is `construction/pipe-tube`.
: A section whose *shape* changes along the sweep (a canal bank, a roof course,
  a tread-and-riser profile) — that is `bm.loft_rings` / `bm.loft_shells` with
  the profile written out per station.

## PREFERRED METHOD

```python
bm.loft(points, radii, *, segments=16, name="Loft")   # ONE object
```

`points` is the path, `radii` is one radius per point. Frames come from
**parallel transport**, which is the whole reason this exists: a naive Frenet
frame twists the section at an inflection, and a hull's sheer or a spring
ribbon has one at each end. Call sites: a workshop lathe's sapling pole and its drive cord,
a crusher's springs and a reed boat's hull.

### N members that must share ONE object

`bm.loft` emits an object per call, and the repeat-and-instance rule wants a run
of twenty bundles as one mesh — a procedural material samples per object, so
twenty separately emitted bundles render as twenty slightly different reeds.
Take the frames and build the rings yourself:

```python
frames = bm.transport_frames(points)                 # [(u, v), ...]
rings  = [[p + u*ru*cos(a) + v*rv*sin(a) for a in ...]
          for p, (ru, rv), (u, v) in zip(points, radii, frames)]
ob = bm.loft_shells(groups, closed=True, caps=True)   # N disjoint shells, 1 mesh
```

`transport_frames` is `bm.loft`'s own frame code, extracted so the two cannot
drift apart. A build-local copy of the transport loop is the thing to avoid.

`(ru, rv)` unequal gives a **flat** member — a paddle blade, a leaf spring —
without a second primitive. On a straight path along +y the frame is
deterministic (`u = z`, `v = x`), so the ellipse's orientation is knowable.

### Grain that follows the curve — `uv_scale`

A swept member has a direction: stalk, grain, rope lay. Box projection cannot
follow a curve and `uv_member` assumes one straight axis, so the sweep writes
its own:

```python
bm.loft_shells(groups, uv_scale=(u, v))     # repeats per TILE of arclength
```

`v` along the sweep, `u` around the circumference, both world arclength, and `u`
being that ring's own perimeter makes the image converge with the member rather
than stretch. End caps take the ring's own plane. Pick the scale from the shipped
pixel: the skiff's 0.23-tile bundles are 0.70 repeats per tile.

Its two measured limits (bend density; the folded `u` that kills the closing
seam) are stated with numbers in `references/model-materials.md` § Sweep UVs.
**Do not restate them here** — an earlier revision claimed uniform density in
three places at once.

### Taper by a windowed radius, not by cutting the path

To end a member part-way along a shared station list, multiply its radius by a
window that runs down to ~0.1 over a fade and drop the stations outside it. A
hard cut leaves a flat sawn disc, which is a *plank* end; a reed or a stalk ends
tapered.

AVOID BY DEFAULT
: `bm.revolve` / `bm.tube` for a curved or tapering member — circular section
  about one axis only.
: `bm.log_row` for anything that tapers — its caps are flat and sawn.
: A `bm.loft` call per member when the members share a material.
: A ring of near-zero radius to "close" a sweep — `caps=True` closes it, and a
  degenerate ring is zero-area faces the integrity gate will report.

EXCEPTIONS
: A single hero member with its own material is fine as its own `bm.loft`
  object, and gets per-object material variation for free.
: A **closed loop** (a band round a girth) cannot use `bm.loft` — build the
  rings, repeat the first ring last, and pass `caps=False`, or the two
  coincident cap faces sit inside the solid.

VERIFY
: `forge render <build> --stage efficiency` — a sweep is
  `stations * segments * 2` triangles per member and multiplies fast. The
  skiff's 25 members at 31 stations and 8 segments are 12.5k of a 61k budget.
: the integrity gate's **zero-area face** and **non-manifold edge** counts: a
  repeated path point gives a zero-length tangent and a collapsed ring.
: `--stage clearance` — overlapping swept members are the normal case here
  (bundles nest, cords bed in), so declare `CLEARANCE_ALLOW` rather than
  leaving the gate advisory.

PROMOTE
: `candidate` because the flat-ellipse and windowed-taper halves have one
  consumer each. A **second** build that lays a cluster of tapered members
  across a beam promotes `transport_frames` + ring building into
  `forge/bl/parts/`.
: `uv_scale` went into `bm.loft_shells` on first use rather than staying
  build-local: only the primitive owning the ring topology can label it — a
  build sees the rings but not the loop order.

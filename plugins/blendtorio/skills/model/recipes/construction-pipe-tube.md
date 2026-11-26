---
name: construction/pipe-tube
kind: construction
status: canonical
intents: pipe, tube, flue, chimney, cylinder, round section, hoop, band, ring, barrel, solid of revolution, lathe, bore
impl: forge/bl/bm.py
last_verified: 2026-08-13 (against bm.revolve / bm.tube / bm.cylinder and the closed-profile seam fix)
summary: One lathe primitive. A closed profile must not repeat its first point, or the shell gets a seam of non-manifold edges.
---

# A pipe, tube or anything turned

WHAT
: A solid of revolution about Z — a pipe stub, a flue, a hoop, a barrel shell,
  a drum.

APPLIES WHEN
: The section is circular and constant about an axis.

DO NOT APPLY
: A swept surface whose section is not circular — a canal bank, a ramp, a roof
  course. That is `bm.loft_rings` / `bm.loft_shells`.

## PREFERRED METHOD

```python
bm.revolve(profile, *, segments=48, close_bottom=True, close_top=True)
```

`profile` is a list of `(r, z)` points. Two thin wrappers cover the common
cases:

| Want | Call |
|---|---|
| a solid cylinder | `bm.cylinder(r, z, h)` — `revolve([(r,z),(r,z+h)])` |
| an open-ended annulus: a pipe stub, a flue, a rim | `bm.tube(...)` — a closed 4-point profile with `close_bottom=False, close_top=False` |
| an iron hoop round a round thing | `forge.bl.parts.metal.band(radius, z, ...)` — wraps `bm.tube` |
| a barrel shell | `forge.bl.parts.cooperage.shell(...)` — wraps `bm.revolve` |

Real call sites are everywhere, such as `library/calibration/builds/calib-tank.py:40`.

## THE TRAP: a closed profile must not repeat its first point

**A profile whose last point repeats its first is a CLOSED section.** Building a
second ring of vertices at that point leaves two *coincident* boundary rings and
`2 * segments` non-manifold edges — the shell has an invisible seam down it.

Measured before the fix: `bm.tube` accounted for **128 non-manifold edges**
across two objects, and the crusher's barrel drum for **90**. `bm.revolve`
handles it now (it dedupes the closed profile's last point and reuses the first
ring), but a hand-rolled lathe will step straight into it.

This is the defect class that mesh integrity exists to catch, and nothing else
in the pipeline sees it — the render looks correct.

AVOID BY DEFAULT
: Hand-rolling a ring loop instead of calling `bm.revolve`.
: Boolean-ing a bore. Generators take a `bore=` parameter; `bm.spur_gear` does.
: A `segments` count that does not divide the rotational fold of a part that
  turns — the seams then fail to close over the loop.

EXCEPTIONS
: A section that must vary along its length — use `bm.loft_rings` with a ring
  per station instead.

VERIFY
: `forge diag integrity <build>` — **non-manifold edge
  count is the check that matters here.** A correct closed profile gives zero;
  the seam bug gave 218 across three objects on the crusher before the fix.
: `forge render <build> --stage clearance` if it is near
  anything.

PROMOTE
: Already `canonical`. `bm.revolve` is a primitive with wrappers in two parts
  modules and call sites across most builds.

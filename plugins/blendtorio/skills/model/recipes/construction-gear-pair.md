---
name: construction/gear-pair
kind: construction
status: canonical
intents: gear, gears, gear pair, meshing gears, spur gear, gear train, pinion, cog, sprocket, ratchet, toothed wheel, involute
impl: forge/gear.py
last_verified: 2026-10-17 (against forge/gear.py check_pair, tests/test_gear_profile.py, tests/test_gear_mesh.py, the crusher's import-time checks)
summary: Involute profile from forge/gear.py; check_pair refuses tip interference and contact ratio <= 1, and it runs at import time.
---

# A meshing gear pair

WHAT
: Two gears that actually mesh, at a tooth form that survives being shipped at
  32 px per tile.

APPLIES WHEN
: Anything toothed that drives anything else.

DO NOT APPLY
: To a toothed part that drives nothing — a ratchet face, a decorative cog, a
  sprocket read only in silhouette. Those want the tooth *look* and none of the
  meshing arithmetic.

## PREFERRED METHOD

`forge/gear.py` is pure Python, imported by both interpreters, and it owns the
profile. `forge/bl/bm.py::spur_gear(...)` builds the mesh from it.

```python
from forge.gear import Gear, check_pair

check_pair(teeth_a, teeth_b, module, pressure_deg, addendum_a, addendum_b)
```

**Call `check_pair` at module scope in the build's `layout.py`, not inside
`build()`.** A crusher build does exactly this, so any import of the module —
a test, `--stage geometry`, a live reload — raises immediately on a bad pair.
An assert inside `build()` is silent at `--stage geometry`, which does not build
the scene.

Phasing a train: `forge/bl/parts/cooperage.py::meshing_phase(...)` and
`meshing_phase_from(...)` propagate tooth phase along a train so the pairs
interleave instead of colliding.

## WHAT IS CHECKED, AND WHAT IS NOT

Do not assume the library refuses everything wrong. It refuses these:

| Bound | Enforced by |
|---|---|
| Undercut (per gear) | `Gear.check()` — raises; `bm.spur_gear` calls it on every gear |
| Tip interference (the pair) | `check_pair` — raises |
| Contact ratio ≤ 1.0 | `check_pair` — raises; under 1.0 the mesh lets go between teeth |
| Root fillet overlap | an `assert` inside `outline()` |
| Tip land | auto-corrected by `_clamped_tip`, **not** refused |

And **not** these:

- **Backlash has no minimum.** It is a free `Gear` parameter. Spend backlash,
  not tooth width — but nothing stops you spending none.
- **The wagon-wheel aliasing bound is not in the library.** `teeth * turns /
  frames < 0.5` was checked per build, at the **peak** frame, because the mean
  cannot fail. The crusher's build test held the only check and was removed in d1b639a,
  so no test enforces the bound now. A new toothed build needs its own version
  of that test; it does not inherit one.

AVOID BY DEFAULT
: Buying contact ratio with taller teeth. The tip land caps it and the sprite
  caps the tooth — `../forge/references/model-mechanisms.md` has the arithmetic.
: Graded teeth on a meshing pair. A conjugate involute pair cannot have them at
  all.
: Non-coplanar gears that appear to mesh in the render. `--stage clearance`
  sweeps in x, y and z at once; `y + z` is draw order, not contact.

EXCEPTIONS
: A decorative toothed part (above), which needs the aliasing bound and nothing
  else.

VERIFY
: Select affected tests through [verification](../../forge/references/engine-checks.md#checks).
  `tests/test_gear_profile.py` asserts the tooth is thinner at the tip than at
  the pitch circle, the pitch-circle thickness is half the circular pitch less
  the backlash, undercut is refused, and the outline never steps back in polar
  angle over its one turn. `tests/test_gear_mesh.py` asserts a pair phased by
  `meshing_phase` and turned with equal `teeth * turns` never overlaps; an
  unphased pair, an off-ratio pair and a second mesh phased without
  `meshing_phase_from` overlap; and a surging gear closes its loop only on a
  whole number of teeth.
: `forge render <build> --stage clearance` — the 3D half:
  BVH face overlap on evaluated meshes over the full relative-engagement cycle.
  One tooth pitch is not a cycle unless the ratio is 1:1.
: A per-build aliasing test at the peak frame, written for the new build.

PROMOTE
: Already `canonical`. `forge/gear.py` is a reusable API with real enforcement.

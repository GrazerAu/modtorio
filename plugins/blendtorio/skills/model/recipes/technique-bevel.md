---
name: technique/bevel
kind: technique
status: canonical
intents: bevel, round an edge, chamfer, arris, ease an edge, soften a corner, edge treatment
impl: forge/bl/mod.py
last_verified: 2026-08-13 (against forge/bl/mod.py bevel(), 27 build call sites, and the four bmesh generators' actual kwarg names)
summary: Two bevel paths that are not interchangeable — a modifier that survives later deformation, and a bmesh op baked at generation time.
---

# Bevel

WHAT
: Rounding an arris so it catches the key light instead of vanishing into a
  hard edge.

APPLIES WHEN
: The edge treatment should follow the material and the manufacturing process —
  a cast part, a dressed stone, a planed timber. It is an **edge-ease**.

DO NOT APPLY
: As a construction method. A bevel does not make a shape; it finishes one. If
  a bevel is doing the shaping, the underlying solid is wrong.

## PREFERRED METHOD — pick the path by what happens after it

Paths 1 and 2 are for code and are not interchangeable. Path 3 is for a live
session.

**1. The modifier — `forge.bl.mod.bevel`.** Use it when the bevel must survive a
later deformation in the stack (`bend`, `cast`, `displace`), because a modifier
re-runs and baked geometry does not.

```python
mod.bevel(ob, width=0.012, segments=2, angle_deg=34.0)
```

`limit_method = "ANGLE"`, `harden_normals = False`, `miter_outer = "MITER_ARC"`.
Real call sites: a kettle's gear (`width=0.006`), a workshop shed's thatch
(`width=0.015`) and a mud-brick house's shell (`angle_deg=28.0`).

**2. The bmesh op, baked at generation time.** Use it when the rounding has to
be part of the base mesh *before* further bmesh work — which is how `brick`'s
chip-and-rough pipeline gets a rounded arris to chip.

**The keyword is not called the same thing on all four generators, and getting
it wrong is a `TypeError`:**

| Generator | Keyword |
|---|---|
| `bm.box` | `bevel=` (plus `bevel_segments=`, `bevel_profile=`) |
| `bm.brick`, `bm.voussoir`, `bm.rock` | **`round=`** |

They all reach the same `bmesh.ops.bevel` through the private `_solid`.

Choosing wrongly is not cosmetic: bake a bevel that a later `bend` then
deforms, or add a modifier where the next bmesh op needed the rounded geometry
already present, and the result is a shape neither path intended.

**3. In a live session on the visible `.blend`.** Add the Bevel modifier by
hand, or use Edge > Bevel Edges (Ctrl B, `bpy.ops.mesh.bevel` with a
`bpy.context.temp_override` naming the object) when the rounding must be real
geometry before later edits. Apply scale first, because the Bevel Width is in
object units. Afterwards run the evaluated-mesh check in
`technique-normals-and-mesh-repair.md`: closed, manifold, normals out. A
smooth-shaded bevel of 2 or more segments takes the stack in
`technique-weighted-normal-bevel.md`.

AVOID BY DEFAULT
: `bpy.ops.mesh.bevel` in a build module or generator. Operators depend on
  context, selection and mode, which `blender -b` does not reliably supply.
: A bevel wide enough to self-intersect on a thin member. **A thin member is all
  edge**, so an edge effect on one is a ratio, not an absolute — see
  `../forge/references/model-materials.md § Keep edge wear subtle on thin parts`.

EXCEPTIONS
: A material whose real manufacturing leaves a sharp arris — a cut stone
  ashlar, a sheared plate — gets none. "Round every arris" is not the rule;
  edge treatment follows the material and what survives at shipped size.

VERIFY
: `forge diag integrity <build>` — a bevel too wide for
  its member self-intersects and lands as zero-area faces or non-manifold edges.
  Then look at shipped size: a bevel under about one shipped pixel is spending
  geometry on something nobody will see.
: In a live session, the evaluated-mesh check in
  `technique-normals-and-mesh-repair.md` sees the same defects before a build
  exists.

PROMOTE
: Already `canonical`. Both paths are reusable APIs with many call sites.

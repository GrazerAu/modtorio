---
name: technique/normals-and-mesh-repair
kind: technique
status: canonical
intents: normals, inverted normals, bad normals, flip normals, recalculate normals, shade smooth, auto smooth, mesh repair, non-manifold, loose vertices, black faces
impl: forge/bl/bm.py
last_verified: 2026-08-13 (against bm.shade_auto, bmesh.ops.recalc_face_normals call sites, scripts/integrity.py)
summary: Recalculate, never flip. In code, bm.shade_auto. In a live session, the normals operators and an evaluated-mesh check. integrity.py is the only gate that sees a generator bug.
---

# Normals and mesh repair

WHAT
: Getting face winding and smooth/sharp shading right, and finding the mesh
  defects that make a render subtly wrong.

APPLIES WHEN
: A surface renders black, reads inside-out, shades faceted where it should be
  smooth, or a generator has been touched.

DO NOT APPLY
: To a part that looks wrong for a *lighting* reason. A metal facing away from
  the key is dark at any albedo, and no amount of normal work changes that.

## PREFERRED METHOD

**Recalculate; never flip.** Every generator in `forge/bl/bm.py` ends with

```python
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
```

`prism`, `loft_rings`, `loft_shells`, `log_row`, `revolve`, `arc_band`,
`spur_gear`, `rock`, `_solid`, `loft` — all of them. `flip_normals` is used
nowhere in the repo. Flipping fixes the symptom on the faces you selected;
recalculating fixes the winding.

**In a build module, shade with `bm.shade_auto`, not the auto-smooth operator.**

```python
bm.shade_auto(ob, angle_deg=32.0)
```

It marks every polygon smooth, then walks each edge with exactly two linked
faces, measures `calc_face_angle`, and sets `e.smooth` below the threshold.
Boundary and non-two-face edges are always sharp. This is a hand-rolled bmesh
equivalent of the operator, and it exists because operators depend on context,
selection and mode, which `blender -b` does not reliably have.

`normals_split_custom_set` appears nowhere in the repo. `Mesh.use_auto_smooth`
does not exist in Blender 5.2.2. Custom normals come from the modifiers in
`technique-weighted-normal-bevel.md`.

**In a live session on the visible `.blend`, the operators are allowed**, run
with a `bpy.context.temp_override` naming the object:

- Edit Mode, Mesh > Normals > Recalculate Outside
  (`bpy.ops.mesh.normals_make_consistent(inside=False)`). On a cube with every
  face reversed it turned the signed volume from -8.0 to 8.0.
- Object > Shade Auto Smooth (`bpy.ops.object.shade_auto_smooth`) adds a
  Smooth by Angle Geometry Nodes modifier. Shade Smooth by Angle
  (`bpy.ops.object.shade_smooth_by_angle`) writes the `sharp_edge` attribute
  and adds no modifier.

Then run the live check under VERIFY.

AVOID BY DEFAULT
: In a build module or generator, `bpy.ops.mesh.normals_make_consistent` and
  every other operator route.
: Fixing a black face by flipping it. Find out why its winding is wrong.

EXCEPTIONS
: A deliberately one-sided surface — but this repo has none, and a plane that
  needs two sides wants thickness instead.

## VERIFY — and know exactly what the gate does and does not see

```powershell
forge diag integrity <build>
```

`mesh_integrity()` runs per **evaluated** mesh object, so it sees the modifier
stack's output rather than the base mesh. Its four checks and their real
thresholds:

| Defect | Test |
|---|---|
| zero-area face | `f.calc_area() < 1e-12` |
| duplicate-vertex face | a face referencing the same vertex twice |
| non-manifold edge | `not e.is_manifold and not e.is_boundary` — an open boundary is **not** a defect |
| loose vertex | `not v.link_edges` |

It prints per-object totals and returns their sum. **It exits 0 whatever it
finds** — the number is the verdict, and reading it is the work.

This is the only gate that sees a generator bug. It is what caught
`spur_gear(bore=...)` silently capping the hole it was asked to make, and
`revolve` leaving a coincident seam down every closed profile — 128 non-manifold
edges on `bm.tube`, 90 on the crusher's barrel drum. **Run it after touching
anything in `bm.py`.**

### Live check

In a live session, before any build exists, paste this for the active object.
It reads the evaluated mesh, so a Bevel, Boolean, Mirror or Weld result is
what it measures. Curve objects work too.

```python
import bpy, bmesh
ob = bpy.context.active_object
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())   # modifiers included
bm = bmesh.new()
bm.from_mesh(ev.to_mesh())
ev.to_mesh_clear()
print({"open_edges": sum(e.is_boundary for e in bm.edges),
       "non_manifold": sum(not e.is_manifold and not e.is_boundary for e in bm.edges),
       "zero_area": sum(f.calc_area() < 1e-12 for f in bm.faces),
       "volume": round(bm.calc_volume(signed=True), 6),   # negative: normals point in
       "scale": tuple(round(s, 4) for s in ob.scale)})
bm.free()
```

A closed solid reads `open_edges` 0, `non_manifold` 0, `zero_area` 0, a
positive `volume` and `scale` (1, 1, 1). `volume` means nothing on an open
surface.

PROMOTE
: Already `canonical`. `bm.shade_auto` has dozens of call sites.

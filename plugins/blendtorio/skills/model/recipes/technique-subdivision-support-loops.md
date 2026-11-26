---
name: technique/subdivision-support-loops
kind: technique
status: candidate
intents: subdivision support loops, subdivision surface, subsurf, catmull clark, holding edges, support edges, control loops, edge loops for subdivision, subdivided part shrinks, rounded cast housing, soft curved form, edge crease
impl: forge/bl/mod.py
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless, mod.subsurf read)
summary: A Subdivision Surface modifier over a quad cage whose hard edges carry two-segment, profile 1.0 bevels as support loops.
---

# Subdivision with support loops

WHAT
: A Subdivision Surface modifier over a quad cage, with support loops beside each edge that must
  stay tight.

APPLIES WHEN
: The form is curved or soft: a cast housing, a swelling tank, a moulded cowl, a worn stone.

DO NOT APPLY
: A planar box with rounded edges. technique/weighted-normal-bevel does it with fewer faces.
: A turned part. That is construction/pipe-tube.
: A cage with triangles or ngons on a curved face. Fix the cage first. They pinch.

## PREFERRED METHOD

1. Apply scale (Object > Apply > Scale) on an all-quad cage.
2. In Edit Mode select the edges that must stay tight.
3. Edge > Bevel Edges (Ctrl B): Segments 2, Profile 1.0. This adds one loop on each side and
   keeps the corner. Loop Cut and Slide (Ctrl R) adds one loop at a time but needs the 3D
   viewport, so it is not scriptable headless.
4. Add a Subdivision Surface modifier: Levels 2, Render Levels 2.
5. Run the check in technique/normals-and-mesh-repair on the evaluated mesh.

```python
import bpy, bmesh, math
ob = bpy.context.active_object
with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                               selected_editable_objects=[ob]):
    bpy.ops.object.mode_set(mode="EDIT")
    bm = bmesh.from_edit_mesh(ob.data)
    for e in bm.edges:                # select only the hard edges
        e.select = e.is_manifold and e.calc_face_angle() > math.radians(60)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(ob.data)
    bpy.ops.mesh.bevel(offset=0.02, segments=2, profile=1.0, affect="EDGES")
    bpy.ops.object.mode_set(mode="OBJECT")
sub = ob.modifiers.new("Subdivision", "SUBSURF")
sub.levels = sub.render_levels = 2
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
print({"faces": len(ev.data.polygons), "half_width": round(max(v.co.x for v in ev.data.vertices), 4)})
```

On a 2-tile cube, Subdivision alone shrank the half width from 1.0 to 0.8395. With these support
loops it stayed 1.0, and the evaluated mesh was closed with no non-manifold edges.

In a build module, `forge.bl.mod.subsurf` adds the modifier. No helper adds support loops.

AGAINST THE NEAREST ALTERNATIVE
: Edge > Edge Crease (Shift E, `bpy.ops.transform.edge_crease`, stored in the `crease_edge`
  attribute) adds no faces and keeps the cage easy to edit. A crease of 1.0 gives a knife edge
  with no rounded rim. Use support loops when the edge needs a radius, a crease when it must be
  sharp.

GAME SIZE
: The support loop offset sets the edge radius. 0.02 tile is under one pixel at 32 px per tile.
  On a cage with 1/4-tile faces, Render Levels 2 already makes faces near 1/16 tile, about 2 px.
  Level 3 quadruples the faces and divides pixels. This is arithmetic, not a render comparison.

AVOID BY DEFAULT
: Raising Levels to hide a pinch. The pinch comes from cage topology.
: Support loops on every edge. Loops only where the form needs a tight radius.

EXCEPTIONS
: A cage that reads correctly with Subdivision alone, such as a sack or a cushion.

VERIFY
: The normals-and-mesh-repair check: `open_edges` and `non_manifold` 0, `volume` positive.
: The evaluated bounding box matches the cage where the edges should hold.
: Close-up: no pinch or ripple near poles. Game size: the silhouette holds its corners.

PROMOTE
: When a reviewed asset ships a subdivided part built this way, propose `canonical` with it as
  the exemplar.

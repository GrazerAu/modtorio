---
name: technique/curve-pipes-and-cables
kind: technique
status: candidate
intents: curve pipe cable hose, bent pipe, pipe run with bends, hose, flexible hose, cable, power cable, wire, conduit, tubing, bezier curve with bevel depth, curve bevel, route a pipe, cable run between machines
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless)
summary: A Bezier curve object with a round Bevel Depth, Fill Caps and a Weld modifier, converted to mesh when the route is final.
---

# Curve pipes, hoses and cables

WHAT
: A Bezier curve object whose round bevel gives it a circular section along a bent route.

APPLIES WHEN
: A round member follows a bent route that you place by eye in the live session: a hose, a
  cable, a bent pipe run, a conduit.

DO NOT APPLY
: A straight turned part, flange or pipe stub. That is construction/pipe-tube.
: A route built in a build module. construction/tapered-sweep (`bm.loft`) does it in code.
: A rope or cable that hangs under its weight. technique/cloth-and-rope-simulation gives the sag.

## PREFERRED METHOD

1. Add > Curve > Bezier. In Edit Mode place the points along the route, handles Auto.
2. Object Data > Geometry > Bevel: Round, Depth = section radius, Resolution 1 or 2, Fill Caps
   on.
3. Shape: Resolution Preview U and Render U 6 to 12, Twist Method Minimum.
4. Taper by point radius (Alt S in Edit Mode, the point's `radius`) or a Taper Object.
5. Add a Weld modifier, Merge Distance 0.0001. Fill Caps arrive as separate rings: the 8-sided
   hose below had 32 open edges until welded, and none after.
6. When the route is final, Object > Convert > Mesh. The clearance sweep
   (`forge/bl/clearance.py`) reads mesh objects only, so a live curve is not tested.

```python
import bpy, bmesh
cu = bpy.data.curves.new("Hose", "CURVE")
cu.dimensions = "3D"
cu.bevel_mode = "ROUND"
cu.bevel_depth = 0.03                 # radius in tiles
cu.bevel_resolution = 2               # 8 sides round the section
cu.resolution_u = 8
cu.use_fill_caps = True
cu.twist_mode = "MINIMUM"
sp = cu.splines.new("BEZIER")
sp.bezier_points.add(2)
for p, co in zip(sp.bezier_points, [(-0.8, 0, 0.2), (0, 0.3, 0.05), (0.8, 0, 0.4)]):
    p.co = co
    p.handle_left_type = p.handle_right_type = "AUTO"
ob = bpy.data.objects.new("Hose", cu)
bpy.context.collection.objects.link(ob)
ob.modifiers.new("Weld", "WELD").merge_threshold = 1e-4   # the caps arrive unwelded
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
bm = bmesh.new()
bm.from_mesh(ev.to_mesh())            # from_object takes meshes only
ev.to_mesh_clear()
print({"open_edges": sum(e.is_boundary for e in bm.edges),
       "non_manifold": sum(not e.is_manifold for e in bm.edges)})
```

AGAINST THE NEAREST ALTERNATIVE
: `bm.loft` in construction/tapered-sweep is reproducible from source and closed by
  construction. The curve is faster to route by eye and stays editable until converted. A
  Geometry Nodes Curve to Mesh node with a Curve Circle profile is the third route, when the
  section must change by attribute.

GAME SIZE
: A radius of 0.03 tile is a 2 px wide hose at 32 px per tile. On a section that narrow, 8 sides
  are enough, and segments shorter than 1/32 tile along the route are under a pixel. A cable
  under 1/32 tile across is under one pixel and may break up when downscaled. That last point
  was not rendered.

AVOID BY DEFAULT
: Twist Method Z-Up on a route that climbs steeply. The section can flip.
: Bevel Depth so large that the inside of a tight bend folds over itself.

EXCEPTIONS
: A route that must animate, such as a swinging hose, stays a curve so it can follow hooks.

VERIFY
: The snippet prints `open_edges` 0 and `non_manifold` 0.
: Close-up: no folded inner bend and no flipped section. Game size: the run reads as one
  continuous line, end fittings seated.

PROMOTE
: When a reviewed asset ships a converted curve route, propose `canonical` with it as the
  exemplar.

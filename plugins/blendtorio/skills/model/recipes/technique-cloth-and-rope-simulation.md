---
name: technique/cloth-and-rope-simulation
kind: technique
status: candidate
intents: rope cloth sag, rope sag, hanging rope, sagging cable, slack line, washing line, cloth simulation, cloth sim, drape, draped tarp, awning, canvas cover, sack, banner, pinned cloth, fabric folds
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, both snippets run headless)
summary: A hanging rope is a curve on a computed sag, no simulation. Draped fabric is a pinned Cloth modifier stepped to rest and applied.
---

# Cloth and rope sag

WHAT
: A rope that hangs between two points, as a curve on a computed sag, and fabric that drapes,
  as a Cloth simulation applied at its settled frame.

APPLIES WHEN
: A rope, slack cable or line hangs between two points. A tarp, awning, sack or banner hangs
  from or lies over parts.

DO NOT APPLY
: A taut or routed cable or hose. That is technique/curve-pipes-and-cables.
: Fabric that moves over the loop. A flap, strap or rope end that swings with a moving part is
  a bone chain: [technique-spring-chain.md](technique-spring-chain.md). A rippling flag needs its
  seam closed, and no recipe covers cloth loops yet. technique/baked-simulation closes a liquid
  loop.

## PREFERRED METHOD

Rope:

1. Run the rope snippet with the two ends and the drop at the midpoint. A parabola is within
   0.0003 tile of a catenary at a sag of 1/12 of the span, and within 0.017 tile at 1/3.
2. Bevel Depth is the rope radius. The Weld modifier closes the Fill Caps.

```python
import bpy
a, b, sag, n = (-0.9, 0.0, 0.8), (0.9, 0.0, 0.8), 0.15, 16   # ends, midpoint drop and segments, in tiles
cu = bpy.data.curves.new("Rope", "CURVE")
cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", 0.012, 1, True
sp = cu.splines.new("POLY")
sp.points.add(n)                              # n + 1 points
for i, p in enumerate(sp.points):
    t = i / n                                 # a parabola: within 0.0003 tile of a catenary at this sag
    p.co = (*(a[k] + (b[k] - a[k]) * t for k in range(2)), a[2] + (b[2] - a[2]) * t - 4 * sag * t * (1 - t), 1.0)
ob = bpy.data.objects.new("Rope", cu)
bpy.context.collection.objects.link(ob)
ob.modifiers.new("Weld", "WELD").merge_threshold = 1e-4
print({"lowest_z": round(min(p.co.z for p in sp.points), 4)})
```

Cloth:

3. Start from a subdivided plane with scale applied. Put the held vertices in a vertex group.
4. Physics > Cloth: Shape > Pin Group set to that group, Quality Steps 5 to 10. Add a Collision
   modifier (Physics > Collision) to each part the fabric rests on.
5. Step the frames until it settles, then Apply the Cloth modifier at that frame. A live Cloth
   modifier shows the unsettled shape on every frame before the settled one.

```python
import bpy
ob, sc = bpy.context.active_object, bpy.context.scene   # a subdivided plane, scale applied
ys = [v.co.y for v in ob.data.vertices]
pin = ob.vertex_groups.get("pin") or ob.vertex_groups.new(name="pin")
pin.add([v.index for v in ob.data.vertices if v.co.y in (min(ys), max(ys))], 1.0, "REPLACE")
cl = ob.modifiers.new("Cloth", "CLOTH")
cl.settings.vertex_group_mass = "pin"      # pinned edges hold, the rest falls
cl.settings.quality = 8
cl.point_cache.frame_start, cl.point_cache.frame_end = 1, 80
frame = sc.frame_current
for f in range(1, 81):                     # step the solver; the cache fills as it goes
    sc.frame_set(f)
with bpy.context.temp_override(object=ob, active_object=ob):
    bpy.ops.object.modifier_apply(modifier=cl.name)   # freeze the settled shape
sc.frame_set(frame)
zs = [v.co.z for v in ob.data.vertices]
print({"sag": round(max(zs) - min(zs), 4), "modifiers": [m.type for m in ob.modifiers]})
```

A 2-tile plane pinned on two edges settled to a 0.10 tile sag, and the applied mesh kept no
Cloth modifier.

AGAINST THE NEAREST ALTERNATIVE
: A rope can also be simulated as a thin cloth strip or hand-shaped. The computed curve is exact
  and repeatable. Cloth is worth its cost only where folds matter. A tarp on a flat crate
  top can be a modelled sheet with two soft edges.

GAME SIZE
: The 0.012 tile rope radius is a 0.8 px line at 32 px per tile and 1.5 px at 64. Folds
  narrower than 1/16 tile vanish into the face tone, so a plane of 16 to 32 segments per tile
  is enough. This is arithmetic, not a render comparison.

AVOID BY DEFAULT
: Simulating a rope that only hangs.
: Shipping a live Cloth modifier.

EXCEPTIONS
: A rope that wraps round parts, such as a lashing, is hand-routed as a curve.

VERIFY
: Rope: the normals-and-mesh-repair check shows `open_edges` 0 after the Weld.
: Cloth: `modifiers` holds no CLOTH. Close-up: no fabric passing through the parts it rests on.
  Game size: the sag reads in the silhouette.

PROMOTE
: When a reviewed asset ships a rope or drape made this way, propose `canonical` with it as the
  exemplar.

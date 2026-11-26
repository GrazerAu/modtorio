---
name: technique/geometry-nodes-scatter
kind: technique
status: candidate
intents: scatter instances rubble, scatter, geometry nodes scatter, distribute points on faces, instance on points, rubble, debris, loose stones, pebbles, gravel, spoil heap, litter on the ground, clutter, random pieces on a surface
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless)
summary: A Geometry Nodes modifier that scatters a few source pieces over a surface with a fixed seed, realized so the checks can see them.
---

# Geometry Nodes scatter

WHAT
: A Geometry Nodes modifier on a surface that places copies of a few source pieces at random
  points, with a fixed seed.

APPLIES WHEN
: Many small loose pieces lie at random on a surface: rubble at a wall foot, gravel on a pad,
  spoil on a heap, scrap in a bin.

DO NOT APPLY
: An ordered repeat such as bolts, planks or courses. That is technique/repeat-and-instance.
: Fewer than about ten pieces whose places matter. Place linked duplicates (Alt D) by hand.

## PREFERRED METHOD

1. Model 3 to 6 source pieces with scale applied and the origin at the base. Put them in their
   own collection and exclude it from the view layer. Collection Info still reads it.
2. On the surface add a Geometry Nodes modifier with a new node group.
3. Group Input > Distribute Points on Faces (Distribution Method Poisson Disk, Distance Min,
   Density Max, a fixed Seed) > Instance on Points > Realize Instances > Join Geometry with the
   Group Input > Group Output.
4. Feed Instance on Points from Collection Info with Separate Children and Reset Children on,
   and turn Pick Instance on. Feed Rotation from a Random Value set to Vector.
5. To keep pieces off part of the surface, feed Selection from a Named Attribute or vertex
   group.

```python
import bpy
ground = bpy.context.active_object           # the surface to scatter on
pieces = bpy.data.collections["Rubble"]      # source pieces, collection excluded from the view layer
ng = bpy.data.node_groups.new("Scatter", "GeometryNodeTree")
ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
n, link = ng.nodes.new, ng.links.new
gi, go, join = n("NodeGroupInput"), n("NodeGroupOutput"), n("GeometryNodeJoinGeometry")
dist = n("GeometryNodeDistributePointsOnFaces")
dist.distribute_method = "POISSON"
dist.inputs["Distance Min"].default_value = 0.12   # tiles between piece centres
dist.inputs["Density Max"].default_value = 60
dist.inputs["Seed"].default_value = 7               # fixed, so every render scatters the same
info = n("GeometryNodeCollectionInfo")
info.inputs["Collection"].default_value = pieces
info.inputs["Separate Children"].default_value = True
info.inputs["Reset Children"].default_value = True
inst = n("GeometryNodeInstanceOnPoints")
inst.inputs["Pick Instance"].default_value = True
yaw = n("FunctionNodeRandomValue")
yaw.data_type = "FLOAT_VECTOR"
yaw.inputs[1].default_value = (0.0, 0.0, 6.2832)    # Max; Min stays 0
real = n("GeometryNodeRealizeInstances")           # real mesh, so the checks can see it
link(gi.outputs[0], dist.inputs["Mesh"])
link(dist.outputs["Points"], inst.inputs["Points"])
link(info.outputs["Instances"], inst.inputs["Instance"])
link(yaw.outputs["Value"], inst.inputs["Rotation"])
link(inst.outputs["Instances"], real.inputs["Geometry"])
link(gi.outputs[0], join.inputs[0])
link(real.outputs[0], join.inputs[0])
link(join.outputs[0], go.inputs[0])
ground.modifiers.new("Scatter", "NODES").node_group = ng
ev = ground.evaluated_get(bpy.context.evaluated_depsgraph_get())
print({"base_faces": len(ground.data.polygons), "evaluated_faces": len(ev.data.polygons)})
```

Realize Instances is not optional here. Without it, the 104 scattered pieces rendered as
instances but the evaluated mesh held only the 16 ground faces. The construction and clearance
checks read that evaluated mesh, so unrealized pieces escape them.

AGAINST THE NEAREST ALTERNATIVE
: Hand-placed linked duplicates let each piece tell where it fell from, and look better when
  the pile has a cause and few pieces. The scatter wins past about ten pieces, and when the
  surface changes size.

GAME SIZE
: A piece under 1/16 tile across is 2 px at 32 px per tile and reads as speckle, not stone.
  Prefer fewer, larger pieces. Not rendered here.

AVOID BY DEFAULT
: A Seed left to change, or a Random distribution where pieces must not overlap.
: The legacy particle system for instancing.

EXCEPTIONS
: Pieces that move with a part need the part's loop rules. Read technique/repeat-and-instance.

VERIFY
: `evaluated_faces` far above `base_faces`. The normals-and-mesh-repair check shows
  `non_manifold` 0. Open edges from an open ground surface are expected.
: Editing the surface's faces can reshuffle the points, so check again after a surface edit.
: Close-up: no piece floating or sunk out of sight. Game size: the pile reads as loose pieces.

PROMOTE
: When a reviewed asset ships a scatter built this way, propose `canonical` with it as the
  exemplar.

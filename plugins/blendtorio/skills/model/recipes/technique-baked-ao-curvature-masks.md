---
name: technique/baked-ao-curvature-masks
kind: technique
status: candidate
intents: ambient occlusion mask bake, bake ambient occlusion, ao bake, bake ao to vertex colors, occlusion mask, cavity mask, curvature mask, edge mask, convex edges mask, pointiness, dirt mask in crevices, mask for wear, bake a mask
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless)
summary: Bake Cycles AO once into a color attribute, or store Edge Angle as an attribute, and read either as a mask with an Attribute node.
---

# Baked AO and curvature masks

WHAT
: An occlusion or curvature value stored once on a static part, then read by its material as a
  mask for grime, wear or tone.

APPLIES WHEN
: A static part needs a mask that the library materials do not already supply, or a mask that
  must not change between frames and renders.

DO NOT APPLY
: A part that moves over the loop. The engine's `forge.bl.finish.bake_world_reads` bakes what
  a moving part reads at rest. technique/machine-grime owns it.
: Cavity grime that a library material already places. finish/grime-and-dust owns it.

## PREFERRED METHOD

1. Choose the target. A color attribute needs no UVs, but the mask can change only from vertex
   to vertex. An image needs UVs (technique/uv-unwrap-texel-density) and an Image Texture node
   selected in each material.
2. Add a color attribute (Object Data > Color Attributes, Domain Vertex, Data Type Color) and
   make it active.
3. Set the reach at Render Properties > Light Paths > Fast GI Approximation > AO Distance
   (`world.light_settings.distance`). The test bake read it: on a cube resting on a floor, the
   ring just above the floor read 1.0 at 0.05 tile and 0.592 at 1.0 tile.
4. Show the neighbours that should occlude, such as the floor. Render Properties > Bake: Bake
   Type Ambient Occlusion, Target Active Color Attribute, with Cycles as the engine.
5. In the material, an Attribute node named `ao` feeds the mask. Never give a named attribute a
   Cycles standard attribute name, such as `heat`, `density` or `color`
   ([`CYCLES_STANDARD_ATTRIBUTES`](../../../forge/finish.py)): Cycles answers the read with its
   own attribute, not the mesh's, and the `reserved-attributes` gate reports it.
6. For curvature, a Geometry Nodes Edge Angle (Signed Angle) into a Store Named Attribute on
   the Point domain stores convex edges as positive and concave as negative, with no bake.
   Cycles also offers Geometry > Pointiness at render time.

```python
import bpy
ob, sc = bpy.context.active_object, bpy.context.scene
attrs = ob.data.color_attributes
ao = attrs.get("ao") or attrs.new("ao", "FLOAT_COLOR", "POINT")
attrs.active_color = ao
light = sc.world.light_settings
kept = sc.render.engine, sc.cycles.samples, light.distance
sc.render.engine, sc.cycles.samples = "CYCLES", 64
light.distance = 0.25                         # AO reach in tiles
with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                               selected_editable_objects=[ob]):
    bpy.ops.object.bake(type="AO", target="VERTEX_COLORS")
sc.render.engine, sc.cycles.samples, light.distance = kept
vals = [d.color[0] for d in ao.data]
print({"ao_min": round(min(vals), 3), "ao_mean": round(sum(vals) / len(vals), 3), "ao_max": round(max(vals), 3)})
```

On a subdivided cube resting on a floor the bottom vertices averaged 0.115 and the top 1.0.

AGAINST THE NEAREST ALTERNATIVE
: The Ambient Occlusion shader node computes occlusion at render time. It follows whatever
  stands near the part in each frame and needs no bake, but it costs samples on every frame of
  every sheet. Use the live node when neighbours change between frames.

GAME SIZE
: An AO Distance under 1/16 tile makes a band under 2 px at 32 px per tile. A color attribute
  on a mesh with vertices 1/16 tile apart already resolves a mask to about 2 px. Denser
  vertices only for the mask are wasted. This is arithmetic, not a render comparison.

AVOID BY DEFAULT
: A bake with the floor or neighbours hidden. Nothing then occludes the base.
: A bake left stale after the form changed. Bake again after each form edit.

EXCEPTIONS
: A mask a reviewer wants painted by hand can start from the bake and be edited in Vertex Paint.

VERIFY
: The snippet's `ao_min` below `ao_max`, and the low faces darker than the top.
: Close-up: the mask sits in the crevices and not on open faces. Game size: grime or wear
  follows the mask where the sprite shows it.

PROMOTE
: When a reviewed asset ships a material reading a baked mask, propose `canonical` with it as
  the exemplar.

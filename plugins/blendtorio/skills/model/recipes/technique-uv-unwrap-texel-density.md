---
name: technique/uv-unwrap-texel-density
kind: technique
status: candidate
intents: UV unwrap texel density, uv unwrap, unwrap, uv map, uvs, mark seams, smart uv project, pack islands, average islands scale, texel density, texture resolution, stretched texture, blurry texture on one part, uneven texture scale
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless)
summary: Apply scale, unwrap, Average Islands Scale and Pack Islands, then measure pixels per tile so every part sharing a texture has the same density.
---

# UV unwrap and texel density

WHAT
: Giving a mesh UVs whose texture pixels per tile are even across faces and across parts.

APPLIES WHEN
: A part takes an image texture, a trim sheet or a bake to an image.

DO NOT APPLY
: A part with only library materials. They read object coordinates and need no UVs.
: An AO or curvature mask that can live in a color attribute. technique/baked-ao-curvature-masks
  bakes to one without UVs.

## PREFERRED METHOD

1. Apply scale (Object > Apply > Scale). Unwrapping works in object space, so unapplied scale
   skews density: on a cube scaled (1, 0.5, 0.25), the snippet measured 238 to 477 px per tile,
   and 336 on every face once scale was applied.
2. For a hard part, UV > Smart UV Project with Angle Limit 66 and Island Margin 0.01. For a curved
   part, Edge > Mark Seam on edges the camera does not see, then UV > Unwrap Angle Based.
3. In the UV editor, Average Islands Scale, then Pack Islands with a margin and Rotate on.
4. Measure with the snippet. Density is texture pixels times the square root of UV area over
   world area.
5. Parts that share a texture get the same density. Scale their islands together to match.

```python
import bpy, math
from mathutils.geometry import area_tri
ob, TEX = bpy.context.active_object, 1024    # texture edge in pixels
with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                               selected_editable_objects=[ob]):
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.01, scale_to_bounds=False)
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(margin=0.01, rotate=True, shape_method="CONCAVE")
    bpy.ops.object.mode_set(mode="OBJECT")
me, mw = ob.data, ob.matrix_world
uv = me.uv_layers.active.data
dens = []
for p in me.polygons:
    w = [mw @ me.vertices[i].co for i in p.vertices]
    t = [uv[i].uv.to_3d() for i in p.loop_indices]
    wa = sum(area_tri(w[0], w[j], w[j + 1]) for j in range(1, len(w) - 1))
    ua = sum(area_tri(t[0], t[j], t[j + 1]) for j in range(1, len(t) - 1))
    if wa > 1e-9:
        dens.append(TEX * math.sqrt(ua / wa))
dens.sort()
print({"px_per_tile_min": round(dens[0]), "median": round(dens[len(dens) // 2]), "max": round(dens[-1])})
```

In a build module, `bm.uv_member` and `bm.loft_shells(uv_scale=...)` set UVs and
`forge.bl.mat.pbr_uv` reads them.

AGAINST THE NEAREST ALTERNATIVE
: Box projection on object coordinates (`forge.bl.mat.pbr`) needs no UVs and no seams. It
  cannot turn grain to follow a member. Prefer it for ground, rough stone and anything without
  a direction.

GAME SIZE
: The sprite has 32 px per tile, 64 at high resolution. 256 px per tile puts 16 texels in each
  high-resolution pixel. Density above that shows only in close-ups. Seams on faces the camera
  never sees cost nothing. This is arithmetic, not a render comparison.

AVOID BY DEFAULT
: Unwrapping before applying scale.
: Pack Islands with Scale on after density was matched across parts. It rescales every island
  to fill the square, so the part's density changes.
: Seams across a face the 45-degree camera looks straight at.

EXCEPTIONS
: An island that the camera sees large, such as a top deck, can take double density.

VERIFY
: The snippet's min and max within about 10 percent of the median.
: Close-up: no stretched or smeared texture. Game size: no part reads blurrier than its
  neighbours.

PROMOTE
: When a reviewed asset ships UV-mapped image textures at a measured density, propose
  `canonical` with it as the exemplar.

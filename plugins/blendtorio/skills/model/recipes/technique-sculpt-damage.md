---
name: technique/sculpt-damage
kind: technique
status: candidate
intents: sculpt damage multires, sculpt, sculpting, multiresolution, multires modifier, dent, dented panel, chipped corner, crushed lip, impact damage, battered edge, broken stone, hand placed damage, displace or sculpt
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless, brush strokes need the viewport and are unverified headless)
summary: Multiresolution plus Sculpt Mode for damage with a place and a cause. A Displace field for even wear with none.
---

# Sculpted damage

WHAT
: Damage sculpted on a Multiresolution modifier: a dent where something struck, a chipped
  corner, a crushed lip.

APPLIES WHEN
: The damage has a place and a cause that the viewer should read.

DO NOT APPLY
: Even wear with no cause: a pitted casting, a slumped mud wall, general lumpiness. A Displace
  field does that. In a build module use `forge.bl.mod.displace` or `forge.bl.mod.worn`, a
  DISPLACE modifier with a fixed noise texture in Local coordinates. In a live session add the
  same modifier by hand.
: Damage that changes the part's outline by more than a few pixels. Model that in the cage.

## PREFERRED METHOD

1. Start from an even quad mesh with scale applied.
2. Add a Multiresolution modifier. Subdivide with Linear (`multires_subdivide`, mode `LINEAR`)
   to keep hard corners, or Catmull-Clark for a soft form. 2 or 3 levels.
3. Enter Sculpt Mode and pick an Essentials brush: Draw Sharp or Crease Sharp for cracks and
   creases, Scrape/Fill and Flatten/Contrast for knocked-off corners, Clay Strips to build up,
   Grab for a bent lip, Draw with Ctrl held for a dent.
4. Sculpt at the top level. Set Render Levels to the lowest level that still holds the damage.
5. Multires Apply Base (`multires_base_apply`) when the coarse shape should follow the sculpt.

```python
import bpy
ob = bpy.context.active_object               # an even quad mesh, scale applied
mr = ob.modifiers.new("Multires", "MULTIRES")
with bpy.context.temp_override(object=ob, active_object=ob):
    for _ in range(2):                         # LINEAR keeps hard corners; CATMULL_CLARK rounds them
        bpy.ops.object.multires_subdivide(modifier=mr.name, mode="LINEAR")
    bpy.ops.object.mode_set(mode="SCULPT")
bpy.ops.brush.asset_activate(asset_library_type="ESSENTIALS",
    relative_asset_identifier="brushes/essentials_brushes-mesh_sculpt.blend/Brush/Draw Sharp")
print({"levels": mr.total_levels, "mode": ob.mode,
       "brush": bpy.context.tool_settings.sculpt.brush.name})
```

Headless, the snippet subdivides, enters Sculpt Mode and activates the brush. A stroke
(`sculpt.brush_stroke`) fails its poll without a 3D viewport, so the strokes themselves are
unverified headless. Sculpt in the visible session.

AGAINST THE NEAREST ALTERNATIVE
: A Displace field costs one modifier, needs no extra levels and re-runs after any cage edit.
  It cannot place a dent where a cart struck. Choose the field when every square of the surface
  should look equally used.

GAME SIZE
: A dent narrower than 1/16 tile is 2 px at 32 px per tile and averages into the face tone. Its
  depth shows only through shading. Detail finer than one high-resolution pixel, 1/64 tile, is
  sculpted for close-ups only. This is arithmetic, not a render comparison.

AVOID BY DEFAULT
: Many small dents sculpted one by one where a field would do.
: Sculpting on a mesh with stretched faces. Detail smears along them.
: Applying the Multiresolution modifier before the form is approved.

EXCEPTIONS
: Stone with chipped arrises can mix both: the field for the face, sculpt for one or two chips.

VERIFY
: The normals-and-mesh-repair check on the evaluated mesh at Render Levels.
: Close-up: the damage follows a cause and the corners hold. Game size: the dent or chip
  changes the outline or the tone at the place intended.

PROMOTE
: When a reviewed asset ships sculpted damage, propose `canonical` with it as the exemplar.

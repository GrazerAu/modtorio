---
name: technique/trim-sheets-and-decals
kind: technique
status: candidate
intents: decal trim sheet, trim sheet, trim texture, decal, decals, stencil, stencilled lettering, hazard stripes, warning label, painted mark, rivet strip texture, weld bead strip, panel trim, image plane on a surface
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless, Mesh Plane import and Shrinkwrap also run headless)
summary: One image of full-width strips that many faces map into by UV, and image planes for single marks.
---

# Trim sheets and decals

WHAT
: A trim sheet is one image of full-width strips that many faces map into. A decal is a small
  image plane that puts one mark on a surface.

APPLIES WHEN
: The same strip detail repeats on many parts with image textures, or one painted mark must
  sit at one place: a stencil, a hazard stripe, a maker's plate.

DO NOT APPLY
: A surface the library materials cover. They read object coordinates and need no UVs.
  finish/library-material owns them.
: Detail that changes the outline or casts a shadow at game size, such as rivets and flanges.
  Model it. construction/riveted-sheet-metal covers rivets.

## PREFERRED METHOD

1. Lay the trim image out in rows of full width with heights in fixed fractions, such as 1/8.
   Keep it with the content textures. Image texture sets are content.
2. Unwrap the faces of one strip (UV > Unwrap Angle Based, or Follow Active Quads) at the
   texel density in technique/uv-unwrap-texel-density.
3. With those faces selected in Edit Mode, fit them into the row's V range with the snippet.
   It scales U and V together, so density holds and the strip repeats along U.
4. In the material, an Image Texture with Extension Repeat reads a UV Map node.
5. For a decal, Add > Image > Mesh Plane (`image.import_as_mesh_planes`), which builds the plane
   with an Image Texture into a Principled BSDF. Cycles cuts it out by the Alpha input. Place it
   just off the surface. On a curved surface add a Shrinkwrap modifier, Wrap Method Nearest
   Surface Point, Snap Mode Above Surface, and measure the gap: Offset 0.002 gave 0.0013 tile in
   the test.

```python
import bpy, bmesh
ob = bpy.context.active_object               # Edit Mode, the faces for one trim row selected
ROW = (0.50, 0.625)                          # the row's V range on the trim sheet
bm = bmesh.from_edit_mesh(ob.data)
uv = bm.loops.layers.uv.verify()
loops = [l for f in bm.faces if f.select for l in f.loops]
us, vs = [l[uv].uv.x for l in loops], [l[uv].uv.y for l in loops]
u0, v0 = min(us), min(vs)
k = (ROW[1] - ROW[0]) / max(max(vs) - v0, 1e-9)   # one scale for U and V keeps texel density
for l in loops:
    l[uv].uv = ((l[uv].uv.x - u0) * k, ROW[0] + (l[uv].uv.y - v0) * k)
bmesh.update_edit_mesh(ob.data)
print({"faces": len({l.face for l in loops}), "v": (min(l[uv].uv.y for l in loops), max(l[uv].uv.y for l in loops))})
```

AGAINST THE NEAREST ALTERNATIVE
: A shader decal on a second UV map, mixed in by its alpha, keeps one object and no gap to
  manage. It is harder to place. Use it when the mark must follow a part that moves.

GAME SIZE
: A strip under 2 px tall, 1/16 tile at 32 px per tile, is a line of tone. Lettering needs about
  5 px of cap height, near 0.16 tile, before it can read. Smaller text is a texture, not words.
  Not rendered here.

AVOID BY DEFAULT
: A decal plane tagged `forge_construction=solid`. It is open geometry.
: A decal flush with the surface. Coplanar faces render as speckle where they meet.
: A trim row scaled in V only. Texel density then differs from the rest of the part.

EXCEPTIONS
: A one-off asset with no repeats can use a single unwrapped texture instead of a trim sheet.

VERIFY
: The snippet's `v` matches `ROW`.
: Close-up: strips meet at seams without a jump, and the decal shows no gap or speckle. Game
  size: each mark reads as intended or is removed.

PROMOTE
: When two assets share a trim sheet through review, propose `canonical` with them as
  exemplars.

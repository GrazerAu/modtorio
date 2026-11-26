---
name: technique/weighted-normal-bevel
kind: technique
status: candidate
intents: smooth shading bevel normals, weighted normals, weighted normal modifier, harden normals, custom normals, flat faces shade smooth, gradient on a flat face, dark smear near an edge, smooth shaded box, mid poly hard surface, bevel shading artefacts
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless)
summary: A narrow Bevel modifier with Harden Normals and a Weighted Normal modifier last, so a smooth-shaded hard part keeps flat faces and gains a lit edge.
---

# Weighted-normal bevel

WHAT
: A Bevel modifier with Harden Normals, then a Weighted Normal modifier, so a smooth-shaded box
  keeps flat faces flat and catches the key on each rounded edge.

APPLIES WHEN
: A hard part with large flat faces and cast or machined edges is shaded smooth, and its flat
  faces show a gradient or dark smear toward the edges.

DO NOT APPLY
: A curved or soft form. That is technique/subdivision-support-loops.
: An edge that is sharp by manufacture. technique/bevel EXCEPTIONS covers it.
: A part with a Subdivision Surface modifier after this stack. Subdivision drops the custom
  normals unless its Use Custom Normals is on (measured).

## PREFERRED METHOD

1. Apply scale (Object > Apply > Scale). The Bevel Width is in object units.
2. Object > Shade Smooth (`bpy.ops.object.shade_smooth`, or `Mesh.shade_smooth()`).
3. Add a Bevel modifier: Width 1/64 to 1/32 tile, Segments 2 or 3, Limit Method Angle at 30
   degrees, Harden Normals on.
4. Add a Weighted Normal modifier and keep it last: Weighting Mode Face Area, Keep Sharp on.
5. Leave both live. They re-run when the form changes.

```python
import bpy, math
ob = bpy.context.active_object
ob.data.shade_smooth()
bev = ob.modifiers.new("Bevel", "BEVEL")
bev.width = 0.02                      # tiles: 1 px is 1/32 tile, 1/64 at high resolution
bev.segments = 3
bev.limit_method = "ANGLE"
bev.angle_limit = math.radians(30)
bev.harden_normals = True
wn = ob.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")  # keep it last
wn.mode = "FACE_AREA"
wn.keep_sharp = True
ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
me = ev.to_mesh()
big = max(me.polygons, key=lambda p: p.area)
bend = max(me.corner_normals[i].vector.angle(big.normal) for i in big.loop_indices)
print({"custom_normals": me.has_custom_normals, "flat_face_bend_deg": round(math.degrees(bend), 3)})
ev.to_mesh_clear()
```

On a 2-tile cube the largest face's corner normals bent 10.56 degrees with a smooth-shaded Bevel
alone and 0.0 degrees with this stack. That is a normal measurement. The look was not rendered.

AGAINST THE NEAREST ALTERNATIVE
: technique/bevel shades the part flat or by angle and leaves normals alone. That is simpler
  and enough for a one-segment chamfer. Use this recipe when the bevel has 2 or more segments
  and must shade as a curve, since flat shading gives each segment its own band.

GAME SIZE
: A flat face spans many pixels, so a gradient on it survives downscaling. The edge does not.
  Width under 1/64 tile is under one high-resolution pixel, and segments past 3 divide a pixel.
  This is arithmetic. No render compared the two stacks at game size.

AVOID BY DEFAULT
: Smooth shading a low-poly box with no bevel. Every face then bends toward its neighbours.
: The Weighted Normal modifier before the Bevel. It weights the faces the Bevel has not made yet.

EXCEPTIONS
: A part that a review packet shows reading well with flat shading needs neither modifier.

VERIFY
: Run the snippet: `custom_normals` True and `flat_face_bend_deg` near 0.
: In the close-up of the review packet, flat faces show one even tone up to the edge. At game
  size, the edge shows a lit rim on the key side.

PROMOTE
: When a reviewed asset ships with this stack and its close-up shows clean flat faces, propose
  `canonical` with that asset as the exemplar.

---
name: technique/reference-images
kind: technique
status: candidate
intents: reference image viewport, reference images, reference image, background image, concept art, concept image, image empty, blueprint, side view reference, match the concept, concept through the camera, camera background image, trace a drawing
impl: none
last_verified: 2026-11-11 (Blender 5.2.2, snippet run headless and rendered in Cycles, viewport display unverified headless)
summary: Image empties for side references and a camera background image for the concept seen through the shipping camera, removed before review.
---

# Reference images and the concept

WHAT
: Reference drawings shown in the viewport as image empties, and the concept shown through the
  shipping camera as a camera background image.

APPLIES WHEN
: A new or revised asset is modelled against a drawing, a photo or an approved concept.

DO NOT APPLY
: Judging the finished look. The review packet's renders are the only image source for that.
: An image that must appear in a render, such as a painted sign. That is
  technique/trim-sheets-and-decals.

## PREFERRED METHOD

1. Keep every reference object in a collection `REF` with Disable in Renders on. The snippet
   makes it.
2. For a side or top drawing, Add > Image > Reference or Background. That operator needs the 3D
   viewport. The snippet builds the same empty with the data API. Empty Display Size is the
   image width in tiles, Depth Back, Opacity 0.5 with Use Alpha, and Display in Perspective
   Mode off so it shows only in orthographic side views.
3. Get the shipping camera. `forge scene standard <build> --source <candidate.blend> --out
   <file.blend>` writes the source in the standard rig to a disposable file. Append its
   `FORGE_Camera` and rename it `REF_camera`, because the rig owns the `FORGE_` prefix. With no
   build yet, add an Orthographic camera at Rotation 45, 0, 0 looking along +Y.
4. On that camera, Background Images: the concept, Opacity 0.5, Depth Front, Frame Method Fit,
   Display Background Images on. View through it (Numpad 0) and model against the overlay.
5. Before review, delete the `REF` objects and their image datablocks.
   `forge/bl/sources.py` fails a render on any missing file-backed image, and a reference path
   is often on one machine only.

```python
import bpy
img = bpy.data.images.load(CONCEPT, check_existing=True)   # CONCEPT: path of the concept image
cam = bpy.context.scene.camera               # the shipping camera, step 3
cam.data.show_background_images = True
bg = cam.data.background_images.new()
bg.image, bg.alpha, bg.display_depth, bg.frame_method = img, 0.5, "FRONT", "FIT"
ref = bpy.data.objects.new("REF_concept", None)
ref.empty_display_type = "IMAGE"
ref.data = img
ref.empty_display_size = 3.0                 # image width in tiles
ref.empty_image_depth = "BACK"
ref.use_empty_image_alpha = True
ref.color[3] = 0.5
ref.show_empty_image_perspective = False     # orthographic side views only
ref.hide_select = True
col = bpy.data.collections.get("REF") or bpy.data.collections.new("REF")
if col.name not in bpy.context.scene.collection.children:
    bpy.context.scene.collection.children.link(col)
col.hide_render = True                       # Disable in Renders
col.objects.link(ref)
print({"camera": cam.name, "background_images": len(cam.data.background_images), "ref": ref.name})
```

Headless, `object.empty_image_add` failed its poll without a viewport. The data-API snippet ran.
A Cycles render with both the image empty and the background image in front of the camera came
out fully transparent, so neither renders. How they look in the viewport is unverified headless.

AGAINST THE NEAREST ALTERNATIVE
: Add > Image > Mesh Plane puts the drawing on real geometry. It renders, casts shadows and is
  seen by every check. Use it only when the image belongs in the asset.

GAME SIZE
: A concept is drawn large. Proportions that match in a full-size overlay can fail at 32 px
  per tile. Compare the review packet's game-size image with the concept downscaled to the same
  pixels per tile. Concept detail under 2 px at that size is not worth modelling.

AVOID BY DEFAULT
: Leaving reference images in a candidate sent to review.
: Scaling the model to fit a drawing. Scale the empty to the tiles the brief gives.

EXCEPTIONS
: A reference the user wants kept with the source can be packed (File > External Data > Pack
  Resources). It then adds to the file size.

VERIFY
: The snippet prints one background image and the empty's name.
: After cleanup, `forge validate <build>` reports no missing image.
: Through `REF_camera`, the overlay and the model share the footprint and the silhouette.

PROMOTE
: When reviewed assets use this setup without a missing-image failure, propose `canonical`.

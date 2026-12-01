# Compositing

This page gives how each render pass is set up, the body grade's node graph and how the packed
layers combine in the game. [body-grade.md](body-grade.md) is the procedure for grading a build
and tuning the grade, with a worked example. [spec-scene.md](spec-scene.md) owns the scene values
and the pinned-override rules this page links to.

## Passes

`forge/bl/render.py` renders each declared pass from the same scene, changing only what the pass
excludes, and restores every change afterwards. A fill is `FORGE_Fill` or any light whose name
starts with `FORGE_Fill`; the shadow sun is `FORGE_Sun` at the shadow elevation.

| Pass | Renders | Lights | World | Ground | Other solids | Emission | Denoise | Bounces |
|---|---|---|---|---|---|---|---|---|
| `base` | the idle building | all | on | hidden | rendered | off, except surface colour | scene's | 8 |
| `shadow` | the cast shadow as catcher alpha | the shadow sun only | strength 0 | shadow catcher | hidden from the camera, still casting | off, except surface colour | off | 8 |
| `mechanism` | its members, lit | all | on | hidden | holdouts | on | scene's | 8 |
| `glow` | every emitter and its light on the surfaces round it | sun and fills hidden | strength 0 | hidden | rendered unlit, so they occlude | on, except surface colour | scene's | `glow_bounces` |
| tint, glow | its members' emission | sun and fills hidden | strength 0 | hidden | holdouts | on, except surface colour | scene's | 0 |
| tint, lit | its members, lit | all | on | hidden | holdouts | on | scene's | 8 |
| `smoke` | its members and smoke-only objects | all | on | hidden | holdouts with a pure holdout material | on | off | 8 |

- A tint pass is `tint` or a `tint-<label>`
  ([glow-and-emissive.md](glow-and-emissive.md#several-tint-passes-tints)). A member of another
  tint pass is a holdout in it when lit or drawn by the base, and hidden otherwise.
- The glow pass and a glow tint hide the sun and the fills only. A further light a build adds under
  another `FORGE_` name stays on in both.
- An object tagged `forge_glow_only` is hidden from every pass but glow. A tagged light is hidden
  from glow too, because the bounce limit does not stop a point light's direct light; it stays on
  only in a full-Cycles review. An object tagged smoke-only is hidden from every pass but smoke.
- An object whose `forge_passes` omits the pass is hidden from it, unless its `forge_caster_for`
  names the pass (unseen by the camera, still casting) or its `forge_holdout_for` names it (kept
  as an occluder). `forge/lights.py` defines the tags.
- "Off" emission mutes every Emission node and zeroes every `Emission Strength` input, animation
  included. Surface colour is an Emission node labelled `forge_surface`
  ([glow-and-emissive.md](glow-and-emissive.md), step 2).

## Colour management

Every pass renders through the one view in [spec-scene.md § Invariants](spec-scene.md#invariants)
and writes an 8-bit RGBA PNG. Blender composites in scene-linear colour and applies the view
transform afterwards, so a compositor changes the render before the look and exposure apply.

In this pipeline a linear layer is one rendered through the view with no compositor. The view's
exposure moves every layer together. The grade's `Exposure` input moves the body alone, which is
why the body's tone is set there.

## Pass compositors

The engine adds no compositor nodes to any pass. The only compositor is the saved scene's, kept
or bypassed per pass by `source_compositor_passes`
([spec-scene.md § Pinned overrides](spec-scene.md#pinned-overrides)). A bypassed pass renders with
compositing off.

`grade.build` makes this the scene compositor, `FORGE_Compositor`:

| From | To |
|---|---|
| Render Layers `Image`, `Alpha`, `Ambient Occlusion`, `Normal`, `Position`, `Depth` | `FORGE_Grade` `Image`, `Alpha`, `AO`, `Normal`, `Position`, `Depth` |
| Render Layers `forge_ungraded`, when a view layer has that AOV | `FORGE_Grade` `Ungraded` |
| `FORGE_Grade` `Image` | Group Output `Image` |

## Body grade

`FORGE_Grade` is 68 nodes, its group input and output included, in nine stages run in this order.
Each of the first eight builds a mask from a render pass and blends it into the image with a Mix
node whose factor is a group input.

| Stage | Mask | Blend, factor |
|---|---|---|
| AO | `AO`, through a curve that sinks its midtones ((0.373, 0.135), (0.836, 0.62)), denoised | Multiply, clamped, `AO Strength` |
| Side overlay | `Normal` X through a curve from 1 at 0 to 0 at 1/3, brightness -100, contrast -0.2, greyed, cut to `Alpha` | Overlay, `Side Overlay` |
| Side darken | the same X mask at contrast -69 through a Film Like curve, cut to `Alpha`, denoised | Darken, `Side Darken` |
| Grey | the whole `Normal` pass at brightness 39 and contrast 93.8, greyed, denoised with the normal as guide | Darken, `Grey Darken` |
| Height | `Position` Z over 0 to `height_top`, through a ramp that stays black to 0.075 and reaches grey 0.763, contrast 20 | Dodge, `Height Dodge` |
| Edge | a Sobel of `Depth` over the subject's depth span, blurred 6 px, combined by Lighten with a grazing-normal term and the height mask, cut to `Alpha` | Multiply then Overlay, both `Edge` |
| Light A | `Normal` dotted with (-50, 0, -20), weighted by a low mask that is 1 at the height mask's 0 and 0 at 0.647, thresholded, blurred 4 px and `light_a_blur` px, its black lifted to 0.51, cut to `Alpha` | Overlay, `Light A` |
| Light B | `Normal` dotted with (20, 20, -40), weighted by a low mask that is 1 below the height mask's 0.495 and 0 at 0.647, thresholded, blurred 20 px, tinted (0.5225, 0.7921, 1.0), its black lifted to 0.505 | Overlay, `Light B` |
| Finish | Box Sharpen, then saturation, then exposure in stops, then a mix back to the ungraded image | `Sharpen`, `Saturation`, `Exposure`, `Ungraded` |

Light B is not cut to `Alpha`. The last Mix returns the rendered image wherever `Ungraded` is 1.

`grade.build` derives two pieces of mask geometry from the scene: `facing`, the direction to the
camera, and `depth`, the subject's nearest and farthest points along the camera axis. The rest
keeps the contributor's values: `height_top` 10 m, `light_a`, `light_b`, `light_a_blur` 8 and
`light_b_colour`. Each is a keyword argument of `grade.build`. The group records its geometry as
`forge_grade_geometry` and a chosen occlusion distance as `forge_grade_occlusion_m`.

On a subject much shorter than `height_top`, Z over 10 m stays near the ramp's black stop, so the
height stage adds almost nothing and both light masks cover the whole body. On a temp copy of
`calib-tank` with its grey at 0.12, the ungraded base measured median 155, the grade at
`height_top` 10 m took it to 136 and at 1.06 m to 174.

### Group inputs

| Input | Default | Stage |
|---|---|---|
| `AO Strength` | 1.0 | AO |
| `Side Overlay` | 0.2 | Side overlay |
| `Side Darken` | 0.45 | Side darken |
| `Grey Darken` | 0.25 | Grey |
| `Height Dodge` | 0.5 | Height |
| `Edge` | 0.0, off | Edge |
| `Light A` | 1.0 | Light A |
| `Light B` | 1.0 | Light B |
| `Sharpen` | 0.05 | Finish |
| `Saturation` | 1.1 | Finish |
| `Exposure` | 0.0 stops | Finish |

The data inputs are `Image`, `Alpha`, `AO`, `Normal`, `Position`, `Depth` and `Ungraded`, which
defaults to 0. `forge.scene.GRADE_PARAMETERS` holds the defaults, and a project may set its own
under the `grade` key ([spec-scene.md § Project defaults](spec-scene.md#project-defaults)).

### Passes and AOVs the stages read

| Render Layers output | View-layer setting | Read by |
|---|---|---|
| `Image`, `Alpha` | always on | every stage; `Alpha` cuts the side, edge and Light A masks |
| `Ambient Occlusion` | `use_pass_ambient_occlusion`, at the world's occlusion distance | AO |
| `Normal` | `use_pass_normal` | side, grey, edge, both lights, and the grey and Light A denoisers as a guide |
| `Position` | `use_pass_position` | height, and the low masks of both lights |
| `Depth` | `use_pass_z` | edge |
| `forge_ungraded`, a Value AOV | added by the material that writes it, such as `forge.bl.heat_pipe` | the final mix |

`grade.build` turns on the four passes on every view layer and links the AOV when it exists.
`grade.link_ungraded` links it when the material comes second.

## Combining the layers

`forge/sheet.py` post-processes each pass for its layer, and `forge/lua.py` emits the blend.
[spec-render-contract.md § Lua](spec-render-contract.md#lua) gives the layer order and frame
fields.

| Layer | Packed as | Lua |
|---|---|---|
| base | as rendered | first layer, normal blend |
| shadow | RGB black, alpha the catcher's alpha, unscaled | `draw_as_shadow = true` |
| glow | alpha the brightest channel less one level, times the render's alpha; RGB kept | `blend_mode = "additive"`, `draw_as_glow = true`, priority `extra-high`, as a layer or a working visualisation |
| tint, glow | as glow, with RGB replaced by the brightest channel | a working visualisation after the glow's, additive and `draw_as_glow`, `apply_recipe_tint` set to the pass's channel |
| tint, lit | alpha as rendered, RGB the render's Rec. 709 luma | a working visualisation before the glow's, normal blend, `apply_recipe_tint` set to the pass's channel |
| mechanism, smoke | as rendered | normal blend, as a layer or a working visualisation |

The glow, tint, mechanism and smoke layers clear RGB where alpha is 0.

`EntitySpec.mechanism_glow` (default off) adds `draw_as_glow = true` to the mechanism layer, in
either role and every facing, so it draws as a normal sprite by day and again as light at night;
it stays normal blend and is not additive, and the review composites do not show the night light.

A shipped shadow layer is opaque, as vanilla's shadow sheets are: the engine sets its strength, and
an opaque umbra darkens refined concrete by about 0.57 (`forge.sheet.ENGINE_SHADOW_STRENGTH`).
Scaling the packed alpha dims it twice; at 0.45 the kettle's shadow darkened the ground by 22%
against the storage tank's 41%. `review.json` may not set `shadow_opacity`, and `--shadow-opacity`
is for experiments. A belt or structure sheet has no shadow layer, so its packer bakes the shadow in
at that strength, as vanilla's underground-belt structure does. Composites and review images draw a
shadow layer at it so they show what the game draws.

A corpse or remnant drawn below `lower-object-above-shadow`, such as a tree stump or a wall remnant
in `remnants`, ships no `draw_as_shadow` layer: in game its own shadow layer darkens the corpse.
Vanilla's `remnants.lua` has none, and its stumps bake the shadow in at alpha 128. Wire the packed
`shadow` frame as the corpse's first layer, an ordinary sprite with `tint = {0, 0, 0, 0.5}`, under
the base. The generated Lua still marks every shadow layer `draw_as_shadow`, so the mod's installer
writes this layer itself. A corpse in `lower-object-above-shadow`, as vanilla's biter corpses are,
keeps its shadow layer.

The Factorio 2.1.23 prototype docs say how the game draws these:

- Only one of `draw_as_shadow`, `draw_as_glow` and `draw_as_light` can be true, and
  `draw_as_glow` "Draws first as a normal sprite, then again as a light layer"
  ([SpriteParameters](https://lua-api.factorio.com/2.1.23/types/SpriteParameters.html)).
- Normal blend is `Active_RGB + Background_RGB * (1 - Active_Alpha)` and additive is
  `Active_RGB + Background_RGB`. Sprites are premultiplied when loaded unless `premul_alpha` is
  false ([BlendMode](https://lua-api.factorio.com/2.1.23/types/BlendMode.html)). The engine's Lua
  sets no `premul_alpha`.
- `apply_recipe_tint` takes `"primary"`, `"secondary"`, `"tertiary"`, `"quaternary"` or `"none"`
  ([WorkingVisualisation](https://lua-api.factorio.com/2.1.23/types/WorkingVisualisation.html)).

The review composite in `forge/composite.py` stacks shadow, base and mechanism with straight-alpha
over, draws each lit tint over in its preview colour, adds the glow's RGB and then each glow
tint's in its preview colour, then draws smoke over. `sheet.working_composite` does the same without the shadow and the mechanism.
Both add the RGB unpremultiplied. Whether the game's glow matches them has not been measured in
game.

## Constraints

- Keep the compositor off the shadow, glow and glow tint passes. The packer reads their coverage
  from the rendered values, so a compositor change to those values changes what the game draws.
  Declare `source_compositor_passes=("base",)` for a body grade. The mechanism, smoke and lit tint
  layers then render ungraded over a graded base.
- `source_compositor_passes` and `source_lighting="preserve"` need a digest-pinned open-scene
  `BlendSource`. A procedural build cannot declare either, so a compositor it builds runs on
  every pass. An authoring pass that adds or retunes fills needs `"preserve"`.
- The base pass refuses to render when compositing is on, the scene's grade reads an AO pass at
  Blender's default 10 m occlusion distance, and the grade did not record 10 m as chosen
  (`grade.require_occlusion`). `grade.build` refuses the same world unless the call passes
  `distance`.
- The base pass refuses to render when a shown material writes the `forge_ungraded` AOV and the
  grade's `Ungraded` input is missing or unlinked (`grade.require_ungraded`), because the grade
  would repaint that surface. `grade.rebuild` adds the input to an older grade.

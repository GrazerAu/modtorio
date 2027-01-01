# Compositing and tone

Read when: changing a pass's lights, the colour standard, the base-pass compositor or how layers
combine into sheets, or diagnosing a tonal miss.

## Gen 3 building finish

Forge applies the material finish to the body and the matching body under a mechanism's
shadow in previews and production. It reads each frame's material masks, occlusion and
reflections in the same render. It keeps the saved shaders and writes no extra files.
The role settings come from the five-building study. They stay fixed through the loop.

Use the material property `forge_grade_role` to select a profile from
`forge/bl/gen3.py` or `hold` to keep that material as drawn. Unknown materials and
`forge_ungraded` writers keep their original finish. Only a compatible Forge compositor
runs this pass. Set `FORGE_GEN3_DIAGNOSTICS=1` for the material assignments and settings.

## Gen 3 item finish

Fit new items and changes to shape, material or lighting before review. Start with
the model. Fix a weak silhouette or a misleading material in Blender first.

Run `python scripts/fit_item.py <build> --source <candidate.blend> --out <fresh-scratch-directory>`
from the engine root. System Python needs SciPy for fitting. The tool measures the
Gen 3 AOV response at 64 and 32 px. It targets 15% more contrast by default.
Use `--contrast 1.0` for a neutral target. Use `--height-m <height>` for separate
light and shade on piles resting at Z zero. Repeat `--material <name>` to fit a
group together. Keep groups disjoint and leave protected materials out.

Import `ItemFinish` from `forge.item` and put the suggested `finish` from
`finish.txt` on the bundle's `ItemSpec`. Compare a fresh item board with the
original at game size. Check hue, crushed shadows, clipped highlights and every
belt pose. Adjust or drop a fit that makes the item harder to read. Review
the chosen settings with the model. The compositor uses those same values for
review and production. Existing items without a finish keep their original grade.

## Passes

`forge/bl/render.py` renders each declared pass from the same scene, changing only what the pass
excludes, and restores every change after. A fill is any light named `FORGE_Fill...`.

| Pass | Renders | Lights | World | Other solids | Emission | Bounces |
|---|---|---|---|---|---|---|
| `base` | the idle building | all | on | rendered | off, except surface colour | 8 |
| `shadow` | catcher alpha | shadow sun only | 0 | unseen, casting | off | 8 |
| `mechanism` | its members, lit | all | on | holdouts | on | 8 |
| `glow` | emitters and their light | sun and fills hidden | 0 | unlit occluders | on | `glow_bounces` |
| tint, glow mode | members' emission | sun and fills hidden | 0 | holdouts | on | 0 |
| tint, lit mode | members, lit | all | on | holdouts | on | 8 |
| `smoke` | members and smoke-only objects | all | on | pure holdouts | on | 8 |

- `forge_glow_only` objects appear only in glow; smoke-only objects only in smoke.
- An object whose `forge_passes` omits a pass is hidden from it, unless `forge_caster_for` (unseen,
  casting) or `forge_holdout_for` (occluder) names the pass (`forge/lights.py`).
- `carried_shadow` adds a raw `received` pass: the base with the mechanism unseen but casting.
- "Off" emission mutes every Emission node and zeroes every `Emission Strength`; surface colour
  is an Emission node labelled `forge_surface`.

## Colour standard (D9: B)

Items and building `base` passes share one view and one linear compositor. A project switches
buildings to it with `bands.building.grade.preset = "khronos_ao"` in `style.json`
(`forge.style.building_grade`); items always use it.

| Render | View | Compositor |
|---|---|---|
| Building `base` (and `mechanism`, to match) | `Khronos PBR Neutral`, look `None`, +0.22 EV | linear AO and sharpen: `ao_strength` 0.25, `sharpen` 0.65, `blur_px` 2.5, world AO distance 0.35 m (`forge.scene.BUILDING_KHRONOS`) |
| Item still | `Khronos PBR Neutral`, look `None`, +0.22 EV | linear AO and sharpen: 0.45, 0.90, 4.5 px, AO distance 0.12 of the subject's longest side (`ITEM_COMPOSITOR`), plus the four-light item studio |
| `shadow`, `glow`, `tint`, an item's mask and contact | `Standard`, `None`, 0.0 (`LINEAR_VIEW`) | none |
| `smoke` | the scene's view | none |

The shared compositor (`forge.bl.grade.linear`) works on float scene-linear pixels: To Straight,
the Forge four-point AO curve multiplied in at `ao_strength`, a coverage-aware interior unsharp
mask (`blur(luma * alpha) / blur(alpha)`, only where alpha exceeds 0.985) at `sharpen`, its luma
ratio held inside a clamp, then Replace Alpha and To Premultiplied. A surface writing 1 to the
`forge_ungraded` AOV keeps its rendered colour.

Invariants that keep layers aligned with vanilla:

- The building sun, fill and world never change with the view: `FORGE_Sun` at 51 degrees with a
  1-degree disc, so shadows match vanilla's.
- Shadow, glow and tint stay linear. The packer reads coverage and emission from their values,
  so any tone curve or compositor on them changes what the game draws.
- Khronos PBR Neutral keeps hue and rolls highlights off rather than clipping; it took building
  highlight clipping from 5.9 to 8.1% to under 0.1%. Do not add exposure or saturation stages to
  recover contrast; tune the project's `BUILDING_KHRONOS_TUNABLE` keys (`ao_strength`, `sharpen`,
  `blur_px`, `exposure`) or the materials.
- Belts, flora, vessels and robots keep their calibrated profiles unless spot-checked.
- The item studio: a `Light Path > Is Glossy Ray` world split (diffuse 0.22, glossy 1.15), a soft
  15-degree key on the Factorio sun vector, an overhead front-left softbox, a warm back-left rim
  and a shadowless cool front-right fill, scaled by the subject's size and swung with the pose's
  yaw (`forge.scene.ITEM_STUDIO`); a project's `bands.item.grade.studio` may override the tunable
  energies. Framing stays 62 px, premultiplied Lanczos.

## Legacy body grade

Without `khronos_ao`, a project's `bands.building.grade` may set `preset = "body_ao"`: the
`FORGE_Grade` body grade (`forge/bl/grade.py`, `forge.bl.look`) on the base pass under the
`Standard` / `Medium High Contrast` view. It multiplies a curved AO pass, overlays side and grey
masks from the normal pass, dodges by height, adds two fake lights and finishes with sharpen,
saturation and exposure (`forge.scene.GRADE_PARAMETERS`). Its masks are world-space, so it suits
fixed views only. A pinned source keeps it to the body with `source_compositor_passes=("base",)`.

- The base pass refuses a grade reading AO at Blender's default 10 m occlusion distance unless
  10 m was chosen (`grade.require_occlusion`); set `world.light_settings.distance` to the size of
  the contacts to darken.
- The base pass refuses a material writing `forge_ungraded` when the grade's `Ungraded` input is
  unlinked (`grade.require_ungraded`); `grade.rebuild` adds it.
- Set the grade's `Exposure` against the tone check, never by eye. Leave its sharpen at 0.05.
- `grade.build` replaces the grade group of its default name, so grading a second scene in one
  file empties the first's group.

## Combining the layers

`forge/sheet.py` post-processes each pass and `forge/lua.py` emits its blend.

| Layer | Packed as | Lua |
|---|---|---|
| base | as rendered | first layer, normal blend |
| shadow | RGB black, alpha the catcher's, unscaled | `draw_as_shadow = true` |
| glow | alpha the brightest channel less one level times render alpha; RGB kept | additive, `draw_as_glow = true`, priority `extra-high` |
| tint, glow mode | as glow, RGB the brightest channel | working visualisation after the glow's, additive, `draw_as_glow`, `apply_recipe_tint` |
| tint, lit mode | alpha as rendered, RGB the Rec. 709 luma | working visualisation before the glow's, normal blend, `apply_recipe_tint` |
| mechanism, smoke | as rendered | normal blend, layer or working visualisation |

- `EntitySpec.mechanism_glow` adds `draw_as_glow = true` to the mechanism layer.
- A shipped shadow layer is opaque; the engine sets its strength
  (`forge.sheet.ENGINE_SHADOW_STRENGTH`, about 0.57 on concrete). Never scale its alpha;
  `review.json` may not set `shadow_opacity`. Belt and structure sheets bake the shadow in at
  that strength.
- A corpse or remnant below `lower-object-above-shadow` ships no `draw_as_shadow` layer: wire the
  packed shadow as its first layer, an ordinary sprite with `tint = {0, 0, 0, 0.5}`, under the
  base. A corpse in `lower-object-above-shadow` keeps its shadow layer.
- Only one of `draw_as_shadow`, `draw_as_glow` and `draw_as_light` can be true; sprites load
  premultiplied.
- The review composite stacks shadow, base and mechanism, lit tints in preview colours, glow and
  glow tints added, then smoke; `sheet.working_composite` omits shadow and mechanism.

## Pinned compositors

`source_compositor_passes` and `source_lighting="preserve"` need a digest-pinned open-scene
`BlendSource`, or a `VariantSource` whose every variant is one, all scenes of one `.blend` under
one digest. Each view draws with its own scene's world, compositor and extra lights. With
`preserve`, every scene must link the same `FORGE_Sun` and `FORGE_Fill` objects, which are found by
name; only extra lights can differ, and one that a single scene keeps stays out of the shared
`FORGE_Rig` collection. A variant scene raises when a Render Layers or Cryptomatte node in its
compositor reads another scene, or when `source_compositor_passes` names passes and the scene has
no active compositor.

Keep any saved compositor off the shadow, glow and glow-tint passes. A pass keeping a saved
compositor raises when any group node in it has no node tree, which would render black.

## Read gates

- A legibility gate counts shipped pixels (`forge.contract.TILE_PX`, 32 a tile), never render
  pixels, and a y or z extent projects at 0.707 on screen.
- When a redesign changes what a gate's number means, replace the gate and say what it now
  measures; never delete it silently.

## Diagnosing a tonal miss

The tone bands and the height ratio are advisory. A miss goes in the review package with its
cause; change a material only when the game-size image shows the fault or the owner asks.

- `tone.py` measures lightness and saturation, not hue. A building read as one colour usually
  lacks near-neutral area: about a quarter of `assembling-machine-1`'s lit pixels sit under
  saturation 0.20. Making warm area neutral spends saturation; buy it back on the warm side.
- `--preview` composites the shadow and the shadow catcher: never read `p5` there, and check a
  bright hole's alpha before calling it a blown highlight (near zero means the catcher over
  geometry below z = 0). Confirm dark-end numbers on `resting/0000.png` for a build with a
  mechanism pass, else `base/0000.png`.
- A p5 too high wants more dark area (reveals, openings, recesses), not darker albedo.
- Locate the pixels before touching an albedo: raycast each pixel of the shipped frame
  (`forge diag object-ids`, `--stage occlusion`) and read share, median and p95 per object.
- Price an occluder deletion in bright rate as well as area: a rate far above the area change is
  lost shading, paid with roughness; spread the cut across every material whose exposure changed.
- Adding area moves p95 on its own. Prefer a roughness opening on a wear metal to an albedo lift.
- A `hot_saturated` miss is bright, saturated, glossy metal: spread tarnish and raise roughness.
  Do not retune lights or the compositor to hide it.
- `--stage occlusion` shares are shares of the frame; convert to pixels before comparing
  revisions with different margins or heights.
- `off_palette` is advisory; `edge` compares a building with its own earlier renders only.
- `--stage preview` at default samples is the shipped `base/0000.png`; iterate on it.
- Judge every building in context beside a neighbour, never alone.

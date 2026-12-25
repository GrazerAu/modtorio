---
name: finish/look-review
kind: finish
status: candidate
intents: judge the finish, review the look, tone finding, review tone miss, tone table, tone fixed, hot_saturated, p5, p95, median too high, model too bright, model too dark, washed out, chamber look, exposure, effect does not read, effect too subtle, wear not visible, compare with the effect off, see a mask, render a mask, mask threshold, check a layer landed, construction_parts placeholder
impl: forge/bl/look.py
exemplar: tests/fixtures/materials_placement_scene.py::render_masks
last_verified: 2026-10-19 (against forge/bl/look.py chamber on the finish-boiler and finish-tank test builds and the placement fixture's render_masks; split from finish/library-material 2026-12-11)
summary: Judge a library-material finish through the build's review render, fix tone misses, prove an effect reads, and render a mask to check a layer landed.
---

# Judging a finish and seeing its masks

WHAT
: Judge a model finished on library materials through `forge review` at game
  size, fix each tone miss by its cause, and prove each wear layer both landed
  (its mask) and reads (a with/without comparison).

APPLIES WHEN
: A model set up through [finish/library-material](finish-library-material.md)
  is ready for review, after its plain materials and after each effect recipe;
  a `tone fixed: ...` finding; an effect that passes its mask threshold but
  does not show; an effect recipe's VERIFY that names a mask to render.

DO NOT APPLY
: Choosing or assigning materials, anchors and source empties:
  [finish/library-material](finish-library-material.md). Body grading and the
  compositor beyond the chamber look:
  [render-compositing.md](../../forge/references/render-compositing.md). The shipped frame after
  `forge run`: `forge diag context <build>`
  ([model-materials.md](../../forge/references/model-materials.md), Checking it).

## PREFERRED METHOD

### Judge the look through the build

The model lives in a Forge build: `forge new <build> --project <project>
--tiles <W>x<D>` writes the bundle, its standard-scene master and the
project's tone band.

1. Before the first review, replace `construction_parts` in
   `<bundle>/review.json` with one entry per part, `{"id", "kind": "solid",
   "manufacture", "objects": [names]}`, covering every rendered mesh. The
   scaffold's placeholder names an object `Body`, and review stops on it
   before rendering.
2. Build the candidate from the bundle master, which carries the camera, sun
   and ground the review uses, with a script that adds the geometry, runs the
   [finish/library-material](finish-library-material.md) steps and saves under
   another name:
   `python scripts/background.py -b <bundle>/<build>.blend --python build.py -- <bundle>/candidate.blend`,
   the script ending in `bpy.ops.wm.save_as_mainfile(filepath=...)`. Never save
   over the master. Rerun the script for every iteration.
3. Before saving, light and grade it with the chamber look:
   `look.chamber(bpy.context.scene, entities.load("<build>").SPEC, distance=0.5, exposure=0.0)`
   (`from forge import entities`, `from forge.bl import look`), and declare
   `source_lighting="preserve"` and `source_compositor_passes=("base",)` in
   `builds/<build>.py`. Its cyan fill opposite the warm sun is what makes copper
   read orange and steel cool grey. Under the rig's lights alone the same copper
   reads brown: on the test boiler the copper's 90th-percentile saturation went
   from 0.64 to 0.73. Set `exposure` from the tone rows ([Reading the tone table](#reading-the-tone-table));
   [render-compositing.md](../../forge/references/render-compositing.md) gives the rest.
4. Run `forge review <build> --source <bundle>/candidate.blend`. It renders
   through the shipping camera, lights and colour management and reports every
   mechanical finding at once; it prints only the tone rows that miss
   (`tone fixed: ...`). The full table, with the passing rows and the vanilla
   rows the band was sampled from, is in `<output>/review-logs/<id>.log`.
5. Look at `<output>/<build>/review/<packet>/raw/<build>/base/0000.png` and
   `close.png`. They are 64 px per tile and the game shows 32, so judge a 2x
   Lanczos downsample over mid grey; the review writes its own game-size and
   vanilla images only when no check fails.

Never judge a finish on a render you lit yourself: a sun and grey world under
Blender's Standard view, with no look, flattens any material. The same boiler
measured median 158 and saturation 0.14 that way, and median 59 and saturation
0.33 through the review render.

Review once with the roles' plain materials and no sources, then after each
effect, changing one thing per iteration: the tone rows pull against each
other.

### Reading the tone table

| Miss | Cause | Fix |
|---|---|---|
| `hot_saturated` high | bright orange copper or brass. The chamber look raises it most on a large sun-facing copper top: a test tank's dome went from 0.026 to 0.068 | more `tarnish` on the material covering most surface, or less `edge_polish` ([finish/tarnish](finish-tarnish.md)). On a lit top, `dust` too: the tank's dome needed `dust` 0.7, since tarnish alone left bare patches the grade's height dodge lifts |
| `p95` low | lit tops too dark; up-facing rails and caps give the brightest pixels | less tarnish on the tops, a paler material on caps and rails |
| `p95` high | a bare lit top or polished edge | more tarnish or dust on that top |
| `p5` high | nothing near black: vertical faces get only fill light, about luma 12 to 16 even at black albedo | `weather` on low parts ([finish/library-material](finish-library-material.md), Value before wear), a recessed opening with a `steel-blackened` back plate |
| `median` | the whole body | the chamber look's `exposure` while `p95` has room; then the material on the largest visible area, by `tone` and `tarnish` |

### An effect must read

A mask can pass its thresholds and still not show: brown rust runs on brown
tarnished steel, beige dust on pale iron. Review the same candidate with the
effect off (its key 0, or its source removed) and compare the two
`base/0000.png` at game size:

```python
import numpy as np
from PIL import Image

def game(p):
    im = Image.open(p).convert("RGBA")
    return np.asarray(im.resize((im.width // 4, im.height // 4), Image.LANCZOS), float)

on, off = game(with_effect), game(without_effect)
changed = int(((np.abs(on - off)[..., :3].max(-1) > 12) & (on[..., 3] > 8)).sum())
```

Under about 50 changed pixels on a 3 x 3 building the effect does not read.
Raise its contrast against the body before raising its amount: less `tarnish`
under it, more `weather` or `dust`, an effect colour away from the body's.

### Seeing a mask

Every family group outputs `Shader` plus one float per mask, which the schema's
`masks` lists; the output's name is the mask title-cased (`runs` is `Runs`).
To check that a layer landed, in a disposable copy or a run that saves nothing:

1. In each material, wire up to three mask outputs into a Combine Color node,
   its result into an Emission, and the Emission into the Material Output, as
   `render_masks` in `tests/fixtures/materials_placement_scene.py` does.
2. Render Cycles to a 32-bit OpenEXR under the Raw view, transparent film, no
   denoising, about 24 to 32 samples.
3. Sample world points you chose on the surface: project each with
   `bpy_extras.object_utils.world_to_camera_view`, skip a point that a
   `scene.ray_cast` from the camera shows is hidden behind something else, and
   average a 3 x 3 pixel patch, as the fixture does. Use a camera close enough
   that a small part spans tens of pixels, and hide `FORGE_Ground`
   (`hide_render`) so it does not fill the frame.
4. Average many points: a streaky mask (drip, runs) needs at least 300 pixels
   across the region, or the mean depends on where the points fell.

Thresholds in the effect recipes are these patch means. Never
add `wear_<mask>` AOVs to a saved candidate: the finish check counts them as a
world read the rest bake does not replace.

REUSABLE IMPL
: `forge/bl/look.py` (`chamber`); `forge review` and its review log.

LOCAL EXEMPLAR
: `tests/fixtures/materials_placement_scene.py` (`render_masks`, and its point
  sampling) is the mask render and patch sampling above. It is a test scene,
  not an API.

AVOID BY DEFAULT
: Judging a finish under a light rig you set up yourself, or under Blender's
  Standard view with no look.
: Raising an effect's amount before its contrast against the body.
: `wear_<mask>` AOVs left in a saved candidate.

EXCEPTIONS
: A height miss in the tone table is form, not finish: name it with its reason
  rather than tuning materials against it.

VERIFY
: `forge review` reports no `tone` finding, or each one left is named with its
  reason (a height miss is form, not finish). In the review frame each role
  reads as its own part at game size, and the wear the brief asks for is
  visible where its cause is (An effect must read). `forge diag context
  <build>` needs a `forge run` receipt, which builds the master, not a review
  candidate; until then compare the vanilla rows in the review log.

PROMOTE
: To `canonical` together with
  [finish/library-material](finish-library-material.md), once a production
  build finished through both passes review.

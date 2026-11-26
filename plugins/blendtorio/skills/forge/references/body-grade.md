# Body grade

`forge/bl/grade.py` builds a base-pass compositor that darkens contacts and crevices from the AO
pass and shapes rounded forms from the normal and position passes.
[compositing.md § Body grade](compositing.md#body-grade) gives its node chain, its inputs and the
passes it reads. [Worked example](#worked-example) is a complete authoring pass. The port
reproduces the contributor's original group to a mean of 0.05 levels, maximum 2, on the same
render (`docs/evidence/contact-chamber-composite-2026-10-09` in the control workspace).

Use it on a fixed-view saved source. The masks read world-space normals and position, so a view
that turns the model would turn it under fixed fake-light directions. A moving part changes its
masks across the loop under a fixed camera too, so the grade's shading on it changes from frame to
frame. On a graded build with moving parts, run the wear hold check (`finish_check.py --check wear`;
`--wear-picked` for the two frames that carry the motion furthest). It bakes the finish without the grade, so it shows whether the wear holds
while the grade's shading moves.

1. In an authoring pass, call `look.chamber(scene, spec, distance=<metres>, exposure=<stops>)`
   (`forge/bl/look.py`). It gives the grade the lights it was tuned under, the chamber look: the
   sun at 6.0, a cyan fill from azimuth -21 and a white one from -86 near the camera's bearing,
   each non-casting and sized and placed with the footprint, and a 1.0 pixel filter. It then calls
   `grade.build`, which sets the world's occlusion distance (step 4) and makes the grade the scene
   compositor. Set other tunables through `values`. Under the rig's lights alone the grade took
   the chamber's median luminance from 45 to 19.
2. Declare `source_compositor_passes=("base",)` and `source_lighting="preserve"`
   ([compositing.md § Constraints](compositing.md#constraints)).
3. Light-link the fills to exclude any glass over a tint or glow layer and the parts seen through
   it. [compositing.md § Passes](compositing.md#passes) gives the passes each fill lights. Those
   layers add over the base, so fill light behind them washes the fluid to white: the chamber's dome viewport went from 16 % to 34 % near-white pixels by
   day, and to 11 % once its glass and well were excluded.
4. Set the world's occlusion distance (`world.light_settings.distance`) to the size of the
   contacts and crevices the AO stage should darken.
   [compositing.md § Constraints](compositing.md#constraints) gives what refuses 10 m. At 10 m the
   AO pass measures how enclosed a surface is.
   On the chamber it took the fin fan bank and the area under the sphere to 0.57 and 0.50 of the
   rest of the body's brightness, and at 0.5 m they measured 0.72 and 0.66.
5. Set `exposure`, the group's `Exposure` input in stops, until the tone check
   (`forge verify <build> --set render`, or the tone rows of `forge review`) puts the median and
   p95 in the band, never by eye: -0.6 on the chamber, whose 3500 W fills measured median 44 and
   p95 167 to 170 ([compositing.md § Colour management](compositing.md#colour-management)). The
   fills' power is fixed per footprint, 3500 W at a longer side of 7 tiles and in proportion to
   its square, so every footprint is lit alike; the contributor's 7000 W measured p95 192, above
   the band.
6. Leave the grade's sharpen at 0.05. On the graded chamber the 1.0 pixel filter raised the
   `tone.py` edge 28 % at sprite size with no ringing; a sharpen of 0.15 rang on flange rims. A
   200 % render adds nothing once the grade has run.
7. Read the packed budget `forge run <build>` prints after packing. The grade
   blurs its masks by up to 20 pixels, so a moving part changes held pixels around it and a split
   pass's moving tiles can grow.

## Worked example

This authoring pass lights and grades the body of a candidate saved in the standard scene
(`forge.bl.standard.setup`). Run it in Blender on the candidate.

```python
"""Authoring pass: the chamber look on the body, then save the candidate.

    blender -b <bundle>/<candidate>.blend -P 20_grade.py
"""
import sys

import bpy

ENGINE = r"<engine>"                     # the folder that holds forge/
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)
from forge import entities  # noqa: E402
from forge.bl import look  # noqa: E402

CONTACTS = 0.25    # metres: the size of the crevices the AO stage darkens
EXPOSURE = 0.0     # stops: set against the tone check, never by eye

spec = entities.load("demo-graded-tank").SPEC
look.chamber(bpy.context.scene, spec, distance=CONTACTS, exposure=EXPOSURE)
bpy.ops.wm.save_mainfile()
```

Pin the saved file in the build's declaration:

```python
from forge.contract import EntitySpec, Margins
from forge.sources import BlendSource

SPEC = EntitySpec(
    id="demo-graded-tank",
    tiles=(2, 2),
    model_height=1.0,
    passes=("base", "shadow"),
    margins=Margins(left=1.0, right=1.0, top=1.0, bottom=1.0),
    source=BlendSource("demo-graded-tank.blend", "<sha256 of the saved file>"),
    source_lighting="preserve",           # keep the saved fills
    source_compositor_passes=("base",),   # the grade on the body only
)
SCENE_PIN_REASON = "pass 20: the chamber look"
```

Then render, pack and run the tone check. `forge verify` judges tone against the band of the
consumer the build belongs to, by its id prefix or that consumer's `extra_builds` in
`<content>/<project>/style.json`.

```powershell
forge render demo-graded-tank --stage render --pack
forge verify demo-graded-tank --set render
```

On a temp copy of `calib-tank` on 2026-10-17 the pass ran, `forge scene check` reported no
problems, and the render and pack completed. The temp build belongs to no consumer, so
`forge verify` had no band for it. The tone check run directly against a project's
building band missed every row but `hot_saturated`: median 250.1, p5 109.4, p95 255.0 and
saturation 0.029. The calibration grey of 0.55 renders at 255 under the sun alone, before the
grade, so lowering the fills cannot bring that model into the band: its material is too light.

## Replaying the grade

`forge diag grade-taps` renders a source's production base pass at one frame to `passes.exr`.
`forge diag grade-replay` runs the grade on that EXR and writes each stage, `final` from
`build_group` and `saved` from the source's own group. `raw` is the lit image before the grade,
and the `lg_` and `pass_` images split it by light and by material. `forge diag --list` gives
each tool's arguments.

1. To find the stage that darkens a region, run `forge diag object-ids` at the same frame, then
   `forge diag grade-compare regions <replay> <ids> "fan=CC_Cooler*"`. It prints each
   region's luminance over the rest of the body at every stage, and the stage where the ratio
   falls is the one to change. On chamber v6 the AO stage took the fan bank from 0.88 to 0.58 and
   the area under the sphere from 0.87 to 0.55
   (`docs/evidence/contact-chamber-v6-followup-2026-10-11` in the control workspace). Try a fix as
   a replay override, such as `"AO Strength=0.8"`, or with `grade_taps.py --occlusion`, before
   changing the source.
2. Verify a port, or a change to `build_group`, with `grade_compare.py match`, which fails over
   0.04 levels mean. `saved` against the shipped frame isolates the render, and `final` against
   `saved` isolates `build_group`. On chamber v7 frame 0 every pair differs by 0.0012 levels mean
   or less, maximum 1 (`_workspace/evidence/codification-2026-10-11/grade/v7-f0` in the store).
   When a port drifts, compare its stages with the original group's and bisect to the first stage
   that differs. The chamber's first port differed by 13 levels mean, traced to the film-like tone
   mode of stage 2's Darken curve (`bisect_grade.py` in the composite evidence above).

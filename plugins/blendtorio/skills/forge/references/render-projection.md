# Projection, framing and sun

Read when: placing a model in its frame, checking footprint occupancy or overhang, seeing inside
a building, judging shadows, or calibrating the camera and sun.

## Projection

The camera is orthographic, tilted `tilt_deg` (45) from vertical, with no stretch afterwards. A
world point `(x, y, z)` in tiles lands at `u = x`, `v = y * cos(tilt) + z * sin(tilt)`; smaller
`y` is nearer the viewer. `render.pixel_aspect_y` stays 1.0: stretching a model to make a footprint
look square makes every sprite 1.41 times too tall
(`tests/test_contract.py::test_ground_depth_is_foreshortened_not_stretched`). `View.source_plane_scale`
stretches one view's plan the same way, and is for rolling stock and animal teams only
(`model-form.md`, Rotating machines). The tilt was
measured from vanilla's storage-tank lid ellipse (minor over major about 0.73).

Forge renders at `Projection.ppt` = 64 px a tile directly, `scale` 0.5, vanilla 2.0's density, and
never downsamples. Legibility counts shipped pixels, 32 a tile at zoom 1 (`contract.TILE_PX`).
Forge supports only the 45-degree projection; a project drawn with another camera is outside the
contract and records that in its brief.

## The game's tile grid is square

The engine draws square tiles centred on the entity position. The sprite's ground is
foreshortened, so a D-deep plan covers `0.707 D` of the footprint's D tiles of screen, and
registration puts its front edge on the south edge. Every review image that draws a footprint or
grid draws the game's square tiles at the frame centre minus `shift`. A flying robot draws
`ROBOT_FLIGHT_TILES` higher, its shadow as far east.

## Framing

Centre the footprint on `(0, 0)` with its base at z = 0; a model far from the origin, or in an
excluded collection, renders empty.

- Keep the building inside its footprint. Art above the north edge covers the row behind, below
  the south edge the walkway, at the sides the neighbour. Only narrow members (pennant, mast,
  chimney, crown) may cross north, within the band's ceilings (`model-buildings.md`).
- The footprint's north edge is `y + z = 0.914 * F`, not the plan's `y = +F/2`. Ground filling
  the footprint runs back to `y = 0.914 * F`, and a part at the back obeys
  `y_back <= 0.914 * F - z_top`. Run the plan back before adding height.
- Turning a part in plan moves its back corner up the screen: re-check `y + z` on evaluated
  vertices after every turn. Do not scale a building to fit unless the owner asked.
- At the form checkpoint and after a proportion change, inspect each shipping view's base sprite
  on the registered grid, and fix or record bare strips inside the footprint. The
  `footprint-fill` gate measures the strip below the north edge, the gap at the south edge and any
  stretched view on the same base grid. It fails only in `forge review`, `--form` and `--preview`;
  `forge run` and `forge verify` print it. A build past a limit needs the owner's acceptance in
  `review.json` (`render-contract.md`, Review declaration).
- Each side margin pads its own side. Code mapping a sheet pixel to the scene starts from
  `geometry(spec).u_centre` and `v_centre`, never the entity origin.
- The rendered frame is the hard bound: geometry outside it is silently clipped. The selection box
  is soft, but overhang past it by more than 0.25 tiles needs an inline justification beside the
  geometry. Spend overhang on narrow members, never downward or full-width north.
- `model_height` only affects framing; solve it from a measured `v_max` and leave under about 0.3
  tiles of dead band.

### Measure the framing

```powershell
forge diag framing <build>
```

It prints `u` and `v` extremes over every frame with the object and frame that set each, and
solves the model height the content needs. Frame 0 is not the extreme; `bound_box` overstates
rotated parts; an argument about which part is highest is not a measurement. Before walking a
clearance arc for a part hung off a mesh partner, solve its reachable `v` range; shrink only the
part that sets `v_max`.

## Seeing inside a building

- A wall hides its interior below `s* = z_top + y_top_inner`, its top inner edge. Content reads
  only above that or through an opening, whose window ends at the lintel soffit's lowest `y + z`.
  Raising an opening's head buys visible interior directly.
- A floor draining toward the camera shows `window / (1 + slope)` of depth.
- An opening in a coursed wall is bounded by the narrowest pierced course less a pier of one
  wall thickness.
- Geometry below z = 0 is drawn. Cut a submerged wheel with a Cycles holdout plane at z = 0
  sized `max(tiles) + 2*(depth + 1)`, with `is_holdout` on, shadow and indirect visibility off, and
  no `FORGE_` prefix. Re-measure the height row afterwards.
- An eave's front arris is one sight line: a member under it is visible only if
  `y_member + z_member < y_front + z_soffit`. More overhang hides more.
- A stair reads as a diagonal only if it runs in x; a run in +y projects to a vertical strip.

Measure all of this with `--stage occlusion`, never with a band model.

## Sun

The sun shines from due west, so every cast shadow runs due east (0 degrees on screen); changing
the azimuth needs the user's ruling. `forge/sun.py` holds the only copy of each value:
`SUN_AZIMUTH` 0, `SUN_ELEVATION` 51 (body key), `SHADOW_ELEVATION` 51 (reach 1.15 times the
caster's screen height, vanilla's; an asset's `shadow_sun_elevation_deg` replaces it),
`SUN_ANGLE` and `SHADOW_SUN_ANGLE` 1 degree (vanilla's crisp shadow edge). Only `FORGE_Sun`
casts; the shadow pass hides every other light and the fill never casts.

## What the source casts

The rig casts every shadow; the engine sets its strength. The `shadow-source` gate enforces the
first two rules, and `shadow-reach` fails a shadow its frame would cut.

- The source carries no shadow of its own: no ground plane, catcher, painted shadow or opacity.
- Helpers cast nothing; disable a hidden stirrer or proxy for render.
- `model_height` is the tallest point, chimneys and masts included.
- Declare overhang in the brief; past one tile of pad, set `shadow_margins` on that side.
- One shadow frame unless the silhouette visibly changes outside the body.
- Judge the shadow in game beside a vanilla storage tank. Shadow numbers in Lua come from the
  pack's wiring, never hand edits. A corpse or remnant takes its shadow as an ordinary tinted
  layer, not `draw_as_shadow`.

Before handoff, inspect the isolated packed shadow and the registered body composite. A sun stamp
checks lighting parameters, not the delivered layer's shift or orientation; trace a mismatch
through render, packing and placement before changing any light.

## Sun stamp

Every render records the sun that lit each pass (`render-setup.json`, `frame.json`, or a belt or
structure pass's `sun.json`), read from the evaluated `FORGE_Sun`. The packer refuses a pass with
no stamp or one more than 0.001 degrees off `forge/sun.py`, so changing a sun value stops every
older render from packing until it is re-rendered. `sheet.sun_problems(spec, out)` lists stale
passes without packing.

## Calibration

`forge diag calibrate` measures the calibration renders; `tests/test_calibrate.py` checks a
recorded set. Run it and paste the numbers after a change to `contract.py`, `rig.py`, `sun.py`,
`structure.py` or `rotated.py`.

```powershell
forge render calib_tank --stage render
forge render calib_pole --stage render
forge render test_structure --stage structure --structure-cells direction_out:north,direction_out:east --structure-passes base
forge render proto_rotated_solid --stage rotated --rotated-directions 4 --rotated-yaws 0,1 --rotated-passes base
forge diag calibrate
```

| Check | Method | Tolerance |
|---|---|---|
| frame | image size against the contract | exact |
| density | widest row's sub-pixel span over the solid's width | 0.15 px a tile |
| registration | the origin against where the shift puts it | 0.5 px |
| tilt | tank rim-to-front height solved for `cos(t)` | 0.002 |
| shadow angle | `calib_pole` shadow's long axis against 0 degrees | 0.25 degrees |
| shadow reach | pole tip over screen height against vanilla's pole wire shadows | 0.08 |
| shadow count | `calib_tank` connected components | exactly 1 |

`--sun-az`, `--sun-el` and `--shadow-el` override the sun for one sweep; give it its own `--out`.
`forge diag mod-load --build calib-ground --grid` checks the camera's ground against the game's
grid in a graphics launch.

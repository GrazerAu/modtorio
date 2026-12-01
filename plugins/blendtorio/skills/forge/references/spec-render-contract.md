# Render contract

A build declares its footprint, height, margins, views, passes and frames. The engine derives
every frame size, scale, shift, sheet layout, memory cost and line of Lua from that declaration,
and nothing on this page is typed by hand. The code holds the values: `forge/contract.py`,
`views.py`, `sheet.py`, `lua.py`, `budget.py` and `split.py`, with `structure.py` and `rotated.py`
for those classes. `contract.CONTRACT_VERSION` is 4. [projection-contract.md](projection-contract.md)
records how the projection was measured against vanilla.

## Projection

The camera is orthographic and tilted `tilt_deg` (45) from vertical, with no stretch afterwards.
A world point `(x, y, z)` in tiles lands on the camera plane at:

```
u = x
v = y * cos(tilt) + z * sin(tilt)
```

Smaller `y` is nearer the viewer, the bottom of the sprite. `render.pixel_aspect_y` stays 1.0.

The render density is `Projection.ppt` pixels per tile (64), so the Factorio `scale`
is `32 / ppt` (0.5). This is the density vanilla 2.0 ships. A direct render at 64 is about 28%
sharper than a render at 128 halved, differs from it by a mean of 1.5 levels of 255, and costs a
quarter of the texture memory (the control workspace's `docs/evidence/forge-density-2026-10-20`).
Forge renders at 64 directly and never downsamples. A build may declare another `ppt`; that
changes `scale` and every frame size, and nothing else needs changing. A legibility threshold
counts shipped pixels, 32 per tile at zoom 1 (`contract.TILE_PX`), and does not move with `ppt`.

## Building frames

For footprint `(W, D)`, model height `H` and the pass's margins, `contract.geometry(spec, pass)`
derives:

```
mesh passes     u in [-W/2, +W/2], v in [-cos(t) D/2, +cos(t) D/2 + sin(t) H]
shadow pass     the footprint unioned with the footprint swept by sun.ground_offset(H),
                widened by sun.penumbra(H) and contract.SHADOW_FRAME_PAD on every side,
                at z = 0
padded box      the pass's range plus left, right, bottom and top margins
registration    D/2 - cos(t) D/2
centre          the padded box's centre moved to the nearest whole pixel (v from registration)
res_x, res_y    the smallest even counts that hold the padded box about that centre
ortho_scale     res_x / ppt, with sensor_fit HORIZONTAL
shift           (du / ppt, -dv / ppt), du and dv being the centre's whole-pixel offsets
```

The registration term drops the sprite so the foreshortened front ground edge lands on the
footprint's south edge. Because the centre sits on a whole pixel, `shift` is a whole number of
source pixels and every tile edge of the world falls on a pixel edge of the sheet
(`contract.pixel_axis`). The frame is up to three pixels larger than the padded box on each
axis.

Margins default to left and right 0.5, top 1.0 and bottom 0.25 tiles. `shadow_margins` and
`smoke_margins` replace them for those passes. Each pass has its own frame, width, height and
shift, so the shadow's wide frame does not widen the body. The pad holds a caster that
overhangs its footprint, and the packer crops the shadow sheet to its content, keeping the border
check on the uncropped frame. The base, mechanism, glow, tint and
smoke passes share the mesh envelope, so their layers stack pixel for pixel.

[projection-framing.md](projection-framing.md) covers measuring a model's extent and spending
the frame.

## Structure and rotated frames

A `StructureSpec` cell is `frame_tiles` centred on the entity origin. `cell_px` is
`pixel_axis(-w/2, w/2)` on each axis, so `shift` is (0, 0) by construction
([structures-frame.md](structures-frame.md)).

A `RotatedSpec` frame holds the hull's envelope over every yaw (`rotated.hull_envelope`), or
its shadow swept along the sun for the shadow pass. `rotated.frame_for` centres it with
`pixel_axis` and gives one width, height and shift for every direction. `rotated.layout`
derives `line_length` and `lines_per_file` from the direction count and the sheet limit.

`time_frames` above 1 renders every yaw at that many time samples, for a walking `unit` or a
driven `car`. The spec names the loop with `source_action`, an armature action whose last key
repeats its first pose, or `source_frame_range`, inclusive scene frames whose `end + 1` repeats
`start`. `rotated.time_samples` spaces the samples evenly over the period, in subframes when it
does not divide. Every cell shares the pass's one frame and shift, so `hull_tiles`,
`model_height` and `model_floor` must hold every pose; `--stage rotated-geometry` checks the art
at every sample. The renderer turns an unkeyed pivot holding the art, measures the loop's closure
and the ground travel off the planted feet before rendering (`rotated.MOTION`), and refuses a
loop whose pose after the last frame is more than one authoring pixel from the first. A cycle is
authored on the spot; `cycle_travel_tiles` overrides the measured travel.

`cells` maps a pass to the (direction, frame) cells it renders, when a consumer picks cells out
of the sheet rather than shipping it whole, as a character's `running_with_gun` rows pair an aim
with a movement. The packer leaves the others empty in the same layout and refuses a missing
declared cell, the pass's stamp records the set, and `--rotated-directions` and
`--rotated-time-frames` copies render every cell.

An animated sheet ships as `stripes`, one file per stripe from `rotated.stripe_layout`: rows are
directions, columns frames, each page within the sheet limit and each cell within 4096 px
(`SpriteSource` width and height). The engine walks a stripe list frames first, then the next
band of directions; vanilla `car` in Factorio 2.1.24 shows it, a 2-frame body in stripes of
11 directions and a mask from `util.multiplystripes(2, ...)`, which lists each one-frame stripe
twice in a row. `rotated.lua` then holds `<id>_run_animation` for `unit.run_animation` with
`<id>_distance_per_frame` for `distance_per_frame`, and `<id>_animation` for `car.animation`
with `animation_speed` set to frames per tile, the inverse. The `RotatedSprite` form and the
sidecars are not written, because a `RotatedSprite` has no frames. `python
scripts/pack_rotated.py <build> --plan` prints the frames, pages and sprite memory before any
render.

To choose between options for a part the game draws with `apply_runtime_tint`, such as a
character's mask, run `forge diag tint-options` on their rendered frame folders. Each option is a
row of the same cells at the build's declared `scale`, with the player colour blended as the game
draws it. `forge review` shows one candidate and no player colour. A mask's frames must be the
base's size.

## Views

`views.FixedView`, `CardinalViews`, `RotatedViews(count)`, `CustomViews` and
`AxisCardinalViews` declare the views. Each `View` names its output yaw, an optional source
variant and source yaw, its Factorio key and its absent passes. A quarter-turn view swaps the
footprint's width and depth (`views.effective_footprint`). An `EntitySpec` emits Lua for one
view or the complete cardinal set; any other mapping needs `RotatedSpec` or its own emitter.
More than one body direction needs `direction_authorization` naming the approved brief section
or user decision.

## Sheets

A pass's frames pack left to right in rows of `line_length` (8). `contract.check_sheet` refuses,
before rendering:

- a sheet wider or taller than 8192 px (`SHEET_MAX_PX`);
- more than 32 unique frames in a pass without `animation_reason`;
- a multi-row pass whose frame count does not fill its last row, because Factorio reads the
  trailing cells as frames;
- `crop_passes` naming a pass other than mechanism, glow, a tint pass or smoke, and `split_passes`
  naming a pass with fewer than two frames.

`sheet.pack` writes each pass's sheet, `sheet-metadata.json` and `wiring.lua`. It refuses a pass
whose sun stamp differs from `forge/sun.py` ([projection-sun.md](projection-sun.md#sun-stamp)).
Each pass is post-processed for its blend
([compositing.md § Combining the layers](compositing.md#combining-the-layers)). A cropped pass
ships the even-sized union of its frames' content plus 4 pixels.

## Lua

`lua.animation_block` emits `layers` in the order base, the mechanism, glow and smoke passes
declared as layers, then the shadow. Each layer states its own `width`, `height`, `frame_count`,
`scale` and `shift` as `util.by_pixel`. An animated layer states `line_length` and
`animation_speed`. A one-frame layer beside an animated one states `repeat_count` equal to the
longest layer and the animation speed, because the engine runs every layer at the first layer's
speed. [compositing.md § Combining the layers](compositing.md#combining-the-layers) gives each
layer's blend and flags. More than one view emits the four-key form.
`lua.working_visualisations_block` emits the working overlays (mechanism, the lit tints, glow,
the glow tints, then smoke) as separate entries.

## Sprite budget

`budget.estimate` prices every pass before rendering, and `budget.packed_cost` prices what the
packed Lua loads. The provisional calibration `forge/calibration/sprite-budget-v1.json` prices
colour at 1.5 bytes per pixel, the shadow at 0.5 and decoded RGBA at 4.0. A build past 8 MiB
misses the target, past 16 MiB the hard limit and past 24 MiB the redesign limit. The budget is
not enforced (`enforced: false`) until Factorio's atlas diagnostics calibrate it.
[sprite-memory.md](sprite-memory.md) gives the levers that lower the cost.

## Split

`split.split` marks a pixel as moving when a frame differs from frame 0 by more than 12 levels
in a channel (`STRONG`), or by more than 2 (`FLOOR`) within 4 pixels (`NEAR`) of such a change.
Tiles are disjoint rectangles on an 8-pixel grid (`GRID`), each priced at its area times its
unique frames. `tile_rects` starts from the moving pixels' bounding box and keeps making the
straight cut that saves the most pixel-frames, while the cut saves more than one layer of 32 x 32
pixels over 64 frames (`TILE_COST`) and the count is under 32 tiles (`MAX_TILES`). A tile replays
a kept frame for any frame within 4 levels of it (`DEDUPE`), compared premultiplied for a
normal-blend pass. A normal-blend tile overlaps the static layer by a 2-pixel band (`BAND`).

## Loading in game

`forge diag mod-load` (`scripts/ingame/mod_load.py`) packs a build's rendered frames and loads
the wiring in Factorio with graphics. The test mod is the one the wiring's filenames name,
holding the sheets at those paths and `wiring.lua` unchanged under an `assembling-machine`
copied from `assembling-machine-1`. The game runs with its own mod directory and write-data
(`runtime_game.py`), places the building and screenshots it. Any log line naming an error or a
warning is a finding, and the report's `ok` is false. Only the graphics launch loads the
sheets, so a headless load proves nothing about them.

```powershell
forge diag mod-load --build calib_tank [--frames <out-root>] [--out <dir>] [--grid]
```

`--grid` lays the game's one-tile lab checkerboard under the building and outlines its tile
footprint and collision box, so the screenshot shows where the engine's square grid falls on the
sprite. `calib-ground`, a flat 3 x 3 checker slab, measures the camera's ground against that grid
([projection-contract.md](projection-contract.md#the-games-tile-grid-is-square)).

## Calibration

`forge diag calibrate` (`scripts/calibrate.py`) measures the calibration renders and checks
them against this page. `tests/fixtures/calibration` holds a recorded set, alpha only, and
`result.json` what it measured; `tests/test_calibrate.py` checks it.

| Target | Build | Expected |
|---|---|---|
| tank | `calib_tank`, cylinder radius 1 and height 1, rim 1.02 | 256 x 264 px, shift (0, -0.0625) |
| pole | `calib_pole`, box 1 x 1 x 4 | 128 x 292 px base, shift (0, -1.2656) |
| structure north and east | `test_structure` cell `direction_out` | 192 x 192 px, shift (0, 0) |
| rotated yaws 0 and 1 | `proto_rotated_solid` at 4 directions | 352 x 310 px, shift (0, -0.3125) |

| Check | Method | Threshold |
|---|---|---|
| frame | image size against the contract's frame | exact |
| density | widest row's sub-pixel span over the solid's flat-sided width | 0.15 px/tile |
| registration | widest row's centre and the lowest sub-pixel edge against where the contract's shift puts the model origin, a bevel's middle vertex included | 0.5 px |
| tilt | tank height, rim top to body front, solving `h = cos(t) (depth + height) ppt` | 0.002 on cos(t) |
| shadow angle, reach and count | `calib_pole` and `calib_tank` shadows ([projection-sun.md](projection-sun.md#what-calibratepy-checks)) | 0.25 deg, 0.08, exactly 1 |

Sub-pixel edges count the coverage of the anti-aliased pixels beyond the last full one. The
recorded set, rendered on 2026-10-20 at 64 px per tile and 128 samples on the GPU under the
1-degree shadow disc, measures 64.00 to 64.03 px/tile, every origin within 0.03 px, squash
0.70698 (tilt 45.01 deg), shadow angle +0.00 deg and reach 1.14. The density threshold is four
times the worst of those, and a camera one pixel narrower than the 352 px rotated frame reads
0.18 px/tile off; the registration threshold is half a source pixel, since a wrong shift moves
the art by at least one.

```powershell
forge render calib_tank --stage render
forge render calib_pole --stage render
forge render test_structure --stage structure --structure-cells direction_out:north,direction_out:east --structure-passes base
forge render proto_rotated_solid --stage rotated --rotated-directions 4 --rotated-yaws 0,1 --rotated-passes base
forge diag calibrate
```

Run it after a change to `contract.py`, `rig.py`, `sun.py`, `structure.py` or `rotated.py`.

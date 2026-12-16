# Belts and belt structures

Read when: building, rendering, packing or judging a transport belt set, or a structure drawn over
a belt tile (underground entrance, splitter). The maths and vanilla measurements live in the
docstrings of `forge/belt.py` and `forge/structure.py`; this page keeps the rules that cost a
rebuild. Evidence: grep `docs/history/learnings/belts.md`.

## Rendering a belt set

```powershell
forge render <b> --stage belt-geometry          # all 20 rows, no GPU; run before every belt render
forge render <b> --stage belt --belt-rows east  # prove one row cheaply
forge render <b> --stage belt --pack            # render, then pack out/<id>/<id>.png
forge diag belt-run <b> east --tiles 6          # one row down a run
forge diag belt-layout <b> --all                # rows against each other: rings and tees
forge diag belt-vs-vanilla <b>                  # each row beside vanilla's row of the same index
forge verify <b> --set render                   # flow direction and joins, PASS or FAIL per row
```

The build supplies `BELT` (a `BeltSpec`) and `build_belt(bspec, direction)`, rebuilding the art
per row. The model turns and the rig stays put: the sun and camera are fixed in the game world,
and Object-coordinate materials follow the yaw. Everything but camera and resolution comes from
`forge/bl/rig.py`.

## The two constraints buildings never have

1. **Spatial periodicity.** Drawn content repeats with period exactly one tile along flow.
   Anything aperiodic appears in every tile of the run at once. Ambient irregularity belongs in
   terrain decoratives beside the belt, never in the sheet.
2. **Phase lock.** Frame k is frame 0 moved downstream by k/frames of one period. Every belt of a
   prototype is on the same frame each tick, so continuity down a run is a geometry guarantee.
   Every drawn water surface, start and end patches included, takes the one global phase driver.

Wrap the flow axis onto a circle of circumference `period` (which divides one tile) before
sampling any 3D texture, and **subtract** the phase before the wrap; an added phase runs the flow
backwards and nothing static can show it. Measure flow with `forge verify <b> --set render`, never
an inline script: a mask including geometry-pinned water reads a correct row as stationary.

- Vanilla's yellow belt moves its art half a tile per 16-frame cycle, so `periods_per_tile = 2`
  gives yellow-belt speed. Re-measure for faster tiers (32 frames). Apparent speed is bought only
  with the spatial period.
- A short period makes a nameable motif read as a stamp. Use thin contours of a noise field, a
  dozen threads per period, not a cell structure. Judge a repeat on the multi-tile run at final
  contrast.
- Sweeps need an arc-length UV `(x, s)` along the profile polyline; object coordinates smear
  every wall. Put the UV wrap quad underneath, and assert the v-range against the perimeter.
- Texture curves on normalised path position, not true length; they then run 21% slower, as
  vanilla's do.
- Match vanilla's tail, not its percentiles: its water's bright cyan sits in about 1% of pixels.
  Measure p99 to p99.9 and the fraction above a threshold.
- Nothing below one shipped pixel exists. Two masks multiplied peak at 1 only where both peak;
  re-map the product.
- Belts sit about 60 points below buildings at p95, a ceiling read from the project's belt band.
  A belt has no massing to buy darks: scale the whole colour family down, then raise the darks.

## What the sheet means to the engine

- `belt.BELT_DIRECTIONS` is the prototype's default index order; `pack_belt` takes the row from
  the direction name. The set has four straights, eight curves and eight starts and ends.
- **The cell is one tile of content.** Factorio draws the cell once per belt tile.
  `forge.sheet.pack_belt` refuses content past the budget: shorten the sweep, never widen it.
- **`A_to_B` joins the midpoints of edges A and B and flows A to B**, named for the edges, not
  the neighbour: a turn north from the west is `west_to_north`.
- **Start and end rows are patches**, a 0.22 to 0.34 tile strip drawn on the endings layer over
  the straight. `ending_D` belongs to a belt flowing D; `starting_D` to one flowing opposite D.
  Both anchor on the tile outside the run, hugging the edge shared with it
  (`forge.belt.seam_edges`). Build a patch as a slice of the straight it lies on.
- Tiles draw north to south, then west to east, each belt before the patch anchored there. A
  build moving a start row onto its run declares `BeltSpec.start_bands`; the packer clips it and
  packs `<id>-structure-starts.png` for the underground and splitter (`forge.belt.structure_spec`).
- A side-loading belt draws its `ending_*` patch over the main line; it is the only art a tee
  gets, and the lever for a rimmed form.
- Vertical and horizontal rows read differently (`u = x`). Do not equalise them.
- Re-probe anchors with opaque coloured bars painted into a deployed sheet and an in-game capture;
  restore the sheet and check its hash.

## The baked shadow

The set has no shadow layer, so the shadow pass composites under the base at pack time, one
frame per row when the caster is static. Clip it to the entity's own square `ppt x ppt` tile: an
entity may only darken its own tile. `ending_*` rows take no shadow pass (`forge.belt.takes_shadow`).
Exclude a see-through surface at ground level from the shadow pass (`ob.visible_shadow = False`).
**A dark artefact that survives a geometry change is the shadow until proven otherwise**: run
`forge diag belt-layout <b> --no-shadow` before another geometry fix.

## Building the solid

- **One cross-section, frozen in the brief.** Straights, curves, patches and every joining
  structure present `belt.CrossSection` at each boundary; assert it in the build.
- **Extend, then clip.** Sweep about 0.25 tiles past each seam edge; `forge.sheet.clip_belt_to_band`
  clips the frame back, following `forge.belt.seam_lift` (and `CrossSection.water_z` for water).
  An `ending_*` row keeps `forge.belt.seam_overlap` pixels past its seam; `BeltSpec.ending_reach`
  extends it. Never cap the sweep on a belt tile: a cap is a face on every north-south boundary.
- **The ground is square.** The engine steps a north neighbour a full tile of screen height.
  `forge.belt.ground_stretch` stretches art by `1/cos(tilt)` along y under a parent empty. A gate
  that shares the artefact's own assumption is not a gate.
- **A section wider than one tile cannot turn intact**: the turn radius is at most 0.5. Fit the
  inner bank outboard of the crest only, ramp the limit with `sin^2`, never clamp, and relax it
  past the full section at the seam (`_arc_relax`, `_cap_relax`). Clamp the arris bevel
  (`clamp_overlap=True`). Measure the handoff at the crest.
- **Ends**: a face sloped along flow is dark on half the rows. Close the dam abruptly (about 0.16
  tiles), take the shape change in plan with one 45-degree mitre plane, build the block as a shell
  with explicit normals, and give the ending patch only the moving surface at the straight's water
  width. Judge an end row at a line end and at a side-load; drop an end's lip to about half the
  crest so the line reads finished.
- **Toe at z = 0**: every pixel below ground draws, so the outer face equals the visible inner
  one. Keep the sole as wide as the bed.
- **Profile creases follow the process**: round every corner of a moulded or cast section, but
  give dressed stone or plate a quarter-pixel arris break instead. A second form keeps the frozen
  anchor points (toe, crest height and offset, bed, sole).

## Judge the run

`forge diag belt-run` composites one cell down a run; `belt-layout --all` lays rows on the grid in
two closed rings and four tees (a fourth entry element of `1` draws on the endings layer).
`forge verify <b> --set render` reads joins off the packed sheet and fails a ground patch over an
eighth of a tile or a join step above `BeltSpec.join_step_max`; without a ceiling the step is
NOT-ENFORCED. Set the ceiling from the build's own measured joins (vanilla 1.39 to 1.43). Before
handoff, look in game at a scene holding every join: free ends each way, starts beside a passing
belt, tees, both rings, splitters and undergrounds each way with nothing feeding them.

Step whole tiles in any composite, and measure a suspected seam as the Fourier amplitude at the
tile frequency before changing geometry.

## Showing the set to a human

`forge diag belt-layout <b> mockup --gif --zoom 2` animates every configuration at shipped size,
upscaled by nearest neighbour; it is not a gate. It keeps one palette for the whole loop and uses
`tee_full`. GIF delays round to hundredths, so never read speed off the GIF.

## Structures over a belt tile

`forge/structure.py`: a build supplies `STRUCTURE` (a `StructureSpec`), `SPEC` for the rig, and
`build_structure(sspec, direction, variant)`; `library/calibration/builds/test-structure.py` is
the fixture. Stages: `--stage structure-geometry` (no GPU), `--stage structure
--structure-cells direction_out:north`, `--stage structure --pack`.

- **The frame is fixed**: `frame_tiles` centred on the origin, so `shift = 0` and
  `scale = TILE_PX / ppt`. The geometry stage fails content outside the cell; `pack_structure`
  refuses a cell whose content or shadow reaches the border.
- **The shadow sizes the frame**: `frame_half_width >= x_max + 0.810 * z_max` plus penumbra.
  Vanilla's 3.0-tile cell holds about 1.0 tile of height. Widen the cell; the geometry stage does
  not see the shadow.
- Vanilla pixels convert to tiles by dividing by 64 (`structure.tiles_from_vanilla`); splitter
  extents live in `structure.SPLITTER_VANILLA`.
- **Sprite4Way** (underground): one sheet, columns N, E, S, W, rows `direction_out`,
  `direction_in`, `direction_out_side_loading`, `direction_in_side_loading`; one frame.
  **Animation4Way** (splitter): one PNG per facing, `structure_patch` on east and west only.

### The `out` rows are read at the opposite column

`direction_in` rows are read at the entity's facing D; `direction_out` rows at opposite(D).
`structure.sheet_direction` owns the mapping and `cell_origin` applies it: a cell renders for the
facing it names and is placed in the mirrored column. An Animation4Way is never mirrored. It was
measured with one opaque colour per cell in a deployed sheet.

### Footprint, rotation and the aperture

- Art stays inside the footprint on every edge, outer faces vertical. Content crosses only a
  connection edge that presents identical content (wing-wall stubs, a gate surround). Corner
  pylons inset inside their own footprint.
- The model turns by `structure.yaw_for(direction)`; the rig does not. No ground squash.
- `aperture_intrusions` boxes quote the displaced solid; assert again on the evaluated mesh. A
  wall closing the buried end stops above `aperture_top`.
- A directional roof mark lies in the roof plane: a bold arrow, head about 0.35 tiles wide.

### Splitters

- Size each facing's frame (`direction_tiles`): east and west need height, since depth buys
  screen height (`v = 0.707 * (y + z)`).
- `structure_patch` takes no shadow (`structure.passes_for`) and is the tall part of the same
  model, built from `PATCH_Z` on the plan the batter has reached there.
- Two lanes leave a 0.170-tile shared bank: use a bridge pier, never a narrower entity.
- Meet the belt with a wing-wall stub of the frozen section, banks only, exempt from the aperture
  gate with its own assert.
- Cover the near lane with full-height members, not a bigger canopy; record the hidden water as a
  non-goal. Use a small AO probe (0.09 tiles) under a roof.

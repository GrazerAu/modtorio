# Materials

Read when: choosing, authoring, texturing, toning or weathering a material, or changing a family
shader group.

## Choose the source

1. Search the project and Core with `forge find "<surface>" --build <build>`. Project
   overrides win. Append with `forge library append --project <project> --material
   <class>.<variant>`. Add `--moving` for a moving part. Build a project library from
   `materials.toml` or the existing `_shared/materials.py` with
   `forge library build-materials <project>`.
2. For a missing surface, use an owner-generated or licensed CC0 or CC BY set in
   `<content>/textures/<set>/`. Keep its attribution with the textures.
3. Use procedural treatments for emission, deposits and surfaces no photograph fits.
   Engine TOML materials in `forge/materials/` serve calibration, tests and projects
   without a library. Every route still needs to pass `plain_parts`.

A family's shared material, such as a project's fired brick, stays that family's route.

## Photo texture sets

- The owner approved online CC0 and CC BY sets in advance; download without asking. Refuse
  CC BY-SA, CC BY-NC and anything whose licence cannot be established. A CC BY credit travels
  with the consumer mod's shipped attribution.
- Every set, used or rejected, gets a row in `<content>/textures/ATTRIBUTION.md`: source, URL and
  licence. Files are `<set>_diff_1k.jpg`, `<set>_rough_1k.jpg` and `<set>_disp_1k.jpg`, committed
  with the content and never packed into a `.blend`.
- Wire colour, roughness and height through a Bump node (strength about 0.3 to 0.5, distance
  0.02). Do not use normal maps.
- Retarget the colour: multiply by `target_albedo / mean` per channel, with the map's mean taken in
  linear light. Shortlist sets with a `G/R` gain at or below 1, then look at the retargeted
  render: a set redder than its target turns green in its bright pixels.
- Set `rough_mul` so the roughness map's mean lands where the build authored it; on a matte tier
  a glossier set brightens the surface with no colour change.

| Mapping | Use |
|---|---|
| Box projection (`mat.pbr`) | no grain direction; rotate the Mapping only about Z |
| Per-member UVs (`bm.uv_member`, `mat.pbr_uv`) | straight members with grain; measure each member's axis |
| Sweep UVs (`bm.loft_shells(uv_scale=...)`) | lofted tubes on a curving path; `pbr_uv(rot_z=)` turns the image |

### Sweep UVs

Sweep UVs are read off the ring stack: `v` along the sweep and `u` round the circumference, both
in repeats per tile of arclength, so a taper converges the image with the member. Two measured
limits are deliberate (`forge/texturing.py:sweep_uvs` holds the numbers): density along a bend
is only approximately uniform (0.58 to 0.88 against an authored 0.70), because per-edge arclength
breaks iso-v rings and spreads face area 97 times; and `u` is folded, mirroring the image across
two lines instead of leaving a seam at the closing edge. Snapping the perimeter to whole repeats
instead breaches the frequency ceiling tenfold at thin tips.

## Frequency ceiling

One shipped pixel is 0.031 tiles (32 px a tile after the 0.5 scale). A feature needs about two,
so every repeating pattern (noise, cells, decals, tiles, mosaics) stays under about 16 cells per
tile. Space neighbouring tone steps so each survives the downsample. Drive visible relief from a
coarse octave (`surface()`'s `meso`), never `micro`, which serves roughness only. Fewer, bigger,
deeper beats finer. Judge a pattern on a game-size board, with the player's colour applied to a
tinted part (`forge diag tint-options`).

Cells are for laid or piled units. A surface that is one body (melt, crust, slag, ore heap, ash,
water) gets noise contours, flow-shaped patches and relief, never a seam network. Stone that is
coursed and stone that is piled are different materials. Get variation inside one material, not
by scattering materials across blocks.

## Coatings

Whitewash, paint, render, tar and slip are a patch mask over the body material, never its base
colour (`mat.mud_plaster(wash_color=, wash=)` is the worked example).

- Threshold a warped coarse Voronoi per cell so coated runs end on cell walls; keep the mix under
  1 so the body shows through.
- Size the cells by the smallest member the material lands on, so each carries two or three
  islands. Keep repair patches finer than the coating mask.
- Author the coat 1.5 to 1.8 times the body's luminance with a narrow flake edge; a hue step alone
  reads as a damp stain.
- Gate it at the wall head (`wash_head=`); a coping or kerb takes 0.6 to 0.7 of the wall's wash
  unless it is meant to be the highlight.

Paint is a coating, never a wear layer: keep the body's library material and finish role under it.

## Tone and albedo

- On a matte tier the sheen is the midtone: set dielectrics' specular to 0.05 to 0.2
  (`forge.bl.mat.matte`) before sweeping albedo. Glaze, faience, wet clay, varnish and metal keep
  theirs.
- A convex matte mass gets no contrast from the rig: author the range into the material.
- Metal specular needs something bright to reflect; check the light before changing roughness.
- Solve an albedo against a measurement and take the ratio in linear light:

  ```python
  lin = ((srgb / 255 + 0.055) / 1.055) ** 2.4
  new = old * (lin_target / lin_measured)
  ```

- A grime or stain target colour is the material's floor: it must be darker than the body.
- Register a procedural pitch to the geometry it names (`datum / n`, asserted). Lying and standing
  boards are two materials, because `along` sets the axis boards are counted across.
- A cavity colour lands only on dark pixels, so it is the cheapest place for a second hue
  (`mat.metal(cavity_color=)`, `mat.timber(silver_color=)`).

## An edge effect is a ratio

Pointiness terms land on convex arrises, so a member a few shipped pixels thick is all edge.
Author `weather` at about 1.35 times the base (2.5 invents an edge) and drop `wear` toward zero
under about 4 shipped px. Texture separates before value: a region meant as a variant of another
matches its relief and mask strengths and steps only tone.

## Liquids and grime

- A process liquid is opaque, takes its load's colour at or below the walls round it, and is white
  only where it strikes. Clear or mirror-bright process water fails.
- Every surface carries the dirt its use and weather leave, placed by cause: streaks under
  copings and spouts, dust at the foot, wet staining under falls, a waterline, splash round
  vessels, tracks at doors. A clean surface fails, as does dirt with no cause.
- Weather a machine by part: give each part a finish role (machined, painted, rusted, flaking,
  dark) and step neighbours apart in value first. Parts of a turning assembly that swap places
  carry no per-part variation.

## Wear by cause

A library material carries its wear inside its family group (`FORGE_Metal`, `FORGE_Timber` and
others in `forge/bl/materials/`; layers in `forge/materials/schema/layers.toml`). A build models
real lips, seams and edges and places `SRC_<KIND>_<name>` empties where a cause is (`SOOT`,
`HEAT`, `PATINA`, `LEAK`, `SWEAT`). Noise only breaks a mask's edge; no stain ends on a straight
line. Ground clutter fits inside the footprint (`forge.bl.parts.ground.deposit(limit=)`). Dust
caked on a moving part is `forge.bl.parts.coat.shell_on` with `coat.cover_alpha`, never a
Transparent BSDF.

For Core lookup and project overrides, use the model-library reference in the skill index.

Each effect has a finish recipe (`forge find --recipes search "<effect>"`), starting with
`finish-library-material`: edge wear, tarnish, grime and dust, rust, water, verdigris, soot and
heat tint. Bare metal, heat tint and thin tarnish are metallic 1; thick tarnish (lead, iron,
steel), patina, grime, soot and dust are metallic 0. Builds on the legacy `FORGE_WornMetal` group
follow the `technique-machine-grime` recipe.

## Adding or revising a material

Answer these eight checks before adding a library finish or revising an existing one:

1. **Family and tier role:** Pick a `FORGE_*` family group (`metal`, `brick`, `masonry`, `timber`,
   `ceramic`, `plaster`, `glass`, `fibre`) — explain why if none fits. Check tier rules and banned
   hues or effects (e.g. no grey primary, no verdigris on project copper).
2. **Clean base and forming relief:** Set linear `Bare Color`, strict `Metallic` (`0.0` or `1.0`),
   `Roughness` range, dielectric `Specular IOR` (`0.05`–`0.20` for matte), and forming relief
   (sand-cast, hammered, turned, sawn, fired clay) under the 16 cells/tile ceiling.
3. **Oxidation and ageing film:** Decide whether tarnish or scale is thin and metallic or thick
   and matte (`tarnish_metallic` per § Wear by cause above).
4. **Edge, contact and coating wear:** Define how exposed convex edges read (rubbed metal,
   restrained dark gunmetal, sun-silvered wood, dark oiled grip, or a chipped paint/glaze coating
   revealing a substrate). Check `Edge Color` and `Bevel Radius` on thin members (`< 0.10` tiles)
   so narrow bands, bolts and rims do not turn solid `Edge Color`.
5. **Cause-driven responses (`SRC_*` empties):** Specify reactions to `HEAT` (tint, scale or scorch,
   plus drying water/patina), `SOOT` (matte carbon), and `PATINA` / `LEAK` / `SWEAT` (rust,
   verdigris, carbonate, salt bloom, damp darkening — or explicitly `0`).
6. **Gravity and operational grime:** Set AO cavity darkening, overhang runs (`shelter="ray"`),
   upward-facing dust/settled soot, ground splash (`Dirt Height`), and any oil/grease or tar layer.
7. **Animation and per-part reuse:** Give anything that moves or bends the moving version
   (`finish-certified`) and confirm which hooks the model supplies (`anchor_objects`, `forge_tone_offset` /
   `forge_tarnish_offset` / `forge_patina_offset`, `forge_clean`, `Grain` UV, `owner_bare`).
8. **Game-size proof:** Verify every active layer reads at 32 and 64 px/tile beside vanilla peers
   within the tonal band, with `wear_*` AOV masks confirming placement.

## Checking it

- At the finish checkpoint, render the saved candidate at game size beside the vanilla peers
  (`forge diag context <build>`), plus a wear-disabled image from a disposable copy with only the
  requested layers changed.
- Inspect the final reduced pixels in the expected wear regions. Fine noise lost at game size
  does not count.
- When a layer is missing, check its mask and shader connection in a disposable render and tell
  an absent connection from wear too weak to read. Fix the source cause; never save diagnostics
  over a candidate or master.

## Family groups

- Each family has one node group, `FORGE_<Family>`; `materials.group(family)` reuses it while its
  `forge_family` tag holds, and a rebuild keeps the interface. A look is socket values from
  `forge/materials/<id>.toml`; `materials.get(id, name, **overrides)` makes a named variant.
- Per-part data the groups read: `forge_anchor` and `forge_top` (`anchor_objects`),
  `forge_tone_offset` and the tarnish, patina, sweat and weather offsets (`set_part_offsets`),
  `forge_clean`, `forge_island`, and Object Info Random times `Per Part`.
- Wear masks feed `wear_<mask>` AOVs only when added to a disposable copy's view layer; the finish
  check counts a world-reading AOV as an unbaked path.
- Change a group behind its switches (`family`, `shelter`, `grime`, `masks`; `legacy` for timber)
  and compare node and link dumps of the legacy groups before and after. A new socket reads 0 on
  existing materials; a new mask needs schema `masks` and `layers` rows, a group output and a
  `LAYERS` row in `tests/test_materials_placement.py`. Run that test,
  `tests/test_materials_families.py` and `tests/test_materials_schema.py`.

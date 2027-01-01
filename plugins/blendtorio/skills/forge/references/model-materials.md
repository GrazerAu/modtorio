# Materials and weathering

Read when: picking a material, setting up photo textures, adding paint or wear, tuning brightness,
or editing an engine material group.

## Pick the right material source

Follow this order so buildings across a project share the same look:

1. **Project or Core library first.** Search with `forge find "<surface>" --build <build>` (project
   overrides beat Core defaults). Pull a material into Blender with
   `forge library append --project <project> --material <class>.<variant>`, adding `--moving` for
   any part that moves or bends. Rebuild a project's library from `materials.toml` or
   `_shared/materials.py` with `forge library build-materials <project>`. For Core lookup and
   project overrides, see `model-library.md`.
2. **Licensed photo textures for missing surfaces.** Use an owner-made texture or a CC0 / CC BY
   set stored under `<content>/textures/<set>/` with its attribution recorded.
3. **Procedural materials when photos do not fit.** Use procedural shaders for glowing parts,
   mineral deposits, or surfaces a photograph cannot match. Engine TOML materials in
   `forge/materials/` are for calibration, tests, and projects that do not have a library yet.

Every route still has to pass `plain_parts`. If a building family already uses one shared material
(such as a project's fired brick), keep using that family's route.

## Photo texture sets

- **Licences:** You may download CC0 and CC BY texture sets without asking first. Never use
  CC BY-SA, CC BY-NC, or textures with an unclear licence. Any CC BY credit must travel into the
  consumer mod's shipped attribution.
- **File layout and tracking:** Add a row in `<content>/textures/ATTRIBUTION.md` for every set
  you try (used or rejected) with its source, URL, and licence. Store files as `<set>_diff_1k.jpg`,
  `<set>_rough_1k.jpg`, and `<set>_disp_1k.jpg`, committed in the content repo. Pack them into a
  building or item candidate before review, never into a library asset.
- **Wiring:** Connect colour, roughness, and height through a Bump node (strength around `0.3` to
  `0.5`, distance `0.02`). Do not use normal maps.
- **Matching target colour:** Multiply the texture by `target_albedo / mean` per channel, using
  linear light for the map's mean. Pick candidate sets whose green-to-red (`G/R`) gain is `1` or
  less, then check a test render: a texture redder than its target turns greenish in bright areas.
- **Matching roughness:** Set `rough_mul` so the map's average roughness matches what the build
  needs. On a matte tier, a glossier map makes the surface look brighter even when its colour has
  not changed.

| UV mapping method | When to use it |
|---|---|
| Box projection (`mat.pbr`) | Surfaces with no grain direction; rotate the Mapping node around Z only |
| Per-member UVs (`bm.uv_member`, `mat.pbr_uv`) | Straight pieces with grain (planks, beams); measure each piece's own axis |
| Sweep UVs (`bm.loft_shells(uv_scale=...)`) | Curved lofted tubes; rotate the image with `pbr_uv(rot_z=)` |

### Sweep UVs

Sweep UVs follow the lofted ring stack: `v` runs along the path and `u` wraps around the tube,
both measured in repeats per tile of length so textures narrow naturally along a taper. Two
limitations are intentional (exact numbers live in `forge/texturing.py:sweep_uvs`):

- Texture density along a bend is only roughly even (`0.58` to `0.88` against an authored
  `0.70`), because exact per-edge length breaks ring alignment and spreads face UV area 97×.
- `u` folds back across two mirror lines instead of leaving a hard seam. Forcing whole repeats
  around the circumference breaks the frequency ceiling tenfold at thin tips.

## Frequency ceiling

At default Factorio zoom (`scale = 0.5`), one shipped pixel is `0.031` tiles (`32 px` per tile).
A detail needs about two pixels to read cleanly, so keep every repeating pattern (noise, stone
cells, decals, tiles, mosaics) **under ~16 cells per tile**. Space brightness steps far enough
apart to survive downsampling.

- Drive visible bump/relief from a coarse layer (`surface()`'s `meso`), never from `micro`
  (keep `micro` for roughness variation only). Fewer, bigger, deeper shapes beat fine noise.
- Check patterns at game size, and preview player-tinted surfaces with `forge diag tint-options`.
- Use cell/seam patterns only for laid or stacked units (bricks, flagstones, tiles). Continuous
  surfaces (molten metal, crust, slag, ore heaps, ash, water) should use soft noise contours and
  flow patches, not grid seams. Coursed stone and piled rubble are two separate materials. Build
  variation inside one material instead of assigning random materials to individual blocks.

## Coatings

Treat whitewash, paint, plaster render, tar, and slip as a **patchy layer over the base material**,
never as a flat base colour (see `mat.mud_plaster(wash_color=, wash=)` for a worked example):

- Threshold a warped coarse Voronoi pattern per cell so coated patches stop cleanly at cell edges,
  and keep the mix below `1` so the base material shows through.
- Size the pattern to the smallest part carrying it so each part gets two or three coated patches.
  Make repair patches smaller than the main coat.
- Make the coating `1.5` to `1.8` times brighter than the base with a crisp flaking edge; changing
  hue alone just looks like a damp stain.
- Stop wall coatings at the top of the wall (`wash_head=`). Give copings and kerbs `0.6` to `0.7`
  of the wall's wash unless they are meant to stand out as highlights.

Paint is always a coating, never a wear layer: keep the underlying library material and finish role
underneath it.

## Tone and albedo

- **Keep matte materials matte:** On a matte tier, shiny highlights lift the midtones too much.
  Lower dielectric specular to `0.05`–`0.2` (`forge.bl.mat.matte`) before adjusting base colour.
  Glaze, faience, wet clay, varnish, and bare metal keep their normal specular.
- **Build contrast into convex matte shapes:** The standard light rig gives very little shading
  contrast across a rounded matte mass, so paint the dark-to-light range into the material itself.
- **Check reflections on metal:** Bright metal needs something bright to reflect; inspect the
  lighting before dropping roughness.
- **Adjust albedo in linear light** when matching a measured target:

  ```python
  lin = ((srgb / 255 + 0.055) / 1.055) ** 2.4
  new = old * (lin_target / lin_measured)
  ```

- **Keep grime darker than the base:** Any dirt or stain colour acts as the material's dark floor
  and must sit darker than the clean surface.
- **Align procedural repeats to geometry:** Tie procedural board or course pitch to the actual
  size (`datum / n`, checked with an assertion). Horizontal and vertical boards need two separate
  materials because `along` sets the axis boards are counted across.
- **Add a subtle second hue in cavities:** Cavity colour affects only dark pixels, making it the
  cheapest way to add colour richness (`mat.metal(cavity_color=)`, `mat.timber(silver_color=)`).

## Keep edge wear subtle on thin parts

Convex edge masks (like Pointiness or Bevel edge detection) trigger across the entire width of any
part that is only a few shipped pixels thick, turning thin rims and bolts solid highlight colour.

- Keep `weather` edge lift around `1.35×` the base value (`2.5×` invents fake bright borders).
- Dial `wear` down toward `0` on parts narrower than about `4` shipped pixels.
- Texture separates parts faster than brightness: if one region is meant to read as a variant of
  another, keep the same relief and mask strengths and shift only tone.

## Liquids and grime

- **Process liquids must look opaque and grounded:** Match the liquid to its load's colour at or
  below the brightness of the surrounding walls, with white foam only where liquid strikes.
  Clear or mirror-bright process water fails review.
- **Place dirt where a real cause puts it:** Add drip streaks under ledges and spouts, dust at the
  base, damp stains under spills, waterlines, splashes around tanks, and worn tracks at doorways.
  A spotless surface fails, and random noise with no cause fails too.
- **Separate machine parts by finish role:** Give neighbouring parts clear roles (machined, painted,
  rusted, flaking, dark) and step them apart in brightness before adding wear. Parts in a rotating
  assembly that trade places during a loop must not carry per-part random variation, or the loop
  will pop.

## Wear by cause

Engine library materials keep all wear layers inside one shared family node group (`FORGE_Metal`,
`FORGE_Timber`, and the other families in `forge/bl/materials/`; layer rules live in
`forge/materials/schema/layers.toml`). Model real lips, seams, and bevels, then place
`SRC_<KIND>_<name>` empties (scaled to the shape of the affected area) where each cause acts
(`SOOT`, `HEAT`, `PATINA`, `LEAK`, `SWEAT`). Use noise only to break up mask edges — never leave
a stain ending on a straight line.

- Keep ground clutter inside the building's footprint (`forge.bl.parts.ground.deposit(limit=)`).
- Build dust caked onto a moving part with `forge.bl.parts.coat.shell_on` and `coat.cover_alpha`,
  never with a Transparent BSDF.
- Look up individual effect recipes with `forge find --recipes search "<effect>"`, starting with
  `finish-library-material` (edge wear, tarnish, grime and dust, rust, water, verdigris, soot,
  heat tint).
- **Metallic rule:** Bare metal, heat tint, and thin tarnish stay `Metallic = 1`. Thick tarnish
  (lead, iron, steel), patina, grime, soot, and dust are `Metallic = 0`.
- Legacy builds on `FORGE_WornMetal` follow the `technique-machine-grime` recipe.

## Adding or revising a material

Check all eight items before adding a new library finish or changing an existing one:

1. **Family and tier rules:** Pick a `FORGE_*` family (`metal`, `brick`, `masonry`, `timber`,
   `ceramic`, `plaster`, `glass`, `fibre`), or explain why none fits. Check project tier rules and
   banned hues or effects (for example, no grey primary or no verdigris on project copper).
2. **Base surface and relief:** Set linear `Bare Color`, strict `Metallic` (`0.0` or `1.0`),
   `Roughness` range, matte dielectric `Specular IOR` (`0.05`–`0.20`), and forming texture
   (sand-cast, hammered, turned, sawn, fired clay) under the 16 cells/tile ceiling.
3. **Oxidation and tarnish:** Decide whether the ageing film is thin and metallic or thick and
   matte (`tarnish_metallic`, following `## Wear by cause`).
4. **Edges and coatings:** Define how exposed corners wear (rubbed bare metal, dark gunmetal,
   sun-silvered wood, oiled grip, or chipped paint/glaze showing the material underneath). Test
   `Edge Color` and `Bevel Radius` on thin parts (`< 0.10` tiles) so narrow bands, rims, and bolts
   do not turn solid `Edge Color`.
5. **Cause empties (`SRC_*`):** Set how the material reacts to `HEAT` (tint, scale, or scorch,
   plus drying water/patina), `SOOT` (matte carbon), and `PATINA` / `LEAK` / `SWEAT` (rust,
   verdigris, carbonate, salt bloom, damp darkening — or `0` if none).
6. **Gravity and operational grime:** Set crevice AO darkening, overhang drip runs
   (`shelter="ray"`), settled dust/soot on top faces, ground splash (`Dirt Height`), and any
   oil, grease, or tar layer.
7. **Moving parts and object properties:** Give every moving or bending part a `--moving` finish
   (`finish-certified`) and confirm the model provides any hooks the finish expects
   (`anchor_objects`, `forge_tone_offset`, `forge_tarnish_offset`, `forge_patina_offset`,
   `forge_clean`, `Grain` UV, `owner_bare`).
8. **Game-size check:** Confirm every active wear layer is visible at `32` and `64 px/tile` beside
   vanilla peers within the project tonal band, using `wear_*` AOV masks to verify placement.

## Checking it

- At the finish checkpoint, render the saved candidate at game size beside vanilla peers
  (`forge diag context <build>`), plus a comparison render from a disposable copy with only the
  requested wear layers turned off.
- Judge the final game-size pixels where wear should appear. Fine grain that disappears at game
  size does not count.
- If a wear layer does not show up, inspect its mask and shader wiring in a disposable render so
  you can tell a broken link from wear that is simply too faint. Fix the real cause, and never save
  diagnostic changes over a candidate or master.

## Family groups

Internal setup for engine shader groups and per-object custom properties:

- Each family shares one node group (`FORGE_<Family>`). `materials.group(family)` reuses the group
  while its `forge_family` tag matches, and rebuilding keeps its socket interface. Individual looks
  come from `forge/materials/<id>.toml`, and `materials.get(id, name, **overrides)` creates a
  named variant.
- **Per-object custom properties** (use only the properties that match the material's family):
  - All `FORGE_*` families: `forge_anchor` and `forge_top` (written by `anchor_objects`).
  - Metal (`FORGE_Metal`) and added surface layers (`layers=`): `forge_clean` (`0` to `1`, lowers wear).
  - Metal (`FORGE_Metal`): `forge_tone_offset`, `forge_tarnish_offset`, `forge_patina_offset`,
    `forge_sweat_offset` (`set_part_offsets`), and Object Info Random multiplied by `Per Part`.
  - Timber (`FORGE_Timber`): `forge_tone_offset`, `forge_weather_offset`, and `forge_island`.
  - Project libraries may add their own custom properties; check the project's `STYLE.md`.
- Wear masks output to `wear_<mask>` AOVs only when you add those AOVs to a disposable copy's view
  layer — leaving a world-reading AOV active fails the moving-finish check.
- When changing a family group, gate new behaviour behind its switches (`family`, `shelter`,
  `grime`, `masks`; `legacy` for timber) and diff node/link dumps of legacy groups before and after.
  A new socket reads `0` on materials already using the group, so set its intended value there; any
  new mask needs `masks` and `layers` entries in the schema, a group output, and a `LAYERS` row in
  `tests/test_materials_placement.py`.
  Run `tests/test_materials_placement.py`, `tests/test_materials_families.py`, and
  `tests/test_materials_schema.py`.

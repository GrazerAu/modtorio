# Ore patch sheets

Read when: modelling, rendering or packing an 8x8 placed ore resource sheet, or a rock or outcrop
built to match one.

Follow the 8x8 Factorio resource sheet layout: 8 richness stages down (row 0 richest, row 7
sparsest), 8 natural variations across, 0-alpha 1 px outer cell borders, off-centre row-local
variation with no vertical layout columns, depleted rows breaking into 2 to 5 separated
fragments, and stage-0 checks scoped to row 0 (16 to 24% semi-alpha for gritty ores, lower for
slab ores such as calcite at 8.3%, and 18 to 30% opaque cell spread). Compare the packed ripple of
rows 0 to 3 with vanilla iron and copper measured with the same tool and ground: the column and
row swing, over eighths of a tile, of brightness, bare ground and any accent mineral's share on
the expected packed tile. Report an accent's mean share beside its swing. For a resource that
autoplaces, inspect a generated map with the candidate sheet and its `stage_counts`.

## The resource class

`forge new <id> --class resource` writes the bundle: brief, `review.json` (`asset_class`
`resource`), an adapter declaring `RESOURCE = ResourceSpec(...)` pinned to its master, and a
template master holding a `Clusters` collection of hero pieces and a `Grid` collection of 64
`Cell_s<st>v<vr>` collections, each with a `cell_origin.s<st>v<vr>` empty at its centre.

The spec declares only id, mod, source and the packing colours: `ground_rgb`, `shadow_rgb`, the
grit palette, an optional `accent`, `row_grit`, `settle_rows`, the soft knee and `fit_pad`. The
camera, cell size, sheet layout and Lua are the engine's (`forge/resource.py`).

```powershell
forge render <id> --stage resource-geometry   # layout check and the Clusters proof board
forge render <id> --stage resource            # 64 isolated cells, then the packed sheet
python -m forge.ore_metrics <sheet.png> --rows 0,1,2,3 --ground R,G,B   # packed ripple, beside vanilla
```

- **Axes**: rows are richness stages `st` (row 0 richest), Factorio's `variation_count`; columns
  are natural variations `vr`, its `frame_count`. `stage_counts` belong to the consumer prototype.
- **Pixels**: a cell covers 2x2 tiles, rendered at 256 px into a 2048 px master and shipped at
  1024 px, `size = 128`, `scale = 0.5`, no `hr_version`.
- **Rendering** (`forge/bl/resource_render.py`): the standard rig lights the scene once; the
  camera, fill and shadow-catcher ground move to each cell origin. Every other cell and Clusters
  are hidden from render while one renders; on a 940-object build that was about four times
  faster. Keep each cell in its own collection for that to work.
- **Packing** (`scripts/pack_resource.py`, system Python, run by the stage): fit each cell inside
  an 8 px margin, warm the catcher's black shadow to `shadow_rgb`, soft-knee the hottest flashes,
  settle each dense row so a packed patch is even, add a grit skirt at each deposit's foot, clear
  borders and downsample with Lanczos. It writes the master, `<id>.png`, sheets on ground and
  neutral, `patch-s0.png`, `visibility.json`, `resource.lua` (`stages = { sheet = { filename,
  priority = "extra-high", size = 128, frame_count = 8, variation_count = 8, scale = 0.5 } }`)
  and `resource-receipt.json`. Exit 1 means a finding (size, empty cell, border alpha).
- **Approval**: a resource takes the `blender` capture mode for its preview (`review-gate.md`).
  Keep every input an authoring script reads inside the bundle's `authoring/` folder, resolved
  relative to `__file__`.

## Layout and geometry

- Decompose from a 2D blueprint, not procedural scatter, which yields uniform pebble fields or
  centred blobs. Start from an approved 2D 8x8 sheet without its dust skirt and extract
  overlapping sub-chunk footprints per cell with farthest-point seeding and k-means Voronoi lobes,
  so every cell keeps an off-centre macro silhouette.
- Extrude layered minerals as parametric heightfield solids: planar profiles with sculpted tops
  give scalloped fans, banded kidney lobes, broken geode bowls and tabular ribbons beside bevelled
  crystal clusters and angular host rock. Displaced spheres miss the silhouette at game size.
- Scale photo textures to the stone: Object-space mapping tuned to 0.15 to 0.30-tile rocks.
  Building-scale values of 2 to 3 smear ore chunks into smooth clay.
- Prove before building 64 cells: `--stage resource-geometry` renders the Clusters pieces at
  384 px beside a zoom-2 inset on the ground. Check silhouettes, banding, shadow depth and
  highlights first.
- A rock standing in its own patch needs height, dark walls and a long shadow, because it shares
  the patch's colour: 1.9 to 2.4 tiles wide and 0.3 to 0.6 high vanished at zoom 1; 2.3 to 2.8
  wide and 0.5 to 0.9 high read as a rock.
- Mottle walls taller than about 0.3 tile; fine vertical grooves read as wood grain.
- Cap a tipped plate's tilt so its top is never lit brighter than a flat top.

## Metallic crystal lighting

The standard world gradient's roughly 2:1 range flattens upward-facing dark conductors such as
tetrahedrite or specular iron.

- Route `Light Path > Is Glossy Ray` into a `Mix Shader` so conductors reflect a darker studio
  gradient while diffuse rock keeps the normal ambient world.
- The default `source_lighting="forge"` wipes every world node except the output during
  `rig.apply()`, silently dropping that branch. A spec using it sets
  `source_lighting="preserve"`, keeps `Strength` unlinked and static on every `Background` node,
  and keeps the invariant `FORGE_Sun` direction, disc and exposure. The scene check reads only the
  first `Background`, colour ramp and map range node.
- Nudge any flat crystal face within about 12 degrees (dot 0.978 or more) of the sun-camera
  halfway vector, or it flashes a white 3x3 px glint on single tiles.

## Stripes in a packed patch

Judge each remedy on the packed ripple of the rendered cells, not on where pieces were placed.
Only a sprite's upper-left quarter is never drawn over, and a cell's own crystals hide pieces.
Options when the ripple or the in-game patch shows stripes:

- Lower a flat-topped dense mass's rim toward a mound; a centre mound in every cell breaks the
  off-centre variation.
- Fill bare ground that sits at the same spot in every dense cell, inside an outline that differs
  per cell. Re-check stage-0 opaque spread after.
- For a banding accent, build more candidate pieces than the row needs, measure what each shows
  under the sprites drawn after it (`visibility.json`), and keep the set that evens the accent.
- The packer's row settle slides dense cells inside their margin; widen `settle_rows` before
  moving pieces by hand.

Leave `forge/scene.py` untouched when tuning one sheet. Scope lighting or shader overrides to the
bundle and record any departure from the scene invariants in its brief.

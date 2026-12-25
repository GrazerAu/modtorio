# Buildings

Read when: designing or modelling a building's form, walls, roofs or surfaces, or judging it at
game size, or modelling a tree. A project's `STYLE.md` and `style.json` add palette, tiers and
bands; a brief states only how its building differs.

## At 64 pixels

A 2x2 building is about 64 screen pixels wide at default zoom.

- Silhouette first: no surface detail rescues an outline that does not read.
- Value contrast, not hue contrast. Brass on red brick vanished; dark iron on it read at once.
- Three reads, ranked, from the brief. Cut anything that competes.
- A feature too small to survive 64 px is not modelled. Keep detail an order below its feature.
- Moving parts: a member carrying the mechanism's read is at least 4 px (0.06 tile) through, a
  secondary member 2 px, a rope or chain 1 px in a value that separates it, a carried load 16 px
  across. Exaggerate past real proportions as vanilla does.
- Detail density: no plain surface spans more than 16 px (0.25 tile) without a feature that
  catches light or casts a shadow, and each feature follows from how the building is built or
  worked, never scattered noise.

## Form

- Masonry is a solid form with a mapped texture by default (`## Walls`). Requested geometric
  blocks get rounded arrises, displaced corners, a bitten corner, and wedges round a ring.
- A family member reuses its family's parts and materials (library assets, shared components or
  the member's objects) and asks the owner before departing. Massing stays its own.
- A gate in a wall continues that wall: same coat, stops at the wall head, the parapet runs round
  it as one part.
- Accessories (vessels, baskets, cloth, boats, yard objects) come from the library or accepted
  builds first (`forge find "<object>"`); the brief names any rejected.
- Timber bows, tapers and carries saw marks. Irregularity is seeded, not hand-made variants.
- Overlap, never abut, within one build. A board joint is a chamfer, never an open slot; the
  groove is about 5 px, so boards under about 0.17 wide read as a comb.
- No floor base: no slab, plinth, paving or apron. Where a part enters the ground it passes
  through a curb, pit frame or collar. A compound's paths and beds render; the earth is terrain.
- No miniature conveyors on inlets or outlets. Moving material stays recipe-agnostic or sits on
  a recipe-tint layer.
- Plants outside the building are the game's own sprites, drawn by a compositor at empty
  anchors in the model; model a plant only when no sprite fits or it is part of the building.
- The primary form is not a box: tapered, domed, round or ringed, with one tall element
  off-centre. A compound is unequal masses, never a mirrored pair or an even row.
- A hand-built plan has a curve or an oblique run, and the two sides of an axis differ in plan
  and use. Keep the tile grid for edges that connect to other entities.
- Asymmetry goes on something genuinely one-sided. Machined pairs stay equal; hand-made wares
  differ.
- Hand-built secondary structures stand a few degrees off the grid with uneven post spacing.
  Shafts, ports and their bearings square to the grid. The body need not be.
- A hand-built main body without connections turns 10 to 15 degrees on its footprint, scaled to
  stay inside it. A compound's buildings each take their own angle, 10 to 25 degrees, no two
  alike, read off the concept; the plot outline is rounded and nearly fills the footprint.

### What the 45 degree camera forbids

The camera maps `u = x` and `v = 0.707 (y + z)`.

- Anything flat in the YZ plane renders as nothing; only +Z tops and -Y fronts pay.
- Depth costs screen height at the rate height does. Take depth, not height, out of supports and
  put the tall element at the back. Measure a per-collection screen bbox before re-composing.
- Of two parts in one column, the higher-z one is drawn in front. A cross member's occlusion band
  is its depth in y plus its depth in z. Put a frame head under a panel.
- Nothing may stand above and forward of an opening that must be seen; keep hoods and lintels
  near the wall plane.
- A pitched roof on a small footprint becomes the building: enlarge, flatten or roof part of it.

## Composing for the tilt

- The roof is the biggest surface: budget its banding, rings, hatches and vents.
- Keep a dome or vault inside its casing, set back so the front keeps a ledge.
- Frame an opening with jambs, a near-plane hood and a darker lintel and sill, modelled as its own
  mesh slightly proud of the wall. A lintel caps an opening; fill a firebox with a heaped load.
- A container needs four differing sides. A wall leaning forward covers `0.707 (run - rise)` of
  screen; one leaning back covers `0.707 (run + rise)` and buries what is behind it.
- A hopper takes one rake for all four walls and one rim height. Below about 33 degrees the sides
  read as a deck; 45 plus or minus 6 is excluded; about 70 reads as a box; a wall under 20 px deep
  on screen is a kerb.
- Vary repeated units: size each to its room, offset them, run moving ones at different speeds.

## In a live session

Every Blender modelling tool is allowed in a live session: edit-mode operators, Bevel, Boolean,
Subdivision, Solidify and Weighted Normal modifiers, curves, Geometry Nodes, sculpting and UV
unwrapping. The technique plan names the tool per element.

- Run an operator with its context stated: set mode, active object and selection in the same
  snippet or use `bpy.context.temp_override(...)`. A wrong-mode operator does nothing and reports
  success.
- Check the evaluated result: closed mesh, normals out, scale applied, Boolean cutters hidden
  from render.
- No visible part ships as an untouched primitive. Give each the taper, lip, seam or break its
  manufacture would leave, and delete blockout shapes once the form is agreed.
- Every hard edge that survives at game size carries a bevel sized by its material: narrow and
  crisp for machined parts, wider and uneven for cast or worn ones.
- Once the body is agreed, finish each part as added and look at its close-up.
- `forge review` fails plain parts: an object of at least 16 game-size pixels that is an untouched
  primitive, untextured, or box-like with unbevelled hard edges, unless `review.json`
  `plain_parts` waives it with the owner's words. A pass is not finished modelling.

## The house rules

- Use modifiers (subdivision, bevel, simple deform, displace, solidify, array, cast, smooth).
- Damage belongs in the mesh: a bump map leaves the outline straight. A displace dents only
  existing vertices, so match subdivision to noise scale.
- A displace makes a field, not a specific feature: a masked CLOUDS field delivered a seventh of
  its amplitude. A named chip or break goes in the profile. A weight field lives on base-mesh
  vertices only; dump the group's weights before trusting a placement.
- A surface is one mesh: extrude a panel with its openings rather than stacking slabs. Openings
  into one space share one dark solid behind them.
- A roofline has one parapet height and section unless the brief names a step.
- An organic figure starts from a licensed base mesh with anatomy (MakeHuman CC0, Image-to-3D or
  a sculpt), never from primitives.
- Repeat parametrically: Array, Mirror, Geometry Nodes or linked duplicates sharing one mesh.
- Sizes are in tiles, one Blender unit per tile, chosen by how they read beside vanilla.
- A datum derived from a partner moves when the partner does; pin a part's place when it stops
  meshing its old partner.
- Name objects and group them in semantic collections. Never name build geometry `FORGE_*`: the
  rig owns that prefix.

## Engine code under `forge/bl/`

These rules bind only reusable engine code under `forge/bl/`, which runs headless and must
reproduce. They do not apply to live modelling.

- Use bmesh, never `bpy.ops`, and no booleans: overlap solids or construct the opening directly.
- No auto-smooth operator: `bm.shade_auto(ob, angle)`. Parent with `bm.attach`.
- `bm.box` bakes `centre` into vertices; `cylinder`, `tube` and `revolve` grow up from their origin.
  Build at the origin and place by transform.
- `matrix_world` is stale until `bpy.context.view_layer.update()`; assertions name the object.

## Walls

- A building's walls are one solid: `bm.perimeter_wall` round the plan, coping as a second call
  on the same outline; a straight run with holes is `bm.opening_wall`. Live, model the same
  result with one extruded mesh.
- `taper_ends=True` means a mass, not a batter; a constant-section skin takes `False`.
- Geometric courses, when requested, are one mesh per course run; never array masonry.
- A raked wall costs `keep + run + rail_runout` of plan, not `rise/tan θ`; when it does not fit,
  go to 90 degrees rather than a second rake. A raked plate is the worst occluder.
- Anything seen inside a reveal sits against the dark plug's front face, not the reveal's back.
- A course that stands proud pins the outermost solid to the bound; batter and coping inset the
  roof's clear area again.

## Roofs and periodic surfaces

- A thatched or bundled roof is overlapping half-round shells in one mesh, never a displaced
  plane, which reads as cloth. The exposed band clears about 8 shipped px of `v`; each course
  stands at least 1.8 px proud; the section crest sits at about 20% of the bundle's depth.
- A flat roof on a low building is the largest lit surface: give the deck its own darker albedo,
  as a thin slab tucked under the coping.
- Boards on a slope run down it. A periodic surface needs all three: seeded depth per bay (floor
  0.12 of nominal), depth varying along the sweep, and a section biased to a narrow crest, then
  displacement at a size that does not divide the pitch.

## Trees

For leafy `flora`:

- Set limbs and leaves toward and away from the viewer too. Size trunks against vanilla's.
- Grow a new species from the closest tree's `authoring/` script. Never run it on an approved tree.
- Every review and `--preview` fails a flat crown or thin trunk. A species flat or thin by kind
  needs owner acceptance in `review.json` `tree_shape`.

## Tonal targets

`python scripts/vanilla_band.py` measures vanilla 2.0 machines' frame 0 (luma, saturation,
`hot_saturated`); a project records its band in `style.json` (`python scripts/style.py band
<project>`). Never fit a band to the asset in hand.

## What the band teaches

- Author warm matte materials darker and more saturated than looks right alone; vanilla runs
  deeper darks than feels comfortable.
- A tonal miss is diagnostic (`render-compositing.md`): record its cause instead of retuning
  light or albedo. A dark neutral lowers saturation; warm it at the same luminance.
- Author albedo for the face angle the surface presents. Mirrored pairs are one surface per
  orientation.
- Bright pixels come from surfaces facing the key. Do not lower `metallic` to brighten metal.
- `cavity` darkens recesses and balances an albedo lift. Removing an occluder changes lighting.
- A building read as one colour usually lacks near-neutral area: about 12 to 15% of lit pixels
  under saturation 0.20, on the element that is honestly not the primary material.

## Size

North overhang covers the row behind. `overhang_tile_rows` and `overhang_span` ceilings fail a
frame in the tone gate; keep every full-width part inside the north edge.
`height_over_footprint` is advisory and never a reason to cross the north edge; judge height
against vanilla peers. The `forge review` packet and `python scripts/context.py <build>` show the
build beside vanilla on ground at game size; judge it beside a neighbour, never alone.

## What breaks the look

- Photoreal contrast, uniform gloss, hard specular hits, perfect bilateral symmetry.
- Regular tiling on dry-laid stone; detail that exists only above 2x zoom.
- A clean, sparse or clear-water look, whatever the family shows.
- A repeated detail whose rhythm reads as another culture's cliche: check the solid-to-gap ratio.

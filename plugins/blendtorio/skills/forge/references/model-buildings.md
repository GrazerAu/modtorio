# Buildings and trees

Read when: designing or modelling a building's shape, walls, roofs, tone, or size, or modelling a
tree. Each project's `STYLE.md` and `style.json` set its palette, tiers, and tonal bands; a
building's brief lists only what differs for that building.

## At 64 pixels

At default zoom, a 2×2 building is about 64 pixels wide on screen. Design for that size first:

- **Silhouette first:** no surface detail can save a building whose outline is muddy or box-like.
- **Light-vs-dark contrast beats colour contrast:** brass on red brick blurs together, while dark
  iron against red brick reads right away.
- **Three main reads, ranked:** follow the brief's top three visual reads and cut parts that fight
  them for attention.
- **Skip invisible detail:** if a feature vanishes at default zoom (where a 2×2 building is about
  64 px wide), do not model it. Keep small details clearly secondary to the main shape.
- **Oversize moving parts (like vanilla does):**
  - Primary moving part: at least 4 px thick (`0.06` tile).
  - Secondary moving part: at least 2 px thick.
  - Rope or chain: at least 1 px thick, in a tone that clearly separates from what is behind it.
  - Carried load (ore, blank, bar): around 16 px across.
- **Break up plain surfaces:** no flat surface should span more than 16 px (`0.25` tile) without a
  real seam, rib, hatch, or opening that catches light or casts shadow. Every feature must make
  sense for how the building is built or used — never scatter random noise.

## Form

- **Never make the main shape a plain box.** Use a tapered, domed, round, or ringed primary mass,
  with one tall feature placed off-centre. For multi-building compounds, use unequal masses — never
  a mirrored pair or an even row.
- **No floor base:** do not add a slab, plinth, paving, or apron under the building. Where a
  machine or post meets the ground, give it feet, legs, a pit frame, curb, or collar. In a
  compound, render only its paths and beds and let the game terrain show around them.
- **No miniature conveyor belts** on inlets or outlets (players feed items with inserters from any
  side). Moving material stays recipe-agnostic or sits on a recipe-tint layer.
- **Reuse family parts and props:** share library parts and materials across a building family, and
  ask the owner before breaking family consistency (keep each building's overall massing distinct).
  Check `forge find "<object>"` for accessories (vessels, baskets, cloth, boats, yard clutter)
  before making new ones, and note in the brief why any existing part was skipped.
- **Overlapping and joints:** overlap solid parts inside a build instead of butting them edge to
  edge. Model board joints as chamfers rather than open slots; a groove reads at about 5 px, so
  boards narrower than ~`0.17` tile look like a comb.
- **Gates and masonry:** a gate in a wall continues that wall (same finish, same wall head,
  continuous parapet). Model masonry as a solid form with a mapped texture by default (see
  `## Walls`). If geometric stone blocks are requested, round their edges, displace corners, add a
  bitten corner, and wedge blocks around curves.
- **Hand-built vs machined irregularity:**
  - Timber should bow slightly, taper, and show saw marks (seeded variation, not hand-tweaked copies).
  - Keep machined pairs equal; vary hand-made items. Put asymmetry on parts that are genuinely
    one-sided.
  - Give hand-built plans a curve or angled run, and make the two sides of an axis differ in layout
    and job. Keep edges square to the tile grid only where they connect to other entities (shafts,
    ports, bearings).
  - Stand hand-built secondary structures a few degrees off the grid with uneven post spacing.
  - Turn a hand-built main body without connections 10° to 15° inside its footprint (scaled to stay
    within the tiles). For a compound, angle each small building differently (10° to 25°), matching
    the concept, with a rounded plot outline that nearly fills the footprint.
- **Plants outside a building:** place empty anchors so the compositor draws Factorio's own plant
  sprites. Model a plant in Blender only when no sprite fits or the plant is part of the structure.

### Limits of the 45-degree camera

The orthographic camera maps world `(x, y, z)` to screen `u = x`, `v = 0.707 * (y + z)`.

- Faces lying flat in the YZ plane (pure east/west vertical faces) are edge-on and invisible.
  Only top (+Z) and south-facing (-Y) surfaces carry the read.
- Depth in Y uses just as much screen height as height in Z. Keep supports shallow rather than
  short, put the tall element near the back, and measure per-collection screen bounds before
  re-composing.
- In any vertical screen column, higher Z draws in front. A crossbar hides `depth_y + depth_z`
  behind it — place a frame head under a panel rather than over it.
- Keep hoods and lintels tight to the wall so they do not hang above and in front of an opening
  that needs to stay visible.
- On a small footprint, a tall pitched roof hides the whole building: flatten the pitch, enlarge
  the base, or roof only part of it.

## Shaping buildings for the 45-degree view

- **Treat the roof as your main canvas:** it is the biggest lit surface, so plan its bands, rings,
  hatches, and vents carefully. Set domes and vaults slightly back inside their casing so the front
  keeps a clear ledge.
- **Frame every opening cleanly:** give openings jambs, a shallow hood near the wall plane, and a
  darker lintel and sill built as separate geometry slightly proud of the wall. Fill open fireboxes
  with a heaped load so they do not look empty.
- **Sloped walls and hoppers:** give a container four distinct-looking sides. A wall leaning
  forward shows `0.707 * (run - rise)` on screen; one leaning back covers `0.707 * (run + rise)`
  and hides whatever sits behind it. Give a hopper one consistent rake angle and rim height:
  below ~33° it reads like a flat deck, 45° ± 6° is excluded, around 70° reads
  like a straight box, and any wall under 20 px tall on screen reads as a low kerb.
- **Break up repeated units:** size each copy to its own space, offset them slightly, and run
  moving copies at different speeds where practical.

## Live Blender modelling

In a live Blender session, use any tool you need: edit-mode tools, Bevel, Boolean, Subdivision,
Solidify, Weighted Normal, curves, Geometry Nodes, sculpting, and UV unwrapping. Record the chosen
method per part in the brief's technique plan.

- **Always set operator context:** set object mode, active object, and selection in the same script
  (or use `bpy.context.temp_override(...)`). Running an operator in the wrong mode silently does
  nothing and reports success.
- **Check the evaluated mesh:** closed solid where required, normals pointing out, scale applied,
  and Boolean cutters hidden from renders.
- **Never ship raw primitives:** replace blockout shapes once the form is agreed, and give every
  visible part real construction cues (tapers, lips, seams, flanges, or wear). Add bevels sized
  to the material on every hard edge that shows at game size — crisp and narrow on machined metal,
  wider and rougher on cast or worn parts.
- **Finish parts as you add them** once the body is agreed, checking close-ups as you go.
- **`plain_parts` gate:** `forge review` fails any object covering 16+ shipped pixels that is an
  untouched primitive, untextured, or a box with sharp unbevelled edges, unless `review.json`
  `plain_parts` records an owner-tagged waiver with the owner's words. Passing this check is only a
  minimum bar, not finished modelling.

## General modelling rules

- **Use real geometry for silhouette damage:** bump maps leave outlines straight, and Displace
  only moves existing vertices (subdivide to match the noise scale). Because Displace creates a
  general field rather than a specific chip (a masked `CLOUDS` field reaches only about one-seventh
  of its set amplitude), model named chips or breaks directly in the profile. Vertex weight groups
  live on the base mesh only — check weights before relying on them.
- **One mesh per continuous surface:** extrude a wall panel with its openings instead of stacking
  separate slabs. Put one shared dark backing solid behind openings that lead into the same space.
  Keep a roofline at one parapet height and profile unless the brief calls for a step.
- **Organic figures:** start from a licensed anatomical base mesh (MakeHuman CC0, Image-to-3D, or
  a sculpt), never from raw primitives.
- **Repeat parts parametrically:** use Array, Mirror, Geometry Nodes, or linked duplicates sharing
  one mesh data block.
- **Scale and datums:** 1 Blender unit = 1 Factorio tile. Size features by how they read next to
  vanilla buildings. If one part's position is derived from a partner part, pin it once it stops
  meshing with that partner.
- **Naming:** give objects clear names inside semantic collections. Never start geometry names
  with `FORGE_` (reserved for the camera/light rig).

## Walls

- Build a building's perimeter walls as one solid (`bm.perimeter_wall`, with coping added as a
  second call on the same outline; use `bm.opening_wall` for straight walls with openings). In live
  modelling, produce the same single extruded mesh.
- `taper_ends=True` tapers a solid mass; use `False` for a constant-thickness skin.
- When geometric stone or brick courses are requested, build one mesh per course run — never use
  an Array modifier for masonry.
- A sloped (raked) wall takes `keep + run + rail_runout` of floor plan (not just `rise / tan θ`)
  and is the worst occluder in the 45° view. If it does not fit, make the wall vertical (90°)
  instead of adding a second slope.
- Place anything meant to be visible inside an opening against the dark backing's front face, not
  tucked at the back of the reveal.
- Proud courses set the outer footprint bound; wall batter and coping shrink the usable roof area
  inside them.

## Roofs and repeating surfaces

- **Thatch and bundled roofs:** build overlapping half-round shells in one mesh — never a displaced
  plane, which reads like draped cloth. Keep each exposed band around 8 shipped px tall in `v`,
  step each course at least 1.8 px proud, and place the bundle crest at about 20% of its depth.
- **Flat roofs:** on a low building, the flat roof is the biggest lit area. Give its deck a darker
  material as a thin slab tucked under the coping.
- **Boards and repeating planks:** boards on a slope run down the slope. To avoid a tiled look on
  periodic surfaces, combine three variations: seeded depth per bay (at least 0.12 of nominal),
  varying depth along the length, and a narrow-crest profile, followed by displacement whose scale
  does not divide the plank pitch.

## Trees

For leafy `flora` builds:

- Spread limbs and foliage toward and away from the camera, not just left and right. Match trunk
  width to vanilla trees.
- Start a new tree species from the closest existing tree's `authoring/` script, and never run that
  generator over an already-approved tree.
- Both `forge review` and `--preview` fail a flat crown or thin trunk. A species that is naturally
  flat or thin needs an owner-tagged `tree_shape` exception in `review.json`.

## Tone and brightness

`python scripts/vanilla_band.py` measures vanilla 2.0 machines at frame 0 (brightness, saturation,
and `hot_saturated`). Each project stores its own target band in `style.json`
(`python scripts/style.py band <project>`). Never adjust a project band to fit one building.

Practical rules from those measurements:

- **Author warm matte surfaces darker and richer than looks right on its own:** vanilla Factorio
  runs deeper shadows than feels comfortable in an isolated viewport.
- **Treat a tonal miss as a clue, not a lighting bug (`render-compositing.md`):** record what
  caused it instead of tweaking lights or blasting albedo. Dark grey neutrals pull saturation down,
  so warm dark neutrals slightly at the same brightness.
- **Author albedo for the angle the face points:** a convex matte shape gets little contrast from
  the standard rig alone, so build the light-to-dark range into the material. Give mirrored angled
  faces their own material per orientation if one faces the sun and the other sits in shade.
- **Keep metals metallic:** bright metal pixels come from faces angled toward the key light. Never
  lower `metallic` just to make metal brighter.
- **Balance openings and cavities:** `cavity` darkening lets you lift albedo slightly without
  washing out the sprite. Remember that deleting an overhanging part also brightens everything
  under it.
- **Include some near-neutral area:** a building that looks monochromatic usually lacks neutral
  material. Aim for roughly 12% to 15% of lit pixels below saturation `0.20`, placed on parts that
  honestly belong in a neutral material (iron frames, stone bases, dark fittings).

## Size

Anything crossing the north footprint edge covers the row of tiles behind the building.
`overhang_tile_rows` and `overhang_span` limits fail the tone gate, so keep full-width masses
inside the north edge. `height_over_footprint` is advisory only and never a reason to spill past
the north edge — judge building height against vanilla peers in the review context image, never in
isolation.

## What breaks the Factorio look

- Photorealistic contrast, uniform plastic gloss, harsh specular hotspots, or perfect left-right
  symmetry.
- Neat repeating grids on dry-laid stone, or tiny details that only show up past 2× zoom.
- Overly clean surfaces, sparse layouts, or clear mirror-like process water.
- Repeated grilles, slats, or bars with a poor solid-to-gap ratio.

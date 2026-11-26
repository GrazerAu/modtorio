# Building doctrine

These rules follow from the camera, the shipped density and vanilla's pixels, so they apply to
every building. A project's `STYLE.md` and `style.json` add its palette, tiers and adopted bands;
a brief states only how its building differs.

## At 64 pixels

A 2x2 building is about 64 screen pixels wide at default zoom.

- **Silhouette first.** If the outline does not read, no surface detail rescues it.
- **Value contrast, never hue contrast.** Hue separation disappears at this size. Brass on red
  brick under the warm key vanished; dark iron on the same brick read at once.
- **Three reads, ranked.** Each brief declares its top three. Cut anything that competes.
- **Keep detail an order below its feature** (`modelling-house-rules.md § Composing for the tilt`).
- **A feature too small to survive 64 px is not modelled.** Make it a real feature or drop it.
- **Moving parts read at game size.** The mechanism that identifies the building reads at 64 px a
  tile. A member that carries the mechanism's read (frame posts, beams, the arm or jib) is at
  least 4 px (0.06 tile) through. A secondary member (brace, handle, spike) is at least 2 px
  (0.03 tile). A rope, chain or cord is at least 1 px (0.016 tile), in a value that separates it
  from what lies behind. Each carried load (basket, bucket, ladle) is at least 16 px (0.25 tile)
  across. Exaggerate past real proportions where needed, as vanilla does for its moving parts.
- **Detail density.** No plain surface spans more than 16 px (0.25 tile) without a feature that
  catches light or casts a shadow, as the vanilla peers on `peers.png` show. Each feature follows
  from how the building is built or worked, such as beam ends, spouts, ladders, tools, stock,
  fittings and seams, never scattered noise.

## Form

- **Masonry is a solid form with a mapped texture** by default (`walls.md § Build a wall`). For
  requested geometric blocks, round the arrises, displace the corners so faces break the light,
  and bite one or two corners off, which reads as quarried rather than extruded. Size blocks to
  their full slot so the bevel's V-groove reads as mortar, and pin the residual joints. A ring
  uses wedges, because boxes round a circle collide inside and splay outside.
- **A family member reuses its family.** Build each part the brief's family already has from that
  member's own builder, component or shared look, not anew, and ask the owner before departing
  from it. The owner asked three times for one compound to match its family's domed house: its
  mudbrick guard walls, its wall kit and its greenery. The family fixes materials, proportions
  and parts, not massing. A new member takes its own primary form.
- **A gate or portal in a building's wall continues that wall.** It takes the wall's coat, stops at
  the wall's head under the wall's roof, and the roof's parapet runs round its screen and bay as
  one part. A portal raised over its wall, a frame or gatehouse behind it in another material, and
  a parapet per outline each read as a facade from another building. The owner rejected all four
  on a port building (2026-11-20: "It just looks like its cut in half. it doesnt transition or fit
  the rest of the building it is attached to"; "The gate roof is not a single mesh and the north
  and south parapette clipp through eachother").
- **Accessories are existing parts first.** A vessel, basket, bale, cloth, boat, jetty or other
  yard object comes from the project's shared parts, a shared component or an accepted build's
  objects. `forge find "<object>"` lists them. Model a new one only when none fits, and say in
  the brief which was rejected (owner, 2026-11-15: "use the existing vase/vessels from existing
  models").
- **Timber is not a prism.** It bows, tapers toward one end and carries saw marks.
- **Irregularity is deterministic.** Seed each block. A seeded variation beats a set of
  hand-made variants, which repeat visibly across 200 blocks.
- **Overlap, never abut**, within one build; entities meeting on a tile edge are exempt. Courses
  bed onto each other and straps wrap past their ends, or a hairline gap reads as damage.
  - A board joint is the chamfer, never an open slot. A 0.022 slot showed as black slits through
    a container on the turntable at 90 and 270 degrees; 0.008 against a 0.018 chamfer showed
    only the V-groove. Check with the turntable.
  - The groove is about 5 px at any board width, so boards under about 0.17 wide read as a comb.
    Lengthen the wall rather than thinning the board.
- **No floor base.** Equipment stands directly on the ground, with no slab, plinth, paving or
  apron under the building or under one machine; the owner rejected a burner crusher's brick
  plinth and apron. Fill a gap between parts with working equipment that joins them. Where a part enters the ground (a pit, drain, buried pipe or a wheel's lower
  arc), it passes through a ground entry structure, such as a curb, pit frame, collar or box.
  A compound's paths, beds, kerbs and pond are parts and render; the earth between them is the
  game's terrain, so the model carries no ground plate under them.
- **Plants are the game's own sprites first.** A tree, palm, shrub or ground plant outside the
  building comes from the consumer mod's own plant sprites, then from the vanilla or Space Age
  plant and decorative sprites: the model carries an
  empty anchor per plant and a compositor draws each sprite over the render, cut where the building
  stands in front (a project `_shared` script in the content root). Model a plant
  only when no game sprite fits, or when it is part of the building, such as a planter's herbs or a
  pergola's vine, and say which sprite was rejected in the brief.
- **A surface is one mesh** (`modelling-house-rules.md § The house rules`).
- **Nothing reads as a cube, a plain cylinder or modelling clay**
  (`modelling-house-rules.md § In a live session`).
- **The primary form is not a box.** Vanilla bodies are tapered (stone furnace), domed (lab),
  round (storage tank) or ringed (rocket silo), and each has one tall element off-centre, such as
  the chemical plant's chimney. Choose the body's form from the brief's references before
  choosing parts. A compound is unequal masses, never a mirrored pair or an even row.
- **A hand-built plan has a curve or an oblique run.** A yard wall bows, a pier leaves its quay
  at an angle, a mole hooks, and a pond or planting bed has a rounded, irregular outline. Gardens
  or yards either side of an axis differ in plan and use, such as water on one side and a grove
  on the other (owner, 2026-11-17, of a temple's gardens: "I don't like the square ponds. Also too
  symmetrical either side. Needs asymmetry"). Keep the tile grid for edges that connect to other
  entities.
- **Asymmetry earns character.** Spend it on something genuinely one-sided: a drive end, a
  chimney, a repaired corner, a lean. Never make two machined parts of a kind unequal; a
  staggered pair of rolls was reviewed as one roller longer than the other. Hand-made wares are
  the exception: a pair of pots, baskets or bundles differs in size and shape.
- **Hand-built secondary structures sit off the grid.** A shelter, lean-to, stack, fence or yard
  object stands a few degrees off the building's axes and off its neighbours', with uneven post
  spacing. Machined equipment, and a body with fluid, heat or belt connections on its tile edges,
  square to the tile grid.
- **A hand-built main body turns on its footprint.** A house, hut or shrine without connections
  stands 10 to 15 degrees off the grid as a unit, its plan scaled about the centre to stay inside
  the footprint and the north edge, so a flank shows and the freed corners take yard objects or
  plants. The owner preferred a mud-brick house turned 12 degrees over the same house squared to
  the grid (2026-11-13).
- **A compound's buildings each take their own angle.** Where the concept shows several buildings
  in a yard or garden, read each one's plan angle off the concept and turn it as a unit about a
  pivot empty, typically 10 to 25 degrees and no two alike. Squaring them all to the grid reads
  as a flat diagram, and the owner rejected a four-building garden laid out that way. The plot's
  outline is rounded and irregular, nearly filling the footprint
  (`projection-framing.md § Framing`).

### What the 45 degree camera forbids

The camera maps `u = x` and `v = 0.707 (y + z)` (`projection-contract.md`); design round both.

- **Anything flat in the YZ plane renders as nothing.** Budget material by projected area; only
  +Z tops and -Y fronts pay. Timber cheek panels gave a few pixels; the same timber as deck boards
  read at once.
- **Depth costs screen height at the rate height does** (`modelling-house-rules.md § The house rules`).
  Take depth, not height, out of a support element, and put the tall element at the back. A
  hopper given 49% of a sprite left 37% to the rolls it fed.
- **A member above a panel is drawn in front of it** (`modelling-house-rules.md § The house rules`).
- **Nothing may stand above and forward of an opening that must be seen.** The camera looks down
  onto canopies, hoods and proud lintels, so they cover it; a narrower, steeper hood failed three
  times. Keep lintels and hoods near the wall plane, and timber beside a firebox.
- **A pitched roof on a small footprint becomes the building.** Use a larger footprint, a nearly
  flat pitch or a roof over part of the plan.

### Composition at a 45 degree tilt

- **Keep a vault inside its casing** (`modelling-house-rules.md § Composing for the tilt`).
- **A container needs four sides, and they differ.** Two raked cheeks read as open shutters. A
  wall leaning forward covers `0.707 (run - rise)` of screen; one leaning back covers
  `0.707 (run + rise)` and buries what is behind it.
- **A hopper takes one rake for all four walls and one rim height.** A rake per wall gives a
  lopsided trapezoid, which review rejected. The window for the common rake:
  - below about 33 degrees the sides read as a deck;
  - front and back bands are `|run - rise| 0.707`, symmetric about 45, so 45 ± 6 is excluded and
    a steep rake is as legal as its shallow twin; below 45 a forward wall reads as an underside;
  - steeper widens the mouth and shrinks the back wall's band, up to about 70, where it reads as
    a box;
  - a wall much under 20 px deep on screen is a kerb.

  Truncating one wall low rarely pays, because `v` cancels most of a forward lean; one front
  bought 1.4 px.
- **The gap above a hopper is a `v` gap.** The rim's ceiling is on `y + z`, so the room left is
  in the mouth and in slack clearance constants: a 0.075 allowance against a measured 0.053 was
  worth as much sprite as moving the grate.
- **A lintel caps an opening**; partway up it leaves a dark void.
- **Fill the opening.** One layer of fuel on a tall firebox floor reads as empty; heap it.

## Materials

- **Matte only.** Roughness varies; nothing is uniformly glossy or has a hard specular hit,
  because gloss reads as plastic (`modelling-materials-tone.md § On a matte tier`).
- **Vary tone inside one material** (`modelling-materials.md § Materials`).
- **Liquids show what they carry.** A process liquid is opaque and takes its load's colour (silt,
  ore, ash), at a value at or below the walls round it. It is white only where it strikes: a
  fall's foot, an impact, a bar. Foam or scum away from an impact takes the liquid's dirt colour.
  Clear, mirror-bright or white-sheet process water fails.
- **Grime by cause.** Every surface carries the dirt its use and weather leave, each placed by its
  cause: streaks under copings, spouts and openings; dust drifted at the foot; wet staining under
  falls and spills; a silt or algae line at each waterline; splash round vessels; tracks at doors.
  A clean surface fails, as does dirt with no cause.
- **Assign by role when the recipe is all grey.** Where surface share follows the recipe
  (`modelling-materials-tone.md § Recipe-driven dominance`) and grey is banned as a primary, do
  not tint the grey material. Make it the cool dark that makes the rest read, and let the warm
  materials carry the structure that honestly holds the building up: a bench, a surround,
  lagging. Recorded on a kettle of lead plate and stone brick.

## Lighting

Values are in `spec-scene.md` and `projection-sun.md`; the calibrated sun direction does not move.

- **Sharp warm key.** The body and its cast shadow share one 51-degree sun with a 1-degree disc,
  as vanilla's crisp shading does; a soft body key reads blurred beside it.
- **Strong cool bounce.** The front face turns away from a key placed for the roof; without a
  real fill it crushes to black.
- **Ambient with colour in it.** Shadowed stone stays stone-coloured
  (`modelling-materials-tone.md § Hue costs nothing in a cavity`).
- **No crushed blacks and no blown highlights.** Both cost material identity.
- **The world is a gradient.** A metal is only its reflections, so a constant world flattens it:
  a kettle went from median 27.6 to 52.8 with no material change.
- **`Standard` view transform** (`spec-scene.md § Invariants`). AgX's rolloff reads muddy.
- **A lit opening is warmer than the material round it, not only brighter.** Author the emitter
  hue deeper than its light, because sRGB pales a bright linear colour. A slot at (200, 158, 106)
  in mud at (95, 70, 44) had twice the value but `g/r` 0.79 against 0.74, and read as a plaque.
- **The rig casts every shadow.** What the source may carry and declare for it is
  `projection-sun.md § What the source casts`.

## Tonal targets measured off vanilla

### Method and vanilla rows

Frame 0 of each vanilla 2.0 machine's body sprite, opaque pixels (alpha over 8), measured as
`scripts/tone.py` does: Rec. 709 luma 0 to 255; saturation as the mean over pixels with luma over
12; `hot_saturated` as the share of those with HSV value over 0.75 and saturation over 0.6.
`python scripts/vanilla_band.py` reproduces the rows:

| | median lum | p5 | p95 | saturation | hot_saturated |
|---|---|---|---|---|---|
| `stone-furnace` | 45.5 | 2.1 | 172.9 | 0.582 | 0.0329 |
| `steel-furnace` | 43.3 | 5.1 | 163.8 | 0.393 | 0.0002 |
| `electric-furnace` | 55.8 | 9.6 | 175.5 | 0.236 | 0.0004 |
| `assembling-machine-1` | 48.7 | 8.2 | 176.4 | 0.405 | 0.0001 |
| `assembling-machine-2` | 45.2 | 8.7 | 161.9 | 0.408 | 0.0019 |
| `assembling-machine-3` | 49.4 | 10.6 | 166.1 | 0.527 | 0.0000 |
| `oil-refinery` | 40.5 | 6.1 | 131.9 | 0.465 | 0.0090 |
| `chemical-plant` | 45.2 | 10.3 | 171.7 | 0.457 | 0.0233 |
| `foundry` | 40.4 | 3.8 | 139.1 | 0.494 | 0.0038 |

A band is the rows' envelope rounded outward to 5 luma and 0.05 saturation, with the
`hot_saturated` ceiling at the largest row rounded up to a whole percent; the script prints it. A
project records its band in `<content>/<project>/style.json` (`python scripts/style.py band
<project>`). Never fit a band to the asset in hand. A sample measured by a method that did not
reproduce sat above every 2.0 machine, and builds tuned to it came out too bright and too clean.
The ceiling exists because a copper form passed the other columns while reading as orange paint.

### What the band teaches

A first stone kiln measured median 116 and saturation 0.275, twice vanilla's midtone. It looked
right alone and read as chalk beside a furnace.

- **Author warm matte materials darker and more saturated than looks right alone.** The cool
  fill lifts midtones and desaturates warm materials at once.
- **Let the shadow side go.** Vanilla runs deeper darks than feels comfortable.
- **The key sets p95, the fill the median, the dark material saturation.** Dropping the fill
  cost the arris highlights that separate blocks, so raise the key and lower the fill. A dark
  authored neutral drags saturation down on its share; warm it at the same luminance.
- **Author albedo for the face angle the surface presents.** Boarding correct while nearly
  edge-on became the palest area once raked toward the key, and went two stops darker. Mirrored
  pairs and container walls are one surface per orientation
  (`technique-mirror-and-symmetry.md`); a convex matte mass takes its range from the material.
- **Bright pixels come from surfaces that face the key.** A metal has no diffuse term, so a part
  facing the camera stays dark at any albedo. The key lands on +Z; a part on a Y axle faces -Y.
  Do not lower `metallic` instead, because bronze turns sage green.
- **`cavity` is the counterweight to an albedo lift.** It darkens only occluded recesses, so the
  median comes back without losing a crest.
- **Deleting an occluder changes the lighting.** Taking rubble off a grate moved p95 from 192.9
  to 203.9 with no material touched, and the hot face moves with the composition
  (`verification-tone.md § Diagnosing a tonal miss`).

### A dark neutral mass

A building reported as one colour usually lacks near-neutral area, not hue (`verification-tone.md`,
on what `tone.py` does not measure). Let the element that is honestly not the primary material,
such as the frame under the machinery, be grey and dark: about 12 to 15% of lit pixels under
saturation 0.20. One crusher's largest single gain was 6.1% to 13.7%. Buy saturation
back on the warm side in the same pass.

### Size

North overhang is a cost: art above the footprint's north edge covers the inserters and belts on
the row behind. A band limits it with two ceilings, the footprint placed from the render's
`wiring.lua`. `overhang_tile_rows` is the opaque area above the edge over the footprint's width,
in tile rows; the nine vanilla 2.0 machines in `scripts/vanilla_band.py` measure 0 to 0.37.
`overhang_span` is the widest opaque row more than 0.125 tiles above the edge over the
footprint's width: a roof or wall the building's width reads near 1.0, a pennant or tree crown
near its own share. `tone.py` fails a frame over either ceiling, whatever else the band carries.
Keep every full-width part inside the edge; `projection-framing.md § Framing` gives the plan
depth and height that fit.

`height_over_footprint` bands the drawn content's height over the footprint
(`projection-interiors.md`) from the v1 measurement, `stone-furnace` 73 px on 64 (1.14x) and
`assembling-machine-1` 113 on 96 (1.18x). It is advisory
(`verification-tone.md § Diagnosing a tonal miss`) and never a reason to cross the north edge:
a large or low building that reads under it fills its footprint from the plan. A 2x2 kiln first
came out at 1.66x, taller than a 3x3 assembler. Judge height against the vanilla peers.

### Checking it

The `forge review` packet shows the build beside vanilla, on ground, at game size;
`python scripts/context.py <build>` makes the same composite alone. Judge it beside a neighbour,
never alone.

## What breaks the look

- Photoreal PBR values and crushed contrast; uniform gloss and hard specular hits.
- Perfect bilateral symmetry.
- Regular tiling, such as a brick texture on dry-laid stone.
- Detail that exists only above 2x zoom.
- Anything that makes the building read like its neighbours.
- A brief or family that shares a clean, sparse or clear-water look. The four criteria above (moving
  parts, detail density, liquids, grime) hold whatever the brief or family shows.
- A repeated detail whose rhythm is another culture's cliche. Enlarging and spacing small
  features to clear the floor turned parapet slots into battlements; check the solid-to-gap
  ratio and pitch as well as the size.

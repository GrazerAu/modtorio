# Modelling — materials (`forge/bl/mat.py`)

## Materials — `forge/bl/mat.py`

The procedural library uses **Object coordinates** for reusable treatments.
For photo PBR, UV mapping and committed texture sources, follow
`image-textures.md`; both routes obey the same consumer palette and surface
readability requirements.

Ready-made: `brass_polished()` and `copper()`. New work takes a library material,
`forge.bl.materials.get(<id>)`, with an id from `forge/materials/`.

**Stone comes in two kinds and they are not interchangeable.**
`stone_brick()` is masonry — regular courses. `rubble_stone()` is anything
piled or dry-laid — irregular Voronoi cells, per-stone value, recessed joints.
Brick texture on rubble gives a regular grid that reads as a tiling artifact at
game zoom.

`rubble_stone`'s `scale` is **cells per tile**. Scale 16 puts a stone at roughly
2 shipped px, which is hand-sized rubble; scale 5 gives quarter-tile blobs that
read as camouflage.

Cells are for laid or piled units. A surface that is one body, such as a melt, a
crust, slag, an ore heap, ash or water, draws no per-cell tone and no seam
network: at 64 px the net reads as paving or tiles (the crucible's melt crust,
the smelting furnace's charge, the stone crusher's ore bed). Draw it with noise
contours, flow-shaped patches and relief, as [belts surface](belts-surface.md)
does for water. Sparse cells that show no network, such as flecks, are fine.

Get variation from *inside* one material, not by scattering several materials
across the blocks — the latter lands the variation on object boundaries and
reads as confetti. Vary materials only at a scale that means something, such as
per course.

`metal(name, base_color, roughness=, grime=, wear=)` builds any other worn metal.
Two effects do the work:
- **grime** — object-space noise darkening recesses, breaking up flat panels
- **edge wear** — geometry pointiness brightening convex edges, so corners catch
  the light like a hand-polished machine

Roughness varies with the same noise so nothing reads uniformly shiny.

`emissive(name, color, strength)` for anything that should appear in the glow
pass. **Anything using an emissive material shows up in `glow` and nowhere
else's lighting** — the glow pass turns the sun and world off.

### Texture has a frequency ceiling, and it is about 16 cells per tile

**Work out what one shipped pixel is before choosing any noise scale.** The
sheet ships at the prototype's `scale` times the render density, 0.5 of 64
px/tile, so **32 px per tile and one shipped pixel is 0.031 tiles**. A surface feature needs about two of those to read as itself rather
than as grey mush, which puts the ceiling at roughly **16 cells per tile** for
anything meant to be seen.

The ceiling holds for every repeating pattern, not only material noise: cells
built in geometry, decals, tiles and mosaics. Give each cell at least two
shipped pixels, 0.062 tiles at that density. Space neighbouring cells' tones so
that each step survives the downsample and the grade. Steps too close together
merge into one flat colour, and a top step above the base colour clips toward
white. On a player-coloured part the game multiplies every step by the tint. A running figure's censor
broke this rule in v7. Its cells were 0.047 tiles, 1.5 shipped pixels, and
the owner saw neither them ("the pixelation is hard to see at game same") nor
their shades ("instead of a solid colour"). v8's cells are 0.094 tiles, three
shipped pixels, snapped to the sheet's pixel grid. They come in eight steps of
one tone, each 1.32 times the last, and the top step is the player's colour
itself. Judge a pattern on a game-size board before rendering the loop, with
the player's colour applied to a tinted part: `forge diag tint-options` boards
each option's frames that way.

Almost everything in `mat.py` was over it, and had been since it was written:
timber grain at 36/tile (0.93 shipped px), `rubble_stone`'s pitting bump at
`scale * 7.5` = 148/tile (0.22 px), `stone_brick`'s grit at 42/tile (0.32 px).
All of it averaged out in the downsample, so three materials shipped as flat
fills with a colour variation on them — and the reviewer asks for "more surface
texture", which is exactly what was there and exactly what could not survive.

The rule that falls out: **`surface()`'s `meso` octave is the one that ships and
`micro` is the one that never can.** `micro` is correct for *roughness*, where
the point is that no two square centimetres share a highlight and the eye is
meant to integrate it. It is worthless as a *bump*, where the point is that the
eye can name the surface. Drive visible relief off `meso`, or off a dedicated
coarse octave (`rubble_stone(pit_scale=)`, `timber(saw=)`).

The corollary is the same trade as `docs/history/learnings/masonry-timber-and-detail.md`'s
"a detail too small to be itself becomes an artifact", one level down: **fewer,
bigger, deeper beats finer.** A pit-sawn board reads as timber at 64 px because
of blade marks at a hand's spacing, not because of grain.

### A coating is a PATCH, never a second base colour

Whitewash, limewash, paint, render, tar, slip, pitch — anything applied *over* a
body material. Feeding it in as the material's `base_color` is the single
flattest thing a procedural material can do: it deletes the body everywhere at
once, so a whole object becomes one tone with noise riding on it, and the noise
is then the only variation the eye has to work with. It also throws away the
free hue break, because the body and the coating are almost never the same
family.

Author it as a **mask**. `mat.mud_plaster(wash_color=, wash=)` is the worked
example: a coarse Voronoi thresholded on its **per-cell** value, so a run of
cells coats together and the boundary is a cell wall rather than a noise
contour, with the lookup warped by a noise first or the cells read as a
straight-edged polygon net. `wash_scale` is cells per tile — at ~1/tile a
4-tile facade carries four or five cells and about half survive, which is the
two-or-three islands the eye can name. Keep the coating mix under 1.0 so the
body shows through, which is what a thinned coat does.

**`wash_scale` is set by the SMALLEST repeated member the material lands on,
never by the facade.** The ~1 cell/tile figure above is written about a 4-tile
wall. Hand the same material to a colonnade and each 0.60-wide pier falls
*inside one cell*, so the coat is all-or-nothing per pier and the run renders
as six differently-coloured piers — the matched-pair asymmetry
[building-doctrine.md](building-doctrine.md) bans, arrived at from a material
rather than from geometry. Size the cell so
the smallest member carries two or three islands (one temple build runs 2.2),
and raise the threshold with it, because more cells at a fixed threshold is
more coat and what must stay constant is how much body shows through.

Two scales, not one: hold the material's **repair-patch** mask finer than the
coating mask. At the same scale the two Voronois land on the same cells and
cancel into one soft field; a patch belongs *inside* a coated area.

**And a coating needs a VALUE step, not only a hue step, or it reads as a damp
stain.** A mask is necessary and not sufficient: a mud-brick house fed its
limewash the same colour it authored the parapet crest at, which measured
linear luminance 0.217 against a body of 0.212 — a 2% step — and the islands
were reported as damp patches, which is exactly what irregular blotches of a
different hue at the same value are. Author the coating clearly lighter (1.5–1.8×
the body's luminance is what read) and narrow the mask's threshold width, which
*is* the island's edge softness: a coat wearing off has a flake line, not a
gradient.

**Then gate it at the wall head, because one extrusion is usually a wall and a
roof.** A limewash is renewed where a hand reaches, so it stops at the head — and
the deck above it is normally the largest +Z plane in the sprite, i.e. the
surface p95 is made of. Ungated, brightening the coat enough to read on the walls
blows the roof in the same move. `mud_plaster(wash_head=, wash_head_fade=)` is
the object-Z gate; it fades the mask out below the head so the coat thins rather
than stopping on a ruled line.

### Weather a machine by part and by cause

One worn-metal noise over every surface averages to one brown at game size,
and the building reads as a single casting. The vanilla 2.0 refinery reads
because each part has its own finish and the wear is placed: pale plates with
dark seams, ochre pipes with a few large stains, dark tanks, one tank worn
through to rust, bright machined linkage and near-white top rims. A
manufactured part is a scale that means something, in the sense of the
per-course rule above. Give each part a finish role by name, such as machined,
painted, rusted, flaking or dark, and step neighbours apart in value first.
Put each wear feature where its cause is: grease below glands and swivels,
soot above reliefs and fireboxes, heat on hot runs, verdigris on copper and
brass where water stands (cold, sweating or leaking metal, never hot metal,
which a heat source dries), water marks below sills. Hold every feature under the frequency
ceiling. Parts of a turning assembly that swap places over the loop carry no
per-part variation ([gearing-drive.md](gearing-drive.md), shading closure).

Over the finishes, every worn metal carries the shared grime layer: runs
hanging from the lips above each face, packed grime, a dulling film and
soot. How a library material places each wear layer, and what a build supplies
for it, is [wear-by-cause.md](wear-by-cause.md); how its shader group is built and
wired is [materials-graph.md](materials-graph.md). The older `FORGE_WornMetal`
group builds the same layer by default; its inputs, presets and per-part
properties are in
[technique/machine-grime](../../model/recipes/technique-machine-grime.md).

### A material's grime/stain target is its FLOOR value, not a family reference

`mat.mud_plaster`'s second positional argument (`silt_color`) is what the body
mixes **toward** under `grime` and again under `stain`. So it is a bound on how
dark the material can ever render, and handing it the palette's family colour
because that is what the stuff is called will pin the albedo lever solid.

Measured on a mud-brick house's courtyard floor: the floor was authored at
0.44 of `NILE_SILT` and given `NILE_SILT` itself as its silt colour — **2.3×
brighter than its own base** — with `grime` at the 0.30 default. A third of every
floor pixel was therefore clamped to a colour no sink could reach, which is why a
sweep of the base moved 35 luminance levels, then 3, and the build's own note
concluded the lever had saturated. It had not. A genuinely dark wet silt plus
`grime=0.12` moved the same surface from median 53 to 21 and took the sprite's p5
from 29.7 to 19.3.

The same argument catches a **sign error** in any relief-plus-stain scheme: if
the stain target is brighter than the body, an object-Z ramp meant to put wet
dark silt in a trodden path renders the path *paler* than the dry ground round
it. That shipped for three revisions as "the path reads as a smear".

### A procedural pitch must be REGISTERED to the geometry it names

`palm_boards` counts boards across the member off **object** coordinates from
the world origin (`bm.emit` never bakes an origin), and hands each board a
deterministic tone plus a seam groove. Set the pitch to the pitch of a real
coursed geometry and both land for free — one tone per course, the groove in
the lap — which is how a thatched temple build gets per-bundle tonal variation with
no applied rectangle anywhere. Set it to anything else and every tone step and
every groove lands **mid-course**, i.e. a stripe drawn across a solid, which is
the failure the solid was built to remove.

Registration is arithmetic, not luck: derive the pitch as `datum / n` for the
integer `n` nearest the target so a board boundary falls on the feature line by
construction, and assert it. Corollary: N separately emitted objects do **not**
sample a procedural material differently — they share world coordinates — so
"give each course its own object for variety" buys nothing and costs N modifier
stacks.

### Boarding runs along a member, so LYING and STANDING are two materials

§ 6a's "one albedo per surface orientation" has a shape corollary for anything
`palm_boards`/`timber` is put on: `along` decides which axis the planks are
counted across, so one boarding material cannot serve a post and a sill. A door
threshold and a lintel on the jambs' `along="z"` get their seams counted across
x — four of them across a 0.10-deep sill — and the sill's top face renders as a
**grate of bars** in a doorway. Split by orientation: a beam laid along an
opening is one plank and wants its boards counted across the other axis, which
leaves grain and no seam at sprite size.

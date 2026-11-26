# Structures — footprint, rotation and the splitter

## The art stays inside the footprint — absolutely

A structure's art stays inside its entity footprint on **every** edge —
sides, bottom, along flow — with the outer faces VERTICAL on the footprint
edge. Battered or oversailing walls overlap the neighbour's sprite and read
as collision (user review, 2026-08-07; both canal structures shipped it and
both were rebuilt). The test for any crossing: **content may cross a
boundary only if that edge is guaranteed to present the identical content**
— in practice only the *connection* edges, where the companion run continues:

* **Wing-wall stubs** — the frozen section's own toe reaches u 0.522, which
  is exactly the profile every neighbouring canal tile presents anyway.
* **A door surround / pilaster proud of a gate face** — a few hundredths
  past the connection edge, over the run the entity joins.

**"The neighbour will draw the same solid" is NOT such a guarantee across
generic edges.** The 08-07 scheme put fat towers centred ON the tile corners,
betting every corner-sharing neighbour draws the identical mass; a plain
canal tile draws nothing there and the tower trespassed on it in the user's
08-08 screenshot. Both builds were re-cut: the corner pylon helper is now
a slender (0.200-wide) tower the caller INSETS fully inside its own
footprint, outer faces on the edges, battered on the outer faces only (an
all-face batter tapers a thin tower to a spike), never slumped (slump would
carry the face across the edge), based above `aperture_top` so it needs no
foot in the water. Two abutting buildings show a paired tower at the seam,
which is how real adjacent buildings look.

Each build's `_assert_cell` carries the containment checks (2b across flow,
2c along flow): everything except `Wing*` within footprint half-width +
slump, named exemptions listed per build.

**A directional mark on a roof is drawn IN the roof plane.** The camera looks
nearly straight down a roof, so an extruded post reads as a knob on a bar.
And it must survive the downsample as a *direction*: the culvert's barque
glyph (hull + prow stroke) read as brackets at 32 px/tile — the mark that
works is a bold arrow-hieroglyph, shaft along flow and a triangular head
~0.35 tiles wide at the downstream end (`GLYPH_PLANS` in both canal builds;
the splitter carries one per lane on its downstream roof slope, built into
the patch too so cargo never wipes it).

## The model turns, the rig does not

Same doctrine as a belt, and the reason a structure cannot use the turntable:
the sun and camera are fixed in the game world, so all four facings must be one
casting under one key. The build authors geometry facing **north** and rotates
the **objects** by `structure.yaw_for(direction)` (north 0, east −90, south 180,
west +90 — forge world has Factorio north at +y). Rotating objects carries
Object-coordinate materials round with them; rotating the rig would give four
different suns. `forge diag turntable` swings the rig and is diagnostic only.

**No ground squash.** A belt row is stretched 1/cos(tilt) because it *tiles*
(`forge.belt.ground_stretch`). A structure is drawn once, at one position, so it
keeps the ordinary foreshortened building projection. Squaring it would make the
gatehouse 41% too deep against the canal it stands on.

## The water aperture is a gate, not a hope

`lanes`, `aperture_half`, `aperture_z`, `aperture_top` declare the spans that
must stay clear of solid geometry — one lane for a 1×1 culvert, two at x = ±0.5
for a 2×1 divider. The build hands its massing to
`structure.aperture_intrusions` as `(name, u_min, u_max, z_min, z_max)` boxes in
canonical (north-facing) tiles and fails at `--stage structure-geometry`. A
lintel crossing the channel *above* the clear band is legal — that is what a
gatehouse is; a pier standing in the channel is not. Give the spec the canal's
frozen `CrossSection` and `check` also refuses an aperture wider than the
section's own `rim_inner`, so the opening can never cut into the bank the canal
hands over.

## What a SPLITTER needs that an underground belt does not

Four things, all found building a canal splitter against the machinery
a covered canal had already proved:

**Per-facing frames, and the two facings pose opposite problems.** An
Animation4Way may size each facing separately (`direction_tiles`), and a 2×1
building needs it. North/south spend their budget across the flow — the shadow
rule puts the divider at 5.5 tiles wide — while east/west turn the long axis
into the screen, where **depth buys screen height at the same rate as height**
(`v = 0.707*(y+z)`), so a 2.2-tile building needs 3.5 tiles of frame *height*
and only 4.25 of width. Derive both before rendering; they are not one number.

**A `structure_patch` takes NO shadow.** `structure.passes_for(cell)` is the one
place that says so, and the renderer and the packer both read it. The patch is
drawn on a layer **above the items**, so a baked ground shadow in it would be
painted over the cargo it exists to hide — a dark smear travelling along the
belt.

**The patch is the tall part of the SAME model, built by leaving the low members
out.** Not a re-crop and not a second model: the build takes `variant ==
PATCH_VARIANT` and never creates anything below the item band, so the two cells
are registered pixel for pixel and the join is invisible where they overlap.
Everything the patch contains must genuinely stand *in front of* cargo on the
far lane; a member below that band in the patch would be drawn over items it is
behind. Since our frames are centred, the patch frame is the same size as its
facing's — vanilla's is taller only because vanilla crops tight.

**Two lanes leave almost no bank between them.** At the frozen section's
`rim_inner` of 0.415, lanes at x = ±0.5 leave a shared bank **0.170 tiles wide**
— 5 shipped px. The aperture gate protects only `[aperture_z, aperture_top]`, so
the answer is a bridge pier: a narrow foot on the bank through the water band, a
corbel just above the waterline, a full-width shaft above that. Do not narrow
the entity to fit a prism between the channels.

**A structure meets its belt with a WING-WALL STUB of the frozen section, and
that is the fix for a jarring joint.** A gatehouse that stops against a flat
face leaves the belt's rim, bank and waterline ending on a straight cut at the
tile boundary. A canal stub helper sweeps the companion `CrossSection`
itself from the boundary into the pier base, so the joint is continuous by
construction rather than by matching numbers — one stub on an underground belt
(the mouth end), four on a splitter (two lanes × two faces). Two rules come
with it, both learned the hard way:

* **Banks only, never the trough.** A structure sprite draws *above* the belt
  sheet, so a stub carrying the section's bed lays a dry floor over the water
  the belt is animating, at exactly the joint the member exists to sell.
  `canal_stub` splits the profile at the two `bed_edge` stations.
* **The stub is exempt from `aperture_intrusions` and needs its own assert.**
  A channel's trough walls stand inside the aperture band by construction —
  that is what a channel *is* — so the water gate would refuse the canal's own
  section. The replacement gate measures the stub against the section it claims
  to be: it must reach the tile edge, and carry a vertex at every bank station
  to the section's own `tol`.

**Only LOW members can cover what is below a roof, and on an E/W splitter that
is most of the near lane.** `v = 0.707*(y+z)`, so height moves a roof *up* the
sprite: a canal splitter's rev. 1 canopy underside at z 0.810 drew its near
eave at v −0.205 while the near lane's canal ran down to v −0.721, leaving half
a tile of lane uncovered — and no width of roof reaches it. Cover it with
full-height members standing the whole tile along flow (the outer piers became
pylons and span v −0.820 → +0.064), not with a bigger canopy. The accepted
consequence is that the near lane's water is then *behind* them and does not
show; write that into the brief as a non-goal, because it contradicts "the
mouths stay open".

**A tall member added to a splitter breaks the patch, and the fix is the plan,
not a clip.** The patch must contain nothing below the item band. Turning the
divider's low outer piers into full-height pylons made them tall members, built
for both variants, so the patch reached below ground. Build the patch's copy
starting at `PATCH_Z` **on the plan the batter has already reached there**
(a batter-top helper) and the two variants stay registered pixel for pixel.

**A roofed bay is darkened twice.** `mat.surface` darkens by real AO, so a wide
`ao_distance` reads a covered bay as one enormous cavity on top of the shadow
the renderer has already put there. On the divider that held 45% of the sprite
under luminance 48; cutting the probe from 0.18 to 0.09 tiles fixed it. A
building with a covered space wants a small AO probe, and that is a consequence
of the form, not a retune.

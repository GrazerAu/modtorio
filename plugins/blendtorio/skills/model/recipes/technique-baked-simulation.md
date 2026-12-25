---
name: technique/baked-simulation
kind: technique
status: candidate
intents: fluid, liquid, water, molten metal, melt, slag, pour, thin stream, tap, casting, filling a mould, fluid physics, fluid simulation, mantaflow, liquid surface, stirred liquid, sloshing, churn, splash, foam, vortex, swirling tank, mixer liquor, liquid in a moving or tumbling vessel, loop a fluid simulation, seamless fluid loop, bake a simulation into the source
impl: forge/bl/geonodes.py
last_verified: 2026-12-25 (the pour against the reverberatory furnace's tap; the bakes on 2026-10-22 against the exemplar, docs/evidence/mixer-liquor-sim-2026-10-18, and the contact chamber's well, docs/evidence/contact-chamber-well-sim-2026-10-22)
summary: Every visible liquid that moves is simulated. Bake the solver against the master's own moving parts, ship its solved meshes one per frame, and close the loop by blending level sets of the loop's first frames with the frames that follow its last.
---

# A liquid simulated into the loop

WHAT
: A liquid that is stirred, sloshes, pours or fills, shipped in the source as solved meshes that
  loop with the building.

APPLIES WHEN
: The camera can see a liquid that moves in any way: a moving part drives it, its vessel moves, or
  it flows, pours, fills, drips or bubbles. A stirred or sloshing body follows the steps below. A stream only a few
  hundredths of a tile wide follows [A thin pour](#a-thin-pour).

DO NOT APPLY
: A liquid nothing moves: it lies flat, so model its level. Water drawn on a belt or a belt
  structure: [class-belts-structures.md](../../forge/references/class-belts-structures.md).
  Steam and smoke:
  [technique-steam-loop.md](technique-steam-loop.md). Liquid the camera cannot see.

## PREFERRED METHOD

1. Bake in a copy of the master under `_workspace/evidence/<experiment>/` in the store. Parent the
   colliders to the master's own moving part, so the liquid and the blades share one clock.
   Hidden box paddles on that part, sized to its sweep, are what throw the liquid: thin real blades
   alone only swirl it. Turn the domain's obstacle fractions off (`use_fractions`): in the contact
   chamber's well they lost two thirds of a charge in 48 frames, against a quarter without. An
   inflow sized to the loss that remains holds the level, out of the camera's sight or as the
   building's own fill, such as the chamber's burst at each dock.
2. A vessel that moves bodily, such as a well in a tumbling sphere, is solved in a domain that
   moves with the vessel's centre but does not turn. The vessel's parts turn inside it as they do
   in the world, and scene gravity is keyed per frame to g minus the centre's acceleration, which
   Mantaflow follows frame by frame. Build a fixed-shape vessel as planar obstacles
   (`use_plane_init`), each face set out from the cavity by the 1.732 cells the solver marks
   solid: the volumetric inside test cost 12 times the rest of the step. The solver flood-fills
   obstacles from the domain's boundary and deletes the liquid in any cavity they seal, so give a
   closed vessel a vent of at least 1.6 cells' radius to the boundary.
3. Run one loop of warm-up before the loop and 12 frames after it; with an inflow holding the
   level, run two and start the charge near the level it settles at. Set the moving part's
   extrapolation to linear for the bake, and check that its pose at frame `f` and `f + LOOP` agree.
4. Calibrate at resolution 48 to 64 (about three minutes for the mixer, ten for the chamber), then
   bake at 96. The mesh's volume falls while the vessel moves fast and recovers at rest, so compare
   levels at the same phase of each loop. Set the charge's starting height so the liquid settles at
   the design level, and lift each frame by its remaining drift.
5. A stirred liquid never returns to its start, and no solver loops. Mesh every frame from its
   level set with Blender's bundled `openvdb`, and for frames `1..12` blend the level set of frame
   `LOOP + f` into that of frame `f` by a smoothstep weight. The solver's surface stands a cell or
   two into its obstacles, so in a closed vessel first intersect each frame's level set with the
   vessel's true cavity, a few millimetres inside its walls: the chamber's ran through the
   viewport's bezel and frame ring out of sight. Frame 72 then hands on to frame 1 as
   it would to frame 73. Meshing every frame the same way keeps their finish alike. Assert the
   wrap is no larger than the median frame step.
6. Keep only what the camera can see, decimate each frame to about 50,000 faces, and save the
   source compressed. For small shapes use `geonodes.flipbook`: one object holds them all and shows
   each on its own frame. Pass `first` as the loop's first source frame, 0 unless the build sets
   `source_frame_range`. The furnace's pour is 24 shapes of 3,600 to 12,100 faces. For the heavy
   frames of a bake each frame is one object keyed visible on its own frame alone, with constant
   interpolation; frame 1's object is visible again on `LOOP + 1`. Forge mutes these keys in the
   passes that exclude the objects. An object linked into a light's receiver collection joins it as
   an include entry, and a light with one lights its includes alone, so set every entry's link state
   to exclude afterwards: the chamber's first v12 lit only its liquid with the fills.
7. The liquid has no colour of its own when the recipe colours it. The base draws a dark, glossy,
   partly clear liquid with white foam where pointiness and a fine noise agree. The tint pass draws
   its emission, dimmed in folds by ambient occlusion and held low under foam, so the recipe colour
   follows the churn ([model-glow.md](../../forge/references/model-glow.md)). The
   glow pass draws every emission it sees, so a liquid that lies over glow-pass emission takes a
   mask in the glow pass alone: an object per frame sharing its mesh and its visibility keys, black
   and passing about 0.15 of what lies behind.

### A thin pour

A thin stream falls between Mantaflow's cells. Run it as particles in Python outside Blender, with
the model's own sizes and the motion of its moving parts. The furnace's stream took particles
0.0055 apart, and four loops ran in about 15 seconds.

1. Run a few loops, each from the last one's end, and keep the last. The furnace ran four. Compare
   the last two, and run more when they differ. Give every particle a heat that falls with time and
   store it as `melt_heat`: Cycles reads `heat` as smoke.
2. Mesh the falling liquid each frame from a smooth distance field. Stretch falling particles along
   their speed so the stream does not break into beads, and drop lone strays.
3. Over the loop's last six frames blend its field into that of the loop before, so the end grows
   into the beginning.
4. In the vessel take the surface's height instead of a mesh, and let it settle into the solid
   piece that leaves. That piece cools by [finish-cooling-metal.md](finish-cooling-metal.md).
5. Show the shapes with `geonodes.flipbook`, its `first` set as in step 6 above. Leave the pour out
   of the idle state, or a stopped building shows a stream that hangs in the air.

REUSABLE IMPL
: `forge/bl/geonodes.py` (`flipbook`) shows the shapes. The solvers are prior art, not an API.

LOCAL EXEMPLAR
: A copper mixer's liquor-simulation pass, with its bake script beside its
  evidence. Prior art: both name the kettle's objects.
: The moving vessel: a contact chamber's well-liquid pass, with the bake, seam
  and close-up scripts beside its evidence.
: The thin pour: a reverberatory furnace's tap, `melt_sim.py` and `melt_mesh.py` in its bundle's
  `authoring/`. Both carry the furnace's own sizes.

AVOID BY DEFAULT
: Keeping only a height field of the solver's surface on the old liquid. Smoothed and clamped to
  hold the loop, it lost the splash and foam that make the liquid read; the first mixer attempt
  shipped a pattern on glass.
: Shipping the domain, the cache or a mesh-sequence modifier. The cache is gigabytes, and a render
  would resimulate or read it per frame.
: A shadow-catcher plane of the source's own, emission set in the compositor or a fixed liquid
  colour. The rig's `FORGE_Ground` catches the shadow pass, and the recipe tint owns the colour.

EXCEPTIONS
: A liquid that fills or drains within the loop keeps the solver's level and needs a seam only
  where it returns to the start.

VERIFY
: The wrap against the median step, printed by the pass. Close-ups through the window at four
  phases beside the reference, rendered with the preview tint on the emission. Then the packed base
  and tint frames at game size, and the source's size.

PROMOTE
: Move the level-set seam into `forge/bl` with the next building that bakes one, and the particle
  solver with the second building that pours.

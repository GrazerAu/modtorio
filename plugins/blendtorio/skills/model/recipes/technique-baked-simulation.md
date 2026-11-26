---
name: technique/baked-simulation
kind: technique
status: candidate
intents: fluid simulation, mantaflow, liquid surface, stirred liquid, sloshing, churn, splash, foam, vortex, swirling tank, mixer liquor, liquid in a moving or tumbling vessel, loop a fluid simulation, seamless fluid loop, bake a simulation into the source
impl: none
last_verified: 2026-10-22 (against the exemplar and its bakes, docs/evidence/mixer-liquor-sim-2026-10-18, and the contact chamber's well, docs/evidence/contact-chamber-well-sim-2026-10-22)
summary: Bake the solver against the master's own moving parts, ship its solved meshes as one object per frame, and close the loop by blending level sets of the loop's first frames with the frames that follow its last.
---

# A stirred liquid baked into the loop

WHAT
: A liquid that a stirrer visibly churns, splashes and foams, shipped in the source as solved meshes
  that loop with the building.

APPLIES WHEN
: A building shows an open or windowed liquid whose motion the camera can read, and a moving part
  in the source drives it or the vessel itself moves.

DO NOT APPLY
: Still or slowly rising liquid: animate the level or a shader. Steam and smoke:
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
   source compressed. Each frame is one object keyed visible on its own frame alone, with constant
   interpolation; frame 1's object is visible again on `LOOP + 1`. Forge mutes these keys in the
   passes that exclude the objects. An object linked into a light's receiver collection joins it as
   an include entry, and a light with one lights its includes alone, so set every entry's link state
   to exclude afterwards: the chamber's first v12 lit only its liquid with the fills.
7. The liquid has no colour of its own when the recipe colours it. The base draws a dark, glossy,
   partly clear liquid with white foam where pointiness and a fine noise agree. The tint pass draws
   its emission, dimmed in folds by ambient occlusion and held low under foam, so the recipe colour
   follows the churn ([glow-and-emissive.md](../../forge/references/glow-and-emissive.md)). The
   glow pass draws every emission it sees, so a liquid that lies over glow-pass emission takes a
   mask in the glow pass alone: an object per frame sharing its mesh and its visibility keys, black
   and passing about 0.15 of what lies behind.

REUSABLE IMPL
: none

LOCAL EXEMPLAR
: A copper mixer's liquor-simulation pass, with its bake script beside its
  evidence. Prior art: both name the kettle's objects.
: The moving vessel: a contact chamber's well-liquid pass, with the bake, seam
  and close-up scripts beside its evidence.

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
: Move the level-set seam and per-frame objects into `forge/bl` when a second building ships a
  simulation.

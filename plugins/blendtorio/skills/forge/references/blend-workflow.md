# Authored `.blend` workflow

## Candidate

Inspect an existing source with `forge inspect <file.blend>` and open it in visible Blender.
The result includes bounded scene, material, UV, lighting and compositor diagnostics, with a path
to complete evidence. Use `--object "<name>"` or `--material "<name>"` for a specific question.
Read a named section of that evidence when rows are omitted. Unchanged saved bytes reuse the
result. Saving an edit or changing a listed external dependency invalidates it.
`--refresh` forces collection when needed.
For a revision, continue from the existing candidate or copy the approved master when starting
a candidate. Save a separate checkpoint before changing accepted work. Keep the original
unchanged. For a new asset, create the candidate directly in Blender. Save and reopen the candidate
before rendering so the image comes from the file being reviewed, not unsaved session state.
Keep the candidate, its checkpoints and the passes that made it in the bundle's `candidate/`
folder: `forge review --source` refuses a candidate outside the build's bundle, and `forge run`
renders only the pinned master. A content root made elsewhere to render a candidate before its
promotion is scratch and never the source of committed mod files.

Change geometry, materials and object animation in that visible `.blend`. Incremental Python edits
through Blender MCP are allowed. Make a revision in the scene itself, not by editing the bundle's
authoring scripts or a shared part, look or helper and re-running them. Mirror a kept change into
the pass source once, when the owner approves the batch ([iteration](#owner-directed-iteration)).
Inspect each modelling pass and preserve unaffected objects,
datablocks and linked dependencies. Do not rebuild the entire model with Python or replace the
authored `.blend` with a generator. Purging the scene and re-running a construction pass to apply
a change is such a rebuild: it discards edits the user saved in Blender and every local fix made
since. A script may generate one parametric component ([house rules](modelling-house-rules.md))
whose data is swapped into the existing object. When the user edits the model by hand, they save
the candidate and that saved file is the new starting point. Render and packing scripts consume
the saved source. The legacy
procedural pipeline remains available to render existing builds.

Before live edits, follow [the MCP identity check](mcp-session.md). Use its bounded identity
result for connection questions and the saved inspector for asset questions.

**Refine existing forms first.** During refinement, identify the existing object and region responsible
for the visible defect. Improve its shape, topology, modifier stack or material before adding geometry.
Do not cover unresolved proportions or crude surfaces with decorative meshes. Use local edits for
revisions. A script that clears the scene is a new-build operation, not a way to apply a local fix.
Every pass that clears the scene or removes tagged objects refuses to run without `--new-build`,
an unused candidate path and a clean unsaved scene, as the contact chamber's pass 01 does. Its later construction passes check named inputs and surviving object references before
removing their tagged objects. Replay is blocked when later stages exist. Revise those scenes locally:
build the new mesh with the pass's own helpers and swap its data into the existing object, keeping
the object, modifiers, materials, custom properties and parenting. Re-run the steps that read
geometry, such as anchors and wear, on the changed objects only. At batch approval, make the same
change in the pass source so a later new build agrees. A helper that a replay calls creates only what is missing.
Rebuilding an existing material or node group undoes every later pass that changed it. The contact
chamber's `review_chamber.weathering` check fails a worn material pointed back at the bare shared group.
Untagged local additions are not failed-pass debris. Recover an interrupted pass from its checkpoint
or inspect its exact changes before removing anything.

Each new visible object must represent a distinct component from the brief's detail allow-list
([briefs.md](briefs.md)). Temporary construction helpers are allowed.

Select regions by meaning and verified geometry. After topology changes, remap or reacquire the
selection rather than reusing stale component indices. After a bmesh delete, keep references to the
vertices you add, because their index order no longer follows creation. Make one coherent local edit, then compare
the affected views at the intended viewing size. Retain it only when the defect improves without
losing accepted detail.

Check the saved candidate using `forge review <build> --source <candidate.blend>`.
It measures construction and renders game-size evidence. Its packet is the only image source for a
critique and for the owner's approval. During [owner-directed iteration](#owner-directed-iteration),
`forge review ... --preview` is the image source. Render previews, composites and glow frames
through Forge's rig and sun, never a scratch camera, light or compositing script. When the brief gives part of
the look to layers the game draws over the sprite (plant sprites, god rays, overlays), every image
shown to the user is that frame with those layers composited by the bundle's own preview script,
with the build cut wherever it stands in front of a layer; a bare model render is never the user's
preview of such a build. A bundle without that script gets one before the first preview. Read sizes, tones and
positions from the packet's measurements and from scripts rather than judging them from images.
Critiques follow [the critique loop](asset-release-gate.md#critique-loop); a full
[native review](asset-release-gate.md#native-capture) runs only when the user asks.

A candidate built from a supplied model is judged bare as well as dressed. Before each review,
compare the model with its gear hidden against the supplied model, close up from each side and in
its working poses, such as a unit's gait frames. A game-size board under gear does not show a
warped body. Anything fused into the supplied mesh that is not the subject, such as a load, straps
or ropes welded into a hide, is a finding: cut it out and model it again as its own object, or
name it in the brief as kept.

When a defect survives two revisions, compare the open candidate with the last good capture,
`python scripts/review.py <build> --revision <rev> --out <dir> --baseline <good>/manifest.json`,
which writes `comparison.png`, and name the cause the comparison shows before the third attempt.

## Owner-directed iteration

A batch is the owner's run of directed changes to one candidate, from their first change request
until they approve the result or move to another asset.

- When a request gives a duration, such as "a 30-minute loop", ask once whether it means the
  animation's length or your working time.
- Save the candidate with the whole-asset scene active, and send a game-size image of the whole
  asset with every handoff.
- When the owner supplies geometry, such as a curve, mesh or `.blend`, save it unedited as a
  `.blend` in the bundle and declare it in `review.json`
  [`supplied_geometry`](build-contract.md#review-declaration). Review and preview then fail a
  supplied object the candidate moves, rescales, edits or drops without a listed reason. Send the
  owner the kept, changed and replaced table the preview prints.
- Revise the meshes the owner names and keep every other feature. Never delete a part with its
  details and rebuild it.
- Do not deliver a critique round before its verdict arrives. When one is still pending, say so.

For each change in a batch:

1. Make the change in the scene and save the candidate.
2. Run `forge review <build> --source <candidate.blend> --preview`. It renders base frame 0 of
   every shipping view at game size from a snapshot of the candidate, writes no packet and changes
   no review state, so you can keep editing while it runs.
   For footprint or proportion changes, use the preview's registered base grids to check
   [footprint occupancy](projection-framing.md#framing) before handoff.
3. Send the owner the preview image, one line per change made, and the result's straight-outline
   share beside the vanilla peers. When the value is well beyond the peers, say what the model
   does about it.

A change to object animation needs motion to judge, so run the full review for it and send its
`loop.gif`. When the look depends on prototype Lua, a runtime light or a layer the game draws over
the sprite, say that the preview cannot show it and that the batch-end capture will.

When the owner approves the batch, run these once, in this order:

1. The full `forge review`, its findings and the critique re-check. Mirror kept changes into the
   pass source.
2. Where the in-game tools are available, capture the candidate in game: its packet's sheets laid
   over the committed runtime ([mod handoff](mod-handoff.md#in-game)).
3. Send the package: the packet's board, the capture, and the richness rows as the
   [form checkpoint](#form-checkpoint) shows them. A finding from that review goes back to the
   owner with its fix.
4. Once the owner accepts the board and the capture: `forge review <build> --accept-owner`,
   `forge promote <build>`, `forge run`, the boards and the canonical mod install.
5. `forge status <build> --consumer <folder>` on the deployed folder, then the records and the
   commit.

## Form checkpoint

Before repeating hardware or polishing materials, save a checkpoint and inspect the primary form
through the shipping camera. The checkpoint includes the proof element: the hardest element of
the [technique plan](briefs.md#technique-plan), built to finished geometry and material. Every part
added after the blockout is added finished, as its plan row's `Finish` says: its section, its
material, its wear and its game-size detail in the same edit. Only the agreed blockout masses may
stay plain until the form is agreed. A revision that replaces a master's structure first lists
the master's character props, such as shades, cloths, plants and rooftop goods, and carries each
into the candidate or names it in the brief as dropped; a rebuilt compound that left them out read
to its owner as "missing so much of the life of the original". Keep these images with the
candidate's evidence:

- A clay render with the ground footprint, entity origin and front direction labeled. Show
  collision and selection bounds separately when they constrain the brief.
  Check [footprint occupancy](projection-framing.md#framing) against the brief.
- The main body's silhouette without fittings, and the complete assembly, at actual game size.
- The assembly beside equivalent vanilla buildings and accepted mod peers at the same screen scale.
  Name each peer's role.
- The proof element in a close-up and at game size, beside the target its technique plan row
  names.

Prepare the checkpoint with `forge review <build> --source <candidate.blend> --form`. Declare
the main body and proof element's objects in `review.json` and supply the brief's linked
comparisons. Run the [independent form critique](asset-release-gate.md#critique-loop) before
repeating the hardware or applying finish across the build. Record it with
`forge review <build> --critique <file.json>`. Fix observed form issues at this checkpoint.
Show the owner the form and its comparisons, with any form decision that needs their approval.

Compare with the concept in this order, and finish each level before starting the next: each
building's plan angle and position, the plot outline and silhouette, tone and contrast, then
detail. A layout that reads flatter than the concept is first a plan-angle or placement
difference; measure the concept's angles before attributing it to the camera. Before copying a
feature that looks like an image-generation artifact, such as a wing that wraps round a corner,
ask the owner whether it is intended.

Record which regions establish the brief's ranked dominant features and intended occupied mass.
Check depth, support, overlap, access routes and the screen size of instruments and connections.
Resolve weak proportions or ambiguous equipment before adding detail. A closed-solid count or
successful connection test cannot clear this visual checkpoint. Do not impose a universal
footprint-fill ratio. Ground occupancy and projected image bounds answer different questions.

Repeat the visual checkpoint and independent form critique after a substantial proportion change.
Apply fixes within the approved brief. If the brief's constraints conflict, state the conflict and
its effect before changing the intended outcome.

## Continue after an interruption

Update the asset's existing work-state section or file before a handoff or compaction. Keep only
the saved candidate and checkpoint paths with their digests, the current build name, affected
objects and helper ranges, the last good image paths, and unresolved checks with the next local
edit. Replace stale state instead of appending a session history. On resume, verify the open source
with the MCP identity check and read the affected ranges. Do not reload all passes or unchanged
guidance to reconstruct the previous session.

Keep the session's own context small. Open one downscaled board per version rather than every crop,
and leave detailed judgment to the critique. Start a fresh session at a phase boundary, such as an
approved form, approved materials or an approved batch, with the brief and work state as the
handoff. An agent cannot start one, so at each such approval update the work state and end the
reply by asking the owner to start a fresh session for the next phase.

Keep design intent in the bundle's `brief.md`, manufactured-part grouping and joint declarations in
`review.json`, and execution-specific notes in script docstrings. Do not copy the same inventory
of visible parts into each location.

## Manufactured parts

Declare each major part's manufacture in `review.json` through `construction_parts`.
Use `solid` for each continuous casting, angle section, turned part or folded sheet.
Use `assembly` for physically separate parts and state their joints in `joint_reason`.
Model integral lips, ribs, recesses and mounting bosses within the manufactured solid.
Give separate hardware and fitted joints their actual openings and seats.

For repeated manufactured parts, prove one representative part before applying the pass throughout
the asset. Check the requested joints, longitudinal seams, fasteners, shading and clearance in a
close-up and at game size. Record any deliberate omission against the brief before expanding it.

The review process measures evaluated solids for one connected closed surface, welded
seams, consistent normals and nondegenerate faces. Joining disconnected meshes fails.
Tag added solids with `forge_construction=solid` so undeclared additions fail coverage.
The shared closed-revolution helper in `forge.construction` supplies welded seams and
single axis poles. Asset helpers must use it when authoring turned solids.

Declare close-up and wireframe PNGs in `construction_evidence`. Capture them from the
saved candidate during its `review_evidence` callback, after measurements pass. Inspect these images for deliberate
thickness, material joints, mounting and purposeful form. The topology check cannot
establish those visual qualities.

## Register an accepted source

Declare the canonical master as a `BlendSource` with its expected SHA-256 digest.
After an optional native PASS, `forge promote <build>` copies accepted bytes to that
master and updates its guarded literal adapter pin. Use:

- `open-scene` when the complete file is the authored scene and its world/action configuration is
  authoritative; declare `scene=` when the file contains multiple scenes;
- `append-collection` when named collections are reusable assets entering Forge's standard scene.

External textures and linked libraries are part of the source graph. Missing dependencies fail before
rendering.

## Lookback after promotion

The user's approval of the master starts the lookback. Nothing before it waits on one. Once the
master is committed, review the asset's history: its review packets, the bundle log, the brief's
owner corrections and the build scripts. Then hand back a lookback report with three lists:

- Issues: every finding and owner correction, marked fixed (with commit), waived (with the
  owner's words) or open. Recommend where each open one goes.
- Library candidates: each part built inline rather than by a shared part builder, and each
  material made inline rather than from a shared look, marked promote, keep local (with the reason)
  or already shared. Recommend what to promote and to where, per
  [reuse-workflow.md](reuse-workflow.md#package-an-authored-component).
- Doctrine: each owner correction not yet in the recipe or check that owns it
  ([reuse-workflow.md](reuse-workflow.md#preserve-a-finding)), with where it goes.

The report recommends; promotions and doctrine edits wait for the user's choice.

## Render safely

Load into a disposable process or scene. Never save over the master during rendering. `preserve`
permits no source mutation; `extend` may add declared render effects but may not alter original
datablocks or construct model geometry.
`replace` requires explicit user authorization and a matching old digest. These modes control render
loading, not how the candidate is authored.

After rendering, validate that the master digest is unchanged and that required materials, images,
modifiers, constraints, hierarchy and animations remain available.

`forge new <build> --source <master.blend> --tiles WxD --height H` writes the adapter
`<bundle>/builds/<build>.py`, pinned to that master's digest, with fixed or cardinal views and
open-scene or named-collection loading. It refuses a master outside a bundle
(`<content>/<project>/<bundle>/`) and an adapter that already exists. Without `--source`,
`forge new <build> --project <project> --tiles WxD --height H` creates the bundle itself: an empty
standard-scene master, the pinned adapter, `brief.md` and `review.json`. `forge run <build>...`
runs several existing adapters in turn and stops at the first failure.

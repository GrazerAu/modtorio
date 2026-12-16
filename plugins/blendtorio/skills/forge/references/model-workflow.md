# Model workflow

Read when: creating, revising, checkpointing or promoting a candidate `.blend`, choosing where a
part comes from, or recording a reusable part or rule.

## Modelling boundary

The saved `.blend` is the only source of geometry, UVs, modifiers, rigging, animation and material
assignments. Choose each part's source in this order:

1. Append it from `_library/` first: `forge library append <asset> [--at x,y,z]`.
2. Use Image-to-3D or a sculpted mesh (`forge scene import-mesh`) for ornate or organic shapes.
3. Use modifiers and live Blender polish for hero silhouettes.

Do not write a per-build Python script that rebuilds the model, and do not add speculative
generators under `forge/bl/parts/`. Raw `bmesh` construction and the ban on booleans apply only
to engine code under `forge/bl/`; in a live session use Blender's own tools.

## Library append

`forge find "<component and intent>" --build <build>` lists library MODELS and MATERIALS first.

```powershell
forge library list --project <project>
forge library append <id> --project <project> --at 1.5,0,0
forge library append <project>-materials --material <class>.<variant> --material <class2>
forge library append <project>-materials --material <class>.<variant> --moving
forge library append <id> --into <bundle>/candidate/<candidate>.blend
```

- Append copies the asset into the scene; it never links. A repeat append reuses the same mesh,
  material and image datablocks instead of making `.001` copies, and each append gets its own
  collection and objects to place. The default target is the live session; `--into` writes a
  saved candidate headlessly.
- A part that moves takes the `|moving` twin of a library material (`--moving`). Tune one object
  with Object Attributes (`forge_clean`, `forge_tint` with `forge_tint_k`, `forge_scale_log`),
  never with a copied material.
- Library and master `.blend` files keep textures unpacked, on relative paths into
  `<content>/textures/`. `forge validate` records what a master reads in `<stem>.deps.json`;
  a record made for other bytes of the file is refused.
- `forge library index` checks every receipt against its file before you rely on an asset.

## Imported and swapped meshes

`forge scene import-mesh <glb|obj|fbx> --tiles W` keeps mesh objects only, scales the import so
its wider side spans `W` tiles, centres the footprint on the origin at Z=0, strips the imported
materials and reports non-manifold, boundary and wire edges. `--decimate N` and `--fill-holes`
are opt-in because they can close an intended opening or break a clean UV layout. Clean the
result, give it library materials and judge it at game size like any other part.

`forge scene swap <object> --from <file.blend|mesh>` replaces one object's mesh in place and keeps
its transform, modifiers and material slots. Use it to revise one part without rebuilding.

## Candidate

- Inspect a source with `forge inspect <file.blend>` (`--object` or `--material` for one
  question) and open it in visible Blender. Unchanged bytes reuse the result; `--refresh` forces it.
- For a revision, continue from the current candidate or copy the approved master. For a new
  asset, start from `forge new` and save and reopen before rendering so images come from the
  saved file.
- Keep the candidate in the bundle's `candidate/` folder. `forge review --source` refuses a
  candidate outside the bundle, and `forge run` renders only the pinned master. A content root made
  elsewhere for a pre-promotion render is scratch.
- Before the first edit of a session, the live session saves one Zstd-compressed checkpoint of the
  open file and names it in the reply under `forge_checkpoint`. Restore it by hand when needed;
  nothing reloads it.
- Follow the identity check in `model-mcp.md` before live edits.
- Revise locally: change the object, region, modifier stack or material causing the defect before
  adding geometry. Do not cover bad proportions with decoration. Keep unaffected objects,
  datablocks and dependencies. A pass that clears the scene is a new-build step, not a fix.
- Each new visible object is a distinct component from the brief's allow-list (`model-briefs.md`).
  Temporary construction helpers are fine.
- After a topology change, reacquire selections rather than reusing stale indices.
- A candidate built from a supplied model is judged bare as well as dressed. Anything fused into
  the supplied mesh that is not the subject is a finding: cut it out and model it separately, or
  name it in the brief as kept.
- When a defect survives two revisions, compare with the last good capture
  (`python scripts/review.py <build> --revision <rev> --out <dir> --baseline <good>/manifest.json`
  writes `comparison.png`) and name the cause before the third attempt.

Every image shown to the user comes from `forge review` packets or `--preview`, through Forge's
rig and sun, never a scratch camera, light or compositor. When the brief gives part of the look
to layers the game draws over the sprite, every preview composites those layers through the
bundle's preview script. Read sizes, tones and positions from the packet's measurements.

## Owner-directed iteration

A batch is the owner's run of directed changes to one candidate, until they approve it or move on.

- When a request gives a duration, ask once whether it means the animation's length or your time.
- When the owner supplies geometry, save it unedited as a `.blend` in the bundle and declare it
  in `review.json` `supplied_geometry` (`render-contract.md`); send the kept, changed and
  replaced table the preview prints.
- Revise the meshes the owner names and keep every other feature.
- Do not deliver a critique round before its verdict arrives.

For each change: make it, save the candidate with the whole-asset scene active, run
`forge review <build> --source <candidate.blend> --preview`, and send the preview image, one line
per change and the straight-outline share beside the vanilla peers. Animation changes need the
full review and its `loop.gif`. Say when the look depends on Lua, a runtime light or a game
overlay the preview cannot show.

When the owner approves the batch, run once, in order:

1. The full `forge review`, its findings and the critique re-check.
2. `forge capture <build>` for the in-game day/night preview (`review-gate.md`).
3. Send the package: board, capture and richness rows.
4. After acceptance: `forge review <build> --accept-owner`, `forge promote <build>`, `forge run`,
   the boards and the consumer install.
5. `forge status <build> --consumer <folder>`, then the records and the commit.

## Form checkpoint

Before repeating hardware or polishing materials, save a checkpoint and run
`forge review <build> --source <candidate.blend> --form`. Declare the main body and proof element
in `review.json`. Keep:

- a clay render with footprint, origin and front labelled;
- the main body's silhouette without fittings and the full assembly, at game size;
- the assembly beside vanilla and accepted mod peers at the same scale, each peer's role named;
- the proof element (the hardest row of the technique plan, built finished) close up and at
  game size beside its target.

Every part added after the blockout is added finished. A revision that replaces a master's
structure lists the master's character props and carries each one over or names it as dropped.
Compare with the concept in order: plan angle and position, outline and silhouette, tone, detail.
Ask before copying a feature that looks like an image-generation artifact. Run the independent
form critique (`review-gate.md`) and repeat it after a substantial proportion change.

## Continue after an interruption

Before a handoff or compaction, replace the bundle's work state with: candidate and checkpoint
paths with digests, build name, affected objects, last good images, open checks and the next
edit. Open one downscaled board per version. At an approved phase (form, materials, batch),
update the work state and ask the owner to start a fresh session.

## Manufactured parts

`construction_parts` in `review.json` is optional. Without it, `Body` and `Moving` meshes and
`solid`-tagged objects default to `solid`, and `Props`, `Glow`, effect-only and `FORGE_` objects
default to `assembly`; an explicit entry overrides its selector. Topology checks always run.

- `solid`: one casting, section, turned part or folded sheet; one connected closed surface with
  welded seams, consistent normals and no degenerate faces. Tag added solids
  `forge_construction=solid`. Turned solids use the closed-revolution helper in
  `forge.construction`.
- `assembly`: separate parts with their joints stated in `joint_reason`.
- Prove one representative repeated part close up and at game size before repeating it.
- Declare close-up and wireframe PNGs in `construction_evidence` and inspect them.

## Register and render

Declare the master as a `BlendSource` with its SHA-256. `open-scene` uses the whole file (declare
`scene=` for several scenes); `append-collection` brings named collections into the standard
scene. `forge promote <build>` copies the accepted candidate to the master, updates the pin and
moves the approved previews beside it.

Rendering loads a disposable copy and never saves the master. `preserve` permits no source change;
`extend` may add declared render effects; `replace` needs the user's authorization and the old
digest. Missing dependencies fail before rendering.

`forge new <build> --project <project> --tiles WxD --height H` creates a bundle with a
compressed standard-scene master, adapter, `brief.md` and `review.json`; `--source <master.blend>`
adopts an existing master instead. It refuses an adapter that already exists.

## Reuse decision

Every brief records one: **reuse** (names the library asset, function or collection), **extend**
(names it and the missing parameter; extending something another build uses needs the user's
approval, otherwise copy it into this bundle), or **new local** (why nothing fits).

Keep geometry that depends on a building's dimensions local on first use. A second real consumer
triggers a promotion review. Author a detachable object straight into the library when it reads
no host dimensions.

A library model is one asset per `.blend` at `<content>/[<project>/]_library/models/<cat>/<id>/`
with `<id>.blend`, `preview.png` and `receipt.json` (`sha256`, `donor`, `catalog`, `origin` at the
plan centre on Z=0, `bounds_tiles`, `ground_contact`, `moving_safe`, `requires` UV maps and
attributes). Strip host coordinates, cameras, lights and unrelated data; append it into a fresh
scene and check placement, scale, materials and topology before indexing it.

## Save a rule or finding

Search first and update the owning recipe. Otherwise add one file under
`skills/model/recipes/` following `RECIPE-FORMAT.md`, near 300 words, `candidate` until the
user adopts it. Verify with `forge find --recipes check`.

| The finding is | It goes to |
|---|---|
| Decidable by a machine | A check or refusal |
| About one function | Its docstring |
| About one kind of element | That element's recipe |
| About one project's look | Its `style.json` or `STYLE.md` |
| About one build | Its `brief.md` or `log.md` |
| A judgement for every asset of a class | The class reference, with owner approval quoted in the commit |

## Lookback after promotion

After the master is committed, review the packets, log, owner corrections and source. Report
three lists: issues (fixed with commit, waived with the owner's words, or open), library
candidates (promote, keep local with reason, or already shared) and doctrine (each owner
correction not yet in its recipe or check). The report recommends; the user chooses.

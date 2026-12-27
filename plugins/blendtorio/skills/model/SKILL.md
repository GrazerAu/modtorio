---
name: model
description: Use to create or revise a Factorio asset's Blender source, geometry, materials or animation. Use blendtorio:render for sprite output and packing, blendtorio:verify for faults with an unknown cause.
version: 3.0.0
---

# Forge model

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



## Rules

- Run scratch checks with the [background launcher](../render/SKILL.md#background-launcher).
- The saved `.blend` owns geometry, UVs, modifiers, rigging, animation and material assignments.
  Never reconstruct masters, maintain rebuild scripts or add speculative part generators. Use Blender tools freely
  in a live session. Raw `bmesh` and the Boolean ban are engine rules under `forge/bl/` only.
- Work in the bundle's `candidate/` folder. Keep the master pinned by SHA-256 as a `BlendSource`.
  Render a disposable copy. Keep textures unpacked and relative under `<content>/textures/`.
  `forge validate <build>` records dependencies in `<stem>.deps.json`. Resolve missing or stale
  dependencies first. Respect `preserve`, add only declared effects under `extend`, and require
  owner authorization and the old digest for `replace`.
- For any visible moving liquid (flows, pours, fills, drips, splashes,
  bubbles, is stirred or rides in a moving part), use fluid physics unprompted per
  [technique-baked-simulation.md](recipes/technique-baked-simulation.md). Never
  substitute scrolling patterns, noise shaders or hand-shaped streams. Name the solver and
  its saved result in the brief's technique plan. For still liquid model a flat level and explain why in the brief.
  Water on belts or belt structures must repeat
  every tile, so it follows
  [class-belts-structures.md](../forge/references/class-belts-structures.md) instead.
- Ask before editing if project instructions conflict with this skill, a design decision is
  missing or approved authority must change. Report unavailable dependencies. Clarify
  whether an ambiguous duration means animation length or work time.
- Label live screenshots as work in progress. For approval use Forge evidence from the saved
  candidate under its standard rig and sun. Composite runtime layers with the bundle preview
  script and report omissions. Use measured sizes, tones and positions. Only the owner accepts.

## Procedure

### 1. Identify the source and review path

Check the brief and prototype for footprint, orientation and ports. For new layouts,
[choose the fewest practical body views](../forge/references/model-form.md#rotating-machines)
and record what turns or flips separately. Continue the candidate or copy the master.
Inspect saved data with `forge inspect <file.blend>` and `--object` or `--material`.

| Adapter | Start | Evidence |
|---|---|---|
| Entity `SPEC` | `forge new <build> --project <project> --tiles WxD --height H` | Form, then full review |
| Item `ITEM` | `forge new <build> --class item --project <project> --mod <mod>` | Full item review only. Model in metres, one Pose per output, no camera or light declarations. |
| Ore sheet `RESOURCE` | `forge new <build> --class resource --project <project> --mod <mod>` | Cluster proof, then packed sheet. Skip packet commands. |

For ore icons, start from the approved patch's shapes and materials when available.
Keep identifying faces or bands. Vary piece size, arrangement and waste rock by stage.

Adopt an existing master with `forge new <build> --source <file.blend> --tiles WxD --height H`.
Use `open-scene` for a whole file (`scene=` for multiple scenes), or `append-collection` for
named collections in the standard scene. Preserve supplied geometry unedited as a `.blend`.
Declare `supplied_geometry` in `review.json`, judge bare and dressed, and send the kept, changed
and replaced table. Separate unrelated fused geometry or record why it stays.

For entities set `review.json` **connections** from the north-facing prototype. Verify no fluid or heat
ports before using `[]`. Otherwise declare ports, rotation, hosts and any
[masonry fittings](../forge/references/model-connections.md#masonry-fittings).
Use `forge next <build>` to check the next action. Record at least two techniques per element
in the brief, the target and the best-looking choice. On structural changes account for each
character prop from the master, including intentional omissions.

### 2. Choose and build the parts

Follow `STYLE.md`. Run
`forge find "<component and intent>" --build <build>` before authoring. Use `--details --limit 1` or `--recipe <exact-name>`.

1. Check receipts with `forge library index`. Use `forge library list --project <project>` and
   `forge library append <id> [--at x,y,z]` live or with `--into <candidate.blend>`.
2. For ornate or organic parts import a supplied or sculpted mesh via
   `forge scene import-mesh <glb|obj|fbx> --tiles W`. It centres the wider side at W tiles,
   grounds at Z=0 and strips materials. Check reported edges and UVs before opting into
   `--decimate N` or `--fill-holes`. Finish silhouettes with modifiers and live polish.
3. Append finishes via `forge library append --project <project> --material <class>.<variant>`.
   Use `--moving` for anything that moves or bends or review stops before rendering.
   For bends follow [Moving parts](recipes/technique-machine-grime.md#moving-parts).
   Tune instances via `forge_clean`, `forge_tint` with `forge_tint_k`, and `forge_scale_log`
   instead of duplicating materials.

### 3. Edit the candidate

Start Blender with `forge scene gui` only if absent. Verify `forge scene health --source "<candidate.blend>"`
before editing. Keep the first `forge_checkpoint`. Use `get_object_detail_summary`, edit related
parts together, then inspect `get_screenshot_of_area_as_image(area_ui_type="VIEW_3D")`.
Stay in the live scene and save without reopening or rendering.

Fix the affected mesh, modifier or material locally. Keep everything unrelated.
Do not clear a revision scene or hide bad proportions with detail. Use
`forge scene swap <object> --from <file.blend|mesh>` to keep transforms, modifiers and slots.
Reacquire selections after topology changes. Every new visible component needs a brief entry.
Temporary helpers may stay during construction.

### Form checkpoint

For rotating shapes use the
[form pass](../forge/references/model-form.md).
Finish the hardest element first. Declare
the main body, proof parts, view and proof reference in `review.json`.
Save and run `forge review <build> --source <candidate.blend> --form` before repeating hardware
or polishing materials. Inspect the labelled clay footprint, origin and front, bare silhouette,
assembly and named vanilla and family peers at game scale. For motion declare `CLEARANCE_ALLOW` in the adapter and check the sampled clay strip and loop. Compare the finished proof close up
and at game scale with its target. Check plan angle and position, silhouette, tone, then detail.
Ask before copying apparent generation artifacts. Run independent form critique and repeat
after big proportion changes.

### Manufactured parts

Prove one part live before duplication. Inspect `construction_evidence` close-ups and wireframes
at review. Topology always runs. In `construction_parts`, explicit selectors
override defaults. Body, Moving and solid-tagged meshes default to solid. Props, Glow,
effect-only and FORGE_ objects default to assembly. Tag new solids `forge_construction=solid`.
Each casting, section, turned part or sheet needs one closed connected surface, welded seams,
consistent normals and no degenerate faces. Use the closed-revolution helper in `forge.construction`
for turned solids. Assemblies describe their joints in `joint_reason`.

### Owner-directed iteration

Change only named features. Show the viewport and check key poses live. Save the whole asset
active before rendering. Render for a request, proof or settled game-size decision. Use
[scoped previews](../render/SKILL.md#scoped-previews) between edits. A stale loop alone
never calls for full review. For an entity run `forge review <build> --source <candidate.blend> --preview`
once at checkpoint. Inspect game.png, grids, fill, tree shape and straight edges against peers.
Use item or resource proof at its checkpoint. Reserve full validation for approval.

### 4. Review and hand off

1. Validate the finished saved candidate before final approval. For resources use
   **Resource approval**, then skip to lookback.
   Before an animated entity's full review run a [motion check](../forge/references/moving-groups.md).
   For entities and items run `forge review <build> --source <candidate.blend>`. Fix measured
   findings together, inspect images against brief, references, family and peers, and fix or
   explain richness outliers. After two failed revisions compare the last good one
   with `python "${CLAUDE_PLUGIN_ROOT}/scripts/review.py" <build> --revision <rev> --out <dir> --baseline <good>/manifest.json`
   and name the cause before trying again.
2. Run independent critique, then `forge capture <build>`. Show the board, captured previews
   and findings. For buildings include grids, richness, fill and any animation loop.
3. After owner acceptance run `forge review <build> --accept-owner`, then `forge promote <build>`.
   Hand off to `blendtorio:render` for production, installation checks and receipts.
   Update records and commit.

### Resource approval

Use `blendtorio:render` § Resource evidence for a disposable candidate proof. Skip packet commands.
After the owner approves the finished sheet, verify the candidate digest against the proof,
copy only those approved bytes to the master and update the adapter pin. Have `blendtorio:render`
rerender from the pinned master and verify the receipt before handoff. Record approval and commit.

### Continue after an interruption

Before handoff or compaction record build, directory, last successful command, candidate and checkpoint
paths and digests, edited objects, latest evidence, open checks and next edit in the bundle.
Resume with one downscaled board per version if available. Check the live scene for newer edits.
At an approved phase update the state and ask the owner to start a fresh session.

### Lookback after promotion

After approval and installation, log fixes, waivers in the owner's words, open issues,
owner corrections, prevention and library or Core candidates in `log.md`. Unless asked
for the full lookback, report only open issues and worthwhile candidates.

## References

Read only when the condition matches.

| Condition | Read |
|---|---|
| Brief, technique plan, reuse decisions or saving rules and findings | [model-briefs.md](../forge/references/model-briefs.md) |
| Building massing, walls, roofs or tone; trees | [model-buildings.md](../forge/references/model-buildings.md) |
| Motion, loops or mechanisms | [model-mechanisms.md](../forge/references/model-mechanisms.md) |
| Core materials, project sets, surface layers or kit parts | [model-library.md](../forge/references/model-library.md) |
| Materials, wear or shaders | [model-materials.md](../forge/references/model-materials.md) |
| Legacy builds using `forge.bl.mat` | [model-procedural.md](../forge/references/model-procedural.md) |
| Glow or tint | [model-glow.md](../forge/references/model-glow.md) |
| Fluid or heat fittings | [model-connections.md](../forge/references/model-connections.md) |
| Live inspection, edits or recovery | [model-mcp.md](../forge/references/model-mcp.md) |
| Belts and structures | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| Ore sheets or matching outcrops | [class-ore-patches.md](../forge/references/class-ore-patches.md) |
| Critique or approval | [review-gate.md](../forge/references/review-gate.md) |
| Adapter or review declarations | [render-contract.md](../forge/references/render-contract.md) |

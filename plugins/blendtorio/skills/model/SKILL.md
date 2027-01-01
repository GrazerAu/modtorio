---
name: model
description: Author Factorio models, materials and animation. Use blendtorio:building-icon for building inventory designs, blendtorio:render for output and blendtorio:verify for unknown faults.
version: 3.0.0
---

# Forge model

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-building-icon, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:building-icon, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



## Rules

- For building inventory icon designs, use [blendtorio:building-icon](../building-icon/SKILL.md).
- Run every headless Blender script or check through the
  [background launcher](../forge/references/background-launcher.md).
- The saved `.blend` file owns the model's geometry, UVs, modifiers, rigging, animation, and
  material assignments. Never rebuild an approved master from scratch, maintain rebuild scripts,
  or write speculative part generators. In a live Blender session, use any modelling tool freely
  (the `bmesh`-only and no-Boolean rules apply only to engine code under `forge/bl/`).
- Work inside the bundle's `candidate/` folder. Keep the master pinned by SHA-256 in a
  `BlendSource`, and always render from a disposable copy. Pack image textures into the
  candidate before review (File > External Data > Pack Resources). A building or item review
  refuses a file that reads anything outside itself. Library assets keep theirs unpacked, with
  relative paths under `<content>/textures/`. Run `forge validate <build>` to record
  dependencies in `<stem>.deps.json`, and fix missing or stale dependencies first.
- Respect the source mode: keep approved geometry unchanged under `preserve`, add only declared
  render effects under `extend`, and get owner approval plus the old digest before using `replace`.
- Simulate every visible moving liquid with fluid physics without waiting to be asked — see
  [technique-baked-simulation.md](recipes/technique-baked-simulation.md). Never fake flowing,
  pouring, splashing, or stirred liquid with scrolling shaders or hand-shaped streams; name the
  solver and saved mesh in the brief's technique plan. Model still liquid as a flat surface and
  note why in the brief. Water on belts or belt structures must tile every tile, so follow
  [class-belts-structures.md](../forge/references/class-belts-structures.md) instead.
- Ask the owner before editing if project rules conflict with this skill, a design choice is
  missing, or approved geometry must change. Report missing dependencies. If a duration is
  ambiguous, confirm whether it means animation length or in-game crafting time.
- Label viewport screenshots as work in progress. Final approval always uses Forge renders from
  the saved candidate under the standard camera and sun. Composite runtime layers with the bundle
  preview script and report anything omitted. Base judgements on measured sizes, tones, and
  positions. Only the owner grants approval.

## Procedure

### 1. Pick the build type and set up the source

Check the brief and prototype for footprint size, facings, and ports. For a new machine, do step 1
of the [form pass](../forge/references/model-form.md) before creating the bundle. For a new building layout,
pick the [fewest practical body views](../forge/references/model-form.md#rotating-machines) and
note which parts turn or flip separately. Continue an existing candidate or copy the approved
master into `candidate/`. Inspect saved `.blend` contents with `forge inspect <file.blend>`
(add `--object` or `--material` for detail).

| Build type | Create a new bundle | Approval evidence |
|---|---|---|
| Entity (`SPEC`) | `forge new <build> --project <project> --tiles WxD --height H` | Form review, then full review |
| Item (`ITEM`) | `forge new <build> --class item --project <project> --mod <mod>` | Full item review only. Model in metres, one Pose per output, no custom camera or lights. |
| Ore sheet (`RESOURCE`) | `forge new <build> --class resource --project <project> --mod <mod>` | Cluster proof, then packed sheet. Skip review packet commands. |

For ore icons, start from the approved ore patch's shapes and materials when available. Keep
identifying faces or bands, and vary chunk size, layout, and waste rock across processing stages.

To adopt an existing master file, run `forge new <build> --source <file.blend> --tiles WxD --height H`.
Use `open-scene` for a whole file (`scene=` if it has multiple scenes) or `append-collection` to
pull named collections into the standard scene. Keep owner-supplied geometry unedited in a `.blend`,
declare `supplied_geometry` in `review.json`, judge it bare and dressed, and send a table listing
what stayed, changed, or was replaced. Split unrelated fused objects or explain why they stay joined.

Set `connections` in `review.json` from the north-facing prototype. Use `[]` only after confirming
the entity has no fluid or heat ports; otherwise
[plan the fittings](../forge/references/model-connections.md) and declare ports, rotation, hosts,
and any masonry. Check the next step at any point with `forge next <build>`. Before modelling, write
the brief's [technique plan](../forge/references/model-briefs.md#technique-plan). Every visible part
needs a `Finish` entry, and only the parts its `Candidates` column names need two candidates.
When making structural changes, account for every character prop from the master and every feature
the owner praised in a candidate. Ask before dropping a praised one.

### 2. Choose shared parts and materials

Follow the project's `STYLE.md`. Before authoring a part, search existing recipes and assets with
`forge find "<component and intent>" --build <build>` (add `--details --limit 1` or
`--recipe <exact-name>` to inspect one).

1. Check library receipts with `forge library index`. Browse saved parts with
   `forge library list --project <project>` and pull them in with
   `forge library append <id> [--at x,y,z]` (live, or with `--into <candidate.blend>`).
2. For ornate or organic shapes, import a supplied or sculpted mesh with
   `forge scene import-mesh <glb|obj|fbx> --tiles W`. It centres the wider side at `W` tiles,
   grounds it at Z = 0, and strips materials. Check the reported edges and UVs before using
   `--decimate N` or `--fill-holes`, then finish the silhouette with modifiers and live edits.
3. Pull shared finishes with `forge library append --project <project> --material <class>.<variant>`.
   Add `--moving` for any part that moves or bends, or review will stop before rendering.
   For parts that bend, follow [Moving parts](recipes/technique-machine-grime.md#moving-parts).
   To adjust one part's colour or wear, use the custom properties its material supports instead of
   copying the material (see `model-materials.md` for which properties each material family reads).

### 3. Edit the candidate

Start Blender with `forge scene gui` only if no session is running. Check the connection with
`forge scene health --source "<candidate.blend>"` before editing, and keep the first
`forge_checkpoint` path it reports. Inspect objects with `get_object_detail_summary`, make related
edits together, and check the result with `get_screenshot_of_area_as_image(area_ui_type="VIEW_3D")`.
Stay in the live scene and save directly without reopening or running full renders between small edits.

Fix only the affected mesh, modifier, or material; leave unrelated parts untouched. Never wipe a
revision scene or cover bad proportions with extra detail. Use
`forge scene swap <object> --from <file.blend|mesh>` to replace a mesh while keeping transforms,
modifiers, and material slots. Re-select elements after changing topology. Add a brief entry for
every new visible part. Temporary construction helpers may stay while building.

### Form checkpoint

For rotating buildings or new machine bodies, follow the
[form pass](../forge/references/model-form.md). Build the hardest part first. Name the main body,
proof parts, view, and proof reference in `review.json`. Before repeating hardware or polishing
details, save and run `forge review <build> --source <candidate.blend> --form`. Inspect the
labelled clay footprint, origin, front face, bare silhouette, assembly, and vanilla/family peers
at game scale.

For animated machines, declare `CLEARANCE_ALLOW` in the adapter and check the sampled clay strip
and loop. Before polishing, inspect consecutive output frames around every handoff and impact, and
watch the full cycle at game speed to judge timing, force, and recovery.

Compare the proof part against its target both close up and at game scale (check plan angle and
position, silhouette, tone, then detail). Ask the owner before copying something that looks like
a concept-art error. Run an independent form critique, and repeat it after any major proportion change.

### Manufactured parts

Prove one copy of a repeated part live before duplicating it. Check `construction_evidence`
close-ups and wireframes at review. Topology checks always run. In `construction_parts`, explicit
selectors override defaults: Body, Moving, and solid-tagged meshes default to solid; Props, Glow,
effect-only, and `FORGE_` objects default to assembly. Tag new solid parts `forge_construction=solid`.
Each casting, section, turned part, or sheet needs one closed connected surface, welded seams,
consistent normals, and no degenerate faces. Use the closed-revolution helper in `forge.construction`
for turned solids. Assemblies must explain their joints in `joint_reason`.

### Owner-directed iteration

Edit a single working `candidate/<variant>.blend`. Save a numbered copy only after the owner has
seen a version or before a risky edit.

When the owner only asks whether something was done or how it works, check and answer without
editing. Treat a question that points out a fault as a request to fix that fault only. Change only
the features the owner asked to change. After two failed revisions, or two rounds of outside
feedback with no clear gain in shape or mechanism,
[compare with the last good revision](../forge/references/model-mcp.md#compare-revisions) and state
the cause before trying again; if the cause is the shape or mechanism, take that choice to the
owner and never work towards a score. Check key poses in the viewport live, and save with the whole
asset visible before rendering. Render only when asked, for a proof, or to settle a game-size check.
Use [scoped previews](../render/SKILL.md#scoped-previews) between edits; a stale loop by
itself never requires a full review. For a building, run
`forge review <build> --source <candidate.blend> --preview` once at a checkpoint and inspect
`game.png`, tile grids, footprint fill, tree shape, and straight edges against peers. Use item or
resource proofs at their checkpoints, and save full validation for approval.

### 4. Review and hand off

1. Validate the saved candidate with `forge validate <build>`.
   - **Ore sheets:** follow **Resource approval** below, then skip to lookback.
   - **Items:** fit contrast first via
     [Gen 3 item finish](../forge/references/render-compositing.md#gen-3-item-finish).
   - **Animated buildings:** check motion and loop closure first via
     [moving-groups.md](../forge/references/moving-groups.md).
   Run `forge review <build> --source <candidate.blend>` for entities and items. Fix measured
   findings together, inspect the images against the brief, references, family, and vanilla peers,
   and fix or explain richness outliers. Review leaves `<candidate>.png` and, when it moves,
   `<candidate>.webp` beside the candidate. Commit them with it.
2. Get an independent critique. For who runs it, what they receive and when to stop, follow the
   [critique loop](../forge/references/review-gate.md#critique-loop). Record its JSON with
   `forge review <build> --critique <file.json> --packet <packet>`.
3. Run `forge capture <build>`. Before approval, use Blender pictures only. Show one daytime
   building loop at game speed or the item board; send extra views only if asked or to explain a
   fault.
4. Once the owner approves, run `forge review <build> --accept-owner`, then `forge promote <build>`.
   Both commit the files they replace, so make no backup copies. Git holds the old model.
   Hand off to `blendtorio:render` for production rendering, installation checks, and receipts, then
   update records and commit.

### Resource approval

Follow `blendtorio:render` § Resource evidence using a disposable candidate copy, and skip review packet
commands. Once the owner approves the finished sheet, verify the candidate digest matches the
proof, copy those exact approved bytes over the master, and update the adapter pin. Have
`blendtorio:render` re-render from the pinned master and verify `resource-receipt.json` before handoff,
then record approval and commit.

### Continue after an interruption

Before handing off or compacting a session, record in the bundle: the build ID, directory, last
successful command, candidate and checkpoint paths and digests, edited objects, latest evidence,
open checks, and next edit. Resume using one downscaled board per version if available, and check
the live Blender scene for unsaved edits. At an approved milestone, update state and ask the owner
to start a fresh session.

### Lookback after promotion

After installation, log what was fixed, owner corrections, verbatim waivers, open issues,
prevention ideas, and library or Core candidates in `log.md`. In chat, report only open issues and
worthwhile candidates unless the owner asks for the full log.

## References

Read only when the condition matches:

| Condition | Read |
|---|---|
| Writing a brief, technique plan, reuse decision, or saving a rule | [model-briefs.md](../forge/references/model-briefs.md) |
| Building shape, 45-degree framing, walls, roofs, tone, or trees | [model-buildings.md](../forge/references/model-buildings.md) |
| Mechanisms, motion, animation loops, or inserters | [model-mechanisms.md](../forge/references/model-mechanisms.md) |
| Startup and shutdown animation states | [render-states.md](../forge/references/render-states.md) |
| Core materials, project sets, surface layers, or kit parts | [model-library.md](../forge/references/model-library.md) |
| Material choices, textures, coatings, wear, or custom properties | [model-materials.md](../forge/references/model-materials.md) |
| Legacy builds still using `forge.bl.mat` | [model-procedural.md](../forge/references/model-procedural.md) |
| Glow, emission, or recipe-tinted passes | [model-glow.md](../forge/references/model-glow.md) |
| Fluid pipes, pipe covers, or heat connections | [model-connections.md](../forge/references/model-connections.md) |
| Live Blender MCP connection, editing, or session recovery | [model-mcp.md](../forge/references/model-mcp.md) |
| Headless Blender scripts, GPU/CPU lanes, or Python controllers | [background-launcher.md](../forge/references/background-launcher.md) |
| Transport belts or belt structures (splitters, undergrounds) | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| Placed ore resource sheets or matching outcrops | [class-ore-patches.md](../forge/references/class-ore-patches.md) |
| Independent critique, review rubric, or approval previews | [review-gate.md](../forge/references/review-gate.md) |
| Adapter declarations, views, or `review.json` fields | [render-contract.md](../forge/references/render-contract.md) |

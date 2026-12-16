---
name: model
description: Author or revise a visible Blender source for a Factorio asset, including geometry, materials, and object animation; not rendering or packing.
version: 3.0.0
---

# Forge model

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



You own the saved `.blend` and what is in it. `blendtorio:render` turns it into sprites and Lua;
`blendtorio:verify` diagnoses a failure whose cause is unknown.

The `.blend` is the model. Build and revise it in Blender, through the live session, the
library and saved candidates. A script that rebuilds the model from nothing is not the source.

## Read for the task

Read only the rows the task touches.

| Condition | Read |
|---|---|
| Any modelling task: candidates, library append, imported meshes, iteration, promotion | [model-workflow.md](../forge/references/model-workflow.md) |
| Writing or reading a brief, its technique plan or decisions | [model-briefs.md](../forge/references/model-briefs.md) |
| A building's form, house rules, walls, roofs or tonal target | [model-buildings.md](../forge/references/model-buildings.md) |
| Anything that moves or loops: machines, gears, linkages, inserters | [model-mechanisms.md](../forge/references/model-mechanisms.md) |
| Choosing or treating a material, wear, grime, tone or a family shader | [model-materials.md](../forge/references/model-materials.md) |
| Glow, emission or recipe-tinted layers | [model-glow.md](../forge/references/model-glow.md) |
| Fluid or heat connections and the vessels behind them | [model-connections.md](../forge/references/model-connections.md) |
| Working through the live Blender session | [model-mcp.md](../forge/references/model-mcp.md) |
| A belt set or a structure drawn over a belt | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| An 8x8 ore resource sheet or a rock matched to one | [class-ore-patches.md](../forge/references/class-ore-patches.md) |
| Sending a candidate to critique or the owner | [review-gate.md](../forge/references/review-gate.md) |
| The adapter's source, views or `review.json` | [render-contract.md](../forge/references/render-contract.md) |

## Find parts and rules first

Before authoring a component or material, run
`forge find "<component and intent>" --build <build>`; the project's library lists first. Treat a
lexical match as a candidate and select it with `--recipe <exact-name>` only after its conditions
match the brief. `--details --limit 1` prints the chosen helper's signature and docstring. The
current brief takes precedence.

Prefer what exists: `forge library list` shows parts, assemblies and materials, and
`forge library append <id> [--at x,y,z]` places one in the live scene (`--into <candidate.blend>`
writes a saved file instead). A
material comes from the project library: `forge library append <project>-materials --material
<class>.<variant> [--moving]`. An owner-supplied or generated sculptural mesh comes in with
`forge scene import-mesh <file> --tiles W [--decimate N] [--fill-holes]`, then is cleaned and
given library materials (`technique-sculptural-prop-import`).

## Start or adopt a bundle

- New building: `forge new <build> --project <project> --tiles WxD --height H`.
- An owner's existing `.blend`: `forge new <build> --source <file.blend> --tiles WxD --height H`,
  then revise candidate copies of it. Do not continue a chain of rebuild scripts.
- Item: `forge new <item> --class item --project <project> --mod <mod>`; the adapter declares
  `ITEM` with one `Pose` per output and nothing of camera or light. Model at real size in metres.
- Ore sheet: `forge new <id> --class resource`.

When the owner's own instructions, such as a project `AGENTS.md`, conflict with this skill, name
the conflict and ask which applies before the first edit.

## Procedure

1. Read the brief and the real prototype footprint; inspect any existing `.blend` before editing.
   Never infer footprint, orientation or ports from a sprite. Write the brief's technique plan
   before modelling: the target, at least two candidate techniques and the best-looking choice
   per element.
2. Open the candidate in the live session (`forge scene gui`) or edit and save it in Blender.
   A mutating live command records a passive checkpoint first and names it as
   `forge_checkpoint`; restore from it if an edit goes wrong. Inspect with `forge inspect <path>` or a rig copy via
   `forge scene standard <build> --source <candidate.blend>`.
3. Build the hardest element to finished quality first and pass the form checkpoint before
   repeating hardware or polishing materials. Repeat it after a large proportion change.
4. While the owner directs changes, show a preview per change; run the review and critique once,
   when the owner approves the batch.
5. Generate the packet with `forge review <build> --source <candidate.blend>`. It reports every
   mechanical finding at once and writes images only when the measured checks pass; fix them
   together. Explain or fix each richness row far from the vanilla peers, then inspect the images
   against the brief, references, family and peers, and repair until finished.
6. Send the finished candidate through the critique loop, then capture the approval preview with
   `forge capture <build>` so the owner sees the day and night GIFs beside the board.
7. After `forge review <build> --accept-owner`, run `forge promote <build>` and hand off to
   `blendtorio:render` for `forge run <build>`. Moving builds declare `CLEARANCE_ALLOW` in the adapter
   so `forge run` enforces the cycle clearance; do not write a separate collision sweep.

Record asset decisions in the bundle's brief or log, not in this skill. Escalate a missing design
decision, unavailable dependency or a change to an approved source's authority.

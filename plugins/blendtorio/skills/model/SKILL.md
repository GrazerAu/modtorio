---
name: model
description: Author or revise a visible Blender source for a Factorio asset, including geometry, materials, and object animation; not rendering or packing.
version: 2.0.0
---

# Forge model

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



Own the authored `.blend` and scene content. `blendtorio:render` owns camera-to-sprite output;
`blendtorio:verify` owns ambiguous diagnosis. Read
`../forge/references/blend-workflow.md` for source handling and candidate acceptance.

## Find relevant rules and parts

Before authoring a component or material, run `forge find "<component and intent>"`.
The lookup returns applicability and exclusions before its method, implementation and example.
Treat a lexical match as a candidate. Select it with `--recipe <exact-name>` only after its
conditions match the brief. Use `--details --limit 1` for the selected helper's signature and
docstring before reading its implementation. Read the returned source range for a missing contract, using
the linked reference paths rather than listing modules or guessing reference directories.
The current brief takes precedence. When saving a reusable rule or extracting a component,
read [reuse-workflow.md](../forge/references/reuse-workflow.md).

The lookup does not search references. Read the one a task touches:
[building-doctrine.md](../forge/references/building-doctrine.md) for form, lighting and tone a new
building must meet at game size,
[gearing-drive.md](../forge/references/gearing-drive.md) for anything that moves or loops,
[machine-anatomy.md](../forge/references/machine-anatomy.md) for a working machine's mechanisms,
the openings they work in, its motion plan and its passes,
[working-cycle.md](../forge/references/working-cycle.md) for its material flow, loop restarts,
states and recipe tint,
[inserters.md](../forge/references/inserters.md) for an inserter's platform, arm parts and shadows,
[modelling-materials.md](../forge/references/modelling-materials.md) for materials,
[wear-by-cause.md](../forge/references/wear-by-cause.md) for grime, dust, rust, soot, heat and water,
[materials-graph.md](../forge/references/materials-graph.md) to change or debug a family shader group,
[glow-and-emissive.md](../forge/references/glow-and-emissive.md) for glow and recipe-tinted layers, and
[connections.md](../forge/references/connections.md) for fluid and heat connections, the vessels
behind them and the corrections owners have repeated.

## Adopting an existing project

When the owner already has a `.blend` built outside Forge, bring the newest accepted file in with
`forge new <build> --source <file.blend> --tiles WxD --height H` and revise candidate copies of
it from then on. Do not continue a chain of scripts that rebuild the model from scratch. When the
owner's own instructions, such as a project `AGENTS.md`, prescribe a workflow that conflicts with
this skill, name the conflict and ask the owner which applies before the first edit.

## Item builds

An item's icon and belt pictures come from an item build: start it with
`forge new <item> --class item --project <project> --mod <mod>`. Its adapter declares `ITEM` with
one `Pose` per output, each a yaw and an optional collection of the master shown alone, and sets
nothing of the camera, light or framing ([An item icon](../../README.md#an-item-icon)). It
declares no `SPEC`: a building's item is its own build. Model the item at its real size in
metres. The steps below apply without footprints, views or vanilla peers.

## Procedure

1. Read the asset's current design decision (its brief, [briefs.md](../forge/references/briefs.md))
   and real prototype footprint. Inspect any existing `.blend` before editing. Do not infer the footprint, orientation or ports from a sprite.
   Write the brief's [technique plan](../forge/references/briefs.md#technique-plan) before
   modelling: the target, at least two candidate techniques and the best-looking choice for each
   element. [House rules](../forge/references/modelling-house-rules.md#in-a-live-session) state
   which tools a live session may use and the form every part must reach.
2. Create or revise the candidate in a visible Blender GUI and save it as `.blend`. Build the
   plan's hardest element first, to finished quality. Follow the
   [form checkpoint](../forge/references/blend-workflow.md#form-checkpoint) before repeating
   hardware or polishing materials. Repeat the checkpoint after a substantial proportion change.
3. Inspect the saved candidate with `forge inspect <path>`. A new build starts from
   `forge new <build> --project <project> --tiles WxD --height H`, which writes the bundle, the
   adapter and the review declaration; an existing master is declared with
   `forge new <build> --source <master.blend> --tiles WxD --height H`. Declare a `BlendSource` and
   the required views in the build adapter, following `../forge/references/build-contract.md`.
   `forge scene standard <build> --source <candidate.blend>` writes a disposable copy in the
   standard rig to look through the shipped camera.
4. While the owner directs changes, follow
   [owner-directed iteration](../forge/references/blend-workflow.md#owner-directed-iteration):
   a preview per change, and this step and step 5 once, when the owner approves the batch.
   Finalize the brief and review declaration before generating the packet with
   `forge review <build> --source <candidate.blend>`.
   Own the mechanical checks and inspect their actual results. Review reports every mechanical
   finding at once, including finish roles and the tonal band, writes the review images unless
   a measured check fails, and prepares no acceptance request until all are resolved. Fix them together before
   requesting visual acceptance. Read the advisory richness rows and explain or fix each one far
   from the vanilla peers.
   Inspect the images against the brief, approved references, family and vanilla peers. Repair
   and regenerate until the work is finished. Finish review follows
   [wear verification](../forge/references/wear-by-cause.md#checking-it).
   Independent critiques, including form-only reviews, follow the
   [critique loop](../forge/references/asset-release-gate.md#critique-loop), which names who
   critiques and how the result is recorded. The independent
   reviewer judges art direction and visible design. The reviewer does not certify the
   modeller's tests.
5. Pin the finished candidate in the adapter's `BlendSource`, then hand it to `blendtorio:render` for
   `forge run <build>`. A build with moving parts declares `CLEARANCE_ALLOW` in its adapter
   ([build module](../forge/references/modelling-build-module.md)), so the clearance gate in
   `forge run` tests every pair of meshes across the whole cycle. Without the declaration the gate
   only advises. Do not write a separate collision sweep.

Record asset-specific decisions in its bundle's brief or log
([briefs.md](../forge/references/briefs.md)), not in this skill. Escalate a missing design
decision, unavailable dependency or requested change to an approved source's authority.

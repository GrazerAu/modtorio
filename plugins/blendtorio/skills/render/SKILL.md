---
name: render
description: Render a saved Blender source or a procedural build into Factorio views, passes, sheets, derived placement, and Lua graphics; not model reconstruction.
version: 4.0.0
---

# Forge render

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



You own the mapping from a resolved scene to Factorio graphics. Never choose or recreate the
model; return a visible design failure to `blendtorio:model`.

## Read for the task

| Condition | Read |
|---|---|
| Any render: source, views, frames, scene and colour standard | [render-contract.md](../forge/references/render-contract.md) |
| Framing, footprint occupancy, seeing inside, the sun, calibration | [render-projection.md](../forge/references/render-projection.md) |
| A pass's lights, the colour standard's compositor, combining layers, a tonal miss | [render-compositing.md](../forge/references/render-compositing.md) |
| Lua graphics, sheets, sprite memory, consumer handoff, in-game checks, choosing checks | [render-output.md](../forge/references/render-output.md) |
| A belt set or a belt structure | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| An 8x8 ore resource sheet | [class-ore-patches.md](../forge/references/class-ore-patches.md) |
| The approval preview or a candidate's review | [review-gate.md](../forge/references/review-gate.md) |

## Colour standard (D9: B)

Items and building `base` passes render through `Khronos PBR Neutral`, look `None`, +0.22 EV, and
one linear compositor (`forge.bl.grade.linear`): Forge AO multiplied in, then a coverage-aware
interior sharpen inside a clamp. Buildings take it when the project sets
`bands.building.grade.preset = "khronos_ao"` (AO 0.25, sharpen 0.65, blur 2.5 px, AO distance
0.35 m); items always take it (0.45, 0.90, 4.5 px, plus the four-light item studio). The
`mechanism` pass matches the base.

These stay linear under the `Standard` view with no look, exposure 0 and no compositor: `shadow`,
`glow`, `tint`, and an item's mask and contact. The packer reads coverage and emission from their
values. The sun, fill and world never change with the view, so shadows stay vanilla's. Do not add
exposure or saturation stages to recover contrast; tune the project's tunable keys or the
materials. A project without `khronos_ao` keeps the legacy body grade under `Standard` / `Medium
High Contrast`.

## Procedure

1. Run `forge validate <build>`; `<build>` is a build id such as `calib-tank`, not a path.
2. Confirm the declared footprint, passes, animation samples, view set and source variants.
3. Render a still of the pinned source with `forge render <build> --stage preview` (first view
   only). A candidate's preview is `forge review <build> --source <candidate.blend> --preview`.
4. Run `forge run <build>` for the final render, packing, Lua, the packed budget, the receipt and
   the production checks. By class:
   - belt, structure or rotated: `forge render <build> --stage belt|structure|rotated --pack`, then
     `forge verify <build> --set render`;
   - item: `forge render <build> --stage item-geometry` (no GPU), then `--stage item`;
   - ore sheet: `forge render <build> --stage resource-geometry`, then `--stage resource`.
5. When the build replaces sheets a mod already ships, set frame 0 of the new body sheet beside
   the shipped one at game size. A part the change did not touch must look the same; a difference
   there is a source regression to trace, not a render setting to tune.
6. Before handoff, inspect the isolated packed shadow and the registered body composite. A sun
   stamp checks lighting parameters, not the delivered layer's shift or orientation; trace a
   mismatch through render, packing and placement before changing a light.

`scale`, `shift`, frame dimensions and sheet layout are derived. Fix the declaration or scene and
rerender; never hand-tune generated Lua. A diagnostic turntable does not change shipping views.
An icon that touches its frame or misses the fit is a framing fault to report, not a scale to
tune.

## Reporting

Report construction checks, export integrity, functional tests and visual acceptance separately.
Name the source and images reviewed and any open defect; a successful run is not visual
acceptance. Run focused checks while iterating and the full pipeline gate once on the final
unchanged candidate. A failing gate does not stop delivery to the owner's review: when a model
gate stops `forge run` before the receipt, run the render and pack stages directly and list each
failure with one line on why.

Replacing an entity's sheets makes its consumer item and technology icons stale; the receipt names
the `entity_art_hash` and the icon paths to regenerate. Installing into the consumer is a
separate, resolved project operation.

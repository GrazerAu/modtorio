---
name: render
description: Render a saved Blender source or a procedural build into Factorio views, passes, sheets, derived placement, and Lua graphics; not model reconstruction.
version: 4.0.0
---

# Forge render

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-building-icon, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:building-icon, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



## Rules

- For a new building inventory icon design, use
  [blendtorio:building-icon](../building-icon/SKILL.md).
- For any new scratch or authoring controller that launches Blender, route every Blender child
  process through the [background launcher](../forge/references/background-launcher.md), including
  CPU passes and inspection scripts.
- Render only the declared source. Send any design or geometry problems back to `blendtorio:model`.
  Never overwrite a master `.blend` with the render scene, and never hand off candidate renders
  as production art.
- Keep the declared colour pipeline and camera rig, and preserve the linear coverage and emission
  passes. If tones or colours are off, fix the material or approved build tunables rather than
  adding extra exposure or saturation adjustments.
- Let Forge compute `scale`, `shift`, frame sizes, and sheet layout from the build spec. If
  anything looks misplaced or cropped, fix the scene or spec and re-render instead of hand-editing
  generated Lua. Report clipped icons as framing faults.
- Forge writes render outputs only. Installing files into a mod, updating manifests, running mod
  tests, bumping versions, and committing follow the consumer mod's own policy.

## Procedure

### Scoped previews

While iterating on a model, render only the facings, zero-based frame numbers, and passes that
changed. Group related edits together before rendering a preview, and keep reusing that preview
until the inputs it depends on actually change. For example:

`forge review <build> --source <candidate.blend> --preview --preview-facings north,east --preview-frames 0,6,12 --preview-passes mechanism,glow`

Leave out a selector to render all facings, frame 0, or all passes. Inspect the individual
sprite-scale images and `preview.json`. Run plain `--preview` once at a checkpoint to check the
full composite and ground contact. Neither preview grants approval.

If the working animation transfers a solid item or chunk of material, follow one large piece at
game size across poses just before, during, and after the transfer. If the piece looks smaller,
check its scale, how it turns, and whether another part is hiding it. Watch the
full loop at game speed, including where the last frame wraps back to frame 0, for clipping,
sudden jumps, or parts vanishing. On a crusher, follow a rock from the scoop through the chute
and check that it breaks at the teeth and the fragments land in the receiver.

If a review stops after its render finished, run the same `forge review` command again. It uses
the finished frames when nothing they depend on has changed, and draws them again otherwise. A
render that stopped partway starts over.

If the only change since the last full checkpoint is an owner-approved south-gap declaration, you
can reuse the earlier render with:

`forge review <build> --source <candidate.blend> --reuse-render <attempt-folder>`

This works only when the previous attempt produced `verified-layers.json`; if verification rejects
the reuse, run a fresh render. Once the model is settled, run
`forge review <build> --source <candidate.blend> --fresh` once, then complete the normal critique,
bound preview, and acceptance steps.

### 1. Check the source

For modelling feedback loops, follow
[live iteration and checkpoints](../model/SKILL.md#owner-directed-iteration). Start this
procedure when a checkpoint needs rendered pictures or when you are ready to export production
art.

Always pass the build ID, not a file path. Check the adapter to see which output class applies
(a structure can also carry a building rig). Verify the pinned source, variants, footprint,
shipping views, passes, and frame counts, and resolve any changed source digests before handoff.
Run only the checks affected by your edits while iterating, then run the full applicable pipeline
once on the unchanged final build.

### 2. Render and pack by output class

Run only the branch that matches the build's class. Each `--stage` flag below belongs to
`forge render <build>`. If a geometry or proof step fails, stop and fix the problem before running
a full render.

- **Building.** Run `forge validate <build>`. Use `--stage preview` for a single pinned view, or
  `forge review <build> --source <candidate.blend> --preview` for a candidate still. Reuse stills
  when inputs have not changed, and skip stills already covered by form or final review. Settle
  the animation loop, `split_passes`, and `moving_groups` before rendering the full sequence
  ([motion check](../forge/references/moving-groups.md)). After promotion, run `forge run <build>`
  to render, pack sheets, generate Lua, check sprite memory, write the receipt, and run production
  checks. If layers or pipe fittings changed, test
  [colour sprite grouping](../forge/references/render-output.md#colour-sprite-grouping) in game.
  If a model gate blocks `forge run`, you may still render and pack directly for owner review
  only; list every failing check and its cause. A diagnostic turntable does not prove every
  shipping view is ready.
- **Item.** Review each [Gen 3 fit](../forge/references/render-compositing.md#gen-3-item-finish)
  with `forge review <build> --source <candidate.blend>`. Run `--stage item-geometry` (CPU only,
  no GPU needed), then run `--stage item` on the approved master.
- **Belt.** Check every row with `--stage belt-geometry` before each render. Prove one row first
  with `--stage belt --belt-rows east`, then render and pack the full sheet with
  `--stage belt --pack`. Inspect `forge diag belt-run <build> east --tiles 6`,
  `forge diag belt-layout <build> --all`, and `forge diag belt-vs-vanilla <build>`. In game,
  inspect every join in every direction: free ends, adjacent starts, tees, both ring directions,
  splitters, and underground belts.
- **Structure.** Run `--stage structure-geometry`, prove one representative cell first (such as
  `--stage structure --structure-cells direction_out:north`), then render and pack with
  `--stage structure --pack`.
- **Rotated.** Run `--stage rotated-geometry`, verify the shared frame envelope across all yaw
  angles, then render and pack with `--stage rotated --pack`.

For belt, structure, and rotated builds, run `forge verify <build> --set render`.

### Resource evidence

For ore sheets, render a candidate only from a disposable bundle copy pinned to its digest. Run
`--stage resource-geometry` and inspect the Clusters proof board before rendering the full grid.
Then run `--stage resource` for the packed sheet.

Show Blender images labelled with the candidate digest: the proof board, the full sheet, a
stage-0 patch, and the packed ripple comparison beside vanilla. Include a generated map shot for
autoplaced ore. Return this evidence to `blendtorio:model` for owner approval and repinning.

After promotion, re-run `--stage resource` from the canonical master and check the output hashes
and findings in `resource-receipt.json`. Skip entity review-packet, status, and promotion commands
for resources.

### 3. Verify and hand off

Label every image or clip clearly as a Blender render, a Factorio preview mod capture, or an
installed building in the mod. Test the generated animation in motion, checking your edits against
the packed body, shadow, recipe tints, and lighting. Report any omitted layers or substitute power
sources, and show installed fluid or heat connections hooked up to their own working supply.

1. **Check game-size output and connections.** Inspect the output at game zoom. When replacing an
   existing building sheet, compare frame 0 side by side with the shipped body and trace any
   unintended change back to its cause. Inspect the isolated packed shadow and the aligned
   composite where applicable; a matching sun stamp alone does not prove shadow alignment. For
   fluid ports, complete [connection verification](../forge/references/model-connections.md#verification)
   on both the kit and the installed mod layers; a body receipt alone cannot verify a connected
   fitting.
2. **Check receipts and downstream icons.**
   - For buildings, check `forge status <build>` and the receipt's `icon_handoff`. Whenever
     `entity_art_hash` changes, regenerate every affected consumer item and technology icon from
     the approved composition's saved scene or recipe.
   - For items, check `item.current` and the files listed in `item-receipt.json`.
   - For ore, check `resource-receipt.json`.

   Hand off only the pinned output listed in the receipt for that class. If production checks
   blocked the receipt, tell the owner which checks failed and clearly mark which images show
   review art. Visual approval alone does not clear those checks.
3. **Check in game.** Have the consumer mod owner install the receipt-listed files under the
   mod's own rules, load a save with the building placed, and check the packed output in game at
   game zoom by day and night.
4. **Answer the memory checklist when printed.** When a build exceeds 16 MiB and Forge prints the
   memory checklist, answer every question that applies, using a number or a side-by-side clip, in
   your report to the owner and in the model's `log.md`. Re-check the reduction options in
   [sprite memory](../forge/references/render-output.md#sprite-memory) before shipping it as it
   is. The build still ships.
5. **Confirm the consumer copy matches.** After installing a building, run
   `forge status <build> --consumer <deployed-sheet-folder>`. Confirm `handoff.current`, check
   acceptance against the consumer policy, and resolve any `handoff.consumer.stale_sheets`.
   Record detailed pass and hash notes in the model's `log.md`. In chat, show before/after images,
   a short summary of what changed, and only failures, remaining defects, or unverified checks.

## References

Read only when the condition matches.

| Condition | Read |
|---|---|
| Declare or change sources, views, frames, scene overrides, or review fields | [render-contract.md](../forge/references/render-contract.md) |
| Framing, footprint occupancy, seeing inside, the sun, or calibration | [render-projection.md](../forge/references/render-projection.md) |
| Pass lighting, compositor setup, combining layers, or tonal mismatches | [render-compositing.md](../forge/references/render-compositing.md) |
| Lua output, sheet layout, sprite memory, receipt fields, or in-game tools | [render-output.md](../forge/references/render-output.md) |
| Headless Blender jobs, GPU/CPU worker lanes, or Python controllers | [background-launcher.md](../forge/references/background-launcher.md) |
| Engine test selection, test admission, or `forge/bl/` code rules | [engine-checks.md](../forge/references/engine-checks.md) |
| Multiple mechanisms, parts on different cycles, or shortening a loop | [moving-groups.md](../forge/references/moving-groups.md) |
| Startup, shutdown, or exporting native animation states | [render-states.md](../forge/references/render-states.md) |
| Belt row conventions, join tolerances, structure geometry, or shadow bounds | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| Ore layout, packing, stage metrics, or ripple analysis | [class-ore-patches.md](../forge/references/class-ore-patches.md) |
| Approval previews or candidate reviews | [review-gate.md](../forge/references/review-gate.md) |

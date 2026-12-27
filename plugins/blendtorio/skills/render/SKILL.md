---
name: render
description: Render a saved Blender source or a procedural build into Factorio views, passes, sheets, derived placement, and Lua graphics; not model reconstruction.
version: 4.0.0
---

# Forge render

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



## Rules

- For new scratch or authoring controllers use the [background launcher](#background-launcher)
  at every Blender child launch, including CPU passes and inspection scripts.
- Render the declared source. Return design or geometry defects to `blendtorio:model`.
  Never save the render scene over a master or hand off candidate output as production art.
- Keep the declared colour pipeline and rig. Preserve linear coverage and emission passes.
  Fix the material or approved tunables instead of adding exposure or saturation stages.
- Derive scale, shift, frame dimensions and layout. Fix the scene or declaration and rerender
  instead of adjusting generated Lua. Report clipped icons as framing faults.
- Forge writes output only. Consumer installation, manifests, tests, versions and commits
  follow the consumer's own policy.

## Procedure

### Scoped previews

During iteration, render only the changed facings, zero-based poses and passes. Batch related edits
before each preview and reuse the result until the relevant inputs change. For example, run
`forge review <build> --source <candidate.blend> --preview --preview-facings north,east --preview-frames 0,6,12 --preview-passes mechanism,glow`.
Omit a selector for all facings, frame zero or all passes respectively. Check the separate
sprite-scale images and `preview.json`. Use plain `--preview` once at a checkpoint to judge the composite and contact.
Neither preview grants approval.

When only an owner-approved south-gap declaration changed, a full checkpoint may use
`forge review <build> --source <candidate.blend> --reuse-render <attempt-folder>`
if the previous finding has `verified-layers.json`. Use a fresh render if verification refuses.
On the settled entity run `forge review <build> --source <candidate.blend> --fresh` once,
then follow the normal critique, bound preview and acceptance procedure.

### 1. Check the source

For modelling feedback follow [live iteration and checkpoints](../model/SKILL.md#owner-directed-iteration).
Start this procedure when a checkpoint needs rendered evidence or the task calls for output.
Use the build ID, not a file path. Identify the output class from the adapter. A structure
can have a building rig too. Check the source pin, variants, footprint, shipping views, passes
and frame counts that apply. Resolve changed digests before handoff. Run affected checks while
iterating and the full applicable pipeline once on the unchanged final build.

### 2. Prove and pack the selected class

Run only the matching branch. Each `--stage` below belongs to `forge render <build>`.
Stop on failed proofs and resolve findings before committing to a full render.

- **Building**. Run `forge validate <build>`. Use `--stage preview` for the pinned first view
  or `forge review <build> --source <candidate.blend> --preview` for a candidate still.
  Reuse current evidence for the same inputs. Skip a separate still when the form or final
  review already covers the question. Settle the loop, `split_passes` and `moving_groups` first
  ([motion check](../forge/references/moving-groups.md)), since a later edit renders again.
  After promotion run `forge run <build>` for rendering,
  packing, Lua, budget, receipt and production checks.
  If a model gate stops the run, render and pack directly for owner review only. List each
  failure and its cause. A diagnostic turntable cannot establish shipping coverage.
- **Item**. Use full `forge review <build> --source <candidate.blend>` for approval evidence.
  On the approved master run `--stage item-geometry` without GPU, then `--stage item`.
- **Belt**. Check all rows with `--stage belt-geometry` before each render. Prove one row
  with `--stage belt --belt-rows east`, then render `--stage belt --pack`. Inspect
  `forge diag belt-run <build> east --tiles 6`, `forge diag belt-layout <build> --all` and
  `forge diag belt-vs-vanilla <build>`. Inspect all joins in game, including free ends,
  adjacent starts, tees, both rings, splitters and undergrounds in each direction.
- **Structure**. Run `--stage structure-geometry`, prove a representative cell such as
  `--stage structure --structure-cells direction_out:north`, then `--stage structure --pack`.
- **Rotated**. Run `--stage rotated-geometry`, check the common envelope across yaws, then
  `--stage rotated --pack`.

For belt, structure and rotated output run `forge verify <build> --set render`.

### Resource evidence

For ore sheets, render a candidate only from a disposable bundle copy pinned to its digest.
Run `--stage resource-geometry` and inspect the Clusters proof board before filling the grid.
Run `--stage resource` for the packed sheet. Show labelled Blender evidence with the candidate
digest, proof board, sheet, stage-0 patch and packed ripple beside vanilla. Include a generated
map for autoplaced ore. Return the evidence to `blendtorio:model` for owner approval and repinning.
After promotion rerun the resource stage from the canonical master. Check the output hashes
and findings in `resource-receipt.json`. Skip entity packet, status and promotion commands.

### 3. Verify delivery

1. Inspect game-size output. For replacement building sheets compare frame 0 with the shipped
   body. Trace any unintended difference to its source. Inspect the isolated packed shadow
   and registered composite where applicable. A sun stamp cannot prove alignment.
   For fluid ports complete [connection verification](../forge/references/model-connections.md#verification)
   on the kit and the installed layers. A body receipt alone cannot verify a connected fitting.
2. For buildings check `forge status <build>` and the receipt's `icon_handoff`. Regenerate
   affected consumer item and technology icons when the `entity_art_hash` changes.
   For items check `item.current` and the files in `item-receipt.json`. For ore use the
   resource receipt. Hand off only the pinned output listed for that class.
3. Have the consumer owner install receipt-listed files under the mod's own rules and check
   the packed output in game at game zoom by day and night.
4. When Forge prints the memory checklist (a build past 16 MiB), answer each question that applies
   with a number or a side-by-side clip, in your report to the owner and in the model's `log.md`.
   Reconsider the levers in [sprite memory](../forge/references/render-output.md#sprite-memory)
   before you ship it as it is. The build still ships.
5. After a building install run `forge status <build> --consumer <deployed-sheet-folder>`.
   Verify `handoff.current`, check acceptance against the consumer policy and resolve
   `handoff.consumer.stale_sheets`. Record detailed pass/hash notes in the model's `log.md`;
   in chat show before/after images, a short summary of what changed, and only failures,
   remaining defects, or unverified checks.

## References

Read only when the condition matches.

| Condition | Read |
|---|---|
| Declare or change sources, views, frames, scene overrides or review fields | [render-contract.md](../forge/references/render-contract.md) |
| Framing, footprint occupancy, seeing inside, the sun, calibration | [render-projection.md](../forge/references/render-projection.md) |
| A pass's lights, the colour standard's compositor, combining layers, a tonal miss | [render-compositing.md](../forge/references/render-compositing.md) |
| Lua, sheet layout, memory, receipt fields, in-game tools or selecting checks | [render-output.md](../forge/references/render-output.md) |
| Several mechanisms, parts on different cycles or a loop to shorten | [moving-groups.md](../forge/references/moving-groups.md) |
| Belt row conventions, join tolerances, structure geometry or shadow bounds | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| Resource layout, packing, stage metrics or ripple analysis | [class-ore-patches.md](../forge/references/class-ore-patches.md) |
| The approval preview or a candidate's review | [review-gate.md](../forge/references/review-gate.md) |

## Background launcher

From the engine root run `python "${CLAUDE_PLUGIN_ROOT}/scripts/background.py" -b <copy.blend> -P <script.py> -- <args>`.
For a render put `--frames <count>` before `-b`: every frame the job renders, over all passes, views
and builds, or 0 for a job that only bakes. The launcher refuses a render without it, unless the script calls
`forge_gpu_queue.job(<count>)` itself.
One render runs at a time, beside up to ten builds and checks while memory lasts. Submit builds and
checks as one job and renders as another, so a build never holds the render place. Forge reads the
script to tell which it is. If the script renders through another file, you must set
`FORGE_WORKER_LANE=gpu` on the command, or it can run beside another render.
For a new Python controller set `FORGE_ENGINE` to this engine root and use this pattern.

```python
import os
import sys
sys.path.insert(0, os.environ["FORGE_ENGINE"])
from forge import gates, worker_admission as workers

def shoot(blender_args):
    return workers.run([gates.blender(), "-b", *blender_args],
                       capture_output=True, text=True, errors="replace")
```

Keep the original arguments, environment, error checks and each distinct pass. With a custom
executable pass `executable=exe` alongside `[exe, "-b", ...]`. For streaming use
`with workers.launch(command) as child:` and drain the pipes and wait inside the block.
Only acquire at the Blender spawn. Leave Python packers outside. Never launch another
Blender from inside Blender or take a device ticket in the controller.

Before running generated controllers use
`python "${CLAUDE_PLUGIN_ROOT}/scripts/background.py" --check <controller.py> [<driver.py> ...]`.
Inspect computed commands, shell scripts and indirectly called helpers yourself.

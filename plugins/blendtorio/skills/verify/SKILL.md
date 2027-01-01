---
name: verify
description: Diagnose or review a built or rendered Forge asset when the failure class is unknown; routine model and render gates stay with their owning skills.
version: 3.0.0
---

# Forge verify

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-building-icon, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:building-icon, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



## Rules

- Measure before changing anything. Diagnose unknown causes here. Leave routine gates and repairs
  to `blendtorio:model` or `blendtorio:render`.
- Use `forge verify --list` and `forge verify --show <gate>` for gate membership and thresholds.
  `forge diag --list` lists measurements. A successful command alone does not prove a pass.
- Keep isolated findings local. Promote only repeatable defects with a known owner and a check
  or uniquely necessary guidance.

## Procedure

1. For a deployed building, run `forge status <build> --consumer <deployed-sheet-folder>`
   first. Check `handoff.current`, `from_accepted` and `handoff.consumer.stale_sheets`. For an item check
   `item.current` from `forge status <build>` and compare deployed files with the item receipt.
   For ore compare the deployed sheet against `resource-receipt.json`. Resolve stale output
   before judging the source. For suspected source damage or missing shaders, validate the
   building with `forge validate <build>` before geometry work.
2. Run `forge diag classify "<symptom>" --build <build>` using the reported symptom.
3. If it returns no check, inspect the scene and fresh output directly. Report uncertainty
   when the evidence cannot distinguish the cause. Otherwise run the suggested checks in order.
   Interpret each measurement against **A PASS MEANS**. A solver may exit zero on a miss.
   Stop at the first discriminating failure. If all pass, report what they ruled out and
   inspect the remaining visual symptom.
4. Only on failure follow **ONLY IF IT FAILS**. It may name a section, recipe, corrective action
   or no further reading. Report the requested fields, evidence, affected source, view or pass,
   and the owner named under **THEN HAND TO**. Do not guess a defect from the symptom alone.
5. After repair rerun the affected check on the final unchanged candidate. For visual review
   inspect fresh game-size output across the declared views, idle and working states, shadows
   and optional passes that apply to the asset.

## References

Use the classifier's named context only. Resolve `references/` under `skills/forge/` and
`recipes/` beside the `blendtorio:model` skill. For a recipe by name use
`forge find --recipes show <name>`. Use `forge diag classify list` only to inspect the taxonomy.

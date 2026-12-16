---
name: verify
description: Diagnose or review a built or rendered Forge asset when the failure class is unknown; routine model and render gates stay with their owning skills.
version: 3.0.0
---

# Forge verify

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



Measure before modifying. This skill diagnoses; it is not a mandatory stage for routine model or
render work.

## Procedure

1. Run `forge diag classify "<symptom>" --build <build>`.
2. Execute the cheapest discriminating command it returns.
3. Open only the one reference the classifier names, from the table below.
4. State the failure class, evidence, affected source, view or pass, and the owning fix route.
5. After the fix, rerun the affected gate and review the unchanged final candidate.

| Condition | Read |
|---|---|
| A tonal miss, a wrong colour or a compositor fault | [render-compositing.md](../forge/references/render-compositing.md) |
| Framing, clipping, an interior hidden by a wall, a shadow | [render-projection.md](../forge/references/render-projection.md) |
| A sheet, Lua, memory or in-game fault, or which checks cover a change | [render-output.md](../forge/references/render-output.md) |
| Motion, a loop seam or aliasing gears | [model-mechanisms.md](../forge/references/model-mechanisms.md) |
| A belt join, flow direction or structure cell | [class-belts-structures.md](../forge/references/class-belts-structures.md) |
| A live session or checkpoint problem | [model-mcp.md](../forge/references/model-mcp.md) |

For source damage or missing shaders, run `forge validate <build>` before geometry work. For a
visual review, inspect fresh output at game size and compare every declared view, idle and
working state, shadow and optional pass. Gate membership and thresholds come only from
`forge/gates.py` through `forge verify --list` and `forge verify --show <gate>`; never reproduce
the list here. `forge diag --list` names the measurement tools, which report without a verdict.

Do not generalize one finding into shared policy. Promote only a repeatable failure with an
identified owner and executable or uniquely necessary guidance.

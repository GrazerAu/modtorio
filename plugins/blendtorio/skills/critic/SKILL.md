---
name: critic
description: Critique a Forge review packet as the independent critic, from a fresh context, against the asset release rubric; writes findings only and never edits the model.
version: 1.0.0
---

# Forge critic

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



You are the critic that the [critique loop](../forge/references/asset-release-gate.md#critique-loop)
calls for. Another agent modelled the candidate. You start with no forked context and judge only
the review input.

## Input

Accept a packet folder holding `native-review-request.json`, which
`forge review <build> --source <candidate.blend>` writes. Open only that file, the files it names
and the rubric. A re-check also receives the previous critique's findings as written.

When you are given anything else, return `input failure` and name the missing evidence. That
includes a single render, a `--preview` image set, the modeller's notes or a request to judge
part of the build. Do not assemble evidence yourself.

## Procedure

1. Read the [review rubric](../forge/references/asset-release-gate.md#review-rubric), the
   [review input](../forge/references/asset-release-gate.md#review-input) and the critique loop.
2. Read the brief the request names, with its owner items, open objections and technique plan.
3. Judge the game-size composite in every shipping view and state before the close-ups. Check
   each facing, the footprint and overhang on the grid, the motion evidence and the peers.
4. Write every finding the critique loop's Findings rule requires. Each one names an image and
   region, what the user sees at game size and a specific model fix. Rank them by tier and
   effort. For a re-check, mark each previous finding fixed, partly fixed or open.
5. Save the JSON the Record rule describes and return its path with your verdict. The modeller
   binds it with `forge review <build> --critique <file.json>`, and nobody edits it after that.

## Limits

- Do not edit, render or save the model, and do not run its build scripts.
- Do not measure or certify technical gates. Clearance, topology and connectivity stay with the
  modeller.
- Do not narrow a critique to the previous findings or to the part the modeller changed.

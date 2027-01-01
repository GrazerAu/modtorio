---
name: update
description: Update the installed Blendtorio plugin from GitHub immediately in Codex Desktop and report the installed version.
---

# Update Blendtorio

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-building-icon, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:building-icon, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.


## Rules

Use Codex's native marketplace updater for the existing user installation. Honor the configured
Git ref. Preserve marketplace configuration and plugin enablement.

## Procedure

1. Resolve the current desktop-bundled `codex.exe` from the running Codex process or the Windows
   `%LOCALAPPDATA%\OpenAI\Codex\bin` installation. Select an existing `codex.exe`, excluding
   directories containing only other tools. Do not require a separately installed CLI or pin a
   versioned binary directory.
2. Run the native commands from `CODEX_HOME`, or `%USERPROFILE%\.codex` when unset, so repository
   configuration does not override this user-level update. Confirm `plugin marketplace list
   --json` identifies `modtorio` as the Git marketplace for `GrazerAu/modtorio` on GitHub.
   Stop and report the mismatch if it does not.
3. Record the installed version with `plugin list -m modtorio --json`, then execute
   `plugin marketplace upgrade modtorio --json`. A nonzero exit code or a nonempty JSON `errors`
   array is a failure. Report the actual error and stop rather than reporting success.
4. Read `plugin list -m modtorio --json` again and report the previous and current installed
   Blendtorio versions, or that the installed version was already current. If no installed
   Blendtorio entry exists, report that it must first be installed.

## Gotchas

Updating can remove this skill's old cache directory. Finish verification using the native CLI
without reopening files from that old path. Tell the user to start a fresh chat to load updated
skill instructions. Do not restart Codex, create a scheduled task, or modify a source checkout.

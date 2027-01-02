# AGENTS.md: modtorio marketplace

This folder contains the `modtorio` plugin marketplace (`GrazerAu/modtorio`).

## Plugin users

If a user opened this folder or a downloaded copy of it to work on their own art, stop and tell
them:

- Install `blendtorio@modtorio` through the host's marketplace, as
  [plugins/blendtorio/README.md](plugins/blendtorio/README.md) describes, then start a new session
  in their own project folder.
- Run `forge setup` there and keep builds in their own content root, outside this folder.
- Do not follow the maintainer rules below; they publish the plugin.

## Maintainers

Inside the control workspace apply `../../AGENTS.md` and resolve `-ToolingId modtorio` if needed.

- `plugins/blendtorio/` changes only through the engine's publish script,
  `python scripts/publish_plugin.py [--push]` in `tooling/Blender`. Do not edit, commit or revert
  files there by hand; the next publish replaces the folder.
- `plugins/blendtorio-kitbash/` is edited here. Raise `version` in its `plugin.json` with every change,
  or installed copies do not update. It must ship no image, because Wube's terms allow Factorio art to be
  distributed only in a mod. Its skill adapts the control workspace's own kitbash and sprite references
  for other users, so carry rule changes across by hand. After a script change, build into a scratch folder
  with `python scripts/build_library.py --factorio-data <data> --out <folder>` and expect 4,649 layers and
  325 parts on Factorio 2.1.28.
- `plugins/blendtorio-sfx/` is edited here. Raise `version` in its `plugin.json` with every change. It must
  ship no sound, for the same reason. It adapts the control workspace's `ws-sfx` skill and
  `scripts/lib/ws_scripts/sound.py` for other users, so carry rule and code changes across by hand. Leave out
  picks made for one mod and parts under `added/`. After a script change, build into a scratch folder with
  `python scripts/sound.py --library <folder> build --factorio-data <data>` and expect 3,363 parts on
  Factorio 2.1.28, then run `mix` and `wire` on one recipe.
- `.claude-plugin/marketplace.json` is the catalogue. Change it by hand only to add or remove a
  plugin entry. An entry carries no `version`; the publish script writes it into the plugin's
  `plugin.json`.
- Before a push, read the diff and confirm it holds no `.blend` master, mod art, third-party
  texture, sound or path that names the workspace.
- Commit as `GrazerAu <226105744+GrazerAu@users.noreply.github.com>`. Before a push, run
  `git log origin/main..HEAD --format='%an <%ae> | %cn <%ce>'` and stop if any line names a
  personal address or real name.
- Work on `main`.

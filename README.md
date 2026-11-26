# modtorio

A plugin marketplace for Claude Code and Codex Desktop. It holds one plugin,
[blendtorio](plugins/blendtorio/README.md), which turns Blender sources into Factorio sprite
sheets and Lua graphics.

Install the plugin through your host rather than working in this repository:

- Claude Code: `/plugin marketplace add GrazerAu/modtorio`, then
  `/plugin install blendtorio@modtorio`.
- Codex Desktop: ask Codex to register `https://github.com/GrazerAu/modtorio.git` as the
  `modtorio` Git marketplace and install `blendtorio@modtorio`. The plugin README gives the exact
  request.

The repository is private, so your GitHub account needs access. After installing, open your own
project folder, start a new session and ask for `forge setup`. The plugin README lists the
prerequisites: Windows, Blender 5.2 LTS and Python 3.12 with `numpy` and `Pillow`.

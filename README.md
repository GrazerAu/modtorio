# modtorio

A plugin marketplace for Claude Code and Codex Desktop.

| Plugin | What it does |
|---|---|
| [blendtorio](plugins/blendtorio/README.md) | Turns Blender sources into Factorio sprite sheets and Lua graphics |
| [blendtorio-kitbash](plugins/blendtorio-kitbash/README.md) | Builds new machines from the game's own sprites, with a parts library made from your Factorio install |
| [blendtorio-sfx](plugins/blendtorio-sfx/README.md) | Designs building sounds from the game's own sounds, with a sound library made from your Factorio install |

Install a plugin through your host rather than working in this repository. For another plugin, use
`blendtorio-kitbash@modtorio` or `blendtorio-sfx@modtorio` in place of `blendtorio@modtorio`:

- Claude Code: `/plugin marketplace add GrazerAu/modtorio`, then
  `/plugin install blendtorio@modtorio`.
- Codex Desktop: ask Codex to register `https://github.com/GrazerAu/modtorio.git` as the
  `modtorio` Git marketplace and install `blendtorio@modtorio`. The plugin README gives the exact
  request.

After installing, open your own project folder and start a new session. For Blendtorio, ask for
`forge setup`. Its README lists the prerequisites: Windows, Blender 5.2 LTS and Python 3.12 with `numpy`
and `Pillow`.

## Licence

The code and documents here are [MIT](LICENSE). Factorio artwork and sounds are not included and stay
the property of Wube Software. The notices say what that means for
[kitbashed sprites](plugins/blendtorio-kitbash/NOTICE.md) and [cut sounds](plugins/blendtorio-sfx/NOTICE.md).

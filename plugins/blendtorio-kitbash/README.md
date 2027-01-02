# Blendtorio Kitbash

Build new Factorio machines out of the game's own sprites. The plugin gives Claude Code or Codex a
kitbashing skill, and a script that turns your Factorio install into a searchable parts library.

It works alone. Add [Blendtorio](https://github.com/GrazerAu/modtorio/tree/main/plugins/blendtorio) when a part has to be modelled in Blender.

## Install

- Claude Code: `/plugin marketplace add GrazerAu/modtorio`, then
  `/plugin install blendtorio-kitbash@modtorio`.
- Codex Desktop: ask Codex to register `https://github.com/GrazerAu/modtorio.git` as the `modtorio`
  Git marketplace and install `blendtorio-kitbash@modtorio`.

Start a new session and ask for a kitbash, such as "kitbash a fermenter from vanilla parts".

## Build the parts library

You need your own copy of Factorio, Python 3.12 or newer with Pillow, numpy and scipy, and about 700 MB
of disk. The build takes a minute or two. The skill runs it for you, or run it from this folder:

```
python -m pip install pillow numpy scipy
python scripts/build_library.py --check
python scripts/build_library.py --factorio-data "<Factorio folder>/data"
```

The library goes to `blendtorio-kitbash/<Factorio version>` in your home folder unless you pass `--out`.
Open its `index.html` for the original sheets and `components/index.html` for cut parts. After a
Factorio update, build again. The script never deletes anything, so remove old versions yourself.

| Factorio 2.1.28 | Original layers | Cut parts |
|---|---|---|
| With Space Age | 4,649 | 325 |
| Base game only | 2,506 | 178 |

The masks were traced on Factorio 2.1.28. If another version changes a sheet, the build leaves out that
sheet and its parts and lists them in `kitbash-library.json`.

## Licence

The plugin's code, masks, notes and skill are MIT. It ships no Factorio artwork, because Wube's terms
allow its art to be distributed only as part of a mod. The pictures you build stay Wube's. Read
[NOTICE.md](NOTICE.md) before you publish anything made with them.

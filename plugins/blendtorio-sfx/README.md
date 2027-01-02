# Blendtorio SFX

Give Factorio machines sounds that match what they do. The plugin gives Claude Code or Codex a sound
design skill, and a script that takes your Factorio install's sounds apart into a searchable library.

The skill matches a noise to each moving part, plays options over a video of your building, checks how
four machines sound together, and writes the `working_sound` Lua once you pick. You judge the sounds,
because the agent can't hear.

It works alone. [Blendtorio](https://github.com/GrazerAu/modtorio/tree/main/plugins/blendtorio) and
[Blendtorio Kitbash](https://github.com/GrazerAu/modtorio/tree/main/plugins/blendtorio-kitbash) make the
buildings.

## Install

- Claude Code: `/plugin marketplace add GrazerAu/modtorio`, then
  `/plugin install blendtorio-sfx@modtorio`.
- Codex Desktop: ask Codex to register `https://github.com/GrazerAu/modtorio.git` as the `modtorio`
  Git marketplace and install `blendtorio-sfx@modtorio`.

Start a new session and ask for a sound, such as "give my ore washer a working sound".

## Build the sound library

You need your own copy of Factorio, Python 3.12 or newer with PyAV, numpy, scipy and Pillow, and about
100 MB of disk. The build takes a few minutes. The skill runs it for you, or run it from this folder:

```
python -m pip install av numpy scipy pillow
python scripts/sound.py build --check
python scripts/sound.py build --factorio-data "<Factorio folder>/data"
```

The library goes to `blendtorio-sfx` in your home folder. To use another place, set `BLENDTORIO_SFX` or put
`--library <folder>` before the verb. Open its `index.html` to search, play and stack parts. After a
Factorio update, build again. Sounds you add yourself stay in the library's `added` folder. Back that
folder up, because the script can't make them again.

Factorio 2.1.28 with Space Age gives 3,363 parts from 3,226 sounds. Music is left out.

Recordings from outside the game can be screened for talking, hiss and stray sounds. That part is
optional. It needs torch, transformers and soundfile, and downloads two public models of about 1 GB together.

## Licence

The plugin's code, notes and skill are MIT. It ships no Factorio sound, because Wube's terms allow its
assets to be distributed only as part of a mod. The cuts you build stay Wube's. Read
[NOTICE.md](NOTICE.md) before you publish anything made with them.

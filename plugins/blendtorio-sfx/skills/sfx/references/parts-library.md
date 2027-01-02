# Sound parts library

Read when: building the library, writing a recipe, adding a sound, checking a licence, or after a
Factorio update.

Commands below are short for `python "${CLAUDE_PLUGIN_ROOT}/scripts/sound.py" <verb>`. `--help` after a
verb lists its options. The library is in `~/blendtorio-sfx` unless `--library <folder>` comes before the
verb or `BLENDTORIO_SFX` is set. The user can browse and play every part on its `index.html` page.

## Building the library

1. Run `sound.py build --check`. Pass `--factorio-data <folder that holds base/>` when it finds no
   install. It prints the Factorio version and where the library will go.
2. Tell the user the folder and that it needs about 100 MB and a few minutes. If PyAV, numpy, scipy or
   Pillow is missing, ask before installing it with `python -m pip install av numpy scipy pillow`.
3. Run `sound.py build`. It refuses a folder that holds other files, a mod folder and the game's folder.

After a Factorio update, build again. Sounds the user added stay. Cuts for older versions stay in
`cuts/<version>` until the user deletes them. The plugin lists which buildings use each sound in
Factorio 2.1.28 with Space Age. To refresh that list, run Factorio with `--dump-data` and no other mods,
then add `--dump <script-output/data-raw-dump.json>` to the build.

## Parts

| Kind | What it is |
|---|---|
| `bed` | A whole running sound, straight from the game. It may hold one noise or many |
| `hit` | One short event, often with several takes |
| `run` | A longer sound that ends |
| `stroke` | One turn of a repeating machine |
| `layer` | A cut of a bed. `.steady` drops short hits, `.rhythm` keeps only them, and `.low`, `.mid` and `.air` are pitch bands |

A cut is not a single noise. Anything longer than about a second stays in `.steady`. `find` also
shows a computer's guess of what a part sounds like after `~`, and the guess can be wrong.

## Recipes

```json
{"building": "my-rotary-kiln", "name": "gears-turning", "frames": 32, "fps": 30, "max_sounds": 3,
 "layers": [
  {"part": "base/train-wagon-wheels", "volume": 0.147, "speed": 0.85, "why": "the drum's iron rings on their rollers"},
  {"part": "base/driving/vehicle-surface-stone", "volume": 0.065, "why": "ore tumbling in the drum"},
  {"part": "base/furnace", "volume": 0.348, "why": "the fire inside"},
  {"part": "base/oil-refinery-accents/oil-refinery-gear", "frame": [0, 16], "volume": 0.27, "distance": 0.5, "why": "the gear ring's teeth"}]}
```

- `frames` is the building's `frame_count`. `fps` is 60 × `animation_speed` × `animation_progress`
  × crafting speed. An unset `animation_progress` is 0.5 on crafting machines, and 1 on mining drills
  and beacons. Leave crafting speed out when `match_animation_speed_to_activity` is false.
- Use `"role": "bed"` for a steady loop. The mixer needs at least one. If the machine has
  only intermittent sounds, flag that limit and leave out any unrelated hum.
- Use `"role": "hit"` for any sound tied to a frame, including a slide. `frame` counts from
  0 and starts the file. Choose a take whose rise and fade fit the action.
- Use `"role": "sometimes"` for random sounds about `every` so many seconds. If you omit
  `role`, it follows from the part.
- `volume` is the game's own volume for that layer. `max_sounds` is how many of the building can be
  heard at once.
- `looks` plays a layer only with the named working visualisations.
- `picture_start` is needed when the preview's first picture isn't frame 0.
- Game buildings run from -42 dB (pump) to -25 dB (biolab). The boiler is -34, the heating tower -29
  and the refinery -27. Match the `bed` level that `mix` prints to the closest one.

`mix <recipes> --out <folder> --picture <animation>` makes the previews. The animation is a WebP or GIF
loop, a video, or a folder of stills with one picture per frame, which you can cut from the building's
sprite sheet. `--beside <recipe>` adds a neighbour. `wire <recipe> --out <folder> --mod <mod folder>`
writes the Lua, the files to ship and any credits. Copy them into the mod yourself and set the
prototype's `working_sound` to what the Lua file returns. Both verbs write only outside the mod.

### Overlap

- Use a normal looping main sound for each steady noise. Factorio starts these loops at
  different points even when four machines start on the same tick at the same speed.
  Leave `persistent` and `match_progress_to_activity` off. Check both in the loaded prototype.
  Speed changes alone can make copies of the same recording sweep in and out of phase.
- A sound with a visible start, such as ore beginning to slide, needs a frame accent.
  Keep the pitch and frame. Use different takes of the action when their timing matches.
- For a frame accent with one recording, `wire` sets `aggregation` to play one copy when several
  start within 30 ms. It divides that window by the clip length and caps it at the whole clip.
  Later starts can play over the tail. Loops, random sounds and sets of takes keep their own playback.
- `mix` gives each machine a separate starting point in each loop. The fade starts when the
  machine starts. The same `--seed` repeats the positions across solo, together and staggered
  previews. Keep the same seed when comparing options. If a sweep stands out, try a second
  seed and isolate the loop. Leave the frame cues in place.
- Compare `-alone`, `-simultaneous` and `-several` (staggered). Both groups run four machines.
  In `mix-report.json`, check each group's peak and rise over one machine before preview gain,
  the start times and the skipped duplicates. If a wanted strike disappears, check its frame
  and recording. If a group peaks above -1 dBFS, lower the offending layer.
- `aligned_peak_db` measures a separate stress test with all four machines starting every
  loop at sample zero. Keep that test out of listening clips and their playback gain.
  The game chooses its own positions and applies distance and machine limits.

### Timing a sliding load

An example from a washing drum with 48 frames at 30 fps, whose preview starts on sprite frame 7. With
`"picture_start": 7`, the mixer uses picture 41 for frame 0. If picture 41 already comes first, leave
`picture_start` out.

The ore moves fastest near frame 27. `space-age/foundry-rocks` takes about 17 frames to build up, so it
starts on frame 10. The ring moves 15 teeth per loop, so three short runs of
`base/oil-refinery-accents/oil-refinery-gear` start on frames 0, 16 and 32, one for every five teeth.
The water spray and roller run steadily underneath.

## Adding a sound

```
sound.py add <file> --name <id> --licence <cc0|cc-by|cc-by-nc|own|generated|approved> --from <address or how it was made> [--start 1.2 --end 4.8] [--loop] [--note "..."]
```

Use `--loop` for a running sound. CC BY sounds also need `--title`, `--author` and `--licence-url`, and
`wire` writes them to `credits.txt` for the mod. Check for clipping and background noise first and put
what you find in `--note`. Website previews are fine for trying a sound out. Ship only the full-quality
original.

If the user has a sound generator whose terms allow its output in a mod, make four takes, keep one and
add it with `--licence generated`. This plugin includes no generator.

## Sources and licences

Check each file's licence and any source exclusions. Record the exact version and edits. Skip terms
that prevent distributing the sound in a mod.

Before scripting access to a new site, read its terms for automated search and downloads. If access is
unclear or forbidden, skip scripted access. A clip licence alone does not grant site access.

| Source | Can it ship? |
|---|---|
| Base game file by path | Yes. Expansion files only if the mod requires the expansion, which `wire` checks |
| Cut or edited game file | Yes, inside the user's own mod. Never as a pack or for sale |
| [FSD50K](https://zenodo.org/records/4060432), 51,197 Freesound clips | Yes, and a good first place to look outside. Each clip has its own licence. Skip "sampling+" |
| CC0 | Yes |
| CC BY | Yes, credit the title, author, source and licence links and identify edits |
| CC BY-NC | Same credit requirements. Use `--licence cc-by-nc` for non-commercial mods only |
| The user's own recording | Yes |
| Sonniss bundles | Read the bundle's licence first. The user downloads it, not a script |
| 99Sounds | No. Its licence bans passing the files on, and a mod ships them as loose files |
| Other games, BBC archive, Pixabay, Free To Use Sounds | No |
| Paid libraries copied to the Internet Archive | No, whatever the page says |
| Anything else | Read its licence first. Use `--licence approved` only when the user accepts its terms |

Never search or download from Freesound or OpenGameArt with a script. Both ban it. Use FSD50K, or
ask the user to download the sound.

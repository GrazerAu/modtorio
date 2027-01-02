# Noises

Read when: checking picks, screening outside takes, making a numbered reel, or saving picks.

## The user's picks

Keep them in `noises.md` in the sound library's folder, so a plugin update cannot replace them. Create
it on the first verdict with the columns Noise, Kept and Rejected. The user's picks come before the
starting picks below. Use kept sounds first. Never offer a rejected one again for that noise.

## Starting picks

One modder chose these by ear on Factorio 2.1. Offer them as good first takes, not as the user's choice.
Parts under `space-age/` need a mod that requires Space Age.

| Noise | Worked well | Worked badly |
|---|---|---|
| Gears turning, ratchet and pawl | `base/oil-refinery-accents/oil-refinery-gear`, `space-age/cryogenic-plant/cp-anim5-gears` | |
| Heavy iron turning or rolling | `base/train-wagon-wheels`, `base/fight/artillery-rotation-loop` | |
| Shaft, governor or fan turning | `base/fight/gun-turret-rotation-01`, `space-age/agricultural-tower-rotation-loop`, `space-age/tesla-turret-rotation-loop` | |
| Belt or chain running, turbine blades | `base/transport-belt`, `base/transport-belt-working` | |
| Oil return, steam in a pipe | `base/pipe` | |
| Rock being crushed | `space-age/driving/vehicle-surface-metal-rock` | |
| Rocks tumbling in a drum | `base/driving/vehicle-surface-stone` | |
| Rocks falling or sliding | `space-age/foundry-rocks` | |
| Sand and grit sliding | `base/driving/vehicle-surface-sand` | |
| A little sand or grit landing | `space-age/walking/soft-sand` | |
| Wood picked up or set down | `base/item/wood-inventory-pickup`, `base/item/wood-inventory-move` | |
| Water running | `base/pump-fluid-flow`, `base/driving/vehicle-surface-water-shallow` | |
| Small splashes | `base/particles/small-splash`, `base/walking/shallow-water`, `base/oil-refinery-accents/oil-refinery-fluid`, `base/item/fluid-inventory-pickup`, `core/mine-fish` | |
| Heavy hammer blow | `base/cargo-hatch/lower-giga-hatch-closing-stop` | |
| Iron sliding, or a table turning a step | `space-age/cryogenic-plant/cp-anim6-slide-up`, `base/silo-accents/silo-metal-rotate` | `space-age/foundry-metal-scrape` on guide rails sounds like a donkey |
| A slide returning and stopping | `space-age/cryogenic-plant/cp-anim6-slide-down`, `space-age/electromagnetic-plant/emp-slide-stop` | |
| Piston or heavy ram | `base/open-close/silo-open`. For pistons of different size, raise the smallest by about one semitone | `cp-anim6-slide-up` paired with `silo-metal-rotate` sounds harsh and hollow |
| Catch letting go | `space-age/foundry-metal-clunk` | |
| Air escaping from a valve | `space-age/foundry-smoke-puff`, `space-age/cryogenic-plant/cp-smoke-mask-puff` | |
| Fire inside a kiln | `base/furnace` | |

A pump that repeats gear, fluid, slide and splash accents on every stroke turns into a pulse. Run its
water, shaft and belt steadily and save the accent for one visible event.

## New noise

Keep candidates in `<library>/candidates/`, with `noises.json` and the untouched downloads in
`originals/`.

### Screen outside recordings

`screen.py` listens for talking, hiss, worn tape and stray sounds with two public models. It needs torch
2.6 or newer, transformers, scipy and soundfile, and about 1 GB for the models. Ask the user before installing those or
running it with `--download` the first time. If the user declines, say that the take was not screened and
let them hear it before it goes in a mix.

1. Skip recordings that name another noise. For suggested times, run
   `python "${CLAUDE_PLUGIN_ROOT}/scripts/reel.py" --cuts hit <file>` or use `loop` for a steady run.
   Check the actual movement and tail before using a cut. An empty list means no suggestion.
2. Write a JSON array of jobs. Give each job a unique `id`, `file`, `noise` in plain words and `words`
   containing title, description and tags. Supply `cuts` as pairs of seconds or omit for the whole
   file. Set `wet` only for water.
3. Set flags by the requested action, never by length. Use `"hit": true` for impacts and
   `"hissy": true` for deliberate air or steam hiss. Hits warn on dullness and sea but
   still fail on static. Hissy sounds warn on static, worn tone and the word hiss.
4. Run `python "${CLAUDE_PLUGIN_ROOT}/scripts/screen.py" <jobs.json> <results.json>`. Each job needs a
   result with empty `fails`. Inspect `warnings` and disclose them with the choice. Drop clipped or
   tinny takes. Note any top-end cut. A score never overrides a rejection.

### Numbered choices

1. Use up to 12 passing choices per noise. `noises.json` is a list of groups with `id`, `title`, `for`,
   `loop` and `candidates`. Set `loop` for a running sound. Keep all other groups, rows and slot numbers
   intact. Replace a rejected choice in its own slot or append a new one, and mark new rows with
   `"mark": "NEW"`.

   ```json
   [{"id": "01-gears", "title": "Gears turning", "for": "For: my crusher", "loop": true, "candidates": [
     {"part": "base/oil-refinery-accents/oil-refinery-gear", "name": "Refinery gear teeth", "source": "Factorio", "mark": "NEW"},
     {"file": "originals/selector.wav", "cuts": [[0.4, 1.1]], "name": "Gear selector", "source": "FSD50K 123456", "title": "...",
      "author": "...", "url": "...", "licence": "...", "mark": "NEW"}]}]
   ```

2. Give each choice a `name` and `source`. Use `part` for a library ID. For a new file, set `file` and
   the screened `cuts`, `title`, `author`, `url` and `licence` URL. Keep the original's SHA-256 and the
   edits with the row.
3. Run `python "${CLAUDE_PLUGIN_ROOT}/scripts/reel.py" <noises.json> <out folder> <noise id> --check`.
   When the library is not in the usual place, add `--library <folder>` at the end.
   Verify the expected count and numbers. Replace any `GAP` and investigate `QUIET`. Run the command again
   without `--check` to build the numbered video. Send it and ask which numbers to keep.
4. After the user reviews a reel, update `mark` in `noises.json`. Use `KEPT` for picks,
   `REJECTED` for rejects and `HEARD` for reviewed slots left unpicked. Never infer listening
   from sending a reel. All three marks skip normal playback. Use `--replay 3 5` for specific heard or
   kept slots only if the user asks or kept takes fail. Original numbers stay fixed. If nothing
   remains, send no reel.
5. Record picks and rejects in [the user's picks](#the-users-picks). For a new file, run the reel
   command with `--keep <numbers>` and [add the export with credits](parts-library.md#adding-a-sound).
   Keep originals. To tune the screening to this user, save their verdicts as jobs with
   `"verdict": "good"` or `"bad"` in `verdicts.json`, then run `screen.py --test <verdicts.json>` and
   investigate differences.

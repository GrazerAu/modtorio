---
name: sfx
description: Design, kitbash, fix, review or wire sound effects for a Factorio mod, and build, search or add to the local sound parts library. Use for a building, entity or event sound, "this building sounds wrong", or a pass over a whole mod's sounds. Not music.
---

# Mod sound effects

Commands run from the plugin root, the folder that holds `NOTICE.md` and the `skills` folder. Claude
Code shows it as `${CLAUDE_PLUGIN_ROOT}`. Where that text appears unexpanded, use that folder. Give
recipes, `--out`, `--mod` and `--library` as absolute paths, because a plugin update replaces this folder.

## Rules

Sharing sounds:

- Keep the sound library on the user's computer. Never commit, upload or package it, and never offer
  it as a sound pack. Wube allows its sounds, and work cut from them, to be distributed only as part of
  a Factorio mod.
- Name an unchanged game sound by its game path, such as `__base__/sound/...`. Do not copy it into
  the mod. `wire` does this.
- Before the mod is published, check that its licence does not claim the cut sounds and that it
  credits Wube as [NOTICE.md](../../NOTICE.md) shows.

Choosing noises:

- Each layer is one noise, made by one thing the building does: fire, rolling iron, tumbling stone,
  a hammer. If you can't point to the thing, leave the noise out. No bells, voices or mood sounds.
- Use a whole file that holds only that noise, such as `base/train-wagon-wheels` or `base/furnace`.
- Never layer a busy machine sound, such as the pumpjack or foundry, or a cut of one. Extra noises
  stay in the cut.
- Use the fewest layers that cover the work. Parts that make the same noise at the same
  time can share a layer.
- Give neighbouring machines distinct main sounds unless the mod pairs them as upgrades.

Making them fit:

- Keep continuous sounds quiet and steady. A sound rises and falls only when the work does.
- Add an impact only when something visibly lands.
- No hard knock on every turn of a short loop. Soft gear teeth that run together are fine.
- A hit you can see plays on the picture where it lands.
- For work with a rhythm, such as hammering, use whole runs cut from one real recording. Never
  build the rhythm from single hits.
- Keep impacts at their original speed and pitch. When similar moving parts differ in size,
  try a slightly higher tone for the smaller part. Slowing a steady noise a little is fine.
- Never change an animation to fit a sound.

Working with the user:

- You can't hear. Say what you measured, and that the user has to judge the sound.
- Say where each noise really comes from, such as "train wheels, standing in for the drum".
- When the user rejects a noise, replace it. Don't filter it.
- Change nothing in the mod until the user picks.

## Procedure

First find the library. Run `python "${CLAUDE_PLUGIN_ROOT}/scripts/sound.py" find gear`. If it says the
library is not built, or its `sfx-library.json` names another Factorio version than the install,
[build it](references/parts-library.md#building-the-library).

For a library search alone, follow [find-sounds.md](references/find-sounds.md). For a building:

1. When two tiers of a machine share their sound, design one set of options for both. If the base
   sound is already approved, reuse it on the upgrade and go to step 8. Check the recipes, the current
   sound and where it is set. Follow a full animation loop. Break everything that moves or makes
   noise down to the smallest groups that work together. A pair of meshing gears is one group. A
   roller, water jets and sliding ore each do a different job. Include quiet parts and sources such as
   a fire inside a kiln.
2. For each group, check the user's own picks and then the
   [starting picks](references/noises.md#starting-picks) against the animation. Reuse picks for
   supporting actions. Ask only about the building's main noise if it needs more takes for the
   mixes. If fewer than two fit, [find candidates](references/find-sounds.md) for that noise only. Send
   one numbered reel only when new choices pass, then wait for the user's picks. If an action has no
   usable take, report the gap and stop before mixing.
3. [Time each sound](references/parts-library.md#timing-a-sliding-load) against the animation.
   Mark what runs constantly. For work that comes and goes, mark the frames where it starts,
   peaks and dies away. Allow for the recording's own rise and fade. Check where the loop wraps.
4. If timing rules out a take, try another pick. If none fits, return to step 2 for that action. If
   the user supplies or asks for a new sound, [add it](references/parts-library.md#adding-a-sound) and
   time it the same way.
5. List every group that makes noise and the frames it plays on. Every
   [mix](references/parts-library.md#recipes) covers the whole list. Groups may share a layer.
   Keep small parts quiet. Make three mixes if three main takes work, otherwise use the two
   that fit. Each needs a different recording for the main noise. Run `sound.py mix` with
   `--picture` for all options together. Check [overlap](references/parts-library.md#overlap)
   with one machine, four starting together and four starting one by one. Compare both groups
   with the solo. Check that a shared blow lands once and later blows still sound. Fix warnings
   and repeat both tests. If random sounds bunch up, check another `--seed` as well.
6. Send the user:
   - any unheard noise the user needs to judge, named for its action and level matched,
   - each mix as a video of the building running, all turned up by the same amount,
   - one line per option saying what they will hear.
7. Save the recipes, any downloads and the user's exact words with the mod's sources, in a folder
   its release leaves out. Skip the videos, since `mix` can remake them. Record each kept or
   rejected sound in the [user's picks](references/noises.md#the-users-picks).
8. Put the chosen one in with `sound.py wire`. Keep the layers separate and leave other sounds alone.
   Load the mod and check that it starts without errors. Run Factorio with `--dump-data` and compare
   the building's `working_sound` with the generated Lua for the takes, frames, duplicate limits and
   machine count. Then ask how it sounds in the game.

If it sounds wrong in the game, ask the user for a recording of the game's own audio before changing
anything. Then change one layer at a time. To compare a file's loudness with a game sound, use
`scripts/compare_levels.py`.

### Whole mod

1. Run Factorio with `--dump-data` and list each building's `working_sound` from
   `script-output/data-raw-dump.json`.
2. Keep a copied sound when both buildings do the same work. Change one from a different kind of
   machine, or one timed to another building's animation. Ask before giving a sound to a building
   that was made silent on purpose.
3. Agree the order with the user, then do one family of buildings at a time.

## References

| Condition | Read |
|---|---|
| Building the library, writing a recipe, adding a sound, checking a licence, or after a Factorio update | [parts-library.md](references/parts-library.md) |
| Finding more takes in the library or outside it | [find-sounds.md](references/find-sounds.md) |
| Checking picks, screening outside takes, making a numbered reel, or saving picks | [noises.md](references/noises.md) |

---
name: kitbash
description: Kitbash or recolour a Factorio building, cover, pipe end or moving part from the game's own sprites, or build and search the local parts library. Use for "kitbash", "make it from vanilla parts", "recolour the vanilla furnace" or "find me a piston sprite". Not for Blender models or flat icons.
---

# Kitbash

Commands run from the plugin root, the folder that holds `NOTICE.md` and the `skills` folder. Claude
Code shows it as `${CLAUDE_PLUGIN_ROOT}`. Where that text appears unexpanded, use that folder.

## Rules

- Keep the parts library and every donor sheet on the user's computer. Never commit, upload or
  package them, and never offer them as an asset pack. Wube allows its art, and work cut from it, to be
  distributed only as part of a Factorio mod.
- Put finished kitbashed sprites only in the mod that uses them. Before the mod is published, check
  that its licence does not claim them and that it credits Wube as [NOTICE.md](../../NOTICE.md) shows.
- Use an unchanged game sheet by its game path, such as `__base__/graphics/...`. Do not copy it
  into the mod.
- When a part comes from Space Age and the mod does not require Space Age, tell the user before using
  it. Wube's terms do not say whether that is allowed.
- Get permission from the author before cutting up another mod's art.
- Build every visible part and effect from Factorio base or Space Age sprites, from rough layouts to the
  final animation, unless the user allows a bespoke part. That includes liquids, bubbles and moving rods.
  Masks, colour grading, and shadows or light derived from the cuts are fine. Other mods' machines may
  stand beside the building for comparison, but keep their pixels out of it.
- Never stretch or squash a sprite. Use one scale factor for both axes.

## Procedure

1. **Find the library.** Skip this to recolour a whole game sheet, which needs no library. Look for
   `kitbash-library.json` in `~/blendtorio-kitbash/<Factorio version>` or the folder the user names. If it
   is missing, or its `factorio` version differs from the install, run:

   ```
   python "${CLAUDE_PLUGIN_ROOT}/scripts/build_library.py" --check
   ```

   Pass `--factorio-data <folder that holds base/>` when it finds no install. Then run it again
   without `--check`. It needs about 700 MB, so tell the user where it will go first. If Pillow, numpy
   or scipy is missing, ask before installing it. The script builds only into a new or empty folder.
   Ask the user before deleting an older library.
2. **Choose the route.** For a cover, fitting, repair, recolour or quality pass within an existing
   layout, keep the approved outline and any feature the user praised, and go to step 5. Do step 6
   whenever a port or fitting is touched. For a new building or a new layout, the user makes the decisions
   in steps 3 and 4. Reuse any decision already made for this brief.
3. **Confirm the building spec.** Check the prototype and recipes, write the
   [building spec](references/layouts.md#building-spec) and ask the user to confirm it. Stop until they do.
4. **Let the user choose the layout.** Make [greyscale options](references/layouts.md#greyscale-options)
   from the confirmed spec. Wait for every artist, show the full set together and ask which to develop.
   Stop until they choose.
5. **Build it.** Record the chosen code, its defining features and any changes asked for. Follow
   [cutting and joining](references/cutting.md). Write one generator script in the mod's art folder, and
   start with the original sprites. When artists take turns, use the
   [handoff checklist](references/handoffs.md). For a change of colour alone, follow
   [recolouring](references/recolour.md) instead.
6. **Fit every port.** List each fluid port and its role, so ports such as fuel and feed read apart at
   game size. Then fit each one in every facing and mirror with [Fit pipes](references/cutting.md#fit-pipes).
7. **Wire it.** Pack the frames and work out scale, shift and speed with
   [sheet maths](references/sheet-math.md), then set the prototype fields from
   [animation wiring](references/animation-wiring.md).
8. **Check it.** Complete [Check it](references/cutting.md#check-it), then load the mod and look at the
   building in game, idle and working, beside a vanilla machine with the same kind of port.
9. **Ask for approval.** Show the sprites at game size, the working loop and the icon. Name any fault
   that remains and anything you could not check in game.

If the requirements change, return to step 3 for the revised points. If a fix would replace the chosen
layout, return to step 4.

When no donor has the needed view or movement, tell the user. With Blendtorio installed, offer to model
that part with `blendtorio:model`.

## References

| Condition | Read |
|---|---|
| Searching the library, placing a part by its anchor, or reading the JSON from a script | [library.md](references/library.md) |
| Cutting, joining, shading, fitting or checking parts | [cutting.md](references/cutting.md) |
| Preparing a spec or greyscale options | [layouts.md](references/layouts.md) |
| Checking a donor's viewing angle and light, or judging an outline | [building-perspective.md](references/building-perspective.md) |
| Changing the colour of a part or a whole machine | [recolour.md](references/recolour.md) |
| Packing a sheet, or setting `scale`, `shift` or `animation_speed` | [sheet-math.md](references/sheet-math.md) |
| Setting idle, working, glow and shadow layers in Lua | [animation-wiring.md](references/animation-wiring.md) |
| Two or more artists working on one building in turn | [handoffs.md](references/handoffs.md) |

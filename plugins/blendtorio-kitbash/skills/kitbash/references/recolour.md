# Recolouring game art

Read when a part or machine needs a different colour.

## Choose the method

| Need | Method |
|---|---|
| Darker, or pushed toward a colour it already has | `tint` in Lua on the game's own sheet. No picture to ship |
| One material in another colour, keeping its wear | `scripts/recolour.py`, which moves one band of hues |
| A part graded to match its neighbours in a kitbash | `grade` or `light` in `scripts/kit.py`, inside the generator |

Try `tint` first. It multiplies each channel, so it can darken but never brighten, and a strong tint
flattens the art. Move to a new picture only when a tint cannot reach the colour.

A recoloured sheet is still Wube's art. Ship it only inside the mod, and leave it out of the mod's own
licence.

## Recolour one material

Run these from the plugin root. The first prints how much of the picture falls in each band of hue. The
second writes a new picture.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/recolour.py" <donor.png>
python "${CLAUDE_PLUGIN_ROOT}/scripts/recolour.py" <donor.png> <out.png> --from-hue 120 --width 40 --to-hue 250
```

1. Read the material's band off the first command. Do not guess it. Hues are LCh degrees, where red
   is near 40, rust 55, yellow 100, green 135 and steel blue 265.
2. Set `--from-hue` to the middle of the band and `--width` to the reach on each side. Too wide, and the
   next material changes with it. Too narrow, and its edges keep the old colour.
3. Raise `--min-chroma` if grey steel picks up the new colour. Lower it if worn patches stay behind.
4. Use `--chroma 0.8` for a duller result. Lightness never changes, so wear and shading survive.
5. Keep the command in the mod's art folder, and run it on the game's sheet each time. Running it on its
   own output moves the colours twice. A Factorio update can change the donor.

The script leaves transparency alone and refuses to write into Factorio's data folder or over its donor.

## What to leave alone

Look at every file the machine uses and decide on each one.

| File | Why |
|---|---|
| `*shadow*` | Black with soft edges. Recolouring gives coloured shadows |
| `*mask*`, `*tint*` | The game colours these itself, by force, fluid or recipe |
| `*light*`, `*glow*`, `*emission*` | They add light. Moving the hue changes the light and not the object |
| `*smoke*`, `*steam*` | Grey pictures that the game tints |
| `*integration*`, `*remnants*` | Dirt and rubble. Match them only if the old colour shows in them |
| `*reflection*`, `*window-background*`, `*fluid-background*` | Drawn by the engine in its own way |

- Base game icons hold several sizes in one 120 by 64 strip. Recolour the first 64 by 64 and ship that
  alone.
- Recolour a terrain tile's transition sheets in the same pass, or every edge keeps a rim of the old colour.

## Check it

- Look at it in game on grass, sand and concrete, beside the vanilla machine it came from.
- Look for a rim of the old colour along edges, and for grey parts that changed.
- Compare it with the mod's other machines at normal zoom with colour hidden. Two machines that differ
  only in colour are easy to confuse.

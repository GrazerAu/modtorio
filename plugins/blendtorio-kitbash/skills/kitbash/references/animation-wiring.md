# Wiring idle and working animation

Read when putting finished sheets into a prototype in Lua.

## Pick the field

Match the field to the prototype type. The game ignores a field the type does not have, so a wrong one
fails silently.

| Prototype type | Field |
|---|---|
| `assembling-machine`, `furnace`, `rocket-silo` | `graphics_set.animation` and `graphics_set.idle_animation` |
| `mining-drill` | `graphics_set.animation` and `graphics_set.idle_animation` |
| `beacon` | `graphics_set.animation_list` |
| `lab` | `on_animation` and `off_animation` |
| `boiler` | `pictures.north`, `east`, `south` and `west`, each with `structure` |

When you copy a vanilla machine, clear its old `graphics_set` first. Leftover
`working_visualisations` draw the donor's fire, smoke and lights over the new art. Clear
`graphics_set_flipped` too if the donor has one.

## Split still from moving

Keep the body still and put only what moves in a small sheet. That saves video memory and stops the
housing from shaking.

| Layer | Put in it | Lua |
|---|---|---|
| Body | Everything that never moves, one frame | `repeat_count` equal to the moving layer's `frame_count` |
| Moving part | Gear, rod, fan or fluid, cropped to the box it travels through | `frame_count`, `line_length`, `animation_speed` |
| Shadow | The ground shadow, one frame | `draw_as_shadow = true`, with `repeat_count` |
| Glow | Lit glass, coils and arcs | `draw_as_glow = true`, usually in `working_visualisations` |

Every layer of one animation must play the same number of frames. Give them all the same
`animation_speed`, because the first layer sets the speed for the rest. Set only one of `draw_as_shadow`,
`draw_as_glow` and `draw_as_light` on a layer.

```lua
local path = "__my-mod__/graphics/entity/fermenter/"

local function layers(moving)
  return {
    layers = {
      { filename = path .. "body.png", width = 224, height = 256, scale = 0.5, shift = { 0, -0.25 },
        repeat_count = 32, animation_speed = 0.5 },
      { filename = path .. "gears.png", width = 96, height = 80, scale = 0.5, shift = { 0.5, 0.25 },
        frame_count = moving and 32 or 1, repeat_count = moving and 1 or 32,
        line_length = 8, animation_speed = 0.5 },
      { filename = path .. "shadow.png", width = 320, height = 160, scale = 0.5, shift = { 0.75, 0.25 },
        repeat_count = 32, animation_speed = 0.5, draw_as_shadow = true },
    },
  }
end

local fermenter = data.raw["assembling-machine"]["fermenter"]
fermenter.graphics_set = {
  animation = layers(true),
  idle_animation = layers(false),
  working_visualisations = {
    {
      fadeout = true,
      animation = { filename = path .. "glow.png", width = 64, height = 48, scale = 0.5,
                    shift = { -0.5, 0 }, draw_as_glow = true },
      light = { intensity = 0.3, size = 4, shift = { -0.5, 0 }, color = { 1, 0.6, 0.2 } },
    },
  },
}
```

Leave out `graphics_set.idle_animation` when the machine should simply stop where it is. When you do set
it, its total frame count must match `animation`, or the game refuses to load.

Use a game sheet you did not change by its own path, such as `__base__/graphics/...`, and keep copies of
it out of the mod.

## Working layers

- A `working_visualisations` layer shows only while the machine works. Add `always_draw = true` to
  show it all the time.
- `constant_speed = true` plays a layer at the same rate whatever the machine's speed. Use it for
  smoke and steam.
- `fadeout = true` lets a glow die away instead of cutting off.
- Keep anything visible while idle still, unless the user asks for idle motion. A player tells a stopped
  machine by its stillness.
- For a start-up and slow-down, define `states` in the `graphics_set` and give each layer
  `draw_in_states` with `always_draw = true`. Copy the pattern from the electromagnetic plant in
  `space-age/prototypes/entity/electromagnetic-plant-pictures.lua`.

## Glow sheets

1. Set alpha to 0 on every unlit pixel. Opaque black does not trim and can show as a dark box.
2. Crop all frames to one box around the lit pixels and work out the `shift` again.
3. Check the glow by day and by night, and zoomed in.

## Split a sheet you already have

With Blendtorio installed, this turns a sheet that redraws its still parts into one still sheet, moving
tiles and the Lua for them. Run it from Blendtorio's plugin root:

```
python scripts/forge.py diag split-sheet --help
```

Replace the old layer with its `layers.lua` in order, and carry over extra fields such as `tint`.
Then step through every frame in game and look for seams or flicker.

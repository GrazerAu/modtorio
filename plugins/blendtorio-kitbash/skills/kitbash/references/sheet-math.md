# Sheet, scale, shift and speed

Read when packing frames into a sheet or setting `scale`, `shift` or `animation_speed`.

## Sheet layout

```text
sheet_width  = frame_width * line_length
sheet_height = frame_height * ceil(frame_count / line_length)
```

| Limit | Value |
|---|---|
| One frame | 4096 px a side |
| One file | 8192 px wide. Keep the height within 8192 too |
| One animation | 255 frames played, counting repeats |

Use enough columns to keep the sheet roughly square. Eight is common. When the frames do not fit, split
them over several files with `filenames` and `lines_per_file`.

```python
def pack(frames, columns):
    w, h = frames[0].size
    sheet = Image.new("RGBA", (w * min(columns, len(frames)), h * -(-len(frames) // columns)))
    for i, frame in enumerate(frames):
        sheet.paste(frame, (i % columns * w, i // columns * h))
    return sheet
```

## Scale

On-screen size at default zoom is `pixels * scale`, and a tile is 32 px. Draw at 64 pixels a tile and
ship with `scale = 0.5`, which is how most vanilla building sheets are made. Do not change `scale` to
make a kitbash fit its footprint. Change the layout instead, so rivets and pipes stay vanilla size.

To fit art that was drawn at another density, measure the building's own width in the sheet. Leave out
glow, smoke and shadow.

```text
scale     = tiles_wide * 32 / body_width_in_pixels
new_scale = old_scale * old_width / new_width        # keeps the size of art you are replacing
```

## Shift

`shift` is in tiles, right and down, and moves the middle of the frame away from the middle of the
entity. When the entity's middle sits at `(cx, cy)` in a frame of `w` by `h` pixels:

```text
shift = { (w / 2 - cx) * scale / 32, (h / 2 - cy) * scale / 32 }
```

- After cropping, subtract the crop's left and top from `cx` and `cy`, then work out the shift again.
- Crop every frame of an animation to the same box, or the machine shakes.
- Give each layer its own shift. The body, shadow and glow sheets usually differ in size.
- Let a tall machine rise above its north edge. Do not shrink it to fit, and do not let it spill over the
  sides or the south edge, where it covers neighbours.

## Animation speed

The game runs at 60 ticks a second, and `animation_speed = 1` advances one frame a tick. Crafting
machines multiply that by `graphics_set.animation_progress`, which defaults to `0.5`, and by crafting
speed unless `match_animation_speed_to_activity` is `false`.

```text
cycle_seconds = frame_count / (60 * animation_speed * animation_progress * crafting_speed)
```

A 48-frame loop at `animation_speed = 0.5` takes 3.2 seconds at crafting speed 1. Mining drills and
beacons default to an `animation_progress` of `1`.

- Time the finished loop in game. Factorio 2.1 slows playback when crafting speed times
  `animation_progress` goes above 1.
- For a slower cycle, add frames. Lowering the speed too far turns the loop into a slideshow.
- Keep a donor's own frames in their own order. Skipping frames to shorten a cycle makes gears and rods jump.

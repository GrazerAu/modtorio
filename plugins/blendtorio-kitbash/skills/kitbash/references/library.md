# Parts library

Read when searching the library, placing a part by its anchor, or reading it from a script.

## What is in it

| Path in the library folder | Contents |
|---|---|
| `index.html` | Every original layer, with its sheet, motion and prototype fields. **Curated parts** is a shortlist of fittings and mechanisms |
| `components/index.html` | Cut parts with anchors. **Moving parts** is the best start for a mechanism |
| `library.jsonl` | One row per original layer: prototype paths, `sheets`, and `frame`, a PNG of the first playback step |
| `components/parts.json` | One row per cut part, also saved as a JSON file beside its PNG |
| `components/coverage.json` | Which cut parts came out of each combined sheet |
| `kitbash-library.json` | Factorio version, and what the build left out and why |

Search by job, surface and motion, not only by machine. A pump can supply a piston, a furnace a frame
and a refinery a sight glass. Both pages can export a kit as JSON. Export it before closing the page.
The export lists paths and placement and holds no artwork.

## Place a part

- Subtract the chosen anchor from the target point, in pixels at native resolution. At 64 pixels a tile,
  multiply both the image size and the anchor by `2 * scale`.
- In Lua, `shift_tiles` puts the default anchor at the entity's origin.
- **Source origin** puts a cut back where it sat in its parent. Use it to line up parts of one machine.
- **Port tile** belongs at the centre of the neighbouring pipe tile.
- Match both basin walls and the water by **Water centre**.
- `crusher-roller-left` and `crusher-roller-right` line up by Source origin, or with their shafts 51
  native pixels apart. For an open hopper use `crusher-in-rim` or `crusher-vertical-in-rim`.

## Read the frames

- Read the PNG in rows using `width`, `height`, `columns` and `frames`.
- Play the one-based `sequence`, including held cells, then apply `mode` and `repeat`.
- A null `speed` means the layer sets none. Check its parent machine.
- `source_fields` describe the donor sheet. Use the part's own size and shift after cropping.
- Use additive blending where `source_fields` asks for it, or a black background shows.

## Limits

- The index shows the first direction and source order. It does not simulate shaders, neighbours or
  how layers combine.
- Motion and role labels are search hints taken from fields and file names.
- A mask keeps only pixels the donor shows. Hidden faces stay hidden, and overlapping rods, teeth and
  dark edges can carry pixels from the surface behind them.

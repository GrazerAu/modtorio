# Output and handoff

Read when working on Lua graphics, sheet layout, crops, splits, sprite memory, receipts, or
in-game checks.

## Graphics output

- `Animation` holds one view. `Animation4Way` holds either one reused view or four views (north,
  east, south, west). Rotated builds emit ordered yaw samples (`RotatedSpec`).
- The Lua emitter rejects incomplete or unrepresentable view mappings and keeps the declared view
  order and count.
- Explicitly declare any optional passes that a build omits, and give each recipe tint its own
  `working_visualisations` entry.
- Keep Factorio's native pipe pictures and pipe covers unless the design explicitly approves
  rendered replacements.
- `lua.animation_block` orders layers as `base`, `mechanism`, `glow`, `smoke`, and `shadow`. Every
  layer sets `width`, `height`, `frame_count`, `scale`, and `shift`. Animated layers add
  `line_length` and `animation_speed`. Held layers use `repeat_count` to match the longest layer
  and also set `animation_speed`. Multi-view animations emit four direction keys.

## Sheets

Frames pack left to right in rows of `line_length` (default 8). Before rendering starts,
`contract.check_sheet` refuses a build for any of these problems:

- A sheet wider or taller than 8192 px (`SHEET_MAX_PX`).
- More than 32 unique frames without an `animation_reason`.
- A multi-row pass whose frame count does not fill its last row.
- `carried_shadow` used without a 1-frame `base` and an animated `mechanism`.
- `crop_passes` applied to `base` or `shadow`.
- `split_passes` applied to a 1-frame pass.

To fix an oversized sheet, adjust in this order: change `line_length`, then cut the frame count,
then lower `ppt`. `sheet.pack` refuses to pack any pass whose sun stamp does not match
`forge/sun.py`.

## Sprite memory

`forge run <build>` forecasts sprite memory at full frame size, then checks the packed sheets
using `forge/calibration/sprite-budget-v1.json`. The packed check trims transparent 4 px strips
and pads each frame to `ceil4(w + 2) x ceil4(h + 2)`. Neither models atlas packing. It reports
8 MiB target, 16 MiB hard, and 24 MiB redesign thresholds without blocking the build. Above
16 MiB it prints a checklist you must answer.

To reduce sprite memory, adjust `EntitySpec` in this order:

1. **Use fewer frames.** Pick frame counts using the poses-per-turn guide in
   `technique/even-rotation-loop`.
2. **Hold static passes at one frame.** Use `pass_frames` on any pass that does not change (most
   often `shadow`).
3. **Crop sparse overlays.** Use `crop_passes` so a sparse overlay ships only the bounding box
   covering its visible pixels across the loop.
4. **Split partially moving passes.** Use `split_passes` to ship frame 0 as a held still plus
   small animated tiles over the moving pixels, with each tile replaying its unique frames via
   `frame_sequence`. A pass where almost every pixel moves gains nothing from splitting.
   - `forge run` refuses to render when the animated passes, not counting shadows and cropped
     passes, together forecast 1 MiB or more, until the build declares `split_passes`.
   - Pass `split_passes=()` only when almost the whole pass moves, when the frames are stages or
     variations rather than a loop, or when shipped art is keeping its existing layers.
   - Shadows and cropped passes are exempt from that refusal, though you should still hold or
     split an animated shadow when it saves memory.
   - Split animated glow passes too: moving light cast onto the body keeps every frame active if
     left unsplit.
   - When a machine has multiple mechanisms or parts on different cycles, declare `moving_groups`
     so each mechanism ships cleanly on its own layer.
5. **Separate moving parts over a still body.** Set `pass_frames=(("base", 1),)`, keep the moving
   parts in `mechanism` and `shadow` (not `base`), set `mechanism_role="layer"`, crop and split
   `mechanism`, and add `carried_shadow=CarriedShadow()` so the moving parts still cast a moving
   shadow onto the body. When a lit tint and the mechanism can hide each other, use `extend_source`
   to tag moving non-tint parts `forge_holdout_for = "tint"`, and the tint members they can pass
   behind `forge_holdout_for = "mechanism"`. If `holdout-ties` fails, sink the standing part's
   hidden face 5 mm into the body in the candidate model, not in `extend_source`.
6. **Share layers across tiers.** When higher tiers keep the same motion and outline, render the
   full layer set in one build, render only the differing layers in the other builds, and have
   every tier prototype point to the same shared sheets.

### View reuse and quality guardrails

- **Duplicate view reuse:** views that share the same source, `source_yaw_deg`, alignment, absent
  passes, and frame size render and ship once; generated wiring points all matching views to the
  first view's files.
- **Keep thin shadows and glows sharp:** never draw a thin shadow at half resolution. Keep glow
  passes at the body's pixel density and reduce their cost with `crop_passes` or `split_passes`.
- **Verify split changes in game:** whenever a layer split changes, compare memory using the
  `shipped` rows, capture every frame of the loop in game beside the previous version, and check
  a tight box around the moving area on the worst frame for flicker or seams.

### How splitting works

- A pixel counts as moving when it changes by more than 12 channel levels (`STRONG`), or by more
  than 2 levels within 4 px of a strong change.
- Automatic splits use disjoint tiles on an 8 px grid; `moving_groups` makes one tile per group.
  Normal-blended tiles overlap the static frame by 2 px. Frames within 4 levels are deduplicated,
  and an automatic cut is kept only if it saves more than `TILE_COST`.
- Install only the static frame, if there is one, and the tile files named in `wiring.lua`.
- Check any consumer mod code that indexes or slices body layers: after splitting, `layers[1]`
  holds only the static frame, or the first tile if the pass has no static frame.
- For external spritesheets outside the normal Forge build flow, run `forge diag split-sheet`.

### Factorio engine limits (2.1.23)

- All layers in one animation run at the first layer's `animation_speed`.
- Every layer must run for the same length: `frame_count`, or the length of `frame_sequence` if
  set, times `repeat_count`. `repeat_count` is a `uint8` (max 255).
- `frame_sequence` is 1-based, and the full animation, including repeats, is capped at 255 frames.
- A `working_visualisations` entry takes one `Animation`, so a split overlay is wrapped as
  `animation = { layers = { ... } }`.

## Colour sprite grouping

Setting `EntitySpec(group_colour_sprites=True)` gives generated colour layers `extra-high` texture
priority while keeping shadows and draw order unchanged. Check custom fittings and stripe owners
separately. Leave this off by default; turn it on only when matched in-game tests, in both uniform
and mixed scenes, show a real improvement across draw calls, sprite counts, render time, and
texture memory.

## Consumer handoff

- **Buildings:** sprites and Lua ship with `out/<id>/build-receipt.json`, which lists generated
  files, hashes, dimensions, passes, and frame counts. Its `icon_handoff` section holds
  `entity_art_hash` plus the item and technology icon paths to regenerate if the consumer ships
  them; the gate rejects missing handoffs and stale hashes. Single-view builds also include
  `icon-source.png`.
- **Items:** `--stage item` writes `<output>/<id>/item/` containing `icon.png` and
  `picture-<n>.png` (64x64 RGBA with no baked mipmaps), `item.lua` (`icon_size = 64`, pictures at
  `size = 64, scale = 0.5`), and `item-receipt.json`.
- **One-view burner smoke:** set all four `*_position` fields to the flue's
  `forge.connections.screen` point.
- **Game plants:** bake decorative plants onto one sheet drawn above the body.
- **Review packet staleness:** a review packet becomes stale whenever `source.blend` changes or
  anything in `target_identity` changes, including `review.json`, the brief, references, helpers,
  adapter, game version, peer sprites, and the hashed pipeline files (`run.py`,
  `forge/contract.py`, `forge/bl/render.py`, `forge/bl/rig.py`, `forge/sun.py`,
  `skills/forge/references/review-gate.md`, and others). Even an uncommitted edit to one of those
  files stales every open packet.
- **Status check:** `forge status <build>` computes `handoff.current` from `source_current`,
  `from_accepted`, `outputs_intact`, and `states_current` for builds that export states. Adding
  `--consumer <folder>` also reports `handoff.consumer.stale_sheets` and requires none to be stale.

## In game

The in-game tools depend on the Factorio workspace launcher and do not ship with the plugin. Check
a packed build in game yourself: copy the receipt-listed files into the consumer mod, load a save
with the building placed in each facing, and inspect it at game zoom by day and night. Before
owner approval, use Blender pictures only; `forge capture <build>` makes the approval preview.

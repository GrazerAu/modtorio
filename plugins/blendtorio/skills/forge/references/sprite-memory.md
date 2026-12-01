# Sprite memory

A packed build's texture cost is what its Lua makes the engine load. Read it after every pack
that changes frames, passes or crops, in the packed budget `forge run <build>` prints.

The `shipped` rows read `sheet-metadata.json` and price each pass as the wiring loads it: its
layers, its RGBA8 bytes and its unsplit RGBA8 bytes. RGBA8 is the uncompressed upper bound. The
HQ figure applies the provisional calibration in `forge/calibration/sprite-budget-v1.json`. The
engine also trims each frame's transparent border unless a sprite sets `no-crop`, so both figures
are upper bounds. The pre-render `estimate` prices every pass at its full canvas on every frame
and only screens a declaration. A `RotatedSpec` has its own pre-render plan
([spec-render-contract.md](spec-render-contract.md#structure-and-rotated-frames)).

## Levers

Use them in this order. Each is a declaration in the build's `EntitySpec`, so `forge.lua` emits the
matching layers and no generated Lua is edited.

1. `pass_frames` holds a pass that does not change, usually the shadow, at one frame. Lua gives it
   `repeat_count` equal to the animation's length.
2. `crop_passes` ships a sparse overlay (glow, tint, smoke, mechanism) at the union of its visible
   pixels instead of the full canvas.
3. `split_passes` ships an animated pass as frame 0 held for the cycle plus animated tiles over the
   pixels that move. Each tile keeps only its unique frames and replays them with
   `frame_sequence`. Use it when the `[sheet] split` line or the `shipped` row shows the tiles
   cost well under the full sheet. A pass that moves almost everywhere, such as a tint over a
   streaming fluid, gains nothing. A sparse overlay from separate sources, such as steam from
   vents far apart, takes `crop_passes` and `split_passes` together: the crop is the sources'
   union, mostly empty, and the tiles cover each source.
4. Fewer frames. The frame count follows the alias rule in `animation_reason`. Lower the speed of
   the fastest repeated feature before cutting frames under it.

## Sheet size limit

[spec-render-contract.md](spec-render-contract.md#sheets) states the sheet limit. Fix a sheet
past it in this order:

1. Change `line_length`: raise it for a sheet that is too tall, lower it for one that is too wide.
2. Use fewer frames.
3. Lower `ppt` in the spec's `Projection` below the standard 64
   ([spec-render-contract.md](spec-render-contract.md#projection)). Only this lever lowers the
   resolution, and `scale` follows it.

## How the split works

[spec-render-contract.md](spec-render-contract.md#split) states when `forge.split` marks a pixel
as moving, how it cuts tiles and when a tile replays a frame. A faint change far from any moving part, such as light from a
turning viewport on a still tower, is held at frame 0. The pack reports `held_share`, `held_max` and the largest error of each rebuilt frame
against its render in `sheet-metadata.json` under the pass's `split.stats`. For a normal-blend
pass the error compares premultiplied pixels, as the engine draws them, so colour under zero
alpha does not count. Tune the thresholds
in `forge/split.py`. The pack fingerprint covers that file.

The canvas is padded to even dimensions, so every tile edge falls on a whole screen pixel at
scale 0.5.

A normal-blend tile overlaps the static layer by a 2-pixel band of still, opaque pixels drawn by
both layers. Without it, bilinear sampling across the static layer's hole leaves a translucent
seam. Translucent band pixels go to the tile alone, because drawing them twice would darken them.
Additive passes need no band, since the filtered sum of two disjoint layers equals the filtered
whole.

The full sheet is still written for review, composites and the shipping sheet. `wiring.lua`
names only the static frame and the tiles, and `split_files()` lists them for receipts and
installers. A consumer installer copies the files `wiring.lua` names, never a fixed list.

## Engine rules (Factorio 2.1.23)

- An `Animation` with `layers` runs at its first layer's `animation_speed`
  ([Animation](https://lua-api.factorio.com/2.1.23/types/Animation.html) `layers`). The static
  layer comes first, so every layer, split or held, states the speed.
- `repeat_count` is a uint8
  ([AnimationParameters](https://lua-api.factorio.com/2.1.23/types/AnimationParameters.html)).
  Layers in one animation must run for the same number of frames, `frame_count` times
  `repeat_count`. The game refuses a 32-frame layer beside a 16-frame one with "Different frame
  counts" and loads them when the second repeats twice (probe on 2.1.23, 2026-10-25,
  `store:evidence/engine-rules-2-1-reprobe-2026-10-25`).
- `frame_sequence` holds 1-based indices. Its length times `repeat_count` is the animation's
  length, capped at 255 frames. A frame referenced more than once loads once, and an unreferenced
  frame does not load
  ([AnimationFrameSequence](https://lua-api.factorio.com/2.1.23/types/AnimationFrameSequence.html)).
- A `working_visualisations` entry takes one `Animation`
  ([WorkingVisualisation](https://lua-api.factorio.com/2.1.23/types/WorkingVisualisation.html)).
  A split overlay is emitted as `animation = { layers = { ... } }`.

## Verification

- `tests/test_split.py` covers rebuild error, deduplication, the additive partition, the emitted
  Lua and the shipped cost.
- In game, capture the building at rest and working at full zoom and at the default zoom. Compare
  it with the unsplit build's capture for seams round the tiles and for any held change that
  should move.

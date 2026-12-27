# Output, handoff and checks

Read for Lua graphics, frames, crops, splits, sprite memory, handoff, in-game checks or tests.

## Graphics output

`Animation` takes one view, `Animation4Way` one reusable view or N/E/S/W, rotated fields
ordered yaw samples (`RotatedSpec`). The emitter rejects incomplete or unrepresentable
mappings and preserves view order and count. Declare missing optional passes. Give each
tint its own `working_visualisations` entry. Keep native consumer pipes and covers unless
the design authorizes rendered replacements.

`lua.animation_block` orders `layers` by base, mechanism, glow, smoke, shadow. Each has
`width`, `height`, `frame_count`, `scale` and `shift`. Animated layers add `line_length` and
`animation_speed`. Adjacent stills repeat via `repeat_count` to match the longest layer.
Multiple views use four keys.

## Sheets

Frames pack left to right in rows of `line_length` (8). `contract.check_sheet` refuses before
rendering: a sheet past 8192 px (`SHEET_MAX_PX`); more than 32 unique frames without
`animation_reason`; a multi-row pass whose frames do not fill its last row; `carried_shadow`
without a one-frame `base` and an animated `mechanism`; `crop_passes` on base or shadow;
`split_passes` on a one-frame pass. Fix an oversized sheet by changing `line_length`, then fewer
frames, then a lower `ppt`. `sheet.pack` refuses a pass whose sun stamp differs from
`forge/sun.py`.

## Sprite memory

`forge run <build>` estimates Lua sprite memory using `forge/calibration/sprite-budget-v1.json`.
Trim transparent 4 px strips, then pad each frame to `ceil4(w + 2) x ceil4(h + 2)`.
It reports target, hard and redesign thresholds (8, 16 and 24 MiB) without enforcing them.
Above 16 MiB answer the printed checklist. Adjust `EntitySpec` in order.

1. Fewer frames, by the poses per turn in `technique/even-rotation-loop`.
2. `pass_frames` holds an unchanging pass, usually the shadow, at one frame.
3. `crop_passes` ships a sparse overlay at the union of its visible pixels.
4. `split_passes` ships frame 0 held plus animated tiles over moving pixels, each replaying its
   unique frames with `frame_sequence`. A pass moving almost everywhere gains nothing.
   `forge run` refuses to render animated passes forecast at 1 MiB or more until the build states
   `split_passes`. State `()` only for such a pass, frames that are stages or variations and not a
   loop, or shipped art keeping its layers. Shadows and cropped passes are exempt; still hold or
   split an animated shadow. Split an animated glow too: its moving light keeps every frame.
   For several mechanisms, or parts on different cycles, set `moving_groups`.
5. Moving parts over a held body: `pass_frames=(("base", 1),)`, the parts in `mechanism` and
   `shadow` but not `base`, `mechanism_role="layer"`, crop and split on `mechanism`, and
   `carried_shadow=CarriedShadow()` for the shadow they cast on the body. Tag holdouts between a
   lit tint and the mechanism in `extend_source`, and sink a standing part's hidden face 5 mm.
6. Shared layers between tiers with the same motion and outline: one build renders the full set,
   others only what differs, and every prototype names the same shared files.

Views with the same source, `source_yaw_deg`, alignment, absent passes and frame size render and
ship once; the wiring names the first view's files for each.

Never draw a thin shadow at half resolution. Keep a glow at the body's density and reduce it with
`crop_passes` or `split_passes`. When a layer split changes, compare memory from the `shipped`
rows, capture every loop frame in game beside the old version, and judge flicker in a box round
the motion at the worst frame.

The split marks a pixel moving above 12 levels (`STRONG`), or above 2 within 4 px of such a
change; cuts disjoint tiles on an 8 px grid; dedupes frames within 4 levels; and overlaps a
normal-blend tile by a 2 px band. A cut must save more than `TILE_COST`. `wiring.lua` names only the
static frame and tiles; an installer copies the files `wiring.lua` names. After splitting shipped
art, search the consumer for code that indexes or cuts the body's layers: `layers[1]` is then the
static frame alone. For a sheet made outside Forge run `forge diag split-sheet`.

Engine rules (2.1.23): layers run at the first layer's `animation_speed`; layers in one animation
run the same `frame_count` times `repeat_count` (a uint8); `frame_sequence` is 1-based and capped
at 255; a working visualisation takes one `Animation`, so a split overlay is
`animation = { layers = { ... } }`.

## Consumer handoff

Building output includes sprites, Lua and `out/<id>/build-receipt.json`.

- The receipt lists only generated files with hashes, dimensions and pass and frame identity, and
  an `icon_handoff` entry: a deterministic `entity_art_hash` and the consumer icon and
  tech-companion paths these sheets make stale. The `icon-handoff` render gate fails a receipt
  without it or with a stale hash. A single-view build writes `icon-source.png`.
- An item build's `--stage item` writes `<output>/<id>/item/`: `icon.png` and `picture-<n>.png`
  (64x64 RGBA, no baked mipmaps), `item.lua` (`icon_size = 64`, pictures at `size = 64, scale =
  0.5`) and `item-receipt.json`.
- A burner's smoke on a one-view body sets the flue's point as all four `*_position` fields, from
  `forge.connections.screen`.
- Plants from game sprites are baked into one sheet over the body, not one layer per sprite.
- A review packet goes stale when its `source.blend` or the target identity changes:
  `review.json`, brief, references, helpers, adapter, game version, peer sprites and the pipeline
  files `target_identity` hashes (`run.py`, `forge/contract.py`, `forge/bl/render.py`,
  `forge/bl/rig.py`, `forge/sun.py`, `skills/forge/references/review-gate.md` among them). An
  uncommitted edit to one stales every open packet.
- `forge status <build>` reports `handoff.current` from `source_current`, `from_accepted` and
  `outputs_intact`; `--consumer <folder>` adds `handoff.consumer.stale_sheets`.

## In game

The in-game tools need the Factorio workspace's launcher and do not ship with the plugin. Check a
packed build in game yourself: copy the receipt-listed files into the consumer mod, load a save
with the building placed in each facing, and inspect it at game zoom by day and by night.
`forge capture <build> --mode blender` records the approval preview from the packet's own render.

## Checks

Use system Python from the engine root and run the affected rows' files with
`python -m pytest <files> -q`. Run callback and pipeline tests before expensive review renders.
The asset row covers final validation. Use the `blendtorio:model` iteration steps during live edits.

| Change | Checks |
|---|---|
| Skills, references or policy | `python scripts/health.py` exits 0; then the workspace validators |
| Asset geometry, materials or animation | Saved candidate and fresh game-size evidence. Use packet review for entities and items or resource proof and packed evidence for ore. |
| Doc health or the publish | `tests/test_health_controls.py tests/test_health_content_routes.py tests/test_health_gate_lists.py tests/test_health_style_numbers.py tests/test_health_test_citations.py tests/test_publish_plugin.py` |
| An engine file added, moved or removed, or `forge/capabilities.toml` | `python scripts/layout.py`, `tests/test_layout.py` |
| A bundle's own code or project style data | that bundle's or project's tests (`<content>/README.md § Tests`) |
| Review flow, packets, preview, supplied geometry | `tests/test_construction_review.py tests/test_review.py tests/test_review_preview.py tests/test_inventory_diff.py tests/test_supplied_geometry.py` |
| Richness, plain parts, material library, close-ups, critiques | `tests/test_richness.py tests/test_richness_scene.py tests/test_review_quality.py tests/test_review_findings.py tests/test_style_profiles.py` |
| Vanilla peers and capture | `tests/test_vanilla_peers.py tests/test_runtime_game.py` |
| Source loading, render setup, GPU queue | `tests/test_source_render_contract.py tests/test_source_render_metadata.py tests/test_run_variant_views.py tests/test_gpu_queue.py` |
| Belts | `tests/test_belt.py tests/test_belt_sheet.py tests/test_belt_joins.py` |
| Packing, splits, Lua layers, budget | `tests/test_split.py tests/test_split_sheet.py tests/test_motion.py tests/test_carried_shadow.py tests/test_lua_layers.py tests/test_composite.py tests/test_budget.py tests/test_sprite_budget.py` |
| Body grade or compositor | `tests/test_grade_record.py tests/test_grade_compare.py` |
| Tone measurement | `tests/test_tone_edge.py tests/test_tone_density.py tests/test_tone_rows.py tests/test_gate_tone_consumer.py` |
| Sun, stamp or calibration | `tests/test_sun_stamp.py tests/test_rotated.py tests/test_calibrate.py`, then the calibration renders (`render-projection.md`) |
| Footprint fill or tree shape | `tests/test_footprint_fill.py tests/test_tree_shape.py tests/test_review_preview.py` |
| Gate registry or scheduling | `tests/test_gate_cli.py tests/test_gate_profiles.py tests/test_gate_scheduling.py` |
| Scene standard or rig | `tests/test_scene_standard.py tests/test_shadow_elevation.py`, then `forge scene check calib_tank` |
| Glow presence or finish roles | `tests/test_glow_subject.py tests/test_finish_roles.py` |
| Moving-part finish | `tests/test_finish.py tests/test_finish_certify.py` |
| Connections | `tests/test_connections.py tests/test_connections_blender.py tests/test_covers.py tests/test_heat_pipe.py` |
| In-game tools | `tests/test_runtime_game.py tests/test_loop_shot.py tests/test_connection_shot.py tests/test_mod_load.py` |
| Helper discovery | `tests/test_discovery_applicability.py` and a bounded `forge find` |

A row that names a gate runs the command `forge verify <build> --profile expert --dry-run` prints
for it. For changes outside the table, name the module's tests you ran. Reuse a passed result for
unchanged code.

### Test admission

- An engine test protects one capability in `forge/capabilities.toml`, is named in its
  `acceptance` command, and states the defect it catches.
- A test of one build or project lives with that content (`<content>/<project>/<bundle>/tests/`).
  Engine tests build inputs from `tests/fixtures/` or `library/calibration/builds/`.
- A parametrized list keeps one case per distinct defect path; a bound is two cases.
- A test that only restates a constant another check fixes is not admitted.
- A new test fails on its defect before the fix; report that failure with the change.

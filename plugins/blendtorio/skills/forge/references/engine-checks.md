# Engine checks and developer rules

Read when: changing Forge engine code, scripts, skills, references, or tests. Asset modellers and renderers do not need this page.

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

## Engine code under `forge/bl/`

These rules apply only to reusable engine code under `forge/bl/`, which runs headless and must
reproduce cleanly. They do not apply to live modelling in Blender.

- Use `bmesh`, never `bpy.ops`, and no Booleans: overlap solids or construct the opening directly.
- Do not use the auto-smooth operator; call `bm.shade_auto(ob, angle)`. Parent with `bm.attach`.
- `bm.box` bakes `centre` into vertices; `cylinder`, `tube`, and `revolve` grow up from their
  origin. Build at the origin and place by transform.
- `matrix_world` is stale until `bpy.context.view_layer.update()`; assertions name the object.

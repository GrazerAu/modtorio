# Affected verification

Use system Python from the Blender tooling root. Select the rows affected by the change and run
their test files with `python -m pytest <files> -q`. Preserve failing or unverified results in the
handback. A complete Python suite requires an explicit user request under the shared workflow.
Run applicable callback and pipeline tests before expensive Blender review renders. A row that names a gate
runs the command `forge verify <build> --profile expert --dry-run` prints for it. Asset
construction checks and fresh visual inspection remain required.

| Change | Checks |
|---|---|
| Skills, references or policy only | Check prose, relative links and contradictions. Run the workspace discovery and agent validators and refresh the plugin when skills change. |
| Asset geometry, materials or animation | Inspect the saved candidate and fresh game-size images. Run its required construction and motion checks through `forge review <build> --source <candidate.blend>`. Python pipeline tests do not substitute for these checks. |
| Adding, moving or removing an engine file, or editing `forge/capabilities.toml` | `python scripts/layout.py` and `tests/test_layout.py`. A new file needs a capability that declares or imports it. |
| A bundle's own code: authoring passes, packers, in-game shot scripts, project style data | That bundle's or project's tests, run as `<content>/README.md § Tests` gives |
| The object inventory or the supplied geometry check (`_inventory_diff` and `_supplied_check` in `forge/review_flow.py`, `forge/bl/supplied.py`) | `tests/test_inventory_diff.py tests/test_supplied_geometry.py` |
| Review ordering or callback contract, the review snapshot, stage timings or `forge review --preview` | `tests/test_construction_review.py tests/test_run_variant_views.py tests/test_review.py tests/test_blender_executable_selection.py tests/test_review_preview.py` |
| Model richness, the plain-part check, the material library check, part close-ups, critique records, the technique-plan finding or project exemplars (`forge/richness.py`, `forge/bl/richness.py`, `library_required` in `forge/style.py`, `part_closeups` in `forge/bl/evidence.py`, `scripts/richness.py`, the richness, parts, plan and critique parts of `forge/review_flow.py`) | `tests/test_richness.py tests/test_richness_scene.py tests/test_review_quality.py tests/test_review_findings.py tests/test_style_profiles.py`, then `forge diag richness calib-tank`, and for a change to the close-ups one `forge review` on a build with a `BlendSource` |
| Vanilla peers: the sprite-to-entity mapping, the in-game capture, its cache or the context board (`forge/vanilla_peers.py`, `scripts/ingame/vanilla_capture.py`, `_context` in `forge/review_flow.py`) | `tests/test_vanilla_peers.py tests/test_runtime_game.py tests/test_richness.py tests/test_review_findings.py`. After a change to the capture's Lua or the matte, raise `SCHEMA` in `forge/vanilla_peers.py` so every cached capture is retaken, run `python scripts/ingame/vanilla_capture.py --content` and inspect a fresh board at game size. |
| Source loading, render setup, GPU queue or frame forwarding | `tests/test_source_render_contract.py tests/test_source_render_metadata.py tests/test_run_variant_views.py tests/test_gpu_queue.py` |
| Belt geometry | `tests/test_belt.py` |
| Belt packing, clipping or direction rows | `tests/test_belt_sheet.py` |
| Sheet packing, splits, Lua layers or sprite budget | `tests/test_split.py tests/test_lua_layers.py tests/test_composite.py tests/test_budget.py tests/test_sprite_budget.py` |
| Body grade, occlusion distance or grade replay | `tests/test_grade_record.py tests/test_grade_compare.py` |
| Tone measurement or the tone gate | `tests/test_tone_edge.py tests/test_tone_density.py tests/test_tone_height_criterion.py tests/test_tone_hot_saturated.py tests/test_gate_tone_consumer.py` |
| Sun standard, sun stamp or calibration | `tests/test_sun_stamp.py tests/test_belt_sheet.py tests/test_composite.py tests/test_rotated.py tests/test_source_render_contract.py tests/test_calibrate.py`, then render the four targets in spec-render-contract.md § Calibration and run `forge diag calibrate` |
| Gate registry, profiles or scheduling (`forge/gates.py`, `scripts/gate.py`) | `tests/test_gate_cli.py tests/test_gate_profiles.py tests/test_gate_scheduling.py tests/test_clean_source.py`, then `python scripts/gate.py run calib_tank --summary` with `--jobs 1` and with the default |
| Scene standard, rig defaults or the scene check (`forge/scene.py`, `forge/bl/standard.py`, `forge/bl/rig.py`) | `tests/test_scene_standard.py tests/test_shadow_elevation.py`, then `forge scene check calib_tank` and `forge scene check` on one content building |
| Glow pass presence or the finish-role check (`forge/bl/render.py`, `forge/bl/materials/roles.py`, `forge/materials/roles.py`) | `tests/test_glow_subject.py tests/test_finish_roles.py` |
| Loop seam or holdout ties | `tests/test_loop_seam.py tests/test_holdout_ties.py`, then the `loop-seam` and `holdout-ties` gates on a looping content building |
| Shadow gates (`forge/shadow_source.py`, `forge/bl/shadow_source.py`, `scripts/shadow_check.py`) | `tests/test_shadow_source.py`, then the `shadow-source` and `shadow-reach` gates on two content buildings, one with a tall caster |
| Moving-part finish, its rest bake or its checks | `tests/test_finish.py tests/test_finish_certify.py tests/test_finish_acceptance.py tests/test_construction_review.py`, then the `finish-certified` gate, and for a change to what the checks measure the `finish-swim` and `finish-wear` gates, on content buildings with moving parts |
| Fluid and heat connections (`forge/connections.py`, `forge/bl/heat_pipe.py`) | `tests/test_connections.py tests/test_connections_blender.py tests/test_heat_pipe.py` |
| In-game tools in `scripts/ingame` | `tests/test_runtime_game.py tests/test_heat_pipe_shot.py tests/test_loop_shot.py tests/test_heat_pipe_ingame.py tests/test_connection_shot.py tests/test_connection_ingame.py tests/test_mod_load.py`. After a change to a helper's Lua or to `runtime_game.launch`, one real run of each changed tool on a registered project. |
| Efficiency audit (`forge/bl/scene_audit.py`, `run.py --stage efficiency`) | `tests/test_scene_audit.py` |
| Helper discovery | `tests/test_discovery_applicability.py` and a bounded `forge find` query for the changed output |

For changes outside this table, inspect the affected module's existing tests and name the selected
files in the handback. Run additional checks when a change, failure or unresolved concern warrants
them. Reuse a passed result for unchanged code rather than restarting its command.

## Test admission

These rules decide whether a test enters or stays in the engine suite under `tests/`. Apply them
to every added or changed test, and move or remove a test that fails one.

- An engine test protects one capability in `forge/capabilities.toml`. Its file is named in that
  capability's `acceptance` command, and its name or docstring states the defect it catches.
- A test of one build or project, such as its geometry, art, tuning, authoring scripts or style
  data, lives with that content: `<content>/<project>/<bundle>/tests/`, or
  `<content>/<project>/tests/` for project-shared code and data. `<content>/README.md § Tests`
  gives the command. An engine test builds its input from `tests/fixtures/` or
  `library/calibration/builds/`, and uses a content build only when no fixture shows the defect.
- A parametrized list keeps one case per distinct defect path in the code under test: a separate
  branch, guard condition, raise or message. Values that reach the same branch are one case. A
  bound is two cases, one on each side of it. Independent parameters take a covering set, in
  which each value appears once, not their cross product.
- A test that only restates a string, path, count or constant that the code or another check
  already fixes is not admitted.
- A new test fails on its defect before the fix: run it against the unfixed code, or against a
  mutation that reintroduces the defect, and report that failure with the change.

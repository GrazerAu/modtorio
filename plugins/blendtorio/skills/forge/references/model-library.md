# Core materials and construction kit

Open this reference when selecting shared finishes, project sets, surface layers or kit parts.

## Shared finishes

Run `forge library init` in the content root to install Core textures and build the library.
Use `forge library index` to check receipts. Run
`forge find "steel" --project <project> --json` to see matching project and inherited
variants and their origins. Use `forge library list --project <project>` for saved assets.

If the sawn timber maps are missing, the receipt reports `procedural-fallback`. To replace
them, place a matching 1024 by 1024 set under `textures/core-timber-sawn/`. Name the files
`core_timber_sawn_diff_1k.png` (sRGB), `core_timber_sawn_rough_1k.png` and
`core_timber_sawn_disp_1k.png` (linear). Run `forge library build-materials --core` again.

Append a finish with `forge library append --project <project> --material steel.carbon`.
Add `--moving` for parts that move. Omit the project to select Core directly. Project
overrides take precedence when a project is supplied.

In Blender use `forge.bl.core_materials.material(cls, variant, moving=False, project=...)`.
Timber needs a Grain UV map. Put a backing part behind transparent glass so the pane reads
at game size. Judge new finishes on representative parts at game size under the same light.

## Project materials

A project can declare `materials.toml` with `schema = 1`, `extends = "core"`,
`core_version = ">=1,<2"`, and a project version. A prefix distinguishes its Blender names.
Use `[default]` to select variants, `[override."iron.cast"]` to change arguments, and
`[add."class.variant"]` for a new finish. Give each change a reason. Use `replace = true`
to replace the arguments instead of merging them. Hide an inherited variant with a reason
in `[hide]`.

The index refuses unchanged overrides (E1), duplicate additions (E2) and missing reasons
(E3). It warns about matching shader graphs in Blender (W1) and similar parameters (W2). Build the project library with
`forge library build-materials <project>` after changing definitions.

## Material sets

Define optional role mappings in the project file.

```toml
[sets.steam]
housing = "iron.cast"
shaft = "steel.machined"
```

Use `forge library sets --project <project>` to list them. Append selected roles with
`forge library append --project <project> --set steam --role housing --role shaft`.
Roles must refer to effective, visible variants. Use sets as selection guidance and follow
the building recipe and approved project standards for the actual material choices.

## Surface layers

Pass `layers={"soot": 0.5, "grease": 0.4}` to `material` for an isolated finish with
surface layers. The supported strengths run from 0 to 1. Layers apply in the order
`oil_stain`, `grease`, `soot`, `frost`. Use them on opaque surfaces. Glass, emission and owner
paint need their own treatment. Use the moving form for animated parts.

## Construction parts

Use `forge.bl.kit` for shared industrial parts. Pass the project material resolver through
`materials=` when the part should use project finishes. Use the part's material argument
when a single finish needs changing. Keep project-specific geometry in the project.
Check belt travel against tooth pitch per frame and inspect moving parts at loop boundaries.

| Need | Builder | Sizing or animation |
|---|---|---|
| Sheet joint | `riveted_seam` | `seam_end_on_bend` |
| Pipework | `bolted_flange`, `riveted_bend`, `riveted_pipe` | `flange_sizes`, `bend_sizes` |
| Controls | `handwheel`, `globe_valve`, `sight_glass` | `wheel_sizes`, `valve_sizes` |
| Mounts | `bolted_strap`, `cast_plinth`, `timber_saddle` | `plinth_sizes`, `saddle_sizes` |
| Gear train | `open_gear`, `pegged_bevel_pair` | `gear_sizes`, `loop_turns` |
| Drive belt | `laced_belt` | `belt_travel` |

Use `flange_sizes` for sheet pipes. The cast elbow uses its own heavier flange.

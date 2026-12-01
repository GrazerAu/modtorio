---
name: render
description: Render a saved Blender source or a procedural build into Factorio views, passes, sheets, derived placement, and Lua graphics; not model reconstruction.
version: 3.0.0
---

# Forge render

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.



Own the mapping from a resolved scene to Factorio graphics. Never choose or recreate the model.

## Required context

Read `../forge/references/build-contract.md`. Open
`../forge/references/factorio-output.md` only when emitting or changing Lua graphics, and
`../forge/references/sprite-memory.md` when choosing frames, crops or splits or when the shipped
cost is over the calibration target. Open `../forge/references/compositing.md` when changing a
pass's lights, the body grade or how layers combine into sheets.

## Procedure

1. Run `forge validate <build>`. `<build>` is a build id such as
   `calib-tank`, not a file path.
2. Confirm the declared footprint, passes and animation samples, and the view set and source
   variants where the build declares them.
3. Render a still of the pinned source with `forge render <build> --stage preview`. It renders
   the adapter's declared source in the first view only. A candidate preview is
   `forge review <build> --source <candidate.blend> --preview`.
4. Run `forge run <build>` for the final render, packing, Lua, the packed budget with its
   alpha-cropped and shipped texture cost, the receipt and the production checks. A belt,
   structure or rotated sprite renders and packs with
   `forge render <build> --stage belt|structure|rotated --pack`. An item renders and packs with
   `forge render <build> --stage item`, below.
5. When the build replaces sheets a mod already ships, set frame 0 of the new body sheet beside
   the shipped one at game size before handing it on; a new or calibration build has none. A part
   the change did not touch must look the same. A difference there is a source regression to
   trace, not a render setting to tune.

Before handoff, inspect the isolated packed shadow and the registered body composite against
[the shadow contract](../forge/references/projection-sun.md). A sun stamp checks lighting
parameters. It cannot establish that the delivered shadow has the correct layer shift or
orientation. Trace a mismatch through render, packing and placement before changing any light.
A corpse or remnant takes its shadow as an ordinary tinted layer, not `draw_as_shadow`
([combining the layers](../forge/references/compositing.md#combining-the-layers)).

Report construction checks, export integrity, functional tests and visual acceptance separately.
Name the source and images actually reviewed and any open defect. A successful production run
does not imply independent visual acceptance. Return visible design failures to the modeller
and retain unrelated passing technical evidence.

View declarations support fixed, cardinal, rotated-N and custom sets. The standard building emitter
accepts one reusable view or the complete four-cardinal set; use the existing `RotatedSpec` path or
an explicit custom emitter for other Factorio prototype shapes. Each view may select a different
source variant, frame envelope or optional effect pass. Rectangular footprints are valid and derive
their frame per view. Body and shadow passes cannot be absent.

An item build declares `ITEM` (`forge.item`) and no entity spec. Every item renders through the
built-in `item` camera profile, 45 degrees with the buildings' sun from the west, which no
`CAMERA` or `style.json` replaces. `forge render <build> --stage item-geometry` checks every pose without the
GPU. `--stage item` writes `<output>/<id>/item/`: `icon.png` and `picture-<n>.png`, 120x64
strips of the 64, 32, 16 and 8 px mips at x 0, 64, 96 and 112 with the long axis 62 px on the
64 px mip; `item.lua` with `icon`, `icon_size = 64` and `pictures` entries of
`size = 64, scale = 0.5, mipmap_count = 4`; `board.png` on the slot and a belt; `orbit.png`; and
`item-receipt.json`. The `item-strip` and `item-fit` gates check the strips on disk. A strip that
touches its frame or misses the fit is a framing fault to report, not a scale to tune.

`scale`, `shift`, frame dimensions and sheet layout are derived. Fix the declaration or scene and
rerender; never hand-tune generated Lua. A diagnostic turntable does not change shipping views.

Run focused checks during iteration and the complete pipeline gate once on the final unchanged
candidate. A failing gate does not stop delivery to the user's review: when a model gate stops
`forge run` before the receipt, run the render and pack stages directly, and list each failure
with one line on why in the review package. The user's approval there accepts it. Producing or replacing an entity's sheets makes its consumer item icon and technology
icon stale; the render gate set's `icon-handoff` check fails a receipt that does not name the
deterministic `entity_art_hash` and which consumer icon and tech-companion paths to regenerate
(`../forge/references/mod-handoff.md`). Consumer installation, including that icon regeneration,
is a separate, resolved project operation.

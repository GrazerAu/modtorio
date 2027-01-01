---
name: building-icon
description: Design or redo a Factorio building's inventory icon from its Blender model. Use for building icon options, readability at slot size and tier variants. Use blendtorio:render for exporting an approved composition and blendtorio:model for standalone items or the world model.
version: 1.0.0
---

# Building inventory icons

The engine is the plugin root: the folder that holds `engine.json` and the `skills` folder this skill is in. Claude Code shows it as `${CLAUDE_PLUGIN_ROOT}`; where that text appears unexpanded, use that folder. `forge <verb>` in this skill and the references it links runs as `python "${CLAUDE_PLUGIN_ROOT}/scripts/forge.py" <verb>`; links resolve relative to this file. Before the first forge command of a session, run `forge setup --check`. When it prints `export: not ready`, stop and give the user its `missing` lines; if the user chooses to continue without Forge, say in every delivery that no Forge check ran. `forge setup` also records the store, output and content folders (README.md). A `<content>/<project>/...` path in a recipe or reference names the author's own builds, which do not ship; the recipe's `impl` helper is the reusable part. A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a recipe, reference or code comment is a maintainer's record or test, which does not ship; the figure stated beside it is the result. Engine output naming forge-model, forge-building-icon, forge-render, forge-verify, forge-update, forge-critic means blendtorio:model, blendtorio:building-icon, blendtorio:render, blendtorio:verify, blendtorio:update, blendtorio:critic.


## Rules

- Work on one requested family and one representative tier. Check the project’s
  exclusions. Skip AI-generated art, placeholders and deferred buildings.
- Use the approved Blender source. Build the icon in a separate scene from its
  geometry. Keep the master, world animation and installed files untouched.
- Choose the icon shape once per building family. For a new family, show three
  distinct arrangements of parts and wait for the owner to choose one.
- Every tier and finish revision must keep the approved icon's silhouette, part
  positions and proportions, working openings, viewing angle, scale and framing.
  Show the tier through paint, materials and markings inside that shape.

## Procedure

### 1. Establish what the icon must show

Identify the installed item, entity, approved source version and project style.
Check the upgrade chain for the tier. Names and power connections can mislead.
Read the project's building icon examples and palette. Look at the actual
approved icons at 32 px. Find the family's chosen icon and its saved scene or recipe
in the consumer's art record.

Collect the **current icon** and a **plain reduction of the current building**
from the same version. Use a complete rest frame with its mechanism visible.
Keep both as controls. Save the full placed view too. Name the outline, the one
working part that explains the machine and the gap that lets you see its action.
If the source or tier is uncertain, resolve it before building options.

If the family already has an approved shape, reuse its scene or recipe and go to
step 5. If only the approved icon survives, match it with the approved model.
Use steps 2 to 4 only when choosing a new family shape. A plain reduction of the
placed building is always a comparison.

### 2. Isolate the useful geometry

Inspect mesh names, connected pieces, material slots and attachments. Use a
disposable copy at a clear pose. Start with every mesh and curve hidden.
Bring back only the large shapes needed for the outline, base, supports and
working opening. Copy individual connected pieces out of busy meshes. Preserve
world transforms when detaching pieces. Leave small fittings, repeated trim,
loose effects, ground and incidental debris out unless they define the outline.

### 3. Build three layouts for a new family

Lay out three alternatives in Blender. Decide what each puts in the foreground
and how the silhouette, tool and opening fit together. Move, rotate, enlarge
and, where needed, duplicate the selected parts. Thicken supports and give the
working part room to read. Keep visible connections to the frame. Check for
floating pieces, missing supports and shapes that touch by accident.

For a press, keep the casting, lower the bench to open the gap under the ram,
and bring the gear faces forward. For a drill, space the uprights around a
larger auger and seat the drive on the bridge. Derive the next machine's
arrangements from its own action. Do not transplant a gear motif by default.

### 4. Prove the shapes before painting

Render the three arrangements in neutral values at the same scale. Inspect
them at **32 px** beside the controls. Can you identify the building and its
action before seeing paint? Can you tell the three arrangements apart? Check
that the outline survives and the tool reads more clearly than in the plain
reduction. Rebuild any weak composition here. Keep a small proof of this step.

### 5. Finish the selected parts

Use the project's tier materials and its building style packet when available.
Match the same upper cover or beam in the icon and placed machine. Apply
finishes by material slot where one object includes several surfaces. Keep a
quiet base, dark recess behind the tool, narrow rubbed edges and distinct
working metal. Use the project's item lighting override for the icon only.
Use a second cue such as contrasting bands on the same housing. If the owner
wants options for a later tier, vary only the finish and internal markings.

### 6. Check and present at inventory size

Use Forge's item studio and item framing tools. For scripted Blender work
use the [background launcher](../forge/references/background-launcher.md).
Save the candidate scene or reproducible recipe with the source pin, extracted
pieces, transforms, materials and camera. Inspect the edges at 64 px, compare
equal grey **32 px** slots at native size and check recognition again at 16 px.

For an existing family, overlay the rendered outline on the approved icon at
64 px. Check the working part and gaps too. Correct any shape drift before
showing the icons side by side at 32 px. Shuffle the tiers and check that the
finish still identifies each one.

Show the placed machine, current icon, plain reduction and proposed icons.
Include the approved family icon for later tiers. Keep the native row even
when showing enlargements. When offering options, recommend one and wait for
the owner's choice.

### 7. After the owner chooses

Keep the chosen composition and the decision with the consumer's art record.
Make only authorised variants. Check mixed slots, belts, ground and the placed
machine at rest and working in Factorio before deployment. Recheck after any
source or finish change. Use [blendtorio:render](../render/SKILL.md) for
approved output and the consumer handoff.

## References

For a source inspection or framing experiment only, use the
[camera and visibility preview](../forge/references/building-icons.md).

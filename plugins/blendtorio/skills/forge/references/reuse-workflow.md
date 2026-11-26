# Reuse and learning workflow

Read this when recording a reusable design rule, selecting a reusable component,
or extracting one from an accepted asset. Recipes own construction decisions.
Python helpers and authored Blender collections own implementations. Search
indexes those sources rather than maintaining a second catalogue.

## Find before making

```powershell
forge find "raked timber support" --limit 2
forge find "one wall with openings" --limit 2
forge find "patchwork lead tank" --limit 2
```

The lookup returns the recipe with its applicability, exclusions, implementation and local example, then parts, library materials and builds ranked by applicability. When the query names a library material, a part the material library states only for other materials, or a recipe whose DO NOT APPLY names that material, is listed under EXCLUDED with the limit.
Read only the matched recipe whose conditions fit the brief. Select that exact recipe with
`--recipe <name>` after checking its scope. Function results include the
import module, signature, bounded source range and consumers. Search runs in system
Python without Blender. An example does not imply a reusable implementation.

Every design brief records one reuse decision:

- **reuse** names the existing function or component collection.
- **extend** names it and the missing parameter or connection contract. Extending a helper that
  another build uses needs the user's approval, because the change reaches that build too.
  Without approval, copy the helper into this build's bundle.
- **new local implementation** states why no result fits.

[Asset library growth](asset-library-growth.md) owns the decision to promote a
local implementation or author a detachable object directly in the library.

## Save a rule

Search first and update the existing owning recipe when it covers the decision.
Otherwise add one file under `skills/model/recipes/`, following
[RECIPE-FORMAT.md](../../model/recipes/RECIPE-FORMAT.md). Keep the rule near
300 words. Record its trigger, exclusions, preferred construction, failure modes,
verification and one accepted example. Put searchable phrases in `intents`.
Keep measurements and iteration history in linked asset evidence.

Use `candidate` for an unapproved method and `canonical` when the user adopts it
as a standard. Keep `impl: none` until a reusable implementation actually exists.
Wire the implementation into that recipe when it is extracted. Add no parallel
hand-maintained index. Verify with `forge find --recipes check` and
`forge find "<likely user phrase>" --limit 2`.

## Package an authored component

Use a Python helper for parameter-driven construction. Use a named Blender
collection when editable authored geometry is the authority. Store a detached
component at `<content>/<project>/_shared/components/<id>/source.blend` with `component.md`, a small
preview and a verification receipt. Register its actual source in the relevant
recipe's `impl` field. Do not label a full building scene as a reusable part.

The component contract records:

- The collection name, source digest, provenance and supported Blender version.
- Units, dimensions, local axes, origin, permitted scale changes and parameters.
- Named mount and pipe connection points with positions, orientations, sizes and
  clearance envelopes. Record pivots, actions and frame ranges for moving parts.
- Material dependencies and editable variants. Pack or explicitly resolve images.

Remove host coordinates, unrelated geometry, cameras, lights and dependencies.
Append the collection into a fresh scene and verify placement, ports, scale,
materials, animation and topology before setting `impl`. Keep the donor asset
unchanged. The [authored-source workflow](blend-workflow.md) owns source handling.

## Choose a representation

Do not optimise for the fewest Blender objects in isolation. Choose the
representation that carries the visual and animation contract:

- one aggregate bmesh for one surface or varied masonry run;
- linked data, Array or instances for truly identical manufactured repeats;
- one procedural material for sub-silhouette variation;
- separate objects/materials only where transforms, visibility or independent
  animation require them;
- geometry for a silhouette feature, nodes for surface information below the
  shipped-pixel floor.

## Audit before rendering

The system-Python pass catches source-level traps:

```powershell
forge diag audit <build>
forge diag audit --all --duplicate-helpers
```

It reports forbidden `bpy.ops`, geometry created per frame, material factories
inside loops, large literal geometry loops, repeated literal calls and exact
helper bodies copied across builds. Warnings ask for review; errors identify a
house-rule violation.

The Blender pass measures the built scene:

```powershell
forge render <build> --stage efficiency
```

It reports mesh objects, unique mesh datablocks, evaluated triangles, materials
and modifiers. It warns above the reference budgets and finds independently
stored identical meshes plus equivalent material node trees. Override budgets
with `--object-budget`, `--triangle-budget` and `--material-budget` when a brief
justifies a different envelope. A budget warning is a representation review,
not permission to delete a silhouette feature merely to make a number green.
It is an optional diagnostic, not a gate -- run it by hand when a build's
reuse decisions need checking. `forge run` runs the source audit with the
production model checks before rendering; it does not run this built-scene
stage.

## Export the inventory

```powershell
forge find --assets --export-json out/forge-assets.json
forge find --assets --export-md out/forge-assets.md
```

JSON includes a Windows-safe `preview_key` for naming a preview image. Markdown is a
disposable human inventory. Both are generated under ignored `out/`; never
commit them as a competing hand-maintained catalog.

## Preserve a finding

Write a measured finding as a rule in the reference that owns its topic, naming the failure it
prevents and the measurement; the commit message carries the evidence. Archived incident
evidence is under `docs/history/` and receives no new entries. Grep it for why a rule exists
rather than reading a whole file.

An owner correction on how an element is built goes, when it is given, where the mandatory lookup
returns it: into the recipe `forge find` returns for that element, under DO NOT APPLY or AVOID BY
DEFAULT with the owner's words, or into a measured check. A project's standard goes into the
project's `STYLE.md`. A correction kept only in a reference, a brief or a lookback is not found
when the next build plans the same element.

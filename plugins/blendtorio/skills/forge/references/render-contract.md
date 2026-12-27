# Render contract

Read when: declaring or changing a build's source, views, frames or scene standard, or its
`review.json` review declaration. Projection maths is `render-projection.md`; sheets, Lua and
memory are `render-output.md`.

## Source authority

A build declares one source:

- `BlendSource(path, expected_sha256, mode, preservation, scene, collections)` for every new or
  revised model, with `mode` `open-scene` or `append-collection`;
- `VariantSource(variants)` mapping variant names to sources;
- `ProceduralSource(builder)` for existing legacy builds only.

`preservation` is `preserve` (default for approved files), `extend` or `replace` (needs the old
digest and explicit authorization). An adapter may add approved render extensions after loading
but never generates the model's geometry. Every receipt records the source graph, digests,
variant, view mapping and pass presence. `source_frame_range=(start, end)` samples an authored
loop evenly into each pass's declared frame count.

## Views and frames

A `ViewSet` holds ordered `View` records: name, output yaw, optional source variant and source
yaw, Factorio key and absent passes. `views.FixedView`, `CardinalViews`, `RotatedViews(count)`,
`CustomViews` and `AxisCardinalViews` build them. Footprints are `(width, depth)`; a quarter-turn
view swaps them. An `EntitySpec` emits Lua for one view or the full cardinal set; other mappings
need `RotatedSpec` or their own emitter. More than one body direction needs
`direction_authorization` naming the approved brief section or decision.

`contract.geometry(spec, pass)` derives each pass's frame, `ortho_scale` and `shift` from the
footprint, height and margins (left and right 0.5, top 1.0, bottom 0.25 tiles by default;
`shadow_margins` and `smoke_margins` replace them). The frame centre sits on a whole pixel, so
every tile edge falls on a pixel edge. The base, mechanism, glow, tint and smoke passes share the
mesh envelope and stack pixel for pixel; the shadow has its own frame swept along the sun.

A `StructureSpec` cell is `frame_tiles` centred on the origin, `shift` (0, 0). A `RotatedSpec`
frame holds the hull's envelope over every yaw; rolling stock sets `couples=True` and stretches
each yaw by `length_stretch(yaw)`. `time_frames` above 1 renders a looping `source_action` or
`source_frame_range` per yaw, and the renderer refuses a loop whose closing pose is more than one
pixel off. Animated rotated sheets ship as `stripes`. `python scripts/pack_rotated.py <build>
--plan` prints frames, pages and memory before rendering.

## Scene standard

Every pass renders from the standard scene. `forge/scene.py` holds the values, `forge/bl/rig.py`
builds them, and `forge/bl/standard.py` checks the evaluated scene. `forge scene check <build>
[--source <candidate.blend>] [--defaults <file.json>]` exits 1 on any problem; `--contract-only`
fails only contract problems, as the production gate does.

| Tier | Contents |
|---|---|
| Invariant | `FORGE_Camera` orthographic, horizontal sensor fit, no lens shift, tilted `tilt_deg` about X, `ortho_scale` the frame width in tiles; the contract's resolution; 8-bit RGBA PNG on transparent film; passes `base`, `shadow`, `mechanism`, `glow`, `tint`, `smoke`; no `FORGE_` holdout and no casting holdout; the colour standard below |
| Default | `FORGE_Sun` strength 8.6, direction and 1-degree disc from `forge/sun.py`; `FORGE_Fill` non-casting AREA, strength 78; a ground-horizon-sky world gradient; `FORGE_Ground` shadow catcher. A project may set `sun_strength`, `fill_strength`, `ambient_strength`, the colours and `grade` (`forge.scene.PROJECT_KEYS`) |
| Pinned override | a digest-pinned open-scene source's (`BlendSource`, or a `VariantSource` of scenes of one `.blend`) `source_lighting="preserve"` (keeps saved lights and world; still needs `FORGE_Sun` on `forge.sun`'s direction and a non-casting `FORGE_Fill`) or `source_compositor_passes` (saved compositor on the named passes; `("base",)` keeps it off the others) |

### Colour standard

The resting scene and building base without `khronos_ao` use `Standard`, `Medium High Contrast`
and exposure 0.30. Keep any project body grade. Pass-specific settings belong to the compositor
standard. Keep sun, fill and world constant across views.

## Render controls

- `FORGE_CYCLES_DEVICE`: leave unset for default GPU rendering (including multi-frame connection
  kits and review composites). `CPU` is for tests, CPU-only hosts and small diagnostics, and
  multi-frame `run.py` stages ignore it. `GPU` requires a GPU backend. `EITHER` may fall back to
  the CPU for a few throwaway stills, and multi-frame `run.py` stages reject it.
  `FORGE_RENDER_THREADS` sets a fixed thread count.
- A background job never renders on the CPU while the GPU is free. Forge moves it before its next
  frame, including a script that sets `scene.cycles.device` itself or never selects a GPU. While
  the GPU is taken a short job may use the CPU. One of over 12 frames, by
  `forge_gpu_queue.job()`, or with 60 seconds of CPU rendering done waits for the GPU.
  `FORGE_CYCLES_CPU_FRAMES=0` keeps a test that needs the CPU there. Never set it to skip a GPU
  wait.
- Background GPU renders join a per-user queue (`forge/bl/gpu_queue.py`): one job at a time,
  `FORGE_GPU_TURN_SECONDS` (default 600) before yielding to a waiter, `FORGE_GPU_SLOTS` (default
  1), `FORGE_GPU_QUEUE=0` to disable. GUI sessions never queue. Wrap a background bake in
  `gpu_queue.hold()`.
- `render-setup.json` records each pass's sun, device, lights, world, colour management and
  compositor; the packer checks the sun stamp.

## Review declaration

The bundle's `review.json`:

- `asset_class` (required): the tone band in the project's `style.json`, such as `building`,
  `flora`, `vessel`, `item`. `forge new` writes it.
- `brief`, optional `design_references`, and two to five `vanilla_peers`: each a `label` plus an
  `entity` (with optional `direction`) or a `sprite` under the Factorio data folder with `frame`,
  `scale`, `tiles` and optional `crop`. A peer with no whole-entity capture draws as a labelled
  `(partial sprite)`. Give each a `role`.
- `design_reference_scale`: `{"<design reference image>": <pixels per tile>}` draws that
  reference at the candidate's scale on `references.png`; the form proof reference defaults to
  its `_scale`. A reference without one is fitted to the candidate's height.
  The capture tool needs the Factorio workspace's launcher and does not ship with the plugin, so
  an uncached peer draws as a partial sprite. Name a peer whose single sprite shows the whole
  entity where you can, and read each `(partial sprite)` label before judging.
- `family`: accepted build ids of similar structure; each needs an intact accepted review.
- `animation` on peer rows for an animated review: `{"shows", "images"}` or
  `{"shows", "no_equivalent"}`.
- Form checkpoint: `form_body_parts`, `form_proof_parts`, `form_proof_view`,
  `form_proof_reference` (an image in `design_references`), its `_region` crop and `_scale`.
- `plain_parts` and `local_materials` waivers:
  `{"<name or glob>": "<reason> [owner YYYY-MM-DD]"}`; a waiver without the owner tag waives
  nothing. Untagged materials (no `forge_look`) are advisory unless the style's
  `materials` table sets `library_required`.
- `part_focus`: `{"<slug>": {"materials": [...], "direction": "south"}}` to aim a close-up.
- `footprint_fill`: `{"reason": "<owner's words> [owner YYYY-MM-DD]", "max_tiles": <tiles>}`
  records the owner's acceptance of a ground building whose art starts more than the
  `footprint-fill` gate's limit below its north edge (a canal, a panel field, a pit). A reason
  without words, the owner tag or a real date excuses nothing, and a view past `max_tiles` still
  fails; the figure prints either way.
- `footprint_south`: the same shape, for a view whose lowest art stops further than the gate's limit
  from its south edge.
- `stretched_views`: `"<owner's words> [owner YYYY-MM-DD]"` records the owner's acceptance of a
  building view whose `source_plane_scale` is not (1, 1).
- `tree_shape`: `{"<build id>": {"reason": "<owner's words> [owner YYYY-MM-DD]", "min_depth":
  <share>, "min_trunk_tiles": <tiles>}}` records the owner's acceptance of a `flora` build that the
  `tree-shape` gate finds flat (an umbrella crown) or thin in the trunk (a sapling). Give each
  accepted build of the bundle its own entry, with one floor or both. A figure under its floor
  still fails, as does a reason without words, the owner tag or a real date. `min_trunk_tiles` 0
  accepts wood that stops below 1.1 tiles. The gate judges figures to two decimals. Its limits are
  the 10th percentile of vanilla's standing trees rounded down, so some vanilla trees fall below
  them.
- `supplied_geometry`: `{"file", "changed": {obj: reason}, "replaced": {obj: reason}}` locks an
  owner-supplied file's objects; review and `--preview` compare data, world matrix and modifiers
  and print the kept, changed and replaced table.
- `review_frames`, `review_variants` (`{"<name>": {"VARIABLE": "value"}}`).
- `construction_parts` (optional, defaults by collection; the `blendtorio:model` skill) and
  `construction_evidence`, with `pipe-covers.png` for a build with fluid ports.
- `review_helpers`: every file a callback imports that the target identity does not hash.
- Entity `connections` is required before form or full review. Verify the prototype. Use `[]` for no fluid or heat ports, else `{"connections", "rotatable", "hosts"}` with optional
  `heights`, `sockets`, `kit_vessels`, `ground`, `masonry`, `covers`, `cover_exceptions` (`model-connections.md`).
- `required_checks` with `review_checks(spec, frames)` and `review_evidence(spec, frames)`
  callbacks in the adapter.

Review supports one saved `.blend`: a `BlendSource`, or a `VariantSource` whose variants are scenes
of that file under one digest. Exemplars come from the project's `style.json` `exemplars`.
Advisories (missing exemplar, unused waiver, unplanned parts) never block.

The packet's `richness.json` holds `sharp_edge_share`, `primitive_objects`,
`axis_aligned_silhouette_share`, `detail_gradient`, `untextured_materials`, `plain_parts` and
`material_library`, each beside the vanilla peers. Its `parts/` folder holds a 512 px close-up
per plan row and plain part.

### Runtime layers

Declare `"runtime_composite": "none"` when Forge's passes cover the shipping art. Otherwise
declare `runtime_composite` with a bundle `script` and `inputs`, and add a `## Shipping
composites` table to the brief (`State`, `Runtime layers`, `Motion` of `still` or `loop`). Forge
runs the script with `--build <id> --source <snapshot.blend> --raw <packet>/raw --out <folder>`;
it writes `<state>/<view>.png` (and `.gif` for loops) at 32 px a tile. Inputs are bundle-relative
or start with `<shared>/`, `<factorio-data>/` or `<runtime>/` (the mod folder named under
`[runtime]` in the user config, or `FORGE_REVIEW_RUNTIME_ROOT`). Forge hashes them into the review
target.

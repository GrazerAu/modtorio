# Forge build contract

A build declares source, footprint, views, animation and outputs. It must not hide those decisions in
imperative geometry code.

## Source authority

Every new-style build declares one source:

- `BlendSource(path, expected_sha256, mode, preservation, scene, collections)`
- `ProceduralSource(builder)` for existing legacy builds only
- `VariantSource(variants)` mapping variant names to either source

`preservation` is `preserve`, `extend`, or `replace`. Existing approved `.blend` files
default to `preserve`. `replace` requires an expected digest and explicit authorization text.

## Views

A `ViewSet` contains ordered `View` records. Each view declares a stable name, output yaw, optional
source variant, optional source yaw, Factorio key, and absent passes. Constructors cover fixed,
cardinal, rotated-N, and custom sets. `source_yaw_deg` is only for a variant already authored in its
requested facing; output framing continues to use `yaw_deg`.

Footprints are `(width, depth)` and may be rectangular. Frame geometry is derived per view and pass;
rotating a rectangular footprint swaps the effective width and depth for quarter-turn views.

## Compatibility

Legacy builds with only `SPEC` and `build(spec)` remain procedural and use existing automatic yaw.
New or revised authored models use `BlendSource` and declare `source=` and `views=` on `EntitySpec`.
A build adapter may add explicitly approved render extensions after loading, but it must not
generate or reproduce the model's geometry.

Every render receipt records the source graph, source digests, selected variant, view mapping and
declared pass presence.

Use `source_frame_range=(start, end)` for an authored scene loop. Each pass's declared output frame
count samples that inclusive source range evenly, so a 96-frame Blender loop can ship as 24 frames
without rewriting its actions.

A digest-pinned open-scene `BlendSource` may keep its saved lighting
(`source_lighting="preserve"`) or compositor (`source_compositor_passes`).
[spec-scene.md](spec-scene.md#pinned-overrides) states what each keeps and the checks it must
still pass. [body-grade.md](body-grade.md) builds a body grade from the AO and normal passes.

`FORGE_CYCLES_DEVICE=CPU` skips GPU detection. `GPU` requires an available GPU backend; unset
retains automatic backend selection. `EITHER` selects the GPU backend and lets the GPU queue move
the process to the CPU when another job has the GPU and the machine has idle processor time and
free memory. Set it only for a run of one or a few stills that nothing ships or measures, such as
a close-up: a frame takes about five times as long on the CPU, longer if other work resumes, and
the two devices do not render the same pixels. The process chooses once, at its first render, and
logs a line when it chooses the CPU. One CPU job runs at a time, below normal priority.
`FORGE_RENDER_THREADS` sets a fixed render thread count from
1 to 1024; unset retains the scene's thread setting. These controls do not change samples or
dimensions.

Selecting a GPU backend in background Blender joins a GPU queue shared by every forge process of
the same Windows user (`forge/bl/gpu_queue.py`, whose docstring gives the mechanism). Jobs take
the GPU one at a time in arrival order, except that two processes arriving within a few
milliseconds may swap places. A job is one process's Cycles GPU renders and bakes, from the first
until it starts none for 20 s or exits, so a script that renders many frames keeps the GPU and
its synced scene for all of them without asking. A holder past `FORGE_GPU_TURN_SECONDS` (0 to
86400, default 600) gives the GPU up at its next frame end when another process waits, and queues
again behind it. A short render so waits up to one turn for each long job ahead of it, N turns
behind N of them. 0 gives the GPU up at every frame end another process waits for. A process
still running an engine copy that frees its ticket at every frame end gets about one frame a turn
beside a long job, so restart running Forge processes when the engine updates
(evidence: `docs/evidence/forge-gpu-jobs-2026-11-21/`). CPU renders and GUI
sessions never queue. The build log prints one line when a job starts waiting, naming the holder
PID, a reminder about every 60 s while it waits, and the seconds waited when it takes the GPU.
A process frees what `use_persistent_data` kept before it waits, and a holder frees it before
giving its turn up, so a waiting process keeps no scene in GPU memory.
Each process keeps its ticket file open while it holds or waits. The next waiter removes a ticket
that no process holds open, so a holder that exits, crashes or is killed cannot block the queue.
If the queue directory is unusable, the render logs a warning and runs without the queue.
`FORGE_GPU_QUEUE=0` disables the queue. `FORGE_GPU_SLOTS` (1 to 64, default 1) sets how many
jobs hold the GPU at once. Each holder keeps its scene in GPU memory between frames, so raise it
only when the card holds every holder's scene: three character sweeps at 3 slots on a 10 GB card
took about five times as long as at 1
(evidence: `docs/evidence/forge-rotated-persist-2026-11-17/`). `FORGE_GPU_QUEUE_DIR` replaces the default
`%LOCALAPPDATA%\forge\gpu-queue` for tests and isolated proofs. Blender 5.2 fires no bake handler
for a background bake, so wrap one in `gpu_queue.hold()` to count it in the job.

Render output includes `render-setup.json`, captured after the first successful frame
of each rendered view/pass. Each pass record holds the `sun` that lit it, which the packer checks
against `forge/sun.py` ([projection-sun.md](projection-sun.md#sun-stamp)). Review manifests include that receipt's actual Blender binary, version,
build, device, threads, lights, world, color management and compositor state in `render_setup.runtime`.

## Review declaration

The bundle's `review.json` names its `asset_class`, the tone band in the project's `style.json`
the build is measured against, such as `building`, `flora` or `vessel`; a bundle-relative `brief`;
optional `design_references`; and two to five `vanilla_peers`. A review stops without
`asset_class`, and `scripts/style.py packet` compiles the packet for that class. Each peer names `label` and either
`entity`, the vanilla entity's name with an optional `direction` (`north`, `east`, `south` or
`west`, default north), or `sprite`, one file relative to the configured Factorio `data` folder
(`factorio_data`) with `frame: [width, height]`, `scale` and `tiles: [width, depth]`; optional
`crop: [left, top, right, bottom]` selects its frame.

`context.png` and the richness rows compare the candidate with the whole entity as the game draws
it idle at noon, every layer and its shadow, at 32 px a tile on the candidate's baseline
(`forge/vanilla_peers.py`); `peers.png` draws the same capture at 64 px a tile.
`scripts/ingame/vanilla_capture.py` captures it in an isolated game with only the game's own mods,
once per game version and entity, into
`<cache_dir>/blender-forge/vanilla-peers/<version>/<entity>[.<direction>]/` with the game version,
mods and capture date; a cached peer never starts the game. A `sprite` row maps to the entity that
draws that file in the game's prototype dump; among several, to the one its `label` names, else the
one named like the sprite's folder. A file no entity draws maps to the nearest folder above it
named like an entity. The direction is the one the sprite is drawn for, else north.
The capture tool needs the Factorio workspace's launcher and does not ship with the plugin, so an
uncached peer draws as the partial sprite below. Name a peer whose single sprite shows the whole
entity where you can, and read each `(partial sprite)` label before judging a comparison.

A row no single entity answers, or one the game cannot be run for, draws its `sprite` at its
entity position, the frame centre minus its `shift`: the one the game's data states for the sheet
(`forge/vanilla_sprites.py`), or an optional `shift: [x, y]` in tiles where the data states none.
The board labels that panel `(partial sprite)`, and the packet's peer record and `richness.json`
`peers_partial` say why. A row with neither an entity nor its art blocks review.
Optional `family` lists the build ids of the project's accepted builds of similar structure.
`family.png` draws each one's accepted `game.png` and `detail.png` beside the candidate's, and
the manifest records each one's accepted review key and image hashes. A family build without an
intact accepted review stops review before the render.
Give each relevant vanilla peer a construction or form comparison role in its `role` field or
in the brief, and explain what the candidate shares with each accepted mod peer.

An animated full review needs animation evidence on the relevant `vanilla_peers` rows. Set
`animation` to `{"shows": "<the motion to compare>", "images": ["<path>"]}`. Supply matched
PNG poses, a labelled pose sheet or a GIF loop. Paths can name bundle evidence or an installed
game sprite sheet under `<factorio-data>/`. When no suitable vanilla animation exists, set
`animation` to `{"shows": "<what the closest named peer can show>", "no_equivalent": "<why its animation cannot match>"}`.
Forge copies and hashes the named images and lists them with their comparisons in the request.

`forge review <build> --source <candidate.blend> --form` captures the full assembly, a clay
view with footprint and origin, and the isolated body silhouette in every shipping view. It
includes the peer and family boards, a proof element close-up, and a game-size proof comparison.
Set `form_body_parts` to the main body's Blender object names and `form_proof_parts` to the proof
element's. Both lists need at least one part. Set `form_proof_view` to the shipping view that
best shows the proof element. Set `form_proof_reference` to an image in `design_references`,
`form_proof_reference_region` to its pixel crop `[left, top, right, bottom]`, and
`form_proof_reference_scale` to that image's pixels per tile. Forge isolates the declared proof
parts in the named view and places them beside the assembly and the target crop at 32 px per tile.
The manifest binds the view, part names, reference, crop, scale and image hashes. This packet
binds an independent form critique.

Candidates must pack file textures and contain no linked libraries.

A project may list `exemplars`, `[{"image": "<path relative to the content root>", "shows": "<what
it sets the bar for>"}]`, in `<content>/<project>/style.json`. Review copies them to the packet's
`exemplars/`, hashes them in the manifest and names them in `native-review-request.json`. A
project without the key or without `style.json` has none. A listed image that does not exist is
an advisory.

The packet holds `richness.json` with the rows `sharp_edge_share`, `primitive_objects`,
`axis_aligned_silhouette_share`, `detail_gradient` and `untextured_materials`. Each row gives its
numbers, a `note`, the same measure on the vanilla peers where the game's data is configured, and
the worst objects by name. A whole-entity peer is measured from its capture at 64 px a tile
without its shadow, as the candidate's base frame is. `forge review` prints the table, and
`forge diag richness <build> --source <candidate.blend>` measures it alone.

The same measurement records `plain_parts`: a row per render-visible object with its projected
area at game size, through the shipping camera at yaw 0, and why it reads plain. A part reads
plain when it is an untouched plane, box, cylinder, cone or sphere; when every material on it is
untextured; or when it is box-like, 90% of its surface facing along one perpendicular frame
within 5 degrees, with 90% of its hard edge length unbevelled. Each plain part of at least 16
game-size pixels is a finding naming the object, its reasons and its area. Rig objects, objects
hidden from render and boolean cutters are not measured. A measurement that cannot run is a
finding.

`review.json` `plain_parts` waives a plain part the owner accepts:
`{"<object name or fnmatch glob>": "<reason> [owner YYYY-MM-DD]"}`. A waiver without the owner
tag waives nothing and is itself a finding; one that matches no plain part is an advisory. Each
waived row records its waiver in `richness.json`, and the manifest's `richness.rows.plain_parts`
lists the plain and the waived objects.

A project's material library sets the custom property `forge_look` on every material it makes,
such as `my-project/mud_plaster@1`. `richness.json` `material_library` lists each material on the
measured objects that carries none, as `{"material", "count", "objects"}` with the objects that
use it, beside the looks the tagged materials name, and the review prints the list. An empty slot
is listed as `(no material)`. Forge's own parts are exempt and recorded under `exempt`: rig
objects (`FORGE_*`, the ground's shadow catcher among them), holdouts, shadow catchers,
glow-only objects (`forge_glow_only`) and smoke-only objects (`forge_smoke_only`), whose volume is
an effect, not a surface, engine materials (`FORGE_*`) and the vanilla heat pipe's surface
(`forge_surface_view`). Each listed material is
a finding when the build's style sets `"materials": {"library_required": true}` in its
`style.json`, and an advisory otherwise; a build no style claims requires nothing.
`review.json` `local_materials` waives a material the owner keeps in the bundle, in the same form
as `plain_parts`: `{"<material name or fnmatch glob>": "<reason> [owner YYYY-MM-DD]"}`. A waiver
without the owner tag waives nothing and is itself a finding; one that matches no untagged
material is an advisory. The manifest's `richness.rows.material_library` records the requirement,
the style, each unwaived material's object count and each waiver applied.

The brief's `## Technique plan` must hold a table with a `Finish` column; a brief without either
is a finding. Its `Element` cells name parts: a row names every object whose name starts with it,
ignoring case. Parts of at least 16 game-size pixels that no row names are an advisory.

The packet's `parts/` folder holds a 512 px close-up for each plan row that names such a part and
for each plain part, grouped by name without trailing numbers, as `parts/<slug>.png`. Each looks
along the shipping camera, framed on the group's bounds with margin, under the standard rig. The
manifest's `parts` records each close-up's objects and why it was taken, `outputs` records its
hash and freshness, and `native-review-request.json` passes it to the reviewer. A close-up that
is not written is a finding.

`review.json` `part_focus` aims a close-up its object bounds frame badly, such as a blade whose
haft runs behind the head: `{"<slug>": {"materials": [names], "direction": "south"}}`, either key
optional. `materials` frames only the group's faces in those materials, and an object with none is
the close-up's error. `direction` turns the model to that facing first, as its view renders it;
the default is north. The manifest's `parts` row records the focus, and a slug with no close-up is
an advisory.

The manifest's `advisories` lists the advisory findings: a missing exemplar image, an unused
`plain_parts` or `local_materials` waiver and the parts no technique plan row names. An advisory
never blocks a packet, `--accept-owner` or promotion.

`supplied_geometry` locks the objects of a `.blend` the owner supplied. Copy the owner's file
unedited into the bundle and set
`{"file": "<bundle-relative path>", "changed": {"<object>": "<reason>"}, "replaced": {"<object>": "<reason>"}}`.
Both maps are optional, and each reason is a non-empty string. Every object in the file is kept
unless a map lists it. `forge review` and `forge review --preview` compare each supplied object
with the candidate object of the same name: its mesh or curve data in local space, its world
matrix at the scene's first frame and its modifiers with their settings. Data must match to six
decimals, and matrix and modifier numbers within 1e-5. A kept object that is missing or differs
is a finding that names it and what changed. A rename or a join leaves the supplied name missing,
so list it. A listed name the file does not hold is a finding, and a file outside the bundle
stops review. Both commands print the kept, changed and replaced
table on stderr and return it under `supplied_geometry`, with the Markdown in `table`; the
manifest records it. Preview returns the findings in `findings` and exits 1 when there are any.
The file's bytes are part of the review target, so replacing it invalidates prepared packets.

Optional `review_frames` adds output frame indices to the default five samples.
Optional `review_variants` names the build's other variants, each with the environment its build
reads to render it: `{"<name>": {"VARIABLE": "value"}}`. Review renders each one's review frames
into `variants/<name>/raw` without the checks and evidence, which the main render already ran, and
`working.png` adds them at game size under the variant's name. A variant that fails to render is a
finding.
`construction_parts` and `construction_evidence` follow the
[manufactured-part contract](blend-workflow.md#manufactured-parts). Review automatically
requires `construction_topology`; the asset callback cannot replace that result.
Declare in `review_helpers` every file a callback imports that
`review_gate.target_identity` does not already hash, under `forge/` as well as asset-local,
so their bytes are bound to the accepted target.
`connections` declares the building's fluid and heat connections, and review refuses a
review.json without it. Set it to `[]` for a build with none. Otherwise set it to
`{"connections": [...], "rotatable": <bool>, "hosts": {"<place key>": "<vessel object>"}}`, with
optional `heights` and `sockets`. List the connections as the prototype gives them on the north-facing entity
(`kind`, `position`, `direction`, and `box` for fluid), and map each fluid place key to the
vessel its fitting leaves. `sockets` maps a fluid place key to the hidden objects, a line from its
host to the fitting, that the consumer draws only in the facings that use the place. `connections.declare` reads the declaration
([connections.md](connections.md#declaring)), and each problem it lists is a review finding. A
declaration with any place makes G4 applicable. In the view that draws the north-facing entity,
the review render casts rays down each fluid place's tube from its flange face to its host,
inward across the plan strip of its edge tile centred on the declared position, and down onto its
target tile. A body solid met before the host there, or over the target tile, is a `connections`
finding that names the place and the objects (`connections.body_check`); a solid whose plan
bounds enclose the host's, such as a rope band, counts as the host. A place's rays end at its
fluid socket as at its host, and the socket's own failures are in
[connections.md](connections.md#declaring). Heat places are exempt. Review renders no images while this check
fails. The manifest records each place's measurements under `checks`. The retired
`connections_required` flag is refused. `required_checks` lists measured
construction or motion check IDs. The adapter supplies `review_checks(spec, frames)`
inside the evaluated saved scene, returning `{id: {"status": "PASS", "measurements": ...}}`.
The callback owns actual asset-specific measurement and source-frame mapping.
Every required ID must have conclusive PASS measurements in each declared view.
Use `review_evidence(spec, frames)` for close-up and wireframe capture. With this split, source,
specification and topology failures stop before either callback, and failed required measurements
stop before evidence or pass rendering. Evidence runs once per declared view after every view's
measurements pass. Existing combined `review_checks` callbacks remain supported but may render
their own close-ups before returning a failed measurement. Split them when changing their capture
behavior. No measurement callback is needed when no asset-specific checks are required.

Review supports one `BlendSource`. Variant review and package/dynamic-pin promotion are blocked.

### Runtime layers

Declare `"runtime_composite": "none"` when the Forge passes cover the shipping art. For layers
outside those passes, declare `runtime_composite` with `script` and `inputs`. The script must
be in the owning bundle. The brief supplies the shipping states in a `## Shipping composites`
table with `State`, `Runtime layers` and `Motion` columns. Name every state, including idle and
working when they differ. Separate its layer names with commas, or use `none` for a state without
extra layers. Use `still` or `loop` for motion.

Forge runs the script with system Python and `--build <id> --source <snapshot.blend>
--raw <packet>/raw --out <empty folder>`. Compose each brief state for every shipping view at
32 px a tile from the fresh candidate or its raw frames. Write `<state>/<view>.png` and a
`<state>/<view>.gif` for each `loop` row. Use `fixed` when the build has one unnamed view.
The request includes these files beside the base renders and close-ups. A missing declaration,
uncomposed state or stale output stops packet preparation.

List every file the compositor reads outside the fresh candidate and its render outputs in
`inputs` or, for code dependencies, in `review_helpers`. Input paths are relative to the
bundle, or start with `<shared>/` for the project's shared content, `<factorio-data>/` for
game assets, or `<runtime>/` for files in the project's shipping mod folder. Name that folder
under `[runtime]` in the Forge user config, keyed by the content project folder, such as
`my-mod = "%APPDATA%/Factorio/mods/my-mod"`; `FORGE_REVIEW_RUNTIME_ROOT` overrides it for every
project. Forge hashes these files into the review target and passes the resolved input map in
`FORGE_REVIEW_INPUTS`.

# Blender Forge

Forge turns a Blender source or a procedural build declaration into Factorio sprite sheets, Lua
graphics definitions and a build receipt. It applies one scene, material and construction standard
to every build and checks each export before review and handoff. It ships as the `blendtorio`
plugin for Claude Code and Codex Desktop with asset skills `blendtorio:model`, `blendtorio:render`
and `blendtorio:verify`, plus the Codex Desktop update shortcut `blendtorio:update`.

You give the AI a brief, a footprint and references. The AI creates the build declaration and
review data, works in Blender, checks the saved result and exports it. You make the artistic
decisions and accept the result.

## Versions

| Component | Supported |
|---|---|
| Forge engine | 0.6.x (`forge/__init__.py`; an installed plugin also records it in `engine.json`, and `forge setup` prints it first) |
| Operating system | Windows 10 or 11 |
| Blender | 5.2 LTS |
| Python | 3.12 or later, with `numpy` and `Pillow` |
| Claude Code | a release with plugin marketplaces; tested with 2.1.301 |
| Codex Desktop | Windows build with `plugin marketplace upgrade`; tested with bundled 0.163.0-alpha.10.2 |
| Live authoring | Blender Lab MCP server and extension 1.0.3, started through `uvx` from uv |

A content root states the engine versions it supports (see [Updates and
compatibility](#updates-and-compatibility)).

## Prerequisites

1. Install Blender 5.2 LTS into its standard folder, `%ProgramFiles%\Blender Foundation\Blender
   5.2`. Setup finds it there. Otherwise run `forge --blender <path to blender.exe> setup`.
2. Install Python 3.12 or later, put it on `PATH`, then run `python -m pip install numpy Pillow`.
3. For live authoring, where the AI edits a running Blender, install
   [uv](https://docs.astral.sh/uv/) so `uvx` is on `PATH`. In Blender 5.2, install the Blender
   Lab `mcp` extension 1.0.3 from its `projects.blender.org/lab/blender_mcp` release and enable
   it. Then turn on Allow Online Access under Preferences, System, Network. The extension does
   not open its local socket without it. The PyPI package `blender-mcp` is a different add-on
   that Forge refuses.
4. Optional: a Factorio installation. Review boards place your building beside vanilla
   buildings at game size, and they read those sprites from Factorio's `data` folder.

## Installation

Install the plugin through your host's marketplace, as below. Do not work inside a clone or a
downloaded copy of the marketplace repository: its `AGENTS.md` is for the plugin's maintainers,
and the skills expect to run from an installed plugin. Keep your builds in your own content root
([Set up](#set-up-forge-setup)).

### Codex Desktop

Install once for your Windows account. In Codex, ask:

```text
Register https://github.com/GrazerAu/modtorio.git as the modtorio Git marketplace,
tracking main, with sparse paths .claude-plugin and plugins/blendtorio. Install
and enable blendtorio@modtorio globally. Use the executable bundled with Codex
Desktop and verify the installed version.
```

Codex performs the setup through its tools. You do not need to open a terminal or repeat it
in each repository. A repository that explicitly disables the plugin still takes precedence.
Git must be available to Codex, with credentials that can access this private repository without
an interactive prompt. Codex checks the Git marketplace and refreshes installed plugin files at
app-server startup. Fully quit and reopen Codex to trigger that check. Starting a new chat in an
already running app does not itself trigger a GitHub check. No scheduled task is needed.

To update immediately from the desktop app, select `blendtorio:update` in the skill picker or
type its explicit invocation:

```text
$blendtorio:update
```

The skill runs the bundled executable with `plugin marketplace upgrade modtorio --json` and checks
the returned errors and installed version. Users with the Codex CLI can instead run:

```text
codex plugin marketplace upgrade modtorio
```

Start a fresh chat to use newly downloaded skill instructions. An existing chat retains the
instructions it has already loaded; updates do not rewrite that conversation or restart the app.
Build sources, renders and configuration remain outside the plugin cache.

### Claude Code

In Claude Code, add the marketplace and install the plugin:

```text
/plugin marketplace add GrazerAu/modtorio
/plugin install blendtorio@modtorio
```

The marketplace is a private GitHub repository, so your GitHub account needs access to it.
Start a new Claude Code session after installing. To update, run
`claude plugin marketplace update modtorio`, then `claude plugin update blendtorio@modtorio`, and
start a new session. The plugin registers the `blender` MCP server
for live authoring; nothing in the installed folder needs editing.

In this guide `forge <verb>` means `python "<plugin root>/scripts/forge.py" <verb>`, where the
plugin root is the installed `blendtorio` folder that holds `engine.json`. The skills run it for
you, and run `forge setup --check` before their first command in a session. `forge --help` lists the verbs and `forge <verb> --help` their options.

A `docs/...`, `tests/...` or `store:` path, or the control workspace, named in a skill, recipe or
code comment is a maintainer's record or test, which does not ship with the plugin. The figure
or rule stated beside it is the result you use.

## Set up: `forge setup`

```powershell
forge setup
```

Setup prints the engine version, finds Blender and checks the Python packages. It writes your user configuration to
`%APPDATA%\Forge\config.toml`. The defaults are:

| Root | Default | Holds |
|---|---|---|
| `store` | `%LOCALAPPDATA%\Forge\store` | work files and iteration renders; a candidate lives in its bundle's `candidate/` folder |
| `output` | `%USERPROFILE%\Forge\output` | render passes, sheets, Lua, receipts and review packets |
| `content` | none | your builds: `<content>/<project>/<build>/` |
| `factorio_data` | Factorio's `data` folder, when setup finds one | the game whose whole vanilla entities, and sprites, review boards compare with |
| `mcp_config` | the plugin's own `.mcp.json` | another MCP registration for live authoring |

A bundle whose review composes layers from its shipped mod (`<runtime>/` review inputs, see the
[build contract](skills/forge/references/render-contract.md#runtime-layers)) needs that mod's
folder, keyed by its content project folder:

```toml
[runtime]
my-mod = "%APPDATA%/Factorio/mods/my-mod"
```

`FORGE_REVIEW_RUNTIME_ROOT` names one folder for every project instead.

Put a root flag before the verb to choose another location, for example
`forge --content %USERPROFILE%\Art\forge-content setup`. A flag beats the environment variable
(`FORGE_CONTENT`, `FORGE_OUTPUT`, `FORGE_STORE`, `FORGE_BLENDER`, `FORGE_FACTORIO_DATA`,
`FORGE_MCP_CONFIG`), which beats the user configuration. Setup refuses a root inside the plugin
folder, because an update replaces that folder. `forge setup --check` reports without writing.

A content root is a folder holding `forge-content.toml`, which states the engine range it
supports:

```toml
engine = ">=0.6.0, <0.7.0"
```

Setup reports two kinds of readiness:

- Export: Blender, the Python packages and the roots. Each missing item is named with the step
  that fixes it, and setup exits 1.
- Live authoring: the registered provider, `uvx`, the Blender extension, a responding GUI
  Blender and, with `--source <file.blend>`, the file it has open. `forge setup --live` exits 1
  when any of these is missing.

Export can be ready while live authoring is not. Then every export command works, but the AI
cannot edit in a running Blender, and setup says so.

Each agent session reaches its own Blender. The plugin's `blender` server leases its session a
port from 9877 to 9976 when it starts, Forge's live commands in that session use the same port,
and `forge scene gui` starts the session's Blender listening on it, so two sessions never edit
each other's scene. The server's `session_port` tool reports the port. Outside an agent session,
and off Windows, the endpoint is `localhost:9876`, the extension's default. Setting
`FORGE_MCP_PORT` (and `FORGE_MCP_HOST`) before starting Claude Code pins one endpoint instead, and
a Blender you start yourself then needs the same port in the extension's preferences. Forge's live
commands ask for `FORGE_MCP_PORT`, which the session's `session_port` tool reports, when they
cannot tell which session's Blender is theirs. That happens when one Codex process, which runs
every thread, runs several servers, or when Forge cannot find a command's session process.

## Check output size before retiring old renders

Run `forge storage` for totals or `forge storage --csv` for individual rows. Both are read-only.
Sizes count logical bytes under the configured output directory. Work, live scenes and workspace
scratch are separate. A partial scan reports skipped paths and exits with status 1.

Each review or preview row covers one folder and all its numbered attempts. Keep them together.
The report flags possible references in output metadata and separates older rows after 30 days.
Age alone cannot prove a folder is unused. Before retiring a group, check active sessions, handoffs,
accepted evidence and any explicit packet or render reuse paths outside the output folder.
Preserve anything uncertain and rerun the inventory after changes.

For a retirement dry run, use `forge storage --retirement-plan <handoff-folder> --csv`.
Repeat `--retirement-plan` for additional handoff folders and `--records <folder>` for
other documents. Handoffs protect named assets and builds. Both kinds of folders and the
configured content root protect explicit identifiers in text records.

A `check` row is a candidate for inspection. For a review, Forge checks the accepted manifest
against review state, verifies the saved master and compares the packet's last change with
the accepted manifest's modification time. File times can change on checkout. Confirm the
order and check any active work outside the scanned folders. Keep failed reviews and partial
runs separate. A partial scan puts every candidate on hold until the missing paths can be checked.
No storage command deletes files.

### Keep a version you can restore

When a new acceptance replaces an old one, Forge keeps the old `source.blend` and
matching WebP, GIF or PNG under `<store>/rollback/<build>/<source digest>/`. It checks the
recorded hashes before replacing the old acceptance, and never draws the old model again.
A new copy says `"dependencies": "unverified"` until `--save-rollback` checks it. Without a
dependency record the copy may lack files the model reads. With one, it holds those files as
they were when it was saved, which may differ from the approved ones. A first promotion also saves a
previous master without an acceptance under a digest ending in `-legacy`. Any picture
beside that master is unverified. Promotion keeps older candidate saves and backups.

If an older build has already lost its preview or master to a sibling, try restoring
the exact pair from its review packet first. If that is impossible, run
`forge storage --archive-unbound <build>` for the affected build. This explicitly allows
replacement after copying the surviving acceptance and current files to an
`unbound-*` folder. Check `unbound.json` for the mismatch and absent files. Retry while
the files are unchanged. This exception cannot qualify a packet for retirement.

For a trusted review packet you want to retire, run
`forge storage --save-rollback <attempt-folder>`. This writes a compact copy if needed
and reopens it in headless Blender. The command leaves the packet untouched. A successful
check writes `reopen.json`. External paths, missing dependencies and broken pairs keep a
review out of the retirement list. Run the retirement dry run again after verification.
Keep the original assets and packet whenever Blender needs external files.

To recover a version, find its preview, check `rollback.json` and copy the saved source
to a fresh candidate. For a version with external dependencies preserve the original
relative layout and recover the dependencies first. Open it in Blender, check the model
against the archived visual and use the normal review and promotion process. Do not
overwrite the master directly. Reopening a scene does not guarantee an identical render
with another engine or changed scripts.

### Review animations

Blender review loops and clay previews use lossless animated WebP. The original RGB
frames go directly to the encoder. Older GIFs stay readable. Use
`FACTORIO_CAPTURE_FORMAT=gif` for a GIF-only viewer or to retry an encoding error.
Pillow without WebP support uses GIF automatically. Keep the original file beside its
source when restoring history. Converting a GIF cannot recover the original colours.

### Checking a build in Factorio

Before approval, `forge capture <build> --mode blender` saves a small preview of the review packet's loop or
picture. Inspect the packet's full-size loop as well.
The automated game capture tools need the Factorio workspace. To check the installed art,
load the mod in Factorio and inspect each facing at game zoom by day and by night.

## The first build

### Start: what the AI creates

```powershell
forge new clay-kiln --project pottery --mod pottery --tiles 2x2 --height 1.5
```

`forge new` needs a configured content root, and creates a bundle at
`<content>/pottery/clay-kiln/`:

| File | What it is |
|---|---|
| `clay-kiln.blend` | the master: an empty scene in the standard rig (camera, sun, world and passes) |
| `builds/clay-kiln.py` | the declaration: footprint, height, views and the master pinned by its sha256 |
| `brief.md` | the design brief, for you to fill in |
| `review.json` | the review set-up: vanilla peers, construction parts and evidence names |
| `../style.json` | the project's style profile, written when the project has none: a building tone band at vanilla's, for you to tune. An existing profile gets the build under `extra_builds` unless its prefix claims it |
| `references/` | your reference images |

The declaration is the minimum the engine needs:

```python
SPEC = EntitySpec(
    id='clay-kiln',
    mod='__pottery__',
    tiles=(2, 2),
    model_height=1.5,
    source=BlendSource(path='clay-kiln.blend', expected_sha256='...', mode='open-scene',
                       preservation='preserve', scene=None, collections=()),
    views=FixedView(),
)
```

To declare a master you already have, place it inside a bundle folder and run
`forge new <id> --source <file.blend> --mod <mod> --tiles WxD --height H`. `mod` names the mod
whose `graphics/entity/` ships the sheets; the Lua and the handoff need it.

### Author and revise

The AI keeps a candidate open in Blender and uses object summaries and viewport screenshots
to check edits with you. The master stays unchanged. Ask for a render when you need to judge
the design at game size. Forge also checks the form and validates the finished asset before
final approval. For the modelling steps use [live iteration](skills/model/SKILL.md#3-edit-the-candidate).

| Command | Does |
|---|---|
| `forge find <words>` | finds existing builds, parts and recipes to start from |
| `forge scene standard <id> [--source <candidate>]` | writes a disposable copy with the standard rig applied, to look through the shipped camera |
| `forge scene health --source <file>` | confirms that the responding Blender has that file open |
| `forge scene reload <id>` | rebuilds procedural geometry in a scratch scene or checks the open file for an authored source |
| `forge scene lease`, `forge scene release <port>` | takes and frees another port for a subagent's own Blender ([live session](skills/forge/references/model-mcp.md)) |
| `forge inspect <file.blend>` | lists objects, materials, images and external dependencies |
| `forge validate <id>` | loads the declared source headless and checks its pins and dependencies |
| `forge review <id> --source <candidate.blend> --preview` | renders a candidate still at a visual checkpoint |
| `forge render <id> --stage preview` | renders the pinned building's first view |

To ask for a revision, describe what should change. The AI keeps the accepted parts as they are.

### Review and accept

```powershell
forge review clay-kiln --source <content>/pottery/clay-kiln/candidate-1.blend
```

Review renders the candidate at game size beside the vanilla peers in `review.json`. It also
renders a close-up and a wireframe, and measures construction and grime. It refuses a candidate
that drops an object of the accepted model unless `review.json` `removed_objects` names it. When
the owner supplied a `.blend`, `review.json` `supplied_geometry` names that file, and review and
`--preview` refuse a candidate that moves, resizes, edits or drops any of its objects unless the
block lists the object as changed or replaced with a reason. Both print the kept, changed and
replaced table for the handoff. The
packet lands in `<output>/clay-kiln/review/<key>/` and review stops at `NEEDS_NATIVE_REVIEW`.

After the independent critique, the AI runs `forge capture clay-kiln`, which makes a small preview
from the packet's Blender pictures without starting the game. You review the board, the preview,
`game.png`, `context.png` and, for an animated build, `loop.webp` (GIF fallback) in
the packet. When you accept the finished candidate, the AI records your acceptance.

```powershell
forge review clay-kiln --accept-owner
```

This accepts the latest packet, or the one `--packet <dir>` names. It refuses when the candidate
was saved again or the review inputs changed after the packet was made; review again then. An
independent native review is optional and runs only in Codex
([review-gate.md](skills/forge/references/review-gate.md)).

The modeller owns mechanical checks and resolves their failures before visual review. The
independent reviewer judges Factorio art direction, proportions, features, material readability,
wear and lighting from the current images and references. Technical pass summaries are kept
outside that review. Acceptance preserves both the measured checks and the separate visual
decision. A passing export alone does not establish visual acceptance.

After acceptance, `forge promote clay-kiln` copies the accepted candidate over the master and
updates the pin. It also says whether the first `forge run` can use the frames the review drew.
`forge status clay-kiln` shows the pins, the accepted review and who accepted it,
where the bundle is, and whether the receipt still matches the source and its outputs.

### First export: `forge run`

```powershell
forge run clay-kiln
```

`forge run` plans the build first. Then it runs the production model checks, renders the passes,
packs the sheets within the sprite memory budget, writes the Lua and placement preview, writes
the receipt and runs the production render checks. It stops at the first failure and names it.
A rerun always repeats the checks. It reuses the render, pack and placement when their inputs
have not changed; `--force` makes it redo them. The first run after a promotion uses the frames
the accepted review drew. It draws them again, and says why, when the model, a setting, Forge,
Blender or the machine has changed since, or when the build lets moving parts shade its body
(`carried_shadow`). A building with more than one facing needs
`--directions`.

Output for a build lands in `<output>/<build>/`:

| File | What it is |
|---|---|
| `*.png` sheets, such as `animation.png` and `shadow.png` | the packed sprite sheets |
| `wiring.lua`, or `structure.lua` for a structure | the graphics definitions |
| `build-receipt.json` | the hashes of the source, the inputs and every output, and the engine that made them |
| `base/`, `shadow/` | the raw render passes |
| `placement.png`, `preview.png` | the build placed on game tiles, and a quick look |

### When a check fails

`forge run` prints each check's verdict with the path of its log, then a total. Then:

1. Read the log line it names. A check's verdict says what it measured and against which limit.
2. Rerun only the checks: `forge verify clay-kiln --profile production`. `forge verify --list`
   names each check with its set and profile, and `forge verify --show <check>` explains one.
3. Measure without a verdict: `forge diag --list` names the measurement tools, which cannot fail,
   and `forge diag <tool> <args>` runs one.
4. Fix the source or the declaration, never the check, and run `forge run` again.

`forge run` refuses before starting Blender when the plan already shows a problem. This covers an
over-budget sheet, a body with several facings without `--directions`, and fewer than 64
samples for a build with a smoke pass. A content root outside the engine's range is refused before any build loads, with
`incompatible-engine:` (see below).

### Hand off

Forge never writes into a mod. The mod's owner copies the files listed in
`build-receipt.json` into the mod under that mod's own policy. The route is
[render-output.md](skills/forge/references/render-output.md).

## An item icon

A modelled item gets its inventory icon and its belt and ground pictures from the `item` render
class. Every item renders through one camera and one light, so icons from different builds
match: orthographic at 45 degrees from vertical, lit by the buildings' sun from the west. The
build chooses only the model, a yaw and an optional collection per pose.

```powershell
forge new clay-jar --class item --project pottery --mod pottery
```

This creates `<content>/pottery/clay-jar/` with an empty item master `clay-jar.blend`, a
`brief.md`, an item `review.json` and `builds/clay-jar.py`, which declares `ITEM`:

```python
ITEM = ItemSpec(
    id="clay-jar",
    mod="pottery",
    icon=Pose(yaw_deg=-30),
    pictures=(Pose(yaw_deg=60), Pose(yaw_deg=150, collection="lying")),
    source=BlendSource("clay-jar.blend", expected_sha256="..."),
)
```

`pictures` are the belt and ground poses in Lua order. A pose with a `collection` shows that
collection of the master alone, such as the jar lying down; a pose without one shows the master
less every collection another pose names. `scale_as="<item build>"` draws the item at another
item's pixels per metre, so a smaller item of a family draws smaller. A procedural item declares
`build_item(ispec)` and no `BlendSource`. An item build declares `ITEM` alone: a module that also
declares `SPEC`, `BELT`, `STRUCTURE` or `ROTATED` fails to load, so a building's item is its own
build.

| Command | Does |
|---|---|
| `forge render clay-jar --stage item-geometry` | builds every pose and checks it shows geometry, with no GPU |
| `forge render clay-jar --stage item` | renders each pose at 512 px, frames it and packs the strips |
| `forge review clay-jar --source <candidate.blend>` | writes an item packet: the board, the orbit sheet, the strips and the receipt |
| `forge review clay-jar --accept-owner`, `forge promote clay-jar` | accept and promote, as for a building |
| `forge verify clay-jar --profile production` | runs `source-audit`, `clean-source`, `style-packet`, `render-class`, `source-pin`, `item-strip` and `item-fit` |

`--stage item` writes `<output>/clay-jar/item/`:

| File | What it is |
|---|---|
| `icon.png`, `picture-<n>.png` | one 64x64 RGBA image each with no baked mipmaps, which the engine makes; the long axis is 62 px |
| `material-mask.png` | the 64x64 icon with each material in one flat colour at full alpha and everything else clear |
| `item.lua` | `icon` and `icon_size = 64` with no `scale` or `icon_mipmaps`, and the `pictures` table of `size = 64, scale = 0.5` with no `mipmap_count` |
| `board.png` | every icon at 64 px and downscaled to 32 and 16 px on the inventory slot and on a transport belt, beside base icons |
| `orbit.png` | the icon pose from nine yaws, for review |
| `item-receipt.json` | the camera, the framing of every pose, the contact shadow drawn, the `materials` list, the source and declaration digests and each file's sha256 |

Each row of the receipt's `materials` list names one colour of the mask: `colour`, the Blender
`material`, its `forge_look` and `forge_variant` as `look` and `variant`, and its `pixels` in the
mask. A project draws a soft contact shadow under every strip by setting
`bands.item.contact_shadow` in its `style.json`:

```json
"bands": {"item": {"contact_shadow": {"strength": 0.6, "cut": 40}}}
```

`strength` is the shadow's peak opacity from 0 to 1 and `cut` the occlusion, as an alpha of 255,
below which nothing is drawn. Without the entry an item has no shadow. `item-strip` and
`item-fit` judge the icon's subject by the mask's alpha, so the shadow never counts toward the
fit or the frame edge.

A project grades every still by setting `bands.item.grade`:

```json
"bands": {"item": {"grade": {"occlusion": 0.12, "parameters": {}, "saturation": 0.92,
  "top_light": {"up": 0.35, "left": 0.3, "front": 0.3, "radius": 1.3, "strength": 0.9,
                "colour": [1.0, 0.84, 0.58]}}}}
```

Each pose's still then renders through the body grade
([render-compositing.md § Legacy body grade](skills/forge/references/render-compositing.md#legacy-body-grade)) at
`GRADE_PARAMETERS` with `parameters` over them, its two fake lights turned with the pose's yaw
and its AO pass at `occlusion` of the subject's longest side. On the display image a point light
then sits `up`, `left` (toward screen left) and `front` (toward the camera) box sides from the top
of the subject's box, fading by a smoothstep to 0 at `radius` sides and times max(0, N.L), scaled
so its 99th percentile over the subject is 1; it blends by Overlay about mid-grey at `strength`
in `colour`. Last, `saturation` scales the saturation about Rec. 709 luma. `top_light` and
`saturation` are optional. Without the entry the still is the render. The receipt records the
grade, and changing the entry makes the receipt and an accepted packet stale.

An item review needs no vanilla peers or footprint boards. You look at `board.png` and
`orbit.png` in the packet and decide; acceptance and promotion bind to the packet as they do for
a building. To hand off, the mod's owner copies `icon.png` to `graphics/icons/<id>.png`, each
`picture-<n>.png` to `graphics/icons/<id>-<n>.png`, and pastes `item.lua` into the item
prototype. Forge writes nothing into the mod.

## Smoke test

`calib-tank` is a calibration cylinder of exactly known size, shipped with the engine:

```powershell
forge run calib-tank
```

It needs no content root. The receipt is `<output>/calib-tank/build-receipt.json`. A calibration
export shows that the installation works; it does not show that authoring works.

## Updates and compatibility

0.6.0 stops baking finishes to textures. A moving part's material now reads the part itself:
`forge.bl.materials.pin.pin_parts` pins a finish group no builder made, `wear.localize` and
`wear.hold_rest` are published, and `forge.bl.unbake.unbake` takes an old bake off a model.
`finish.bake_world_reads` is gone; see [Migrating from 0.5 to 0.6](#migrating-from-05-to-06).

0.5.13 adds shared materials and construction parts, checks for pipe covers and moving
finishes, and lossless WebP review loops. Use `forge diag motion <build>` before rendering
an animated machine. The packer can share identical views and keep each moving mechanism
on its own layer. To optimise an existing animation sheet, run `forge diag split-sheet`
with its frame dimensions and timing. Compare the reported memory use and check the loop
in game before replacing the original.

0.5.2 grades items and building `base` passes through one standard, Khronos PBR Neutral with
linear AO and sharpen ([render-compositing.md](skills/forge/references/render-compositing.md)),
and consolidates the skill references into 15 files named by owner prefix (`model-`, `render-`,
`class-`, `review-`). A link to a retired reference name, such as `build-contract.md` or
`asset-release-gate.md`, must name the prefixed file that absorbed it.

0.5.1 keeps each build's review record apart. A bundle's primary build, the one named after its
folder, keeps `review-state.json` and `review/accepted/`; any other build in the bundle now has its
own `review/<build-id>/state.json`, `accepted/` and `failed/`. Before, every build in a bundle
shared one record, the last acceptance replaced the others', and `forge status` reported it as
each build's own. `review.json` gains `asset_class`, the tone band the build is measured against:
a review stops without it, the tone gate reads it before the packet's class and fails when the
two disagree, and `scripts/style.py packet` compiles for it when `--class` is omitted. `forge new`
writes `asset_class: building`. To migrate content, move a non-primary build's
`review-state.json`, `review/accepted/` and `review/failed/` into its `review/<build-id>/` slot,
as `state.json`, `accepted/` and `failed/`, with its `accepted_source` updated; add `asset_class`
to a bundle's `review.json` when the bundle is next reviewed; and set the content root's engine
range to start at 0.5.1. A content root that tracks `review/accepted/` as binary in
`.gitattributes` adds `review/*/accepted/` too.

0.5.0 adds the `item` render class ([An item icon](#an-item-icon)): a build that declares
`ITEM = ItemSpec(...)` gets a 120x64 mip strip for its icon and each belt picture, its
`item.lua`, a review board and orbit sheet, and an item review packet that the owner accepts and
promotes. `forge new --class item` creates an item bundle, and `--tiles` is needed only for a
building. The built-in `item` camera profile renders every item; no `CAMERA` or `style.json`
chooses another. The gates gain `source-pin`, `item-strip` and `item-fit`, and a rotated build is
now classified as rotated. A new project's `style.json` gains an `item` tone band at vanilla's.
Nothing published broke. The published surface gains `forge.item.ItemSpec` and `Pose`, `ITEM`
and `build_item` in a build module, `forge new --class` and the `item` and `item-geometry`
render stages, and `forge new --tiles` is now optional; see
[Migrating from 0.4 to 0.5](#migrating-from-04-to-05).

0.4.3 tells the skills that a `docs/...`, `tests/...` or `store:` path, or the control
workspace, names a maintainer's record that does not ship, and the publish refuses a Markdown
link to a file that does not ship. It also ships fluid sockets: `forge.connections.declare`
takes `sockets=`, the objects built only to meet a fluid place's fitting, which the body render
hides ([connections](skills/forge/references/model-connections.md)).

0.4.2 corrects the engine series in the [Versions](#versions) table, which still said 0.3.x.

0.4.1 locks owner-supplied geometry and checks the mod before rendering.
- `review.json` `supplied_geometry` names the owner's `.blend` in the bundle, with `changed` and
  `replaced` maps of object name to reason. Every other object in that file must reach the
  candidate unmoved and unedited, or review and `--preview` report a finding. Both print the kept,
  changed and replaced table. Changing the supplied file invalidates prepared packets.
- `forge run` refuses a spec without `mod` before it renders, and no longer empties the previous
  Lua file when it does.
- The helpers the skills teach are now published: `forge.connections` `declare`, `build` and
  `screen`, `bm.key_channel`, `mod.subsurf`, `parts.coat` `cover_alpha` and `shell_on`,
  `parts.ground.deposit` and `finish.bake_world_reads`.

0.4.0 names no default mod. A spec declares the mod that ships its sheets with `mod=`, and
`forge new --mod` writes it; see [Migrating from 0.3 to 0.4](#migrating-from-03-to-04).

0.3.8 adds an independent form critique and makes missing review evidence an input failure.
- `forge review <build> --source <candidate.blend> --form` prepares a form packet: a clay view
  with footprint, origin and front, the body silhouette and a proof element beside its reference
  crop at game size. `review.json` names `form_body_parts`, `form_proof_parts`,
  `form_proof_view` and the `form_proof_reference` with its region and scale.
- `review.json` must declare `runtime_composite`: `"none"`, or a bundle compositor whose shipping
  states the brief's `## Shipping composites` table lists. A `<runtime>/` input reads the mod
  folder named under `[runtime]` in your user config.
- A review image or evidence that cannot be written is reported under `input_failures`, apart
  from the findings, and `forge review` prints `INPUT_FAILURE`.
- A critique records `input_failures`, and each finding its `effort`,
  `owner_approval_required` and `owner_approval_reason`. Critiques recorded before 0.3.8 still
  read.
- Peers may carry a `role` and animation evidence, and an animated review needs it.
- `BeltSpec.ending_reach` keeps an ending row's art that lies on the run's last tile.

0.3.7 makes a small owner-directed change quick to show.
- `forge review <build> --source <candidate.blend> --preview` renders frame 0 of every shipping
  view at game size and prints the straight-outline share beside the vanilla peers. It writes no
  packet and changes no review state.
- Review and preview read a hidden copy of the candidate, so you can keep saving it while they
  run. Their results record seconds per stage and the time spent waiting for the GPU.
- The model skill sends each directed change as a preview, and runs the full review, critique
  re-check, `forge run`, install and in-game capture once, when the owner approves the batch.
- New: closed solids in `forge.geom` (`ring_solid`, `loft_solid`, `polygon_ring`, `frustum`,
  `cylinder_between`, `dome`, `cone`), `forge diag tint-options`, and `review.json`
  `local_materials` waivers.

0.3.6 fixes two handoff faults and adds tools for figures, tints and flying entities.
- A moving part whose finish reads only its facing or position now bakes and certifies. Before,
  the rest bake crashed on it.
- The icon handoff's `entity_art_hash` now covers the files a split build ships (its static frame
  and tiles, not the full sheet), as its documented convention says. A split build's receipt fails
  `icon-handoff` until `forge run` rewrites it.
- A pass sampled across the source loop now plays at the loop's time in the wiring Lua and in the
  review composite.
- New: `tint_mode="lit"` recipe tints, bone posing, a spring chain and a base-mesh figure for
  organic parts, `EntitySpec.flying` for flying robots, and `part_focus` in `review.json`.
- Rotated passes render only the cells a consumer ships.

0.3.5 lets a subagent model in its own Blender. `forge scene lease --label <name>` prints a free
port for that agent alone, the live commands reach its Blender when `FORGE_MCP_PORT` is set to that
port, and `forge scene release <port>` gives it back. The session's own port and Blender are
unchanged, and a session on 0.3.4 never takes an agent's port. The route is
[model-mcp.md](skills/forge/references/model-mcp.md).

0.3.4 makes `forge review` fail plain parts: an object covering at least 16 game-size pixels that
is an untouched primitive, has only untextured materials, or is box-like with unbevelled hard edges,
unless `review.json` `plain_parts` waives it with the owner's words. A brief's technique plan must
now have a `Finish` column, and the packet adds a close-up of each part under `parts/`. Existing
builds fail review until they add the column and fix or waive their plain parts. A lookback report
follows each master approval.

0.3.3 makes the review packet complete and its tone bands advisory. `forge review` writes every
review image from the packet's own render even when a check finds a problem, adds `context.png`
(the build beside its vanilla peers at game size), `grid.png` (the footprint grid) and
`working.png` (every review frame with its glow), and records each output's hash and freshness in
`findings.json`, which is now an object with `findings` and `outputs`. Tone median, p5, p95,
saturation and the band's height ratio report `(advisory)` and no longer fail the tone check.
Inside a Factorio workspace the workspace store outranks the user config's store and output.

0.3.2 starts the `blender` server in about two seconds instead of eight or more. The plugin pins
the same Blender Lab 1.0.3 release by its commit, which uv reuses from its cache, where the tag
made it fetch from projects.blender.org on every start. The server's note naming the session's
port now comes first in its instructions, which Claude Code cuts at 4096 characters.

0.3.1 gives each agent session its own Blender. The plugin's `blender` server leases its
session a port, and `forge scene gui` starts that session's Blender listening on it. The server
no longer reaches a Blender you start yourself on the extension's default port. Start Blender
with `forge scene gui`, or enter the port the server's `session_port` tool reports in the
extension's preferences.

0.2.5 adds `blendtorio:update`, an instruction-only skill for an immediate native update in Codex
Desktop. Restart Codex once to receive the release and discover the new shortcut.

0.2.4 uses Codex's native startup update and immediate-update command. It removes the optional
scheduled updater introduced in 0.2.3. If you enabled that updater, ask Codex to remove your
`Blendtorio-CodexDesktop-<Windows user SID>` task in Windows Task Scheduler. Existing files under
`%LOCALAPPDATA%\Blendtorio\updater` are inactive once the task is removed. Each published change
increments the plugin version so that installed caches can identify the new release.

0.2.2 separates independent visual review from the modeller's technical checks. Fresh native
results require image-bound observations under the generated request's schema. Regenerate a
pending review packet after updating rather than reusing an older reviewer request. Existing
accepted records remain readable. Production scene checking blocks camera, lighting-direction
and shadow-contract failures while reporting differences in look defaults separately.

Versions are `MAJOR.MINOR.PATCH`. A series is the major number, or `0.MINOR` while the major
number is 0; 0.2.0 and 0.2.5 are in one series. An update inside a series keeps the published
interface working: build declarations, the helpers the skills teach with their parameters and
defaults, the `forge` verbs with their flags, and the configuration keys with their environment
variables. They are listed in [forge/api.py](forge/api.py) and recorded in
`forge/api-surface.json`. Everything else in the engine is internal and may change in any
release.

A removal, a signature change or a behaviour change that breaks your builds needs a new series.
Its migration steps are added to this section, and the engine is not published without them.
Your `forge-content.toml` names the range of engine versions your content supports, with a lower
and an upper bound, such as `engine = ">=0.2.0, <0.3.0"`. An engine outside that range refuses
the content before loading any build:

```text
incompatible-engine: <content> supports Forge >=0.2.0, <0.3.0; this engine is 0.3.0. Run an
engine in that range, or migrate the content and widen its range (README.md, Updates and
compatibility).
```

To keep working while you migrate, keep the previous engine: install the earlier plugin version,
or point Claude Code at a checkout of that version. Updates never touch your content root, your
store, your output or `%APPDATA%\Forge\config.toml`. An older content root with only
`requires_engine = "X.Y.Z"` is read as `>=X.Y.Z` up to the next series.

### Migrating from 0.5 to 0.6

0.6 removes `forge.bl.finish.bake_world_reads`, and the finish check no longer passes a baked part.

- Admit 0.6 in `forge-content.toml`, for example `engine = ">=0.5.1, <0.7.0"`.
- An approved model that carries a bake still renders, packs and ships as it did: `forge run` allows
  the parts on its baked materials while the master matches the hash its build pins. Its next review
  refuses them. Convert it then, on a candidate copy: call `unbake.unbake()`, then `pin.pin_parts`
  on its moving parts, as "Moving parts" in
  [technique-machine-grime.md](skills/model/recipes/technique-machine-grime.md) shows, and
  approve the new look.
- An authoring script that calls `bake_world_reads` or `strip_rest_bake` stops with an error that
  names the replacement. Do not copy its bake step into a new script.
- A bundle's own review check that reads `forge.finish.PROVENANCE`, or requires the bake record or
  the `forge_rest` UV map, fails. Take those conditions out; the finish check covers the parts.
- `FINISH_ALLOW` entries keep working. `not-baked` now means `not-pinned`, and the reasons only a
  bake gave (`stale`, `animated-uv`, `atlas-hole` and the like) are ignored.

### Migrating from 0.4 to 0.5

0.5 adds the item render class and changes nothing a 0.4 build uses: declarations, helpers,
verbs, flags and configuration keys all still work.

- Admit 0.5 in `forge-content.toml`, for example `engine = ">=0.4.0, <0.6.0"`.
- The review target of an accepted but unpromoted building hashes the engine's `run.py` and
  `forge/bl/rig.py`, which 0.5 changes. `forge status` reports such a review as not current;
  review it again before `forge promote`.

### Migrating from 0.3 to 0.4

`EntitySpec`, `RotatedSpec`, `StructureSpec` and `BeltSpec` no longer default `mod` to a
particular mod. It is `None`, and every game path the engine writes (the wiring Lua, a rotated or
structure sheet path, the belt Lua, a connection kit and an in-game payload) stops with
`ValueError: <build>: the spec names no mod for its game paths; set mod="__<mod-name>__" on its
<spec class>`. `forge run` checks the mod before it renders.

- Add `mod="__<mod-name>__"` to every spec that writes a game path, with the `name` from the
  shipping mod's `info.json`. A spec that only renders, such as a preview or an authoring board,
  needs none.
- Before 0.4, a spec without `mod` wrote paths into a mod the engine's author ships, and
  `EntitySpec` defaulted to a different one from the other three. A spec that relied on a default
  other than its own mod's writes new paths once it declares that mod: re-run `forge run` and hand
  off again.
- Admit 0.4 in `forge-content.toml`, for example `engine = ">=0.4.0, <0.5.0"`.
- Coming from 0.3.7 or earlier, also take the 0.3.8 review changes:
  - Add `runtime_composite` to each `review.json`: `"none"`, or a bundle compositor that the
    brief's `## Shipping composites` table covers.
  - A critique file you record now needs an `input_failures` list, and each finding its
    `effort`, `owner_approval_required` and `owner_approval_reason`. Critiques already recorded
    still read.
  - An animated build's review needs a vanilla peer with an `animation` entry: PNG poses or a GIF
    loop, or `no_equivalent` with the reason the closest peer has none.
  - A `<runtime>/` compositor input needs the mod folder under `[runtime]` in your user config,
    keyed by the content project folder, or `FORGE_REVIEW_RUNTIME_ROOT`.

### Migrating from 0.2 to 0.3

0.3 renders at vanilla's density, 64 px per tile with `scale = 0.5`, in place of 128 px per tile
with `scale = 0.25` ([render contract](skills/forge/references/render-projection.md#projection)).
The default `ppt` of `Projection`, `BeltSpec` and `StructureSpec` is 64.
Nothing else in the published interface changed.

- A build that declares no `ppt` renders at 64 after the update. One that declares 128 renders
  at 64 once that declaration is removed or set to 64. Its frames hold a quarter of the pixels,
  and its `scale` and `shift` follow by themselves.
  Re-render and re-pack its sheets before shipping them again; sheets rendered at 128 keep working
  in game until then, because their Lua carries their own `scale`.
- A build that must stay at 128 declares `ppt=128` on its `Projection`, `BeltSpec` or
  `StructureSpec`.
- A threshold written in render pixels at 128 halves at 64. Write it in shipped pixels
  (`contract.TILE_PX`, 32 per tile) or in tiles.
- Admit 0.3 in `forge-content.toml`, for example `engine = ">=0.1.0, <0.4.0"`.

### Migrating from 0.1 to 0.2

0.2 merged the separate scripts into one `forge` command and removed some material helpers and
one parts module. Build declarations and configuration are unchanged. Content written for 0.1
works on 0.2 once its `forge-content.toml` admits 0.2, for example
`engine = ">=0.1.0, <0.3.0"`, and once its builds replace any removed helper they call.

Commands:

| 0.1 | 0.2 |
|---|---|
| `forge scaffold <master>` | `forge new <id> --source <master>` |
| `forge validate-source <id>` | `forge validate <id>` |
| `forge emit <id>` | `forge render <id> --stage lua` |
| `forge batch a b c` | `forge run a b c` |
| `forge render <id> --preview` | `forge render <id> --stage preview` |
| `scripts/build.ps1 <id>` | `forge run <id>` |
| `scripts/build.ps1 -Preview` | `forge render <id> --stage preview` |
| `scripts/build.ps1 -Clearance` | removed: `forge run` always checks clearance |
| `scripts/build.ps1 -FullReview`, `-Turntable`, `-Archive` | `forge run --full-review`, `--turntable`, `--archive` |
| `scripts/workflow.py plan`, `receipt` | `forge run` |
| `scripts/gate.py list`, `show`, `run` | `forge verify --list`, `--show`, `--profile` |
| `scripts/find.py`, `scripts/find_asset.py` | `forge find`, `forge find --assets` |
| `scripts/mcp.py health`, `code`, `shot` | `forge scene health`, `code`, `shot` |
| `scripts/reload_live.py` | `forge scene reload` |
| `scripts/blender_gui.ps1` | `forge scene gui` |
| a diagnostic script such as `scripts/grade_compare.py` | `forge diag grade-compare` |

Removed helpers. Each replacement in the middle column builds the same material the 0.1 helper
built; `forge.bl.materials.get(<id>)` with the library material in the last column is the route
for new work, and it looks different. `mat` is `forge.bl.mat`.

| 0.1 | 0.2, same result | 0.2, library material |
|---|---|---|
| `mat.rust_iron()` | `mat.metal("RustIron", (0.290, 0.278, 0.267, 1.0), roughness=0.62, grime=0.45)` | `iron-rusted` |
| `mat.brass_aged()` | `mat.metal("BrassAged", (0.412, 0.318, 0.122, 1.0), roughness=0.38, grime=0.34)` | `brass-old` |
| `mat.lead()` | `mat.metal("Lead", (0.203, 0.212, 0.235, 1.0), roughness=0.55, grime=0.40)` | `lead` |
| `mat.steel_blued()` | `mat.metal("SteelBlued", (0.106, 0.122, 0.161, 1.0), roughness=0.30, grime=0.26)` | `steel-blackened` |
| `mat.ember_glow()` | `mat.emissive("EmberGlow", strength=14.0)` | `ember` |
| `mat.radium_glow()` | `mat.emissive("RadiumGlow", mat.RADIUM, 9.0)` | `radium` |
| `mat.RUST_IRON` | `(0.290, 0.278, 0.267, 1.0)` | |
| `mat.BRASS_AGED` | `(0.412, 0.318, 0.122, 1.0)` | |
| `mat.LEAD` | `(0.203, 0.212, 0.235, 1.0)` | |
| `mat.STEEL_BLUED` | `(0.106, 0.122, 0.161, 1.0)` | |
| `mat.SANDSTONE` | `(0.560, 0.412, 0.262, 1.0)` | `stone-sandstone` |
| `mat.set_part_offsets` | none: it was internal wear plumbing, now in `forge.bl.materials.wear` | |
| `forge.bl.parts.egypt` (`battered`, `batter_top`, `batter_inset`, `pylon`, `corner_pylon`, `canal_stub` and its constants) | none: the module moved out of the engine unchanged. Copy its code into a project's `<content>/<project>/_shared/` package, which a build in that content root imports as `<project>_shared` | |

Texture sets. The engine ships no image textures. `forge.paths.textures_dir()` now returns
`<content>/textures/`, so a build that reads a photographic set needs that set and its
`ATTRIBUTION.md` row in its own content root; the sets and their rules are in
`skills/forge/references/model-materials.md`.

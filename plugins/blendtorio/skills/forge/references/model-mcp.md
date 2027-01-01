# Live Blender session

Use for live inspection, connection, editing, recovery and faults seen only in Blender.

## Live inspection

1. After verifying the candidate, start with the affected objects. Use
   `get_object_detail_summary(name="…")` for transforms, parent, modifiers, materials and
   visibility. Use `get_objects_summary()` once if you need the hierarchy. Reuse it until
   membership changes. For a large scene or a measurement these tools omit, return just the
   relevant names, counts, evaluated bounds or clearances from a short read-only MCP query.
2. Inspect `get_screenshot_of_area_as_image(area_ui_type="VIEW_3D")` before changing an
   unfamiliar shape and after each related group of edits. Inspect the returned image itself.
   Check that it shows the intended objects and pose. Use the game camera for proportions
   when available, a close view for joints, Solid for shape and Material Preview for assignments.
   Compare the same view before and after. For motion, check contact poses and the loop seam.
3. If the area is unavailable, check the Blender layout with
   `get_screenshot_of_window_as_image()` and retry on the visible 3D view. If capture still
   fails, use targeted measurements, flag the missing visual check and retry when available.
   Avoid a render fallback for a routine edit. A viewport render or thumbnail costs a render.
4. Respect the owner's view and edits. Restore any temporary camera view, isolation, shading
   or frame you changed. Recheck the live state if the owner has been editing. Save a separate
   candidate copy if changes could be lost. Reopen only to switch source, recover a session or
   diagnose a persistence issue. Never discard unsaved work to inspect a saved checkpoint.

When the owner needs to see progress, share a fresh viewport image labelled with the view and
what changed. Reserve judgements of final tone, lighting, pixel coverage and runtime layers for
the saved-source checkpoint. Inspect a disposable rig copy with
`forge scene standard <build> --source <candidate.blend>` if the shipping camera needs diagnosis.

## Compare revisions

Match the view, facing, mirror state and pose. If you have only `forge review` packets,
compare the images by eye for diagnosis. Their manifests lack the `images` list required
for a live comparison.

For a live comparison, use a `manifest.json` with an `images` list from `scripts/review.py`.
For both new and reused baselines, match the candidate's camera and render settings.
If you need a fresh baseline, save your work, load the good scene and run the command below
with its revision and a separate output directory, omitting `--baseline`. Keep the baseline
folder and its images intact. Load the candidate and run
`python scripts/review.py <build> --revision <rev> --out <new-dir> --baseline <good-live-dir>/manifest.json`.

## Connection and recovery

The registered provider is `blender` in the engine's `.mcp.json`, or the file `mcp_config` names
(`forge setup --live` reports which, and what is missing): the official Blender Lab MCP server, pinned to a projects.blender.org release tag. Blender needs the matching Blender Lab
`mcp` extension enabled and Allow Online Access on; the add-on refuses to open its localhost
socket otherwise. The PyPI `blender-mcp` package is a different add-on with an incompatible
protocol. Before a live edit, run:

```powershell
forge scene health --source "<path to the candidate .blend>"
```

This read-only call uses the add-on's NUL-terminated `execute` JSON protocol, the same one the
provider's `execute_blender_code` tool uses. It reports the responding Blender process id, binary,
open file, scene, dirty state and GUI status. Check the exact source before editing. Save unsaved
changes before using saved-source diagnostics. `forge scene health` without `--source` performs
the same identity check without an expected file. `forge scene reload <build>` rebuilds a
procedural build only into an unsaved scene. A build that declares a `.blend` source is never
rebuilt: reload confirms that the responding Blender has that source open and refuses any other
file.

Each agent session has its own Blender port. The `blender` server leases it when it starts
(`forge/session.py`), Forge's live commands in the session resolve the same lease, and
`forge scene gui` starts this session's Blender listening on it. A Blender that another session
started listens on another port and never answers here. When this session's Blender is missing,
start it with `forge scene gui` rather than reaching for another port. Use the tools of the
`blender` server this engine registers, not a Blender connector a desktop app runs once for every
session on the extension's default port. When Forge's live commands ask for `FORGE_MCP_PORT`,
because one Codex process runs several servers or Forge cannot find the command's session
process, run them with it set to the port this session's `session_port` tool reports.

Subagents of one session share its lease and its Blender, and only one agent edits a Blender at a
time. A subagent that models while another agent uses the session's Blender takes its own port
and Blender instead:

1. `forge scene lease --label <name>` prints a free port for it alone.
2. Run every later Forge command with `FORGE_MCP_PORT` set to that port, inside the same shell
   call when the shell keeps no variables between calls: `forge scene gui` starts its Blender,
   then `forge scene health`, `forge scene code <file.py>` and the other live commands reach it.
3. When done, save, then run `forge scene release <port>`. It saves a recovery copy of the open
   scene, closes the agent's Blender and frees the port. It keeps the Blender and the lease when
   the Blender reports unsaved changes, cannot save the copy, or does not answer or quit; pass
   `--discard` to close or end it anyway. The agent that delegated the work runs it again when it
   collects the result.

Its `blender` server tools still reach the session's Blender, so such a subagent works through
Forge commands only. It opens the candidate in its own Blender and saves under its own file name.
A lease never released frees itself once the session has ended and nothing listens on its port.
After the host application restarts, the session lease may name a new port with no Blender on it:
start one with `forge scene gui` and reopen the saved candidate.

A Blender that `forge scene gui` starts closes itself after `FORGE_GUI_IDLE_MINUTES` (default 60,
0 off) without a request to its add-on or input to its window, and 2 minutes after its session
has ended. It stays open while it renders, bakes or composites, or reports unsaved changes.
Before it quits it saves a copy to `%LOCALAPPDATA%\forge\gui-recovery`, which keeps the newest 20,
because a script's edits leave no unsaved-changes flag. When this session's Blender has gone, start it with
`forge scene gui` and reopen the candidate, or the recovery copy for work that was not saved.
Its boot selects a Cycles GPU device in the preferences, unless `FORGE_CYCLES_DEVICE` is `CPU`,
without editing the open file, so a Rendered viewport and its renders use the GPU outside the
render queue. Return the viewport to Solid or Material when done looking.
`forge scene gui`, `forge scene lease` and `forge scene reap` end a Blender that has not run its
heartbeat for an hour and does not answer (`forge/gui_reap.py`).

On a provider, protocol or source mismatch, correct the configuration or existing GUI once.
Do not infer compatibility from an open port, dump unrelated processes or repeat timeouts. When no
compatible GUI exists, use `forge scene gui`. The client rejects unsupported provider
configuration before connecting and never launches Blender.

Before the first request that may edit the open scene (`forge scene code`, `swap`, `import-mesh`
and the provider's `execute_blender_code`), Blender saves one Zstd-compressed checkpoint of the
open file to a `checkpoints` folder beside the GUI recovery folder, once per process and file, and
the reply names it under `forge_checkpoint`. A failed checkpoint is a warning and never stops the
edit; nothing reloads one, so restore it by hand.

Use the provider's tools for short reads. Write substantial snippets with the native editing
tool, then run `forge scene code <file.py>`; it returns what the snippet prints.
Keep its exit code. Stop a sequence of passes at the first failure, and inspect that result before
continuing. Do not pipe the invocation through a successful output filter that masks its failure.
Resolve output paths to absolute paths before sending them into Blender.

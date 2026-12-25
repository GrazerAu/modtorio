---
name: technique/library-append
kind: technique
status: candidate
intents: append from the library, reuse a part, library asset, _library, place a library model, library material, moving material twin, blend-first model, reuse an assembly, add a part from another project, swap a mesh
impl: forge/library_assets.py
last_verified: 2026-12-16 (against forge/library_assets.py cmd_library, material_names and resolve_library_asset)
summary: Place parts, assemblies and materials into the open .blend from the content library instead of rebuilding them by script.
---

# Library append

WHAT
: Put an indexed library model or material into the open scene with `forge library append`, so
  the `.blend` gains a checked asset and its receipt records where it came from.

APPLIES WHEN
: The brief's reuse decision is **reuse** or **extend**, or `forge library list` shows a part,
  assembly or material that fits: a door, a pulley, a barrel, a roof truss, a project material.
: A moving part needs a material pinned to its own object.

DO NOT APPLY
: Geometry that reads the host building's dimensions; keep it local until a second real consumer
  exists.
: A mesh from outside the library: import it (`technique/sculptural-prop-import`).

## PREFERRED METHOD

1. List what exists: `forge library list [--project <project>]`. Read the receipt's `bounds_tiles`,
   `ground_contact`, `moving_safe` and `requires` before choosing.
2. Append a model: `forge library append <id> [--at x,y,z]` into the live session, or
   `--into <candidate.blend>` to write a saved candidate headlessly. `<id>` is `<id>`,
   `<cat>/<id>`, `<project>:<id>` or `_library:<id>`; `--project` prefers that project's library.
3. Append a material: `forge library append <project>-materials --material <class>.<variant>`.
   Add `--moving` for a part that moves; the append refuses a look with no `|moving` twin and
   says why.
4. Replace an existing mesh while keeping its transform, modifiers and materials with
   `forge scene swap <object> --from <project>:<id>` (or a `.blend`).
5. Save the candidate and run `forge validate <build>`, which refreshes the master's recorded
   library dependencies.

REUSABLE IMPL
: forge/library_assets.py

LOCAL EXEMPLAR
: none

AVOID BY DEFAULT
: A build script that regenerates a part the library already holds.
: Copying a library object's mesh data by hand, which loses its receipt and dependency record.
: A fresh local material where a project library material exists.

EXCEPTIONS
: The brief records **extend** and the owner approved changing an asset another build uses;
  otherwise leave it as it is and follow the project's `STYLE.md` on local copies.
: A one-off detail that reads the host's dimensions stays local.

VERIFY
: The appended objects sit inside the footprint at the intended place and scale, on Z=0 where the
  receipt says `ground_contact`.
: `forge review` reports no `material_library` or `local_materials` finding for appended parts.
: The candidate's dependency record lists each appended library asset after `forge validate`.

PROMOTE
: Propose a part a second build needs in the [lookback](../SKILL.md#lookback-after-promotion).
  If the owner adopts it, it gets its own `.blend`, `preview.png` and `receipt.json`, then
  `forge library index` checks the receipt against the file.

---
name: technique/machine-grime
kind: technique
status: canonical
intents: machine grime, dirt and grime, dirty metal, grimy building, weathering, weather a building, rust runs, soot runs, streaks, drips, water stains, grime in corners, not dirty enough, cleaner than vanilla, worn metal, grime slides on moving parts, local coordinates, texture swim, wear hold, bake finish at rest
impl: forge/bl/mat.py
last_verified: 2026-10-31 (against forge/bl/finish.py bake_world_reads and certify, forge/bl/materials/wear.py local_coordinates and localize, forge/finish.py frame_kind and attached_sampler, forge/bl/finish.py _check_samples and finish_groups, and forge/bl/mat.py worn_metal_group, weather_fields, grime_runs, grime_deposits, grime_ground and grime_check)
summary: The shared grime layer every worn metal carries, as vanilla 2.0 machines do; on by default in FORGE_WornMetal and required by review.
---

# Machine grime

WHAT
: The dirt every vanilla 2.0 machine carries: rust and soot runs hanging from
  the lips above each face, grime packed into hollows and corners, a dulling
  film, soot settled on the tops and splashed up the base, and values that
  darken toward the ground.

APPLIES WHEN
: Any rendered metal built on `FORGE_WornMetal` or a copy of it.

DO NOT APPLY
: Emissive parts, timber and masonry, which carry their own wear, and a part
  matched to a vanilla neighbour (see EXCEPTIONS).
: A new build on library materials (`forge.bl.materials.get`): follow
  [finish/library-material](finish-library-material.md) and the finish recipe
  for each effect. The Moving parts section below applies to both.

## PREFERRED METHOD

`fm.worn_metal_group()` builds `FORGE_WornMetal` with the layer, and
`fm.worn_metal` points a material at it. Iron and steel take the default rust
runs. Brass and copper add `GRIME_VERDIGRIS`, whose `Run Water` 1 keeps a run
green only where the part is wet or sweating and leaves a dark oxide streak
elsewhere; lead, which neither rusts nor greens, adds `GRIME_LEAD`.

```python
from forge.bl import mat as fm

fm.worn_metal_group()
iron = fm.worn_metal("Iron", IRON)
brass = fm.worn_metal("Brass", {**BRASS, **fm.GRIME_VERDIGRIS})
lead = fm.worn_metal("Lead", {**fm.LEAD_WORN, **fm.GRIME_LEAD})
wheel = fm.worn_metal("WheelIron", IRON, per_part=0.0)
fm.anchor_objects(parts)            # at the rest frame
for ob in machined:
    ob["forge_clean"] = 0.85
```

- `anchor_objects` writes `forge_top`, the height the runs and the splash
  measure from. Call it at the rest frame, after the parts are placed.
- `forge_clean`, from 0 to 1, marks a machined or wiped part. It carries no
  runs, film or settled soot and half the packed grime.
- `Weather` scales every amount; `Grime`, `Runs`, `Run Water` and the three
  colours tune it per material.

Runs start at geometry, not noise. A ray cast straight up from 4 mm off the
face finds the band, bolt or nozzle above. A short ray back toward the face,
just under the hit, confirms the face reaches it, so a pipe passing overhead
does not count, and self-hits closer than 5 cm are the part's own curve. A run
takes the width of what it drips from and narrows and fades over its own
reach. Its lines vary across the surface and wander sideways only, because a
shift in depth samples another line and breaks the run into dashes.

A build that composes its own per-part finishes, as the contact chamber does,
builds the group with `grime=False` and calls the layer's parts in its own
group: `weather_fields`, then `grime_runs` before anything that follows the
runs' `from_top` mask, `grime_deposits` after any hot-part soot, and
`grime_ground` last.

## Moving parts

- Join everything that moves together into one object, as the last step of the build. Keep
  pieces separate only when they move relative to each other. Select the pieces under one rig
  empty or bone, apply their modifiers, and join them with Blender's Join
  (`bpy.ops.object.join`). Crevice shadow then darkens the gaps between pieces, such as between a
  rope's strands or where a rope meets a pan. Object-coordinate patterns shift slightly, because
  they are measured from the joined object's origin.
- Pin textures and grime on a moving object to that object. Its material never reads the scene:
  not the world position, the world "up", the camera or other objects. For a project library
  material, append its `|moving` twin with `forge library append <project>-materials --material
  <class>.<variant> --moving`; the append refuses, with the reason, a look that has no twin
  because it still reads the scene. For engine finish groups (`FORGE_WornMetal` and
  copies), give the part a material of its own, then call `wear.localize(material)` to point it
  at `<group> Local`, built by the same builder under `wear.local_coordinates()`. A library
  family's builder is found by its tag; pass `build=` the builder of any other group.
- A pinned look takes height and facing from the part's own frame. Its height is the rest-pose
  height of a part built with no rotation or scale.
- Crevice shadow and edge wear come from the object only. Ambient Occlusion and ray casts use
  `only_local`, so they see only the object itself and get no shadow from another object. A Bevel
  uses at least 64 samples, which costs render time.
- `Per Part` 0 goes on the materials of a turning assembly whose parts swap places over the loop.
  They then share one noise field and have no runs, so the loop closes. It does not stop a slide.
- Bake at rest only when a part bends (shape keys or a deform) or must show a shadow from
  something that moves differently. Run `finish.bake_world_reads` on the parts
  `finish.moving_parts(..., direct=True)` returns, after the last pass that changes their meshes
  or materials. Each part needs a mesh of its own. It bakes occlusion and ray casts at rest into
  an atlas and sets world positions and facings to their rest values; noise, masks and mixing
  stay live. It refuses some reads and prints why.
- `finish-certified` is the normal check. It runs on the saved source without baking, in seconds.
  It passes a moving part when every read its colour, roughness and metal take holds still on
  the part, or is replaced by a fresh rest bake. A refused part prints its reasons (`REASONS` in
  `forge/finish.py`).
  - Reads that hold still: UV, generated or object coordinates; object coordinates of another
    object that moves rigidly with the part (`attached_objects`); `only_local` occlusion about the
    shading normal or an axis that turns with the part; an `only_local` ray cast along a direction
    that turns with the part; a Bevel normal of at least 64 samples (`attached_sampler`); normals
    carried into the part's frame.
  - Reads that slide: a world position or facing, coordinates of an object left behind, scene
    occlusion or rays, local occlusion or a local ray along a fixed world direction, and a Bevel
    under 64 samples.

The slow swim and wear checks are under VERIFY. Use them only to settle a doubt or for an owner
decision.

REUSABLE IMPL
: `forge/bl/mat.py`: `worn_metal_group`, `worn_metal`, `GRIME_VERDIGRIS`,
  `GRIME_LEAD`, `weather_fields`, `grime_runs`, `grime_deposits`,
  `grime_ground` and `grime_check`.
: `forge/bl/finish.py`: `bake_world_reads`, `certify`, `texture_swim` and
  `wear_hold`, with their limits in `forge/finish.py`.
: `forge/bl/materials/wear.py`: `local_coordinates`, `local_twin` and
  `localize`.

LOCAL EXEMPLAR
: A contact chamber's weathering pass (`weather_group`) is
  prior art for composing the layer around per-part finishes. It is not an
  API; the layer is.

AVOID BY DEFAULT
: A worn metal without the layer. It renders cleaner than the vanilla
  machines beside it, and review fails it.
: Streaks from noise alone, which read as a barcode of straight lines.
: Raising albedo or the key to reach the band's p95 before the grime is in.

EXCEPTIONS
: A part matched to a vanilla neighbour takes `Weather` 0. A heat pipe takes
  no grime: its material is the vanilla heat pipe's own pixels
  ([construction-heat-pipe-connection](construction-heat-pipe-connection.md)).

VERIFY
: Review runs `grime_check` on every view: each rendered material that reaches
  a `WornMetal` group must also reach the ray cast. Measure the shipped frame
  with the tone check, `forge verify <build> --set render`, and judge it beside vanilla at game
  size with `forge diag context <build>`. A run under 2 px wide at game
  size is lost to antialiasing, and runs on fewer than about a tenth of the
  pixels do not read. A lit debug mask is not linear in its value, so
  threshold it before judging coverage (`cc_weather.weather_group('runs>0.5')`).
: Run `forge verify <build> --profile expert --set model` on moving parts only to settle a doubt
  or for an owner decision. It runs `finish-swim` and `finish-wear`, which bake each moving part
  at frames across the loop and compare each texel with rest, in 0 to 255 levels. A part that
  reads a 64-sample Bevel is baked at 128 samples instead of 16. `finish-swim` fails a part past
  0.4 mean or 8 at the 99th percentile, and `finish-wear` past 1.5 mean or 24. Passing results
  from both let `forge review --accept-expert` record an owner decision that clears a refusal.
  `--wear-picked` measures only the two frames with the most motion. It is a quick screen and
  cannot support `--accept-expert`.

PROMOTE
: Already `canonical`. Move a technique here when a second build composes the
  layer differently and the difference generalises.

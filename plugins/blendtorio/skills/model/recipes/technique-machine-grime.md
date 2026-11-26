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

The layer reads the scene as rendered: each point's height and facing,
occlusion out to 0.5 m and the lip ray 1.9 m up. On a part that moves these
change, so its grime slides over the metal while every geometric and loop
check passes. On the contact chamber's v5 it slid on 143 of the 152 moving
parts, all 70 on `Per Part` 0 copies among them
(`docs/evidence/contact-chamber-v6/` in the control workspace; the swim
numbers are in `forge/finish.py`).

- `Per Part` 0 goes on the materials of a turning assembly whose parts swap
  places over the loop. They then share one noise field and carry no runs,
  so the loop closes. It does not stop the slide.
- Give a moving part a finish that reads only itself: a material of its
  own, pointed at its group's local twin with `wear.localize(material)`. A
  library family's builder is found by its tag; pass `build=` the builder of
  any other group. The twin, `<group> Local`, comes from the same builder
  under `wear.local_coordinates()`: height and facing in the part's own
  frame, occlusion and rays of the part alone, rays and occlusion cast
  along the part's own axes, and Bevels of at least 64 samples. Its height
  is anchored object Z, the rest-pose height of a part with no rotation or
  scale at rest. Its grime holds still as the part turns, but it sees no
  neighbour: no gap occlusion and no lip of another object. The world group
  and its materials stay node for node as they were. The 64-sample Bevel
  costs render time on the part: one part filling a 512-pixel frame at 128
  render samples took 10.9 s against 4.8 s at 8.
- The `finish-certified` gate certifies a part without a rest bake when
  every read its colour, roughness and metal take holds still on it
  (`frame_kind` in `forge/finish.py`): UV, generated or object coordinates;
  object coordinates from an object that moves rigidly with the part, such
  as the hub it rides on (`attached_objects`); occlusion with `only_local`
  about the shading normal or an axis that turns with the part; a ray cast
  with `only_local` from the shading point along a direction that turns
  with the part; a Bevel normal of at least 64 samples
  (`attached_sampler`); and normals against each other or carried into the
  part's frame. A world position or facing, object coordinates from an
  object that stays behind, scene occlusion or rays, local occlusion or a
  local ray along a fixed world direction, and a Bevel of fewer samples
  still need the rest bake: a few Bevel samples lie on a world-facing
  basis, so they shift as the part turns. Every library family's twin and
  `FORGE_WornMetal`'s certify. The gate takes local twins as finish groups
  whatever their names (`finish_groups`).
- `texture_swim` and `wear_hold` bake a part that reads a Bevel of at least
  64 samples at 128 samples instead of 16 (`_check_samples`); at 16 their
  noise alone passes the swim limit. Other parts keep 16.
- With world coordinates, keep the live finish on a moving part only where
  `texture_swim` passes it. Height and facing hold only under a turn about a
  vertical axis or a level slide, and occlusion and the lip ray only with no
  neighbour left behind within their reach. The checks also take a moving part whose own
  material, outside a finish group, reads the world into its Principled
  BSDF's base colour, roughness or metal: occlusion, a ray cast, a world
  position or facing, a camera coordinate, or another object's coordinates
  (`WORLD_READS` in `forge/finish.py`). A read that reaches only the normal
  or emission is not measured.
- Bake what a moving part still reads of the world with `finish.bake_world_reads`
  on the parts `finish.moving_parts(..., direct=True)` returns, after the
  last pass that changes their meshes or materials. Each part needs a mesh
  of its own. It replaces only the world reads that colour, roughness and
  metal take: occlusion and ray casts are baked at rest into a float atlas,
  and world positions, facings and other objects' coordinates are spliced
  to their rest values through a frame stored on each face. A Bevel normal
  or a local occlusion samples the part's own geometry differently at each
  pose, so it is baked at rest too, on the parts set apart, and a Bevel normal is turned with the part and bent with
  its surface where a shape key or deform bends it. Noise, masks and mixing
  stay live, so the finish at rest matches the live one. On an
  indexing set each face reads the world as its orbit's representative does
  at rest, and occlusion is averaged over the places the set passes
  through, so the loop closes. A mesh that wraps the turn's axis is cut
  where faces of different representatives meet, on creases where it can;
  the report's `frame seams (m)` gives each cut's length. It first takes
  any earlier rest-bake splice off the groups and records what it read in
  the saved scene, which the production `finish-certified` gate checks
  without baking: a part it cannot certify prints its reasons (`REASONS`
  in `forge/finish.py`).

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
: On moving parts, `forge verify <build> --profile expert --set model`
  (the expert profile's `finish-swim` and `finish-wear`) bakes each part to its own UVs and measures each texel's largest channel
  change from rest, in 0 to 255 levels. A part keyed out of the render for
  some of the loop counts only at the frames it shows at, against the first
  of them when keys hide it at rest. `texture_swim` bakes the shaded
  albedo at every sixteenth of the loop and fails a part past 0.4 mean or 8
  at the 99th percentile. `wear_hold` bakes value, roughness and metal at the
  same frames (`--wear-picked`: only the two that carry the motion
  furthest, which on v5 passed 17 parts the swim fails) and fails past 1.5
  or 24. On the chamber the swim takes about 55 minutes. Passing evidence
  from both, on the inputs `certify` read, lets `forge review
  --accept-expert` record an owner decision that clears a refusal.

PROMOTE
: Already `canonical`. Move a technique here when a second build composes the
  layer differently and the difference generalises.

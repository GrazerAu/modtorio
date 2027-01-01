---
name: technique/machine-grime
kind: technique
status: canonical
intents: machine grime, dirt and grime, dirty metal, grimy building, weathering, weather a building, rust runs, soot runs, streaks, drips, water stains, grime in corners, not dirty enough, cleaner than vanilla, worn metal, grime slides on moving parts, moving version, bending parts, rest positions, local coordinates, pin finish to part, texture swimming, remove texture bake
impl: forge/bl/mat.py
last_verified: 2026-12-31 (against forge/bl/finish.py certify, forge/bl/unbake.py unbake, forge/bl/materials/pin.py pin_parts, forge/bl/materials/wear.py local_coordinates, localize, anchor_objects and hold_rest, forge/finish.py frame_kind, attached_sampler, bend_reads and exceptions, and forge/bl/mat.py worn_metal_group, weather_fields, grime_runs, grime_deposits, grime_ground and grime_check)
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

**Anything that moves or bends uses the moving version of its material.** The review stops before
it renders when a part does not.

**Never bake a finish to a texture** (owner, 2026-12-31). The material reads the part itself, so
nothing goes stale and nothing waits for a bake. A baked part fails the check, except on a master
approved with an old bake and unchanged since.

- Project library material: append its `|moving` twin with `forge library append
  <project>-materials --material <class>.<variant> --moving`. The append refuses, with the
  reason, a look that has no twin because it still reads the scene.
- Engine finish group (`FORGE_WornMetal` and copies): give the part a material of its own, then
  call `wear.localize(material)`. A library family's builder is found by its tag; pass `build=`
  the builder of any other group.
- Finish group no builder made, such as a building's own weathering or a copy changed by hand:
  call `pin.pin_parts(parts)` at the rest frame, after the last pass that changes the finish. It
  gives the parts copies of their materials that read each part's own rest place, and raises,
  changing nothing, when a finish cannot be pinned.
- Part that bends (shape keys, armature, lattice, or any deform modifier): also call
  `wear.hold_rest([part])`. `anchor_objects` does it for the parts that are already animated to
  bend, so call it after the animation. Convert a
  curve to a mesh first. Apply Mirror and Array first, or each copy shows the pattern of the piece
  it was copied from.
- Join everything that moves together into one object, as the last step of the build. Keep
  pieces separate only when they move relative to each other. Select the pieces under one rig
  empty or bone, apply their modifiers, and join them with Blender's Join
  (`bpy.ops.object.join`). Crevice shadow then darkens the gaps between pieces, such as between a
  rope's strands or where a rope meets a pan.
- `Per Part` 0 goes on the materials of a turning assembly whose parts swap places over the loop.
  They then share one noise field and have no runs, so the loop closes. It does not stop a slide.
  Give `pin_parts` each such assembly in `turning=`, as a list of its parts, so all of them take
  one height and facing.
- Model with an old bake (scene property `forge_rest_bake`): take it off and pin the same parts on
  a candidate copy. The look shifts a little, so the owner approves it before promotion.

  ```python
  from forge.bl import finish, unbake
  from forge.bl.materials import pin

  old = unbake.unbake()
  frames = range(old["rest"], old["rest"] + old["loop"], 4)
  parts, _ = finish.moving_parts(finish.finish_groups(), frames, rest=old["rest"], direct=True,
                                 deforming=True)
  pin.pin_parts(parts)        # turning=[[...], ...] for assemblies whose parts swap places
  ```

  A bellows or other part whose whole surface was baked into images needs its original material
  back on the slot first.

What the moving version changes: height and facing come from the part's own frame, where height is
the rest-pose height of a part built with no rotation or scale. A pinned part keeps its true rest
height and facing at any rotation. Crevice shadow and edge wear come
from the object only, so it gets no shadow from another object. A Bevel uses at least 64 samples,
which costs render time. A part whose scale changes is refused, because shadow and wear distances
do not scale with it; name it in `FINISH_ALLOW` if it looks right. On a part that bends the pattern stays on the surface, while crevice
shadow, edge wear and facing follow the bent shape.

`finish-certified` checks all this on the saved source, in seconds for most models
and a few minutes for the largest. `forge review`
runs it before the render and stops on a refusal, and a full preview lists the same parts as
findings. A refused part prints its reasons (`REASONS` in `forge/finish.py`) and the fix.

- Reads that hold still: UV or generated coordinates; object coordinates on a rigid part, and rest
  positions on one that bends; object coordinates of another object that moves rigidly with the
  part; `only_local` occlusion about the shading normal or an axis that turns with the part; an
  `only_local` ray cast along a direction that turns with the part; a Bevel normal of at least 64
  samples; normals carried into the part's frame.
- Reads that slide: a world position or facing, coordinates of an object left behind, scene
  occlusion or rays, local occlusion or a local ray along a fixed world direction, and a Bevel
  under 64 samples.

Some looks must stay behind while the part moves, such as flowing liquid or the wet line on a
wheel in water. Name the part in the build's adapter with the reason:

```python
FINISH_ALLOW = (
    ("Soup", ("deforms", "topology"), "the liquid flows, so its pattern must not ride the mesh"),
    ("WheelPaddle*", "not-pinned", "the wet line stays at the water while the wheel turns"),
)
```

Each entry is a part name pattern, the reason kinds it allows and one line of why. An entry that
matches no refused part fails the check, so delete it when the part is fixed. The review lists
every allowed part for the owner. Never use an entry to get past a part that should use the moving
version.

REUSABLE IMPL
: `forge/bl/mat.py`: `worn_metal_group`, `worn_metal`, `GRIME_VERDIGRIS`,
  `GRIME_LEAD`, `weather_fields`, `grime_runs`, `grime_deposits`,
  `grime_ground` and `grime_check`.
: `forge/bl/finish.py`: `certify` and `moving_parts`.
: `forge/bl/materials/pin.py`: `pin_parts`; `forge/bl/unbake.py`: `unbake`.
: `forge/bl/materials/wear.py`: `localize`, `hold_rest`, `local_twin`
  and `local_coordinates`.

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

PROMOTE
: Already `canonical`. Move a technique here when a second build composes the
  layer differently and the difference generalises.

---
name: construction/makehuman-figure
kind: construction
status: candidate
intents: human character base mesh, human figure, human body, character mesh, character body, base mesh, makehuman, person, worker, engineer figure, rigged human, skinned body, body fitted to a rig, weight a body to an armature
impl: forge/bl/parts/makehuman.py
last_verified: 2026-11-20 (against forge/bl/parts/makehuman.py and tests/test_makehuman.py; on a running figure's MakeHuman files it reproduces mh_figure.figure() without the gut to 1e-16)
summary: Morph MakeHuman's CC0 hm08 base mesh by its targets, fit it to the rig's joints bone by bone with MakeHuman's own weights, and weight it to the rig from MakeHuman's groups.
---

# A human figure from MakeHuman's base mesh

WHAT
: A skinned human body with MakeHuman's quad topology and UVs, shaped by its targets and
  fitted to a Forge rig's joints.

APPLIES WHEN
: A build needs a human or humanoid body deformed by an armature: a worker, an engineer, a
  statue that animates.

DO NOT APPLY
: A non-human body. The fit reads MakeHuman's default skeleton by name.

## PREFERRED METHOD

1. Keep MakeHuman's files in the bundle, laid out as MakeHuman's `makehuman/data/`, with a
   `SOURCE.md` naming the MakeHuman commit. Forge ships none of them.
2. `base = makehuman.load(folder, targets)`, with `macro_weights(age=..., weight=...,
   muscle=...)` plus any body-shape or limb-length targets by name. Shorten the legs by
   MakeHuman's own length targets toward the rig's, so the fit changes girth, not length.
3. `close_hands` if the hands hold or swing, then `fit_humanoid(base, points, Joints(...))`.
   `Joints` takes the rig's right-side joints and the girth in rig units per decimetre.
4. Weight with `transfer_weights`, then `split_by_height` for the trunk's bones.
5. `keep_group(base, fit.points)` drops the helper meshes; index the weights by the `used`
   vertices it returns. `build` makes the object with its UVs, groups and Armature modifier.

AVOID BY DEFAULT
: A body lofted or stacked from primitives
  ([modelling-house-rules.md](../../forge/references/modelling-house-rules.md)).
: Blender's automatic weights. MakeHuman's own weights are authored for this topology, and
  `transfer_weights` keeps them.

EXCEPTIONS
: A figure's own shaping, such as a gut, is a warp of `fit.points` scaled by
  `fit.trunk_share`, kept in the bundle.

REUSABLE IMPL
: `forge/bl/parts/makehuman.py`.

LOCAL EXEMPLAR
: A running figure's `mh_figure.py`, prior art: the same pipeline
  with the figure's gut, belly weights and face paint masks, which stay in that bundle.

VERIFY
: The joints land on the rig: pose the rig in each action's extreme frames and check the
  elbows, knees and shoulders at game size for collapse. Every vertex's weights sum to 1.

PROMOTE
: Propose `canonical` when a second figure ships from it.

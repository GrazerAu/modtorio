---
name: finish/library-material
kind: finish
status: candidate
intents: weathered model, finish a model, rust verdigris soot heat tint together, apply a material, library material, set up materials, texture a model, shader setup, wear sources, place wear, weathering setup, finish roles, worn finish, material per part, parts read as one muddy casting, muddy, value before wear, coating patch, paint patch, paint over a body material, SRC empty, forge_strength, anchor objects
impl: forge/bl/materials/__init__.py
exemplar: tests/fixtures/materials_placement_scene.py
last_verified: 2026-10-19 (against forge/bl/materials/__init__.py get, wear.py wear_sources, anchor_objects and set_part_offsets, roles.py assign and the placement fixture; review and masks split to finish/look-review 2026-12-11)
summary: The steps every finish recipe builds on: roles, one library material per role, anchors at rest, cause empties, then wear_sources.
---

# Library material and wear sources

WHAT
: Put a library material on every rendered part and tell its shader group where
  each cause of wear is. The group then places every layer itself; a build never
  paints wear.

APPLIES WHEN
: Setting up finish roles, rest anchors, and cause-driven wear sources on a model rendered
  through Forge. For projects with a material library or Core, append finishes with
  `forge library append --project <project> --material <class>.<variant>` first, then follow
  the anchor and wear-source steps below for finishes built on engine `FORGE_*` family groups
  (including Core metals; standalone Core stone, plaster, and glass shaders use their own node
  graphs and `layers=`). Use `materials.get(...)` directly for projects without a library or for
  custom engine-TOML finishes. Read before the effect recipes:
  [edge wear](finish-edge-wear.md), [tarnish](finish-tarnish.md),
  [grime and dust](finish-grime-and-dust.md), [rust](finish-rust.md),
  [water](finish-water.md), [verdigris and carbonate](finish-verdigris.md),
  [soot](finish-soot.md), [heat tint](finish-heat-tint.md). Judge the result
  with [finish/look-review](finish-look-review.md).

DO NOT APPLY
: A build already on the legacy `FORGE_WornMetal` or `FORGE_WornTimber` groups
  (`forge.bl.mat.worn_metal`): follow
  [technique/machine-grime](technique-machine-grime.md). Emission-only effects,
  smoke and glow: [model-glow.md](../../forge/references/model-glow.md).

## PREFERRED METHOD

Run inside Blender with the Forge root on `sys.path`.

```python
import bpy
from forge.bl import mat, materials
from forge.bl.materials import roles

parts = [ob for ob in bpy.context.scene.objects
         if ob.type == "MESH" and not ob.name.startswith("FORGE_")]

# 1. A finish role per part, by name. The first matching pattern wins.
report = roles.assign(parts, [("shell", ["Tank*"]), ("frame", ["Leg*", "Rail*"]),
                              ("fittings", ["Valve*", "Flange*"])])
assert not report["unmatched"], report["unmatched"]

# 2. One library material per role. Overrides need their own name.
by_role = {"shell": materials.get("copper", "MY_Copper"),
           "frame": materials.get("iron-rusted", "MY_FrameIron", drip=0.9),
           "fittings": materials.get("brass-old", "MY_Brass")}
for ob in parts:
    ob.data.materials.clear()
    ob.data.materials.append(by_role[ob["forge_finish"]])

# 3. At the rest frame: the frame the parts are placed at, 1 for a static model.
REST_FRAME = 1
bpy.context.scene.frame_set(REST_FRAME)
mat.anchor_objects(parts)

# 4. One empty per cause, then compile them.
def source(kind, name, at, scale, strength=1.0):
    ob = bpy.data.objects.get(f"SRC_{kind}_{name}") or bpy.data.objects.new(f"SRC_{kind}_{name}", None)
    if not ob.users_collection:
        bpy.context.scene.collection.objects.link(ob)
    ob.empty_display_type = "SPHERE"
    ob.location, ob.scale, ob["forge_strength"] = at, scale, strength
    bpy.context.view_layer.update()      # else matrix_world is stale for probes
    return ob

def bounds(ob):
    """World bounding box corners (lo, hi) of `ob`."""
    from mathutils import Vector
    pts = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    return (Vector([min(p[i] for p in pts) for i in range(3)]),
            Vector([max(p[i] for p in pts) for i in range(3)]))

source("SOOT", "firebox mouth", (0.0, -0.9, 0.4), (0.4, 0.3, 0.6), 0.8)
mat.wear_sources()
```

- Read any recipe in full with `forge find --recipes show <name>`, for example
  `forge find --recipes show finish/rust`. The `source` and `bounds` helpers
  above are used by every effect recipe's snippets.
- The build's master carries `FORGE_*` rig meshes, the ground among them; they
  take no role and no material.
- Material ids are the files in `forge/materials/*.toml`; `forge find
  --materials` lists them. Each file's `[look]` and `[wear]` tables set its
  defaults, and `forge/materials/schema/<family>.toml` lists every key a family
  takes, with its range. Pass a key inline to change it for one look:
  `materials.get("iron-rusted", "MY_FrameIron", drip=0.9)`. When two builds
  override the same key the same way, add a library material instead — run the
  8-point checklist in
  [model-materials.md](../../forge/references/model-materials.md#adding-or-revising-a-material)
  before adding or revising a library finish.
- A source empty is an ellipsoid on its own axes: full strength inside half its
  scale, nothing beyond its scale, times `forge_strength` (default 1). Several
  of one kind combine by maximum. The kinds are `SOOT`, `HEAT`, `PATINA`,
  `LEAK` and `SWEAT`. Metal reads all five; every other family reads `SOOT`
  only.
- Call `mat.wear_sources()` again after adding, moving or rescaling a source.
  `materials.get` connects sources only when `FORGE_WearSources` already
  exists, so a material made after the call needs another call.
- Vary one part without a new material through custom properties:
  `forge_tone_offset`, `forge_tarnish_offset`, `forge_patina_offset`,
  `forge_sweat_offset` on metal, `forge_weather_offset` on timber. On a joined
  mesh, a FACE float attribute of the same name varies it per face.
- On a timber mesh holding many planks, `mat.island_ids([ob])` gives each
  plank its own weathering.
- For parts that move over the loop, see
  [technique/machine-grime](technique-machine-grime.md), Moving parts.

## Value before wear

Wear does not separate parts; value does. Every part wearing the same mid
brown reads as one muddy casting at game size, however correct each layer is.
Before adding any source, give neighbouring roles a clear step in value by the
material choice and its `tone`: a dark frame (`steel-dark`, `steel-blackened`)
against a lighter body, or a pale base (`iron-pale`) under a dark vessel. Vary
single parts with `forge_tone_offset`. Copper and brass read as glossy paint
until they carry enough tarnish ([finish/tarnish](finish-tarnish.md)).

`tone` scales only the bare colour. Tarnish, grime, runs and soot cover it, so
on a low or grimy face it changes little. To darken a low face raise `weather`
instead: the ground stage multiplies value by `1 - 0.7 x weather x g`, with `g`
falling from 1 at Z 0 to 0 at 1.9 m. `weather` 1 keeps a third of the value at
the foot; 1.4 or more is near black on the lowest 0.3 m. It also scales packed
grime, runs and settled soot ([finish/grime-and-dust](finish-grime-and-dust.md)).

## Judging it and seeing a mask

Review, the tone table, An effect must read and Seeing a mask are in
[finish/look-review](finish-look-review.md): the effect recipes' mask
thresholds and their "effect must read" check are measured there.

REUSABLE IMPL
: `forge/bl/materials/__init__.py` (`get`, `group`), `forge/bl/materials/wear.py`
  (`wear_sources`, `anchor_objects`, `set_part_offsets`, `island_ids`),
  `forge/bl/materials/roles.py` (`assign`).

LOCAL EXEMPLAR
: `tests/fixtures/materials_placement_scene.py` is the smallest complete use: a
  block, a lip, three sources, one library material per family. It is a test
  scene, not an API. A copper mixer's wet-condenser pass
  places sources on a production model through the legacy group, whose
  `wear_sources` is the same function.

AVOID BY DEFAULT
: A material per part built by hand from Principled BSDF nodes. It drops every
  layer and the review's grime check.
: Painted or image-textured wear, and decal planes for stains or runs. Decals
  float off when a part moves; the mixer removed twelve such rust and oil
  traces for this reason (`refine_aged_finish.py`).
: Global noise as a wear mask. Noise only breaks a mask's edge; the cause
  places it.

EXCEPTIONS
: A part matched to a vanilla neighbour takes `weather=0`. A heat pipe uses the
  vanilla heat pipe's pixels
  ([construction-heat-pipe-connection](construction-heat-pipe-connection.md)).
  A coating such as paint is a patch over the body material, never a library
  material of its own ([model-materials.md](../../forge/references/model-materials.md#coatings)).

VERIFY
: The look, by [finish/look-review](finish-look-review.md), VERIFY: no
  unexplained `tone` finding, each role reads as its own part at game size, and
  the wear the brief asks for is visible where its cause is (An effect must
  read).
: `roles.assign` returns no `unmatched` part, and the `finish-roles` gate passes:
  it fails a rendered part with no role, including one added after the roles
  were assigned. Each effect recipe's VERIFY names the mask to render and where it
  must and must not appear. After `forge run`, judge the shipped frame at game
  size beside vanilla with `forge diag context <build>`
  ([model-materials.md](../../forge/references/model-materials.md), Checking it).

PROMOTE
: To `canonical` once a production build is authored on library materials
  through these steps and passes review.

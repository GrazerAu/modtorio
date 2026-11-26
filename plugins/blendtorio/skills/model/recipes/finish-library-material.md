---
name: finish/library-material
kind: finish
status: candidate
intents: weathered model, finish a model, rust verdigris soot heat tint together, tone finding, review tone miss, hot_saturated, p5, p95, median too high, model too bright, model too dark, washed out, muddy, apply a material, library material, set up materials, texture a model, shader setup, wear sources, place wear, weathering setup, finish roles, worn finish, material per part, how to weather a new model, SRC empty, forge_strength, anchor objects
impl: forge/bl/materials/__init__.py
exemplar: tests/fixtures/materials_placement_scene.py
last_verified: 2026-10-19 (against forge/bl/materials/__init__.py get, wear.py wear_sources, anchor_objects and set_part_offsets, roles.py assign, the placement fixture, and forge/bl/look.py chamber on the finish-boiler and finish-tank test builds)
summary: The steps every finish recipe builds on: roles, one library material per role, anchors at rest, cause empties, then wear_sources.
---

# Library material and wear sources

WHAT
: Put a library material on every rendered part and tell its shader group where
  each cause of wear is. The group then places every layer itself; a build never
  paints wear.

APPLIES WHEN
: Any new model rendered through Forge, before any of the effect recipes:
  [edge wear](finish-edge-wear.md), [tarnish](finish-tarnish.md),
  [grime and dust](finish-grime-and-dust.md), [rust](finish-rust.md),
  [water](finish-water.md), [verdigris and carbonate](finish-verdigris.md),
  [soot](finish-soot.md), [heat tint](finish-heat-tint.md).

DO NOT APPLY
: A build already on the legacy `FORGE_WornMetal` or `FORGE_WornTimber` groups
  (`forge.bl.mat.worn_metal`): follow
  [technique/machine-grime](technique-machine-grime.md). Emission-only effects,
  smoke and glow: [glow-and-emissive.md](../../forge/references/glow-and-emissive.md).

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
  override the same key the same way, add a library material instead.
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
- Parts that move over the loop need their finish baked at rest:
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

## Judge the look through the build

The model lives in a Forge build: `forge new <build> --project <project>
--tiles <W>x<D>` writes the bundle, its standard-scene master and the
project's tone band.

1. Before the first review, replace `construction_parts` in
   `<bundle>/review.json` with one entry per part, `{"id", "kind": "solid",
   "manufacture", "objects": [names]}`, covering every rendered mesh. The
   scaffold's placeholder names an object `Body`, and review stops on it
   before rendering.
2. Build the candidate from the bundle master, which carries the camera, sun
   and ground the review uses, with a script that adds the geometry, runs the
   steps above and saves under another name:
   `blender -b <bundle>/<build>.blend --python build.py -- <bundle>/candidate.blend`,
   the script ending in `bpy.ops.wm.save_as_mainfile(filepath=...)`. Never save
   over the master. Rerun the script for every iteration.
3. Before saving, light and grade it with the chamber look:
   `look.chamber(bpy.context.scene, entities.load("<build>").SPEC, distance=0.5, exposure=0.0)`
   (`from forge import entities`, `from forge.bl import look`), and declare
   `source_lighting="preserve"` and `source_compositor_passes=("base",)` in
   `builds/<build>.py`. Its cyan fill opposite the warm sun is what makes copper
   read orange and steel cool grey. Under the rig's lights alone the same copper
   reads brown: on the test boiler the copper's 90th-percentile saturation went
   from 0.64 to 0.73. Set `exposure` from the tone rows ([Reading the tone table](#reading-the-tone-table));
   [body-grade.md](../../forge/references/body-grade.md) gives the rest.
4. Run `forge review <build> --source <bundle>/candidate.blend`. It renders
   through the shipping camera, lights and colour management and reports every
   mechanical finding at once; it prints only the tone rows that miss
   (`tone fixed: ...`). The full table, with the passing rows and the vanilla
   rows the band was sampled from, is in `<output>/review-logs/<id>.log`.
5. Look at `<output>/<build>/review/<packet>/raw/<build>/base/0000.png` and
   `close.png`. They are 64 px per tile and the game shows 32, so judge a 2x
   Lanczos downsample over mid grey; the review writes its own game-size and
   vanilla images only when no check fails.

Never judge a finish on a render you lit yourself: a sun and grey world under
Blender's Standard view, with no look, flattens any material. The same boiler
measured median 158 and saturation 0.14 that way, and median 59 and saturation
0.33 through the review render.

Review once with the roles' plain materials and no sources, then after each
effect, changing one thing per iteration: the tone rows pull against each
other.

### Reading the tone table

| Miss | Cause | Fix |
|---|---|---|
| `hot_saturated` high | bright orange copper or brass. The chamber look raises it most on a large sun-facing copper top: a test tank's dome went from 0.026 to 0.068 | more `tarnish` on the material covering most surface, or less `edge_polish` ([finish/tarnish](finish-tarnish.md)). On a lit top, `dust` too: the tank's dome needed `dust` 0.7, since tarnish alone left bare patches the grade's height dodge lifts |
| `p95` low | lit tops too dark; up-facing rails and caps give the brightest pixels | less tarnish on the tops, a paler material on caps and rails |
| `p95` high | a bare lit top or polished edge | more tarnish or dust on that top |
| `p5` high | nothing near black: vertical faces get only fill light, about luma 12 to 16 even at black albedo | `weather` on low parts (Value before wear), a recessed opening with a `steel-blackened` back plate |
| `median` | the whole body | the chamber look's `exposure` while `p95` has room; then the material on the largest visible area, by `tone` and `tarnish` |

### An effect must read

A mask can pass its thresholds and still not show: brown rust runs on brown
tarnished steel, beige dust on pale iron. Review the same candidate with the
effect off (its key 0, or its source removed) and compare the two
`base/0000.png` at game size:

```python
import numpy as np
from PIL import Image

def game(p):
    im = Image.open(p).convert("RGBA")
    return np.asarray(im.resize((im.width // 4, im.height // 4), Image.LANCZOS), float)

on, off = game(with_effect), game(without_effect)
changed = int(((np.abs(on - off)[..., :3].max(-1) > 12) & (on[..., 3] > 8)).sum())
```

Under about 50 changed pixels on a 3 x 3 building the effect does not read.
Raise its contrast against the body before raising its amount: less `tarnish`
under it, more `weather` or `dust`, an effect colour away from the body's.

## Seeing a mask

Every family group outputs `Shader` plus one float per mask, which the schema's
`masks` lists; the output's name is the mask title-cased (`runs` is `Runs`).
To check that a layer landed, in a disposable copy or a run that saves nothing:

1. In each material, wire up to three mask outputs into a Combine Color node,
   its result into an Emission, and the Emission into the Material Output, as
   `render_masks` in `tests/fixtures/materials_placement_scene.py` does.
2. Render Cycles to a 32-bit OpenEXR under the Raw view, transparent film, no
   denoising, about 24 to 32 samples.
3. Sample world points you chose on the surface: project each with
   `bpy_extras.object_utils.world_to_camera_view`, skip a point that a
   `scene.ray_cast` from the camera shows is hidden behind something else, and
   average a 3 x 3 pixel patch, as the fixture does. Use a camera close enough
   that a small part spans tens of pixels, and hide `FORGE_Ground`
   (`hide_render`) so it does not fill the frame.
4. Average many points: a streaky mask (drip, runs) needs at least 300 pixels
   across the region, or the mean depends on where the points fell.

Thresholds in the effect recipes are these patch means. Never
add `wear_<mask>` AOVs to a saved candidate: the finish check counts them as a
world read the rest bake does not replace.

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
  material of its own ([modelling-materials.md](../../forge/references/modelling-materials.md),
  A coating is a PATCH).

VERIFY
: The look: `forge review` reports no `tone` finding, or each one left is named
  with its reason (a height miss is form, not finish). In the review frame each
  role reads as its own part at game size, and the wear the brief asks for is
  visible where its cause is (An effect must read). `forge diag context
  <build>` needs a `forge run` receipt, which builds the master, not a review
  candidate; until then compare the vanilla rows in the review log.
: `roles.assign` returns no `unmatched` part, and the `finish-roles` gate passes:
  it fails a rendered part with no role, including one added after the roles
  were assigned. Each effect recipe's VERIFY names the mask to render and where it
  must and must not appear. After `forge run`, judge the shipped frame at game
  size beside vanilla with `forge diag context <build>`
  ([wear-by-cause.md](../../forge/references/wear-by-cause.md), Checking it).

PROMOTE
: To `canonical` once a production build is authored on library materials
  through these steps and passes review.

---
name: finish/grime-and-dust
kind: finish
status: candidate
intents: grime, dirt, dust, dusty tops, grime in corners, cavity grime, ambient occlusion dirt, dirty base, splash, mud splash, rim grime, settled soot, dirt film, packed grime, tar on timber, building too clean, cleaner than vanilla, clean machined part
impl: forge/bl/materials/metal.py
exemplar: tests/fixtures/materials_placement_scene.py
last_verified: 2026-10-19 (against metal.py cavity, rim, dirt, dust terms and weather_fields/grime_deposits/grime_ground in wear.py, schema keys, and the placement test rows cavity_grime, rim_grime, splash, dust, ambient_soot, tar)
summary: Geometry-placed dirt: cavity, lower-edge rim, ground splash, dust and settled soot on tops, packed grime and the darkening toward the ground.
---

# Grime and dust

WHAT
: The dirt that lands where air, gravity and the ground put it: packed into
  hollows, settled on tops, splashed up the base and banked against lower
  edges. With it every Forge metal matches the dirt level of vanilla 2.0
  machines.

APPLIES WHEN
: Every rendered part. On metal it is always on; the other families take the
  rows in the table below.

DO NOT APPLY
: A part matched to a vanilla neighbour (`weather=0`). Emissive faces.

## PREFERRED METHOD

Set up the part as in [finish/library-material](finish-library-material.md).
Grime needs no source; the shape and the ground place it.

| Layer (mask) | Placed by | Keys | Families |
|---|---|---|---|
| cavity (`cavity`) | ambient occlusion within 0.25 m | `cavity`, `cavity_shade` (masonry `cavity_color`) | all but glass, emissive |
| rim (`rim`) | wide bevel along lower edges, tipping down | `rim`, `rim_shade`, `rim_radius` | metal |
| splash (`dirt`) | world height below the dirt height | `dirt`, `dirt_color`, `dirt_height` (brick `splash`, `splash_height`) | metal, timber, brick |
| dust (`dust`) | up-facing faces: ramps in from normal Z 0.55 to 0.9, full above | `dust`, `dust_color` | metal, timber |
| settled soot (`settled`) | up-facing faces: ramps in from normal Z 0.45 to 0.9, full above | `grime`, `weather` | metal |
| packed grime, dirt film, splash below 1.5 m, darker toward the ground below 1.9 m (value times `1 - 0.7 x weather` at Z 0) | occlusion, height | `grime`, `grime_color`, `weather` | metal (no mask) |
| tar (`tar`) | below the tar height | `tar`, `tar_color`, `tar_height` | timber |

```python
from forge.bl import materials

base = materials.get("iron-rusted", "MY_PlinthIron", dirt=0.9, dirt_height=1.2)
cab = materials.get("steel-dark", "MY_Cab")
for ob in machined_parts:
    ob["forge_clean"] = 0.85     # wiped: no runs, film or settled soot, half the packed grime
```

- Model what grime collects in: seams, recesses, inside corners, ledges. A flat
  box has no cavity, so it carries only dust and splash.
- Heights are world Z. Build on the ground plane (Z 0 at the foot), or the
  splash and the ground darkening land at the wrong height.
- `weather` scales packed grime, runs, settled soot and the ground stage on
  metal, not cavity, rim, dirt or dust. Use `weather` 0 for a vanilla-matched
  part and the single keys to tune the rest.
- `forge_clean` (0 to 1) is an object property only; a machined or wiped part
  takes it. Turning parts that swap places over the loop also take `Per Part`
  0, which is set by the legacy group only
  ([technique/machine-grime](technique-machine-grime.md)).

REUSABLE IMPL
: `forge/bl/materials/metal.py` (cavity, rim, dirt, dust),
  `forge/bl/materials/wear.py` (`weather_fields`, `grime_deposits`,
  `grime_ground`), `timber.py` and `brick.py` for their rows.

LOCAL EXEMPLAR
: `tests/fixtures/materials_placement_scene.py`: the cap on the block's top
  makes the concave `corner`; `low` and `high` sample splash; `rim_low`,
  `rim_high` and `rim_top` sample the rim band. A test scene, not an API.
  A contact chamber's weathering pass is production prior art on the legacy
  group.

AVOID BY DEFAULT
: A global dirt colour or darker `bare` value instead of placed grime. It
  dulls the parts that should stay bright with the ones that should not.
: Accepting a building that reads clean beside vanilla; review fails a worn
  metal with no grime layer (`grime_check`).

EXCEPTIONS
: Interior faces never seen at game size can keep the defaults; there is no
  need to tune grime the camera cannot see.

VERIFY
: Render the masks (see [finish/library-material](finish-library-material.md),
  Seeing a mask). From `tests/test_materials_placement.py`: `cavity` at least
  0.2 in a concave corner and at most 0.02 on an open top; `rim` at least 0.1
  on a lower edge and at most 0.02 on an upper edge or a top's border; `dirt`
  at least 0.1 near the ground and at most 0.02 high up; on an open top `dust`
  at least 0.02 and `settled` at least 0.1, and on a vertical face at most
  0.005 and 0.01 (default materials read about 0.13 and 0.23 on a flat top);
  `tar` low on timber only. Dust reads only against a darker top: on a pale
  material raise `dust` to 0.6 or more, or darken the top.
: Then rerun the look check in
  [finish/library-material](finish-library-material.md), VERIFY: the effect
  must read in the review frame (An effect must read) without pushing the tone
  band out.

PROMOTE
: To `canonical` after a production build is weathered through these keys and
  passes review.

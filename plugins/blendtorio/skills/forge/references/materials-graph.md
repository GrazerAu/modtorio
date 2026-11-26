# Material graphs: the family shader groups

How the library's shader groups are built and wired, for extending, debugging or tuning a
material. How a build applies wear is [wear-by-cause.md](wear-by-cause.md). The code is in
[forge/bl/materials/](../../../forge/bl/materials/), the shared primitives in
[wear.py](../../../forge/bl/materials/wear.py).

## Architecture

- Each family has one node group, `FORGE_<Family>`, such as `FORGE_Metal` or `FORGE_Timber`. Its
  module's `build()` makes it; `materials.group(family)` reuses it while it carries its
  `forge_family` tag. A rebuild keeps the interface (`wear.interface`), so materials on the group
  keep their links and values.
- A library material is one Group node on its group, a Material Output and one AOV Output per
  mask. Looks differ only in socket values, which `forge.materials.sockets` takes from
  `forge/materials/<id>.toml` and the schema's defaults. Glass's `finish_material` renders both
  faces; emissive's adds an Emission node summed with the group's shader.
- `materials.get(id, name, **overrides)` takes schema keys inline and needs a `name`, so the look
  is its own material on the same group.
- Metal and timber declare their sockets in module tables (`WORN_INPUTS`, `GRIME_INPUTS`,
  `INPUTS`); the other families build theirs from the schema (`family.start`), plus `Soot Field`.
- The legacy `FORGE_WornMetal` and `FORGE_WornTimber` are built by the same `forge.bl.materials.metal.build` and
  `forge.bl.materials.timber.build` through `mat.worn_metal_group` and `mat.worn_timber_group`. They carry no
  `forge_family` tag, keep rim grime round every border and take drip shelter from AO looking up.
  Legacy metal outputs nine masks, without dust, runs and settled; legacy timber has the grain
  image and no source soot. Presets:
  [technique/machine-grime](../../model/recipes/technique-machine-grime.md).

## FORGE_Metal, stage by stage

Colour runs down the list, one Mix node per layer.

```
1  inputs          Bare Color times tone: Tone, forge_tone_offset, drift noise, Centre Lift
2  wear_basis      anchored position, Bevel normal, wide Bevel, AO cavity, ray shelter,
                   up, side, height, drop below forge_top
3  base layers     tarnish     MIX       Tarnish and Tarnish Dark Color by oxide noise
                   heat tint   MIX       Heat Color
                   rim grime   MULTIPLY  Rim Shade
                   edge        MIX       Edge Color, mask times Edge Polish
4  deposits        patina (verdigris or carbonate by its colour), cavity (MULTIPLY,
                   Cavity Shade), drip, source soot, dirt, dust
5  weather_fields  per-part noise offset, forge_clean, crevice and corner AO
6  grime_runs      rust runs, then soot runs on their own lines
7  grime_deposits  packed grime, dirt film, settled soot, splash below 1.5 m
8  grime_ground    Hue/Saturation: darker bases below 1.9 m, lift above 2 m
9  BSDF            Base Color, Roughness, Metallic from the chains; Normal is a Bump
                   of the Dents noise over the Bevel normal
10 outputs         Shader and twelve masks, each written to a wear_<mask> AOV
```

Heat tint lies directly over tarnish, so every later layer covers it. `Weather` scales stages 6
to 8, not 3 and 4.

## How each mask is made

| Mask | Made from | Amount |
|---|---|---|
| `edge` | Bevel normal against the shading normal, remapped 0.003 to 0.04, as nicks; scuffs where the wide Bevel deviates 0.05 to 0.18 | noise chips; the colour layer takes it times Edge Polish |
| `rim` | wide Bevel (Rim Radius) border band times `rim_low`, the wide normal tipping down, times `side` | Rim; tarnish takes the whole band |
| `cavity` | AO at 0.25, remapped 0.92 to 0.45 | Cavity |
| `tarnish` | Tarnish plus `forge_tarnish_offset` over oxide and mottle noise, plus 0.35 cavity and 0.25 border, minus 0.7 edge | clamped |
| `heat` | Heat Field | Heat |
| `patina` | the maximum of crevice fill (AO 0.16), spill below `forge_top` on wet side faces, weep under the ray shelter and a sweat sheet; times 1 minus Heat Field and 1 minus edge | Patina, Sweat, the fields, the offsets |
| `drip` | ray shelter: a Raycast up 0.5 m from 4 mm off the face that meets something other than the face within 5 cm, fading with the gap; times a vertical streak and `side` | Drip |
| `soot` | Soot Field | Soot, at most 1; up to 60% less on rubbed edges |
| `dirt` | world height below Dirt Height | Dirt; as soot on edges |
| `dust` | normal Z 0.55 to 0.9 | Dust |
| `runs` | a Raycast up 1.9 m finds the lip, and a 3.5 cm ray back toward the face confirms the face reaches it; some runs start at `forge_top`; side faces only | Runs times Weather |
| `settled` | normal Z 0.45 to 0.9 | Grime times Weather |

`forge_clean` removes runs and settled soot, and Per Part 0 removes runs. Soot runs, packed
grime, the dirt film, the grime splash and the ground stage have no mask. `wear_sources()` makes
each `SRC_<KIND>_*` empty a Texture Coordinate node on that object: 1 minus a smoothstep of its
Object length from 0.5 to 1, times `forge_strength`, the maximum per kind. Each material's Group
node on `FORGE_WearSources` feeds its `<Kind> Field` inputs: all five on metal, Soot on the rest.

## Stacking and the metallic rule

`wear.stack` mixes `(mask, colour, roughness, metallic)` rows bottom to top. A MULTIPLY row
shades what is beneath and leaves metallic alone.

| Layer | Roughness | Metallic |
|---|---|---|
| tarnish | Tarnish Roughness | Tarnish Metallic |
| heat tint | 0.55 | 1 |
| rim grime, cavity | 0.80 | unchanged |
| edge | Bare Roughness less 0.22 times Edge Polish, at least 0.25 | 1 |
| patina, drip, soot, dirt, dust | 0.82, 0.45, 0.95, 0.90, 0.90 | 0 |
| runs, packed grime, settled soot, splash | 0.85 to 0.95 | 0 |
| dirt film | plus 0.22 times the film | times 1 minus 0.3 times the film |

Films stay metallic and deposits go to 0. `Tarnish Metallic` defaults to 1 and stays 1 on
copper and brass; lead, iron and steel set it to 0, so their thick oxide is a deposit.

## Per-part data the graphs read

| Data | Written by | Read by |
|---|---|---|
| `forge_anchor` | `anchor_objects` | every family: noise samples Object coordinates plus the anchor |
| `forge_top` | `anchor_objects` | metal patina spill and runs from the top edge |
| `forge_tone_offset` | object property or `set_part_offsets` | metal tone, timber value |
| `forge_tarnish_offset`, `forge_patina_offset`, `forge_sweat_offset` | the same | metal |
| `forge_weather_offset` | the same | timber weathering |
| `forge_clean` | object property only | metal grime layer |
| `forge_island` | `island_ids`, a FACE attribute | timber plank |
| Object Info Random | Blender | timber plank, masonry block, fibre piece, metal grime offset times Per Part |

An offset is the sum of its OBJECT and GEOMETRY attributes, so `set_part_offsets` may write
either. `forge_clean` reads the object property alone. `Per Part` is a group socket the
schema does not name, so a library material always has it at 1.

## The wear AOVs

`wear.group_material` feeds each `wear_<mask>` AOV Output from the group output of that name. A
view layer receives one only after a VALUE AOV of that name is added to `view_layer.aovs`. The
engine adds none and no tool or gate reads them; `tests/test_materials_families.py` checks each
mask has its AOV. The finish check (`forge/bl/finish.py`) counts a received AOV that reads world
data as a shader path the rest bake does not replace, so add them only in a disposable copy.

To see the masks, add the AOVs in a disposable copy, render with Cycles and read each pass, or
wire a group output to an Emission under the Raw view, as
`tests/fixtures/materials_placement_scene.py` does. No `forge diag` tool renders masks.

## Other families

| Family | Masks | How it differs from metal |
|---|---|---|
| timber | edge, cavity, tar, drip, dirt, dust, soot | Brown Color toward Grey Color per plank. No films, heat, patina or grime layer; metallic 0. Tar below Tar Height. The Bevel normal feeds the BSDF unbumped; Specular 0.35 |
| masonry | edge, cavity, soot | Voronoi cell tone, a tone per block. Cavity covers with the joint colour instead of multiplying; edge lightens toward Pale Color |
| brick | cavity, dirt, drip, soot | A Brick Texture bond, on the UV map at UV Bond 1. Splash (`dirt`) rises to Splash Height and favours the mortar; drip uses the ray shelter. No edge mask |
| ceramic | cavity, soot | Mottle, crazing and chips are look keys |
| plaster | cavity, soot | Limewash and patches are look keys; Wash 0 is bare render. Cavity mixes toward Deep times Base Color |
| fibre | cavity, soot | Fine grain and a tone per piece |
| glass | smudge, soot | Smudge noise adds up to Smudge to roughness; soot lowers Transmission Weight. The `smudge` output is the raw noise, not scaled by Smudge |
| emissive | soot | The group is the cold surface; the material's Emission node is the light |

Their soot is `wear.source_soot`, metal's without the rubbed-edge term; their layers are in
`forge/materials/schema/<family>.toml`.

## The metal library

All nine are `status = "draft"`, their values lifted from the contact chamber's
`authoring/cc_parts.py` (lead also from `mat.LEAD_WORN`). The owner rejected swatch acceptance
on 2026-10-17 (commit 5f9410f), so every `tone_band` is `[]` and no tone bands exist. Colours are linear; the number after a patina
colour is its amount.

| Id | Bare; edge | Tarnish | Patina, runs | Roughness; other |
|---|---|---|---|---|
| lead | grey 0.15; 0.34 | 1.0 grey, metallic 0 | pale carbonate 0.35, none | 0.65; Dents 0.8 |
| copper | 0.56, 0.19, 0.06; 0.95, 0.52, 0.30 | 0.75 red-brown, metallic 1 | teal 0.35, verdigris | 0.52 |
| iron-pale | 0.27, 0.235, 0.20 at Tone 1.15; 0.74 | 1.05 orange-brown, metallic 0 | rust brown 0.8, rust | 0.55; Mottle 0.85 |
| iron-rusted | grey 0.20 at Tone 1.45; 0.40 | 1.3, rough 0.92, metallic 0 | rust brown 0.6, rust | 0.70; Dents 0.8 |
| steel-dark | 0.11 at Tone 1.5; 0.40 | 0.95, metallic 0 | rust brown 0.7, rust | 0.50 |
| steel-polished | 0.24; 0.40 | 0.35, metallic 0; Edge Polish 1.0 | rust brown 0.7, rust | 0.24 |
| steel-blackened | 0.05 at Tone 1.15; 0.32 | 0.9, rough 0.9, metallic 0 | rust brown 0.7, rust | 0.58; Dents 0.8 |
| brass | 0.36, 0.235, 0.045; 0.74, 0.58, 0.28 | 1.15, metallic 1 | olive 0.25, verdigris | 0.45 |
| brass-old | as brass | 1.2 darker, metallic 1 | olive 0.45, verdigris | 0.52 |

On iron and steel the patina colour is a rust brown, so the water-placed patina reads as wet rust.

## Changing a group safely

- `forge.bl.mat` re-exports `metal.py`, `timber.py` and `wear.py` names and builds the legacy
  groups with that code, and approved builds on them keep their graphs node for node. Put a
  family-only change behind the switches (`family`, `shelter`, `grime`, `masks` in `forge.bl.materials.metal.build`;
  `legacy` in `forge.bl.materials.timber.build`) and compare node and link dumps of both legacy groups before and
  after; no test compares them. The render fingerprint hashes imported modules, so the edit
  re-renders every build that imports `forge.bl.mat`.
- A socket new to a group reads 0 on materials already on it; `forge.bl.materials.metal.build` back-fills only the
  grime inputs. A library key also needs its schema row.
- A new mask needs its schema `masks` and `layers` rows, a group output and a `LAYERS` row in
  `tests/test_materials_placement.py`, or an `UNSAMPLED` entry with the reason.
- Run `tests/test_materials_placement.py`, `tests/test_materials_families.py` (interface,
  values, AOVs, sources, overrides) and `tests/test_materials_schema.py` (files and
  socket mapping, no Blender). Capability C3's `acceptance` in `forge/capabilities.toml` runs
  them with the other material tests.
- `mat.grime_check` fails a worn metal whose shader reaches no Raycast node, so a metal group
  keeps the grime layer's rays.

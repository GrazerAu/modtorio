# Asset library — materials (`forge/bl/mat.py`)

## Materials — `forge/bl/mat.py`

### Choose an existing treatment

| Surface | Existing route and options |
|---|---|
| Timber and planks | `pbr`/`pbr_uv` with a timber set chosen under [image-textures.md](image-textures.md) § When; the library already holds `rough_wood` and `worn_planks`. Per-member UV direction/scale, palette and roughness retargeting: [image-textures.md](image-textures.md). Procedural alternatives are below. |
| Brick and stone | Red fired brick is `firebrick`, so every brick building shares one bond and shader. Other masonry: `stone_brick`/`rubble_stone`; course scale, mortar and variation. Add process-appropriate soot, chips or deposits while retaining readable courses. |
| Copper, lead and iron | `worn_metal` on `FORGE_WornMetal`, which carries the shared grime layer ([technique/machine-grime](../../model/recipes/technique-machine-grime.md)); presets and wear inputs in [mat.py](../../../forge/bl/mat.py). Age each material appropriately rather than rusting every metal. |

Texture provenance, `<content>/textures/ATTRIBUTION.md`, includes unused
and rejected sets; availability is not approval. Approved photo-texture exemplars
and application recipes are linked in [image-textures.md](image-textures.md).

After visual approval, record reusable parameters and a reproducible canonical
preview reference beside the owning recipe/build. Mark candidates unapproved;
retain a short before/after correction only when it prevents a recurring failure.
Promote materials or supported assemblies under the growth rule above, retaining
support/contact requirements with the generator. Do not duplicate the catalogue.

| Function | For |
|---|---|
| `rubble_stone(name, colour, scale=, variation=)` | anything piled or dry-laid; `scale` is **cells per tile**. **It is the one material here that does not call `matte()`** — it returns with Principled's default 0.5 specular, a 4% white sheen over the whole surface, which is exactly the failure `matte`'s own docstring measures. `matte(m, 0.07)` it at the call site after building. Do **not** fix this by changing the default: every building already shipped off `rubble_stone` was toned against the sheen and would re-tone silently. Also keep `variation` near 0.20 — 0.36 reads as camouflage patches rather than as courses |
| `stone_brick(name, colour, scale=)` | regular masonry courses only |
| `firebrick(name, width=, shade=, pale=, lower_dirt=, soot_origin=)` | red wall brick, or cream (`pale`) for copings and arch rings, calibrated on the rotary kiln. The bond is `width` by 0.18 tiles on the mesh's UVs, so lay UVs in tiles with courses registered to the masonry's datums (a project `_shared` helper for walls); object coordinates drive firing variation, dirt and soot. The docstring lists the drum and runoff levers |
| `timber(name, colour, along=, grain=)` | sawn timber; `along` names the member's long axis. **Check its `grain` against the sheet's shipped px before using it** — at `grain=38` on a 32 px/tile sheet the grain is 0.84 px and ships as mush |
| `palm_boards(name, colour, board=, variation=, seam=, grain=, along=)` | restrained matte boarding, and the replacement for `timber` on a low-density sheet. **The board is the feature, not the grain**: a plank pitch in tiles (default 0.158 = 5 shipped px), a deterministic per-board value shift, one seam groove with real relief, grain at 9 cells/tile, and no silvering speckle or saw hatching. *Fewer, bigger, deeper* — `references/modelling-materials.md § Texture has a frequency ceiling` |
| `canal_ceramic(name, variant, coords=, crest_z=, bed_z=, bed_wet=)` | worn fired clay: mottle, masked crazing, chips, grit roughness, two-scale relief. `variant` is a treatment dict from the calling build's own variant table, **passed in rather than named here**, so a second entity wearing "the same texture as the canal" samples the canal's albedos, cracks and wear instead of restating them. `coords` defaults to plain Object coordinates; the belt passes its tile-periodic wrap, which a building must not, because the wrap spends the z variation vertical faces need |
| `wood_grain(name, colour, late_color=, axis=, curved=, end_grain=, rings=, tilt_deg=, segments=, bark=)` | **real directional grain — the growth lines run along the member.** Replaced `felloe_boards` and `log_timber` on 2026-08-09; both drew grain from an *isotropic* noise, which has no direction and reads as dirt on timber. Grain is a function of the **cross-section only**: take the two coordinates across the section and build every feature from those, and the result is automatically constant *along* the member, which is what a grain line is. **`axis` may be a named axis OR an arbitrary 3-vector, and on real geometry it usually has to be the vector** — a member is only axis-aligned if someone modelled it that way. The noria's spoke arms run at **28.1 degrees off object Y**, so `axis="y"` laid the grain diagonally across every arm. Measure the arm's long axis by PCA over one island and pass it; do **not** read it off the object's bounding box, which for a two-armed spoke is the box around a vee and points nowhere useful. The same measurement caught a second wrong axis on the paddles that nobody had reported. `curved=False` — `axis` is the member's length, `(a,b)` the two perpendiculars: spokes, beams, logs. `curved=True` — `axis` is an axis of *revolution*, `a` the radius about it: the grain follows the **arc** of a rim, hoop or felloe. `tilt_deg` (~28) leans the grain across the section so it shows on every face; at 0 it vanishes on one pair. `end_grain` gives concentric rings on faces whose normal runs along `axis` — a log, not a board. `segments` (curved only) adds the radial felloe joint and **must divide the part's rotational fold** or the seams do not close over the loop. `bark` roughens and darkens the barrel. Per-object tone off `Object Info > Random`, so eight spokes on one material are eight pieces of timber. **Derive `rings` from the measured section, never by eye** — `rings = lines / swing` where `swing = a*cos(tilt) + b*sin(tilt)`, targeting 7-9 lines; guessing it put 31 lines across a paddle (sub-pixel mush) and 2 across a rim band (no grain) in the same pass || `waterline(mat, level=, soak=, wet=, saturate=, band=, band_below=)` | wraps a finished material and darkens it below a **world** height, with an optional algae band at the line. **The one world-space material in this module, and that is the point**: on a turning wheel the wet arc must stay at the bottom of the circle while the timber moves through it, which is what makes rotation read in a single still frame. Object coordinates here give a wet patch that rotates with the rim — a stain painted on the wheel. `band` defaults to **0 and must stay there on anything that moves**: algae is a spatial feature and a moving part smears it into a grey ring. Touches no specular — wet stone wants gloss, and a hard sun glint on water is a common house-style failure. **`moss=` is the splash-zone growth and is not the same feature as `band=`**: `band` is algae, a flat stripe of colour that permanently submerged stone grows; `moss` lives *above* the water, gets a ragged top edge, prefers shade (off AO, not pointiness), and carries its own Bump and `moss_rough` so it is not a decal. Put `moss_level` **above the height the engine draws its water tile at** — everything below is covered by the tile in game, so a band on the true line spends its pixels underneath the water. The coverage threshold sweeps 0.28→0.92 across `moss_rise` and **must stay inside the noise's own distribution** (~0.34–0.66 raw, so the clump field is stretched to 0..1 first); a threshold under it renders 100% coverage as a lawn, over it as scratched hairs. `moss_patch` biases that threshold rather than multiplying the mask — multiplying drags every pixel to half coverage and dissolves the islands into a wash. Author the colour with G/R around **5**, not the ~3 a moss swatch wants: coverage never exceeds ~60% by design, so the substrate's warmth is always mixed in. `trail=` adds runoff streaks descending from `trail_from`, the lip a structure constantly spills over |
| `metal(name, colour, roughness=, grime=, wear=)` | a worn metal in a legacy procedural build; it has no grime layer, so a new building uses `worn_metal` |
| `ember(name, colour=, strength=, coal_color=)` | glows lit, dark cold — use for anything that should be off when idle |
| `emissive(name, colour, strength)` | always-lit only |
| `pulse(mat, frames, base=, amp=, phase=)` | seamless looping emission |

A material's colours belong to its file in `forge/materials/`; `mat.py` keeps only the
defaults of its functions and `COPPER` and `RADIUM`, which builds still import.

## Planned, not yet built

Candidates for promotion review when a second build needs them:

- `masonry.buttress`, `masonry.corbel_opening`, `masonry.rubble_fill`
- `timber.truss`, `timber.ladder`, `timber.door`, `timber.hoarding`
- `metal.chain`, `metal.bracket`, `metal.riveted_plate`
- `mech` — flywheel, shaft, bearing, spring coil, escapement (promote `spur_gear`
  out of `bm` when this exists)
- `vessel` — pot, retort, flue, hopper, tuyere

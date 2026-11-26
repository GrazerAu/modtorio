# Wear by cause: grime, dust, rust, soot, heat, water

A library material carries its wear inside its family's shader group: `FORGE_Metal`,
`FORGE_Timber` and the other families in `forge/bl/materials/`. A build does not paint wear. It
says what each part is made of and where the causes are, and the group places every layer from
that. Each layer exists only because something physical puts it there; the layers, their causes
and the families that take them are listed in `forge/materials/schema/layers.toml`. How each
group is built and wired is [materials-graph.md](materials-graph.md).

Builds on the older `FORGE_WornMetal` group follow
[technique/machine-grime](../../model/recipes/technique-machine-grime.md) instead.

## What places each layer

Two things place wear, and noise is never one of them. Noise only breaks the edge of a mask.

| Placed by | Layers | What the build does |
|---|---|---|
| The geometry | edge wear, cavity grime, rim grime, dust, splash, drip runs, rust runs, tarnish, ambient soot, carbonate, tar | Nothing beyond modelling real lips, seams and edges. A lip run starts under a lip a ray finds, so a face with no lip above it gets none; a short run can also start at the part's own top edge ([finish/rust](../../model/recipes/finish-rust.md)). |
| A wear source | source soot (`SOOT`), heat tint (`HEAT`), verdigris (`PATINA`, `LEAK`, `SWEAT`) | Places an `SRC_<KIND>_<name>` empty where the cause is. |

No stain, smear or deposit ends on a straight line. Its mask falls to nothing across a set width
and noise breaks that fall. A hard threshold, a clamped coordinate or a face boundary that cuts it
draws a ruled edge, which reads at game size. A coating's flake line is sharp but still wanders
([modelling-materials.md](modelling-materials.md), A coating is a PATCH). Ground clutter is fitted
inside the footprint, never clamped onto its side: `forge.bl.parts.ground.deposit(limit=)` refuses
a deposit that crosses it.

Dust or fines caked onto a moving part is a coat that turns with it: `forge.bl.parts.coat.shell_on`
offsets the part's mesh past the holdout-ties distance, and `coat.cover_alpha` feeds the cover
into the Principled BSDF's own Alpha. Never mix the look with a Transparent BSDF: the
finish-certified gate then traces every input of the surface, counts the look's Bevel and Bump
on the normal as world reads and refuses the part.

Each effect has a finish recipe: its cause, the keys and sources that control it, a worked
example and the mask that proves it. Find one with `forge find --recipes search "<effect>"`.

| Effect | Recipe |
|---|---|
| Setup every effect needs: roles, library materials, anchors, source empties | [finish/library-material](../../model/recipes/finish-library-material.md) |
| Edge wear | [finish/edge-wear](../../model/recipes/finish-edge-wear.md) |
| Tarnish | [finish/tarnish](../../model/recipes/finish-tarnish.md) |
| Cavity, rim, splash, dust, settled soot, tar | [finish/grime-and-dust](../../model/recipes/finish-grime-and-dust.md) |
| Rust | [finish/rust](../../model/recipes/finish-rust.md) |
| Drip runs, leaks, sweat | [finish/water](../../model/recipes/finish-water.md) |
| Verdigris and carbonate | [finish/verdigris](../../model/recipes/finish-verdigris.md) |
| Source soot | [finish/soot](../../model/recipes/finish-soot.md) |
| Heat tint and drying | [finish/heat-tint](../../model/recipes/finish-heat-tint.md) |

Bare metal is metallic 1. Heat tint and a thin tarnish are films and stay metallic. A thick
tarnish, which lead, iron and steel set with `tarnish_metallic = 0`, and patina, grime, runoff,
soot, dirt and dust are deposits and are metallic 0.

## Steps in a build

Follow [finish/library-material](../../model/recipes/finish-library-material.md), then the
recipe for each effect the brief asks for. Step neighbouring parts apart in value before adding
any wear ([modelling-materials.md](modelling-materials.md), Weather a machine by part and by
cause), and hold every feature under the frequency ceiling: a stain or run under about two
shipped pixels wide is lost.

## Paint and coatings

Paint is a coating patch, never a wear layer, so no family group has a paint mask or input. A
painted part keeps its finish role and the library material of the body under the paint, and the
build authors the paint as a patch mask over that body, as
[modelling-materials.md](modelling-materials.md), A coating is a PATCH, never a second base
colour, sets out. Setting a material's `bare` or `base` to the paint colour is the second base
colour that rule forbids. Plaster's limewash, its `wash` keys, is the library's one built-in
coating.

## Checking it

- At the finish checkpoint, render the saved candidate at shipping resolution and game size
  beside the brief's vanilla peers with `forge diag context <build>`. For the wear requested by
  the brief, keep a matching wear-disabled image from a disposable copy. Change only those
  layers' amounts for that comparison. Keep the source, camera, lights, crop and reduction fixed.
  Never save diagnostic changes over the candidate or master.
- Identify the expected wear regions and inspect the final reduced pixels. Fine noise that
  disappears at game size cannot establish readable wear. Compare local placement and material
  identity before adjusting global tone. Restore the checkpoint after diagnostics and verify
  the shipping render uses the finished materials.
- When a requested layer is missing or ineffective, inspect its mask and shader connection in
  a disposable diagnostic render. Distinguish an absent connection or zero mask from wear that
  exists but is too weak or fine to read. Correct the source cause. Do not require every metal
  to rust or use a global dirt percentage as acceptance.
- A change to a family group or a layer's placement runs `tests/test_materials_placement.py`: a
  block with a soot source, a lip and convex edges, whose layer masks are sampled where each cause
  puts the layer and where it does not.

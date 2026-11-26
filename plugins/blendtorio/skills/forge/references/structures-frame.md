# Structures — the frame, the sheet and the rows

A `structure` is the building drawn OVER a belt tile: `underground-belt.structure`
(a Sprite4Way sheet) and `splitter.structure` / `structure_patch` (Animation4Way).
It is neither a building nor a belt, so it has its own contract —
**`forge/structure.py`**, beside `forge/contract.py` and `forge/belt.py`. Read
that module's docstring; this file carries only the facts measured off vanilla
and the two traps.

```powershell
forge render <b> --stage structure-geometry      # every cell, no GPU
forge render <b> --stage structure --structure-cells direction_out:north
forge render <b> --stage structure --pack        # all cells + structure.lua, then the sheet
```

The build supplies `STRUCTURE` (a `StructureSpec`), `SPEC` (an `EntitySpec`, for
the rig only) and `build_structure(sspec, direction, variant)`.
`library/calibration/builds/test-structure.py` is the worked fixture.

## The frame is fixed, and that is what derives `scale` and `shift`

`frame_tiles` is declared up front and **centred on the entity origin**, so
`shift = 0` by construction and `scale = TILE_PX / ppt` — the repo's hard rule
discharged by geometry rather than discipline. Vanilla crops tight and pays with
a per-facing `shift`; we pay a few transparent pixels and emit no `shift` field
at all. A sprite that sits wrong means `frame_tiles` is wrong.

Nothing fits a frame to a model. `--stage structure-geometry` measures the
content's camera-plane span and **fails** if it leaves the declared cell, and
`pack_structure` refuses a cell whose content — or whose baked shadow — reaches
the frame border, because that is a silhouette being cut, and it ships as a
straight line across the sprite.

## The frame has to hold the SHADOW, and that is what sizes it

`frame_tiles` is bounded by the baked shadow, not by the model, and the two are
far apart. The shadow sun is fixed at 51° elevation / 0° azimuth, so a point at
height `z` lands its shadow **0.810 z** tiles out in +x and none in y. The gate is
therefore

    frame_half_width  >=  x_max + 0.810 * z_max   (+ a little for the penumbra)

Vanilla's 3.0-tile cell has 1.5 tiles of half-width and holds a model about
**1.0 tile tall**; anything taller cuts its own shadow into a straight line
across the sprite and `pack_structure` refuses the cell. One covered canal
ships a **4.0 × 3.0** cell for its shadow. Widening is the sanctioned fix and is nearly free: `shift` stays 0 by
construction, so a wider cell costs transparent pixels and one Lua `width`.

`--stage structure-geometry` does NOT catch this — it measures content only
(`screen_bounds`), because only the packer has seen the shadow. Derive the frame
from the height before rendering 16 cells.

## Two traps in the aperture gate, both worth knowing before the geometry

**The declared table must quote the DISPLACED solid.** `aperture_intrusions` is
arithmetic on the boxes the build hands it, while the render — and the build's
own asserts — see the evaluated mesh. A mud mass carries `mod.displace`, so
spend its amplitude outward in `_solids()` and keep the clearance bigger than
the slump. Assert the same thing again against `ob.evaluated_get(depsgraph)`;
the base mesh's `bound_box` is not the silhouette.

**A wall that closes the buried end must stop above `aperture_top`.** A culvert's
back wall "going to ground" spans the channel in u and reaches the clear band in
z, so the gate refuses it — correctly: the water still has to leave the tile.
Carry the wall to ground over the *banks* (the piers already do) and let the
panel over the channel start at the aperture ceiling. The slot underneath is the
water running under the wall, which is the entity's whole fiction.

## Vanilla's pixels convert to tiles by dividing by 64

Vanilla authors structure art at 64 px/tile and declares `scale = 0.5`, so
`tiles = px * scale / TILE_PX = px / 64` (`structure.tiles_from_vanilla`).

| Measured off 2.x | px @ scale 0.5 | tiles | at 64 px/tile |
|---|---|---|---|
| underground-belt cell (`transport-belts.lua:307`) | 192 × 192 | **3.0 × 3.0** | 192 × 192, sheet **768 × 768** |
| splitter north (shift 7, 0) | 160 × 70 | 2.50 × 1.09 | centred: 2.750 × 1.125 t |
| splitter south (shift 4, 0) | 164 × 64 | 2.56 × 1.00 | centred: 2.750 × 1.000 t |
| splitter east (shift 4, 13) | 90 × 84 | 1.41 × 1.31 | centred: 1.625 × 1.750 t |
| splitter west (shift 6, 12) | 90 × 86 | 1.41 × 1.34 | centred: 1.625 × 1.750 t |
| splitter patch east / west | 90 × 104 / 90 × 96 | — | 1.500 × 2.375 / 1.500 × 2.250 t |

Centred extents are `symmetric_tiles(px, shift)` rounded up to ⅛ tile, and live
in `structure.SPLITTER_VANILLA` / `SPLITTER_VANILLA_PATCH` so nobody re-derives
them. **One covered-canal brief called its cell "1.5 × 1.5 tiles"; that
prose contradicted its own pixel figures** (192 px @ 0.5) and the splitter
measurements, all of which divide by 64. The
numbers win: the cell is 3.0 tiles.

## The two sheet shapes, and the row order is the contract

**Sprite4Way (underground-belt)** — ONE sheet. Four direction columns in
Factorio's order **N, E, S, W**, one row per field, each field reading its row
through a `y` offset. Row order, top to bottom, is
`direction_out, direction_in, direction_out_side_loading,
direction_in_side_loading`. Pack a row out of order and every entry piece in
the factory draws as an exit piece, silently. `frames` must be 1 — a Sprite4Way
has no frame axis. `back_patch` / `front_patch` are optional and not emitted.

**Animation4Way (splitter)** — one PNG per facing, each with its own frame size,
plus `structure_patch` on **east/west only** (north/south get
`util.empty_sprite()`, and the emitter writes all four keys). `frame_count = 1`
is valid and is what these entities ship.

## The `out` rows are read at the OPPOSITE column. Measured, not guessed.

The four columns are N, E, S, W — but the engine does not index all four rows
the same way, and this is the one mapping error the art cannot show you:

| Row | Column the engine reads for an entity facing D |
|---|---|
| `direction_in`, `direction_in_side_loading` | **D** |
| `direction_out`, `direction_out_side_loading` | **opposite(D)** |

An exit is stored facing back down its own tunnel. So a north-flowing exit draws
the **south** column of the `out` rows, and vanilla's own sheet is authored that
way — packing the `out` rows straight gives every exit in the factory the art of
the facing behind it, with a flow arrow pointing upstream.

`structure.sheet_direction(variant, direction)` owns the mapping and
`cell_origin` applies it, so the packer and `sheet.structure_cell_image` (and
therefore `structure_situ.py`, with and without `--cells`) agree: **a cell is still
rendered for the facing it names, it is only PLACED in the mirrored column.**
An Animation4Way is keyed by name, never by column, and is never mirrored —
probed in game, all four facings draw their own file.

How it was measured, and how to re-measure it: paint one opaque colour patch per
cell into the deployed sheet, capture the entities in a real save, and read
which colour each entity drew. Corroborated
independently by matching vanilla's in-game entry and exit sprites against
vanilla's own `underground-belt-structure.png` cells — entry matched
`direction_in[north]`, exit matched `direction_out[south]`, both by a factor of
three over every other cell.

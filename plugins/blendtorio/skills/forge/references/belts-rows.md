# Belts — what the sheet means to the engine

Facts the prototype and the engine dictate: row order, what each of the twenty
rows is, where the patch rows anchor, and how the baked shadow behaves. Nothing
here is a style choice — every claim is measured off vanilla's files or probed
in game, and the probe protocol below is how to re-check the one worth
distrusting. Siblings: `belts-workflow.md`, `belts-geometry.md`,
`belts-ends.md`, `belts-surface.md`.

## The row order is Factorio's, and only the sheet carries it

`belt.BELT_DIRECTIONS` is the prototype's default index order. The `*_index`
fields are commented out in
`__base__/prototypes/entity/transport-belts.lua` **because they are the
defaults**, so a sheet in that order needs `animation_set` and nothing else —
emitting index fields is noise. Get the order wrong and every belt in the
factory draws as some other direction, silently and everywhere at once, which
is why `pack_belt` takes the row from the direction name and never from the
order files happen to arrive in.

`belt_animation_set` has exactly **four straights, eight curves and eight
starts/ends**. Any spec asking for twelve curve variants is describing something
the prototype has no field for.

## The shadow is baked in, and it is one frame

`belt_animation_set` has no shadow layer — vanilla draws the shadow into the
sheet. So the shadow is rendered as its own pass and composited *underneath* at
pack time. It is **one frame per row**, not one per animation frame, whenever
the thing casting it is static: on a canal only the water moves, which is 20
shadow renders against 320 base renders rather than 640 renders total.

**A `starting_*` / `ending_*` patch darkens nothing.** The clip rule below
is about an entity darkening its neighbour's *ground*; a patch is drawn on the
`transport-belt-endings` layer, over another entity's **art**, so its baked
shadow does not darken terrain — it darkens the canal it is laid on. Forge
enforces this for `ending_*` rows: `forge.belt.takes_shadow` renders and packs
no shadow pass for them. Their culvert can therefore cast in the base frames,
where it shades only the row's own channel. Let only the seam extension cast.
The overlap the row keeps past its seam (`belts-geometry.md § Extend, then
clip`) lies on the run's last pixels and must carry the run's light, and the
end block's shadow would fall on it. `starting_*` rows still take a shadow
pass, so their build must keep their geometry from casting.

**When a dark artefact survives a geometry change, turn the shadow pass off
before changing geometry again** — `belt_layout.py --no-shadow` takes a second,
and a baked shadow reads exactly like an open tube end or a bad mitre.

**Clip the baked shadow to the entity's own ground tile.** A baked shadow is
part of *that tile's sprite*, so wherever it reaches past the tile it is drawn
over whatever occupies the next one — a rim's shadow paints a black wedge
across its neighbour's rim on every tile of a run. Clipping is the rule and not
a workaround: **an entity may only darken its own tile**, and the ground under
the next tile is not bare. The clip is `ppt` wide by `ppt` tall — **square**,
not `ppt · cos(tilt)`, because the ground is squared
(`belts-geometry.md § The ground is square`) — centred, because the frame is
centred on the tile origin by construction.

**A semi-transparent surface lying at ground level must be excluded from the
shadow pass** (`ob.visible_shadow = False`). Composited under a see-through
surface, its own transmission shadow darkens the channel by an amount nobody
authored. How much light water absorbs belongs in the base sprite's albedo and
AO, not in the shadow layer.

## The cell is ONE tile of content, and this is the easy one to get wrong

The frame is 2×2 tiles and the temptation is to fill it, because a multi-tile
run puts the seam at ±0.5 *inside* the cell where it can be judged. That is
right for a review render and wrong for a sheet: **Factorio draws this cell once
per belt tile, so whatever is in it is what one tile draws.** A cell holding two
tiles of trench draws two tiles at every placement, and a semi-transparent
surface composites the overlap two and three deep and bands the run.

`forge.sheet.pack_belt` gates on `content_w_px`/`content_h_px` and refuses.
**Shorten the run the build sweeps; never widen the budget.**

Whether to overlap at all is a property of the asset. Vanilla runs 1.06 tiles
because its belt has a visible end structure to hide. A continuous form with
exact 1-tile periodicity — a trench, a pipe, a channel — ships exactly ±0.5 of
*content*, where it abuts perfectly by construction; an overlap is strictly
*worse* there, because the overlapping band carries the bed with no water over
it and paints a dry stripe across the neighbour's channel at every boundary.
(How to end the sweep without showing the open cut is geometry:
`belts-geometry.md § Extend, then clip`.)

## What each of the twenty rows actually is

Measured off `__base__/graphics/entity/transport-belt/transport-belt.png` by
masking the belt band and reading which tile edges it crosses. Do not guess this
— a curve in the wrong quadrant looks plausible in isolation.

- **`A_to_B` connects the midpoints of tile edges A and B, and flows A → B.**
  The two edges are always adjacent, so the centreline is a quarter circle of
  radius 0.5 about the corner they share. `east_to_north` and `north_to_east`
  both join N and E; the pair differs only in flow direction.
  **The row is named for the edges, not for the neighbour**: flow arriving from
  the tile to the west enters through *this* tile's west edge, so a turn north
  is `west_to_north`. Getting that backwards lays out disconnected canal that
  reads as broken geometry.
- **`starting_D` / `ending_D`** are **patches, not tiles**: a strip 0.22–0.34
  tiles thick hugging one edge of their cell, drawn on the
  `transport-belt-endings` render layer **in addition to** the straight rather
  than instead of it. There is no `ending_patch` field on a basic belt; the
  twenty rows are all there is.

  **`D` names the side of the run the patch sits on, not the flow.** `ending_D`
  belongs to a belt flowing D; **`starting_D` belongs to a belt flowing
  *opposite* D** — `starting_north` is the inlet of a *south*-flowing line.
  Build it with flow D and every start row runs its water upstream, which
  reviewers report as "the inlet animation is reversed".

  **Build them as patches even when the form has a real trough.** The row is
  additive, so a full tile with one end closed draws an extra apparent tile of
  art at the end of every run. A patch is a **slice of the straight it lies on**
  — same section, same modulation at the same absolute flow coordinate — so
  where it overlays the straight the two surfaces coincide and there is nothing
  to hide; only the dammed end differs.

  **Both cells are anchored on the tile OUTSIDE the run**, one step in
  direction D from the run's end: the **start** patch one tile *before* the
  run's first, the **end** patch one tile *past* its last. So a two-tile run
  draws art across four tiles, and both bands sit at the cell edge **shared
  with the run** — which is why vanilla's `starting_north` and `ending_north`
  measure the same band, and why both rows have exactly one seam and it is
  `opposite(D)` (`forge.belt.seam_edges`).

  This is **measured, not inferred**, and it is the one thing here worth
  re-probing rather than trusting: overwrite one row of a deployed sheet with
  opaque coloured bars at known cell positions, run
  an in-game capture script from the content root, and read where each bar lands against
  the entity centre. Two things fall straight out of that picture — which
  *direction* of belt draws the row, and the exact tile offset — and neither is
  visible in the sheet, in the prototype, or in any composite this repo draws.
  Restore the real sheet afterwards and check the md5.

  A corollary with teeth: content authored past the shared edge, over the run's
  own first tile, **did not appear in game** — so a start patch cannot reach
  onto the run to cover the straight's open cut. It gets the band it is given,
  and its seam extension there is clipped away by the packer anyway.

  (How to shape the dammed end and the ending patch:
  `belts-ends.md § Ends`.)
- **There is no tee row, but a side-loading belt still draws its `ending_*`
  patch.** Verified in game: two belts side-loading a main line from north and
  south both drew the patch plainly, overlapping the main line. So a junction
  *does* get art, and that patch is the only art it will ever get — which makes
  the ending row the one lever a tee has.

  This matters most for a form with a raised bank. A side canal's water meeting
  a main canal's bank has no row that can breach it. Vanilla escapes it because
  its belt is a flat band with no rim and its cell overhangs to ±0.53, so the
  nearer tile paints over the main line's near trim. A rimmed form has to
  spend the ending patch instead, which took one canal belt's junction bar from
  0.141 tiles to **zero** (`belts-ends.md § Ends` for the shape).

## Direction asymmetry is correct, not a bug

`u = x`, so anything running north–south presents its long faces as YZ planes
and projects them to zero width; an east–west run shows its near face. Vertical
and horizontal belts therefore read differently. That is why the prototype wants
20 direction rows and not 4. Do not equalise them.

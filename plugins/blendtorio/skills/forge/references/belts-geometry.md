# Belts — building the solid

How to sweep, end, turn and ground a belt-class form so all twenty rows join.
Siblings: `belts-workflow.md`, `belts-rows.md` (what the rows and patches
*are*), `belts-ends.md` (end blocks, the toe), `belts-surface.md` (the
moving water). Evidence for every rule here:
grep `docs/history/learnings/belts.md`.

## One cross-section, frozen before any geometry

Straights, the eight curves, the eight starts and ends, and every structure
that joins the run (culvert mouths, splitter surfaces) must present the **same**
profile at every tile boundary. `belt.CrossSection` holds it and `belt.check`
gates the width. Freeze it in the design brief and assert against it in the
build — a curve that closes its own seam but not the straight's looks correct in
isolation and wrong everywhere it is used.

## Extend, then clip — never end the sweep at ±0.5

The cell budget is exactly ±0.5 of content (`belts-rows.md § The cell is ONE
tile`), but a sweep *cut* at ±0.5 is an open cross-section, and at the 45°
camera an open cut shows its own interior on every north–south row: near-black
bed and wall overhanging the near cut, an over-bright band past the far cut
where water has no bed behind it, and a visible line at every tile boundary in
a run. East–west rows are immune only because their cut faces are YZ planes.

So the build sweeps ~0.25 tiles past every **seam** edge
(`forge.belt.seam_edges`; the pattern is 1-tile periodic, so the extension is
phase-continuous and carries exactly the pixels the neighbour draws there —
straights lengthen the span, curves continue along the tangent, an
`ending_*`/`starting_*` patch extends only across its one seam, and dammed or
free ends are never extended or capped), and the packer clips the rendered
frame back to the tile band with one half-plane per seam edge —
`forge.sheet.clip_belt_to_band`, the single implementation, applied by
`pack_belt` and by every script that loads a raw frame. Non-seam sides keep
their full content: an end block's outer face and the near rim overhang from
height are legitimate. An `ending_*` row alone keeps `forge.belt.seam_overlap`
pixels past its seam: the main line's bank overhang past that edge plus the
section's `tol`. At a side-load the main line's bank draws over the feeder's
last tile, and the overlap covers it. `pack_belt` fails when a straight draws
further past an edge than the overlap there. A build whose end art lies on the
run's last tile, such as white water breaking over the end of the channel, sets
`BeltSpec.ending_reach` in tiles, and the overlap is at least that.

**Do not cap the sweep on a belt tile.** The caps close the casting into a
solid, which a review render wants. On a sheet cell they are an interior wall
drawn at every tile boundary in the factory: a cap is a plane at constant
flow-position, so it projects to zero width on east–west rows and costs nothing
there, but on north–south rows it is a visible face and *both* neighbours draw
one at the shared boundary. The open end is only ever exposed at the two ends of
a run, which is exactly what the `starting_*` and `ending_*` rows are for.

## The ground is square, and the tilted camera does not know it

**The engine steps a north neighbour a full tile of screen height** — exactly
the pixels an east neighbour steps sideways. `forge.contract` maps ground depth
to `y·cos(tilt)`, which is right for a *building* (vanilla foreshortens too;
that is why the storage tank's flat circular lid projects to an ellipse at 0.73)
and wrong for anything that has to **tile**. A belt row rendered straight through
the tilted rig is 29% short along flow on the north–south rows.

Stretch the art by `1/cos(tilt)` along world **y** before rendering
(`forge.belt.ground_stretch`, applied by `belt_render.square_ground` as a parent
empty so meshes, UVs and Object-coordinate lookups stay in true model units and
every cross-section assert still measures what it thinks it does). Ground depth
becomes `y·(1/cos t)·cos t = y`; height keeps `z·sin t`.

Three measurements off the game's own files agree, and are how to re-derive it:

- vanilla's `north` row repeats its pattern every **32 px** down screen y, the
  same 32 px its `east` row repeats along x. A foreshortened pitch demands 22.6,
  and the autocorrelation there is strongly *negative*.
- vanilla's per-row content spans y ∈ [−0.53, +0.50] on the north row — the same
  ±0.5 tile the east row spans in x.
- a vanilla ground tile variation is authored `size` tiles at 64 px per tile
  **square**, `scale = 0.5`.

**The review gates had the same bug and therefore agreed with the broken sheet.**
`belt_run.py` and `belt_layout.py` both stepped `ppt·cos(tilt)`, so every
composite this repo ever drew was self-consistent and blind to it — it took two
canals placed north–south in game to see it. **A gate that shares the
artefact's own assumption is not a gate.**

Downstream of the squaring: the baked-shadow clip is a **square** `ppt × ppt`
tile, not `ppt × ppt·cos(tilt)`.

## A wide section cannot turn a corner intact, and that is arithmetic

Two adjacent edge midpoints are 0.5 from the corner they share, and a
straight-arc-straight fit needs a lead-in of length `0.5 - R ≥ 0`, so **the turn
radius is at most 0.5** and no reshaping of the centreline changes it. A section
wider than 1.0 tile therefore has inner stations at negative radius, and the
offset surface turns inside out. Vanilla's belt has the same problem and solves
it the way masonry does: **the inner bank mitres to a point.**

There are exactly **two** ways to spend that, and the choice is forced:

- **Fold** — let the toe pass the centre. The stations beyond it orbit backwards
  and the inner flank rolls over the crest. It renders as a nub with a dark
  hollow at every corner. *This is what it looks like when you get it wrong, and
  it survives turning the shadow pass off — which is how you tell it from a
  shadow artefact.*
- **Fit** — bring the toe in.

Fit, and **only outboard of the crest**. Everything the eye and the water care
about — bed, bed edge, inner wall, and the crest that carries the whole
silhouette — then keeps its exact frozen offset at every station of every row.
What squeezes is the inner bank's outer flank down to the toe, which faces away
from the channel and, at the toe, is the underside of the sole. Scaling the
*whole* half instead drags the crest with it and steps the rim at every
junction with a straight.

**Never clamp.** Clamping collapses every station past the limit onto one point
and leaves a degenerate sliver whose normals point nowhere. Ramp the limit along
the arc with `sin²` — zero slope at both ends, so the bank leaves the boundary
without a crease — and keep it non-negative everywhere, because a negative limit
*is* the fold.

**Every one of these numbers is a function of the section, so a section change
re-derives them all.** The floor's ceiling is the crest's own radius
`0.5 − crest_offset`, and what to hold constant across the change is not the
floor but *the run of inner flank still standing at the tightest point* — the
mitre point. The relax leads and the mitre plane's decay length are already
written as expressions in the toe (an arc relax and a cap relax lead in the
belt build) and follow for free; the mitre plane's *constant* is
a property of the tile rather than of the section — the neighbour's centreline
is at d = 0.5, so a station at half-width y meets it at d = 0.5 − y — and does
not move at all. Re-derive it off two station pairs anyway; that is the check.

**And the limit must never hit its bound exactly at a seam station.** The `sin²`
floor is 0 at the arc's ends, but the bound it rides on — the turn radius, 0.5 —
is still inboard of a frozen toe wider than that, so the boundary station (and
the whole tangent extension, which reuses it) ships a *fitted* inner flank
while the straight next door ships the frozen one: a near-black squeezed face
in the seam plane plus a toe-wide gap at every curve–straight seam, identical
with the shadow pass off, which is what proves it geometry. Relax the limit
past the full section at the seam and decay it smoothstep-to-zero a short lead
inside the run, where the fold arithmetic genuinely bites (`_arc_relax`). The
end block's mitre plane has the same trap — it crosses the toe one
toe-overhang *upstream* of the boundary, so the block steps inboard at the
seam and line ends grow a grass notch — and the same fix, with the decay
length equal to the toe overhang, exactly the band a side-loaded neighbour's
own toe covers (`_cap_relax`).

**Clamp the arris bevel, always.** A relaxed plane can graze a fillet and leave
a near-zero profile edge, and on a curve the rings converge toward the arc
centre so the inner bank's quads shrink with radius — either way a fixed bevel
offset wider than the edge it breaks walks its new vertices past the far end
instead of shortening, putting a lone vertex visibly above the crest.
`_clip_sides` drops sliver edges under a quarter source pixel, which handles
the profile; `clamp_overlap=True` on `bmesh.ops.bevel` handles the sweep. It is
invisible in the profile arithmetic, because the profile is not what overshot —
build the mesh with the bevel disabled to tell the two apart. The rule the
clamp states is the only form that is true everywhere: *a quarter of a shipped
pixel, or half the edge, whichever is smaller.*

Then **measure the handoff at the crest, not toe to toe**: a raw width check
fails every curve for a reason that is arithmetic rather than a defect.

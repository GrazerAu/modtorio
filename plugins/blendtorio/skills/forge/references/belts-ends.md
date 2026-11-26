# Belts — ends, the toe, and the process

The end blocks and patches, grounding the form, and what the making process
dictates about the section. Siblings: `belts-workflow.md`, `belts-rows.md`,
`belts-geometry.md` (seams, ground, corners), `belts-surface.md`. Evidence:
grep `docs/history/learnings/belts.md`.

## Ends — the dam, the patch, and the light

**A face sloped along flow is dark on half the rows.** The twenty rows share
one camera and one sun, so an end structure's shape has to be judged against
the light in all four directions, not one. Under a northerly key a face that
slopes along flow points north or south: the north-facing one is unlit *and*
hidden behind its own ridge from a 45° camera, so what renders is its unlit
back side, and the south-facing one is simply unlit. Either way it is a dark
band sitting on the junction — and it is identical whether the solid is capped
there or left open, because both are the same unlit face.

**A ramp swept along flow reads as a different object on each row.** One step
further: it does not merely change *brightness* between rows, it changes
**what the row appears to be** — a hood lying over the tile below on a
south-flowing row, an open trough with no end on a north-flowing one.
Reviewers describe this as "the start pieces are flipped", and moving the band
to the other tile edge cannot fix it, because the band was never on the wrong
edge.

**Check the edge with a number before believing the word "flipped".** Crop each
start/end row's frame 0 out of both your sheet and vanilla's
`transport-belt.png` and compare content bboxes in tiles: vanilla puts both
`starting_D` and `ending_D` in the same band, hugging the edge of the cell that
is shared with the run. If your bands are on the same side and the same length,
the fault is in the form, not the placement. **A band on the right side can
still be on the wrong end of the cell** — a bbox proves the side; only the
length and which end the dam is on prove the placement, and only the in-game
probe (`belts-rows.md § What each of the twenty rows actually is`) proves
which tile the cell is anchored to.

**The fix is to make the closure abrupt.** A dam that closes in ~1 shipped pixel
presents one flat face upstream and the unchanged channel downstream, and both
are true from every direction. A start and an end can then be *one block seen
from two sides*: same length, dam at opposite ends. That is also what a cast
material wants — concrete stops where the boards did. Close the dammed end by
lofting the section's interior stations up to the crest over ~0.16 tiles, so
the rim turns through ninety degrees and runs across the end.

**A horizontal deck is the only orientation the key reaches on every row.** So
an end piece that has to cover something covers it with a flat top, and takes
its shape change in **plan** instead: cut the block by one vertical plane at 45°
in plan and the whole section mitres at once — two prisms of the same
cross-section meeting at a right angle are joined by exactly that plane at every
height, so decks, batters and toes all meet along one line and the sloped sides
join rather than cross. Derive the plane's constant twice, off two different
station pairs; if both give the same number it is a mitre and not a taper that
resembles one.

**Build such a block as a shell — no sole, no upstream cap.** A patch is drawn
above everything, so every face it owns is painted over a neighbour's art; the
sole and the upstream cross-section are never visible on a block lying on
another belt, and the cross-section is a vertical wall standing across the run.
Give the shell its normals explicitly (`recalc_face_normals` only makes an open
surface *consistent*, then picks a global orientation arbitrarily) — getting it
wrong renders as exactly the dark shape the shell exists to remove.

**Give the ending patch no structure at all — only the moving surface**, flat,
exactly the width of the water in the tile behind it: the channel simply turns
white, the junction barrier is zero, and the handoff is exact by construction
rather than by tuning. The start patch is the opposite and keeps its wall,
because there the ceramic is the point: nothing feeds that end and the channel
has to be closed. Two traps: sloping the surface up toward the far end reads as
water running **uphill out of the channel**, and height buys nothing anyway —
occlusion between two sprites is draw order, not z, and the patch is already
on the layer above. Widening it to cover more of a main line's bank costs more
than it buys — at the crest it flares past the canal's own silhouette, and even
at the inner arris it sits visibly proud at every line end. Gate the width at
the boundary against the straight's own waterline (`_assert_foam_patch`),
because that is the step a player sees.

**Judge an end row at a LINE END, not only at a side-load.** The two contexts
pull opposite ways and it is easy to solve one and forget the other. A side-load
punishes anything that reaches too far — the patch lies on the main line and any
bank it draws is in the way — so the tempting answer is an end that draws no
structure and fades out; at a line end that same row leaves a rectangle of
water lying on bare grass, unbanked on every side. A mitred block one
near-bank long is the first shape that answers both — real structure at a line
end, and it stops exactly on the neighbour's deck edge at a side-load.

**An end that keeps the deck's full height is not read as an end.** It is the
run's own silhouette carried one tile further, so the line looks longer rather
than finished. Drop the lip by a measurable fraction of the crest — half is
about right when the crest is only ~3 shipped px — and let the water go over it
rather than stopping against it. The lift that puts a bed *just under* the
drowning point is an overflow; the same lift a few percent higher drops the
water rows entirely and is a dam.

## A bank whose toe is below ground reads as a plinth

The sprite composites over terrain and there is no hole to dig, so **every pixel
below z = 0 draws**, at full strength, outside a waterline that is at ground
level. A toe left at the sole makes the outer face taller than the crest is
high, and in game the whole form reads as *raised*, the water perched above the
terrain.

**Cut the toe to the rule: the outer face's vertical extent equals the visible
inner one.** Inside, the wall shows from the crest down to the waterline;
outside, from the crest down to the toe. Put the toe at z = 0 and they are equal
by construction, and it is the only value a toe at or below ground can satisfy
with equality.

That forces the toe and the sole apart, and the sole then has a size limit worth
knowing. A swept closed profile's last edge runs straight across the bottom, so
a sole above the bed puts that edge through the inner walls — the sole has to
stay under the bed, and the face joining it to the toe is a new surface. **A
face that falls away from the camera is back-facing at the 45° rig exactly when
its run exceeds its drop**, so make the sole as wide as the bed and no wider:
wider and the underside is a dark band under the toe, which is the plinth again
in shadow; narrower and the closing edge climbs above the bed before it reaches
the bed edge. Fitted inward on a curve the same face steepens, so expect a small
dark facet at the mitre point and check it there.

**Lowering the crest is not the alternative, and the offset it is usually
offered for is worth measuring first.** The near rim covers the near lip of the
water, shifting the *visible* channel's centre up-screen by
`inner_top_z · sin(tilt) / 2` — 0.4 shipped px on this asset, already invisible,
against a crest that is only 2 shipped px of relief to begin with.

## Sharp profile creases read as machining

A polyline cross-section swept along a run gives one hard crease per station,
and at 45 degrees they read as machined chamfers. Nothing moulded, cast or
thrown has a sharp interior angle — the slip pulls every corner into a radius as
it dries. Round the corners in the profile *before* mirroring the half-section,
with a per-corner radius clamped to half the shorter adjacent segment, and give
the silhouette-carrying corner the most generous one. A quadratic Bezier through
the corner is indistinguishable from a true fillet at these radii and cannot
blow up on a shallow or reflex corner.

**This is a rule about the PROCESS, not about creases.** It holds for anything
moulded, cast in slip or thrown, where a sharp interior angle is a lie about how
the object was made. Concrete poured against formwork, dressed stone and rolled
plate all genuinely hold an arris, and rounding one away is the lie in the other
direction. What still holds for them is the pixel: a knife edge renders as a
hairline and vanishes at game size, so give every arris a **break** of about a
quarter of a shipped pixel — invisible as a curve, enough for the key to lay a
highlight line along it. A tier that changes process therefore changes section,
and the two belong on one dial in the build (a table of forms), never
as a colourway over someone else's shape.

## Building a second form

A second form is cheap **if it keeps the frozen section's anchor points**: same
toe, same crest height, same crest outer offset, same bed, same sole. Then
`_make_fit`, the arc floor, the mitre plane and the handoff gate keep their
existing margins and all twenty rows pass with nothing re-derived — and, the
part that pays later, a *section* change moves both forms at once off one
derivation instead of two. Hand-formed modulation (slump, wander) has to come
*down* with the process — roughly a third for a cast form — or a deck edge that
wanders half a shipped pixel puts the hand back in.

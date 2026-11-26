# Projection — seeing inside a building

## Seeing inside a building

**A wall hides its own interior, and how much is closed form.** `y + z` is
constant along the view ray, so at a given `u` a surrounding wall blocks every
ray below `s* = z_top + y_top_inner` — its **top inner edge**, not its outer
face. Content inside only reads at all if it either clears `s*` or comes out
through an opening.

An opening's window is `[frame bottom, lintel soffit]` in `y + z`, where the
soffit is the lintel's **lowest-`y+z` corner** (`y_outer + z_underside`). Two
consequences that decide real geometry:

- **Raising an opening's head buys visible interior directly.** One masonry
  course off the head of the crusher's discharge port moved the soffit 0.223 in
  `y + z` — 20 px of `v` across the whole opening — and retired a course that
  raycast measurement showed owning another 0.239 of the same band.
- **A floor that drains toward the camera recedes in `y + z` at `1 + slope` per
  tile of `y`.** So the depth you can see into a machine through an opening is
  `window / (1 + slope)`, and a *steeper* drain is a *shallower* view. There is
  no arrangement in which a forward-draining floor is visible far back.

**An opening in a coursed wall is bounded by the run's ends, not the wall's
outer face**, because a course run stops on the inner face of the wall it runs
into (a quoin leg short of it on alternating courses). Take the *narrowest*
pierced course, subtract a pier of one wall thickness — anything less is a fin —
and that is the widest the opening can be. Derive it; do not type it.

### Geometry below z = 0 is DRAWN, and that is why a wheel floats

The ground plane is `z = 0` by contract, but nothing enforces it on the art. A
part that dips below it renders normally and lands on screen at
`v = 0.707(y + z)` like everything else — so a wheel with its lower arc under
the surface draws a **complete circle**, and the sprite reads as a wheel sitting
*on* the water rather than standing *in* it. The player cannot tell a submerged
arc from a floating one, because the tile renderer draws the water first and the
entity sprite over it.

**Cut it with a Cycles holdout plane at `z = 0`, and nothing else.** Camera rays
terminate on a holdout at zero alpha, and because the plane is horizontal and
the camera looks down, everything a ray reaches past it is below the waterline
by construction. The cut is therefore exact at every `y`: the cut edge lands at
the same screen height the tile surface does, which is what sells the entry.

The two alternatives both fail, and for reasons worth knowing before reaching
for them:

- **A boolean or a bisect** cuts the *mesh*. Anything that turns rotates its cut
  away from the waterline inside one frame, so the cut has to live in world
  space and outside the model.
- **`underwater_pictures`** is a `Sprite`, not an `Animation`, so it cannot
  carry a moving part — and it only exists on `OffshorePumpPrototype` at all.

Three settings make the plane inert everywhere it should be: `is_holdout` on;
`visible_shadow` and the indirect visibilities off, so it casts nothing onto the
shadow catcher it is coplanar with; and it must **not** carry the `FORGE_`
prefix, because `render._pass`'s shadow pass sets `visible_camera = False` on
subjects and that is what switches the crop off for a pass that must not have
it. Nothing below the waterline can shadow the `z = 0` catcher anyway — sun rays
travel downward.
The scene check fails a holdout that casts a shadow or carries the prefix
([spec-scene.md](spec-scene.md#invariants)).

**Size it, do not use the rig's plane.** A ray at 45° crosses `z = 0` one
submerged-depth in front of the deepest point it can reach, so the plane needs
`max(tiles) + 2*(depth + 1)` and no more. A rig-sized 32-tile plane works
optically but becomes the first hit for every ray that misses the building, and
`--stage occlusion` then reports it at 66% and buries the reads the probe
exists to show.

**It shortens the sprite, so re-measure `tone.py`'s height row after — and do
not size the crop from the band.** Two different ratios get confused here and
the noria's brief confused them for two revisions:

- `0.707 x (tiles + model_height) / tiles` is the **frame's** envelope, corner
  to corner of the box the camera is sized for;
- `tone.py`'s `height/foot` is the **drawn content's** opaque bounding box, and
  it is the one a band's `height_over_footprint` belongs to (`building-doctrine.md § Size`).

No building fills its frame envelope, so the first overstates the second — by
**0.216** on the noria (1.268 computed against 1.052 measured on the archived
frame). Quote the computed number as a frame figure only; if you are comparing
to the band, run `tone.py` on a base frame.

### An eave hides what is behind it, and MORE overhang hides more

The same `y + z` arithmetic run the other way, and it reverses the intuition
that an overhang protects what is under it. A roof slab spanning
`y ∈ [y_front, y_back]` at underside `z_soffit` covers the whole band
`y + z ≥ y_front + z_soffit`, so **its front arris is a single scalar sight
line** and everything behind and below it is drawn over. Pushing the eave
forward *lowers* that scalar and hides more, not less.

Two things fall out, both of which a brief will get backwards:

- **A member on the wall under the eave is visible only if
  `y_member + z_member < y_front + z_soffit`.** On one temple build a 0.45
  overhang put the sight line at `−0.28` against pier heads at `−0.115` and an
  architrave at `−0.10`, so a whole palm-timber member — 10% of the material
  budget — draws zero pixels. Reducing the overhang to ≤0.10 is what reveals
  them; the roof's own front face then sits *above* the pier heads on screen.
- **A doorway at the back of a roofed portico cannot be seen at any size.** The
  door needs `Δz > Δy` from the eave, i.e. the roof underside must stand more
  than the portico's depth above the door head. A 2.5-deep portico needs the
  soffit 2.5 above the head, which is above the building. The fix is to open
  the roof over the axial bay, or to move the door to the pier plane — never a
  bigger overhang.

### A stair, ramp or run only reads as a DIAGONAL if it runs in x

`u = x`, so screen direction is decided by which horizontal axis a member runs
along, not by its rake. A flight climbing in **+y** keeps a constant `u` and
projects to a **vertical strip** — a ladder of tread nosings marching up the
sprite — at any pitch, batter or guard-wall profile. Only a run whose `x`
changes while it climbs draws a slope.

So "add a diagonal to break up the horizontal bands" is a constraint on *plan*,
not on *elevation*, and on a building whose flanks are the only free ground it
usually cannot be met: one temple build's east stair earns its place three
other ways (reachability, +Z tread faces, a genuinely one-sided asymmetry) and
delivers a vertical accent, not a diagonal. Say which you are getting before
spending the plan.

Measure all of this with `--stage occlusion`, never with a band model.

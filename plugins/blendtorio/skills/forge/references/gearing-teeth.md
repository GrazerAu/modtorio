# Gearing and motion — tooth geometry and reading it

- **A meshing involute pair shares one module over the whole face width**, so
  **graded teeth are illegal** -- a section that grades anything is not
  conjugate with its partner. The only axial variation available is the helix.
  For the same reason a coupling/timing pair coaxial with meshing rotors is
  impossible: its pitch is forced to `CD/2`, the rotor's own, so it is either
  invisible or in collision. Meshing rotors time themselves.
- **Sparse disjoint teeth are the fallback, not the default.** When the rotors
  genuinely must not mesh, give them teeth whose axial bands are **disjoint**,
  which cannot be eroded by a bevel -- but expect the rotor to stop reading as
  toothed, which is what killed it on the crusher.
- **Get the disjointness from one alternating run, not from a mirror.** Lay a
  single graded run of slots along the axis and give one rotor the even slots
  and the other the odd ones: consecutive slots cannot overlap, so no relative
  phase exists at which two teeth meet, and both rotors carry the *same*
  progression. A mirror about the rotor's mid-length only works while the
  pattern is uniform — **mirroring a graded or chevroned pattern reverses it**,
  putting one rotor's coarse end against the other's fine end. The pair becomes
  **handed** (opposite hands, bands one slot apart), which is not a mismatched
  pair: every dimension stays common.
- **A herringbone's hand is fixed by the rotation, never chosen.** A tooth
  line's flank sweeps material along the axis at `sign(turns)·sign(dA/dy)`, so
  on a counter-rotating pair the hand that gathers on one rotor scatters on the
  other — the two must be opposite. Same-hand looks entirely plausible at 45°.
  Derive it, assert it against the drive's own turn signs, and test it.
- **A broken tooth line only reads as a line if the segments nearly line up.**
  Step each segment under about a third of a tooth pitch round from the one
  before it; at two thirds the eye stops joining them and reads a quincunx of
  studs. Measured in the GUI on the crusher, both ways.
- **"Can this be seen" is two questions, and the PLACE is the one that
  decides.** Is it bigger than the thing it is coaxial with (a radius),
  **and** is there anything above it in `y + z` in its own columns (a place)?
  A coupling wheel that passed the first by 28 px failed the second at 5 px.
  Worse: a part in the volume behind a deep rotor has **no** radius that
  works — the crusher's great wheel cleared its roll's tip circle by 0.243
  and drew 0.886% of the sprite, because the roll is 2.60 tiles deep along
  the view direction and fills every column the wheel is in at some `y`.
  Moving it 0.42 further back — 0.297 of `v` — lifted its crown clear and
  cost nothing. **Before growing a part that cannot be seen, move it**, and
  raycast the built scene for the columns nothing owns (`--stage occlusion`,
  `--occl-line`). Ask both before spending a render.

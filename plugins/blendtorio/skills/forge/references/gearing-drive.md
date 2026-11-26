# Gearing and motion — drive, speed and surge

Split out of the `modelling-*` references — this is every rule specific to a spinning,
geared, linked or sprung part. General geometry rules (booleans, bmesh,
displace) stay in `modelling-house-rules.md`; the evidence behind these rules is in
`docs/history/learnings/gears-and-motion.md`. Meshes, linkages and springs are
`gearing-meshes.md`; tooth geometry and whether it reads is `gearing-teeth.md`.

- **Anything that spins keeps its origin on its own axis** — then animating is
  one rotation driver. `bm.spin_driver` + `bm.gear_turns`.
- **Nothing round spins about X, and nothing flat lies in YZ.** `u = x`, so
  both project to zero width. Axle along Z by default (no width cost), along Y
  only when the width is worth it. Budget material share by **projected**
  area: the faces that pay at this tilt are +Z and -Y. See `projection-contract.md`.
- **A whole number of teeth loops the gear, not its decorations.** Anything
  parented to a spinning part must be rotationally symmetric or share the
  driven part's symmetry. Never attach seeded rubble to something that spins.
  Below one revolution per loop, `folds * turns` must be a whole number for
  every attached part.
- **Nothing toothed may advance more than half a tooth pitch per frame**, or
  the sprite shows it running **backwards**: `teeth * turns / frames < 0.5`,
  asserted in the build's tests. Invisible in a still, and decoration on the
  same casting can pass while the teeth fail.
- **A FLYWHEEL SMOOTHS ITS TRAIN. A flywheel that visibly surges is displaying
  the fault it exists to remove.** This corrects a rule this repo previously
  wrote down here. A flywheel absorbs an uneven input and delivers a smooth
  output — that is the whole of what the mass is for — so animating one
  gathering speed between load pulses depicts it failing at its job. If a
  building has a flywheel, a governor or any inertial mass, its train runs at
  a **constant** rate. Corollary, and it is the load-bearing half: **a rigid
  gear train has ONE speed profile.** Instantaneous speeds are proportional at
  every frame, so you cannot smooth one member and leave another surging —
  "make the rollers smooth" necessarily means the barrel, the wheels and the
  flywheel too. Assert the fixed ratio frame by frame and the point proves
  itself. A crusher build removed a 3-bite surge for exactly this reason in rev. 24.
- **A machine may still run UNEVENLY where nothing is there to even it** — a
  hand crank, a ratchet, a stamp mill — and then the bound binds at the PEAK
  frame, not the mean. `bm.spin_driver(bites=, amp=)` keys a surge,
  `theta = mean*(t - amp/(tau*B)*sin(tau*B*t))`. The sine is zero at both loop
  ends, so **closure is exact whatever the amplitude** and every wrap bound can
  still be checked against the mean. Three things are not optional: give
  **every geared part the same `bites` and `amp`**, scaled only by its own
  turns, because they are one rigid body; **walk all N frames** for every
  patterned part, because the mean is the one number that cannot fail (a
  pattern at 0.250 per frame at the mean reaches 0.391 at a 0.55 surge with
  harmonics, so `amp` is capped at `0.5/mean - 1`); and pick **bites that
  divide both the frame count and the whole teeth the driven part advances per
  loop**, or the pulse drifts against the geometry it is supposed to be caused
  by. **A surge costs margin everywhere**: every aliasing check in the build is
  then set by a peak ~1.5x the mean, so removing one doubles the headroom of
  every patterned part at once.
- **Remove a motion parameter, do not zero it.** An amplitude left at 0.0, with
  its datums, its driver and its tests intact, reads to the next session as a
  live knob to turn back up rather than as a decision. Delete the datums, retire
  the tests by name in a comment where they were, and write the reversal as a
  non-goal quoting the instruction (`skills/forge/CORPUS.md` § Stage 0).
- **A SOLID OF REVOLUTION CANNOT ALIAS — and cannot be seen to turn either, so
  the mark you give it is what carries the bound.** A smooth disc, drum or ball
  has infinite rotational symmetry: no fold, no half-period, no speed at which
  it runs backwards. What the eye tracks is whatever is put on it to show
  rotation — an iron band, a set of inlaid keys, a boss, a balance plug, a
  chipped edge — and *that* fold takes the wagon-wheel bound, `fold * turns /
  frames < 0.5` at the **peak** frame, plus `fold * turns` whole for the wrap.
  **A low fold buys a lot of speed**, which is the whole reason a solid mass can
  be geared up where a toothed wheel cannot: the crusher's stone flywheel runs
  one revolution per loop with a 2-fold rynd at 0.085 of a period per frame,
  while a 24-tooth wheel at that speed would sit at 1.02 — four times over.
  Corollary worth having: **an integer revolutions-per-loop makes every fold and
  every tessellation on the part wrap for free**, including an object-space
  material, so aim the ratio at a whole number when you can.
- **A gear's speed is bounded by its MESH, not by itself.** `teeth *
  revolutions_per_loop` is the same number on both members of an involute pair —
  the tooth engagements the mesh makes in a loop — so both wheels alias against
  one number. Call it E; the bound is `E * peak / frames < 0.5`, which caps E
  near 11 at 36 frames under a surge. That makes any step-up ratio **quantised**:
  the driven wheel's speed is `E / its teeth`, and its teeth are bounded below by
  undercut. Derive the legal set and pick from it; do not pick a ratio and hope.
- **A step-up pinion is coplanar with whatever drives it, and its shaft crosses
  every plane between its bearings.** So the free parameter is a *bearing on a
  pitch circle*, and that circle can be empty: on the crusher, the counter
  wheel's had the mainspring blocking everything above 34° and a crushing roll
  blocking everything below 51°, with zero feasible positions out of 3600 walked.
  Walk the circle against every coplanar tip circle and every solid the shaft
  passes through **before** building — the clearance gate will find it, but it
  finds it as a 533-face overlap two hours later.
- **A pattern aliases; a tessellation does not.** A design fold — teeth, arms,
  a bolt ring — is what the eye tracks, so it carries the half-period bound.
  A revolve's or tube's segment count is a tessellation of a smooth surface,
  and on smooth shading the eye tracks a highlight that does not move with
  the facets: exempt from aliasing, **never exempt from the wrap** (`folds *
  turns` whole). The crusher's 54-segment drum wall has run at 0.75 of a
  facet per frame for four revisions on this.
- **No `mod.displace` on anything that spins a fraction of a turn.** The noise
  is object-space, so the lumps rotate with the part and the symmetry that
  closes the loop does not close them. Same class as seeded rubble on a
  spinning part; caught on the crusher's flywheel at 0.21 px against 0.00 px
  everywhere else. Put the wear in the material, sampled in the part's own
  frame folded by the symmetry that closes its loop, so the wear rides with
  the part and closes with it. The contact chamber's sphere samples its body
  coordinates signed so the net rotation only cycles them, then sorted.
- **A deforming part's wear is laid down at rest.** Shape keys carry the
  surface through world and object texture coordinates, so store the rest
  offset (`rest_position` less the position) and add it to those coordinates.
  A ray cast cannot be moved to rest that way. Started from the rest position
  it leaves the moving surface. Started from the live one it still flips
  wherever a bend leans a wall into a grazing ray. Bake the ray's terms
  onto the part's corners at rest and mix them in where the part carries
  them; static parts keep live rays. The contact chamber's grime runs swam on
  the flexing riser until they were baked this way.
- **A loop closes on shading, not only on positions.** When a turning part
  ends the loop on another member's place, frame N matches frame 0 only if
  the members agree on everything the renderer reads: sharp-edge flags, the
  split of every n-gon, and each per-object value a material reads, such as
  `Object Info > Random`, tone offsets and wear flags. Build orbit members from
  one template and triangulate any n-gon whose split could differ. Vertex
  closure passes while the seam flickers. The loop-seam check renders
  frame N and frame 0 of each animated pass and compares them; the contact
  chamber's `review_chamber.shading_closure` compares every corner normal and
  those values and names the part.
- **Move between rest poses on one curve, solved closed.** Turns about fixed
  axes in sequence read as x then y. Run the part along one curve in
  rotation-vector space, eased in and out, with an overrun of a few percent and
  a roll back for weight. Fix the ends that matter, the net rotation that
  closes the loop and any rolling contact totals the hardware was sized from,
  give the curve one number per constraint, and solve them at import so the
  frames compose exactly. Take the alias bound at the peak step, which an
  overrun can move into the roll back. Off a fixed axis no `teeth * turns`
  formula applies, so measure each periodic detail directly, as the largest
  distance any of its points moves in one frame over the detail's own pitch,
  under 0.5. `cc_parts._solve_turn_path` in the contact chamber is the worked
  example; the largest in its v4 is 0.49, on the sphere's patch rivets.
- **A loose part with weight visibly swings at game size.** Cloth, a tail, a strap or anything
  else hanging free trails the body that carries it and keeps moving after it, side to side as
  well as fore and aft. A loose part that follows the body rigidly reads as part of the body. Drive
  it as a damped chain from its carrier's motion, close the loop on its periodic steady state (next
  rule) rather than fading the swing out at the seam, and judge the swing on the shipped sheet,
  not in a close-up. The owner asked a running figure's censored member to "have movement and weight as
  if the large front tail existed", then "Why doesn't it flop around more as he is running. It's
  too straight" and "So long as it swings left and right as he is running too".
- **A damped response to a periodic drive is solved as its periodic steady
  state.** Started from rest at frame 0, a spring carries a start-up transient
  and frame N differs from frame 0; fading the transient out stills the part
  near the seam. Sum the response to every earlier cycle of the drive instead.
  For each mode, the response to the kick k cycles before the latest is the
  latest kick's response scaled by `exp(-γkT)` and turned by `ωkT`, so the
  sum is a geometric series with a closed form, and frame N is frame 0 with
  no fade. Contact chamber v4 solves its catalyst pack (swinging -14.8 to
  15.1 degrees) and rings (10.7 to 21.1) this way, and its loading arm as ten
  modes of a string pinned at both ends,
  3.73 tiles long, each summed over every earlier strike, the recoil peaking
  at 0.04 tile. Its geometry closes at 0.00027 px. The closed impulse below
  fits only a swing that dies inside the gap before the next kick.
- **A member of a k-fold orbit is solved over k loops.** It ends each loop on
  its neighbour's place, so it reaches every place in the orbit, and repeats
  the drive it feels there, only after k loops. Solve one member's response
  over k loops of the drive and give member j that solution shifted by j
  loops; member j at frame N is then in member j + 1's frame-0 state. The contact
  chamber v4's catalyst rings ride a threefold orbit and are solved over
  three loops, their largest step between frames 5.2 degrees.
- **A damaged part's motion is a closed impulse.** A jammed fan tries, hits
  and springs back: a quick rise to the stop, then a damped swing
  `exp(-γs) (A cos ωs + B sin ωs)` faded to exactly zero before the next try,
  so the loop closes whatever the constants. Assert the tries do not overlap,
  and vary their timing so the fault does not read as a metronome.

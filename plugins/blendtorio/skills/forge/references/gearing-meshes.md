# Gearing and motion — meshes, linkages and springs

- **Gears are involute** (`forge/gear.py`): an involute pair is conjugate, so
  centre distance is the pitch-radius sum, measured **in the plane they rotate
  in**. They still must be coplanar and **phased** (`cooperage.meshing_phase`);
  spend `backlash` rather than shaving the tooth. Undercut is a hard limit —
  below `2*addendum/sin²(alpha)` teeth the generator refuses; a meshing train
  shares one pressure angle. A stubby tooth comes from a **short addendum**,
  never from width. A long roller gets `twist_deg` + `slices`; two helical
  parts mesh at every section when their twists are equal and opposite.
- **THE SMALLEST PINION A WHEEL CAN DRIVE IS A PROPERTY OF THE PAIR, AND THREE
  BOUNDS SET IT.** `undercut_limit` is the rack bound — whether a hob can cut
  this tooth at all — and it is *not* the bound that decides whether two
  particular wheels mesh. Check the pair with `forge.gear.check_pair`:
  **tip interference** (`tip_interference_limit` — the wheel's tip must stay
  inside the interference point of its partner, and that tightens as the partner
  shrinks while the wheel does not change), and **contact ratio**
  (`contact_ratio` — under 1.0 base pitches the mesh lets go between teeth,
  which is not a gear however good the outline is). Both are answered by raising
  the pressure angle. **The third is not: a blunt enough flank makes a
  full-depth tooth so wide at the root that adjacent fillets overlap and
  `outline` refuses to cut it** — at the default 0.30-module fillet a 24-tooth
  wheel stops cutting above 32°. Say which of the three you hit before calling a
  tooth count impossible.
- **AN INVOLUTE PAIR STAYS CONJUGATE AT ANY CENTRE DISTANCE — AND CONTACT RATIO
  IS WHAT BOUNDS THAT, NOT CONJUGACY.** The flank is generated from the *base*
  circle, so opening the centres just moves the pitch circles onto a new radius
  of the same base circles: the operating pressure angle rises
  (`cos α' = a·cos α / a'`), the backlash rises by `2·(a'−a)·tan α'`, and the
  velocity ratio stays exactly constant. That is why involute teeth are
  interchangeable and centre-distance tolerant, and it is the *whole* of what the
  famous property says. It does **not** say the pair keeps transmitting
  *continuously*: the line of action grows while the tip circles do not, so
  `contact_ratio` falls, and below 1.0 there are instants with no tooth pair
  touching. **So "we can open the centres" is a claim with a number attached, and
  the number is usually tiny.** A low-tooth-count stub pair has almost nothing to
  give — the crusher's 12×12 at 24° on a 0.80 addendum starts at ε = 1.104 and
  reaches ε = 1.000 after **0.012 tiles**, 0.4 px at shipping scale, against the
  2 px it takes to see a shift at all. Derive both ends before designing any
  mechanism that moves a meshing pair (spring relief, adjustable nip, a swinging
  bearing); the visible window and the conjugate window frequently do not meet.
- **CONTACT RATIO IS THE BUDGET A SPRING-RELIEVED MESH SPENDS, AND ADDENDUM IS
  WHAT BUYS IT — BUT THE TIP LAND SETS THE CEILING, NOT UNDERCUT.** If the
  window above does not open, the lever is ε, and ε is bought with tooth depth.
  Two traps, both measured on the crusher's 12×12 at module 0.0967:
  **(1) a LOWER pressure angle is wrong in both directions.** It raises ε at a
  fixed addendum, but the undercut bound `2·add/sin²α` takes the addendum away
  faster than ε rises, so the net is a loss — 20° caps that pair at ε 1.064
  against the 1.104 it already had. Raising α buys addendum fast.
  **(2) it stops paying at the tip land.** Past ~25° the undercut bound allows
  an addendum whose tooth would run to a knife edge, so `_clamped_tip` pulls the
  tip back *in* and the clamped tip then FALLS with α. **ε peaks in the
  interior** — sweep it, do not extrapolate, and use the clamped tip or the
  curve comes out monotonic and wrong. Best possible roof on that pair: 0.0499
  tiles at α 25, against a 0.0625 floor. When the peak still misses, the window
  cannot be opened by tooth *form* at all — only by tooth count or module.
- **WHEN A MOVEMENT IS TOO SMALL TO SEE, AMPLIFY IT WITH A LINKAGE — NEVER
  EXAGGERATE THE MOVEMENT.** The mechanism that has to be legible and the part
  that has to move are not required to be the same part. If physics or a mesh
  bound caps a travel below the ~2 shipped px visibility floor, put a lever
  between it and something that is free to move further: a bell crank with a
  short input arm and a long output arm is real machinery (roll crushers,
  presses and relief valves all use one, precisely because a stiff spring's
  working stroke is too short to sit on the load), so this buys legibility
  without lying about the machine. Three rules, all paid for on the crusher:
  **(1) derive the ratio from the geometry at every frame, never from the arm
  quotient** — the crank swings off square through the stroke, so the arms said
  6.615 and the screen said 4.73, a 39% overstatement, and the projection takes
  its own cut because a tip travelling in z is worth `cos45` of one travelling
  in x. Solve the linkage a second way in the build's tests. **(2) The output
  member's length is usually solved by what it has to land on**, not chosen —
  there the spring had to stand on the one iron pedestal in reach, and reaching
  0.06 tiles past it cost 276 raycast samples of a protected masonry read.
  **(3) A rigid linkage cannot put its two ends out of phase, so do not claim
  it does.** What lags is the whole assembly behind the event that drove it;
  what stops the output tracking the input proportionally is the linkage's own
  non-linearity. Inventing a phase difference between two parts that are pinned
  together is a lie the first viewer of the crank will see.
- **A COIL SPRING IS A PERIODIC PATTERN ALONG ITS OWN AXIS, SO IT ALIASES LIKE
  A GEAR.** Compress it faster than **half a coil pitch per frame** — measured
  at the TIGHTEST state, where the pitch is smallest — and the coils read as
  travelling the wrong way while the spring shortens. On the crusher a 2-frame
  attack moved the free end 2.55 px against a 1.42 px half-pitch and had to be
  opened to 4 frames. The lever is the attack or the coil count, not the
  travel. Animate it as one mesh with a keyed **scale** along its own local
  axis, plus a keyed rotation if its moving end is carried on an arc; a spring
  rebuilt per frame is N meshes the packer never hears about. And **both end
  cups must be NARROWER than the coil** — a cup wider than the spring caps the
  end coil at 45° and what is left is a bright drum between two dark discs,
  which is also the honest fitting, since a compression spring is located by a
  spigot inside its bore.
- **THE BOUND THAT STOPS A TOOTH GETTING DEEPER IS USUALLY A READ BOUND.** A
  tooth narrows toward its tip and deepening it narrows the tip further, so
  before undercut bites, the **tip's chordal thickness** falls under what the
  game can draw: hold ≳1.5 shipped px (3 px at 64 px/tile) or the crest
  is a wire and the bevel has nothing to work with. `forge.gear`'s own
  `tip_land` defaults to 0.15 modules — under 2 px on a small module — so it
  will *not* save you; assert the pixel width yourself. On the crusher this
  capped the addendum at 0.887 while undercut allowed 0.993. **Report which
  bound stopped you**, and check the depth against the assemblies keyed to
  `r_tip` as well: there, the feed hopper's mouth was a second hard ceiling, so
  tooth depth and mouth width were one constraint rather than two.
- **A gear in two meshes only gets to choose its phase ONCE.**
  `cooperage.meshing_phase` assumes the driver has a tooth pointing down the
  line of centres — true of the pair it was phased for, false of every other
  pair it is in. Use `cooperage.meshing_phase_from` for the second partner. A
  correct centre distance, module and pressure angle will still not mesh.
- **Decouple a mass from its drive pinion and its size stops being a mesh
  constraint.** A flywheel keyed straight onto a train wheel has its diameter,
  its position and its screen height welded into one number: the pitch sum. Give
  it a **shaft of its own with a small pinion on it** and only the pinion is on
  a circle — the mass is then bounded by the ground and by the frame, which are
  usually far weaker constraints. **Choosing which gear the pinion takes is the
  real decision**, and it is a search: walk the bearing arc on every candidate
  driver, because the driver's *axis height* is what decides how big the mass
  can be. The crusher's stone went 1.65 → 1.98 tiles across and 2.88× in volume
  by moving one mesh from an axis at z 2.34 to one at z 1.36.
- **Speed, though, does not come with it.** `E = teeth × revs_per_loop` is the
  same on both members, so **E belongs to the driver**: picking the gear picks
  the ceiling, and `N = E / T` with `T` floored by the three bounds above. On
  the crusher the low axis that made the stone large passes E = 6 where the high
  one passes 9, so the stone got 2.88× the mass at exactly the same speed. Say
  so plainly rather than claiming a ratio the arithmetic does not support.
- **Conjugate is a constraint, and the aperture it forbids is the radial one.**
  Centre distance *is* the pitch-radius sum, so a meshing pair has **no gap
  between its bodies** at any size. It says nothing about a gap **along the
  axis**: make the pair a **herringbone** and the relief groove where the two
  hobs run out at the apex is a real hole, on both rotors at the same station,
  with both halves sweeping the charge into it. That is the way to give a
  crusher, sizer, mangle or rolling mill a visible route out *without* giving up
  the mesh — and the mesh is what makes a rotor read as toothed at all. Size it
  against the **visible floor**, `gap − (r_tip − r_relief)`: at 45° a groove
  hides its own depth behind its front wall, so cutting deeper widens the hole
  and *narrows* what is seen of it. Relieve to the tooth root, no further, and
  make the floor dark. Measure it with `--stage occlusion`; the crusher's is
  1.267% of the sprite. `LEARNINGS`, 2026-08-01.

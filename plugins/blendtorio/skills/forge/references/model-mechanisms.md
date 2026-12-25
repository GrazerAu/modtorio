# Mechanisms and motion

Use for mechanisms, animation, states, recipe tint and inserters. Sizes assume 64 px per tile.
Vanilla measurements cover Factorio 2.0.77 to 2.1.25.

## Form

- One static mass carries the silhouette in every frame. Build it from overlapping masses of
  different sizes, each with its own finish; one plain box or parallel slabs of one height fail.
- Keep the outline inside the footprint without squaring it: step it, cut corners, break its top
  edge. Vanilla reaches at most 0.23 tile past a side.
- Show each mechanism through an opening in the static mass (a rim, bay, window or housing
  mouth). A mechanism in the open, or an opening showing ground or an empty cavity, fails.
- Each mechanism is a whole part with one job; the count follows the work (crusher 1, recycler 3,
  foundry 7). A plain cylinder reads unfinished: add a cast shoulder, foot flange, webs, hoses.
- Cover the static mass in small detail: cables 2 to 3 px thick, bolts, grilles, springs, seams,
  lamps. About a fifth of the pixels are near black, in recesses and gaps, never on a lit face.
- One paint per building, with small saturated accents on moving parts and controls.

## Detail inside the outline

`forge diag richness <build> --source <candidate.blend>` (or a packet's `richness.json`) measures
the luma gradient inside the silhouette, eroded 3 px, on frame 0. Vanilla machines read a
`grad_mean` of at least 13.7 and a `share_over_8` of at least 0.54 (foundry). This is a hint and
passes nothing. Vanilla earns it with hard-edged parts and dark gaps; soft bevels
on every edge lower it, and material noise raises it without adding a part, so judge beside
vanilla too.

## Motion

- Declare each Timber Shaft port's moving mesh in both builds, e.g.
  `line_shafts=(("Shaft through rod", "X"),)`. In the north pose X runs east-west and Y
  north-south. Turn under 180° per sample. Forge checks positive world rotation in every
  rendered facing, including previews.
- Continuous work is a continuous loop of rotating parts; batch work is a stroke cycle that starts
  and ends in the closed pose. Make every frame a plausible machine at rest; an `idle_animation`
  needs the frame count of `animation`.
- Aim for vanilla's 41 to 73% of opaque pixels changing.
- A continuous loop moves the visible surface about 1 px a frame and ends on one repeat of the
  pattern. Choose tooth count, radius and frame count together.
- A stroke cycle uses 64 or 128 frames, eases both ends of each stroke on one curve solved closed,
  and overlaps strokes so something moves in nearly every frame. `forge.bl.anim.overshoot` fails
  a settle step above half the main run's peak. Key a sound accent to each impact with
  `working_sound.sound_accents`.
- A moving build declares `CLEARANCE_ALLOW` in its adapter so `forge run` enforces the cycle
  clearance gate. Do not write a separate collision sweep.

## Loop length

A crafting machine draws `animation_speed` times `animation_progress` (default 0.5) frames a tick
at 60 ticks a second, times its crafting speed unless `match_animation_speed_to_activity` is
false. Every layer runs at the first layer's speed. Choose `animation_speed` from the loop length
wanted at base speed. Where `crafting_speed` times `animation_progress` passes 1, 2.1 slows the
machine; measure that loop in game (`forge ingame loop`). Smoke with `constant_speed` ignores the
machine's speed. Crusher: 48 frames at 0.5, 3.2 s; recycler: 64 frames at 4 with speed 0.5, 1.07 s.

## Where the work shows

Choose one strategy and keep the rest of the body still:

| Strategy | Vanilla | Motion share | Fits |
|---|---|---|---|
| The mechanism is the body | electromagnetic plant, recycler, centrifuge, crusher, foundry | 41 to 85% | pressing, crushing, casting, spinning |
| One mechanism in a well | assemblers, electric drill, pumpjack, steam engine | 20 to 47% | assembly, extraction, crank or beam |
| Process behind a window | chemical, cryogenic plants, biochamber | 4 to 14% | chemistry, fluids, growth |
| Still body, working fire or glow | furnaces, boiler, heating tower | 0% body | burning, smelting, boiling |
| Light only | lab | 45% light | research, signalling |

Group moving parts into one compact region or a few small ones so the overlay stays small; Forge's
split ships frame 0 held plus the changing tiles (`render-output.md`). Model an arm that sweeps
over a still body as separate objects. Plan tiers as the same motion and outline with different
materials. A higher tier adds parts and speed, not frames.

Show material only as fluid, dust, glow or smoke in its own layer, never as modelled items, and
only the middle stage: one sprite serves every recipe.

## Hide the restart

The seam ratio (last-to-first change over the median neighbouring change) is at or under about 1
in vanilla. Use one technique per moving part:

| Technique | Example |
|---|---|
| Turn by one pattern pitch | chemical plant blade, furnace fan, crusher teeth |
| Return along a closed path | assembler arm, crank, pumpjack beam |
| Hold a pose across the restart | heater, electromagnetic plant rest pose |
| Reset behind an occluder | foundry crucible behind its kerb wall |
| Restart under a light peak or flicker | biolab, lab, furnace fire |

Design the occluder with the mechanism and model it in the massing. Never play a rotating part
back and forth.

Every sub-loop played with `repeat_count` divides the master loop; a part that cannot gets a
`frame_sequence` of the master loop's length. Forge's split stores each distinct frame once and
writes the `frame_sequence`. Chain state segments whose ends match. Use motion blur for fast
rotation. Set `animation_random_start_frame` only on a loop that closes, and
`allow_reducing_frames` only where every second frame still reads and closes.

## States and passes

Write what each state draws in the brief: idle (no `idle_animation` stops on any frame), stopping
(`fadeout` or not), day (`draw_as_glow` draws by day and night), night (`draw_as_light` and
lights), frozen (`frozen_patch`, `reset_animation_when_frozen`). Give the working state a signal
beside the motion, such as a small status lamp.

| Vanilla layer | Forge pass |
|---|---|
| Main, held base plus animated overlay | base pass, split by Forge |
| `draw_as_shadow` | shadow pass, held with `pass_frames=(('shadow', 1),)` unless a part leaves the silhouette |
| Working lights, `draw_as_glow`, `fadeout` | glow pass, `glow_role='working'` |
| Status lamp | an emitter in the glow pass |
| Smoke, steam, sparks | smoke pass, `smoke_role='working'` |
| `apply_recipe_tint` parts | a tint pass per channel (`model-glow.md`) |
| Pipe stubs | the connection kit (`model-connections.md`) |

- Never model smoke or steam into the body: every idle building would smoke. A burning
  building's smoke rises from a chimney, smoke hole or shaft top in the massing.
- Animate the shadow only when a part leaves the silhouette.
- Render every direction whose sides differ; share renders where they match (`FixedView`,
  `AxisCardinalViews`, `CardinalViews`).

## Recipe tint

Tint fluid, foam, glow, smoke and dust, never structure. Plan channels as a set: liquid primary,
foam or second fluid secondary, smoke tertiary and quaternary. A layer drawn only by recipe tint
vanishes on a recipe without one, so set `default_recipe_tint` and `recipe_not_set_tint`.

## Gearing and aliasing

- Anything that spins keeps its origin on its axis (`bm.spin_driver`, `bm.gear_turns`). Nothing
  round spins about X and nothing flat lies in YZ: they project to zero width.
- A whole number of teeth loops the gear, not its decorations. Below one revolution per loop,
  `folds * turns` is whole for every attached part. Never attach seeded rubble or a
  `mod.displace` to a part that turns a fraction of a revolution; put wear in the material in
  the part's own frame.
- Nothing toothed advances more than half a pitch per frame at the peak frame:
  `teeth * turns / frames < 0.5`, or it runs backwards. A smooth solid of revolution cannot alias;
  its mark (a band or boss) takes the bound with its own fold, so a low fold buys speed.
- A gear's speed is bounded by its mesh: `E = teeth * revolutions_per_loop` is shared by both
  members, so step-up ratios are quantised. Derive the legal set before choosing.
- A pattern aliases; a tessellation does not, but both must wrap.
- A flywheel or governor means the rigid train runs at a constant rate. A surge
  (`bm.spin_driver(bites=, amp=)`) gives every geared part the same `bites` and `amp`, checks all
  frames, and caps `amp` at `0.5/mean - 1`.
- Remove a motion parameter rather than zeroing it.
- A loop closes on shading too: orbit members share one template, n-gon splits and per-object
  material values.
- Move between rest poses on one curve in rotation-vector space, eased, solved closed. Off a
  fixed axis, measure each periodic detail's per-frame travel over its pitch, under 0.5.
- A loose hanging part visibly swings and trails its carrier. Solve a damped response as its
  periodic steady state (a geometric series per mode), not a faded transient; a k-fold orbit
  member is solved over k loops. A jammed part's motion is a closed impulse.
- What moves together is one object with its look pinned to it (recipe
  `technique-machine-grime.md`). A deforming part's wear is laid down at rest.

## Meshes, linkages and springs

- Gears are involute (`forge/gear.py`), coplanar, phased (`cooperage.meshing_phase`, and
  `meshing_phase_from` for a second partner) and share one pressure angle. Spend backlash rather
  than shaving teeth. Check a pair with `forge.gear.check_pair`: undercut, tip interference and
  contact ratio; a blunt flank can also make fillets overlap. Say which bound you hit.
- Opening a pair's centres keeps it conjugate but lowers the contact ratio, usually within a
  fraction of a pixel. Contact ratio peaks at an interior pressure angle; sweep it.
- Hold the tooth tip at about 3 px at 64 px a tile.
- A meshing pair shares one module over the whole face; graded teeth are illegal. A
  herringbone's hand is fixed by rotation and is opposite on a counter-rotating pair; its relief
  groove gives a visible gap along the axis.
- Amplify a too-small movement with a linkage, never by exaggerating the movement. Derive the
  ratio from the geometry at every frame and solve it a second way in tests.
- A coil spring aliases like a gear: compress it under half a coil pitch per frame at its
  tightest. Animate it as one mesh with keyed scale; end cups are narrower than the coil.
- Before growing a part that cannot be seen, move it: raycast with `--stage occlusion`.

## Inserters

Forge has no inserter rig, view contract or Lua output; build sheets to these rules and write the
graphics fields by hand.

- The arm is three sprites the engine places, turns and stretches every tick: upper arm
  (`hand_base_picture`, 32 x 136, scale 0.25), forearm open and closed (72 x 164) and a shadow
  each. Draw each part as a straight bar on the sheet's centre column, symmetrical, reaching both
  edges, with nothing whose proportions matter along its length. The engine scales length 0.30 to
  1.63 times and never width.
- Keep open and closed forearms the same height with the finger bar on the same rows.
- The platform is a 4-frame `Sprite4Way` of 105 x 79 at scale 0.5, shift `util.by_pixel(1.5,
  6.5)`, its shadow baked into the sheet. Each frame's leg points to the drop side.
- Arm shadows are pure black at alpha 128 to 170, sharing their part's outline.
- Tier colour goes on the platform, upper arm and forearm stem; fingers stay steel and brass.
- Check in game: `forge ingame inserter run --project <id> --entity <name> --override <json>`
  writes a chest-to-chest GIF. Look for elbow gaps, off-line art, ovals at full reach, a jump on
  the open/closed swap and a shadow that separates.

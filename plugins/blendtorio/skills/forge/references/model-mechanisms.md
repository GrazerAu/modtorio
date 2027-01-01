# Mechanisms and animation

Read when: designing moving machine parts, setting up animation loops, splitting passes, wiring
recipe tints, building gears or springs, or making inserters. All pixel sizes below assume
`64 px` per tile (vanilla measurements come from Factorio `2.0.77` to `2.1.25`).

## Machine form

- **Hold one steady outline while moving:** Keep the outer silhouette stable across frames, and
  overlap masses of different sizes and materials. A plain box or equal-height parallel slabs fail.
- **Break up the silhouette:** Step heights, chamfer corners, and vary elevations. Vanilla machines
  extend up to `0.23` tile past their side footprint edge.
- **Mount every drive visibly:** Show what holds and drives each moving part, framed inside a rim,
  bay, vessel, or housing. Through a working opening, show the mechanism or the inside of the
  vessel. Ground may show between separate legs or supports.
- **Give each mechanism one clear job** (vanilla counts: crusher 1, recycler 3, foundry 7). Never
  leave plain smooth cylinders — break them up with shoulders, flanges, ribs, or hoses.
- **Small details and dark gaps:** Add `2` to `3 px` cables, bolts, grilles, springs, seams, and
  status lamps. Near-black recesses and gaps make up roughly a fifth of vanilla machine pixels,
  letting lit faces stand out. Use one main paint colour with small bright accents on moving parts
  and controls.

## Detail inside the outline

`forge diag richness <build> --source <candidate.blend>` and `richness.json` measure brightness
contrast `3 px` inside frame 0's silhouette. Vanilla machines reach at least `13.7` `grad_mean`
and `0.54` `share_over_8` (foundry). Still judge crisp edges and dark gaps by eye — soft bevels
can lower these advisory scores while surface noise can artificially inflate them.

## Motion basics

- **External line shafts:** Declare every Timber Shaft port's spinning mesh in both builds, e.g.
  `line_shafts=(("Shaft through rod", "X"),)`. In the north facing, `X` runs east–west and `Y`
  runs north–south. Keep rotation under `180°` per sampled frame; Forge checks positive world
  rotation in every rendered facing and preview.
- **Continuous loop vs stroke cycle:**
  - Continuous machines rotate smoothly at steady speed (move visible surfaces about `1 px` per
    frame and end on one exact repeat of the teeth or pattern; pick tooth count, radius, and frame
    count together).
  - Batch machines run a `64`- or `128`-frame stroke cycle that starts and ends closed. Ease both
    ends of each stroke on one closed curve, and overlap strokes so something moves on nearly every
    frame. `forge.bl.anim.overshoot` fails any settle bounce larger than half the main stroke's
    peak. Sync impact sounds with `working_sound.sound_accents`.
- **Idle frames and motion share:** Make every frame look believable if the machine stops on it
  (an `idle_animation` must have the same frame count as `animation`). Aim for vanilla's range of
  `41%` to `73%` of opaque pixels changing during a cycle.
- **Clearance:** Declare `CLEARANCE_ALLOW` in the build adapter so `forge run` runs the cycle
  clearance gate automatically. Do not write your own separate collision sweep.

## Loop length

At `60` ticks/s, a crafting machine advances `animation_speed × animation_progress` (default `0.5`)
frames per tick, multiplied by `crafting_speed` unless `match_animation_speed_to_activity` is
`false`. The first layer sets the speed. At crafting speed `1`, `48` frames at `0.5` take `3.2` s.
In Factorio 2.1, when `crafting_speed × animation_progress` exceeds `1`, the engine slows playback
— always time the loop in game. Smoke with `constant_speed` ignores crafting speed.

For any turning or repeating part, set the poses per turn using the
[even rotation recipe](../../model/recipes/technique-even-rotation-loop.md).

## Where the work shows

Pick one clear way to show the machine working and leave the rest of the body still:

| Strategy | Vanilla examples | Changing pixels | Best for |
|---|---|---|---|
| The mechanism is the body | electromagnetic plant, recycler, centrifuge, crusher, foundry | 41–85% | pressing, crushing, casting, spinning |
| One mechanism inside a bay | assemblers, electric drill, pumpjack, steam engine | 20–47% | assembly, drilling, cranks, beams |
| Process behind a window | chemical plant, cryogenic plant, biochamber | 4–14% | chemistry, fluids, biological growth |
| Still body with working fire/glow | furnaces, boiler, heating tower | 0% body | burning, smelting, boiling |
| Light only | lab | 45% light | research, signalling |

- Cluster moving parts into one compact region (or a few small ones) so the animated overlay stays
  small — Forge's sheet splitter keeps frame 0 still and exports only the changing tiles
  (`render-output.md`). Model sweeping arms as separate objects over the still body.
- Keep tiers sharing the same outline and motion; distinguish higher tiers with materials, added
  parts, and faster speed rather than extra frames.
- Show work that makes sense for every recipe: hold a stone in a scoop or a blank under a press
  until the next part takes it, and show the tool breaking, shaping, or joining it. Keep each solid
  piece one size from entry until a tool breaks or shapes it; if it does not fit, widen the opening
  or change its path. Fill hoppers and chutes to a real depth, and let pieces appear or vanish only
  behind a solid cover or deep in a dark mouth. Use recipe tint when only colour changes, or a
  neutral cue when no single solid fits every recipe.

## Hide the loop restart

In vanilla, the jump from the last frame back to frame 0 stays at or below a normal frame step
(seam ratio = last-to-first change divided by median neighbouring change, `<= ~1`). Pick one clean
way to hide the seam for every moving part:

| Technique | Vanilla example |
|---|---|
| Turn by one repeating pitch | chemical plant blade, furnace fan, crusher teeth |
| Return along a closed path | assembler arm, crank, pumpjack beam |
| Hold a still pose across the restart | heater, electromagnetic plant rest pose |
| Reset behind a solid cover (occluder) | foundry crucible behind its kerb wall |
| Restart under a bright flash or flicker | biolab, lab, furnace fire |

- Design any occluder wall right in the massing pass. Never ping-pong a rotating part backward.
- Any sub-loop using `repeat_count` must divide the master loop's frame count evenly; otherwise use
  a `frame_sequence` matching the master length (Forge's splitter stores each unique frame once and
  generates `frame_sequence`).
- Chain state segments only where end poses match. Use motion blur for very fast rotation.
- Set `animation_random_start_frame` only on a seamlessly closed loop, and `allow_reducing_frames`
  only if dropping every second frame still reads cleanly and closes without a jump.

## States and render passes

List every visual state in the brief: idle (with no `idle_animation`, the machine can pause on any
frame), stopping (`fadeout` or instant stop), daytime (`draw_as_glow` shows by day and night),
nighttime (`draw_as_light` and point lights), and frozen (`frozen_patch`,
`reset_animation_when_frozen`). Give working machines a clear secondary cue, like a status lamp.

| Factorio layer | Forge render pass |
|---|---|
| Main body (static frame + animated tiles) | `base` pass, split automatically by Forge |
| `draw_as_shadow` | `shadow` pass; hold at 1 frame via `pass_frames=(('shadow', 1),)` unless moving parts change the outer silhouette |
| Working lights (`draw_as_glow`, `fadeout`) | `glow` pass with `glow_role='working'` |
| Status lamp | emitter inside the `glow` pass |
| Smoke, steam, sparks | `smoke` pass with `smoke_role='working'` |
| `apply_recipe_tint` layers | one `tint` pass per colour channel (`model-glow.md`) |
| Pipe stubs and fittings | connection kit (`model-connections.md`) |

- Never bake smoke or steam into the main body, or idle buildings will keep smoking. Route burner
  smoke out of a real chimney, vent, or flue planned in the massing.
- Animate the shadow pass only when a moving part crosses outside the resting silhouette.
- Render only the directions that actually look different; reuse identical views with `FixedView`,
  `AxisCardinalViews`, or `CardinalViews`.

## Recipe tint

Apply recipe tint to moving material, foam, glow, smoke, and dust — keep the building structure
untinted. Plan colour channels consistently: liquid on `primary`, foam or a second fluid on
`secondary`, smoke on `tertiary` and `quaternary`. A tint-only layer disappears on recipes that
do not define colours, so always set `default_recipe_tint` and `recipe_not_set_tint`.

## Gearing and aliasing

- **Spinning origins and axes:** Keep every spinning part's origin on its rotation axis
  (`bm.spin_driver`, `bm.gear_turns`). Never spin a round part around X or put a flat wheel in the
  YZ plane — in the 45° camera both project edge-on to zero width.
- **Keep decorations aligned to the loop:** Turning by a whole number of teeth closes the teeth,
  not spokes or wear. If a part turns less than one full revolution per loop, `folds * turns` must
  be a whole number for every attached feature. Never put seeded rubble or `mod.displace` on a
  fractional-turn part; keep its wear in the part's own local material coordinates.
- **Prevent backwards-spinning teeth (aliasing):** No toothed or patterned part may move more than
  half a tooth spacing per frame at its fastest frame (`teeth * turns / frames < 0.5`), or it will
  appear to spin backward. Smooth turned solids do not alias; any mark on them (band, boss) follows
  the same rule using its own fold count, so fewer marks allow higher speed.
- **Quantised gear ratios:** Meshing gears share `E = teeth * revolutions_per_loop`, so step-up
  ratios come only in discrete legal fractions — calculate the legal set before picking tooth counts.
- **Patterns vs tessellations:** A discrete pattern can alias while a continuous tessellation does
  not, but both must wrap seamlessly across the loop.
- **Flywheels and speed surges:** A flywheel or governor keeps the rigid gear train at constant
  speed. If a machine surges (`bm.spin_driver(bites=, amp=)`), give every geared part the same
  `bites` and `amp`, check every frame, and keep `amp <= 0.5 / mean - 1`. Remove an unused motion
  parameter instead of setting it to `0`.
- **Shading closure:** Parts in an orbiting loop must match in shading too — share one template,
  consistent n-gon splits, and identical per-object material values.
- **Complex and swinging motion:**
  - Interpolate between rest poses on one eased, closed curve in rotation-vector space, and verify
    that every periodic detail moves less than `0.5` pitch per frame.
  - Let loose hanging parts visibly swing and trail their carrier. Solve damped motion as a true
    periodic steady state (geometric series per mode), not a decaying start-up transient; solve a
    k-fold orbit member across `k` loops. Model a jammed part's recoil as a closed impulse.
  - Join parts that move rigidly together into one object with local wear (`technique-machine-grime.md`).
    Anything that moves or bends uses the moving version of its material. Never bake it.

## Gears, linkages, and springs

- **Involute gears:** Build coplanar involute gears (`forge/gear.py`) with one shared pressure
  angle, phased with `cooperage.meshing_phase` (and `meshing_phase_from` for a second meshing
  partner). Spend backlash instead of shaving teeth. Validate every pair with
  `forge.gear.check_pair` (undercut, tip interference, contact ratio; watch for overlapping fillets
  on blunt flanks) and note which limit you hit.
- **Centre distance and tooth size:** Opening centre distance slightly keeps gears conjugate while
  lowering contact ratio (usually well under a pixel). Contact ratio peaks at an interior pressure
  angle, so sweep it. Keep tooth tips around `3 px` wide at `64 px/tile`.
- **Shared module and herringbones:** Meshing gears must share one module across the whole face
  (graded teeth are invalid). A herringbone gear's chevron direction follows its rotation and
  reverses on its counter-rotating partner; add a centre relief groove so the gap reads clearly.
- **Linkages:** If a real motion is too small to see at game size, amplify it with a real linkage
  rather than faking exaggerated travel. Derive the ratio from geometry at every frame and verify
  it a second way in tests.
- **Coil springs:** Springs alias just like gears — compress them by less than half a coil spacing
  per frame at peak compression. Animate a spring as one mesh with keyed scale, keeping end cups
  narrower than the coil.
- **Visibility before resizing:** Move a hidden part before making it larger; check visibility
  with the `--stage occlusion` raycast.
- **Kit drive belts:** Keep `forge.bl.kit` belt travel under half a tooth pitch per frame.

## Inserters

Build inserter sheets and write their Lua graphics fields by hand:

- **Arm pieces:** The engine rotates and stretches three sprites every tick: upper arm
  (`hand_base_picture`, `32 × 136`, `scale = 0.25`), open forearm and closed forearm (`72 × 164`),
  plus a matching shadow for each. Draw each piece as a straight, symmetrical bar centred on the
  sheet and touching both ends, with no details whose proportions break when stretched (Factorio
  stretches length from `0.30×` to `1.63×` and never stretches width).
- **Forearm alignment:** Keep open and closed forearms the exact same height with the finger bar on
  the exact same rows.
- **Base platform:** 4-frame `Sprite4Way` at `105 × 79`, `scale = 0.5`,
  `shift = util.by_pixel(1.5, 6.5)`, with the shadow baked into the sheet and each frame's leg
  pointing toward the drop side.
- **Shadows and tier colour:** Draw arm shadows in pure black at alpha `128` to `170` matching the
  arm silhouette. Put tier colour on the platform, upper arm, and forearm stem; keep fingers steel
  and brass.
- **In-game check:** Watch a chest-to-chest transfer in game for elbow gaps, misaligned bars,
  stretched ovals at full reach, jumps when opening/closing the grip, or separated shadows.

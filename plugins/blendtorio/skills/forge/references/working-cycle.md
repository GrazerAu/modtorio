# Working cycle

Read this to plan how a machine shows its work: which part of the sprite moves, what happens to
the material, how the loop restarts without a visible jump, what each machine state draws and
where the recipe colour goes. Write the answers in the brief's
[working cycle](briefs.md#working-cycle) section before modelling.
[machine-anatomy.md](machine-anatomy.md) covers the mechanisms and their openings, and
[gearing-drive.md](gearing-drive.md) covers gear ratios and loop closure.

The figures come from 27 vanilla machines, measured from their sprite sheets and prototypes in
the control workspace's `docs/evidence/vanilla-machine-animations-2026-11-25/` and
`docs/evidence/vanilla-building-animations-2026-10-23/`. The base, extraction and Space Age
machines were measured on 2.0.77. The 17 whose sprite folders differ in 2.1.25 were measured again
on 2.1.25, and seven of those changed: the three assemblers, the oil refinery, the centrifuge, the
pumpjack and the agricultural tower. The furnaces, offshore pump, steam engine, steam turbine and
electromagnetic plant keep identical sprite folders and their 2.0.77 figures. The crusher and
recycler were checked unchanged on 2.1.23, and the foundry was measured again on 2.1.23. A
pixel counts as moving when its luma varies by more than 4 levels or its alpha by more than 12
over the loop. Motion share is moving pixels over the opaque pixels of the composite drawn while
working.

The rules in short:

- Choose one way of showing the work, and keep the rest of the body still.
- Show the material as fluid, dust, glow or smoke in its own layer, never as modelled items.
- Hide every restart: turn by one pattern pitch, return to the start pose, hold a pose, move the
  part behind something, or put the restart under a light peak.
- Make every sub-loop divide the master loop.
- Decide what the machine shows when it is idle, stopping, frozen and at night.
- Put the recipe colour on fluid, foam, glow and smoke, never on the structure.

## How 2.1 cuts a machine into layers

2.1 draws most machines as a held base and one or more animated overlays. The base is one frame
with `repeat_count` equal to the cycle's frame count, so every layer runs on one clock. The
overlay holds only the part that moves:

| Machine | Base | Overlays | Overlay area over base | Base pixels that move |
|---|---|---|---|---|
| Assembling machines 1 to 3 | 196x184 to 200x192 | one rectangle over the gear well, 140x158 to 148x160, 64 frames | 68 to 71% | 39 to 46% |
| Agricultural tower | 228x330 | one rectangle over the dome, 192x168 | 71% | 21% |
| Chemical plant, east, south and west | 208x264 and similar | two small sheets, 62x90 to 90x68 | 20 to 24% | 3.6 to 4.9% |
| Oil refinery | 356x446 north | five to seven sheets, the largest 134x144 | 22 to 37% | 9 to 12% |
| Cryogenic plant | 380x396 | 18 sheets, the largest 106x186 | 34% | 13%, 17% with smoke |
| Boiler | 269x221 | the fire, 26x26 | 2.3% | 0.8 to 1.8% |

- Group the moving parts into one compact region or a few small ones in the massing, so the
  overlay stays small. A rectangle round the assemblers' gear well animates 39 to 46% of the
  machine from 68 to 71% of its area.
- Forge cuts the overlay for you. `split_passes` ships frame 0 held for the cycle plus the tiles
  that change, and `crop_passes` crops a sparse pass to its visible area
  ([sprite-memory.md](sprite-memory.md)). A design whose motion is spread over the whole body
  gains nothing from either.
- Where most of the body moves, the animated sheet is the whole sprite. The centrifuge (69%
  moving), the biolab (46%) and the lab (45%, all light) are single sheets, and the
  electromagnetic plant's state sheets cover its whole body over a small held base (85%
  moving).

## Where the work shows

Choose by what the building does. Each row is a strategy vanilla uses, with its measured motion
share.

| Strategy | Vanilla machines | Motion share | Fits |
|---|---|---|---|
| The mechanism is the body | electromagnetic plant 85%, recycler 61 to 73%, centrifuge 69%, crusher 41 to 49%, foundry 48% | 41 to 85% | mechanical work: pressing, crushing, casting, spinning |
| One mechanism in a well | assemblers 37 to 41%, electric drill 41 to 47%, pumpjack 24 to 35%, steam engine 20 to 28% | 20 to 47% | assembly, extraction, a crank or beam |
| Process behind a window | chemical plant 3.6 to 4.9%, cryogenic plant 12.9%, biochamber 13.5% | 4 to 14% | chemistry, fluids, growth |
| Still body, working fire or glow | stone and steel furnace 0% body with a fire window over 13.5 and 19.9% of the area, boiler 0% body, heating tower 0% body | 0% body | heat: burning, smelting, boiling |
| Light only | lab 45% of the sprite, all in its `draw_as_light` dome light; how it reads by day is not measured | 45% light | research, signalling |

- A furnace reads as working with no moving part. The stone furnace's fire covers 13.5% of the
  sprite and a still additive glow lights 62% of its front. The steel furnace adds a still rim
  light over 45% of the sprite.
- The boiler's body never moves. Its 64-frame fire covers 2.3% of the body, a still glow
  brightens 17 to 29% of it, and the burner's light intensity drives the alpha of both.
- Inside a window, a small part is enough. The chemical plant's tinted liquid and foam cover 3.5
  to 4.3% of the sprite and tell the recipes apart.
- A higher tier adds parts and speed, not frames. The three assemblers share one frame count and
  a 3x3 box, 32 frames in 2.0.77 and 64 in 2.1. In 2.0.77, tier 1 turns gears and rocks a lever,
  tiers 2 and 3 add an arm on a closed path, and tier 3 adds two rods that rise above the
  roofline. The 2.1 loops at base speed are 4.27, 2.84 and 1.71 s.

## Follow the material

Write one line in the brief for where the material enters, what happens to it and where it
leaves, then show only the middle stage on the sprite. Inserters and pipes carry the material in
and out, and one sprite serves every recipe, so vanilla draws nothing that changes with the
recipe except through tint.

- Fluid in a window, tinted by the recipe: the chemical plant's liquid stirred by a blade, the
  cryogenic plant's five fluid windows and its sample box, which fills with tinted fluid on
  frames 7 to 28, closes, sinks into a lit pit and rises again.
- Dust tinted by the resource: the electric drill's front dust covers 34 to 39% of the body at
  mean alpha 92, and the big drill's 33 to 37% at alpha 112.
- Molten metal as light: the foundry's lights layer holds the metal in the crucible and its glow
  on the casting ring, and is brightest during the pour.
- Smoke tinted by the recipe from the stack: the chemical and cryogenic plants and the recycler.
- Stock that never changes: ore in the foundry's skip hopper and scrap in the recycler's jaw.

A machine with batch work can show one batch. The foundry's 128 frames are one casting, from the
press closing to the pour. A continuous machine shows the process running. The chemical plant's
24 frames are one blade pitch through the liquid.

## Hide the restart

Measure a restart as the seam ratio, the change from the last frame to the first divided by the
median change between neighbouring frames. Vanilla loops and sub-loops measure 0.01 to 1.43, and
most are at or under 1, so the restart is no larger than an ordinary step. Forge's loop-seam gate
compares the frame the game draws after the last with frame 0
([gearing-drive.md](gearing-drive.md)). Use one of these:

| Technique | Vanilla example | Seam ratio |
|---|---|---|
| Turn by one pattern pitch, so the next tooth, blade or vane takes the first one's place | chemical plant: one blade leaves the window and the next enters; electric furnace fans: 4 frames for one 120 degree blade pitch; crusher: a whole number of tooth pitches (inferred from its surface travel) | 0.99 to 1.43 |
| Return along a closed path to the start pose | assembler arms; steam engine crank; pumpjack beam, 17 frames up and 23 down in 2.0.77 | 0.78 to 1.33 |
| Hold a pose across the restart | electric furnace heater: 5 of 12 frames identical; electromagnetic plant: rest pose between runs; cryogenic sample box: 44 held frames; electric drill: 6 held steps | 0.01 to 0.04 |
| Move the part out of sight to reset | cryogenic clamp: its 2.28 jump happens while the hose elbow hides it; foundry: the crucible drops behind the kerb wall and the press runs back under its housing | hidden |
| Put the restart under light or flicker | biolab: the lights are bright on frames 28 to 8, across the restart; lab: the restart falls on a dark frame of an irregular blink; furnace fires; boiler fire with random flicker | 0.36 to 1.43 |
| Ease into the rest pose | biolab: frame 28 is within 1.07 steps of frame 0 | 0.36 |

- Design the occluder with the mechanism. The foundry's kerb wall and press housing exist so the
  crucible and press can reset out of sight. Give each part that cannot loop a wall, a housing, a
  hood or a pit to reset behind, and model it in the massing.
- Do not play a rotating part back and forth. The burner drill plays its 32 frames forward then
  backward, and its auger and gears reverse every 64 ticks, although the sheet alone loops with a
  seam ratio of 1.17.
- Overlap the strokes so something moves in nearly every frame. The foundry's press, ring,
  crucible, skip, drum cap and flap move in overlapping spans.

## Long cycles from short loops

- Make every sub-loop played with `repeat_count` divide the master loop. The cryogenic plant runs
  sub-loops of 24, 48, 64, 96 and 192 frames on one still body, each layer with `repeat_count` of
  192 over its frame count. Each moving part is under 5% of the body. A part that cannot divide
  the master loop gets a `frame_sequence` of the master loop's length instead, as its sample box
  (71 frames) and clamp (88 frames) do.
- Replay a short loop with `frame_sequence` and save frames. The electric drill plays a 10-frame
  spin loop 15 times in a 195-step sequence that starts and ends on a held frame. The big drill
  fills 180 steps from 36 frames: 12 loop frames played 11 times, plus 12 entry and 12 exit
  frames shown twice each. Forge's split stores each distinct frame of a tile once and writes the
  `frame_sequence` that replays them, so a held pose or a repeated loop costs only its distinct
  frames, and a part that rests while another moves gets its own tile
  ([sprite-memory.md](sprite-memory.md)).
- Chain state segments whose ends match. The electromagnetic plant's eight visual states play 193
  drawn frames as a 431-frame cycle, and every boundary is 0.98 to 1.02 times the median step.
  Its idle picture is the warm-up's first frame. Forge does not write visual states. The
  consumer's prototype declares them, and each segment needs its own sheet.
- Use motion blur for fast rotation. The steam turbine's 8 blurred frames at one tick each move 21
  to 23% of the body in a 0.13 s loop.

## Speed, length and start frame

- Loop length at base speed follows [machine anatomy](machine-anatomy.md#loop-length): the
  crafting speed times `animation_speed` times `animation_progress` (0.5 by default) gives the
  frames drawn per tick. In 2.1 the assemblers and the refinery set `perceived_performance` with a
  minimum and a maximum. The API says only that it affects animation speed. Reading it as a clamp
  on the speed factor, as [machine anatomy](machine-anatomy.md#loop-length) does, is inferred.
- `animation_random_start_frame`, new in 2.1, starts each placed machine on a random frame, so a
  row of identical machines does not move in step. Vanilla sets it only on the three assemblers,
  whose loops close at seam ratios of 0.78 to 0.93. Set it only on a loop that closes. A sound
  accent then plays at a different moment on each machine, so a stroke cycle with impacts keyed
  to `sound_accents` may want it off (inferred, not observed).
- `allow_reducing_frames`, new in 2.1, lets the engine halve a frame count on weaker hardware or
  lower settings. Vanilla sets it on the burner drill's animations and the refinery's smoke. Set
  it only where every second frame alone still reads and closes.

## States

Decide what each state draws and write it in the brief:

| State | What vanilla does |
|---|---|
| Idle | A machine with no `idle_animation` is read as stopping on whatever frame it reached (inferred, not measured), so make every frame a plausible machine at rest. The lab's off picture is frame 0, a dark frame of its blink. The electromagnetic plant's idle picture is its warm-up's first frame. The centrifuge draws its drums as an `idle_animation` with `always_draw_idle_animation`. |
| Stopping | A working visualisation with `fadeout` fades out: the furnaces' lights, and in 2.0.77 the refinery's and the centrifuge's. One without it stops at once, like the electric furnace's fans. |
| Working, by day | A `draw_as_glow` layer "draws first as a normal sprite, then again as a light layer" (SpriteParameters), so it shows by day and at night. Most status lamps are a one-frame additive glow. The recycler's sits in its 64-frame light layer. |
| Working, at night | `draw_as_light` layers and `LightDefinition` lights are read as showing only at night (the API does not say). Ground light reaches 1.23 to 1.62 tiles past the south edge of the furnaces. The electromagnetic plant's arcs exist only on its light layer, so at night its glow carries the whole cycle. |
| Frozen | Space Age draws a one-frame `frozen_patch`. The foundry, assembling machine 1, the centrifuge and the electromagnetic and cryogenic plants set `reset_animation_when_frozen`. The API gives it no description, and reading it as a return to frame 0, so one frost pose matches, is inferred. |
| Idle with colour | The cryogenic plant's lower windows use `always_draw`, so they keep the recipe colour while idle. Its dome and tube masks fade out. |

- Animate the shadow only when a part leaves the silhouette. Assembler 3's rods change 6.2% of its
  shadow, the centrifuge's columns 8.5% and the electromagnetic plant's turning unit 26.2%.
  Assembler 2's shadow is one held frame in 2.1.
- Give the working state a signal beside the motion, such as the status lamp on the crusher,
  recycler, foundry, cryogenic plant and the 2.1 assemblers.

## Recipe and resource colour

`RecipePrototype.crafting_machine_tint` supplies four colours, primary to quaternary, and a
`WorkingVisualisation` takes one with `apply_recipe_tint`. A drill's layer takes
`apply_tint = "resource-color"`.

| Machine | Tinted parts and their share of the sprite |
|---|---|
| Chemical plant | primary liquid and secondary foam, 3.5 to 4.3%; tertiary and quaternary smoke above the stack |
| Cryogenic plant | primary and secondary in five fluid windows, 5.8%; tertiary and quaternary smoke, 4.6% |
| Biochamber | primary and secondary on an additive glow only, 28.7% and 2.0% of the body |
| Oil refinery, 2.1 | primary on five to seven fluid layers, 2.2 to 4.0% |
| Agricultural tower | primary on the plant mask, 19%; its source, read as the plant's tint, is unverified |
| Electric and big drills | resource colour on the dust, 33 to 39% |

- Tint fluid, foam, glow, smoke and dust. No vanilla machine tints its structure.
- Plan the channels as a set: liquid primary, foam or a second fluid secondary, smoke tertiary and
  quaternary, as the chemical and cryogenic plants do.
- Render each tinted part in its own pass, a `tint` pass for a glowing part and
  `tint_mode="lit"` for a lit surface ([glow-and-emissive.md](glow-and-emissive.md)).
- A layer drawn only by recipe tint disappears on a recipe without one, such as every foundry
  recipe. Give the graphics set a `default_recipe_tint`, and a `recipe_not_set_tint` for a machine
  with no recipe ([glow-and-emissive.md](glow-and-emissive.md)).

## Open questions

- How the engine plays `repeat_count` on a layer shorter than the cycle, and which settings
  trigger `allow_reducing_frames`, are not measured in game.
- The loop formula was measured in game on 2.1.23. The effect of `perceived_performance` limits on
  loop length is read from the prototypes, not measured.
- Visual-state durations are read as animation frames, from the electromagnetic plant's state
  table, not measured.

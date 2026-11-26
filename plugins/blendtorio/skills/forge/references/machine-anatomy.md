# Machine anatomy

Read this to design a crafting machine whose working state shows as moving parts: its static
mass, the mechanisms and the openings they work in, its motion plan and the passes that carry it.
The rules come from the Factorio 2.1.23 crusher, recycler and foundry. The control workspace's
`docs/evidence/vanilla-building-animations-2026-10-23/` measured them on 2.0.77. The crusher's and
the recycler's sprites are unchanged in 2.1.23, and the foundry, whose 2.1 sprites are cut into
different layers, was measured again on 2.1.23 with the same scripts
(`store:evidence/engine-rules-2-1-reprobe-2026-10-25`). Tone, lighting and size
targets are in [building-doctrine.md](building-doctrine.md). Gear ratios, aliasing and loop
closure are in [gearing-drive.md](gearing-drive.md). Material flow, hidden restarts, machine
states and recipe tint across 27 vanilla machines are in [working-cycle.md](working-cycle.md).
Sizes are pixels at 64 per tile.

## The three machines

| | Crusher | Recycler | Foundry |
|---|---|---|---|
| Footprint | 2x3 | 2x4 | 5x5 |
| Work | continuous crushing | batches of scrap | batches of castings |
| Static mass | open-topped box frame | hull and exhaust stack | cupola furnace |
| Mechanisms | 1, a pair of toothed shafts | 3, a jaw, a picker carriage and a lid | 7, a press, a casting ring, a crucible, a skip, an arm, a drum cap and a flap |
| Animation | continuous loop of 48 frames | stroke cycle of 64 frames | stroke cycle of 128 frames |
| Opaque pixels that change over the loop | 41 to 49% | 61 to 73% | 48% |
| Shadow | one frame, held | 64 frames, 8 to 9% of its pixels change | one frame, held |
| Light layer | a green lamp | a green lamp, an orange indicator and the light inside the open jaw | molten metal and its light on the ring, with a separate green lamp |
| Renders | two, one per axis | eight, four directions for each of its normal and flipped builds | one, with pipe stubs per direction |

## Form

- Give the building one static mass that carries the silhouette in every frame, such as the
  crusher's frame, the recycler's hull and stack or the foundry's furnace.
- Build that mass from several masses of different sizes that overlap and fit, each with its own
  finish, such as a cast box, a banded drum, a riveted housing and a patched plate. One plain box,
  or parallel slabs of one height, fails. The owner rejected the burner crusher's v8 on
  2026-10-22 as too boxy and parallel, with parts too thin and spindly.
- Keep the outline inside the footprint without squaring it to the footprint. Step it, cut its
  corners and let masses of different heights break its top edge. The most any of the three
  reaches past a side is 0.23 tile, the foundry's press housing.
- Show each mechanism through an opening in the static mass: a rim, a bay, a window or the mouth
  of a housing it slides out of. A mechanism standing in the open, or an opening that shows
  ground or an empty cavity behind a thin part, fails (owner, 2026-10-22). The crusher's teeth
  fill its box to the rim. The recycler's carriage crosses a bay full of machinery and its jaw
  opens onto scrap. The foundry's ring is full of moulds.
- A plain cylinder reads as unfinished. Give a housing a cast shoulder and a foot flange, join
  neighbours with cast webs, and add hoses, glands and junction boxes after the vanilla steam
  turbine.
- Make each mechanism a whole part with one job. The count follows the work, one on the
  crusher, three on the recycler and seven on the foundry.
- Cover the static mass in small detail: cables two or three pixels thick, rivets and bolts,
  grilles, coil springs, panel seams and lamps. The detail gate below measures it.
- Keep about a fifth of the pixels near black, in recesses and the gaps between parts, never on a
  lit face. In a six-colour quantisation of each of the three, the darkest colour, at a luma under
  about 12, holds 21 to 23% of the pixels. The tone band's dark neutral mass is a separate
  measure, of saturation ([building-doctrine.md](building-doctrine.md)).
- Use one paint per building, off-white on the crusher, olive on the recycler and rust red on the
  foundry. Put small saturated accents on the moving parts and the controls, such as the hazard
  stripes on the recycler's lid and jaw hood, coloured cables and a lamp.

## Detail inside the outline

The owner's verdict on the burner crusher's v9, "looks like playdough" (2026-10-23), has a
measurable part. `va_compare.py` takes the luma gradient inside the silhouette, eroded by 3 px so
the outline is left out, in levels per pixel, and the shares of interior pixels over 8 and over
16 levels. On frame 0 in 2.1.23, with a held base and its animated overlay composed into one
frame where the game splits them:

| Sprite | Gradient | Over 8 | Over 16 |
|---|---|---|---|
| Crusher, two axes | 22.0 to 24.8 | 0.65 to 0.71 | 0.48 to 0.52 |
| Recycler, four directions | 15.0 to 16.7 | 0.61 to 0.66 | 0.35 to 0.39 |
| Foundry | 13.7 | 0.54 | 0.30 |
| Assembling machine 2 | 23.3 | 0.72 | 0.49 |
| Chemical plant | 13.9 | 0.57 | 0.30 |
| Stone furnace | 20.7 | 0.77 | 0.51 |
| A burner crusher, v8 | 11.9 | 0.40 | 0.25 |
| A burner crusher, v9 | 10.9 | 0.41 | 0.22 |

- A machine passes at a gradient of at least 13.5 and an over-8 share of at least 0.52, just
  under the vanilla minimum. Both burner crusher candidates fail it.
- Vanilla earns these numbers with hard-edged parts, such as seams, bolts, ribs, grilles, cables
  and the dark gaps where parts meet. Smooth rounded masses and soft bevels on every edge lower
  them. Noise in a material raises the number without adding a part, so judge the render beside
  vanilla as well.
- Measure with `forge diag richness <build> --source <candidate.blend>`, or read `richness.json`
  in a review packet. Its `detail_gradient` row gives `grad_mean`, `share_over_8` and
  `share_over_16` on base frame 0 at 64 px per tile, beside the brief's vanilla peers when the
  game's data is configured. Without that data, compare with the table above.

## Motion

- Choose the animation by the work. Continuous work, such as crushing, is a continuous loop of
  rotating parts. Batch work, such as recycling and casting, is a stroke cycle that starts and
  ends in the closed pose.
- Make every frame a plausible machine at rest. None of the three declares an `idle_animation`,
  so a stopped machine shows whatever frame it reached. A prototype that adds one must give it
  the frame count of `animation`.
- Make the motion large. In the three, 41 to 73% of the opaque pixels change over the loop.
- In a continuous loop, move the visible surface about 1 px per frame and end the loop on one
  repeat of the surface pattern, which may be a fraction of a turn. The crusher's shaft surfaces
  travel 46 to 48 px over 48 frames, about a third of a turn. Choose the tooth count, the radius
  and the frame count together, so the travel over the loop is a whole number of tooth pitches.
  A continuous loop has no sound accents.
- In a stroke cycle, use 64 or 128 frames and give each stroke its own span, from 6 frames for
  the recycler's jaw shutting to about 38 for the foundry's press closing. Ease both ends of a
  stroke, as the recycler's carriage does, on one curve solved closed
  ([gearing-drive.md](gearing-drive.md)). Overlap the strokes so something moves in nearly every
  frame.
- Keep an overshoot small and slow: `forge.bl.anim.overshoot` over the move sampled at
  `anim.shipped_frames` fails a settle step above half the main run's peak.
- Key a sound accent to each impact of a stroke cycle with `working_sound.sound_accents`, a list
  of `{sound = ..., frame = N}`. The recycler's jaw moves at frames 14 and 60 and shuts at 63, and
  the foundry clamps at 39 and pours at 110.

## Loop length

- A crafting machine draws `animation_speed` times its graphics set's `animation_progress`
  (default 0.5) frames a tick, at 60 ticks per second, times its current crafting speed unless
  `match_animation_speed_to_activity` is false. Every layer of a layered animation runs at the
  first layer's speed. A loop's ticks are its frames divided by that rate, so choose
  `animation_speed` from the loop length wanted at base speed.
- Where `crafting_speed` times `animation_progress` passes 1, 2.1.23 slows the machine,
  undocumented, so measure that loop in game with the loop check (`scripts/ingame/loop_shot.py`,
  which holds the measured rule; [mod handoff](mod-handoff.md#in-game)).
  `perceived_performance` clamps the factor with a `minimum` and a `maximum`.
- Smoke with `constant_speed` ignores the machine's speed.

| | Frames | `animation_speed` | Crafting speed | Loop at base speed |
|---|---|---|---|---|
| Crusher | 48 | 0.5 | 1 | 192 ticks, 3.2 s |
| Recycler | 64 | 4 | 0.5 | 64 ticks, 1.07 s |
| Foundry | 128 | 0.16 | 4 | measured: its factor is 2 |

## Passes

Plan the passes before modelling. Each vanilla layer and the Forge pass that renders it:

| Vanilla layer | Prototype field | Forge |
|---|---|---|
| Main | first layer of `graphics_set.animation`; the foundry splits it into a held base and an animated overlay, as Forge's split does ([sprite-memory.md](sprite-memory.md)) | base pass |
| Shadow | a `draw_as_shadow` layer | shadow pass, held at one frame by `pass_frames=(('shadow', 1),)`, which writes a `repeat_count` |
| Lights | a `working_visualisations` entry, `draw_as_glow`, additive, with `fadeout` | glow pass with `glow_role='working'` |
| Status lamp | a one-frame additive `working_visualisations` entry | an emitter in the glow pass |
| Smoke, steam and sparks | `working_visualisations` entries in normal blend with `fadeout`, smoke with `constant_speed` | smoke pass with `smoke_role='working'`, normal blend with `fadeout` and without `constant_speed` |
| Recipe-tinted parts | `apply_recipe_tint` | a tint pass per channel or mode, each needing its channel in the prototype's `default_recipe_tint` |
| Pipe stubs | `working_visualisations` enabled by fluid box names | the connection kit's `pipe_picture` on each fluid box ([connections.md](connections.md)) |
| Integration patch | `integration_patch` | none |
| Frozen patch | `graphics_set.frozen_patch` | none |

- Never model smoke or steam into the body. A modelled plume draws in the base frame, so every
  idle building smokes. Draw it in the smoke pass, or leave it to a vanilla smoke in the
  consumer's prototype.
- A burning building's smoke rises from the opening its fire's gases leave by: a chimney, a smoke
  hole or an open shaft top. Give the massing one, and set the prototype's smoke there as
  [mod handoff](mod-handoff.md#burner-smoke) says. [owner 2026-11-22, of the crucible: "there
  should be a chimney expelling the furnace fumes"; of the kiln: "add the smoke effect to the top
  of the model using the ingame one that changes direction with wind"]
- Animate the shadow only when a mechanism changes the silhouette. The recycler's lid and
  carriage change 8 to 9% of its shadow. The crusher's shafts stay inside its silhouette and its
  shadow is one frame. The foundry's press changes its silhouette little, and its shadow is one
  frame too.
- The light layer holds only the emissive parts and the light they throw on the surfaces round
  them, such as the green on the recycler's stack and the crucible's light on the foundry's ring.
  Forge's glow pass keeps that light at its default `glow_bounces`
  ([glow-and-emissive.md](glow-and-emissive.md)). Animate the layer when a hot part moves.
- Give the working state a signal beside the motion. All three have a small green lamp.
- Render every direction of a machine whose sides differ, as the recycler's eight renders do, and
  share renders where directions match, as the crusher's two and the foundry's one do. In Forge,
  `FixedView` renders one sheet for every direction, `AxisCardinalViews` renders four from two
  authored scenes, one per axis, and `CardinalViews` renders four from one scene turned. A
  `FixedView` body with fluid connections takes the connection kit.

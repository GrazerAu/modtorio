# Inserters

Read this to make an inserter's art: its platform, its two arm parts and their shadows. Forge
has no inserter rig or view contract yet ([what Forge lacks](#what-forge-lacks)), so each sheet
is built to the rules here and checked in game.

The figures come from the burner, inserter, long-handed, fast, bulk and stack inserters of
Factorio 2.1.25, measured from their sheets and prototypes and from the game itself, in the
control workspace's `docs/evidence/vanilla-inserters-2026-11-25/`. The engine measurements
replaced each arm part with a marker bar of the same size and screenshotted it at 128 px a tile.
Sizes are sheet pixels. The platform sheet has 64 px a tile; the arm sheets have 128.

## What the game draws

An inserter is a platform, an upper arm (`hand_base_picture`), a forearm with gripper in an open
and a closed sprite (`hand_open_picture`, `hand_closed_picture`) and a shadow for each arm sprite.
Only the platform depends on direction. The arm is not an animation: each part is one `Sprite`
that the engine places, turns and stretches every tick.

| Part | Field | Type | Vanilla sheet | Scale |
|---|---|---|---|---|
| Platform | `platform_picture` | `Sprite4Way`, a 4-frame sheet | 420 x 79, frames 105 x 79 | 0.5, shift `util.by_pixel(1.5, 6.5)` |
| Upper arm | `hand_base_picture` | `Sprite` | 32 x 136 | 0.25 |
| Forearm, open | `hand_open_picture` | `Sprite` | 72 x 164 (bulk 130, stack 134 wide) | 0.25 |
| Forearm, closed | `hand_closed_picture` | `Sprite` | 72 x 164 (bulk 100, stack 112 wide) | 0.25 |
| Shadows | `hand_base_shadow`, `hand_open_shadow`, `hand_closed_shadow` | `Sprite` | about the size of their part | 0.25 |

How the engine places the arm parts, measured:

- The upper arm's bottom edge centre sits on the entity centre, the shoulder. Its top edge centre
  is the elbow.
- The forearm's bottom edge centre is the elbow and its top edge centre the gripper end. At the
  plain inserter's pickup stop the gripper end is about 0.08 tile past the pickup position.
- The engine scales each part along its length to fit between its two joints. It never scales
  the width. The scale, as a multiple of the part's length between its end bands (128 px for the
  upper arm, 156 for the forearm), runs from 0.30 to 1.63 across the six inserters.
- The whole arm turns about the entity centre. The hand end travels from 0.7 to 1.5 tiles out on
  a plain inserter and from 1.7 to 2.5 on the long-handed one.
- `hand_size` sets the bend and nothing in play. The elbow sits 0.01 to 0.18 tile off the shoulder
  to gripper line at the default 0.75, and 0.12 to 0.42 tile at 1.5.

| Inserter | Reach | Upper arm stretch | Forearm stretch |
|---|---|---|---|
| inserter | 1 tile | 0.33 to 0.93 | 0.30 to 0.61 |
| burner | 1 tile | 0.33 to 0.95 | 0.30 to 0.64 |
| fast, bulk, stack | 1 tile | 0.36 to 0.91 | 0.30 to 0.59 |
| long-handed (`hand_size` 1.5) | 2 tiles | 0.55 to 1.63 | 0.42 to 1.19 |

The long-handed inserter uses the plain inserter's sheet sizes. Only the bend and the stretch
differ.

## Arm parts

- Draw each part as a straight bar on the sheet's centre column, with its joints on the top and
  bottom edges. The engine fixes edges, not content, so art off the centre column moves off the
  arm line, and art that stops short of an edge leaves a gap at the joint. Vanilla art reaches the
  bottom edge on every part and the top edge within 6 px.
- Make the bar symmetrical about the centre column. The bulk and stack parts, the ones measured
  for it, are symmetrical within 1 px.
- Put nothing whose proportions matter along the length. The engine draws a round hole, a
  bolt head or a letter as an oval at most scales. Vanilla's three window panels on the forearm
  stem shorten and lengthen this way.
- Keep the art inside the sheet width, which the engine keeps fixed. The vanilla upper arm is 22 px
  of opaque width in a 32 px sheet, with a stem 16 px wide and a ring 6 to 18 px from the top at
  the elbow end.
- Keep the open and closed forearms the same height with the stem and the finger bar on the same
  rows, so that the swap changes only the fingers. Vanilla's two-finger hand has its finger bar
  within rows 4 to 43 in both sprites (the closed fingers start at row 6), and the closed sprite
  narrows from 71 to 47 px of opaque width.
- Inferred, not measured: a reach of 3 tiles or more would draw a vanilla-length part past 2
  times its length. Give a longer arm a longer sheet, and check its stretch in game.

Inferred, not measured: since the sprite turns about the entity centre to every angle, render a
part from straight above, with light that favours neither long side. Vanilla's arm shading has
not been compared against its platform's light.

## Platform

- Four frames of 105 x 79 px at scale 0.5, with the entity origin at (49.5, 26.5) in each frame
  and the declared shift `util.by_pixel(1.5, 6.5)`.
- Measured: an inserter whose entity direction is north picks up from the north and draws frame
  2 of the sheet; east draws frame 3, south 0 and west 1. Each frame's single leg points to the
  side the inserter drops on.
- Inferred: the sheet is in the `Sprite4Way` order north, east, south, west, and the engine picks
  the frame by the drop side. The `Sprite4Way` and `SpriteNWaySheet` docs give neither the frame
  order nor the key the engine picks. A platform written as four direction keys then follows the same
  rule. Forge's `CardinalViews` writes one render per direction key, so author the platform with
  its leg pointing north and the `north` render becomes the north key. Check the four directions
  in game before shipping.
- The platform's shadow is baked into its sheet as a dark, partly transparent layer to the lower
  right, up to 26 px right and 8 px down of the body. There is no platform shadow field.
- The vanilla bodies are 57 x 55 to 56 px for the north and south frames and about 74 x 48 px for east
  and west, inside 1.2 x 0.9 tiles. The ring at the centre is the shoulder the arm turns on.
- All six tiers share these silhouettes. A new inserter in the same family can repaint them.

## Shadows

- Each arm part has its own shadow sprite of about the same size (the upper arm's is 4 px
  shorter), so the part and its shadow share an outline. Vanilla's are pure black with a maximum alpha of 128 to 170, 50 to 67%.
- The inserter, long-handed and fast inserters use the burner inserter's shadows. Bulk and stack
  use the burner's upper arm shadow and have their own hand shadows for their wider hands. A new inserter whose parts match the burner's outline can
  do the same.
- Unverified: whether the engine stretches and pins a shadow as it does its part, and the
  shadow's offset on the ground. Check both in game.

## Tier colours

Vanilla puts the tier colour on the platform, the upper arm and the forearm's stem. The fingers
and the hinge block below the finger bar are steel and brass on every tier. Mean sRGB of the
saturated pixels:

| Tier | Platform | Upper arm | Forearm |
|---|---|---|---|
| burner | #895c3c | #955f35 | #a26a4a |
| inserter | #ab6f1e | #b16b1f | #c37e2a |
| long-handed | #a53725 | #a6412a | #bb4e31 |
| fast | #467690 | #557284 | #64829d |
| bulk | #7d9137 | #7d8923 | #87a945 |
| stack | #7b5632 | #895e28 | #bb8f1e |

Burner parts are dark iron with rust, so only a quarter of their platform is paint. Bulk and
stack hands are mostly steel, with the tier colour on the lower arm, and the stack platform is
steel with a copper ring.

## Check it in game

`scripts/ingame/inserter_shot.py run --project <id> --entity <name> --override <json-file>` runs
a chest-to-chest chain of two arms and writes a GIF, at 64 px a tile at the default `--zoom 2`.
The JSON file maps graphics fields to sprite tables, and `--override` puts those candidate sheets
in place for that run only, so a platform or an arm part
can be judged in game before the runtime changes. `--reach 2` spaces the chests for a
long-handed arm and `--also <name>` gives another inserter the same override. Nothing in the
Blender scene shows a part at its real stretch and bend; the GIF does.

Look for: a gap or an overlap at the elbow, art off the arm line, detail drawn as an oval at full
reach, a jump when the hand swaps between open and closed, a platform frame that
points its leg at the pickup side, and a shadow that comes apart from its part.

## What Forge lacks

- A view contract for an arm part: a top-down camera, the 128 px a tile sheet with the joints on
  its edges, and a gate on its width, its joint rows and its symmetry.
- A preview of a part at 0.3 and 1.63 times its length inside Blender.
- A shadow pass that writes a black arm-part shadow sheet, and a platform pass that bakes its
  shadow into the sheet.
- Lua output for the inserter fields. Until these exist, render the platform with `CardinalViews`
  and the parts to the rules above, and write the prototype's graphics fields by hand.

---
name: technique/even-rotation-loop
kind: technique
status: candidate
intents: even rotation, constant speed loop, constant speed rotation, rotor loop, rotation loop, turning loop, looping rotation, turning rotor, spinning wheel loop, jerky rotation, janky turning, uneven turning, rotation speeds up and slows down
impl: forge/bl/bm.py
last_verified: 2026-11-25 (against forge/bl/bm.py spin_driver)
summary: Turn a whole number of symmetry steps over the loop on two linear keys, the end key one frame past the loop, and show each frame in game for a whole number of ticks.
---

# A rotation loop that turns evenly

WHAT
: A part that turns at a constant speed, keyed so that every frame of the loop turns it by the
  same angle and every frame shows in game for the same number of ticks.

APPLIES WHEN
: A rotor, wheel, fan, capstan or shaft turns at one speed for the whole loop.

DO NOT APPLY
: To a machine that gathers speed between bites. `bm.spin_driver(bites=, amp=)` keys that surge;
  [gearing drive](../../forge/references/model-mechanisms.md) says when a train needs it.
: To a part that starts, stops or reverses inside the loop. Key it with `bm.key_channel`, one
  value a frame.

## PREFERRED METHOD

1. Find the part's symmetry step: the smallest turn after which it matches itself, such as 360
   degrees divided by its number of arms, sails, spokes or teeth. Turn the part by one step, or a
   whole number of steps, over the loop.
2. Key the turn with `bm.spin_driver(ob, turns=steps / symmetry, frames=n, axis=...)`. It keys
   frame 0 and frame n, so the end key is one frame past the loop, and sets both keys linear.
   Render frames 0 to n - 1.
3. Set the poses per turn from game ticks, before rendering. First set how many ticks one turn
   takes: a machine on a line shaft matches the shaft, 64. Then hold each pose for a whole number
   of ticks, 2 for fast machinery, 3 or 4 for slow or small movement. The poses are the turn's
   ticks divided by the ticks per pose: 64 ticks at 2 gives 32.
4. Check the count two ways. Teeth, spokes or arms must move less than half their spacing per
   pose, or they seem to stand still or run backward; change the tooth count before adding poses.
   Then compare half as many poses side by side at game zoom, and keep the lower count unless the
   difference shows.
5. A slow part, such as a gauge that takes three turns, sets how many turns the loop holds, not
   the poses per turn. A master with more frames than the output keeps `source_frame_range` on the
   whole loop and lowers `frames`; Forge samples between source frames, so every step stays equal.
6. In the prototype, `animation_speed` follows from the ticks per pose. A crafting machine draws `animation_speed` times `animation_progress` (default 0.5)
   times its crafting speed frames a tick
   ([loop length](../../forge/references/model-mechanisms.md#loop-length)); other entity types
   draw `animation_speed` frames a tick. That rate must be 1 divided by a whole number.

## FAILURE MODES

- Eased keys. Blender 5.2's `keyframe_insert` makes Bezier keys whatever
  `keyframe_new_interpolation_type` says, and the part then speeds up and slows down once a loop.
  Set each key's `interpolation` to `LINEAR` after inserting it, as `spin_driver` does.
- A rate that is not 1 divided by a whole number of ticks. Some frames then show for one tick
  more than others.
- A last key on the loop's last frame. The loop then shows the same pose twice. Key the end one
  frame past the loop.
- A turn that is not a whole number of symmetry steps. The loop then jumps at its seam.

AVOID BY DEFAULT
: A key on every frame, or hand-set Bezier handles. Neither is checked to turn evenly.

EXCEPTIONS
: An appended component that brings its own action keeps it when its keys are linear, it turns a
  whole number of symmetry steps, and its end key is one frame past the loop.

VERIFY
: Each turning channel has two keys, both `LINEAR`, the last one frame past the loop, and the
  turn between them is a whole number of symmetry steps.
: `scripts/loop_seam.py` finds no change between frame 0 and the frame after the last.
: On the rendered sheet and in game, the change between consecutive frames is the same on every
  frame. Time a full cycle at the machine's base speed.

PROMOTE
: `candidate`. Propose `canonical` when a second build keys its turn this way and passes the
  in-game check.

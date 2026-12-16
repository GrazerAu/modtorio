---
name: technique/spring-chain
kind: technique
status: candidate
intents: secondary motion, secondary motion tail jiggle, jiggle, tail jiggle, swinging tail, follow through, overlapping action, lag and settle, dangling rope end, hanging flap that swings, pigtail, ponytail, spring bones, wiggle bones, bone chain simulation, bake secondary motion into keys
impl: forge/bl/spring_chain.py
last_verified: 2026-11-20 (against forge/bl/spring_chain.py, tests/test_spring_chain.py and tests/test_rig_motion_blender.py)
summary: Simulate a bone chain as damped bend springs off its parent's moving bone, links held to length, until the loop repeats; close the remaining miss over the loop and key every frame.
---

# A bone chain that lags, swings and settles

WHAT
: Secondary motion for a chain of bones trailing a moving bone, simulated and keyed on every
  frame of a closed loop.

APPLIES WHEN
: A tail, a flap, a hanging strap, a rope end or a held tool on a cord should swing after the
  body or machine part that carries it, in a looping action.
  [model-mechanisms.md](../../forge/references/model-mechanisms.md) says why a loose part must swing
  and why its loop closes on its periodic steady state.

DO NOT APPLY
: A rope that only hangs: [technique-cloth-and-rope-simulation.md](technique-cloth-and-rope-simulation.md).
: Fabric that drapes over parts or collides with them. The chain does not collide, so a long
  chain can pass through the body.

## PREFERRED METHOD

1. Pose the parent's action first ([technique-armature-posing.md](technique-armature-posing.md)).
2. Build the chain bones head to tail at their rest hang, the first parented to the moving bone.
3. Call `spring_chain.bake_loop(rig, chain, parent, frames, fps=..., hz=..., damping=...)` once
   per loop, with the frames a second the game plays: 60 times the frames a tick, which on a
   crafting machine is `animation_speed` times `animation_progress` times its crafting speed
   ([loop length](../../forge/references/model-mechanisms.md#loop-length)). Pass
   `close_frame` when the action's last frame repeats its first.
4. Start from soft springs toward the tip, such as 4.0, 3.4, 2.9 and 2.5 Hz with damping 0.55,
   and `drive` 1. Raise `drive` for a cartoon swing.

AVOID BY DEFAULT
: Rigid-body or cloth simulation of the chain. Neither closes a loop, and both need a bake.
: Hand-keyed swing. It has to be redone whenever the parent's action changes.

EXCEPTIONS
: A violent loop that never settles still closes. A `miss` that is large beside `tip_swing`
  means it has not reached its steady state: raise `settle` or the damping, because a large
  closing spread reads as a drift.
: A chain whose swing is a few linear modes can take the closed-form steady state in
  model-mechanisms.md instead.

REUSABLE IMPL
: `forge/bl/spring_chain.py`.

LOCAL EXEMPLAR
: A running figure's member pass, prior art: the same simulation
  on a four-link chain with its own mesh and mosaic, run over five actions.

FAILURE MODES
: Softer springs or a stronger drive fold the chain over itself, and the loop stops repeating.
  A running figure's member loop folds over above its drive of 2.0, or with springs softer than its
  4.0 to 2.5 Hz. Lower `drive` or stiffen the root link.

VERIFY
: Read `miss`, `tip_swing` and `stretch` from `bake_loop`; the closing spread is what stretches
  a link. Compare the keyed tails with `ends`, as `tests/fixtures/rig_motion_scene.py` does, and
  watch the loop's seam frame at game size.

PROMOTE
: Propose `canonical` when a second build ships a chain baked this way.

---
name: technique/armature-posing
kind: technique
status: candidate
intents: pose a bone chain, pose an armature, pose bones from targets, character animation, figure animation, walk cycle, run cycle, leg ik, two bone ik, knee position, aim a bone, key a pose every frame, keyframe bones, layered action, hold a prop, timing curve, looping curve
impl: forge/bl/pose.py
last_verified: 2026-11-20 (against forge/bl/pose.py, forge/bl/anim.py, tests/test_pose_math.py and tests/test_rig_motion_blender.py)
summary: Set each bone from a world target, parents first, and key it on every frame; solve two-link limbs analytically with joint_point. No IK constraint decides a shipped pose.
---

# Posing a forward-kinematics armature

WHAT
: Key an armature's poses bone by bone from world-space targets, so every shipped frame is
  exactly the pose the build wrote.

APPLIES WHEN
: A figure or a jointed machine drives deforming meshes through a plain armature, and its
  motion is authored as positions: where the foot lands, where the hand holds the tool.

DO NOT APPLY
: Rigid parts turning on fixed axes, such as gears and cranks: key the objects
  ([construction-gear-pair.md](construction-gear-pair.md)).
: A chain that should swing after its parent: [technique-spring-chain.md](technique-spring-chain.md)
  keys it on top of this pose.

## PREFERRED METHOD

1. `pose.rest_pose(rig)`, then `anim.new_action(rig, name)` for each loop. Blender 5's first
   key creates the action's slot, layer and channelbag.
2. For each frame, set bones from the root out: `place_world` for the hips (turns about its own
   head, then a move), `aim` for a limb bone (the least turn that points its tail at a world
   point), `put` for a prop bone, `hang` for a cloth bone posed by angle. Each keys the bone.
3. Solve a leg or an arm with `knee_point` or `joint_point`, then aim the upper bone at the
   joint and the lower at the end. A positive `over` is an overreach: shorten the stride or
   lower the hips rather than ship a straight-locked limb.
4. Drive a parameter through the loop with `anim.cyclic`, whose ends share one slope, and
   between poses with `anim.hermite`.

AVOID BY DEFAULT
: IK constraints and Child Of constraints on shipped frames. The pose then depends on the
  solver and on evaluation order, and a sampled frame can differ from the authored one.
: Keying only key poses and letting Bezier interpolation make the rest.

EXCEPTIONS
: A bone that only follows its parent, such as a rigid prop's mount, stays at rest under it
  unkeyed.

REUSABLE IMPL
: `forge/bl/pose.py`; the timing curves and `new_action` in `forge/bl/anim.py`.

LOCAL EXEMPLAR
: A running figure's shared authoring module, prior art: its `Gait` builds a run
  from these calls, and it keeps its own copies.

VERIFY
: Leave each keyed frame and return to it, then compare each target with `head_world` or
  `tail_world`, as `tests/fixtures/rig_motion_scene.py` does. Report the worst `over` per loop.

PROMOTE
: Propose `canonical` when a second figure ships posed this way.

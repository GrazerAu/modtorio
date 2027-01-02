# Building view and composition

Read when choosing donors for a new outline, judging a layout option, or asking why a part looks wrong.

## The view

| Property | Value |
|---|---|
| Camera | Looks down at about 45 degrees from the south, so you see the top and the south face about equally |
| Projection | Parallel lines stay parallel. There is no vanishing point |
| Facing | Square to the tile grid, with the front toward the bottom of the picture |
| Light | From the left. Shadows fall to the right |

Use these to check a donor before cutting it:

- A level round lid or rim shows as an ellipse about 0.7 as tall as it is wide. Reject a part whose
  ellipse is much rounder or flatter than its neighbours'.
- A flipped part has its light on the wrong side. Brighten its left and darken its right with `light` in
  `scripts/kit.py`, or choose another donor.
- A pipe, tank or barrel shows a different side in each facing. Use a donor cell drawn for that facing.
- Compare the whole layout with two vanilla machines of similar footprint before going further.

## Composition

1. Let the outline follow what the machine is. The footprint is a tile count and not a shape, so do not
   fill it with a square block.
2. Give it one main form and one tall part set off centre. Options in one round should differ in main
   form, tall part and plan outline.
3. Put the feature that says what the machine does on top or on the south face.
4. Use a few large forms. Keep small detail as surface texture on them, and enlarge the mechanism rather
   than shrinking it.
5. Keep colour in the worn surface, with darker recesses and lighter edges. A flat tint over the whole
   machine looks like a recoloured donor.
6. Leave out a base slab, a wall around the edge and tiny belts at the inlets. Players feed the machine
   with inserters from any side.
7. Keep the body inside its footprint at the sides and the south. Only narrow parts such as a stack or
   mast should rise over the row behind.

## Reject on sight

- A side face that dominates, with the top barely visible.
- A flat front view with every part facing the camera.
- Parts seen from different heights in one machine.
- Light from the right, or parts lit from different sides.
- A recognisable donor with a new tint.
- Floor, ground or a cast shadow painted into the body sheet. Dirt at the foot of the machine is fine.
  The shadow belongs in its own layer.

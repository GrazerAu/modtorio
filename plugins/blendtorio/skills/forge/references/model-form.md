# Form pass

Read when: starting a new machine, or a new body for an existing one, before its technique plan. Fixes, variants of an
accepted machine, compounds and plants skip it. So does a machine whose concept the owner has already approved: start
that one at step 4. A draft or model the owner says they like, or asks to take forward, follows
[Working from a draft](#working-from-a-draft) instead. The picture decides, not the parts list.

Any new or revised machine that rotates follows [Rotating machines](#rotating-machines), even when it skips the steps.

1. **Agree the process in words.** Offer the owner two to four ways to do the job. For each say
   what goes in, what acts on it, what leaves, what hides both ends, and which one casting, vessel
   or frame takes the force. Name a real machine and a vanilla outline for each. Recommend one and
   get their choice before opening Blender, unless they already chose the process or said to carry
   on. A subagent without that choice returns the options to its parent. Not every step has to show;
   small links and resets can sit inside the housing.
2. **Look at vanilla.** Open the annotated plates the project's style guide names, or captures of three vanilla peers.
   Pick one building for its arrangement, not for its job. Note how its body meets the ground, what is sunk into it and
   what crosses in front.
3. **Make three clay bodies.** Use a different kind of body for each, such as a tub, a vessel on a skirt, a stepped
   hull or a straddling frame. Six solids or fewer, connections in place, no small parts. Start each from the
   `forge new` master, made with `--mod`, and save it in the bundle as its own candidate. For a machine drawn in
   more than one direction ([Rotating machines](#rotating-machines)), also pass
   `--views cardinal --authorization "<brief section>"`. Run
   `forge review <build> --source <file> --preview` on each. It needs no technique plan. A footprint-fill finding exits 1
   but still writes the pictures. Put the three `game.png` files, or `states.png` for one drawn in more directions,
   beside a vanilla building at one scale and mark your pick. This is the massing approval: the owner chooses, unless
   they said to carry on.
4. **Grow the winner,** in this order.
   - Cut the opening where the work happens. Make it deep, with the mechanism inside touching what drives it and what it
     drives. Keep the work and its product large enough to see at game size.
   - Press the other masses into the body so each shares a wall or shoulder with it. Put some behind and some across the
     front, so they overlap and leave deep dark gaps. Let the material path set their angles.
   - Join two masses with a pipe, duct, guard or strut only where something must travel between them. Vary what does the
     joining. A bright copper loop is not a default.
   - Dress the body as something made: split lines, plates, ribs, flanges, feet, bolted covers. One face may stay calm.
     Every other face carries equipment the machine needs.
   - Join the main casting with `forge.bl.mod.union` or a live Boolean. A voxel remesh turns every edge to dough.
   - Reach the north edge by running the body back, never by adding parts.
5. **Answer from the picture alone.** Name a place in the image for each.
   - Hide everything except the main body. Is it still a recognisable machine?
   - Where is there flat deck, or ground between parts that should be joined?
   - Where is the largest blank or doughy area, next to the vanilla building?
   - Which moving part has no visible drive or support?
   - Where is the longest straight line, and what stands in a row or square to it?
   - At game size, where does the eye land? Is that where the work happens?
   - Could a stranger name what goes in, what is done to it and what comes out?
6. **Fix the single worst answer.** If it is about the arrangement, change a mass and never add a part. If it is a blank
   area, move or enlarge equipment the machine already has. Render and ask again. Stop when the worst answer is a detail.

## Working from a draft

Only with the owner's words, quoted in the brief. Make no new clay bodies unless they ask.

- Edit a copy. Keep its arrangement, proportions, colours and character, except where the owner asked for a change.
- Keep the design, not its crude parts. Once step 6 has settled the arrangement, rebuild each part that shows at game
  size and is crude by `blendtorio:critic` § Procedure, Crude parts. Keep its place, outline and palette.
  Add only the seams, openings, covers or ribs that its job or making would give it and that show at game size.
- Otherwise change only what its real job, ports, footprint, power, materials or a failed check requires, as little as
  possible. Use steps 5 and 6 within those limits.
- Add a picture of the draft to `design_references` in `review.json`, so reviews compare against it.
- Once those parts are rebuilt, show the owner both at one scale. List what changed, any style rule still broken, and
  any needed change that would lose its look.

## Rotating machines

Keep every placement and mirror state the prototype supports. For each, mark the footprint and any
inputs, outputs and item drop tiles. Mark a shaft axis and check its fit only when the mod supports
external shafts and the building calls for one. Choose the fewest distinct body views that keep the
machine working and looking as good in every state. State in the brief why each extra view is needed.

- **One view** for a fixed building or a square machine whose body can face the player throughout.
  Keep its animation. Turn or mirror any pipe fittings or shaft covers separately.
- **Two views** when the footprint or exposed drive needs one per axis and opposite placements can share.
  A through-shaft engine turns as a unit. Never swing a shaft through a fixed gear or housing.
- **More views** when reversing the machine swaps visibly different ends, moves an offset drive or hides
  the work. Keep separate views if splitting the mechanism would cost more than it saves.

For a directional outlet, try turning just the discharge assembly. On a drill this can include the pan,
chute, moving ore and their shadows. Keep the cutter and drive shared only where they still fit.
Check the assembled loop at game size in each facing and flipped state. If the machine drops material,
follow it to the drop tile. Check timing, overlaps, shadows and alignment at any ports. Keep the extra view if any
join shows, the action becomes harder to read or the machine would need different gameplay.

When opposite facings share a picture, keep their Factorio keys and give them the same source scene,
source yaw and alignment. Forge reuses the render when the passes and framing also match.
For the declaration, see `render-contract.md` § Views and frames.

For a machine drawn in more than one direction, work in this order. Fit every view before detailing any.

1. **Rough out every view together** at true proportions. Fit a matching stand-in to each port the design uses.
   Plan a long machine's body for the long view now. Show the owner every view.
2. **Fit any ports.** Check side ports in every view.
   In a deep view, move the vessel a pipe joins until it is level with the pipe.
   Never set `source_plane_scale` to fill a footprint or reach a port.

   **Only for an external shaft**, shift the model up the screen until its axle meets its neighbour's,
   then lengthen the shaft neck to the port edge. The table assumes a port on the centre row and an axle
   as high as its neighbour's.

   | Tiles deep on screen, `F` | Shift, `0.207 * (F - 1)` | Shaft end, `0.707 * F` | Body front, `F / 2` + shift |
   |---|---|---|---|
   | 2 | 0.21 | 1.41 | 1.21 |
   | 3 | 0.41 | 2.12 | 1.91 |
   | 4 | 0.62 | 2.83 | 2.62 |
   | 5 | 0.83 | 3.54 | 3.33 |

   - Figures are model tiles. Measure the shaft end and body front from the axle's centre line before the shift.
   - `F` is the footprint's depth in that view, so a 5x3 machine uses 3 in one view and 5 in the other.
   - The shaft end is for a shaft running up the screen, and both its ends reach it. A shaft running across the screen
     ends at half the footprint's width.
   - Set the shift as `View.source_plane_offset`. It applies in the source's own XY before `source_yaw_deg`, so its axis
     and sign change with the view.
   - For a port `r` rows north of centre, add `1.414 * r`, or `0.414 * r` if the axle is already modelled on that row.
     Add the neighbour's axle height less this machine's.
3. **Fit the body's front, then its back.** Bring the body to the south edge of the footprint.
   If you used the shaft table, follow the distance in the **Body front** column. Fill the north
   edge with height or by running the body back (`render-projection.md`, Framing). Never add a plate or a loose part to
   reach an edge.
4. **If an external shaft connection projects from the body, hide it for inspection.** Check that the body
   still reaches the south edge. A shaft end alone can close the gap measured by `footprint-fill`.
5. **Change the front only if the turn needs it.** If a view hides the work or leaves its front bare, give that view its
   own scene in the same `.blend`. Keep the machine the same, turn the working front to the player as part of the body,
   and keep the same things on its left and right as in the other view. Declare the scenes as `VariantSource` variants,
   picked by each `View.source_variant`, and set `source_yaw_deg` for a scene drawn already turned. Make the second scene
   as a linked copy. If it has a compositor, give it its own and point the Render Layers node at that scene, or it draws
   the other view.
6. **Add detail** once every view passes the applicable checks in steps 2 to 5.
7. **Show every view.** Include one game-size picture of each distinct view for approval. If the machine has ports,
   join each to its real neighbour. `forge capture` shows the machine on its own, so place its views beside its
   neighbours' sprites at one scale and label the picture as a composite. Check the joins in game after installation.

## Exceptions

Vanilla breaks all of the form steps somewhere. It has equal rows, squares and symmetry, and they work because one body
holds them. Turning parts at random angles is not a fix.

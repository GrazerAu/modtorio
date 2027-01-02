# Cutting, joining and fitting parts

Read when cutting, joining, shading, fitting or checking parts.

## Choose compatible parts

- Choose parts that share the building's view and light and can sit behind, on or beside each other.
- Use a donor's motion only when its frames show the whole movement from the right angle. A turret or
  crane that turns through many angles needs a donor with every angle, or a Blender model.
- When a sprite lacks a view or movement, look at how the real equipment is built, then compare other parts
  by view, size and full travel. If none fits, ask the user before changing the design.
- Treat four facings as four separate drawings, not one drawing turned.
- Keep donor parts between about 0.75 and 1.35 of their own size. Rivets and pipe widths give away a
  part that was resized a lot. Fit a space by cropping, masking or repeating a straight section at a seam.
- Keep a moving part's scale and pivot fixed through the whole animation.
- Record the source sheet, crop size and placed size of each cut, including parts that come in through
  helpers and separate light or connection layers. Check them before a handoff.
- When a new cut proves useful, note its job, donor, mask, anchor, fit limits and timing beside the
  generator, so the next machine can use it. Note in a line why a layout failed.

## Helpers

`scripts/` in the plugin holds the code that built the library. Copy what you need into the mod's own
generator. It is MIT.

| File | Use |
|---|---|
| `kit.py` | `Parts` reads sheets from the Factorio data folder. `cut`, `stitch`, `grade` and `light` shape a part. `Canvas.put` places it with a contact shadow, `Canvas.ground` adds dirt and `shadow` casts the ground shadow |
| `sockets.py` | Pipe plates, hoods and welded necks from vanilla machines, and `tube`, which runs the game's pipe along any path |
| `cuts.py` | Worked examples: a longer tank, a taller tower, a two-ended drum, a level glass, a basin and water |
| `isolate.py` | Worked examples of masks that follow a moving rod, gear, fan or piston |
| `recolour.py` | Moves one band of hues to another colour. See [recolour.md](recolour.md) |

## Isolate a moving part

1. Look in `components/index.html` first. Reuse a separate game layer when it fits.
2. For a combined sheet, mask the visible part through its full travel, never a square box. Keep one
   canvas and anchor for the whole cycle. Preserve each frame's offset, playback order and timing.
3. For rollers in a fixed opening, keep the shadow between the teeth opaque throughout the turn. Never
   use brightness alone to decide what disappears. Keep the steel rim if the opening is exposed.
4. For a moving rod, follow its pins and elbow frame by frame. Leave hidden sections behind the guard.

## Build it with a script

- Write one generator in the mod's art folder. It reads donors from the Factorio data folder and writes
  PNGs to a folder given as an argument, so a trial never touches the mod. Never retouch a PNG by hand.
- Work on a canvas centred on the entity at 64 pixels a tile. Write every coordinate from that centre.
- For a drop-in replacement, keep the donor's sheet size, frame count and shift.
- Make masks at four times size and scale down for clean edges. Match touch-ups and contact shading to
  the surrounding donor pixels.
- Light a lying cylinder brightest just above its middle and nearly black at the bottom.
- Preserve the donor's uneven wear. Even noise looks like square blotches.

## Make the parts look joined

- Cut the donor into front and back and put the new part between them, so pipes and collars pass in
  front of it. A part laid on top looks pasted on.
- Darken the donor around a new part, most of all below it. Without that contact shadow the part floats.
- Give each join a real fitting: a bolted flange, collar, bracket or plate that touches both sides.
- Never end a cut in a straight line. Taper it, darken the new edge, or hide it behind a bracket.
- Clear the soft shadow left by a removed part. Those faint pixels look like dirt in game.
- Replace a removed foot or leg with a bracket or leg that carries the weight.
- Keep an end cap in the same iron as the body it closes.

## Assemble a whole building

- Cut big, dense pieces out of finished machines, with their own pipes and shading still on them. Two to
  five such pieces look far better than many single parts.
- Pick one piece that names the machine and hide its cut edges behind the next one. Show what carries
  each load to the ground, and leave room between supports where the ground should show.
- Mask each cut to one part.
- Keep the donor's ground contact and dirt where they still fit the new outline.
- Cast the shadow one part at a time, straight to the right, about as long as the part is tall, with an
  edge that fades over one pixel. Shearing the whole outline looks soft and short. Cast it from the
  finished sprite when the donors' shadow sheets no longer fit the shape.
- Make a vessel taller by repeating one plated band and joining it on the dark seams.
- Once the layout is chosen, match the mod's materials and tier colours. Grade parts separately so
  highlights, shadows and wear carry across the joins. Check that feed, process and product still stand
  apart at game size with colour hidden.
- Add a lit window, coil or arc as a `draw_as_glow` layer plus a small `light`, then look at it at night.
  Check that lit panes do not form letters or a face.
- Keep the donor's real frames for gears, fans, fluids and coils. Newer sheets have a `.lua` file beside
  them with the frame size and shift. Make idle and working look different.
- Start steam and smoke where it leaves the machine. Measure the lowest visible row of the smoke sprite
  and shift that row onto the fan or stack.
- Derive the icon and technology icon from the finished sprite.

## Fit pipes

- Trim art to the tile edge beside a port. Anything past it covers the neighbour or gets covered by it.
- Put caps for open ports in `pipe_covers`, so they vanish when joined. Put parts that always show in
  the body sheet.
- If the building turns, keep pipe stubs out of the body sheet. Fit them per building and per facing as
  two extra layers, one behind the body and one in front. One shared collar fits no building well.
- Give ports with different roles, such as fuel and feed, fittings or accents that read apart at game size.
- Give every pipe that shows a socket on the shell. A plain pipe that stops at the edge looks pasted on.
  Run a front pipe out of a tank, pot or housing that stands on the ground, as the oil refinery and
  chemical plant do.
- Use the assembling machine 3 plate only on a flat wall wider than the plate, with matching plating.
  Elsewhere use the electromagnetic plant hood on a curved shell and an oil refinery neck among pipework.
  Paint the part that belongs to the shell and leave the bolts and flange steel.
- Place a socket by the `shift` in the `.lua` beside its sheet. Its flange then lands under the player's
  pipe flange or the open cap, so no second one shows.
- Run a pipe from the north in behind the body, or end it in a collar where the body is too low to hide
  it. At a corner the body does not fill, use the game's pipe bend.
- Take a pipe over a wall, rim or pool with elbows and show where it ends. Keep walls and rims clear of
  the flange at the tile edge.
- A pipe that meets the side of a tower goes in behind its outline, because a flange laid over that edge
  clashes with it.
- When a vanilla building gets new ports, cap the pipe ends it still draws.
- Look at all four facings, plain and flipped, with the pipes joined and open.

## Check it

1. Compare every frame with the donor on a contrasting background. Step through the last frame into the
   first. Watch for flashing gaps in shadows, jitter in fixed housings, clipped tips and drifting light.
   Match each layer's frame count, columns, shift and speed to its prototype. Watch a whole cycle at
   normal speed and the change back to idle.
2. Look at the enlarged picture on green in every facing for gaps, square cuts, loose pixels, floating
   parts and scraps of the donor's old gear along the edges.
3. Trace every port from the neighbour to its destination. Fix a second flange, a pipe that only
   touches an edge, a wall crossed without clearance or a pipe that ends in open air.
4. Check every overlap in each facing and flip, with ports open and connected. The part whose ground
   contact is further south covers the one behind, unless the rear part is raised and passes over it. Fix the
   paste order in the generator.
   Use `secondary_draw_orders` when the whole body should cover a `pipe_picture` or `pipe_covers` sprite.
   When only part of the body should, cut the hidden pixels from the sprite.
5. Look at it in the real layout with every pipe joined, and beside a copy of itself. A picture on plain
   ground hides poor joins. Caps and flanges of one-tile buildings can overlap.

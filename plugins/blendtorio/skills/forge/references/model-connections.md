# Fluid and heat connections

Read when: a building has fluid or heat connections, the vessels behind them, a connection kit,
or a fitting the owner has corrected.

A one-view building keeps its body sheet still while its connections turn with it and change with
its recipe. The engine owns where a connection is and whether anything is drawn there; Forge
renders the fittings as a kit of sprites the prototype hangs on those connections.
`forge/connections.py` owns the route: `declare` reads the prototype's connections (`mirror` the
flipped building's), `build` lays the hardware, `render_kit` writes the sprites, `kit.json` and
`kit.lua`, and `registration` and `kit_problems` verify them. `tests/fixtures/connections_scene.py`
is a worked example.

## What the body sheet carries

- No pipe stubs, spouts, nozzles, collars or flanges at a connection. The engine draws the kit
  sprite only while a pipe is joined; a stub baked into the body shows where no pipe is joined.
  `forge review` runs `body_check` with no fitting built and fails a body solid at a connection.
- Every pipe needs something to join, in every direction the building can turn. Use a tank or drum
  the machine needs anyway, use the building's own wall, or run the pipe into the ground. Plan this
  with the footprint and keep it clear of the pipes next to it (`conn_clear`).
- Shape the pipe cover to fit the building. If the wall is round, sloped or stepped, curve the
  cover to meet it or bend its flange to match. Never add a box, chest or flat pad to the building
  just so a pipe has somewhere to join. [owner 2026-12-24: "you can make the pipe covers mould to
  wahtever is suitable and believable"]
- If a straight pipe can't reach the wall, make the shaped piece a kit vessel
  ([Declaring](#declaring)).
- If a part of the building is in the way, move the part or the connection. Never push the pipe
  through it.
- Anything that meets vanilla art takes vanilla sizes: pipe bore and flange, heat pipe twin
  tubes, clamp spacing and pixels.

## Declaring

`declare(spec, connections, rotatable=, hosts=, heights=, sockets=, kit_vessels=, ground=, masonry=)` takes
the connections as the prototype lists them on the north-facing entity (`kind`, `position`,
`direction`, and the 1-based fluid `box`). It returns one place per tile edge, keyed by the edge's
initial and tile (`S1`, `E0`); a rotatable building has a place per connection per facing. It
refuses, listing every problem:

- a direction other than the four, or a position off its edge row or tile centre;
- two connections of one fluid box facing one direction from different places (one
  `Sprite4Way` `pipe_picture` per direction);
- two connections on one tile edge in one facing, or fluid and heat sharing a place;
- a fluid place with no host, kit vessel or `ground`, or with two;
- a rotatable body that is not square;
- a socket, kit vessel or ground key off a fluid place, shared, or holding its host.

A fluid socket (`sockets`) carries the fluid from the host to the fitting, buried in the host
(a nozzle or elbow), never a slab or pier. A kit vessel (`kit_vessels`) replaces the host: a small
vessel the kit draws only where a pipe is joined. Both are meshes hidden from the body render. A
ground place has no vessel; its kit turns the fitting into the ground. `body_check` ends each ray
at the first host, socket or kit vessel it meets.

`fitting`, `build` and `registration` do not work on a kit vessel, so build that cover yourself.
Make its flange the game's size ([Fluid fittings](#fluid-fittings)), tag every part with the
place's `KEY` and `KIND`, then check it with `render_kit` and `kit_problems`.

## Fluid fittings

- `fitting` builds each one apart from the body, hidden from its render, tagged with its place
  key: a tube of the vanilla bore (`ports.TUBE_R`, 0.305) from inside its vessel to the vanilla
  end flange (`FLANGE_R` 0.398, `FLANGE_T` 0.047) with twelve nuts behind.
- A fitting takes the metal and finish of its vessel: `adopt` builds it in the vessel's object
  space and copies its `forge_` props, and it joins as the vessel's own joints do.
- On the north and south edges the flange face lies `PORT_Z` (0.25) past the edge; on a side edge
  it lies on the edge. A side fitting's axis draws 2 px above the next tile's centre, a heat
  socket's 0.5 px (`UP_PX`), via `side_y(spec, south, z, up_px)`.
- `render_kit` renders each place through the body's camera and light, every other solid a
  holdout, with its shadow alone in the shadow pass, crops it and writes its shift from the
  target tile. A fully hidden place takes `util.empty_sprite()`. It records `reach`: whether the
  picture meets the vanilla flange and the longest ground run before the body. Launch kit renders
  through `scripts/background.py` using the default GPU device.
- A building with `graphics_set_flipped` renders a second set from a mirrored scene
  (`render_kit(..., mirrored=(spec_f, records_f, scene))`), written as each box's
  `mirrored_pipe_picture`.

## Masonry fittings

List each brick or stone fluid place in `connections.masonry` in the review declaration.
For a separate kit on an approved body pass those keys to `declare` or carry `masonry=True`
on its rotated records. Forge also recognises generated brick hosts by their `brick_uv` mesh
attribute. Preserve the requirement through rotation and mirroring.

Build a running-bond barrel vault over the metal core and a rowlock ring around the mouth.
Use radii 0.36 to 0.495 and depth 0.12. For north and south place the axis at z 0.40 and
the face 0.05 inside the seam anchor. On the sides start at z 0.205 on
`side_y(spec, row, z, UP_PX['fluid'])` with the face on the edge. Keep the core and cover
concentric if the host needs a higher axis on that line. Match the wall brick and grime,
with soot where gas leaks and damp at the foot.

Keep both meshes hidden from the body render. Give them the fitting's `KEY`, `KIND` of
`fluid` and `PART` of `vault` or `rowlock`. Render them together in the connected
`pipe_picture`. The free port keeps its original wall.

## How the engine draws them

Proven on Factorio 2.1.23; probe again on an engine update.

- `pipe_picture` is keyed by the connection's facing after rotation and drawn on the target tile.
  With `draw_only_when_connected = true` and `pipe_covers` unset, a free connection draws nothing.
  A building never caps a free connection; caps belong to pipes.
- A `draw_as_shadow` layer in a picture falls on the ground, never over the next pipe.
- `secondary_draw_orders = { north = -1 }` draws the north picture under the body art.
- A flipped building draws `mirrored_pipe_picture`, keyed after mirroring then rotation.
- On a heat source, leave `pipe_covers` and `heat_pipe_covers` unset unless the owner asks.
- The heated picture carries vanilla's tint `{0.5, 0.4, 0.3, 0.5}` plus a `draw_as_light` copy,
  clipped by `render_kit` to the body's silhouette.
- With a recipe set, a fluid box is on only while the recipe uses it.

`kit.lua` defines the pictures and `<entity>_kit.apply(entity)`, which sets each box's
`pipe_picture`, `mirrored_pipe_picture`, `pipe_covers = nil`, `draw_only_when_connected = true`,
`secondary_draw_orders`, and the heat source's `heat_picture`.

## Heat connections

- Each socket and every heat pipe's copper follows the `construction-heat-pipe-connection`
  recipe: a gland at the edge round the vanilla twin-tube ends on the next tile's lines, no copper
  run inside the footprint, vanilla pixels on every tube. `forge.bl.heat_pipe.socket` builds it,
  drawn with the body.
- Heat pipes on the body run on a clear flange or deck; on a cluttered rim they read as clutter.
- The glow sprite is the heat pipes' emission alone (objects tagged `connection_heat`), every
  other solid a holdout, ungraded.

## Verification

Run `registration` on the built fittings and `kit_problems` on the rendered kit and its
mirrored mappings. Stop on any problem. The body review cannot inspect these hidden meshes.
For masonry, registration and kit rendering check the crown and both sides of the arch
against the pipe axis. A missing or misplaced vault or ring fails. A second pass masks the
metal core to measure the masonry visible in each connected sprite. A copper-only crop fails.

Compare free and connected ports in game by day and night for each facing and mirror state.
Keep both captures with the delivery. Check the wall, cover and adjacent pipe together.
Stop if the wall hides the exposed vault, the fitting caps a joined pipe, or a cover stays
on a free port. Check the layer order in both idle and working states after changing it.

| Check | Fails |
|---|---|
| `body_check` in `forge review` | a body solid in a fluid place's tube before its host, on its target tile or in its edge tile |
| `registration` | fitting sizes off vanilla, face or axis off anchor, vessel finish lost, inverted faces; heat socket tubes off vanilla lines, past the edge, unpartnered, untagged or hidden |
| `kit_problems` | a non-north place that drew nothing, a picture without shadow, heat without glow, a picture missing the flange or with more than 2 px of ground before the body; the same for a flipped set |
| `forge diag connection-shot` | by eye: junction gaps, wrong-side fittings on a mirrored building, finish mismatch |
| `forge diag heat-pipe-match` | a run's line error or mean colour off vanilla past tolerance |
| `forge diag heat-pipe-shot` | a socket orientation's line error in game above its noise floor |

In game, `forge ingame connections` shoots every facing and `forge ingame heat` compares heat
pipes with vanilla's.

## Finishes

Weather by part and cause (`model-materials.md`). A palette builder run again keeps every existing
material and weathered group; rebuilding one washed out every vessel. A new part gets its finish
role by name pattern before rendering.

## Corrections the owner has repeated

- Never bake pipe stubs into the body at connections.
- Anything that meets vanilla art takes vanilla sizes: pipes, flanges, heat pipes and clamps.

# Fluid and heat connections

Read when: a building has fluid or heat connections, the vessels behind them, a connection kit,
or a fitting the owner has corrected.

On a one-view building the body stays still while the connections turn and change with the
recipe. In `forge/connections.py`, use `declare` and `mirror` for layout, `build` for fittings and
`render_kit` for sprites, `kit.json` and `kit.lua`. For an example open `tests/fixtures/connections_scene.py`.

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
- Run the whole bore into a closed wall or turn down full size into the ground. Even hidden
  joints need full width and backing. Aim for 0.3 tiles of wall (19.2 px at 64 px per tile).
  The grid can count 18 px as enough. The thin share of the flange plus the open share of
  the bore must stay below 18%.
- Start at the pipe. Only declared brick or stone mouths may sit back. Show 3 px beyond the
  vanilla flange at visible joints. North covers can sit behind the machine.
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

### Handing the covers to the check

Tag saved covers with `KEY` and `KIND`. Keep their collection and camera visibility on.
Or set `connections.covers` to `"fitting"` for hosts or a kit script. Its
`build_covers(spec, records)` makes and tags the shipped covers. List imports in `review_helpers`.
Omit `--covers` for saved covers.

```
FORGE_WORKER_LANE=cpu python scripts/background.py -b <model.blend> --python-exit-code 1 -P scripts/cover_check.py -- --build <build> --covers <covers.py>
```

Only the owner can accept a failure. Set `connections.cover_exceptions` to
`{"S1": {"checks": ["path"], "reason": "<owner's words> [owner YYYY-MM-DD]"}}`.
Use `join` for the start, `gap` at the wall, `show` for too little visible neck, `path` for
depth, `narrow` for a pinched pipe, `backing` for support and `missing` for an agreed absent cover.
Remove stale exceptions. Unchecked work still blocks review.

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

List `pipe-covers.png` from `review_evidence` in `construction_evidence`. Enlarge each joint and facing.
Check flips and hidden joints. Record each bent masonry mouth and unmeasured neck.
A short taper can pinch between the last slice and the wall.
Look for open wedges up to 7 px at 64 px per tile.
Judge moderate waves and kinks by eye even if the pipe stays joined.

`render_kit` can set `cover_meets_body` for a sound bend or ground beside a neck.
Both need a measured width and solid backing, even under a hood. For a neck, all three
lines must reach the body, only one outer line may see ground and all 24 rim points must
land without a gap. Rerender older kits to update `reach`.

Compare free and connected ports in game by day and night for each facing and mirror state.
Keep both captures with the delivery. Check the wall, cover and adjacent pipe together.
Stop if the wall hides the exposed vault, the fitting caps a joined pipe, or a cover stays
on a free port. Check the layer order in both idle and working states after changing it.

| Check | Fails |
|---|---|
| `body_check` in `forge review` | a body solid in a fluid place's tube before its host, on its target tile or in its edge tile |
| `cover_check` in `forge review` and the `covers` gate | missing covers, gaps, thin or open walls, overhangs or joints hidden by the pipe flange |
| `registration` | fitting sizes off vanilla, face or axis off anchor, vessel finish lost, inverted faces; heat socket tubes off vanilla lines, past the edge, unpartnered, untagged or hidden |
| `kit_problems` | a blank non-north place, missing shadow, heat glow or flange, or (unless a bend explains it) over 2 px of ground or no body within two tiles. Includes flipped sets |
| `forge diag heat-pipe-match` | a run's line error or mean colour off vanilla past tolerance |

Check for gaps, misplaced mirrored fittings, finish changes and heat sockets off the vanilla
centreline.

## Finishes

Weather by part and cause (`model-materials.md`). A palette builder run again keeps every existing
material and weathered group; rebuilding one washed out every vessel. A new part gets its finish
role by name pattern before rendering.

## Corrections the owner has repeated

- Never bake pipe stubs into the body at connections.
- Anything that meets vanilla art takes vanilla sizes: pipes, flanges, heat pipes and clamps.

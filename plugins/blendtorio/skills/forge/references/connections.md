# Fluid and heat connections on a fixed body

A building with one view keeps its body sheet still while its connections turn with it and change
with its recipe. The engine owns where a connection is and whether anything is drawn there. Forge
renders the fittings as a kit of sprites the prototype hangs on those connections.
`forge/connections.py` owns the route: `declare` reads the prototype's connections and `mirror`
the flipped building's, `build` lays the hardware, `render_kit` writes the sprites, `kit.json` and `kit.lua`, and `registration` and
`kit_problems` verify them. `tests/fixtures/connections_scene.py` is a worked example.

## What the body sheet carries

- No pipe stubs, spouts, nozzles, collars or flanges at a connection, rotatable or not. The
  engine draws its own pipe and the kit sprite there only while a pipe is joined, so a stub baked
  into the body shows where no pipe is joined, on every rotation and every recipe
  ([construction/fluid-connection](../../model/recipes/construction-fluid-connection.md)).
  A line built only to carry the fluid from the host to a fitting is a fluid socket, hidden from the
  body and drawn by the consumer in the facings that use its place ([Declaring](#declaring)).
  `forge review` runs `body_check` on the body with no fitting built and fails a body solid at a
  connection; `registration` fails one in a built fitting's tube before its vessel, and one on the
  target tile.
- A vessel behind every connection row: a drum, valve chest, tank, cistern or channel the fitting
  runs out of; a pier or slab built only to stop a pipe is not one. Plan these when the footprint
  is laid out, not after. Each is a bolted, banded part
  with its own finish, set clear of its neighbours' fittings (`conn_clear`). A body drawn from one
  view needs one behind every place its connection turns to ([Declaring](#declaring)). A place a
  feature blocks moves the connection or the feature, never the fitting into the feature [owner
  2026-11-22, of the open kiln: "Either, rotate the kiln mouth to the corner, or move the fluid
  boxes to the corners."].
- On the body, any run that meets vanilla art takes vanilla sizes: a pipe takes the vanilla pipe's
  bore and flange, and a heat pipe takes the vanilla twin tubes, clamp spacing and pixels.

## Declaring

`declare(spec, connections, rotatable=, hosts=, heights=, sockets=)` takes the connections as the prototype
lists them on the north-facing entity: `kind`, `position`, `direction` and, for fluid, the 1-based
fluid box `box`. It returns one place per tile edge a connection can stand on, keyed by the edge's
initial and the tile counted from the west on the north and south edges or from the south on the
side edges (`S1`, `E0`). A rotatable building has a place for each connection in each facing; the
engine turns `(x, y)` to `(-y, x)` each quarter turn clockwise. It refuses these, listing every
problem:

| Refused | Why |
|---|---|
| A direction other than the four, or a `positions` or non-normal connection | The kit has one picture per facing of one tile. |
| A position off its edge's row, or off a tile centre | The connection's tile is inside the footprint, facing out of it. |
| Two connections of one fluid box facing one direction from different places | The box's one `Sprite4Way` `pipe_picture` draws one image per direction. The engine draws it at each joined connection's target tile and nothing at a free one, so a box may have one connection per direction, as a tank's pinwheel does (2.1.25, `store:_workspace/evidence/tank-pipe-picture-probe-2026-11-26/`). |
| Two connections on one tile edge in one facing, or fluid and heat sharing a place across facings | One fitting serves one place. |
| A fluid place without a host vessel | A vessel stands behind every connection. |
| A rotatable body that is not square | Its one view cannot turn a rectangle. |
| A fluid socket on a heat place, not a list of names or naming none, holding its place's host, or sharing an object with another place's socket | One place owns each socket, and its host stays a vessel the body draws. |

A fluid place's socket, declared in `sockets` as its place key and object names, is the line
that carries the fluid from the place's host to its fitting and ends buried in the host, such as a
nozzle or an outlet elbow; a slab, plinth or pier is not one, and a socket never holds its host.
They are hidden from the body render and the consumer draws them only in the facings that use the
place. `body_check`
and `registration` end each of the place's rays at its host or its socket, whichever it meets
first, and a ray that meets neither at the socket's deepest first hit among that test's rays: the
connection ends at its socket, and the building behind it, such as the fire mouth over a nozzle,
passes. A stub in front of the socket's face fails; a solid deeper than that face passes, beside
the socket as behind it. A fluid socket object that is not a mesh, that draws in the body render,
or that no tube ray meets fails. A heat socket is another thing: the body draws it
([Heat connections](#heat-connections)).

## Fluid fittings

- `fitting` builds each one apart from the body, hidden from its render, every part tagged with
  its place key: a tube of the vanilla pipe's bore (`ports.TUBE_R`, 0.305) from inside its vessel
  to the vanilla end flange (`FLANGE_R` 0.398, `FLANGE_T` 0.047, the vanilla pipe's 3 px plate at
  64 px per tile) with twelve nuts on its back. A thicker plate reads heavy beside the vanilla
  pipe.
- A fitting takes the metal and finish of the vessel it leaves: `adopt` builds it in the vessel's
  object space and copies the vessel's `forge_` props, so the anchored wear continues across the
  joint. It joins the vessel as the vessel's own joints do: a riveted conforming seat on a riveted
  shell, burned beads and no rivets on lead. It may bend at a constant radius to reach its vessel.
- The flange face mates with the vanilla pipe's end flange on the next tile. On the north and
  south edges the face centre lies `PORT_Z` (0.25) past the edge, so it draws on the tile seam and
  the vanilla flange in front leaves only the fitting flange's rim showing. On a side edge the face
  lies on the edge, the two flanges back to back.
- A side fitting's axis draws 2 px above the next tile's centre at 64 px per tile, and a heat
  socket's 0.5 px (`UP_PX`). Every point on one line of plan depth against height draws there
  (`side_y(spec, south, z, up_px)`, the one conversion), so a side fitting rises along that line
  to clear what stands at the edge.
- Where a vessel stands less than the flange thickness behind the edge, the flange's back sinks
  into it.
- `render_kit` renders each place's parts through the body's own camera at the body's pixels per
  tile, lit as the base pass, every other solid an opaque holdout, and their shadow alone in the
  shadow pass. It crops each and writes its shift from the target tile, where the engine centres
  a `pipe_picture`. A place the body hides entirely takes `util.empty_sprite()`.
- Each picture reaches from the vanilla flange to the body. `render_kit` records per place whether
  the picture draws where the vanilla pipe's end flange draws, and the longest run of ground on
  three lines from there to the body, along the tube's axis and its sides (`reach`).
- A building with `graphics_set_flipped` takes a second set, rendered from its flipped twin:
  another scene of the file with the body mirrored and its fittings built from
  `declare(spec_f, mirror(connections), ...)`. `render_kit(..., mirrored=(spec_f, records_f,
  scene))` writes the set to `<out>/flipped/`, and `kit.lua` sets it as each box's
  `mirrored_pipe_picture`.

## Masonry fittings

A brick or stone body has no metal vessel to run a tube from. Each fluid place takes a brick arch
module instead, built apart from the body and rendered as a kit like a metal fitting. A ring,
socket or mouth on the body's own face is not a fitting. The vanilla flange stands on the seam or
the edge, and the ground shows between the two.

- The module is a barrel vault centred on the pipe's axis, its foot inside the wall, ending in a
  flat face: a rowlock ring of radii 0.36 to 0.495, 0.12 deep, standing on the ground and filled
  with running-bond brick. The inner radius is close to the flange's 0.365, so the flange's rim
  lies on the ring's inner groove.
- North and south: axis at z 0.40, face 0.05 inside the seam anchor
  (`side_y(spec, ±depth/2, 0.40, 0)`), so the vanilla flange stands hard against it. The module
  overhangs the footprint into the pipe's tile as far as that takes.
- Side edges: axis at z = 0.495 (√2 − 1) = 0.205 on `side_y(spec, row, z, UP_PX['fluid'])`, face
  on the edge. At that height the ring spans the pipe's tube on screen as the south ring spans the
  flange. The barrel's foot stands no deeper inside the edge than the wall does; a deeper barrel
  shows through any open part of the body.
- A module takes the finish of the wall it leaves, as a metal fitting takes its vessel's
  [owner 2026-10-22]. Barrel, ring and face are the body's wall brick with its grime, round hot
  gas too: a firebrick lining stays inside, where the vanilla flange hides it. Soot gathers where the gas leaks: round
  the flange joint, over the crown and in rain runs down the ring's legs, heavier for hotter gas.
  Dirt and damp gather at the foot, and hot gas adds a heat tint and a plume. A module lighter or
  cleaner than its body reads as a part added later.
- Every role, in every facing, of every set gets a picture, including a flipped set's.
  `registration` and `kit_problems` see only what `fitting` built and `render_kit` rendered, so
  check a masonry kit in game with `forge diag connection-shot`: each junction against the
  vanilla flange, by day and by night, and each module's brick and grime against its body.
- `ring_parts.py` in the ring kiln's bundle builds the module and its materials
  (`port_materials(tag, gas, z0, x0, xf)`). A masonry kit takes its materials from there, never
  from a recipe of its own. The firebox's `render_ports.py` and the kiln's `render_kit.py` render
  their kits against pinned sources and record no `reach`.

## How the engine draws them

Proven in game on Factorio 2.1.23 (2026-10-25, `store:evidence/engine-rules-2-1-reprobe-2026-10-25`).
Probe again on an engine update.

- A fluid box's `pipe_picture` is keyed by the connection's facing after the entity's rotation
  and draws centred on the target tile. With `draw_only_when_connected = true` it draws only while
  a pipe is connected. `pipe_covers` stays unset, so an unconnected box draws nothing. A
  building never draws a cap on a free connection; caps belong to pipes [owner 2026-11-26: "For
  buildings, no cap . Cap only on pipes"].
- A `draw_as_shadow` layer in a picture's `layers` falls on the ground and never over the
  neighbouring pipe. A heat socket needs no shadow layer of its own, because the body's shadow
  includes it.
- `secondary_draw_orders = { north = -1 }` draws a north picture under the body art, so its upper
  half shows above the body and the body covers the rest. Without it the north picture draws over
  the body, as the other facings do.
- A flipped building (`graphics_set_flipped`) draws each fluid box's `mirrored_pipe_picture`,
  keyed by the connection's facing after the engine mirrors it across the north-south axis, east
  and west swapped, and then rotates it. Without the field it draws `pipe_picture`, whose fittings
  then sit on the unflipped body's side. Render the flipped set's pictures through the flipped
  scene's camera, `render_kit`'s `mirrored`. The firebox's mirrored renders matched in game in all
  eight placements on 2.0.77 (2026-10-22); they have not been shot again on 2.1.
- On the heat `energy_source` or `heat_buffer`, leave `pipe_covers` and `heat_pipe_covers` unset.
  The engine draws `pipe_covers` on the next tile of every unused connection, and while the
  building is hot it draws `heat_pipe_covers` there instead, glowing. The 2.1.23 docs list both as
  `Sprite4Way` without saying this.
- The heated picture carries vanilla's tint `{0.5, 0.4, 0.3, 0.5}` plus a copy with
  `draw_as_light = true`, as vanilla's `apply_heat_pipe_glow` draws its heated heat pipes. A light
  layer that reaches past the body lights the ground beside it at night, so `render_kit` clips
  the glow to the body's silhouette.
- With a recipe set, a fluid box is on only while the recipe uses it, and its fitting draws only
  then. A recipe without fluid turns off both an input and an output box, and their pipes stay
  unconnected. `fluid_boxes_off_when_no_fluid_recipe = false` keeps the boxes on only while no
  recipe is set
  ([AssemblingMachinePrototype](https://lua-api.factorio.com/2.1.23/prototypes/AssemblingMachinePrototype.html)).

`kit.lua` defines the pictures and `<entity>_kit.apply(entity)`, which sets each fluid box's
`pipe_picture`, its `mirrored_pipe_picture` when the kit has a flipped set, `pipe_covers = nil`, `draw_only_when_connected = true` and
`secondary_draw_orders`, and the heat source's `heat_picture` with both covers unset.

## Heat connections

- Each connection's socket, and every heat pipe's copper, follows the canonical recipe
  [construction-heat-pipe-connection](../../model/recipes/construction-heat-pipe-connection.md):
  a gland at the edge round the vanilla twin tube ends on the next tile's lines, no copper run
  inside the footprint, and the vanilla heat pipe's own pixels on every tube.
  `forge.bl.heat_pipe.socket` builds it, drawn with the body, and refuses a place where the body
  stands at the edge and leaves no room for the nut rings.
- Heat pipes on the body run on a clear flange or deck. On a rim crossed by castings and lines,
  vanilla-thick tubes break into short pieces and read as clutter.
- The glow sprite is the heat pipes' emission alone (objects tagged `connection_heat`, their
  material at `HeatGlow` 1), every other solid a holdout, lights and bounces off, ungraded,
  through the view the material was painted for: vanilla's heated heat pipe pixels on the tubes,
  at their alpha ([glow-and-emissive.md](glow-and-emissive.md)).

## Verification

| Check | Fails |
|---|---|
| `body_check`, in `forge review` and `--form` (`tests/test_connections_blender.py`) | A body solid standing in a fluid place's tube before its host, on its target tile, or in its edge tile: a plan strip `TUBE_R / 2` either side of the connection, from past the footprint edge to a tile inside, up to the axis plus `FLANGE_R` plus 0.1. Measured on the north-facing body with no fitting built. A solid whose plan bounds enclose the host, such as a rope band, counts as the host. A declared fluid socket ends the place's rays ([Declaring](#declaring)); a fluid socket that draws in the body render, is not a mesh or meets no tube ray fails. A host that is not a drawn mesh fails. `review.json` `connections` declares the places, and a missing key fails the review. |
| `registration` (`tests/test_connections_blender.py`) | A fitting's tube, flange or nuts off vanilla's sizes, its face or axis off its anchor, its vessel's metal, finish or object space lost, a part whose faces point into its solid, a body solid in its tube or on its target tile. A heat socket's tubes off vanilla's lines (front 0.02 px, other 0.5 px), drawn past the edge, without a partner, untagged, or hidden from the body. A declared fluid socket ends the tube's rays as in `body_check`. |
| `kit_problems` | A fluid place other than north that drew nothing, a picture without its shadow, heat without a glow. A picture that draws nothing where the vanilla flange ends, leaves more than `REACH_GAP` (2) px of ground before the body, or has no body within two tiles behind it. Each of these in a flipped set, prefixed `flipped:`, and a flipped set with no mirrored records to check it against. |
| `forge diag connection-shot` | Judged by eye, it measures nothing: a gap at a junction, a fitting on the wrong side of a mirrored building, a fitting or module whose finish or grime does not match its body. `compose --before` sets the previous run's junctions beside each. |
| `forge diag heat-pipe-match` | A run's line error, against the strip window its tile shows, above the tolerance at that pixels per tile (0.5 across and 1.0 up at the standard 64, 0.3 and 0.8 at 128), or mean colour more than 9 levels off vanilla's in a channel. Each limit is the worst observed over 60 along phases on the chamber and the kettle plus a margin of 0.07 to 0.12 levels, because the residual moves with phase and an unsampled phase may sit above the sampled worst; a quarter pixel off vanilla's lines reads 3.5 to 8.7. |
| `forge diag heat-pipe-shot` | A socket orientation's line error above its noise floor in any shot, or no vanilla run to read it against. An orientation whose sockets are edge only, with no interior to measure, is reported "not measurable: edge-only" under `skipped` and neither passes nor fails; judge it by eye in the review board. |

## Finishes

Weather by part and by cause ([modelling-materials.md](modelling-materials.md#weather-a-machine-by-part-and-by-cause)).
Some paint is allowed. Two rules come from regressions:

- A palette builder run again must keep every existing material and the weathered group as it
  stands. Rebuilding the palette replaced the per-part finishes and washed out every vessel, and
  weathering again on a stage replay dropped pass 14's baked finish from the moving parts. The
  chamber's `worn()` keeps an existing material, `mats()` points a recreated one at the weathered
  copy (`cc_weather.adopt`), and the weathering and wear-hold review checks fail a part that lost
  its finish.
- A new part gets its finish from `cc_weather.finish(objects)`, which applies roles by name
  pattern. Name a new part to match a role, or add its pattern, before rendering.

## Corrections the owner has had to repeat

- Never bake pipe stubs into the body at connections [owner 2026-11-26: "the pipes should only
  show as pipe covers when pipes are placed near an accepted fluid box. this should be a known
  ... rule already"].
- Anything that meets vanilla art takes vanilla sizes: pipes, flanges, heat pipes and clamps.

## Tools

| Need | Tool |
|---|---|
| Declaration, fittings, clearance, kit | `forge/connections.py` (`declare`, `mirror`, `side_y`, `screen`, `conn_clear`, `adopt`, `fitting`, `build`, `render_kit`, `reach`, `registration`, `kit_problems`) |
| Fluid junctions in game | `forge diag connection-shot run --project <id> --entity <name>`, then `compose <out-dir> --before <earlier-out-dir>` |
| Masonry arch modules | `ring_parts.py` in the ring kiln's bundle (`port_materials`) |
| Heat sockets and copper | `forge/heat_pipe.py` (`RADIUS`, `HALF_GAP`, socket sizes), `forge/bl/heat_pipe.py` (`socket`, `material`, `tag`), `forge diag heat-pipe-match`; in game, `forge diag heat-pipe-shot` |
| Construction review | `write_review_config.py`, then `forge review <build> --source <candidate>` |
| Texture cost | `forge run <build>` (packed budget) ([sprite-memory.md](sprite-memory.md)) |

The contact chamber's `07_infill.py`, `15_v7_heat_sockets.py` and `render_kit.py`, and the
kettle's `kettle_parts.py`, keep their own copies, because their approved builds are pinned.

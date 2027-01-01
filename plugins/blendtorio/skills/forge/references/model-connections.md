# Fluid and heat connections

Read when: modelling a building with fluid or heat ports, building the vessels behind them,
setting up a connection kit, or fixing a fitting the owner flagged.

On a one-view building, the main body stays fixed while the connection fittings turn or swap with
the recipe. Use `forge/connections.py` (`declare` and `mirror` for layout, `build` for fittings,
and `render_kit` for sprites, `kit.json`, and `kit.lua`). See `tests/fixtures/connections_scene.py`
for a working example.

## What the body sheet carries

- **Keep fluid fittings off the body sheet:** The connection kit draws pipe fittings only when a
  pipe is actually attached. `body_check` rejects any pipe stub, nozzle, collar, or flange baked
  into the bare building.
- **Leave room for connected pipes:** Plan every facing together with the footprint so adjacent
  pipes have clearance (`conn_clear`). In the brief's technique plan, name what part each distinct
  coupling meets, its material, how it fastens, and where it wears. If an exposed pipe turns into
  the ground, explain why it goes underground.
- **Shape each cover to the building:** Keep the vanilla pipe end, and mould the building end to
  fit the real wall, tank skirt, slope, or frame (for example, a ribbed saddle flared onto a tank
  or a shoe wrapped around a cooler frame clear of its shutters). Never tack on a plain box or
  flat pad just to catch a pipe.
- **Prove one coupling before repeating it:** Render one example at game size with its fitting kit
  attached (and verify installed fittings in game after installation per `## Verification`). If the
  vanilla flange hides the shaped joint, revise the profile so the joint reads cleanly. Reuse the
  same coupling where the receiving surface and construction match.
- **Give every pipe real wall thickness and backing:** Run the full pipe bore into a closed wall
  or turn it full-size into the ground — even hidden joints need full width and solid backing. Aim
  for `0.3` tiles of wall (`19.2 px` at `64 px/tile`; the grid check counts `18 px` as enough).
  The thin share of the flange plus the open share of the bore must stay below `18%`.
- **Start flush at the pipe:** Only declared brick or stone mouths may sit back from the edge.
  Show at least `3 px` of neck beyond the vanilla flange at visible joints. North covers may sit
  behind the building.
- **When a straight pipe cannot reach the wall:** Build the shaped connecting piece as a kit vessel
  ([Declaring](#declaring)). If part of the building blocks the pipe, move the part or the port —
  never push a pipe through solid machinery.
- **Match vanilla sizes wherever parts meet vanilla art:** Pipe bore, end flange, heat-pipe twin
  tubes, clamp spacing, and pixels must match vanilla exactly.

## Declaring

`declare(spec, connections, rotatable=, hosts=, heights=, sockets=, kit_vessels=, ground=, masonry=)`
takes the north-facing prototype's connection list (`kind`, `position`, `direction`, and 1-based
fluid `box`) and returns one place per tile edge keyed by side initial and tile index (`S1`, `E0`).
A rotatable building gets one place per connection per facing. `declare` refuses and lists every
error if:

- a direction is not one of the four cardinals, or a position sits off its edge row or tile centre;
- two connections of the same fluid box face the same direction from different places (Factorio
  supports only one `Sprite4Way` `pipe_picture` per direction);
- two connections share one tile edge in one facing, or fluid and heat share a place;
- a fluid place has none — or more than one — of `hosts`, `kit_vessels`, or `ground`;
- a rotatable building's footprint is not square;
- a `sockets`, `kit_vessels`, or `ground` key is not a declared fluid place; one socket or vessel
  object is listed at two places; a socket lists its own host; or a socket sits at a kit-vessel or
  ground place.

How the three hidden helpers work:

- **Fluid socket (`sockets`):** A nozzle or elbow buried inside the host that bridges fluid from
  the host to the fitting (never a slab or pier). Hidden from the body render.
- **Kit vessel (`kit_vessels`):** A small vessel that replaces the host and is drawn by the kit
  only when a pipe connects. Hidden from the body render.
- **Ground port (`ground`):** No vessel behind the port; the kit bends the fitting down into the
  ground.

`body_check` stops each ray at the first host, socket, or kit vessel it hits. Because `fitting`,
`build`, and `registration` do not handle kit vessels automatically, build a kit vessel's cover
yourself with vanilla flange dimensions ([Fluid fittings](#fluid-fittings)), tag every part with
the place's `KEY` and `KIND`, and validate it with `render_kit` and `kit_problems`.

### Handing the covers to the check

Either save the covers in the `.blend` tagged with `KEY` and `KIND` (with their collection and
camera visibility enabled), or set `connections.covers` in `review.json` to `"fitting"` (for
standard host fittings) or a kit script whose `build_covers(spec, records)` builds and tags the
shipped covers (list any imported helper modules in `review_helpers`). Omit `--covers` when using
saved covers:

```powershell
$env:FORGE_WORKER_LANE = 'cpu'; python scripts/background.py -b <model.blend> --python-exit-code 1 -P scripts/cover_check.py -- --build <build> --covers <covers.py>
```

Only the owner can waive a cover failure. Record approved waivers in `connections.cover_exceptions`
as `{"S1": {"checks": ["path"], "reason": "<owner's words> [owner YYYY-MM-DD]"}}`. Check keys are
`join` (pipe start), `gap` (gap at wall), `show` (too little visible neck), `path` (wall depth),
`narrow` (pinched pipe), `backing` (missing support), and `missing` (agreed absent cover). Delete
stale exceptions; unchecked covers still block review.

## Fluid fittings

- `fitting` builds each cover separate from the body (hidden from body renders and tagged with its
  place key): a tube of vanilla bore (`ports.TUBE_R`, `0.305`) running from inside the host vessel
  to a vanilla end flange (`FLANGE_R = 0.398`, `FLANGE_T = 0.047`) with twelve nuts behind it.
- Match the host vessel's metal, finish, and joint style; `adopt` copies its object space and
  `forge_` properties.
- **Anchor positions:** On north and south edges, the flange face sits `PORT_Z` (`0.25`) past the
  edge; on east and west edges it sits directly on the edge. Side fittings sit `2 px` above the
  adjacent tile's centre, and heat sockets `0.5 px` above (`UP_PX`), placed via
  `side_y(spec, south, z, up_px)`.
- **Rendering the kit:** `render_kit` renders each place through the body's camera and lighting
  (all other solids set as holdouts, plus the fitting's own shadow pass), crops it, and computes
  its shift from the target tile. Fully hidden places get `util.empty_sprite()`. It also records
  `reach` (whether the sprite meets the vanilla flange and the longest exposed ground gap before
  the body). Launch kit renders through `scripts/background.py` on the default GPU device.
- **Flipped buildings:** If the entity uses `graphics_set_flipped`, render a mirrored kit with
  `render_kit(..., mirrored=(spec_f, records_f, scene))`, emitted as each box's
  `mirrored_pipe_picture`.

## Masonry fittings

List every brick or stone fluid port in `review.json` under `connections.masonry`. For a separate
kit on an already-approved body, pass those keys to `declare` or keep `masonry=True` on rotated
records. Forge also detects generated brick hosts automatically from their `brick_uv` mesh
attribute. Keep the masonry requirement intact across rotations and mirrors.

- Build a running-bond barrel vault over the metal core and a rowlock brick ring around the mouth
  (radii `0.36` to `0.495`, depth `0.12`).
- **Placement:** On north and south ports, put the axis at `z = 0.40` with the face `0.05` inside
  the seam anchor. On east and west ports, start at `z = 0.205` on
  `side_y(spec, row, z, UP_PX['fluid'])` with the face on the tile edge. If the host needs a
  higher axis along that line, keep the core and masonry cover concentric.
- Match the wall's brick and grime, adding soot where gas escapes and dampness at the foot.
- Keep both meshes hidden from body renders, tagged with the fitting's `KEY`, `KIND = "fluid"`,
  and `PART` set to `"vault"` or `"rowlock"`. Render them together in the connected `pipe_picture`
  so an unconnected port shows only the clean wall.

## How Factorio draws connection art

Verified on Factorio `2.1.23` (probe again on an engine update):

- `pipe_picture` is keyed by the port's facing after rotation and drawn on the neighbouring target
  tile. With `draw_only_when_connected = true` and `pipe_covers` unset, an open port draws nothing
  (buildings never draw end caps — pipes own end caps).
- A `draw_as_shadow` layer inside a pipe picture falls onto the ground, never over the adjoining pipe.
- `secondary_draw_orders = { north = -1 }` draws the north fitting behind the building body.
- Flipped buildings draw `mirrored_pipe_picture`, keyed after mirroring and then rotating.
- On heat sources, leave `pipe_covers` and `heat_pipe_covers` unset unless the owner asks for them.
- Heated connection art uses vanilla's tint `{0.5, 0.4, 0.3, 0.5}` plus a `draw_as_light` copy
  clipped by `render_kit` to the building's silhouette.
- When a recipe is selected, a fluid box draws only while that recipe actually uses it.

`kit.lua` outputs the sprites and `<entity>_kit.apply(entity)`, which wires `pipe_picture`,
`mirrored_pipe_picture`, `pipe_covers = nil`, `draw_only_when_connected = true`,
`secondary_draw_orders`, and the heat source's `heat_picture`.

## Heat connections

- Follow the `construction-heat-pipe-connection` recipe for every socket and copper heat run: build
  a gland at the footprint edge around vanilla's twin-tube ends on the neighbouring tile's lines,
  keep copper runs off the interior footprint, and use vanilla pixels on every tube.
  `forge.bl.heat_pipe.socket` builds the socket and renders it with the body.
- Place heat pipes on a clean flange or deck — on a busy rim they turn into visual clutter.
- Render the heat glow sprite from heat-pipe emitters alone (objects tagged `connection_heat`),
  ungraded, with every other solid as a holdout.

## Verification

Run `registration` on built fittings and `kit_problems` on the rendered kit (including mirrored
mappings), and fix every error before moving on — the main body review cannot inspect hidden
fitting meshes. For masonry covers, `registration` and `render_kit` check the crown and both sides
of the arch against the pipe axis; a missing or misplaced vault or ring fails. `render_kit` also
masks the metal core to measure visible masonry, and a copper-only crop fails.

Include `pipe-covers.png` from `review_evidence` in `construction_evidence`. Zoom in on every
joint, facing, and flipped state, and add a second camera angle for joints hidden behind the body.
Note any bent masonry mouths or unmeasured necks. Watch for short tapers pinching between the last
slice and the wall, open daylight wedges up to `7 px` (at `64 px/tile`), and visible kinks or waves
even when the pipe technically touches.

`render_kit` may set `cover_meets_body` for a clean bend or ground visible beside a neck, provided
both have measured width and solid backing (even under a hood). For a straight neck, all three test
lines must reach the body, at most one outer line may see ground, and all 24 rim points must land
without a gap. Re-render older kits to populate `reach`.

After installing the building in the mod, compare open and connected ports in game by day and
night across every facing and mirror state, and keep both captures with the delivery. Check the
wall, cover, and neighbouring pipe together — stop if the wall hides an exposed vault, a fitting
caps a connected pipe, or a cover remains on an unconnected port. Re-check layer order in both
idle and working states whenever draw order changes.

| Check | What fails it |
|---|---|
| `body_check` (in `forge review`) | Any body solid inside a fluid port's tube before its host, on its target tile, or in its edge tile |
| `cover_check` (in `forge review` and `covers` gate) | Missing covers, wall gaps, thin or open walls, overhangs, or joints hidden behind the pipe flange |
| `registration` | Off-vanilla fitting sizes, off-anchor face or axis, lost vessel finish, inverted normals; heat-socket tubes off vanilla lines, past the edge, unpaired, untagged, or hidden |
| `kit_problems` | Blank non-north sprite, missing shadow/heat glow/flange, or (without a bend explaining it) over `2 px` of ground or no body within two tiles — including flipped sets |
| `forge diag heat-pipe-match` | Heat-pipe line alignment or mean colour off vanilla beyond tolerance |

Watch for seam gaps, flipped fittings on the wrong side, finish drift, and heat sockets off the
vanilla centreline.

## Finishes

Weather fittings by part and physical cause (`model-materials.md`). If you re-run a palette builder,
keep existing materials and weathered groups intact — rebuilding them from scratch washes out every
vessel. Assign every new part a finish role by name pattern before rendering.

## Corrections the owner has repeated

- Never bake pipe stubs into the building body at fluid connections.
- Anything that meets vanilla art must use exact vanilla dimensions: pipes, flanges, heat pipes,
  and clamps.

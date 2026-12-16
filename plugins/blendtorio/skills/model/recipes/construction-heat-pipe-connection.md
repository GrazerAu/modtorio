---
name: construction/heat-pipe-connection
kind: construction
status: canonical
intents: heat pipe, heat connection, heat socket, heat pipe copper, heat pipe colour, heat gland, heat pipe material, heated pipe glow, heat exchanger ending, vanilla heat pipe match, heat pipe building
impl: forge/bl/heat_pipe.py
last_verified: 2026-10-17 (against forge/heat_pipe.py, forge/heat_pipe_ingame.py, scripts/heat_pipe_match.py at 64 and 128 px per tile with --phases 60 on the chamber and the kettle, and scripts/ingame/heat_pipe_shot.py)
summary: Every heat pipe a building draws takes heat_pipe.material, the vanilla heat pipe's own pixels on the building's tubes; each heat connection shows a socket at the edge on the vanilla pipe's lines, never a copper run.
---

# A heat connection and the heat pipe copper

WHAT
: The copper of every heat pipe a building draws, and the socket at each heat connection, so a
  vanilla heat pipe placed on the next tile joins it.

APPLIES WHEN
: A building with a heat energy source or heat buffer draws heat pipes on its body or a socket at
  a heat connection.

DO NOT APPLY
: A fluid connection ([model-connections.md](../../forge/references/model-connections.md#fluid-fittings)).
  Copper that is not heat pipe: patches, tracers, bus bars. Those take the building's own copper.

## PREFERRED METHOD

1. Every heat pipe takes one material per building, `heat_pipe.material(name, scene)` from
   `forge.bl.heat_pipe`. For the camera it emits the pixel of vanilla's straight heat pipe at the
   same place across and along each tube, so a tube reads as the vanilla pipe on the next tile
   under any lights. The grade passes it by. Other rays see a diffuse of its mean colour. Its
   `HeatGlow` value node, 0 at rest, switches it to vanilla's heated heat pipe, through the same
   view, for the glow kit. Every pass that draws it raises in a scene with another view.
2. The material adds the `forge_ungraded` AOV to every view layer and feeds it to each scene's
   grade, and `grade.build` feeds it too, so either may come first. A grade built before its
   `Ungraded` input existed raises; rebuild it with `grade.rebuild`. The base pass raises when a
   shown material writes the AOV and the grade does not take it.
3. Lay tubes at vanilla size: twin tubes of radius `RADIUS`, each `HALF_GAP[run]` from the run's
   centre line (`forge.heat_pipe`). A run longer than a tile takes one dark clamp about 0.16 long
   per tile, as vanilla's does; the material draws none. Banding closer than one clamp a tile
   reads as a different part.
4. Once a tube mesh is built or edited, call `heat_pipe.tag(ob, scene)` on it with the forge
   camera. It reads each connected tube as straight or a circular arc, pairs it with its partner
   and records the camera and placement on the mesh; every pass that draws the material raises
   on a mesh untagged or tagged for another. Tag again after moving the camera or the tube. It
   raises on a tube with no partner, on a tube more than a pixel off vanilla's 9 across, and on a
   pair of arcs in different planes. A merge by distance that joins a touching pair up the screen
   into one part shows as a tube with no partner.
5. At each heat connection, a socket at the edge:
   - Find the tile the vanilla pipe stands on with `heat_pipe.tile_centre(spec, east, south)`,
     in tiles from the entity's position. Put the pair's centre line on that pipe's lines with
     `heat_pipe.run_axis(scene, tile, outward, z)`, z the tube axis height.
   - Run the tubes past the edge, 0.3 at the forge's 45 degrees, then cut them with
     `heat_pipe.view_cut(ob, edge, outward, scene)` at the edge's ground point. The cut holds the
     view, so the tubes' image ends on the screen line where the next tile's sprite starts, with
     no end face.
   - Two nut rings, outer radius `RADIUS + 0.02`, 0.036 thick, have their outer face 12 mm inside
     the edge.
   - A cast gland, 0.42 across, 0.26 deep and 0.09 above the tubes, stands behind the rings with
     three bolts on its face. It sinks into the vessel behind it where that is nearer. Where
     nothing is, it stands on the ground as a junction box. Where the part behind stands proud
     of the gland's face, the rings, shortened, and the bolts sit on that part, measured by a
     ray along the run; the clearance gate fails rings or bolts buried in it.
6. Leave the heat source's `pipe_covers` and `heat_pipe_covers` unset unless the owner asks for
   caps on unused connections ([model-connections.md](../../forge/references/model-connections.md#heat-connections)).
7. Caps on unused connections, when the owner asks for them:
   A building whose owner asks for a cap on each unused heat connection [owner 2026-12-13, of the sun
   kiln: "only if the stone caps don't look like those low poly rectangles"] models one cover per
   facing, hidden from the body render, every part tagged `COVER` with the key of the place it stands
   at. `render_kit` renders each as that facing's `pipe_covers` (`cover-<edge>.png` and its shadow),
   and the parts it also tags `HEAT_TAG` as its `heat_pipe_covers` (`cover-<edge>-heated.png`, drawn
   as the heat glow is). `cover_places` refuses a tag at no heat place and two covers facing one
   way; `kit_problems` fails a facing that has a heat connection and no cover. A cover the body
   hides (alpha under `COVER_HIDDEN_ALPHA` everywhere) is recorded hidden and its facing draws nothing.
   - The engine draws one cover picture at every unused connection that faces its way, so every
     place of a facing meets the cover with the same part at the same place on its tile: one module
     per connection, built identically at each corner, never a bespoke ending per place.
   - The cold cover draws under the body. On a north face it shows only above the body's outline,
     so behind a part as tall as the cover it is hidden. On a south face it shows only in front of
     the plane at 45 degrees through the edge (plan y + z below the edge's y), so its visible height
     is its depth out from the face: there it is a sill on the ground, a stopper against the face
     showing as a thin strip (critic, 2026-12-13). East and west faces draw edge on, and their
     covers show whole: a stopper flush on the face, never off it behind a seam, which read as a
     pipe union.
   - A heated cover is the cover's ember parts alone (a spy hole's coal), never the whole cover:
     it fades in over the body, so an opaque copy would show through the body art part-way.
   - The body's part at each connection is drawn whether or not a pipe is joined, so it reads
     finished both ways: shallow sockets where vanilla's twin tubes seat, never open black bores,
     which read as goggles cold and eyes hot, nor a pipe run past the edge.

REUSABLE IMPL
: `forge/heat_pipe.py`: the strips, each tube's line (`roles`), the gains (numpy only).
  `forge/bl/heat_pipe.py`: `material`, `paint`, `tag`, `tile_centre`, `run_axis`, `view_cut`,
  `straight_run`, `ground_shadow`. `forge diag heat-pipe-match` compares against vanilla and
  calibrates `forge/heat_pipe_gains.json`.

LOCAL EXEMPLAR
: A contact chamber's heat-socket authoring pass. Its gland geometry uses the
  chamber's own helpers (`tbox`, `tlathe`, `acc`).

AVOID BY DEFAULT
: A copper run from the edge into the body. It shows on every connection, used or not.
: A lit copper, `mat.copper` or a copper tinted toward the heat pipe. Vanilla lights its run
  across the screen dark and its run up it bright, though their tops face the same way. Under the
  chamber's lights and grade one lit finish for both runs came out 40 levels too bright across the
  screen and 39 too dark up it.
: Tile centres taken from the ground origin. The engine draws the entity's position at the
  registration point (`tile_centre`); a tile counted from ground y 0 put the chamber's run 0.6 px
  off vanilla's lines.

EXCEPTIONS
: Heat pipes the building shows away from its connections, such as the chamber's collar jacket,
  take the same material and tags. A tube that is neither straight nor a circular arc is not
  supported.
: Another view transform, look, pixels per tile, pixel filter or ground squash: `paint` raises
  until `heat_pipe_match.py --calibrate 3` stores gains for it. The match renders at any whole
  multiple of vanilla's 64 px per tile and compares each tile box-averaged to 64. Gains are stored
  for the forge view at 64 and 128; a build at another calibrates on any source of the same view
  with `--ppt`.
: A rotated view, or a tube that moves, needs tags per view and pose; one set holds for one
  camera and pose.

VERIFY
: `forge diag heat-pipe-match <build> <out-dir> --source <source.blend>`,
  with `--ppt N` to match at other pixels per tile than the build's. Read `heat-pipe-joins.png` at
  4x. Line error is read against the strip window each tile shows. It passes at most 0.5 levels
  across the screen and 1.0 up it at 64 px per tile, 0.3 and 0.8 at 128: the worst over 60 along
  phases on the chamber and the kettle plus a margin. Mean colour passes within 9 levels a channel.
: The build's assert on each socket: the front or right tube within 0.02 px of vanilla's line, and
  nothing of the tubes past the edge on screen.
: In game: `forge diag heat-pipe-shot run --project <id> --entity <name>
  [--recipe <name>]`. Read `heat-joins.png`: the pipe meets the nut rings, with no copper beyond
  them on an unused connection. In `report.json` a socket's line error at or under its noise floor
  matches vanilla. The floor is vanilla's own pixels, read at the sockets' positions along the run,
  against vanilla's whole lines; two straight vanilla tiles differ by under 0.3 levels, so they
  give no floor. A socket is `edge only` when under a third of its pixels have heat pipe on both
  sides along the run: too little tube to read. An edge-only socket is reported "not measurable:
  edge-only" under `skipped` and neither passes nor fails; judge it by eye in the review board.
  The chamber measured 10.5 against a floor of 10.8 up the screen cold by day, and 8.8 against
  14.0 at 1000 C by night; its sockets across the screen are edge only.

PROMOTE
: Canonical at the owner's request, 2026-10-11. Move the socket geometry into `forge/bl/parts`
  when a second building builds one.

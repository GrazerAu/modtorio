---
name: construction/fluid-connection
kind: construction
status: canonical
intents: fluid connection, pipe connection, pipe stub, pipe cover, pipe cap, spout, nozzle, outlet, flange at a connection, fitting kit, pipe picture, where a pipe meets a building, tank connection, storage tank pipe, fluid box
impl: forge/connections.py
last_verified: 2026-11-26 (against forge/connections.py declare, from_review, body_check, fitting, build and kit_problems, and the tank pipe_picture probe)
summary: Declare each connection, put a vessel behind it and leave the body bare there; the fitting is a kit sprite the engine draws only while a pipe is joined, and a building's free connection draws nothing.
---

# A fluid connection

WHAT
: Where a pipe meets a building: the body face behind each connection's place, and the fitting
  the engine draws there while a pipe is joined.

APPLIES WHEN
: A building with fluid boxes: a machine, a tank, a vat store, a cistern, a boiler. Any part
  modelled at the place a pipe joins: a stub, a spout, a nozzle, a collar, a flange.

DO NOT APPLY
: A heat connection ([construction/heat-pipe-connection](construction-heat-pipe-connection.md)).
: A pipe entity's own sprites, its straight runs, corners and end caps. Those belong to the pipe
  ([construction/pipe-tube](construction-pipe-tube.md)), and only a pipe draws a cap.
: A fluid layer inside the body, such as a vat's surface ([model-glow.md](../../forge/references/model-glow.md)).

## PREFERRED METHOD

1. Declare the connections in the brief and in `review.json` `connections`, from the prototype's
   fluid boxes: positions, whether the building rotates, and the host part behind each place.
   `forge.connections.declare(spec, prototype_connections, rotatable=..., hosts=...)` returns the
   places in every facing ([model-connections.md](../../forge/references/model-connections.md)). Draw them on
   the massing board.
2. Put a vessel, a wall or a housing behind each place, reaching to within the fitting's depth of
   the edge. A place with no face behind it moves the connection or the feature, or, where the
   consumer's kit draws one, ends in the ground (`ground`,
   [model-connections.md](../../forge/references/model-connections.md#declaring)), before the owner approves
   the massing.
3. Model nothing between the vessel and the edge. No stub, spout, nozzle, collar or flange is
   baked into the body, rotatable or not: the body shows in every facing and every recipe, joined
   or not, so a baked stub shows where no pipe is joined.
4. Build the fitting in the connection kit, `forge.connections.build(spec, records)`: a lathed
   fitting at vanilla pipe size, anchored on the place (`anchor`, `target_ground`). It renders to
   the prototype's `pipe_picture` with `draw_only_when_connected = true`, so the engine draws it
   only while a pipe is joined.
5. Leave `pipe_covers` unset. A building's free connection draws nothing.

REUSABLE IMPL
: `forge/connections.py`: `declare`, `from_review`, `body_check`, `anchor`, `target_ground`, `conn_clear`, `fitting`, `build`,
  `kit_lua`, `kit_problems`.

LOCAL EXEMPLAR
: A project's fitting kit, where its content root names one in `recipe-exemplars.toml`. Prior art,
  not a reusable API.

AVOID BY DEFAULT
: A pipe stub, spout or flange baked into the body [owner 2026-11-26: "Stubs should are fucking
  shit ... the pipes should only show as pipe covers when pipes are placed near an accepted fluid
  box. this should be a known ... rule already"].
: A cap or cover drawn on a building's free connection, through `pipe_covers` or the kit [owner
  2026-11-26: "For buildings, no cap . Cap only on pipes"].
: A plain cylinder for the fitting. `fitting` gives it the vanilla pipe's bore and the vanilla end
  flange with eased edges.

EXCEPTIONS
: A spout that is the building's working part and not a connection, such as a fountain's mouth,
  is modelled; it stands away from every connection's place.
: A tank with one fluid box takes one connection per direction: the engine draws the box's
  `pipe_picture` at each joined connection's target tile and nothing at a free one (2.1.25,
  `store:_workspace/evidence/tank-pipe-picture-probe-2026-11-26/`).

VERIFY
: `forge review <build>`, `--form` included, refuses a `review.json` without `connections`, and its
  `body_check` (`forge.connections`) fails a body solid at a fluid place before its host or on its
  target tile, measured with no fitting built.
: `kit_problems` on the rendered kit: each port's sprite reaches the edge and lies on the
  connection's place.
: In game: a free connection shows the bare body; a joined pipe shows the fitting.

PROMOTE
: Canonical at the owner's request, 2026-11-26.

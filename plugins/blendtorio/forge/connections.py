"""Connections: one declaration with two implementations, fluid ports and heat sockets (BRIEF C5,
STANDARD-construction part 2). A build declares, builds, renders the kit and verifies, in that
order.

`declare` reads the prototype's connections on the north-facing entity and returns one record per
place on the body where a connection can stand. A building with one view keeps its body still
while the engine turns its connections, so a rotatable building has a place for each connection in
each facing; each place has a key, its edge's initial and its tile counted from the west or the
south (`S3`, `E0`). Declarations outside the support bounds raise `DeclarationError` with every
problem, before any geometry exists.

`build` lays each place's hardware on the body, apart from the body and hidden from its render:
a fluid fitting (tube, vanilla end flange and nuts, adopted into its host vessel's object space
and finish) or a heat socket (`forge.bl.heat_pipe.socket`). `render_kit` renders each fluid key
through the body's camera with every other solid an opaque holdout, plus its shadow on the
ground, and the heat pipes' glow clipped to the body; a flipped entity's twin scene, declared
through `mirror`, renders its own set. It writes the sprites, `kit.json` and `kit.lua`. `verify`
measures the built hardware against the declaration and vanilla (`registration`), and the kit
against its declaration, including how far each picture reaches from the vanilla flange to the
body (`kit_problems`, `reach`). `forge review` reads the declaration from `review.json`
(`from_review`) and measures the saved body at each fluid place with no fitting built, a declared
socket or kit vessel standing in for the solids the consumer draws there (`body_check`); it and `registration`
find a stub or an obstruction with one ray test (`body_clearance`).

Covers policy (K6, probe 10.1, 2026-10-16): a fluid box draws its `pipe_picture` only when
connected (`draw_only_when_connected = true`), centred on the target tile and keyed by the
connection's facing after rotation; `pipe_covers` stays unset, so an unconnected box draws
nothing. Heat leaves `pipe_covers` and `heat_pipe_covers` unset, which draw nothing on an unused
connection, unless the build models a cover per facing (objects tagged `COVER` with the place key
they stand at, hidden from the body render): `render_kit` then renders each as the heat source's
`pipe_covers`, which the engine draws centred on the target tile of every unused connection that
faces that way, under the body art, and its ember parts glowing as `heat_pipe_covers`, which it
draws over the body, fading in with temperature (2.1.25, the sun kiln's probe, 2026-12-13). A fluid
picture carries a `draw_as_shadow` layer, which falls on the ground and never
over the neighbouring pipe; a heat socket has no separate shadow layer, because the body's shadow
render includes its sockets (K11).

The pure part (declaration, `side_y`, `conn_clear`, the Lua) imports no Blender module; `build`,
`render_kit`, `registration` and `body_check` import bpy inside their bodies, so system Python
imports this module and tests it.
"""

from __future__ import annotations

import json
import math
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from . import heat_socket as hp
from . import ports
from .contract import entity_graphics
from .views import source_yaw

KINDS = ("fluid", "heat")
EDGES = ("north", "east", "south", "west")
VECTOR = {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}   # Factorio, +y south
OUTWARD = {"north": (0.0, 1.0, 0.0), "east": (1.0, 0.0, 0.0), "south": (0.0, -1.0, 0.0),
           "west": (-1.0, 0.0, 0.0)}                                             # Blender plan, +y north
DIRECTION_IDS = {0: "north", 4: "east", 8: "south", 12: "west"}                  # defines.direction, 2.0
PX = hp.PX                                    # K4: projected offsets are sprite px at 64 per tile
UP_PX = {"fluid": ports.UP_PX, "heat": hp.UP_PX}
RUN = {"north": "vertical", "south": "vertical", "east": "horizontal", "west": "horizontal"}
KEY = "connection"                            # object props: the place key, kind and part
KIND = "connection_kind"
PART = "connection_part"
COLLECTION = "Connection fittings"
HEAT_TAG = "connection_heat"                  # a heat pipe the glow draws, socket or body run
COVER = "connection_cover"                    # a heat cover's part: the place key it is built at
# A cover whose rendered alpha stays below this everywhere is hidden by the body: its facing draws
# nothing rather than the antialiased specks round the body's outline.
COVER_HIDDEN_ALPHA = 0.5


class DeclarationError(ValueError):
    """A declaration outside the support bounds; `problems` lists every one."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("connection declaration rejected:\n  " + "\n  ".join(self.problems))


@dataclass(frozen=True)
class Connection:
    """One place on the body where a connection stands in some facing of the entity.

    kind      'fluid' or 'heat'.
    edge      the footprint edge the connection faces out of at this place.
    position  the connection's tile, Factorio tiles from the entity centre, +y south.
    key       the place: edge initial and tile index from the west (north, south edges) or from
              the south (east, west edges).
    host      the vessel object a fluid fitting leaves, drawn by the body; None for heat and for a
              place served by a kit vessel or ending in the ground.
    z         the tube axis height, plan units.
    uses      ((fluid box, quarter turns), ...): the boxes whose connection stands here, and in
              which facing of the entity; empty for heat.
    socket    the objects carrying the fluid from the host to this place's fitting, hidden from the body render and
              drawn by the consumer in the facings that use the place; empty for none.
    kit_vessel the vessel objects a fluid place's fitting leaves in place of a host, hidden from the
              body render and drawn by the consumer's kit with the fitting, only where a pipe is
              joined; empty for a place with a host.
    ground    a fluid place whose fitting has no vessel: the consumer's kit turns it down into the
              ground in the edge tile, as a pipe-to-ground, only where a pipe is joined.
    masonry   the connected picture needs a barrel vault and a rowlock around the fitting.
    """

    kind: str
    edge: str
    position: tuple[float, float]
    key: str
    host: str | None = None
    z: float = 0.0
    uses: tuple[tuple[int, int], ...] = ()
    socket: tuple[str, ...] = ()
    kit_vessel: tuple[str, ...] = ()
    ground: bool = False
    masonry: bool = False

    @property
    def target(self) -> tuple[float, float]:
        """The tile the vanilla pipe stands on: position plus one tile outward."""
        dx, dy = VECTOR[self.edge]
        return self.position[0] + dx, self.position[1] + dy

    @property
    def run(self) -> str:
        """The screen orientation of a run through this place."""
        return RUN[self.edge]


def _direction(value) -> str | None:
    if isinstance(value, str):
        return value if value in EDGES else None
    return DIRECTION_IDS.get(value)


MIRRORED = {"north": "north", "east": "west", "south": "south", "west": "east"}


def mirror(prototype_connections) -> list[dict]:
    """The connections of the flipped entity, as `declare` takes them: the engine mirrors each
    across the entity's north-south axis, x to -x and east to west, before it turns it (in game,
    the solid-fuel firebox's eight placements, 2026-10-22). Declare the flipped scene's records from
    these, with that scene's hosts."""
    out = []
    for c in prototype_connections:
        c = dict(c)
        edge = _direction(c.get("direction"))
        if edge is not None:
            c["direction"] = MIRRORED[edge]
        position = tuple(c.get("position", ()))
        if len(position) == 2:
            c["position"] = (-float(position[0]) + 0.0, float(position[1]))
        out.append(c)
    return out


def rotate(position, edge: str, turns: int) -> tuple[tuple[float, float], str]:
    """A connection after `turns` quarter turns clockwise: (x, y) becomes (-y, x) each turn."""
    x, y = position
    for _ in range(turns % 4):
        x, y = -y, x
    return (x + 0.0, y + 0.0), EDGES[(EDGES.index(edge) + turns) % 4]


def _tiles(n: int) -> list[float]:
    return [-n / 2 + 0.5 + i for i in range(n)]


def _edge_index(spec, edge: str, position) -> int:
    w, d = spec.tiles
    if edge in ("north", "south"):
        return round(position[0] + w / 2 - 0.5)
    return round(d / 2 - 0.5 - position[1])


def place_key(spec, edge: str, position) -> str:
    return f"{edge[0].upper()}{_edge_index(spec, edge, position)}"


def _on_edge(spec, edge: str, position) -> str | None:
    """Why `position` is not a tile of `edge`'s row inside the footprint, or None."""
    w, d = spec.tiles
    x, y = position
    row = {"north": ("y", y, -d / 2 + 0.5), "south": ("y", y, d / 2 - 0.5),
           "east": ("x", x, w / 2 - 0.5), "west": ("x", x, -w / 2 + 0.5)}[edge]
    if abs(row[1] - row[2]) > 1e-9:
        return f"{row[0]} = {row[1]:g} is not the {edge} edge row {row[0]} = {row[2]:g}"
    along, tiles = (x, _tiles(w)) if edge in ("north", "south") else (y, _tiles(d))
    if not any(abs(along - t) < 1e-9 for t in tiles):
        return f"{along:g} is not a tile centre of the {edge} edge ({', '.join(f'{t:g}' for t in tiles)})"
    return None


def declare(spec, prototype_connections, *, rotatable: bool = False, hosts=None, heights=None,
            sockets=None, kit_vessels=None, ground=None, masonry=None) -> tuple:
    """The places of the prototype's connections, one `Connection` each.

    `prototype_connections` are mappings as the prototype lists them on the north-facing entity:
    `kind`, `position` (the connection's tile, `{x, y}` from the entity centre), `direction` (a
    name or a 2.0 `defines.direction` value) and, for fluid, `box`, the 1-based fluid box index.
    `rotatable` adds each connection's place in the other three facings; connections that land on
    one place in different facings share it. `hosts` maps a fluid place key to the vessel object
    its fitting leaves; `heights` maps a place key to its tube axis height (default
    `ports.PORT_Z` for fluid, `heat_pipe.RADIUS` for heat); `sockets` maps a fluid place key to
    the objects of its socket; `kit_vessels` maps a fluid place key to the vessel objects the
    consumer's kit draws with its fitting in place of a host (`body_check`); `ground` lists the fluid
    place keys whose fitting the consumer's kit turns down into the ground, with no vessel.
    `masonry` lists fluid places where the kit must draw a brick cover around the pipe.

    Support bounds (BRIEF C5): four directions; a position on a tile centre of its edge's row of
    the footprint; one connection per tile edge in each facing; within one fluid box, one place
    for each direction its connections face, across every facing, since the engine draws the
    box's one `Sprite4Way` `pipe_picture` at each joined connection's target tile from the image
    of the direction that connection faces (in game on 2.1.25, 2026-11-26,
    store:_workspace/evidence/tank-pipe-picture-probe-2026-11-26/); one kind per place; one of a
    host, kit vessels or a ground ending for every fluid place; a rotatable body square; a socket object in one
    place only, never its host, which the body draws, and no socket at a kit-vessel or ground place;
    a kit vessel object in one place only.
    Raises `DeclarationError` listing every problem."""
    hosts, heights = dict(hosts or {}), dict(heights or {})
    named = {k for k, v in dict(sockets or {}).items() if not isinstance(v, (list, tuple))}
    problems = [f"socket {k} is not a list of object names" for k in sorted(named)]
    sockets = {k: () if k in named else tuple(v) for k, v in dict(sockets or {}).items()}
    loose = {k for k, v in dict(kit_vessels or {}).items() if not isinstance(v, (list, tuple))}
    problems += [f"kit vessel {k} is not a list of object names" for k in sorted(loose)]
    kit_vessels = {k: () if k in loose else tuple(v) for k, v in dict(kit_vessels or {}).items()}
    if ground is not None and (not isinstance(ground, (list, tuple, set, frozenset))
                               or not all(isinstance(k, str) for k in ground)):
        problems.append("ground is a list of fluid place keys")
        ground = ()
    ground = set(ground or ())
    if masonry is not None and (not isinstance(masonry, (list, tuple, set, frozenset))
                                or not all(isinstance(k, str) and k.strip() for k in masonry)):
        problems.append("masonry is a list of fluid place keys")
        masonry = ()
    masonry = set(masonry or ())
    w, d = spec.tiles
    if rotatable and w != d:
        problems.append(f"a rotatable body must be square: its one view cannot turn a {w}x{d} footprint")
    taken, faces, told, places = {}, {}, set(), {}
    for i, c in enumerate(prototype_connections):
        label = f"connection {i + 1}"
        kind = c.get("kind")
        if kind not in KINDS:
            problems.append(f"{label}: kind {kind!r} is not one of {KINDS}")
            continue
        if "positions" in c or c.get("connection_type", "normal") != "normal":
            problems.append(f"{label}: only a normal connection with one `position` is supported")
            continue
        edge = _direction(c.get("direction"))
        if edge is None:
            problems.append(f"{label}: direction {c.get('direction')!r} is not one of the four")
            continue
        given = c.get("position", ())
        if isinstance(given, dict):
            given = (given.get("x"), given.get("y"))
        try:
            position = tuple(float(v) for v in given)
        except (TypeError, ValueError):
            position = ()
        if len(position) != 2:
            problems.append(f"{label}: position {c.get('position')!r} is not an (x, y) pair")
            continue
        why = _on_edge(spec, edge, position)
        if why:
            problems.append(f"{label}: {kind} at {position} facing {edge}: {why}")
            continue
        box = c.get("box")
        if kind == "fluid":
            if not isinstance(box, int) or isinstance(box, bool) or box < 1:
                problems.append(f"{label}: a fluid connection needs its 1-based fluid box index `box`")
                continue
        for turn in range(4 if rotatable else 1):
            pos, facing = rotate(position, edge, turn)
            key = place_key(spec, facing, pos)
            if (turn, key) in taken:
                problems.append(f"{label}: {kind} at {pos} facing {facing} shares tile edge {key} with "
                                f"{taken[(turn, key)]}; one connection per tile edge")
                continue
            if kind == "fluid":
                drawn = faces.setdefault((box, facing), (key, label))
                if drawn[0] != key:
                    if (label, box) not in told:
                        told.add((label, box))
                        problems.append(
                            f"{label}: fluid box {box} faces {facing} at {key}, and {drawn[1]} faces "
                            f"{facing} at {drawn[0]}; the box's one Sprite4Way pipe_picture draws one "
                            "image per direction, so two of its connections cannot face one direction "
                            "from different places")
                    continue
            taken[(turn, key)] = label
            place = places.setdefault(key, {"kind": kind, "edge": facing, "position": pos, "uses": []})
            if place["kind"] != kind:
                problems.append(f"{label}: place {key} holds {place['kind']} in another facing and {kind} in "
                                "this one; one fitting cannot serve both")
                continue
            if kind == "fluid":
                place["uses"].append((box, turn))
    records = []
    for key, p in places.items():
        fluid = p["kind"] == "fluid"
        host = hosts.get(key) if fluid else None
        kit = kit_vessels.get(key, ()) if fluid else ()
        buried = fluid and key in ground
        if fluid and not host and key not in kit_vessels and not buried:
            problems.append(f"fluid place {key}: no host vessel, kit vessel or ground ending; a vessel or the "
                            "ground ends every connection")
        if fluid and host and key in kit_vessels:
            problems.append(f"fluid place {key}: host {host!r} and kit vessel {list(kit)}; a place's vessel is "
                            "a host the body draws or a kit vessel its kit draws, not both")
        socket = sockets.get(key, ()) if fluid else ()
        if buried and (host or key in kit_vessels or key in sockets):
            problems.append(f"fluid place {key}: a ground ending with a host, kit vessel or socket; a ground "
                            "place's fitting goes into the ground and meets no vessel")
        if host and host in socket:
            problems.append(f"fluid place {key}: host {host!r} is in its socket; the host is a vessel the "
                            "body draws, the socket the solids hidden from it")
        if socket and kit and not host:
            problems.append(f"fluid place {key}: a socket at a kit-vessel place; a socket runs from a host the "
                            "body draws, and the kit vessel ends the connection itself")
        records.append(Connection(p["kind"], p["edge"], p["position"], key, host,
                                  float(heights.get(key, ports.PORT_Z if fluid else hp.RADIUS)),
                                  tuple(sorted(p["uses"])), socket, kit, buried, key in masonry))
    owner = {}
    for key, names in sorted(sockets.items()):
        if not names and key not in named:
            problems.append(f"socket {key} names no object")
        for name in names:
            if owner.setdefault(name, key) != key:
                problems.append(f"socket object {name!r} is in {owner[name]} and {key}; one place owns it")
    vessel_owner = {}
    for key, names in sorted(kit_vessels.items()):
        if not names and key not in loose:
            problems.append(f"kit vessel {key} names no object")
        for name in names:
            if vessel_owner.setdefault(name, key) != key:
                problems.append(f"kit vessel object {name!r} is in {vessel_owner[name]} and {key}; one place "
                                "owns it")
    fluid_keys = {r.key for r in records if r.kind == "fluid"}
    for key in sorted(set(sockets) & (set(places) - fluid_keys)):
        problems.append(f"socket {key}: {key} is a heat place, which the body draws; a socket meets a fluid fitting")
    for key in sorted(set(kit_vessels) - fluid_keys):
        problems.append(f"kit vessel {key}: {key} is not a declared fluid place; a kit vessel ends a fluid "
                        "fitting")
    for key in sorted(masonry - fluid_keys):
        problems.append(f"masonry {key}: not a declared fluid place")
    for key in sorted(ground - fluid_keys):
        problems.append(f"ground {key}: {key} is not a declared fluid place; a ground ending ends a fluid fitting")
    unknown = sorted(set(hosts) - fluid_keys)
    unknown += sorted(set(heights) - set(places))
    unknown += sorted(set(sockets) - set(places))
    if unknown:
        problems.append(f"hosts, heights or sockets name no declared place: {', '.join(unknown)}")
    if problems:
        raise DeclarationError(problems)
    return tuple(sorted(records, key=lambda r: (KINDS.index(r.kind), EDGES.index(r.edge), r.key)))


REVIEW_KEYS = ("connections", "rotatable", "hosts", "heights", "sockets", "kit_vessels", "ground", "masonry",
               "covers", "cover_exceptions")


def from_review(spec, value) -> tuple:
    """The places a `review.json` `connections` value declares: `[]` for a build with no fluid or
    heat connection, or an object holding `connections`, the prototype's connections as `declare`
    takes them, `rotatable`, `hosts` and optionally `heights`, `sockets`, `kit_vessels`, `ground` and `masonry`,
    with `covers` and `cover_exceptions` for the pipe cover check (`forge.covers`). Raises
    `DeclarationError` listing every problem, its shape's and `declare`'s."""
    if isinstance(value, list) and not value:
        return ()
    if not isinstance(value, dict):
        raise DeclarationError(['connections is [] for a build with no fluid or heat connection, or '
                                'an object with "connections", "rotatable" and "hosts"'])
    problems = []
    unknown = sorted(set(value) - set(REVIEW_KEYS))
    if unknown:
        problems.append(f"connections has unknown keys {unknown}; it takes {', '.join(REVIEW_KEYS)}")
    listed = value.get("connections")
    if not isinstance(listed, list) or not listed or not all(isinstance(c, dict) for c in listed):
        problems.append("connections.connections lists each connection as the prototype gives it on "
                        "the north-facing entity (kind, position, direction, and box for fluid); a "
                        "build with none declares \"connections\": []")
    if not isinstance(value.get("rotatable"), bool):
        problems.append("connections.rotatable is true or false")
    hosts = value.get("hosts")
    if not isinstance(hosts, dict) or not all(isinstance(v, str) and v.strip() for v in hosts.values()):
        problems.append("connections.hosts maps each fluid place key to its host vessel's object name, "
                        "{} for a build with heat connections only")
    heights = value.get("heights", {})
    if not isinstance(heights, dict) or not all(type(v) in (int, float) for v in heights.values()):
        problems.append("connections.heights maps a place key to its tube axis height")
    sockets = value.get("sockets", {})
    if not isinstance(sockets, dict) or not all(
            isinstance(v, list) and all(isinstance(n, str) and n.strip() for n in v) for v in sockets.values()):
        problems.append("connections.sockets maps a fluid place key to the list of its socket's object names")
    kit_vessels = value.get("kit_vessels", {})
    if not isinstance(kit_vessels, dict) or not all(
            isinstance(v, list) and all(isinstance(n, str) and n.strip() for n in v) for v in kit_vessels.values()):
        problems.append("connections.kit_vessels maps a fluid place key to the list of its kit vessel's "
                        "object names")
    ground = value.get("ground", [])
    if not isinstance(ground, list) or not all(isinstance(k, str) and k.strip() for k in ground):
        problems.append("connections.ground lists the fluid place keys whose fitting goes into the ground")
    covers = value.get("covers")
    if covers is not None and not (isinstance(covers, str) and (covers == "fitting" or covers.endswith(".py"))):
        problems.append('connections.covers is "fitting" for Forge\'s own at every host, or the bundle\'s .py whose '
                        "build_covers(spec, records) makes the shipped pipe covers")
    if problems:
        raise DeclarationError(problems)
    records = declare(spec, listed, rotatable=value["rotatable"], hosts=hosts, heights=heights, sockets=sockets,
                      kit_vessels=kit_vessels, ground=ground, masonry=value.get("masonry"))
    from .covers import exceptions
    problems = exceptions(value.get("cover_exceptions"), records)[1]
    if problems:
        raise DeclarationError(problems)
    return records


def body_view(views):
    """The view that draws the north-facing entity, where `declare`'s places stand on the body:
    the first view turned by no yaw. None when every view is turned."""
    return next((v for v in views if v.yaw_deg == 0 and source_yaw(v) == 0), None)


# --- Plan geometry ------------------------------------------------------------------------------

def ground_y(spec, south: float) -> float:
    """Plan y of the ground point the engine draws `south` tiles south of the entity's position
    (contract v2 registration: the position is not the ground origin)."""
    p = spec.projection
    registration = spec.tiles[1] / 2.0 * (1.0 - p.ground_squash)
    return (registration - south) / p.ground_squash


def side_y(spec, south: float, z: float, up_px: float) -> float:
    """K4: plan y of the point at height `z` that draws `up_px` sprite pixels, at 64 per tile,
    above the ground point `south` tiles south of the entity's position. Every point on the line
    of plan depth against height through it draws at the same place, so a fitting may rise along
    that line to clear what stands at the edge. From the camera tilt: a unit of height draws
    `height_squash` tiles up the screen and a unit of plan depth `ground_squash`."""
    p = spec.projection
    return ground_y(spec, south) + (up_px / PX - z * p.height_squash) / p.ground_squash


def anchor(spec, record: Connection) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """The connection's point on its edge, plan coordinates, and its outward direction: a fluid
    fitting's flange face centre, a heat socket's tube pair centre at the edge. A side point draws
    `UP_PX[kind]` px above its row's centre; a north or south point draws on the edge's seam, so
    a south fluid face at `PORT_Z` lies `PORT_Z` past the edge at the forge's 45 degrees."""
    w, d = spec.tiles
    x, y = record.position
    z = record.z
    if record.edge in ("east", "west"):
        sx = 1 if record.edge == "east" else -1
        point = (sx * w / 2.0, side_y(spec, y, z, UP_PX[record.kind]), z)
    else:
        seam = d / 2.0 if record.edge == "south" else -d / 2.0
        point = (x, side_y(spec, seam, z, 0.0), z)
    return point, OUTWARD[record.edge]


def screen(spec, point) -> tuple[float, float]:
    """Where a plan point draws, in tiles east and south of the entity's position: a unit of plan
    depth draws `ground_squash` tiles up the screen and a unit of height `height_squash`."""
    p = spec.projection
    x, y, z = point
    registration = spec.tiles[1] / 2.0 * (1.0 - p.ground_squash)
    return x, registration - y * p.ground_squash - z * p.height_squash


def target_ground(spec, record: Connection) -> tuple[float, float, float]:
    """The ground point the engine draws the target tile's centre at."""
    tx, ty = record.target
    return (tx, ground_y(spec, ty), 0.0)


def conn_clear(spec, records, p, margin: float = 0.04, depth: float = 0.8) -> bool:
    """Whether a detail at plan point `p` keeps clear of every fluid fitting's tube and flange and
    every heat socket's gland, within `depth` inside the edge."""
    px, py, pz = p
    for r in records:
        (ax, ay, az), (dx, dy, _) = anchor(spec, r)
        vx, vy, vz = px - ax, py - ay, pz - az
        along = vx * dx + vy * dy
        if along <= -depth:
            continue
        across = abs(-vx * dy + vy * dx)
        if r.kind == "fluid":
            if math.hypot(across, vz) < ports.FLANGE_R + margin:
                return False
        elif across < hp.GLAND_W / 2 + margin and pz < hp.gland_top(r.z) + margin:
            return False
    return True


# --- Kit Lua ------------------------------------------------------------------------------------

def pictures(records) -> dict:
    """Per fluid box, its `pipe_picture` key per facing: the place its connection stands on when
    it faces that way (probe F3: the key is the connection's facing after rotation)."""
    out = {}
    for r in records:
        for box, _ in r.uses:
            out.setdefault(box, {})[r.edge] = r.key
    return {b: dict(sorted(v.items(), key=lambda kv: EDGES.index(kv[0]))) for b, v in sorted(out.items())}


def _sprite(record: dict, scale: float, shadow: bool = False, indent: str = "") -> str:
    fields = [f'filename = "{record["filename"]}"', 'priority = "extra-high"',
              f'width = {record["width"]}', f'height = {record["height"]}',
              f'shift = {{ {record["shift"][0]}, {record["shift"][1]} }}', f"scale = {scale}"]
    if shadow:
        fields.append("draw_as_shadow = true")
    return indent + "{ " + ", ".join(fields) + " }"


def kit_lua(kit: dict, records, var: str, mirrored_records=None) -> str:
    """The local table a prototype carries: each fluid key's picture as a base and a
    `draw_as_shadow` layer, the pictures per fluid box and facing (`util.empty_sprite()` where a
    place draws nothing, as a north place under the body art does), the heated heat picture, and
    `<var>.apply(entity)`, which sets them with the covers policy. A kit with a flipped set
    (`kit["mirrored"]`, its places `mirrored_records`) also carries `mirrored_ports` and each box's
    `mirrored_pipe_picture`, which the engine draws on a flipped entity (FluidBox, 2.0)."""
    scale = kit["scale"]
    flipped = kit.get("mirrored")
    if flipped and mirrored_records is None:
        raise ValueError("the kit has a flipped set and no mirrored records to key it")
    lines = [f"-- Generated by forge.connections.render_kit from the source {kit['source_sha256'][:16]};",
             "-- do not edit. Covers policy: forge/connections.py.",
             f"local {var} = {{"]
    for table, found in (("ports", kit["ports"]), ("mirrored_ports", flipped["ports"] if flipped else None)):
        if found is None:
            continue
        lines.append(f"  {table} = {{")
        for key, r in found.items():
            if r is None:
                continue
            lines += [f"    {key} = {{ layers = {{",
                      _sprite(r["base"], scale, indent="      ") + ",",
                      _sprite(r["shadow"], scale, shadow=True, indent="      ") + ",",
                      "    } },"]
        lines.append("  },")
    if kit.get("heat_glow"):
        lines.append("  heat_glow = " + _sprite(kit["heat_glow"], scale) + ",")
    covers = kit.get("heat_covers") or {}
    if covers:
        lines.append("  heat_covers = {")
        for edge in EDGES:
            c = covers.get(edge)
            if c and not c.get("hidden"):
                lines += [f"    {edge} = {{ layers = {{",
                          _sprite(c["base"], scale, indent="      ") + ",",
                          _sprite(c["shadow"], scale, shadow=True, indent="      ") + ",",
                          "    } },"]
        lines.append("  },")
        heated = {e: c["heated"] for e, c in covers.items() if c.get("heated")}
        if heated:
            lines.append("  heat_covers_heated = {")
            lines += [f"    {e} = " + _sprite(heated[e], scale) + "," for e in EDGES if e in heated]
            lines.append("  },")
    lines.append("}")
    lines.append("")
    lines.append("local EMPTY = util.empty_sprite()")
    lines.append(f"{var}.fluid_boxes = {{")

    def faces(box, table, found, recs):
        return ", ".join(f"{d} = {var}.{table}.{k}" if found.get(k) else f"{d} = EMPTY"
                         for d, k in pictures(recs).get(box, {}).items())

    for box in pictures(records):
        row = f"pipe_picture = {{ {faces(box, 'ports', kit['ports'], records)} }}"
        if flipped:
            row += (f", mirrored_pipe_picture = "
                    f"{{ {faces(box, 'mirrored_ports', flipped['ports'], mirrored_records)} }}")
        lines.append(f"  [{box}] = {{ {row} }},")
    lines.append("}")
    if kit.get("heat_glow"):
        tint = ", ".join(f"{v:g}" for v in hp.HEATED_TINT)
        lines += [f"local {var}_glow = table.deepcopy({var}.heat_glow)",
                  f"{var}_glow.tint = {{ {tint} }}",
                  f"local {var}_light = table.deepcopy({var}.heat_glow)",
                  f"{var}_light.draw_as_light = true",
                  f"local {var}_heated = {{ layers = {{ {var}_glow, {var}_light }} }}",
                  f"{var}.heat_picture = {{ north = {var}_heated, east = {var}_heated, "
                  f"south = {var}_heated, west = {var}_heated }}"]
    if covers:
        tint = ", ".join(f"{v:g}" for v in hp.HEATED_TINT)
        lines.append(f"{var}.pipe_covers = {{ " + ", ".join(
            f"{e} = {var}.heat_covers.{e}" if covers.get(e) and not covers[e].get("hidden") else f"{e} = EMPTY"
            for e in EDGES) + " }")
        hot = [e for e in EDGES if covers.get(e) and covers[e].get("heated")]
        for e in hot:
            lines += [f"local {var}_{e}_glow = table.deepcopy({var}.heat_covers_heated.{e})",
                      f"{var}_{e}_glow.tint = {{ {tint} }}",
                      f"local {var}_{e}_light = table.deepcopy({var}.heat_covers_heated.{e})",
                      f"{var}_{e}_light.draw_as_light = true"]
        lines.append(f"{var}.heat_pipe_covers = {{ " + ", ".join(
            f"{e} = {{ layers = {{ {var}_{e}_glow, {var}_{e}_light }} }}" if e in hot else f"{e} = EMPTY"
            for e in EDGES) + " }")
    lines += [f"function {var}.apply(entity)",
              f"  for i, box in pairs({var}.fluid_boxes) do",
              "    local b = entity.fluid_boxes[i]",
              "    b.pipe_picture = box.pipe_picture",
              "    b.mirrored_pipe_picture = box.mirrored_pipe_picture",
              "    b.pipe_covers = nil",
              "    b.draw_only_when_connected = true",
              f"    b.secondary_draw_orders = {{ {', '.join(f'{d} = {v}' for d, v in ports.SECONDARY_DRAW_ORDERS.items())} }}",
              "  end"]
    if kit.get("heat_glow"):
        lines += ["  local heat = entity.energy_source and entity.energy_source.type == \"heat\" and entity.energy_source",
                  "    or entity.heat_buffer",
                  f"  heat.heat_picture = {var}.heat_picture"]
        if covers:
            lines += [f"  heat.pipe_covers = {var}.pipe_covers",
                      f"  heat.heat_pipe_covers = {var}.heat_pipe_covers"]
        else:
            lines += ["  heat.pipe_covers = nil",
                      "  heat.heat_pipe_covers = nil"]
    lines += ["end", ""]
    return "\n".join(lines)


def _port_problems(found: dict, records, label: str) -> list[str]:
    problems = []
    for r in records:
        if r.kind != "fluid":
            continue
        got = found.get(r.key)
        if got is None:
            if r.masonry and r.key not in found:
                problems.append(f"{label}fluid place {r.key}: no masonry fitting was rendered")
            elif r.edge != "north":
                problems.append(f"{label}fluid place {r.key} ({r.edge}) drew nothing: its fitting is missing "
                                "or wholly held out")
            continue
        if (r.masonry or "masonry_pixels" in got) and got.get("masonry_pixels", 0) < 1:
            problems.append(f"{label}fluid place {r.key}: no visible masonry in the connected picture")
        for layer in ("base", "shadow"):
            if not got.get(layer) or got[layer]["width"] <= 0 or got[layer]["height"] <= 0:
                problems.append(f"{label}fluid place {r.key} has no {layer} layer")
        seen = got.get("reach")
        if seen is None:
            continue
        if not seen["covered"]:
            problems.append(f"{label}fluid place {r.key}: its picture stops short of the flange; nothing "
                            f"draws at {seen['face_px']}, where the vanilla pipe ends")
        if got.get("cover_meets_body"):
            continue
        if seen["gap_px"] > REACH_GAP:
            problems.append(f"{label}fluid place {r.key}: {seen['gap_px']} px of ground between the flange "
                            f"and the body (at most {REACH_GAP})")
        if not seen["body"]:
            problems.append(f"{label}fluid place {r.key}: no body within two tiles behind its flange")
    return problems


def kit_problems(kit: dict, records, mirrored_records=None) -> list[str]:
    """What a rendered kit lacks for its declaration: a picture with base and shadow at every
    fluid place but a north one (which may draw nothing under the body art), a shadow layer that
    draws, a picture that reaches from the vanilla flange to the body (`reach`, `REACH_GAP`, or the
    cover check where a cover bends, `_bent_covers`), and the heat glow when the declaration has
    heat. A kit with a flipped set is checked the same way against `mirrored_records`."""
    problems = _port_problems(kit["ports"], records, "")
    flipped = kit.get("mirrored")
    if flipped is not None:
        if mirrored_records is None:
            problems.append("the kit has a flipped set and no mirrored records to check it against")
        else:
            problems += _port_problems(flipped["ports"], mirrored_records, "flipped: ")
    if any(r.kind == "heat" for r in records) and not kit.get("heat_glow"):
        problems.append("the declaration has heat connections and the kit no heat glow")
    covers = kit.get("heat_covers") or {}
    if covers:
        for edge in sorted({r.edge for r in records if r.kind == "heat"}, key=EDGES.index):
            c = covers.get(edge)
            if not c:
                problems.append(f"the kit has heat covers and none faces {edge}, where a heat connection "
                                "stands: an unused one there would show no cover")
                continue
            for layer in () if c.get("hidden") else ("base", "shadow"):
                if not c.get(layer) or c[layer]["width"] <= 0 or c[layer]["height"] <= 0:
                    problems.append(f"heat cover {edge} ({c.get('key')}) has no {layer} layer")
    return problems


# --- Blender: build -----------------------------------------------------------------------------

def _collection(name: str, scene=None):
    """`scene`'s collection `name` (the context's scene by default), made and linked when it has
    none, so a flipped twin scene keeps its own fittings. Blender names the twin's `name.001`;
    the `connection_collection` prop finds it."""
    import bpy
    scene = scene or bpy.context.scene
    for col in scene.collection.children_recursive:
        if col.get("connection_collection", col.name) == name:
            return col
    col = bpy.data.collections.new(name)
    col["connection_collection"] = name
    scene.collection.children.link(col)
    return col


def _frame(origin, axis):
    """A matrix at `origin` whose Z is `axis`, its X level."""
    from mathutils import Matrix, Vector
    z = Vector(axis).normalized()
    up = Vector((0.0, 0.0, 1.0))
    if abs(z.dot(up)) > 0.98:
        up = Vector((0.0, 1.0, 0.0))
    x = up.cross(z).normalized()
    m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = Vector(origin)
    return m


def _lathe(name, profile, matrix, material, col, segments=48):
    import bmesh
    from .bl import bm as fbm
    b = bmesh.new()
    fbm.revolve_into(b, profile, segments=segments, matrix=matrix)
    b.normal_update()
    bmesh.ops.recalc_face_normals(b, faces=b.faces)
    ob = fbm.emit(b, name, col.name)
    ob.data.materials.append(material)
    fbm.shade_auto(ob, 40.0)
    return ob


def adopt(ob, host):
    """Put `ob` in its host's object space and give it every `forge_` finish prop the host
    carries, so the host's oxide, patina and wear continue across the joint. Moving the mesh into
    a mirrored host's space (a flipped twin's, its determinant negative) turns its faces inward,
    so they are flipped back: Cycles shades the two alike, but face orientation and anything that
    reads a face's side do not (`_faces_inward` measures it)."""
    m = host.matrix_world.copy()
    ob.data.transform(m.inverted())
    if m.determinant() < 0:
        ob.data.flip_normals()
    ob.matrix_world = m
    for k in host.keys():
        if k.startswith("forge_"):
            ob[k] = host[k]
    return ob


_KIT_VESSEL_UNBUILT = ("{key}: the place is served by kit vessel {vessel}, which has no host for a fitting to "
                       "adopt; the consumer's own kit builds and draws it (model-connections.md, Declaring)")
_GROUND_UNBUILT = ("{key}: the place's fitting goes into the ground, with no host for a fitting to adopt; the "
                   "consumer's own kit builds and draws it (model-connections.md, Declaring)")


def _unbuilt(record: Connection) -> str | None:
    """Why Forge cannot build or register the fitting at `record`: a kit-vessel or ground place."""
    if record.kit_vessel:
        return _KIT_VESSEL_UNBUILT.format(key=record.key, vessel=list(record.kit_vessel))
    if record.ground:
        return _GROUND_UNBUILT.format(key=record.key)
    return None


def fitting(spec, record: Connection, depth: float, material=None, nut_material=None, scene=None):
    """The game's fitting at fluid place `record`, hidden from the body render: a tube of the
    vanilla pipe's bore from `depth` inside the flange face, within its vessel, to the vanilla
    end flange (`FLANGE_R`, `FLANGE_T` thick, edges eased, a fillet round the tube on its back)
    with `NUTS` nuts on its back. Each part takes its host's metal unless `material` is given,
    and is adopted into the host's object space and finish (`adopt`). Returns the parts. Raises
    `ValueError` for a place served by a kit vessel or ending in the ground, which has no host to
    adopt."""
    if record.kind != "fluid":
        raise ValueError(f"{record.key} is a {record.kind} connection, not a fluid one")
    if _unbuilt(record):
        raise ValueError(_unbuilt(record))
    import bpy
    from mathutils import Vector
    from .bl import bm as fbm
    host = bpy.data.objects[record.host]
    material = material or (host.material_slots[0].material if host.material_slots else None)
    if material is None:
        raise ValueError(f"{record.key}: host {host.name} has no material for the fitting to adopt")
    nut_material = nut_material or material
    if depth <= ports.FLANGE_T + 0.05:
        raise ValueError(f"{record.key}: depth {depth} leaves no tube behind the flange")
    point, outward = anchor(spec, record)
    face, inward = Vector(point), -Vector(outward)
    col = _collection(COLLECTION, scene)
    r, R, T = ports.TUBE_R, ports.FLANGE_R, ports.FLANGE_T
    inner = face + inward * depth
    tube = _lathe(f"Fitting {record.key} tube", [(0.0, 0.0), (r, 0.0), (r, depth - T), (0.0, depth - T)],
                  _frame(inner, -inward), material, col)
    ri = r - 0.006
    flange = _lathe(f"Fitting {record.key} flange",
                    [(ri, 0.0), (R - 0.007, 0.0), (R, 0.007), (R, T - 0.006), (R - 0.006, T), (r + 0.014, T),
                     (r + 0.004, T + 0.016), (ri, T + 0.016), (ri, 0.0)],
                    _frame(face, inward), material, col)
    import bmesh
    b = bmesh.new()
    f = _frame(face, inward)
    rb = (r + R) / 2 + 0.004
    for i in range(ports.NUTS):
        a = math.tau * (i + 0.5) / ports.NUTS
        at = f @ Vector((rb * math.cos(a), rb * math.sin(a), T))
        fbm.revolve_into(b, [(0, -0.004), (ports.NUT_R, -0.004), (ports.NUT_R, ports.NUT_H * 0.8),
                             (ports.NUT_R * 0.82, ports.NUT_H), (0, ports.NUT_H)],
                         segments=6, matrix=_frame(at, inward))
    b.normal_update()
    bmesh.ops.recalc_face_normals(b, faces=b.faces)
    nuts = fbm.emit(b, f"Fitting {record.key} nuts", col.name)
    nuts.data.materials.append(nut_material)
    parts = []
    for part, ob in (("tube", tube), ("flange", flange), ("nuts", nuts)):
        adopt(ob, host)
        ob[KEY], ob[KIND], ob[PART] = record.key, "fluid", part
        ob["connection_host"] = host.name
        ob.hide_render = True
        parts.append(ob)
    return parts


def build(spec, records, *, depth: float = 0.6, materials=None, scene=None) -> dict:
    """Every place's hardware: `fitting` for fluid, `forge.bl.heat_pipe.socket` for heat, with the
    heat tubes in `materials['heat']` (one `heat_pipe.material` per building) and the glands in
    `materials['gland']`. `depth` is how far a fluid tube runs inside its flange face. Returns
    {key: [objects]}."""
    import bpy
    from .bl import heat_pipe as bhp
    scene = scene or bpy.context.scene
    materials = dict(materials or {})
    trees = bhp.body_trees(scene) if any(r.kind == "heat" for r in records) else []
    made = {}
    for r in records:
        if r.kind == "fluid":
            made[r.key] = fitting(spec, r, depth, materials.get("fluid"), materials.get("nuts"), scene)
        else:
            made[r.key] = bhp.socket(spec, scene, r, materials["heat"], materials.get("gland", materials["heat"]),
                                     trees)
    return made


# --- Blender: render kit --------------------------------------------------------------------------

def _read(path: Path):
    import bpy
    import numpy as np
    im = bpy.data.images.load(str(path), check_existing=False)
    px = np.array(im.pixels[:], np.float32).reshape(im.size[1], im.size[0], 4)[::-1]
    bpy.data.images.remove(im)
    return px


def _write(px, path: Path) -> None:
    import bpy
    import numpy as np
    im = bpy.data.images.new(path.stem, px.shape[1], px.shape[0], alpha=True)
    im.pixels.foreach_set(np.ascontiguousarray(px[::-1]).ravel())
    im.filepath_raw, im.file_format = str(path), "PNG"
    im.save()
    bpy.data.images.remove(im)


def crop_box(alpha, threshold: float = 0.5 / 255):
    """The pixel box (y0, y1, x0, x1) round what draws, one pixel of air each side, or None."""
    import numpy as np
    ys, xs = np.nonzero(alpha > threshold)
    if not len(ys):
        return None
    h, w = alpha.shape
    return max(ys.min() - 1, 0), min(ys.max() + 2, h), max(xs.min() - 1, 0), min(xs.max() + 2, w)


def sprite_record(box, geometry, ppt: int, origin, filename: str, pad: int = 0) -> dict:
    """A cropped sprite's size and Factorio shift from `origin`, the tile the engine draws it on,
    in tiles from the entity: the crop centre's place in the frame the camera rendered."""
    y0, y1, x0, x1 = box
    cx = geometry.shift_tiles[0] + ((x0 + x1) / 2 - pad - geometry.res_x / 2) / ppt
    cy = geometry.shift_tiles[1] + ((y0 + y1) / 2 - pad - geometry.res_y / 2) / ppt
    return {"filename": filename, "width": int(x1 - x0), "height": int(y1 - y0),
            "shift": [round(cx - origin[0], 4), round(cy - origin[1], 4)]}


def clip_to_body(glow, body_alpha):
    """The glow with its alpha limited to the body's: glow drawn past the body tints the ground
    (probe 10.1 H1: the halo reached 1 to 3 px past the south edge). Returns the clipped glow and
    the pixels that had alpha outside the body."""
    import numpy as np
    out = glow.copy()
    outside = int(((glow[..., 3] > 0.5 / 255) & (body_alpha <= 0.5 / 255)).sum())
    out[..., 3] = np.minimum(glow[..., 3], body_alpha)
    return out, outside


def _blur(a, sigma):
    import numpy as np
    r = int(3 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    a = np.pad(a, r)
    a = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 0, a)
    a = np.apply_along_axis(lambda v: np.convolve(v, k, "same"), 1, a)
    return a[r:-r, r:-r]


HALO_RGB, HALO_SIGMA, HALO_GAIN, HALO_MAX = (238, 190, 155), 3.0, 0.35, 40 / 255


def with_halo(px):
    """The heat pipes over a faint pale halo, as in vanilla's heated heat pipe sprites."""
    import numpy as np
    a = px[..., 3]
    h = np.clip(_blur(a, HALO_SIGMA) * HALO_GAIN, 0, HALO_MAX) * (1 - a)
    out = np.zeros_like(px)
    out[..., 3] = a + h
    rgb = np.array(HALO_RGB, np.float32) / 255
    out[..., :3] = (px[..., :3] * a[..., None] + rgb * h[..., None]) / np.maximum(out[..., 3:], 1e-6)
    return out


REACH_GAP = 2
"""Pixels of ground a fluid picture may leave on a line from the vanilla flange to the body, at the
render's pixels per tile, before the junction reads as a gap in game (the clockwork kiln's and
the solid-fuel firebox's south rings, 2026-10-22)."""


def reach(spec, point, edge: str, port_alpha, body_alpha, g, threshold: float = 0.5) -> dict:
    """How a fluid place's picture meets the vanilla pipe and the body in one base-camera frame `g`:
    `port_alpha` is the place's render with every other solid held out, `body_alpha` the body's
    with the fittings hidden, `point` the plan point the vanilla pipe's end flange draws at
    (`anchor`). Three lines run from that point's pixel toward the body, along the tube's axis
    and along its sides at 0.8 of its radius. Returns the point's pixel, whether the picture or
    the body draws there (`covered`), the longest run of pixels on a line where neither draws
    before the body does (`gap_px`), and whether every line meets the body within two tiles
    (`body`)."""
    ppt = spec.projection.ppt
    h, w = port_alpha.shape
    solid = body_alpha > threshold
    drawn = solid | (port_alpha > threshold)

    def pixel(p):
        sx, sy = screen(spec, p)
        return w / 2 + (sx - g.shift_tiles[0]) * ppt, h / 2 + (sy - g.shift_tiles[1]) * ppt

    dx, dy = VECTOR[edge]
    side = (1.0, 0.0, 0.0) if edge in ("north", "south") else (0.0, 0.0, 1.0)
    r = 0.8 * ports.TUBE_R
    face = pixel(point)
    covered, gap, body = False, 0, True
    gaps = set()
    for k in (0.0, -1.0, 1.0):
        x0, y0 = pixel(tuple(a + k * r * b for a, b in zip(point, side)))
        run, met = 0, False
        for i in range(2 * ppt):
            col, row = math.floor(x0 - dx * i), math.floor(y0 - dy * i)
            if not (0 <= row < h and 0 <= col < w):
                break
            if k == 0.0 and i < 2 and drawn[row, col]:
                covered = True
            if solid[row, col]:
                met = True
                break
            run = 0 if drawn[row, col] else run + 1
            if run:
                gaps.add(k)
                gap = max(gap, run)
        body = body and met
    return {"face_px": [round(face[0], 1), round(face[1], 1)], "covered": bool(covered), "gap_px": int(gap),
            "body": bool(body), "side_only": body and len(gaps) == 1 and 0 not in gaps}


def _render(spec, pass_name, tmp):
    """One still of the context scene through `pass_name`'s camera: its pixels, top row first, and
    the frame geometry."""
    import bpy
    from .bl import render as R, rig
    from .contract import geometry
    sc = bpy.context.scene
    g = geometry(spec, pass_name)
    rig.camera(spec, pass_name=pass_name)
    sc.render.resolution_x, sc.render.resolution_y = g.res_x, g.res_y
    sc.render.resolution_percentage = 100
    sc.frame_set(spec.source_frame(0, "base"))
    sc.render.filepath = str(tmp)
    with R._pass(pass_name, spec):
        bpy.ops.render.render(write_still=True)
    return _read(tmp), g


def _requires_masonry(record, scene):
    host = scene.objects.get(record.host) if record.host else None
    attributes = getattr(getattr(host, "data", None), "attributes", ())
    return record.masonry or "brick_uv" in attributes


def _masonry_problems(spec, record, fittings, scene):
    """Test the actual connected meshes, including north fittings hidden by the body.

    A generated brick wall carries its course coordinates on the host mesh. This
    also catches old declarations that predate the explicit masonry list.
    """
    from mathutils import Vector

    if not _requires_masonry(record, scene):
        return []
    parts = [o for o in fittings if o.get(KEY) == record.key and o.get(KIND) == "fluid"]
    point, outward = anchor(spec, record)
    face, axis = Vector(point), Vector(outward)
    up = Vector((0, 0, 1))
    right = up.cross(axis)
    front = .05 if record.edge in ("north", "south") else 0.
    issues = []
    for role in ("rowlock", "vault"):
        meshes = [o for o in parts if o.get(PART) == role and o.type == "MESH"]
        if not meshes:
            issues.append(f"missing masonry {role} in the connected fitting")
            continue
        if any(not o.hide_render for o in meshes):
            issues.append(f"masonry {role} draws on the free body")
        if any(not any(s.material for s in o.material_slots) for o in meshes):
            issues.append(f"masonry {role} has no material")
        # Sample the crown and both haunches. Check the ring's front plane
        # and the barrel's outside radius just behind the 0.12-deep ring.
        tree = _tree(meshes)
        for degrees in (27, 90, 153):
            a = math.radians(degrees)
            radial = math.cos(a) * right + math.sin(a) * up
            if role == "rowlock":
                origin = face + .45 * radial + (.10 - front) * axis
                hit = tree.ray_cast(origin, -axis, .14)[0] if tree else None
                error = abs((hit - face).dot(axis) + front) if hit is not None else math.inf
            else:
                origin = face - (front + .13) * axis
                hit = tree.ray_cast(origin + .60 * radial, -radial, .20)[0] if tree else None
                error = abs((hit - origin).dot(radial) - .465) if hit is not None else math.inf
            if error > .04:
                issues.append(f"masonry {role} misses the pipe arch at {degrees} degrees")
                break
    return issues


@contextmanager
def _holdouts(objects, material):
    """Mask the body or metal core while preserving its occlusion of the fitting."""
    flags = [(o, o.is_holdout) for o in objects]
    slots = [(s, s.link, s.material) for o in objects for s in o.material_slots]
    try:
        for o, _ in flags:
            o.is_holdout = True
        for slot, _, _ in slots:
            slot.link, slot.material = "OBJECT", material
        yield
    finally:
        for slot, link, old in reversed(slots):
            slot.material, slot.link = old, link
        for o, flag in flags:
            o.is_holdout = flag


def _bent_covers(spec, records, found):
    """Check whether the picture shows ground beside a bend or a narrower neck.
    A bent brick cover is left to reach because we cannot follow it."""
    doubtful = [r for r in records if r.kind == "fluid" and (found.get(r.key) or {}).get("reach")
                and (found[r.key]["reach"]["gap_px"] > REACH_GAP or not found[r.key]["reach"]["body"])]
    if not doubtful:
        return
    from . import covers
    judged = covers.check(spec, doubtful)
    for r in doubtful:
        found[r.key].pop("cover_meets_body", None)
        row = judged["places"].get(r.key, {})
        if covers.explains_gap(r, row, side_only=found[r.key]["reach"].get("side_only", False)):
            found[r.key]["cover_meets_body"] = True


def _port_set(spec, records, out: Path, graphics: str, hold, tmp, samples: int):
    """Each fluid key's base and shadow on the context scene, as `render_kit` describes, written to
    `out` with sprite paths under `graphics`, each with its `reach`. Returns the ports and the
    body's own render, the fittings hidden. Leaves every object as it found it."""
    import bpy
    from .bl import rig
    out.mkdir(parents=True, exist_ok=True)
    sc = bpy.context.scene
    ppt = spec.projection.ppt
    rig.apply(spec, samples=samples)
    subjects = rig.subject_objects()
    fittings = [o for o in subjects if o.get(KIND) == "fluid"]
    issues = [f"{r.key}: {p}" for r in records if r.kind == "fluid"
              for p in _masonry_problems(spec, r, fittings, sc)]
    if issues:
        raise ValueError("\n".join(issues))
    solids = [o for o in subjects if o not in fittings]
    shown = {o.name: (o.hide_render, o.is_holdout) for o in sc.objects}
    found = {}
    try:
        for o in fittings:
            o.hide_render = True
        body, _ = _render(spec, "base", tmp)
        for key in sorted({o[KEY] for o in fittings}):
            record = next((r for r in records if r.key == key), None)
            if record is None:
                raise ValueError(f"fittings tagged {key} have no declared place")
            for o in fittings:
                o.hide_render = o[KEY] != key
            visible = None
            with _holdouts(solids, hold):
                px, g = _render(spec, "base", tmp)
                if _requires_masonry(record, sc):
                    # A fitted vault can still be wholly behind the wall. Count only
                    # pixels it contributes with both the body and copper in place.
                    core = [o for o in fittings if o[KEY] == key and o.get(PART) not in ("vault", "rowlock")]
                    with _holdouts(core, hold):
                        mask, _ = _render(spec, "base", tmp)
                    visible = int(((mask[..., 3] > .5) & (px[..., 3] > .5)).sum())
            box = crop_box(px[..., 3])
            if box is None:
                found[key] = None
                continue
            _write(px[box[0]:box[1], box[2]:box[3]], out / f"port-{key}.png")
            layers = {"base": sprite_record(box, g, ppt, record.target, f"{graphics}/port-{key}.png"),
                      "reach": reach(spec, anchor(spec, record)[0], record.edge, px[..., 3], body[..., 3], g)}
            if visible is not None:
                layers["masonry_pixels"] = visible
            for o in solids:
                o.hide_render = True
            px, g = _render(spec, "shadow", tmp)
            for o in solids:
                o.hide_render = shown[o.name][0]
            box = crop_box(px[..., 3])
            if box is not None:
                _write(px[box[0]:box[1], box[2]:box[3]], out / f"port-{key}-shadow.png")
                layers["shadow"] = sprite_record(box, g, ppt, record.target, f"{graphics}/port-{key}-shadow.png")
            found[key] = layers
    finally:
        for o in sc.objects:
            if o.name in shown:
                o.hide_render, o.is_holdout = shown[o.name]
    _bent_covers(spec, records, found)
    return found, body


def cover_places(records, objects) -> dict:
    """The heat cover per facing: `{edge: key}` from the objects tagged `COVER` with the place key
    each was built at. Raises `ValueError` for a tag at no declared heat place, or two places that
    face one way: the engine draws one `pipe_covers` picture per facing, on every unused
    connection that faces it."""
    place = {r.key: r for r in records}
    edges, problems = {}, []
    for key in sorted({o[COVER] for o in objects if o.get(COVER)}):
        r = place.get(key)
        if r is None or r.kind != "heat":
            problems.append(f"cover parts tagged {key} stand at no declared heat place")
        elif r.edge in edges:
            problems.append(f"covers at {edges[r.edge]} and {key} both face {r.edge}; the engine draws one "
                            "picture per facing")
        else:
            edges[r.edge] = key
    if problems:
        raise ValueError("; ".join(problems))
    return dict(sorted(edges.items(), key=lambda kv: EDGES.index(kv[0])))


def _cover_set(spec, records, out: Path, graphics: str, hold, tmp, samples: int) -> dict:
    """Each heat cover's pictures on the context scene, as `render_kit` describes, written to `out`
    with sprite paths under `graphics`. Leaves every object and material as it found it."""
    import bpy
    from .bl import render as R, rig
    from .bl import heat_pipe as bhp
    from .contract import geometry
    from .lights import SMOKE_ONLY
    sc = bpy.context.scene
    ppt = spec.projection.ppt
    subjects = rig.subject_objects()
    covers = [o for o in subjects if o.get(COVER)]
    edges = cover_places(records, covers)
    if not edges:
        return {}
    place = {r.key: r for r in records}
    rig.apply(spec, samples=samples)
    solids = [o for o in subjects if o not in covers and not o.hide_render]
    shown = {o.name: (o.hide_render, o.is_holdout) for o in sc.objects}
    found = {}

    def hold_out(objs):
        saved = [(s, s.link, s.material) for o in objs for s in o.material_slots]
        for o in objs:
            o.is_holdout = True
            for slot in o.material_slots:
                slot.link, slot.material = "OBJECT", hold
        return saved

    def release(saved):
        for s, link, m in reversed(saved):
            s.material, s.link = m, link

    def crop(px, name, g, origin):
        box = crop_box(px[..., 3])
        if box is None:
            return None
        _write(px[box[0]:box[1], box[2]:box[3]], out / name)
        return sprite_record(box, g, ppt, origin, f"{graphics}/{name}")

    try:
        for edge, key in edges.items():
            target = place[key].target
            parts = [o for o in covers if o[COVER] == key]
            for o in covers:
                o.hide_render = o[COVER] != key
            saved = hold_out(solids)
            try:
                px, g = _render(spec, "base", tmp)
                if float(px[..., 3].max()) < COVER_HIDDEN_ALPHA:
                    found[edge] = {"key": key, "hidden": True}
                    continue
                row = {"key": key, "base": crop(px, f"cover-{edge}.png", g, target)}
                embers = [o for o in parts if o.get(HEAT_TAG)]
                if embers:
                    stone = [o for o in parts if o not in embers]
                    saved_stone = hold_out(stone)
                    mats = {s.material for o in embers for s in o.material_slots if s.material}
                    glows = [m.node_tree.nodes[bhp.GLOW] for m in mats if m.node_tree and bhp.GLOW in m.node_tree.nodes]
                    smoke = [o for o in sc.objects if o.get(SMOKE_ONLY, False) and not o.hide_render]
                    compositing = sc.render.use_compositing
                    try:
                        for n in glows:
                            n.outputs[0].default_value = 1.0
                        for o in smoke:
                            o.hide_render = True
                        sc.render.use_compositing = False
                        gh = geometry(spec, "base")
                        rig.camera(spec, pass_name="base")
                        sc.render.resolution_x, sc.render.resolution_y = gh.res_x, gh.res_y
                        sc.frame_set(spec.source_frame(0, "base"))
                        sc.render.filepath = str(tmp)
                        with R._emission_only(spec, sc, [bpy.data.objects.get(rig.SUN), *rig.fills()],
                                              bpy.data.objects.get(rig.GROUND)):
                            bpy.ops.render.render(write_still=True)
                        row["heated"] = crop(with_halo(_read(tmp)), f"cover-{edge}-heated.png", gh, target)
                    finally:
                        for n in glows:
                            n.outputs[0].default_value = 0.0
                        for o in smoke:
                            o.hide_render = False
                        sc.render.use_compositing = compositing
                        release(saved_stone)
                        for o in stone:
                            o.is_holdout = shown[o.name][1]
            finally:
                release(saved)
                for o in solids:
                    o.is_holdout = shown[o.name][1]
            for o in solids:
                o.hide_render = True
            px, g = _render(spec, "shadow", tmp)
            for o in solids:
                o.hide_render = shown[o.name][0]
            row["shadow"] = crop(px, f"cover-{edge}-shadow.png", g, target)
            found[edge] = row
    finally:
        for o in sc.objects:
            if o.name in shown:
                o.hide_render, o.is_holdout = shown[o.name]
    return found


def render_kit(spec, records, out, *, samples: int = 128, glow_material: str | None = None,
               mirrored=None) -> dict:
    """Render the kit on the open, disposable scene and write it to `out`: `port-<key>.png` and
    `port-<key>-shadow.png` per fluid place, `heat-glow.png` when the declaration has heat,
    `kit.json` and `kit.lua`. Never saves the scene.

    A fluid key's parts render alone through the body's base camera at its pixels per tile, lit
    as the base pass, every other solid an opaque holdout (a holdout keeps its shader's
    transparency, so glass would leave a faint disc in every crop), and record how the picture
    meets the vanilla flange and the body (`reach`, `_bent_covers`). Its shadow is the shadow pass with only
    those parts shown. The glow is the heat pipes' emission alone (objects tagged `HEAT_TAG`,
    `glow_material`'s `HeatGlow` at 1), every other solid a holdout, ungraded, over a pale halo,
    and clipped to the body's own silhouette. Each crop's shift is from the tile the engine draws
    it on: the target tile for a port, the entity centre for the glow.

    `mirrored`, `(spec, records, scene)` for the flipped entity, renders its fluid pictures the
    same way on `scene`, the file's flipped twin of the body with its own fittings, built from a
    declaration through `mirror`: into `<out>/flipped/`, under that spec's graphics folder, as
    `kit["mirrored"]`, which `kit_lua` sets as each box's `mirrored_pipe_picture`. The heat glow
    is the unflipped body's only.

    A heat cover (`cover_places`: the objects tagged `COVER`, one place per facing) renders alone
    through the base camera, every body solid an opaque holdout, as `cover-<edge>.png`; its shadow
    alone as `cover-<edge>-shadow.png`; and, when it has parts tagged `HEAT_TAG`, those parts'
    emission at `HeatGlow` 1 with the cover's stone held out too, over the pale halo, as
    `cover-<edge>-heated.png`. Each shift is from its place's target tile, where the engine
    centres the picture. A cover the body hides (`COVER_HIDDEN_ALPHA`) is `hidden`, its facing
    drawing nothing. `kit["heat_covers"]` holds them per facing, and `kit_lua` sets them as
    `pipe_covers` and, tinted with a light copy as the heat glow is, `heat_pipe_covers`."""
    import hashlib

    import bpy
    from .bl import render as R, rig
    from .contract import geometry
    from .lights import SMOKE_ONLY
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sc = bpy.context.scene
    ppt = spec.projection.ppt
    source = Path(bpy.data.filepath) if bpy.data.filepath else None
    kit = {"source_sha256": hashlib.sha256(source.read_bytes()).hexdigest().upper() if source else "0" * 64,
           "scale": spec.projection.scale, "ports": {}}
    twin = None
    if mirrored is not None:
        twin = bpy.data.scenes.get(mirrored[2])
        if twin is None or twin == sc:
            raise ValueError(f"the flipped scene {mirrored[2]!r} is not another scene of this file")
    hold = bpy.data.materials.new("FORGE_KitHoldout")
    hold.use_nodes = True
    hold.node_tree.nodes.clear()
    hold.node_tree.links.new(hold.node_tree.nodes.new("ShaderNodeHoldout").outputs[0],
                             hold.node_tree.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    tmp = out / "_render.png"
    kit["ports"], body = _port_set(spec, records, out, entity_graphics(spec, spec.entity_id), hold,
                                   tmp, samples)
    covers = _cover_set(spec, records, out, entity_graphics(spec, spec.entity_id), hold, tmp, samples)
    if covers:
        kit["heat_covers"] = covers
    subjects = rig.subject_objects()
    heat = [o for o in subjects if o.get(HEAT_TAG)]
    if heat:
        shown = {o.name: (o.hide_render, o.is_holdout) for o in sc.objects}
        fittings = [o for o in subjects if o.get(KIND) == "fluid"]
        for o in fittings:
            o.hide_render = True
        for o in subjects:
            if o not in heat and o not in fittings:
                o.is_holdout = True
        for o in sc.objects:
            if o.get(SMOKE_ONLY, False):
                o.hide_render = True
        material = bpy.data.materials[glow_material] if glow_material else heat[0].active_material
        material.node_tree.nodes["HeatGlow"].outputs[0].default_value = 1.0
        compositing = sc.render.use_compositing
        sc.render.use_compositing = False
        g = geometry(spec, "base")
        rig.camera(spec, pass_name="base")
        sc.render.resolution_x, sc.render.resolution_y = g.res_x, g.res_y
        sc.frame_set(spec.source_frame(0, "base"))
        sc.render.filepath = str(tmp)
        with R._emission_only(spec, sc, [bpy.data.objects.get(rig.SUN), *rig.fills()],
                              bpy.data.objects.get(rig.GROUND)):
            bpy.ops.render.render(write_still=True)
        glow = with_halo(_read(tmp))
        sc.render.use_compositing = compositing
        material.node_tree.nodes["HeatGlow"].outputs[0].default_value = 0.0
        for o in sc.objects:
            if o.name in shown:
                o.hide_render, o.is_holdout = shown[o.name]
        glow, outside = clip_to_body(glow, body[..., 3])
        kit["glow_clipped"] = outside
        box = crop_box(glow[..., 3])
        _write(glow[box[0]:box[1], box[2]:box[3]], out / "heat-glow.png")
        kit["heat_glow"] = sprite_record(box, g, ppt, (0.0, 0.0),
                                         f"{entity_graphics(spec, spec.entity_id)}/heat-glow.png")
    if twin is not None:
        spec_f, records_f, _ = mirrored
        window = bpy.context.window
        window.scene = twin
        try:
            found, _ = _port_set(spec_f, records_f, out / "flipped",
                                 entity_graphics(spec_f, spec_f.entity_id), hold, tmp, samples)
        finally:
            window.scene = sc
        kit["mirrored"] = {"entity_id": spec_f.entity_id, "scene": twin.name, "ports": found}
    if tmp.exists():
        tmp.unlink()
    bpy.data.materials.remove(hold)
    (out / "kit.json").write_text(json.dumps(kit, indent=2) + "\n", encoding="utf-8")
    var = spec.entity_id.replace("-", "_") + "_kit"
    (out / "kit.lua").write_text(kit_lua(kit, records, var, mirrored[1] if mirrored else None), encoding="utf-8")
    return kit


# --- Blender: registration ------------------------------------------------------------------------

def _world(ob):
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    e = ob.evaluated_get(dg)
    me = e.to_mesh()
    try:
        return [ob.matrix_world @ v.co for v in me.vertices]
    finally:
        e.to_mesh_clear()


def _tree(objects):
    import bpy
    from mathutils.bvhtree import BVHTree
    dg = bpy.context.evaluated_depsgraph_get()
    verts, faces = [], []
    for ob in objects:
        e = ob.evaluated_get(dg)
        me = e.to_mesh()
        base = len(verts)
        verts += [ob.matrix_world @ v.co for v in me.vertices]
        faces += [[base + i for i in p.vertices] for p in me.polygons]
        e.to_mesh_clear()
    return BVHTree.FromPolygons(verts, faces) if faces else None


def _faces_inward(ob) -> bool:
    """Whether `ob`'s faces point into its solid. A closed mesh with outward faces encloses a
    positive volume with its winding, and Blender turns a mirrored object's faces (`adopt`), so
    the faces it shows enclose the world-space volume times the sign of the determinant."""
    import bpy
    m = ob.matrix_world
    dg = bpy.context.evaluated_depsgraph_get()
    e = ob.evaluated_get(dg)
    me = e.to_mesh()
    try:
        vs = [m @ v.co for v in me.vertices]
        volume = 0.0
        for poly in me.polygons:
            ids = list(poly.vertices)
            a = vs[ids[0]]
            for i in range(1, len(ids) - 1):
                volume += a.dot(vs[ids[i]].cross(vs[ids[i + 1]]))
    finally:
        e.to_mesh_clear()
    return volume * (1.0 if m.determinant() >= 0 else -1.0) < 0


def _fluid_row(spec, r, parts, body, scene) -> dict:
    """One fluid fitting measured: its tube radius, flange radius and thickness, nut count, face
    error from the anchor, outward facing, host metal and finish, whether a part's faces point
    inward, and what of the body stands in its tube between the host and the edge, or past the
    edge on the target tile."""
    from mathutils import Vector
    import bpy
    problems = _masonry_problems(spec, r, parts, scene)
    row = {"parts": sorted({o.get(PART, "") for o in parts})}
    # The separately laid brick patches do not inherit a metal part's
    # object space, finish properties or closed-solid winding.
    if _requires_masonry(r, scene):
        parts = [o for o in parts if o.get(PART) not in ("vault", "rowlock")]
    by = {o.get(PART, ""): o for o in parts}
    if set(by) != {"tube", "flange", "nuts"}:
        row["problems"] = problems + [f"parts {sorted(by)}, want flange, nuts and tube"]
        return row
    point, outward = anchor(spec, r)
    face, out = Vector(point), Vector(outward)

    def radial(p):
        v = p - face
        return (v - out * v.dot(out)).length, v.dot(out)

    tube = [radial(p) for p in _world(by["tube"])]
    side = [rho for rho, _ in tube if rho > 0.01]
    row["tube_r"] = round(max(side), 4) if side else 0.0
    flange = [radial(p) for p in _world(by["flange"])]
    row["flange_r"] = round(max(rho for rho, _ in flange), 4)
    rim = [h for rho, h in flange if rho > ports.FLANGE_R - 0.0085]
    row["flange_t"] = round(max(rim) - min(rim), 4)
    row["face_error"] = round(abs(max(h for _, h in flange)), 5)
    verts = _world(by["flange"])
    centre = sum(verts, Vector()) / len(verts)
    off = centre - face
    row["axis_error"] = round((off - out * off.dot(out)).length, 5)
    nuts = by["nuts"]
    import bmesh
    b = bmesh.new()
    b.from_mesh(nuts.data)
    seen, islands = set(), 0
    for v in b.verts:
        if v in seen:
            continue
        islands += 1
        stack = [v]
        while stack:
            u = stack.pop()
            if u in seen:
                continue
            seen.add(u)
            stack.extend(e.other_vert(u) for e in u.link_edges)
    b.free()
    row["nuts"] = islands
    host = bpy.data.objects.get(parts[0].get("connection_host", ""))
    for checks in (("tube_r", ports.TUBE_R, 0.002), ("flange_r", ports.FLANGE_R, 0.002),
                   ("flange_t", ports.FLANGE_T, 5e-4), ("face_error", 0.0, 1e-3),
                   ("axis_error", 0.0, 1e-3)):
        name, want, tol = checks
        if abs(row[name] - want) > tol:
            problems.append(f"{name} {row[name]} against {want} (tolerance {tol})")
    if row["nuts"] != ports.NUTS:
        problems.append(f"{row['nuts']} nuts, want {ports.NUTS}")
    if host is None:
        problems.append("no host vessel")
    else:
        for o in parts:
            props = {k: o[k] for k in o.keys() if k.startswith("forge_")}
            want = {k: host[k] for k in host.keys() if k.startswith("forge_")}
            if props.keys() != want.keys() or any(str(props[k]) != str(want[k]) for k in want):
                problems.append(f"{o.name} does not carry its host's finish props")
            if any(abs(a - b) > 1e-6 for ra, rb in zip(o.matrix_world, host.matrix_world) for a, b in zip(ra, rb)):
                problems.append(f"{o.name} is not in its host's object space")
        metals = {s.material.name for s in host.material_slots if s.material}
        if by["tube"].active_material is None or by["tube"].active_material.name not in metals:
            problems.append("the tube does not take its host's metal")
    problems += [f"{o.name} faces inward: its normals point into the solid" for o in parts if _faces_inward(o)]
    if not all(o.hide_render for o in parts):
        problems.append("a fitting part draws in the body render")
    # No stub baked into the body: rays down the tube meet the host before anything else, and
    # meet it within the tube's reach.
    depth = -min(h for _, h in tube) if tube else 0.0
    clear = body_clearance(spec, r, body, host.name if host else None, _socket_tree(r))
    in_tube = clear["in_tube"]
    short = sum(d is None or d > depth + 0.002 for d in clear["host_reach"])
    row["body_in_tube"] = in_tube
    row["rays_short_of_host"] = short
    if in_tube:
        problems.append(f"body solids stand in the fitting's tube before its host: {sorted(in_tube)}")
    if short:
        problems.append(f"{short} of {TUBE_RAYS} rays down the tube meet no host within its {depth:.3f} reach")
    row["body_on_target_tile"] = clear["on_target_tile"]
    if clear["on_target_tile"]:
        problems.append(f"body solids stand on the target tile: {clear['on_target_tile']}")
    row["problems"] = problems
    return row


TUBE_RAYS = 16
"""The ring of rays `body_clearance` casts down a fluid connection's tube, each of which must meet
its host within the tube's reach."""
INNER_RAYS = 8
"""The inner ring `body_clearance` adds, with the axis ray, to find a stub narrower than the ring."""


def mesh_visibility(scene, *, joined=False):
    """Each mesh and what keeps it out of the picture. The kit switches on
    the joined cover and its socket, even though both hide on the free body."""
    import bpy

    def visible(layer):
        if not (layer.exclude or layer.collection.hide_render or layer.holdout):
            yield from layer.collection.objects
            for child in layer.children:
                yield from visible(child)

    shown = set(visible(bpy.context.view_layer.layer_collection))
    for ob in scene.objects:
        if ob.type != "MESH":
            continue
        reason = ("reserved FORGE_ name" if ob.name.startswith("FORGE_") else
                  "camera visibility off" if not ob.visible_camera else
                  "holdout on" if ob.is_holdout else
                  "collection excluded, hidden from renders or set to holdout" if ob not in shown else
                  "hidden from renders" if ob.hide_render and not joined else "")
        yield ob, reason


def drawn(scene) -> list:
    """The meshes the body render draws without connection hardware."""
    return [ob for ob, reason in mesh_visibility(scene) if not reason and not ob.get(KEY)]


def body_solids(scene) -> list:
    """Each mesh of the building (`drawn`), as (name, BVH tree)."""
    body = [(o.name, _tree([o])) for o in drawn(scene)]
    return [(n, t) for n, t in body if t is not None]


def _in_front(rows, host: str | None) -> dict:
    """The solids the rays meet in front of what ends each, as {name: nearest distance}. `rows` holds
    each ray's hits ({name: distance}) and its distance to the place's socket, None where it meets
    none. A ray ends at the host or the socket, whichever it meets first. With a socket, a ray that
    meets neither ends at the deepest of the test's first hits on the socket: the connection ends
    at its socket, and what lies deeper is the building behind it, such as the fire mouth over an
    outlet nozzle. A stub in front of the socket's face is found; a solid deeper than that face
    passes, beside the socket as behind it. A side edge's strip lies at its row's flat place, off
    the drawing line its socket follows, so the edge test cannot cut per column. A tube cut per
    ray would find a stub beside a small socket, but only once each place's `heights` gives its
    fitting's axis: a tube measured off that axis misses its socket."""
    on_socket = [s for _, s in rows if s is not None]
    cut = max(on_socket) if on_socket else math.inf
    found = {}
    for hits, s in rows:
        reach = min(hits.get(host, math.inf), math.inf if s is None else s, cut)
        for name, dist in hits.items():
            if name != host and dist < reach:
                found[name] = min(found.get(name, math.inf), round(dist, 3))
    return found


def _socket_meshes(record: Connection) -> list:
    """The place's socket objects that are meshes in the scene."""
    import bpy
    return [o for o, reason in mesh_visibility(bpy.context.scene, joined=True)
            if o.name in record.socket and not reason]


def _socket_tree(record: Connection):
    """The BVH tree of the place's socket meshes, or None for a place with none."""
    meshes = _socket_meshes(record)
    return _tree(meshes) if meshes else None


def _socket_distance(socket, origin, direction, distance):
    """The distance along the ray to the socket's BVH tree, None where it meets none or there is
    no socket."""
    if socket is None:
        return None
    hit = socket.ray_cast(origin, direction, distance)
    return hit[3] if hit[0] is not None else None


def body_clearance(spec, record: Connection, body, host: str | None, socket=None) -> dict:
    """What of the body stands where the engine draws a fluid connection. A ring of `TUBE_RAYS`
    rays at 0.8 of the tube's radius runs inward from the flange face (`anchor`) along the tube,
    with one on the axis and `INNER_RAYS` at 0.4 of the radius, since a stub narrower than the ring
    passed between its rays (a cistern proof, north); each solid a ray meets before the
    host vessel, or before the place's socket (`_in_front`), stands in the tube, unless it wraps
    the host (`_wraps`). Nine rays drop onto the inner part of the target tile (`target_ground`).
    `body` is `body_solids`' list, `host` the vessel object's name and `socket` the BVH tree of the
    place's socket objects, or None. Returns `in_tube` ({name: nearest distance}), `host_reach`
    (each ring ray's distance to the host, None where it meets none), `socket_rays` (how many of
    the rays meet the socket) and `on_target_tile` (names)."""
    from mathutils import Vector
    point, outward = anchor(spec, record)
    face, out = Vector(point), Vector(outward)
    rows, reaches = [], []
    u = out.orthogonal().normalized()
    v = out.cross(u)
    rays = [(0.8, k / TUBE_RAYS) for k in range(TUBE_RAYS)]
    rays += [(0.0, 0.0)] + [(0.4, k / INNER_RAYS) for k in range(INNER_RAYS)]
    for i, (radius, turn) in enumerate(rays):
        a = math.tau * turn
        o = face + (u * math.cos(a) + v * math.sin(a)) * (ports.TUBE_R * radius) + out * 0.002
        hits = {}
        for name, tree in body:
            hit = tree.ray_cast(o, -out, 3.0)
            if hit[0] is not None:
                hits[name] = hit[3]
        rows.append((hits, _socket_distance(socket, o, -out, 3.0)))
        if i < TUBE_RAYS:
            reaches.append(hits.get(host))
    in_tube = _in_front(rows, host)
    ground = Vector(target_ground(spec, record))
    gs = spec.projection.ground_squash
    on_tile = set()
    for i in (-0.4, 0.0, 0.4):
        for j in (-0.4, 0.0, 0.4):
            p = ground + Vector((i, j / gs, 0.0))
            for name, tree in body:
                if tree.ray_cast(p + Vector((0, 0, 5.0)), Vector((0, 0, -1)), 5.0)[0] is not None:
                    on_tile.add(name)
    standing = _standing(in_tube, host)
    in_tube = {n: d for n, d in in_tube.items() if n in standing}
    return {"in_tube": in_tube, "host_reach": reaches, "socket_rays": sum(s is not None for _, s in rows),
            "on_target_tile": sorted(on_tile)}


EDGE_MARGIN = 0.1
"""How far past the footprint edge the edge-tile rays start, and how far above the tube's flange
the tile reaches."""

EDGE_HALF = ports.TUBE_R / 2
"""Half the width of the edge tile's strip, across the edge: the inner half of the vanilla bore. A
stub modelled at the connection is centred there and covers it, even one narrower than the bore
(a cistern proof, east: 0.2 wide); a part of a neighbouring tile that leans into the
connection's tile stays outside it (a later cistern proof: the stair's first and last steps
reach 0.27 and 0.23 tiles past the tile boundary)."""

EDGE_STEP = 0.05
"""The spacing of the edge-tile rays, across and up: about 3 px at 64 px per tile."""


def _plan_bounds(ob):
    """`ob`'s world-space bounds in plan, as ((min x, min y), (max x, max y))."""
    from mathutils import Vector
    corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    return ((min(c.x for c in corners), min(c.y for c in corners)),
            (max(c.x for c in corners), max(c.y for c in corners)))


def _wraps(name: str, host: str | None) -> bool:
    """Whether the solid `name` wraps the host: its plan bounds enclose the host's, as a rope,
    hoop or band round a vessel does (a jar store proof: rope bands 0.05 proud of each jar).
    Such a solid is the host's dress, not a part standing in a connection; a stub, which sits on
    one side of the vessel, never encloses it. Distance from the host's surface cannot tell the
    two apart: the jar-store's proof-v2 stubs stand 0.06 proud."""
    import bpy
    ob, vessel = bpy.data.objects.get(name), bpy.data.objects.get(host or "")
    if ob is None or vessel is None:
        return False
    (sx0, sy0), (sx1, sy1) = _plan_bounds(ob)
    (hx0, hy0), (hx1, hy1) = _plan_bounds(vessel)
    eps = 1e-3
    return sx0 <= hx0 + eps and sy0 <= hy0 + eps and sx1 >= hx1 - eps and sy1 >= hy1 - eps


def _standing(names, host: str | None) -> set[str]:
    """`names` without the solids that wrap the host (`_wraps`)."""
    return {n for n in names if not _wraps(n, host)}


def edge_tile(spec, record: Connection) -> dict:
    """The plan box of the connection's edge tile, in coordinates along the outward direction
    (`depth`, larger is further out) and across it (`across`, plan x on the north and south edges,
    plan y on the side edges), and its height `top`.

    Across, the strip `EDGE_HALF` either side of the declared position read flat, a Factorio tile
    one plan unit with y negated, where an author models a stub who has not slid it along the K4
    drawing line; the tube rays (`body_clearance`) cover the line. In depth, from one tile inside
    the inner footprint edge to `EDGE_MARGIN` past the outer, since the flat and the registered
    (`ground_y`) footprints put the north edge in different plan places; the rays stop at the host.
    `top` is the tube axis plus the vanilla flange's radius and `EDGE_MARGIN`, the highest a stub
    of the vanilla pipe's size reaches; twice the axis height would stop below the flange of a stub
    on a low axis."""
    w, d = spec.tiles
    x, y = record.position
    if record.edge in ("east", "west"):
        centre, edges = -y, (w / 2.0, w / 2.0)
    else:
        centre = x
        edges = ((d / 2.0, ground_y(spec, -d / 2.0)) if record.edge == "north"
                 else (d / 2.0, -ground_y(spec, d / 2.0)))
    return {"across": (centre - EDGE_HALF, centre + EDGE_HALF),
            "depth": (min(edges) - 1.0, max(edges) + EDGE_MARGIN),
            "top": record.z + ports.FLANGE_R + EDGE_MARGIN}


def edge_tile_solids(spec, record: Connection, body, host: str | None, socket=None) -> list[str]:
    """The body solids in the connection's edge tile (`edge_tile`) in front of the host: a grid of
    rays `EDGE_STEP` apart across the strip and from the ground to its top, cast inward from past
    the edge, each meeting a solid before the host or the place's socket, or meeting neither
    (`_in_front`), less the solids that wrap the host (`_wraps`). Plan rays, not the tube's drawing
    line, so a stub modelled off that line still stands where the connection is. `socket` is the
    BVH tree of the place's socket objects, or None."""
    from mathutils import Vector
    box = edge_tile(spec, record)
    ox, oy, _ = OUTWARD[record.edge]
    lo, hi = box["across"]
    inner, outer = box["depth"]
    sign = ox or oy
    across = [lo + (hi - lo) * i / round((hi - lo) / EDGE_STEP)
              for i in range(round((hi - lo) / EDGE_STEP) + 1)]
    heights = [0.02 + k * EDGE_STEP for k in range(int((box["top"] - 0.02) / EDGE_STEP) + 1)]
    inward = Vector((-ox, -oy, 0.0))
    rows = []
    for a in across:
        for z in heights:
            start = (Vector((outer * sign, a, z)) if ox else Vector((a, outer * sign, z)))
            hits = {}
            for name, tree in body:
                hit = tree.ray_cast(start, inward, outer - inner)
                if hit[0] is not None:
                    hits[name] = hit[3]
            rows.append((hits, _socket_distance(socket, start, inward, outer - inner)))
    return sorted(_standing(_in_front(rows, host), host))


def _kit_vessel_row(spec, r: Connection, body) -> tuple[dict, list[str]]:
    """`body_check` at a place served by a kit vessel: the vessel's objects meshes hidden from the
    body render, a tube ray meeting them, which ends the rays (`_in_front`, as a socket), and no
    body solid in the tube before it or on the target tile. Returns the row and its problems."""
    import bpy
    objects = [bpy.data.objects.get(n) for n in r.kit_vessel]
    meshes = [o for o in objects if o is not None and o.type == "MESH"]
    missing = [n for n in r.kit_vessel if n not in {o.name for o in meshes}]
    shown = [o.name for o in meshes if not o.hide_render]
    vessel = _tree(meshes) if meshes else None
    clear = body_clearance(spec, r, body, None, vessel)
    row = {"kit_vessel": list(r.kit_vessel), "body_in_tube": clear["in_tube"], "body_in_edge_tile": None,
           "rays_meeting_kit_vessel": clear["socket_rays"], "body_on_target_tile": clear["on_target_tile"]}
    problems = []
    if missing:
        problems.append(f"{r.key}: kit vessel objects are not meshes in the scene: {missing}")
    if shown:
        problems.append(f"{r.key}: kit vessel objects draw in the body render: {shown}; the kit draws a kit "
                        "vessel only where a pipe is joined")
    if vessel is not None and not clear["socket_rays"]:
        problems.append(f"{r.key}: no tube ray meets its kit vessel {list(r.kit_vessel)}; the fitting ends "
                        "in its kit vessel")
    if clear["socket_rays"] and clear["in_tube"]:   # a vessel no ray meets ends none of them
        problems.append(f"{r.key}: body solids stand in the connection's tube before its kit vessel: "
                        f"{sorted(clear['in_tube'])}; the kit draws the fitting, so a stub baked into the body "
                        "shows on every rotation and recipe")
    if clear["on_target_tile"]:
        problems.append(f"{r.key}: body solids stand on the target tile, where the engine draws "
                        f"the vanilla pipe: {clear['on_target_tile']}")
    return row, problems


def _ground_row(spec, r: Connection, body) -> tuple[dict, list[str]]:
    """`body_check` at a place whose fitting goes into the ground: no vessel ends its rays, so only
    the target tile is measured; the consumer's kit checks the drop clears the body. Returns the
    row and its problems."""
    on_tile = body_clearance(spec, r, body, None)["on_target_tile"]
    problems = [f"{r.key}: body solids stand on the target tile, where the engine draws the vanilla pipe: "
                f"{on_tile}"] if on_tile else []
    return {"ground": True, "body_on_target_tile": on_tile}, problems


def body_check(spec, records, scene=None) -> dict:
    """The saved body measured at every declared fluid place before any fitting is built, as
    `forge review` runs it: a body solid in the tube's line before the place's host, such as a
    pipe stub baked into the body, one in front of the host in the connection's edge tile
    (`edge_tile_solids`), which finds a stub modelled off the tube's drawing line, or one over the
    target tile, where the engine draws the vanilla pipe. Heat places are exempt, since their
    sockets draw with the body.

    A fluid place's socket (`Connection.socket`) is the line carrying the fluid from its host to its fitting,
    which the body render does not draw and the consumer draws in the facings that use the place,
    joined or free, such as a vessel's elbow nozzle and its hub. Each socket object must be a mesh
    hidden from the body render, and a tube ray must meet the socket. A ray ends at the socket as
    at the host, and one that meets neither at the socket's deepest face (`_in_front`), so a solid
    behind that face stands behind its picture and a stub in front of it is still found.
    `registration` reads the socket the same way.

    A place served by a kit vessel (`Connection.kit_vessel`) has no host: the consumer's kit draws
    the vessel with the fitting, only where a pipe is joined. Each kit vessel object must be a mesh
    hidden from the body render, and a tube ray must meet the kit vessel, which ends the rays as a
    socket does. The vessel stands in the edge tile by design, so the edge tile is not measured
    there and a stub off the tube's drawing line at such a place goes unfound. A place ending in
    the ground (`Connection.ground`) has no vessel to end its rays, so only its target tile is
    measured. Returns
    {"places": {key: row}, "problems": [..]}; empty problems means the body is clear."""
    import bpy
    scene = scene or bpy.context.scene
    body = body_solids(scene)
    drawn = {name for name, _ in body}
    rows, problems = {}, []
    for r in records:
        if r.kind != "fluid":
            continue
        if r.kit_vessel or r.ground:
            rows[r.key], found = (_kit_vessel_row if r.kit_vessel else _ground_row)(spec, r, body)
            problems += found
            continue
        socket = None
        if r.socket:
            meshes = _socket_meshes(r)
            missing = [n for n in r.socket if n not in {o.name for o in meshes}]
            shown = [o.name for o in meshes if not o.hide_render]
            if missing:
                problems.append(f"{r.key}: socket objects are not meshes in the scene: {missing}")
            if shown:
                problems.append(f"{r.key}: socket objects draw in the body render: {shown}; the consumer "
                                "draws a socket only in the facings that use its place")
            socket = _socket_tree(r)
        clear = body_clearance(spec, r, body, r.host, socket)
        at_edge = edge_tile_solids(spec, r, body, r.host, socket)
        rows[r.key] = {"host": r.host, "body_in_tube": clear["in_tube"], "body_in_edge_tile": at_edge,
                       "rays_meeting_host": sum(d is not None for d in clear["host_reach"]),
                       "body_on_target_tile": clear["on_target_tile"]}
        if r.socket:
            rows[r.key].update(socket=list(r.socket), rays_meeting_socket=clear["socket_rays"])
            if socket is not None and not clear["socket_rays"]:
                problems.append(f"{r.key}: no tube ray meets its socket {list(r.socket)}; a socket meets "
                                "the place's fitting")
        if r.host not in drawn:
            problems.append(f"{r.key}: host vessel {r.host!r} is not a mesh the body render draws")
        if clear["in_tube"]:
            problems.append(f"{r.key}: body solids stand in the connection's tube before its host "
                            f"{r.host}: {sorted(clear['in_tube'])}; the kit draws the fitting, so a "
                            "stub baked into the body shows on every rotation and recipe")
        if at_edge:
            problems.append(f"{r.key}: body solids stand in the connection's edge tile before its host "
                            f"{r.host}: {at_edge}; the kit draws the fitting, so a stub baked into the "
                            "body shows on every rotation and recipe")
        if clear["on_target_tile"]:
            problems.append(f"{r.key}: body solids stand on the target tile, where the engine draws "
                            f"the vanilla pipe: {clear['on_target_tile']}")
    return {"places": rows, "problems": problems}


def registration(spec, records, scene=None) -> dict:
    """The built hardware measured against the declaration and vanilla sizes (BRIEF C5 acceptance,
    registration half): per fluid place `_fluid_row`; per heat place `heat_pipe.socket_measure`.
    Returns {"places": {key: row}, "problems": [..]}; empty problems means it registers. Raises
    `ValueError` for a place served by a kit vessel or ending in the ground, which has no host to
    adopt."""
    unbuilt = next((_unbuilt(r) for r in records if _unbuilt(r)), None)
    if unbuilt:
        raise ValueError(unbuilt)
    import bpy
    from .bl import heat_pipe as bhp
    scene = scene or bpy.context.scene
    tagged = {}
    for o in scene.objects:
        if o.get(KEY):
            tagged.setdefault(o[KEY], []).append(o)
    body = body_solids(scene)
    rows, problems = {}, []
    for r in records:
        parts = tagged.get(r.key, [])
        if not parts:
            problems.append(f"{r.key}: no hardware tagged for this place")
            continue
        row = _fluid_row(spec, r, parts, body, scene) if r.kind == "fluid" else bhp.socket_measure(spec, scene, r, parts)
        rows[r.key] = row
        problems += [f"{r.key}: {p}" for p in row["problems"]]
    for key in sorted(set(tagged) - {r.key for r in records}):
        problems.append(f"{key}: hardware tagged for a place the declaration does not have")
    return {"places": rows, "problems": problems}

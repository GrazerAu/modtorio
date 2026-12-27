"""Check the connected pipe from its mouth to a real wall or a full turn into the ground.

Hidden joints still need a clear path and backing. Only appearance depends on the view.
Bent masonry mouths need an eye check after the first ring. Check flipped sets by eye too.
The wall target is 0.3 tiles. Sampling in cells can count an 18 px wall as deep enough.
"""
from __future__ import annotations

import math
from collections import namedtuple
from pathlib import Path

from . import connections, ports
from .connections import KEY, KIND, PART, PX, VECTOR, Connection, anchor, screen

CHECKS = ("narrow", "path", "backing", "join", "gap", "show", "missing")
"""What may be wrong with a cover, and what an entry in `cover_exceptions` may accept."""
SHAFT = "shaft"
"""The `PART` of a line shaft's cover, which stands at a fluid place's tile and is not a pipe's."""

COVER_CELL = 0.04   # Grid spacing in tiles, about 2.5 px.
WALL_DEPTH = 0.3    # Target thickness of closed wall in tiles.
THIN_MAX = 18       # Fail at this sum of thin flange % and open bore %.
OPEN_MAX = 17       # Largest open share of the bore, in percent.
GROUND_MIN = 0.85   # Minimum share of the bore at ground level.
NARROW_MIN = 0.4    # Minimum share on the way to the wall, except under masonry arches.
HANG_MAX = 0.08     # Visible overhang in tiles, about 5 px.
SEAT = 0.08         # Extra reach in tiles past a square cut, up to WALL_DEPTH.
SQUARE = 0.9        # Cosine for faces within about 25 degrees.
TOUCH = 1 / PX      # Allow one pixel between pipe and wall.
BEHIND = 2          # Pixels before a joint disappears behind the building.
SEEN_MIN = 3        # Pixels of visible cover between pipe and wall.
DOWN = -0.6         # A downward slope of at least 37 degrees.
RIM = 24            # Points followed around each slice.
RIM_SHARE = 3       # How many points must agree.
IN_LINE = 0.1       # Maximum sideways drift of a straight pipe, in tiles.
START_DEPTH = 0.13  # Allowance for a recessed masonry mouth, in tiles.


def _soup(objects):
    """The evaluated triangles of `objects` in world space: (points, triangles), one pair per object
    with any, as numpy arrays."""
    import bpy
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    for ob in objects:
        e = ob.evaluated_get(dg)
        me = e.to_mesh()
        try:
            if not len(me.polygons):
                continue
            me.calc_loop_triangles()
            co = np.empty(len(me.vertices) * 3, np.float32)
            me.vertices.foreach_get("co", co)
            t = np.empty(len(me.loop_triangles) * 3, np.int32)
            me.loop_triangles.foreach_get("vertices", t)
            m = np.array(ob.matrix_world, np.float64)
            yield ob, co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3], t.reshape(-1, 3)
        finally:
            e.to_mesh_clear()


def _is_brick(objects, face, out) -> bool:
    """Whether a cover is brick: most of its surface, and most of what the pipe meets at its end, `face`.
    One brick part on a metal pipe, or a brick block beside it, does not make it one."""
    import numpy as np
    area, trees = {True: 0.0, False: 0.0}, []
    for ob, v, t in _soup(objects):
        kind = "brick_uv" in ob.data.attributes
        area[kind] += float(np.linalg.norm(
            np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1).sum())
        trees.append((kind, _bvh(v, t)))
    if area[True] <= area[False]:
        return False
    side, metal, rays = np.cross(out, (0.0, 0.0, 1.0)), 0, 0
    for radius in (0.5 * ports.TUBE_R, 0.95 * ports.TUBE_R, (ports.TUBE_R + ports.FLANGE_R) / 2):
        for i in range(RIM):
            a = math.tau * i / RIM
            start = face + out * 0.02 + side * radius * math.cos(a) + np.array((0.0, 0.0, radius * math.sin(a)))
            hits = [(hit[3], kind) for kind, tree in trees
                    if (hit := tree.ray_cast(tuple(start), tuple(-out), 0.3))[0] is not None]
            rays += 1
            metal += bool(hits) and not min(hits)[1]
    return metal < rays / 2


def _join(soup):
    import numpy as np
    points, faces, n = [], [], 0
    for v, t in soup:
        points.append(v)
        faces.append(t + n)
        n += len(v)
    return np.concatenate(points), np.concatenate(faces)


def _bvh(v, t):
    from mathutils.bvhtree import BVHTree
    return BVHTree.FromPolygons(v.tolist(), t.tolist())


def _spread(v, t, step):
    """Points no more than `step` apart over every triangle."""
    import numpy as np
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    side = np.maximum.reduce([np.linalg.norm(p, axis=1) for p in (b - a, c - b, a - c)])
    n = np.ceil(side / step).astype(int).clip(1, 400)
    yield v
    for k in np.unique(n[n > 1]):
        i, j = np.meshgrid(np.arange(k + 1), np.arange(k + 1))
        inside = i + j <= k
        i, j = i[inside][None, :, None] / k, j[inside][None, :, None] / k
        rows = np.flatnonzero(n == k)
        chunk = max(1, 2_000_000 // i.size)
        for start in range(0, len(rows), chunk):
            m = rows[start:start + chunk]
            yield (a[m][:, None] * (1 - i - j) + b[m][:, None] * i + c[m][:, None] * j).reshape(-1, 3)


def _grown(cells):
    """`cells` and their face neighbours."""
    out = cells.copy()
    out[1:] |= cells[:-1]
    out[:-1] |= cells[1:]
    out[:, 1:] |= cells[:, :-1]
    out[:, :-1] |= cells[:, 1:]
    out[:, :, 1:] |= cells[:, :, :-1]
    out[:, :, :-1] |= cells[:, :, 1:]
    return out


def _flood(start, through):
    """The cells of `through` that `start` reaches."""
    reached = start & through
    while True:
        more = _grown(reached) & through
        if (more == reached).all():
            return reached
        reached = more


class _Machine:
    """The building without its covers: its triangles as one tree, and which cells round it are open
    air. Air can enter a gap between two plates,
    but not a sealed hollow tank."""

    def __init__(self, body, covers, shift=0.0):
        import numpy as np
        soups = list(body)
        v, t = _join(soups)
        self.tree = _bvh(v, t)
        every = [v, *(c for c, _ in covers)]
        self.lo = np.array([min(p[:, 0].min() for p in every) - 0.3 - shift,
                            min(p[:, 1].min() for p in every) - 0.3 - shift, 0.0])
        hi = np.array([max(p[:, k].max() for p in every) + 0.3 for k in range(3)])
        self.shape = tuple(np.ceil((hi - self.lo) / COVER_CELL).astype(int) + 1)
        skin = self.fill(_spread(v, t, COVER_CELL / 2))
        core = ~_grown(skin)
        self.air = _grown(_flood(self.sides(), core)) & ~skin
        # Don't seal a narrow slot between plates if it opens straight to the outside.
        for axis in (0, 1):
            self.air |= ~skin.any(axis=axis, keepdims=True)

    def sides(self):
        """The outer faces of the grid but its floor, which is the ground."""
        import numpy as np
        out = np.zeros(self.shape, bool)
        out[0] = out[-1] = True
        out[:, 0] = out[:, -1] = True
        out[:, :, -1] = True
        return out

    def fill(self, chunks):
        import numpy as np
        cells = np.zeros(self.shape, bool)
        for p in chunks:
            index, held = self.cells(p)
            cells[tuple(index[held].T)] = True
        return cells

    def cells(self, points):
        """Each point's cell, and whether the grid holds it."""
        import numpy as np
        index = np.floor((points - self.lo) / COVER_CELL).astype(int)
        return index, ((index >= 0) & (index < self.shape)).all(1)

    def closed(self, points):
        """Which points stand in the machine, not in open air."""
        import numpy as np
        index, held = self.cells(points)
        out = np.zeros(len(points), bool)
        out[held] = ~self.air[tuple(index[held].T)]
        return out


def _across(direction, outward):
    """Two unit vectors square to `direction`, the second the nearer to up."""
    import numpy as np
    u = np.cross(direction, (0.0, 0.0, 1.0))
    n = np.linalg.norm(u)
    u = u / n if n > 0.2 else np.cross(outward, (0.0, 0.0, 1.0))
    return u, np.cross(u, direction)


def _follow(machine, v, t, face, out, brick):
    """Follow each layer of filled cells from the flange. Fill a hollow pipe to the wall
    and a masonry arch to the ground."""
    import numpy as np
    side = np.cross(out, (0.0, 0.0, 1.0))
    grid = np.arange(-ports.TUBE_R, ports.TUBE_R + 1e-6, COVER_CELL / 2)
    a, b = (g.ravel() for g in np.meshgrid(grid, grid))
    bore = a * a + b * b <= ports.TUBE_R ** 2
    disc = face + side * a[bore][:, None] + np.array((0.0, 0.0, 1.0)) * b[bore][:, None] - out * COVER_CELL / 2
    # The pipe's own end, run in to the cover's face: a masonry mouth stands 0.1 behind the flange.
    ahead = _bvh(v, t).ray_cast(tuple(face + out * 0.01), tuple(-out), 0.3)
    run = (ahead[3] if ahead[0] is not None else 0.0) + COVER_CELL
    low = np.floor((np.minimum(v.min(0), disc.min(0)) - machine.lo) / COVER_CELL).astype(int) - 3
    high = np.floor((np.maximum(v.max(0), disc.max(0)) - machine.lo) / COVER_CELL).astype(int) + 4
    shape = tuple(high - low)

    def fill(chunks):
        cells = np.zeros(shape, bool)
        for p in chunks:
            cells[tuple((np.floor((p - machine.lo) / COVER_CELL).astype(int) - low).T)] = True
        return cells

    # The machine's open air over the same cells: open past its own grid, closed below the ground.
    air = np.ones(shape, bool)
    air[:, :, :max(0, -low[2])] = False
    lo, hi = np.maximum(low, 0), np.minimum(high, machine.shape)
    if (hi > lo).all():
        within, of_machine = (tuple(slice(p, q) for p, q in zip(a, b)) for a, b in ((lo - low, hi - low), (lo, hi)))
        air[within] = machine.air[of_machine]
    sides = np.zeros(shape, bool)
    sides[0] = sides[-1] = True
    sides[:, 0] = sides[:, -1] = True
    sides[:, :, 0] = sides[:, :, -1] = True
    skin = fill(_spread(v, t, COVER_CELL / 2)) | fill(disc - out * d for d in np.arange(0.0, run, COVER_CELL / 2))
    solid = ~_flood(sides, ~skin)
    if brick:
        solid |= np.logical_or.accumulate(skin[:, :, ::-1], 2)[:, :, ::-1]
        solid[:, :, :max(0, -low[2])] = False
    length = float(np.ptp(v @ out))
    if (solid & ~skin).sum() * COVER_CELL ** 3 < 0.3 * math.pi * ports.TUBE_R ** 2 * length:
        solid |= air & ~_flood(sides, ~skin & air)     # open at its inner end, where the machine closes it
    seen = np.zeros(shape, bool)
    front = fill([disc])
    if brick:       # its mouth is wider than the pipe, so step in from all of it
        axis = int(np.abs(out).argmax())
        layer = np.zeros(shape, bool)
        mouth = int((((v @ out).max() * out)[axis] - machine.lo[axis]) / COVER_CELL) - low[axis]
        np.moveaxis(layer, axis, 0)[mouth - int(out[axis])] = True
        front = solid & layer
        seen[(slice(None),) * axis + (slice(mouth, None) if out[axis] > 0 else slice(None, mouth + 1),)] = True
    middles, sizes, full = [], [], 0
    whole = 0.6 * math.pi * (ports.TUBE_R / COVER_CELL) ** 2
    while front.any():
        middles.append((np.argwhere(front) + low + 0.5).mean(0) * COVER_CELL + machine.lo)
        sizes.append(int(front.sum()))
        if sizes[-1] >= whole:
            full = len(middles) - 1
        seen |= front
        front = _grown(front) & solid & ~seen
    middles = np.array(middles)

    def kept(q, on):
        """The least of the pipe's bore, carried on from `q`, that the cover or the machine holds as far as
        the cover goes that way."""
        u, w = _across(on, out)
        ring = q + u * a[bore][:, None] + w * b[bore][:, None]
        least, held = 1.0, 0.0
        for k in range(1, len(middles)):
            cells = np.floor((ring + on * COVER_CELL * k - machine.lo) / COVER_CELL).astype(int) - low
            cells = tuple(cells[((cells >= 0) & (cells < shape)).all(1)].T)
            in_machine = ~air[cells] & (cells[2] >= -low[2])       # the ground does not hold a pipe up
            least = min(least, (solid[cells] | in_machine).sum() / len(ring))
            if solid[cells].sum() > 0.1 * len(ring):
                held = least
        return held

    # A cover cut at a slant runs out on one side first, which pulls the middle over to the other. So take
    # the heading before its slices start to shrink for the last time, and go straight on from there. A
    # cover still in line with the pipe goes straight in. One squashed flat or turning away shrinks too,
    # but the pipe carried on leaves it: there the heading is taken at the last slice of any size.
    begin = max(i for i in range(full + 1) if sizes[i] >= 0.9 * max(sizes[max(0, i - 4):i + 1]))
    off = middles[:begin + 1] - middles[0]
    straight = middles[0] + (off @ out)[:, None] * out
    offsets = np.linalg.norm(middles[:begin + 1] - straight, axis=1)
    in_line = offsets.max() < IN_LINE
    on = -out if in_line else _unit(middles[begin] - middles[max(0, begin - 4)], -out)
    if kept(middles[begin], on) >= 0.5:
        if in_line:
            middles[:begin + 1] = straight
    else:
        begin, on = full, _unit(middles[full] - middles[max(0, full - 4)], -out)
    for i in range(begin + 1, len(middles)):
        middles[i] = middles[begin] + on * COVER_CELL * (i - begin)
    k = np.pad(middles, ((2, 2), (0, 0)), "edge")
    return (k[:-4] + k[1:-3] + k[2:-2] + k[3:-1] + k[4:]) / 5


def _unit(v, fallback):
    import numpy as np
    n = np.linalg.norm(v)
    return v / n if n > 1e-6 else fallback


def _starts(cover, body, face, out, view, brick) -> bool:
    """Whether the cover starts at the vanilla pipe's end and reaches round it, or starts up to 0.3 tile
    behind with the camera unable to see the gap, as behind a tall north arch. The underside is left
    out: a brick arch is open there and stands on the ground."""
    import numpy as np
    from mathutils import Vector
    side, up, need = np.cross(out, (0.0, 0.0, 1.0)), np.array((0.0, 0.0, 1.0)), 0.95 * ports.TUBE_R
    round_it = [side * math.cos(a) + up * math.sin(a) for a in np.radians(np.arange(-15, 196, 15))]

    def reaches(depths):
        return sum(all(cover.ray_cast(Vector(face - out * d + e * 2.0), Vector(-e), 2.0 - need)[0] is None
                       for d in depths) for e in round_it) < RIM_SHARE

    if not brick:
        return reaches((TOUCH,))
    if reaches(np.linspace(0.01, START_DEPTH, 4)):
        return True
    gap = [Vector(face - out * d + e * ports.TUBE_R) for d in np.linspace(0.02, 0.2, 4) for e in round_it[1:-1]]
    return reaches((0.2, 0.25, 0.3)) and all(any(tree.ray_cast(q, view, 20.0)[0] is not None for tree in (cover, body))
                                            for q in gap)


def _vanilla_pipe(spec, record: Connection):
    """The vanilla pipe joined at the place, its bore and its end flange, as one tree."""
    import numpy as np
    from mathutils.bvhtree import BVHTree
    point, outward = (np.array(q) for q in anchor(spec, record))
    side, up, n = np.cross(outward, (0.0, 0.0, 1.0)), np.array((0.0, 0.0, 1.0)), 48
    points, faces = [], []
    for radius, length in ((ports.TUBE_R, 1.0), (ports.FLANGE_R, ports.FLANGE_T)):
        base = len(points)
        for h in (0.0, length):
            points += [tuple(point + outward * h + (side * math.cos(math.tau * i / n) + up * math.sin(math.tau * i / n))
                             * radius) for i in range(n)]
        faces += [(base + i, base + (i + 1) % n, base + n + (i + 1) % n, base + n + i) for i in range(n)]
        faces += [tuple(range(base, base + n)), tuple(range(base + n, base + 2 * n))]
    return BVHTree.FromPolygons(points, faces)


def _cover_seen(spec, record: Connection, cover, body) -> int:
    """The pixels of cover on a line from the vanilla flange to the building, as the game camera sees
    the joint at 64 px a tile with a pipe joined: the median over the pipe's width."""
    import numpy as np
    from mathutils import Vector
    p = spec.projection
    view = Vector((0.0, -p.height_squash, p.ground_squash)).normalized()
    trees = (_vanilla_pipe(spec, record), cover, body)
    cx, cy = screen(spec, anchor(spec, record)[0])
    dx, dy = VECTOR[record.edge]
    rise = spec.tiles[1] / 2.0 * (1.0 - p.ground_squash)
    lines = []
    half = int(0.75 * ports.TUBE_R * PX)
    for a in range(-half, half + 1, 2):
        count = 0
        for i in range(-4, 2 * PX):
            sx = cx - dx * i / PX + (a / PX if dy else 0.0)
            sy = cy - dy * i / PX + (a / PX if dx else 0.0)
            origin = Vector((sx, (rise - sy) / p.ground_squash, 0.0)) + view * 8.0
            nearest, which = math.inf, None
            for k, tree in enumerate(trees):
                hit = tree.ray_cast(origin, -view, 12.0)
                if hit[0] is not None and hit[3] < nearest - 1e-5:
                    nearest, which = hit[3], k
            count += which == 1
        lines.append(count)
    return int(np.median(lines))


def _landing(machine: _Machine, way, ahead, out) -> int:
    """The step of `way` where a pipe lands: the first with half its bore in the machine, so neither a sill
    it brushes on the way nor the near side of a slanted wall counts. The last step when none has."""
    import numpy as np
    reach = np.arange(-ports.TUBE_R, ports.TUBE_R + 1e-6, COVER_CELL)
    a, b = (q.ravel() for q in np.meshgrid(reach, reach))
    bore = np.hypot(a, b) <= 0.93 * ports.TUBE_R
    for i, (q, on) in enumerate(zip(way, ahead)):
        u, w = _across(on, out)
        disc = q + u * a[bore][:, None] + w * b[bore][:, None]
        disc = disc[disc[:, 2] >= 0.05]
        if len(disc) and machine.closed(disc).mean() >= 0.5:
            return i
    return len(way) - 1


def _foot(v, t, out, ground):
    """Find a flat end as wide as the pipe and facing into the building."""
    import numpy as np
    from mathutils import Vector
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    area = np.linalg.norm(cross, axis=1) / 2
    normal = cross / np.maximum(2 * area, 1e-12)[:, None]
    middle = (a + b + c) / 3
    # Exclude faces looking back out of the mouth. The far end of an
    # elbow can face sideways, with triangles tilted either way.
    left = (area > 1e-9) & (normal @ out < 0.5)
    if not ground:  # A pipe going to a wall can have a flat base under it.
        left &= normal[:, 2] > -0.8
    grid = np.arange(-ports.TUBE_R, ports.TUBE_R + 1e-6, 0.05)
    best, most = None, 0.0
    while area[left].sum() > most:
        i = np.flatnonzero(left)[area[left].argmax()]
        flat = left & (normal @ normal[i] > 0.985) & (np.abs((middle - middle[i]) @ normal[i]) < 0.02)
        left &= ~flat
        size = area[flat].sum()
        if size <= max(most, 0.7 * math.pi * ports.TUBE_R ** 2):
            continue
        on = _unit((normal[flat] * area[flat][:, None]).sum(0), -out)
        at = (middle[flat] * area[flat][:, None]).sum(0) / size
        off = v - at
        past = off @ on
        if ((past > 0.06) & (np.linalg.norm(off - past[:, None] * on, axis=1) < ports.FLANGE_R)).any():
            continue        # the cover goes on past it
        face, (u, w) = _bvh(v, t[flat]), _across(on, out)
        held = [face.ray_cast(Vector(at + u * x + w * y + on * 0.05), Vector(-on), 0.1)[0] is not None
                for x in grid for y in grid if math.hypot(x, y) <= 0.93 * ports.TUBE_R]
        if np.mean(held) >= 0.75:
            best, most = (at, on), size
    return best


def _square(body, centre, heading, out):
    """The way a pipe heading for a wall goes in: square to the wall, as its foot or saddle sits. `heading`
    itself where no one face takes half the pipe, or where the pipe only runs along it."""
    import numpy as np
    from mathutils import Vector
    grid = np.arange(-ports.TUBE_R, ports.TUBE_R + 1e-6, 0.05)
    along = heading
    for _ in range(2):      # again from the first answer, which sees more of the wall
        u, w = _across(along, out)
        faces, cast = [], 0
        for a in grid:
            for b in grid:
                start = centre + u * a + w * b - along * WALL_DEPTH
                if math.hypot(a, b) > ports.TUBE_R or start[2] < 0.05:
                    continue
                cast += 1
                hit = body.ray_cast(Vector(start), Vector(along), 2 * WALL_DEPTH)
                if hit[0] is not None:
                    n = np.array(hit[1])
                    faces.append(n if n @ along > 0 else -n)
        if not faces:
            return heading
        faces = np.array(faces)
        alike = faces @ faces.T > SQUARE
        best = alike[alike.sum(1).argmax()]
        square = _unit(faces[best].sum(0), along)
        if best.sum() < 0.5 * cast or square @ heading < 0.35:
            return heading
        along = square
    return along


def _connected(v, t, face):
    """Follow shared edges and touching parts from the mouth, even within one mesh."""
    import numpy as np
    # Join each triangle's corners, then join triangles that touch across separate parts.
    group = np.arange(len(v))

    def link(a, b):
        while True:
            left, right = group[a], group[b]
            if np.array_equal(left, right):
                return
            np.minimum.at(group, np.maximum(left, right), np.minimum(left, right))
            group[:] = group[group]

    link(t.ravel(), np.roll(t, 1, axis=1).ravel())
    if not np.ptp(group[t[:, 0]]):
        return v, t
    tree = _bvh(v, t)
    pairs = np.asarray(tree.overlap(tree))
    if pairs.size:
        link(*t[pairs, 0].T)
    # The nearest vertex can belong to a bolt beside a large flat face.
    root = group[t[tree.find_nearest(tuple(face))[2], 0]]
    used, indices = np.unique(t[group[t[:, 0]] == root], return_inverse=True)
    return v[used], indices.reshape(-1, 3)


_Pipe = namedtuple("_Pipe", "face out cover way offsets ahead rim spoke tail")
_Wall = namedtuple("_Wall", "at centre along met ends landed backed")


def _pipe(spec, record, machine, v, t, brick):
    """Follow the bore from the mouth, keeping its outline and direction."""
    import numpy as np
    from mathutils import Vector
    face, out = (np.array(q) for q in anchor(spec, record))
    way = _follow(machine, v, t, face, out, brick)
    cover = _bvh(v, t)
    # Anchor the last part to the centre of a full flat end on this bore.
    # Sloping cuts otherwise pull the last few centres towards one edge.
    tail = None
    foot = None if brick else _foot(v, t, out, record.ground)
    if foot:
        tip, normal = foot
        # Where a straight tail goes underground, end it at the floor.
        if record.ground and tip[2] < 0 and normal[2] < 0:
            tip = tip - normal * (tip[2] / normal[2])
            tip[2] = 0
        run = tip - normal * (np.arange(len(way)) * COVER_CELL)[:, None]
        dist = np.linalg.norm(run[:, None] - way, axis=2)
        # At a tight bend the grid can carry on past the turn. Walk back
        # from the cut until its axis joins the bore. Measure this whole
        # stretch too, so a narrow neck before the cut still counts.
        distance = dist.min(1)
        reach = COVER_CELL if record.ground and tip[2] <= 0 else ports.TUBE_R / 2
        near = np.flatnonzero(distance < reach)
        if near.size or distance[0] < ports.TUBE_R:
            start = near[0] if near.size else 0
            stop = next((i for i in range(start, len(run)) if distance[i] >= reach), len(run))
            # Include the boundary so a wall right at the turn is still measured.
            # Do not extend this line out through the mouth of a short cover.
            end = run[:stop + 1]
            end = end[:max(1, int(((end - face) @ out <= 0).sum()))][::-1]
            tail = int(dist[len(end) - 1].argmin())
            way = np.vstack((way[:tail], end))
    # End a downward run at the surface. Buried slices cannot prop it up or pinch it.
    ground = np.flatnonzero(way[:, 2] <= 1e-6)
    if ground.size:
        way = way[:ground[0] + 1]
        if len(way) > 1:
            step = way[-1] - way[-2]
            way[-1] -= step * (way[-1, 2] / step[2])
            way[-1, 2] = 0
        if tail is not None and tail >= len(way):
            tail = None
    last = len(way) - 1
    ahead = np.array([_unit(way[min(last, i + 3)] - way[max(0, i - 3)], -out) for i in range(last + 1)])
    if tail is not None:
        ahead[tail:] = normal
    # A slice that cuts back through the mouth measures the lip. Take it
    # square to the mouth until there is room for the pipe to turn.
    depth = (face - way) @ out
    across = np.linalg.norm(np.cross(ahead, out), axis=1) * ports.TUBE_R
    ahead[(depth < across) & (ahead @ -out > 0)] = -out
    delta = way - face
    offsets = np.linalg.norm(delta - (delta @ out)[:, None] * out, axis=1)
    # Sample the outside of the same pipe at each step.
    rim = np.full((last + 1, RIM, 3), np.nan)
    spoke = np.zeros((last + 1, RIM, 3))
    for i in range(last + 1):
        # At the floor measure the opening horizontally. Keep the actual approach angle.
        axis = np.array((0, 0, -1.0)) if ground.size and i == last else ahead[i]
        u, w = _across(axis, out)
        for j in range(RIM):
            a = math.tau * j / RIM
            spoke[i, j] = e = u * math.cos(a) + w * math.sin(a)
            hit = cover.ray_cast(Vector(way[i] + e * 0.8), Vector(-e), 0.8)
            if hit[0] is not None and hit[0].z >= 0:
                rim[i, j] = hit[0]
    return _Pipe(face, out, cover, way, offsets, ahead, rim, spoke, tail)


def _wall(machine, pipe, v, brick, row):
    """Find where the pipe enters the wall and how much wall lies behind it."""
    import numpy as np
    from mathutils import Vector
    _, out, cover, way, offsets, ahead, rim, spoke, tail = pipe
    body, last = machine.tree, len(way) - 1
    met = np.full(RIM, np.nan)
    ends = np.full(RIM, -1)
    for j in range(RIM):
        steps = np.flatnonzero(~np.isnan(rim[:, j, 0]))
        if not len(steps):
            continue
        ends[j] = steps[-1]
        if machine.closed(rim[steps[:1], j])[0]:       # the wall stands at the pipe's very end
            met[j] = steps[0]
            continue
        for i, k in zip(steps, steps[1:]):
            step = rim[k, j] - rim[i, j]
            length = np.linalg.norm(step)
            hit = body.ray_cast(Vector(rim[i, j]), Vector(step / length), length) if length > 1e-6 else (None,)
            if hit[0] is not None:
                met[j] = i + hit[3] / length
                break
        else:
            # The last step falls up to a cell short of the cover's true end, so find that first.
            i, on = steps[-1], ahead[steps[-1]]
            tip = rim[i, j] - spoke[i, j] * 0.004
            back = cover.ray_cast(Vector(tip + on * 2 * COVER_CELL), Vector(-on), 2 * COVER_CELL)
            left = 0.0 if back[0] is None else 2 * COVER_CELL - back[3]
            if body.ray_cast(Vector(tip - on * 0.01), Vector(on), 0.01 + left + TOUCH)[0] is not None:
                met[j] = i
    landed = int((~np.isnan(met)).sum())
    # A bend can brush the building before the final stretch enters it.
    start = tail or 0
    at = start + _landing(machine, way[start:], ahead[start:], out)
    straight = offsets[:at + 1].max() < IN_LINE
    centre = way[at]
    # Look equally far both ways. The last few slices of a bend shrink on one side.
    heading = _unit(way[min(last, at + 6)] - way[max(0, at - 6)], ahead[at])
    along = ahead[-1] if tail is not None else heading if brick else _square(body, centre, heading, out)
    if straight and heading @ -out > SQUARE and along @ heading < 0.5:
        along = heading
    square = along is not heading
    u, w = _across(along, out)
    # Look back from beyond the pipe. The far side of a sloping cut can be
    # buried much deeper than the thickness we need behind the joint.
    extent = max(WALL_DEPTH, float(((v - centre) @ along).max()) + COVER_CELL)

    def seat(q):
        end = cover.ray_cast(Vector(q + along * extent), Vector(-along), extent + WALL_DEPTH)
        return None if end[0] is None else extent - end[3]

    def backed(q):
        """Whether the cover at `q` runs into the machine, or the wall the pipe sits on stands just ahead. The
        side of a wall it hangs past faces another way and does not count."""
        own = seat(q)
        far = min(WALL_DEPTH, max(0, own or 0) + SEAT) if square else WALL_DEPTH
        hit = body.ray_cast(Vector(q - along * WALL_DEPTH), Vector(along), WALL_DEPTH + far)
        return hit[0] is not None and (not square or hit[3] <= WALL_DEPTH + max(0, own or 0)
                                       or abs(float(np.array(hit[1]) @ along)) > SQUARE)

    # The pipe carried on past the wall: which of it runs into the machine, and how far that stays closed.
    depth = np.arange(-0.14, extent + WALL_DEPTH + SEAT, 0.02)
    gaps = []
    grid = np.arange(-ports.FLANGE_R, ports.FLANGE_R + 1e-6, 0.05)
    inside, thin, missed, bore, runs = 0, 0, 0, 0, []
    for a in grid:
        for b in grid:
            radius = math.hypot(a, b)
            start = centre + u * a + w * b
            if radius > ports.FLANGE_R or start[2] < 0.05:
                continue
            inside += 1
            points = start + along * depth[:, None]
            closed = machine.closed(points[points[:, 2] >= 0])
            first = int(np.argmax(closed)) if closed.any() else None
            in_bore = radius <= 0.93 * ports.TUBE_R
            bore += in_bore
            own = seat(start)
            # Check the main opening even if the rim brushed a sill or a strip ran on ahead.
            if in_bore and own is not None and not brick:
                tip = start + along * own
                hit = body.ray_cast(Vector(tip - along * WALL_DEPTH), Vector(along), WALL_DEPTH * 2)
                gap = hit[3] - WALL_DEPTH if hit[0] is not None else WALL_DEPTH
                # A hollow behind a fitted saddle can be closed around the sides.
                middle = Vector(tip + along * (gap / 2))
                if gap > TOUCH and not machine.closed(tip[None])[0] and any(
                        all(tree.ray_cast(middle, Vector(d), 2 * ports.FLANGE_R)[0] is None
                            for tree in (body, cover)) for d in (u, -u, w, -w)):
                    gaps.append(gap)
                else:
                    gaps.append(0.0)
            far = max(0, own or 0) + SEAT
            if not square:
                far = max(WALL_DEPTH, far)
            if not straight:
                far = min(WALL_DEPTH, far)
            if first is None or depth[first] > far:
                missed += in_bore
                continue
            rest = closed[first:]
            run = 0.02 * (len(rest) if rest.all() else int(np.argmin(rest)))
            runs.append(run)
            # If the ground cuts the test short we cannot see the back of the wall.
            thin += run < WALL_DEPTH and not rest.all()
    row.update(lands=landed, thin_pct=round(100 * thin / max(inside, 1)),
               open_pct=round(100 * missed / bore) if bore else 100,
               wall_depth=round(float(np.percentile(runs, 20)), 2) if runs else 0.0,
               short_px=round(np.median(gaps) * PX) if gaps else 0)
    return _Wall(at, centre, along, met, ends, landed, backed)


def _visibility(spec, record, machine, pipe, wall, view, row):
    """Find the parts of the joint that show in the game view."""
    import numpy as np
    from mathutils import Vector
    _, out, cover, _, _, ahead, rim, spoke, _ = pipe
    at, centre, along, met, ends, landed, backed = wall
    body, p = machine.tree, spec.projection
    u, w = _across(along, out)

    def shown(q):
        """Whether the camera sees point `q` past the building."""
        return q[2] > 0.03 and body.ray_cast(Vector(q), view, 20.0)[0] is None

    # The outline that never meets the wall: how far it hangs past the wall's edge, or how much open
    # space shows before the wall ahead of it.
    hangs, shorts, in_view, faced = [0.0], [0], 0, 0
    for j in range(RIM):
        if ends[j] < 0:
            continue
        i = min(at, int(ends[j]))
        e, held = spoke[i, j], [k for k in range(i, ends[j] + 1) if not np.isnan(rim[k, j, 0])]
        clear = [k for k in held if shown(rim[k, j] + spoke[k, j] * 0.02)]
        # Just before its own landing, or where the rest land. An end that goes behind the building
        # within the gap allowed is not in view.
        free = np.isnan(met[j])
        near = i if free else max(0, int(met[j]) - 1)
        if float(e @ np.array(view)) > -0.2 and not np.isnan(rim[near, j, 0]):
            faced += 1
            q = rim[near, j] + spoke[near, j] * 0.02
            if met[j] < 1:
                q = q - ahead[near] * COVER_CELL
            in_view += shown(q) and (not free or shown(q + ahead[near] * BEHIND / (PX * p.ground_squash)))
        clear = [k for k in clear if cover.ray_cast(Vector(rim[k, j] + spoke[k, j] * 0.02), view, 20.0)[0] is None]
        if not clear or not np.isnan(met[j]):
            continue
        if landed:
            e = u * math.cos(math.tau * j / RIM) + w * math.sin(math.tau * j / RIM)
            side = cover.ray_cast(Vector(centre + e * 0.8), Vector(-e), 0.8)
            reach = 0.0 if side[0] is None else 0.8 - side[3]
            hangs.append(next((d for d in np.arange(0.0, reach, 0.02) if backed(centre + e * (reach - d))), reach))
        else:
            tip, on, n = rim[ends[j], j], ahead[ends[j]], 0
            while n < PX and shown(tip + on * (n + 1) / PX) and body.ray_cast(
                    Vector(tip + on * n / PX), Vector(on), 1.0 / PX)[0] is None:
                n += 1
            shorts.append(n * (1.0 if record.edge in ("east", "west") else p.ground_squash))

    rank = lambda values: sorted(values, reverse=True)[min(RIM_SHARE, len(values)) - 1]
    row.update(in_view=int(in_view), hang=round(float(rank(hangs)), 2),
               short_px=max(row["short_px"], round(rank(shorts))),
               hidden=bool(faced >= RIM_SHARE and in_view < (faced / 3 if landed >= RIM_SHARE else RIM_SHARE)),
               seen_px=_cover_seen(spec, record, cover, body))


def _widths(pipe, at, brick, row_data):
    """Measure the bore only where the direction comes from exposed pipe."""
    import numpy as np
    way, ahead, rim, offsets = pipe.way, pipe.ahead, pipe.rim, pipe.offsets
    area = math.pi * ports.TUBE_R ** 2
    cuts = np.linalg.norm(rim - way[:, None], axis=2)
    whole = np.isfinite(cuts).all(axis=1)
    for radius in cuts:
        if np.isfinite(radius).sum() >= RIM / 2:
            radius[~np.isfinite(radius)] = np.nanmedian(radius)
    areas = 0.5 * math.sin(math.tau / RIM) * (cuts * np.roll(cuts, 1, axis=1)).sum(1) / area
    ground = ahead[-1, 2] < DOWN and way[-1, 2] == 0 and np.isfinite(areas[-1])
    bent = offsets[:at + 1].max() >= COVER_CELL
    exposed = areas[1:at]
    # If a bend runs off the mesh at the wall, the last cuts can look
    # pinched just because they cross the end of the pipe.
    lost = bent and pipe.tail is None and not np.isfinite(areas[at])
    # A complete ring can still prove a pinch earlier on the same path.
    width = None
    if not brick and len(exposed):
        if not lost and np.isfinite(exposed).all():
            width = round(float(exposed.min()), 2)
        elif (pinches := exposed[whole[1:at] & (exposed < NARROW_MIN)]).size:
            width = round(float(pinches.min()), 2)
    row_data.update(bent=bool(bent), narrowest=width, ground=round(float(areas[-1]), 2) if ground else 0.0)


def _measure(spec, record, machine, v, t, brick):
    """Use one path for the wall, the camera and the width checks."""
    from mathutils import Vector
    p = spec.projection
    view = Vector((0.0, -p.height_squash, p.ground_squash)).normalized()
    pipe = _pipe(spec, record, machine, v, t, brick)
    face, out, cover, way = pipe.face, pipe.out, pipe.cover, pipe.way
    starts = _starts(cover, machine.tree, face, out, view, brick)
    if len(way) == 1 or not starts and cover.ray_cast(
            tuple(face + out * TOUCH), tuple(-out), 0.3)[0] is None:
        return {"starts": starts, "unchecked": ["path", "backing"]}
    if brick and math.hypot(*(way[-1] - face - out * ((way[-1] - face) @ out))[:2]) > ports.TUBE_R:
        return {"starts": starts, "by_eye": True}
    row = {"starts": starts}
    wall = _wall(machine, pipe, v, brick, row)
    _visibility(spec, record, machine, pipe, wall, view, row)
    _widths(pipe, wall.at, brick, row)
    return row


def _middle(rows: list[dict]) -> dict:
    """Use the middle reading across three grids, or the worse of two."""
    measured = [row for row in rows if "lands" in row]
    if len(measured) * 2 <= len(rows):
        return next(row for row in rows if "lands" not in row)
    more_is_worse = {"thin_pct", "open_pct", "hang", "short_px"}
    result = {}
    for name in measured[0]:
        values = sorted(row[name] for row in measured if row[name] is not None)
        middle = len(values) // 2 if name in more_is_worse else (len(values) - 1) // 2
        result[name] = values[middle] if len(values) > len(rows) // 2 else None
    return result


def _faults(record: Connection, row: dict) -> list[tuple[str, str]]:
    """What is wrong with one measured cover: (check, sentence)."""
    out = []
    if not row["starts"]:
        out.append(("join", "the cover does not start at the end of the pipe. Its first ring must stand at the vanilla "
                           "flange, on this edge and at this tile, and reach all round the pipe"))
    if "lands" not in row:
        return out
    reaches = row["lands"] >= RIM_SHARE
    squeezed = row["narrowest"] is not None and row["narrowest"] < NARROW_MIN
    if squeezed:
        out.append(("narrow", f"the cover narrows to {row['narrowest']:.0%} of the pipe. Keep it as wide as the pipe"))
    turned = record.ground and row["ground"] >= GROUND_MIN
    thin, missing = row["thin_pct"], row["open_pct"]
    # A partly open wall can also be too thin where it does meet the pipe.
    if reaches and not turned and thin < THIN_MAX <= thin + missing and missing <= OPEN_MAX:
        out.append(("path", f"the wall is too thin under {thin}% of the flange and leaves {missing}% of the "
                            "pipe open. Run the whole pipe into a closed part of the machine"))
    elif record.ground and not turned:
        why = ("it meets no wall" if not reaches else
               f"{row['open_pct']}% of the pipe has no machine behind it" if row["open_pct"] > OPEN_MAX else
               f"{row['thin_pct']}% of the pipe's end meets less than {WALL_DEPTH} tile of machine"
               if row["thin_pct"] >= THIN_MAX else None)
        bend = (f"its turn into the ground is only {row['ground']:.0%} as big as the pipe" if 0 < row["ground"] < GROUND_MIN
                else "it never turns down into the ground")
        if why:
            out.append(("path", f"the pipe goes nowhere: {bend}, and {why}. Turn it down into the ground at its full "
                                "size, or run it into a closed part of the machine"))
    elif not record.ground:
        if reaches and thin >= THIN_MAX:
            out.append(("path", f"the wall is too thin, or its back is open: {row['thin_pct']}% of the pipe's end meets "
                                f"less than {WALL_DEPTH} tile of machine with open space behind it. Close the space "
                                "behind the wall, deepen the casting there, or take the pipe to a part that is closed"))
    if not turned and row["short_px"] > 1:
        out.append(("gap", f"there is a gap between the cover and the building: {row['short_px']} px of open space. "
                            "Run the cover on until it touches the wall"))
    if not turned:
        if not reaches:
            out.append(("backing", f"only {row['lands']} of the {RIM} points round the cover's end meet the building. "
                                   "Give the pipe a wall as big as itself, or run the cover on into one"))
        elif row["open_pct"] > OPEN_MAX or (not row["hidden"] and row["hang"] > HANG_MAX):
            past = f" and its end hangs {row['hang']} tile past the wall's edge" if row["hang"] else ""
            out.append(("backing", f"the pipe is bigger than the wall it meets: {row['open_pct']}% of it has no machine "
                                   f"behind it{past}. Widen or raise the wall, or shape the cover so all of its end "
                                   "lands on it"))
    if not row["hidden"] and record.edge != "north" and row["in_view"] >= RIM_SHARE and row["seen_px"] < SEEN_MIN:
        out.append(("show", f"only {row['seen_px']} px of the cover show between the pipe's flange and the building, so "
                            "the pipe's own flange hides the joint. Set the wall back or add a neck, saddle or flange "
                            "that shows"))
    return out


def explains_gap(record: Connection, row: dict, *, side_only: bool = False) -> bool:
    """Ground beside a narrow neck is harmless only if its whole rim meets the wall.
    Even behind a hood, check the wall as we would if the joint were in sight."""
    if row.get("fails") or row.get("by_eye") or row.get("narrowest") is None:
        return False
    bend = row.get("bent") and row["lands"] >= RIM_SHARE
    beside = side_only and row["lands"] == RIM and row["short_px"] == 0
    return (bend or beside) and not _faults(record, {**row, "hidden": False})


def exceptions(declared, records) -> tuple[dict, list[str]]:
    """The `cover_exceptions` of a review declaration by place, and what is wrong with them."""
    from . import owner_tag
    found, problems = {}, []
    if declared is not None and not isinstance(declared, dict):
        return {}, ['connections.cover_exceptions maps a place key to {"checks": [..], "reason": ".. '
                    '[owner YYYY-MM-DD]"}']
    fluid = {r.key for r in records if r.kind == "fluid"}
    for key, entry in (declared or {}).items():
        if (key not in fluid or not isinstance(entry, dict) or set(entry) != {"checks", "reason"}
                or not isinstance(entry["checks"], list) or not entry["checks"]
                or any(k not in CHECKS for k in entry["checks"])
                or len(set(entry["checks"])) != len(entry["checks"]) or not isinstance(entry["reason"], str)):
            problems.append(f"cover_exceptions {key}: names a fluid place and gives checks from {', '.join(CHECKS)} "
                            "and a reason ending [owner YYYY-MM-DD]")
        elif (wrong := owner_tag.problem(entry["reason"])):
            problems.append(f"cover_exceptions {key}: {wrong}")
        else:
            found[key] = entry
    return found, problems


def _load(spec, records, covers, root) -> None:
    """Puts a project's covers in the open scene, as `check` takes them."""
    import bpy
    if covers is None:
        return
    if covers == "fitting":
        scene = bpy.context.scene
        body = connections.body_solids(scene)
        for r in records:
            if r.host and not _objects(r, scene):
                reached = [d for d in connections.body_clearance(spec, r, body, r.host)["host_reach"] if d is not None]
                connections.fitting(spec, r, max([0.6, *reached]) + 0.08)
        return
    import importlib.util
    import sys
    path = Path(root or ".", covers).resolve()
    if not path.is_file():
        raise ValueError(f"no file {path}")
    found = importlib.util.spec_from_file_location("forge_project_covers", path)
    module = importlib.util.module_from_spec(found)
    sys.path.insert(0, str(path.parent))
    try:
        found.loader.exec_module(module)
        if not hasattr(module, "build_covers"):
            raise ValueError(f"{path} has no build_covers(spec, records)")
        module.build_covers(spec, records)
    finally:
        sys.path.remove(str(path.parent))


def _objects(record: Connection, scene, excluded=None) -> list:
    """A socket may finish a cover, but cannot replace one."""
    cover, socket = [], []
    for ob, reason in connections.mesh_visibility(scene, joined=True):
        nozzle = ob.name in record.socket
        if not nozzle and (ob.get(KEY) != record.key or ob.get(KIND) != "fluid" or ob.get(PART) == SHAFT):
            continue
        if reason:
            if excluded is not None:
                excluded.append(f"{ob.name}: {reason}")
        else:
            (socket if nozzle else cover).append(ob)
    return cover and cover + socket


def check(spec, records, covers=None, root=None, accept=None) -> dict:
    """Checks every fluid cover of the open model. `covers` is how the project hands them in
    (`review.json` `connections.covers`): None when the model holds them, "fitting" for Forge's own at
    every place with a host, or a .py under `root` whose `build_covers(spec, records)` makes them. Each
    cover object carries `KEY` and `KIND`. `accept` is the declaration's `cover_exceptions`; an entry a
    cover no longer needs is a problem, so it cannot outlast its cause.

    The building is listed before the covers are made, and everything made is removed or hidden again. Returns
    {"places": {key: row}, "problems": [..], "accepted": [..], "by_eye": [keys]}; empty problems means
    every cover passes but those in `by_eye`, which need a person to check the path or width."""
    import bpy
    import traceback
    scene = bpy.context.scene
    fluid = [r for r in records if r.kind == "fluid"]
    before = {o.session_uid: o.hide_render for o in bpy.data.objects}
    try:
        # A cover script can also move or reshape the wall. Keep its original triangles.
        bpy.context.view_layer.update()
        standing = {o.session_uid: (v, t) for o, v, t in _soup(connections.drawn(scene))}
        _load(spec, fluid, covers, root)
        bpy.context.view_layer.update()
        return _judge(spec, records, fluid, scene, standing, accept)
    except Exception as error:  # a project's script may raise anything, and a review reports it with the rest
        traceback.print_exc()
        return {"places": {}, "accepted": [], "by_eye": [],
                "problems": [f"the pipe covers could not be checked: {type(error).__name__}: {error}"]}
    finally:
        for o in list(bpy.data.objects):
            if o.session_uid in before:
                o.hide_render = before[o.session_uid]
            else:
                bpy.data.objects.remove(o)


def _judge(spec, records, fluid, scene, standing, accept) -> dict:
    import numpy as np
    allowed, problems = exceptions(accept, records)
    excluded = {r.key: [] for r in fluid}
    rows, accepted, found = {}, [], {r.key: _objects(r, scene, excluded[r.key]) for r in fluid}
    held = {o.session_uid for objects in found.values() for o in objects}
    stray = sorted(o.name for o in connections.drawn(scene) if o.session_uid not in standing and o.session_uid not in held)
    if stray:
        problems.append(f"the covers script drew parts with no place: {', '.join(stray[:8])}. Tag each one with "
                        f'`{KEY}` = its place and `{KIND}` = "fluid", or it would count as the building')
    # Skip flat smoke cards and sheets on the ground.
    solids = [(v, t) for uid, (v, t) in standing.items() if uid not in held and len(t) > 2 and v[:, 2].max() > 0.03]
    meshes = {key: [(v, t) for _, v, t in _soup(objects)] for key, objects in found.items()}
    joined = {key: _join(soup) for key, soup in meshes.items() if soup}
    if joined and not solids:
        return {"places": {}, "problems": [*problems, "the body render draws no solid for a cover to meet"],
                "accepted": [], "by_eye": []}
    machines = [_Machine(solids, list(joined.values()), COVER_CELL * k / 3) for k in range(3)] if joined else []
    missing = []
    for r in fluid:
        if r.key in joined:
            face, out = (np.array(q) for q in anchor(spec, r))
            brick = r.masonry and _is_brick(found[r.key], face, out)
            v, t = joined[r.key] if brick else _connected(*joined[r.key], face)
            rows[r.key] = _middle([_measure(spec, r, machine, v, t, brick) for machine in machines])
            row = rows[r.key]
            if not brick and "lands" in row and row["narrowest"] is None:
                row.update(by_eye=True, eye_reason="Could not follow the neck well enough to measure its width")
            faults = _faults(r, row)
            if unchecked := rows[r.key].get("unchecked"):
                problems.append(f"{r.key}: {', '.join(unchecked)} not checked because the pipe could not be followed")
        elif excluded[r.key]:
            rows[r.key], faults = {"excluded": True}, []
        else:
            rows[r.key], faults = {"missing": True}, [("missing", "no cover")]
        if excluded[r.key]:
            faults.append(("visibility", ", ".join(excluded[r.key])))
        entry = allowed.get(r.key, {"checks": ()})
        for kind, says in faults:
            if kind in entry["checks"]:
                accepted.append(f"{r.key} {kind}: {says} (accepted: {entry['reason']})")
            elif kind == "missing":
                missing.append(r.key)
            else:
                problems.append(f"{r.key} {kind}: {says}")
        spare = sorted(set(entry["checks"]) - {kind for kind, _ in faults})
        if spare:
            problems.append(f"{r.key}: cover_exceptions accepts {', '.join(spare)}, which passes now; remove it")
        rows[r.key]["fails"] = sorted({kind for kind, _ in faults})
    if missing:
        fitting = ' or "fitting"' if all(r.host for r in fluid if r.key in missing) else ""
        problems.insert(0, f"no pipe cover given at {', '.join(missing)}. Set review.json connections.covers to "
                           f"a .py with build_covers(spec, records){fitting}, or tag the saved meshes with "
                           f'{KEY} = the place key and {KIND} = "fluid"')
    return {"places": rows, "problems": problems, "accepted": accepted,
            "by_eye": [key for key, row in rows.items() if row.get("by_eye")]}

"""Ironwork: grates, straps, bands, rivets, hinges.

Sooted iron is the dark value that makes warm stone read. Use it sparingly and *purposefully* -- a band that wraps a building
while holding nothing reads as a strap around nothing and was a real mistake on
a stone igniter. Every piece of iron should be doing a job you can name.

Each helper takes `tag=(material, form)` and tags what it builds (`tags`). The
construction check holds every strap and band to two non-fastener solids it touches.
"""

from __future__ import annotations

from math import cos, sin, tau

from .. import bm
from . import tags


def grate(x0: float, x1: float, y: float, z: float, h: float, *, bars: int = 5,
          bar_w: float = 0.024, depth: float = 0.04, round: float = 0.007,
          name="GrateBar", collection=None, tag=None):
    """Vertical bars across an opening."""
    out = []
    span = x1 - x0
    for i in range(bars):
        bx = x0 + span * (i + 0.5) / bars
        out.append(bm.brick(bar_w, depth, h, centre=(bx, y, z), round=round,
                            name=f"{name}{i}", collection=collection))
    return tags.write(out, tag, role="bar", dims={"bar_w": bar_w})


def strap(length: float, *, centre, yaw: float = 0.0, w: float | None = None,
          t: float | None = None, round: float = 0.008, name="Strap",
          collection=None, tag=None):
    """A flat iron strap. Give it something to hold: two solids, or the check fails it."""
    w = tags.size(tag, "strap_w", w, 0.055)
    t = tags.size(tag, "strap_t", t, 0.028)
    ob = bm.box(length, w, t, centre=centre, name=name, collection=collection,
                bevel=round, bevel_segments=2, bevel_profile=0.7, yaw=yaw)
    return tags.write([ob], tag, role="strap", dims={"strap_w": w, "strap_t": t})[0]


def band(radius: float, z: float, *, h: float | None = None, t: float | None = None,
         segments: int = 40, name="Band", collection=None, tag=None):
    """A hoop round a round thing -- a flue, a barrel, a vessel."""
    h = tags.size(tag, "band_h", h, 0.055)
    t = tags.size(tag, "band_t", t, 0.03)
    ob = bm.tube(radius + t, radius, h, z=z, segments=segments, name=name,
                 collection=collection)
    return tags.write([ob], tag, role="band",
                      dims={"band_h": h, "band_t": t, "host_r": radius})[0]


def bolt_ring(radius: float, z: float, *, count: int | None = None, r: float | None = None,
              h: float = 0.014, name="Bolt", collection=None, tag=None,
              host_r: float | None = None):
    """Bolt heads round a flange or band, one group named `name`.

    `host_r` is the radius of the pipe or vessel the flange belongs to; the cast-iron
    rules size the ring from it (8 bolts under r 0.12, else 12)."""
    dims = {"host_r": host_r}
    count = int(tags.size(tag, "bolt_count", count, 8, dims=dims))
    r = tags.size(tag, "bolt_r", r, 0.022)
    tags.enforce_group(name, tag, "bolt", count, dims=dims)
    out = []
    for i in range(count):
        a = tau * i / count
        out.append(bm.rivet(r, h, at=(radius * cos(a), radius * sin(a), z),
                            name=f"{name}{i}", collection=collection))
    return tags.write(out, tag, role="fastener", kind="bolt", group=name,
                      dims={"bolt_r": r, "bolt_h": h, "host_r": host_r})


def hinge(at, *, length: float = 0.22, w: float = 0.05, t: float = 0.025,
          yaw: float = 0.0, name="Hinge", collection=None, tag=None):
    """A strap hinge -- reads as "this opens" at very small sizes."""
    x, y, z = at
    plate = bm.box(length, w, t, centre=(x, y, z), name=name,
                   collection=collection, bevel=0.008, bevel_segments=2,
                   bevel_profile=0.7, yaw=yaw)
    return tags.write([plate], tag, role="hinge", dims={"hinge_w": w, "hinge_t": t})[0]


# ---------------------------------------------------------------- sheet and grating kit
#
# The three builders below share one placement convention. Each part is built in its own local
# frame and then baked into the vertices by `_place`, as `bm.box` bakes `yaw`, so every object
# keeps its origin at the world origin and Object-coordinate materials stay world-aligned. Every
# arris is bevelled at `BEVEL` (0.03 tile, about one pixel at 32 px per tile) or as near as a
# thin member allows, and members overlap rather than abut.

BEVEL = 0.03
"""The chunky tile-scale arris every kit part defaults to."""


def _bev(bevel: float, *dims: float) -> float:
    """`bevel`, capped below half the thinnest dimension so opposite arrises never cross."""
    return min(bevel, 0.45 * min(dims))


def _place(obs, at, yaw: float):
    """Bake translation `at` and rotation `yaw` about Z into each object's mesh. Returns `obs`."""
    from mathutils import Matrix

    m = Matrix.Translation(at) @ Matrix.Rotation(yaw, 4, "Z")
    for ob in obs:
        ob.data.transform(m)
        ob.data.update()
    return obs


def _ring(x0: float, x1: float, z0: float, z1: float, border: float, y0: float, y1: float, *,
          bevel: float, name: str, collection):
    """A rectangular picture-frame ring standing in XZ, `border` wide, from y0 to y1, as ONE
    closed mesh: four bars as separate boxes would leave coplanar faces at every corner."""
    import bmesh

    me = bmesh.new()
    rects = []
    for y in (y0, y1):
        for inset in (0.0, border):
            rects.append([me.verts.new(p) for p in (
                (x0 + inset, y, z0 + inset), (x1 - inset, y, z0 + inset),
                (x1 - inset, y, z1 - inset), (x0 + inset, y, z1 - inset))])
    fo, fi, bo, bi = rects
    for i in range(4):
        j = (i + 1) % 4
        me.faces.new((fo[i], fo[j], fi[j], fi[i]))      # front ring
        me.faces.new((bo[j], bo[i], bi[i], bi[j]))      # back ring
        me.faces.new((fo[j], fo[i], bo[i], bo[j]))      # outer side
        me.faces.new((fi[i], fi[j], bi[j], bi[i]))      # inner reveal
    me.normal_update()
    bmesh.ops.recalc_face_normals(me, faces=me.faces)
    b = _bev(bevel, border, abs(y1 - y0))
    if b > 0:
        bmesh.ops.bevel(me, geom=list(me.verts) + list(me.edges), offset=b, segments=2,
                        profile=0.6, affect="EDGES")
    return bm.emit(me, name, collection)


def _dome(r: float, h: float, matrix, *, name: str, collection):
    """One domed bolt head, its base on the local XY plane, placed by `matrix`."""
    ob = bm.revolve([(0.0, h), (r * 0.7, h * 0.92), (r, h * 0.5), (r, -0.004)],
                    segments=12, name=name, collection=collection)
    ob.data.transform(matrix)
    ob.data.update()
    return ob


def framed_panel(w: float, h: float, *, at=(0.0, 0.0, 0.0), yaw: float = 0.0,
                 border: float = 0.09, proud: float = 0.04, recess: float = 0.035,
                 embed: float = 0.04, cells=(1, 1), bolts: bool = True,
                 bolt_r: float | None = None, bevel: float = BEVEL, name="FramedPanel",
                 collection=None, tag=None):
    """A recessed sheet inside a proud bevelled border frame, standing on a wall face.

    The answer to a flat span wider than about 0.25 tile: at 32 px per tile a plain face that
    size is one flat tone, while a frame gives it a lit top rail, a shadowed reveal and a
    recessed field. `at` is the bottom centre on the host face; the panel rises `h` in Z, spans
    `w` in X and faces -Y before `yaw` turns it. The sheet stands `proud` off the host, the frame
    `recess` further, and both sink `embed` into the host so nothing floats. `cells=(nx, nz)`
    splits the field with mullions for wide panels; `bolts` puts a domed bolt at each outer
    corner. Returns `[frame, *mullions, sheet, *bolts]`, tagged `frame`, `mullion`, `panel` and
    `fastener`.
    """
    from math import pi

    from mathutils import Matrix

    nx, nz = (int(c) for c in cells)
    if nx < 1 or nz < 1:
        raise ValueError(f"cells {cells!r} must be at least (1, 1)")
    if w <= 2.0 * border + 0.04 or h <= 2.0 * border + 0.04:
        raise ValueError(f"a {w} x {h} panel leaves no field inside a {border} border")
    y_front = -(proud + recess)
    frame = _ring(-w / 2.0, w / 2.0, 0.0, h, border, y_front, embed, bevel=bevel,
                  name=f"{name}Frame", collection=collection)
    mullions = []
    mull_w, mull_front = 0.7 * border, y_front + 0.01
    mull_d = embed - 0.005 - mull_front
    mull_y = mull_front + mull_d / 2.0
    for i in range(1, nx):
        x = -w / 2.0 + border + (w - 2.0 * border) * i / nx
        mullions.append(bm.box(mull_w, mull_d, h - border, centre=(x, mull_y, border / 2.0),
                               bevel=_bev(bevel, mull_w, mull_d), name=f"{name}Mullion",
                               collection=collection))
    for k in range(1, nz):
        z = border + (h - 2.0 * border) * k / nz
        mullions.append(bm.box(w - border, mull_d, mull_w, centre=(0.0, mull_y, z - mull_w / 2.0),
                               bevel=_bev(bevel, mull_w, mull_d), name=f"{name}Mullion",
                               collection=collection))
    sheet_d = proud + embed - 0.005
    sheet = bm.box(w - border, sheet_d, h - border,
                   centre=(0.0, -proud + sheet_d / 2.0, border / 2.0),
                   bevel=_bev(bevel, sheet_d), name=f"{name}Sheet", collection=collection)
    heads = []
    if bolts:
        r = tags.size(tag, "bolt_r", bolt_r, max(0.026, 0.3 * border))
        tags.enforce_group(f"{name}Bolts", tag, "bolt", 4)
        for i, (sx, top) in enumerate(((-1, False), (1, False), (1, True), (-1, True))):
            x = sx * (w / 2.0 - border / 2.0)
            z = h - border / 2.0 if top else border / 2.0
            m = Matrix.Translation((x, y_front, z)) @ Matrix.Rotation(pi / 2.0, 4, "X")
            heads.append(_dome(r, 0.6 * r, m, name=f"{name}Bolt{i}", collection=collection))
        tags.write(heads, tag, role="fastener", kind="bolt", group=f"{name}Bolts",
                   dims={"bolt_r": r, "bolt_h": 0.6 * r})
    _place([frame, *mullions, sheet, *heads], at, yaw)
    tags.write([frame], tag, role="frame", dims={"frame_w": border})
    tags.write(mullions, tag, role="mullion", dims={"frame_w": mull_w})
    tags.write([sheet], tag, role="panel", dims={"panel_t": sheet_d})
    return [frame, *mullions, sheet, *heads]


def vent_louver(w: float, h: float, *, at=(0.0, 0.0, 0.0), yaw: float = 0.0,
                border: float = 0.08, pitch: float = 0.12, slat_t: float = 0.07,
                angle_deg: float = 38.0, depth: float = 0.14, embed: float = 0.05,
                bevel: float = BEVEL, name="Louver", collection=None, tag=None):
    """A framed opening closed by angled slats, front edges down, on a wall face.

    Sized for 32 px per tile: a slat at the default 0.12 pitch is about 4 px, a lit top edge
    over a shadow band, which is the read of a vent; slats much thinner merge into a flat grey
    face. Each slat's chord is wider than the pitch so the slats overlap in view and no gap
    shows through. A dark throat plate closes the back, so the host needs no hole. `at` is the
    bottom centre on the host face; the frame faces -Y before `yaw` and projects `depth` from it.
    Returns `[frame, throat, *slats]`, tagged `frame`, `panel` and `slat`.
    """
    from math import radians, sin

    from mathutils import Matrix

    if w <= 2.0 * border + 0.1 or h <= 2.0 * border + 2.0 * slat_t:
        raise ValueError(f"a {w} x {h} louver leaves no room for slats inside a {border} border")
    frame = _ring(-w / 2.0, w / 2.0, 0.0, h, border, -depth, embed, bevel=bevel,
                  name=f"{name}Frame", collection=collection)
    throat_d = 0.07
    throat = bm.box(w - border, throat_d, h - border,
                    centre=(0.0, embed - 0.005 - throat_d / 2.0, border / 2.0),
                    bevel=_bev(bevel, throat_d), name=f"{name}Throat", collection=collection)
    inner_h = h - 2.0 * border
    count = max(2, int(inner_h / pitch))
    step = inner_h / count
    a = radians(angle_deg)
    chord = min(1.3 * step / max(sin(a), 0.2), depth + embed - throat_d - 0.01)
    length = w - 2.0 * border + 0.06
    y_mid = (-depth + embed - throat_d) / 2.0
    slats = []
    for i in range(count):
        ob = bm.box(length, chord, slat_t, centre=(0.0, 0.0, -slat_t / 2.0),
                    bevel=_bev(bevel, slat_t, chord), name=f"{name}Slat{i}",
                    collection=collection)
        z = border + step * (i + 0.5)
        ob.data.transform(Matrix.Translation((0.0, y_mid, z)) @ Matrix.Rotation(a, 4, "X"))
        slats.append(ob)
    _place([frame, throat, *slats], at, yaw)
    tags.write([frame], tag, role="frame", dims={"frame_w": border})
    tags.write([throat], tag, role="panel", dims={"panel_t": throat_d})
    tags.write(slats, tag, role="slat", dims={"slat_t": slat_t, "slat_w": chord,
                                              "pitch": step, "angle": angle_deg})
    return [frame, throat, *slats]


def walkway_grate(length: float, width: float, *, at=(0.0, 0.0, 0.0), along: str = "X",
                  pitch: float = 0.14, bar_w: float = 0.07, bar_h: float = 0.08,
                  kerb_t: float = 0.075, kerb_h: float = 0.1, rails: int | None = None,
                  bevel: float = BEVEL, name="Walkway", collection=None, tag=None):
    """A horizontal catwalk grating: side kerbs, end bars and cross bars over bearing rails.

    The deck of a raised platform or gantry, never a floor under a building
    (`model-buildings.md` forbids a floor slab or plinth): give it legs, brackets or a wall
    to stand on. `at` is the centre of the deck top; it runs `length` along `along` ("X" or
    "Y") and spans `width` across. Cross bars at `pitch` leave gaps about 2 px wide at 32 px per
    tile, so the deck reads as open grating; the kerbs stand `kerb_h` above it. `rails` bearing
    bars run the length under the cross bars (1 under 0.6 tile wide, else 2). Returns
    `[*kerbs, *ends, *rails, *bars]`, tagged `kerb`, `bar` and `rail`.
    """
    if along not in ("X", "Y"):
        raise ValueError(f"along is 'X' or 'Y', not {along!r}")
    if width <= 2.0 * kerb_t + bar_w or length <= 2.0 * bar_w + pitch:
        raise ValueError(f"a {length} x {width} walkway is too small for its kerbs and bars")
    rails = (1 if width < 0.6 else 2) if rails is None else int(rails)
    under = bar_h + 0.03
    kerbs = [bm.box(length, kerb_t, under + kerb_h,
                    centre=(0.0, s * (width - kerb_t) / 2.0, -under),
                    bevel=_bev(bevel, kerb_t), name=f"{name}Kerb", collection=collection)
             for s in (-1, 1)]
    inner = width - 2.0 * kerb_t + 0.04
    ends = [bm.box(bar_w, inner, bar_h, centre=(s * (length - bar_w - 0.01) / 2.0, 0.0, -bar_h),
                   bevel=_bev(bevel, bar_w, bar_h), name=f"{name}End", collection=collection)
            for s in (-1, 1)]
    rail_objs = []
    for k in range(rails):
        y = -width / 2.0 + kerb_t + (width - 2.0 * kerb_t) * (k + 1) / (rails + 1)
        rail_objs.append(bm.box(length - 2.0 * bar_w, bar_w, bar_h,
                                centre=(0.0, y, -bar_h - 0.025),
                                bevel=_bev(bevel, bar_w, bar_h), name=f"{name}Rail",
                                collection=collection))
    span = length - 2.0 * bar_w - 0.02
    count = max(1, int(span / pitch))
    bars = []
    for i in range(count):
        x = -span / 2.0 + span * (i + 0.5) / count
        bars.append(bm.box(bar_w, inner, bar_h - 0.008, centre=(x, 0.0, -bar_h + 0.004),
                           bevel=_bev(bevel, bar_w, bar_h - 0.008), name=f"{name}Bar{i}",
                           collection=collection))
    obs = [*kerbs, *ends, *rail_objs, *bars]
    _place(obs, at, 0.0 if along == "X" else 1.5707963267948966)
    tags.write(kerbs, tag, role="kerb", dims={"kerb_t": kerb_t, "kerb_h": kerb_h})
    tags.write(ends + bars, tag, role="bar", dims={"bar_w": bar_w, "bar_h": bar_h,
                                                   "pitch": span / count})
    tags.write(rail_objs, tag, role="rail", dims={"bar_w": bar_w, "bar_h": bar_h})
    return obs

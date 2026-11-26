"""Structural ironwork: placed boxes, raked plates, I-sections, bolts, springs.

The frame trade to masonry's walls and timber's cladding: the members that hold
a machine up and the fastenings that say *bolted together* rather than *fused*.
Promoted from the clockwork crusher's build, where each of these was written
inline on first use per the skill's rule.

Two placement conventions live side by side here, and the split is the point:

* `turned` and the raked plates place by **object transform** -- they exist
  precisely because `bm.box` bakes its centre into the vertices and a later
  `rotation_euler` would swing the part around the world origin.
* `spiral_ribbon` and the `rake_in_mesh` pair work in **mesh space**, baking
  placement into the vertices, so Object-coordinate procedural materials stay
  world-aligned and the pattern does not swim when the part moves.

Like `masonry`, bpy/bmesh imports stay *inside* the function bodies so the
module imports under system Python. Bolts and I-sections take `tag=(material, form)` and tag what
they build (`tags`).
"""

from __future__ import annotations

from math import atan2, cos, hypot, sin, tau

from . import tags


def collection(name: str) -> str:
    """Get-or-create a named scene collection, returning its name.

    Semantic collections (`IRON_FRAME`, `FASTENERS`, ...) are what make a build
    editable later instead of a mesh soup; builds create theirs up front with
    this and pass the names down. Same behaviour as the private
    `bm._collection`, exposed as a name so it can be handed straight to the
    `collection=` keyword every generator takes.
    """
    import bpy

    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c.name


def _put(ob, material, smooth: float | None = None):
    """Assign a material (if given) and auto-smooth. Internal."""
    from .. import bm

    if material is not None:
        bm.set_material(ob, material)
    if smooth is not None:
        bm.shade_auto(ob, smooth)
    return ob


def turned(w, d, h, *, at, rot=(0.0, 0.0, 0.0), name, collection,
           bevel=0.018):
    """A box placed by transform rather than by a baked-in centre.

    `bm.box` bakes `centre` into the vertices and leaves the origin at the
    world origin, so a later `rotation_euler` would swing the part around
    the world origin instead of around itself. Use this for any member that
    needs a real rotation -- a canted strut, a tipped chute wall.
    """
    from .. import bm

    ob = bm.box(w, d, h, centre=(0.0, 0.0, -h / 2.0), name=name,
                bevel=bevel, collection=collection)
    ob.rotation_euler = rot
    ob.location = at
    return ob


def raked_x(w, thickness, p0, p1, *, x=0.0, name, collection, bevel=0.016):
    """A plate spanning two (y, z) points, extruded `w` across X.

    The rotation is derived from the two points, so a plate cannot end up in
    the wrong plane the way a hand-typed euler can. This is the raked hopper
    wall, the sloped apron -- anything that leans in the YZ plane.
    """
    from .. import bm

    (y0, z0), (y1, z1) = p0, p1
    length = hypot(y1 - y0, z1 - z0)
    ob = bm.box(w, length, thickness,
                centre=(0.0, 0.0, -thickness / 2.0), name=name,
                bevel=bevel, collection=collection)
    ob.rotation_euler = (atan2(z1 - z0, y1 - y0), 0.0, 0.0)
    ob.location = (x, (y0 + y1) / 2.0, (z0 + z1) / 2.0)
    return ob


def raked_y(d, thickness, p0, p1, *, y=0.0, name, collection, bevel=0.014):
    """A member spanning two (x, z) points, extruded `d` along Y.

    The XZ counterpart of `raked_x`. Raking braces on an end frame, the legs
    of an A-frame -- the members that break a boxy silhouette with a
    diagonal line.
    """
    from .. import bm

    (x0, z0), (x1, z1) = p0, p1
    length = hypot(x1 - x0, z1 - z0)
    ob = bm.box(length, d, thickness,
                centre=(0.0, 0.0, -thickness / 2.0), name=name,
                bevel=bevel, collection=collection)
    ob.rotation_euler = (0.0, -atan2(z1 - z0, x1 - x0), 0.0)
    ob.location = ((x0 + x1) / 2.0, y, (z0 + z1) / 2.0)
    return ob


def bolt(at, *, axis="Z", r=None, h=0.019, material=None, name="Bolt",
         collection=None, tag=None, group=None, host_r=None):
    """One bolt head -- a domed solid driven into the member it fixes.

    The cheapest way to say *fastened* rather than *placed*, same job as
    `timber.peg` but in iron. Give it the build's fastener collection and
    brass material; with `material=None` it takes whatever the scene default
    is, which is never what a shipped sprite wants. `material` is the Blender
    material; `tag` is the construction `(material, form)`. The check holds every
    bolt to one non-fastener solid it touches.
    """
    from .. import bm

    r = tags.size(tag, "bolt_r", r, 0.028)
    ob = _put(bm.rivet(r, h, at=at, axis=axis, name=name,
                       collection=collection), material)
    return tags.write([ob], tag, role="fastener", kind="bolt", group=group,
                      dims={"bolt_r": r, "bolt_h": h, "host_r": host_r})[0]


def bolt_arc(cx, cz, y, radius, count, *, phase=0.0, r=None, h=0.019,
             material=None, name="CapBolt", collection=None, tag=None, host_r=None):
    """Bolt heads round a circle standing in XZ -- a bearing cap, a flange.

    `metal.bolt_ring` lays them in XY about Z, which is the wrong plane for
    anything on a building's front face; this is the vertical-circle
    counterpart, heads pointing along Y at the camera. The heads are one group
    named `name`; `host_r` is the radius of the pipe the flange belongs to.
    """
    r = tags.size(tag, "bolt_r", r, 0.026)
    tags.enforce_group(name, tag, "bolt", count, dims={"host_r": host_r})
    out = []
    for i in range(count):
        a = phase + tau * i / count
        out.append(bolt((cx + radius * cos(a), y, cz + radius * sin(a)),
                        axis="Y", r=r, h=h, material=material,
                        name=f"{name}{i}", collection=collection, tag=tag,
                        group=name, host_r=host_r))
    return out


def col_i(h, *, at, w=0.19, d=0.17, tf=None, tw=None, name, collection,
          material=None, web_material=None, tag=None):
    """A vertical I-column, built as two flanges and a web.

    The flanges stand normal to **X**, so from the camera they are two
    narrow bright edges with the web face recessed between them. That
    channel is the read. Turned the other way the column presents one flat
    plate and reads as exactly the sheet metal an I-section replaces.

    `material` dresses the flanges, `web_material` the recessed web -- give
    the web the darker iron so the channel drops into shadow.
    """
    from .. import bm

    tf = tags.size(tag, "flange_t", tf, 0.040)
    tw = tags.size(tag, "web_t", tw, 0.036)
    x0, y0, z0 = at
    parts = []
    for sx in (-1, 1):
        parts.append(_put(bm.box(tf, d, h,
                                 centre=(x0 + sx * (w - tf) / 2.0, y0, z0),
                                 name=f"{name}Flange", bevel=0.009,
                                 collection=collection), material, 34.0))
    parts.append(_put(bm.box(w - 2.0 * tf + 0.006, tw, h,
                             centre=(x0, y0, z0), name=f"{name}Web",
                             bevel=0.007, collection=collection),
                      web_material, 34.0))
    tags.write(parts[:2], tag, role="flange", dims={"flange_t": tf})
    tags.write(parts[2:], tag, role="web", dims={"web_t": tw})
    return parts


def rail_i(length, *, at, along="Y", w=0.19, h=0.17, tf=None, tw=None,
           name, collection, material=None, web_material=None, tag=None):
    """A horizontal I-rail. Flanges normal to **Z**, so the top flange is a
    +Z face -- one of the two faces that actually pay at this tilt.

    `along` is "X" or "Y". Same material split as `col_i`: flanges bright,
    web dark, so the section reads as a section and not a slab.
    """
    from .. import bm

    tf = tags.size(tag, "flange_t", tf, 0.042)
    tw = tags.size(tag, "web_t", tw, 0.036)
    x0, y0, z0 = at
    dx, dy = (length, w) if along == "X" else (w, length)
    parts = []
    for sz in (0.0, h - tf):
        parts.append(_put(bm.box(dx, dy, tf, centre=(x0, y0, z0 + sz),
                                 name=f"{name}Flange", bevel=0.010,
                                 collection=collection), material, 34.0))
    wx, wy = (length - 0.01, tw) if along == "X" else (tw, length - 0.01)
    parts.append(_put(bm.box(wx, wy, h - 2.0 * tf + 0.008,
                             centre=(x0, y0, z0 + tf - 0.004),
                             name=f"{name}Web", bevel=0.006,
                             collection=collection), web_material, 34.0))
    tags.write(parts[:2], tag, role="flange", dims={"flange_t": tf})
    tags.write(parts[2:], tag, role="web", dims={"web_t": tw})
    return parts


def spiral_ribbon(*, centre, r0, r1, turns, width, thickness, steps=200,
                  a0=0.0, name, collection):
    """A flat spring ribbon spiralling in the XZ plane, extruded along Y.

    A mainspring, a coiled strap. `bm.loft` sweeps a *circle*, which would
    read as coiled wire; a mainspring is a flat strip and the
    concentric-line look of a wound spring is entirely a property of that
    flat section.

    The centre is baked into the vertices so the object origin stays at the
    world origin -- procedural materials read Object coordinates, and a part
    placed by `location` instead would sample the same patch as every other
    part built at the origin.
    """
    import bmesh

    from .. import bm

    cx, cy, cz = centre
    me = bmesh.new()
    rings = []
    for i in range(steps + 1):
        t = i / steps
        a = a0 + t * tau * turns
        r = r0 + (r1 - r0) * t
        ca, sa = cos(a), sin(a)
        ri, ro = r - thickness / 2.0, r + thickness / 2.0
        quad = []
        for rr, yy in ((ri, -width / 2.0), (ro, -width / 2.0),
                       (ro, width / 2.0), (ri, width / 2.0)):
            quad.append(me.verts.new((cx + rr * ca, cy + yy,
                                      cz + rr * sa)))
        rings.append(quad)
    for lo, hi in zip(rings, rings[1:]):
        for k in range(4):
            j = (k + 1) % 4
            me.faces.new((lo[k], lo[j], hi[j], hi[k]))
    me.faces.new(list(reversed(rings[0])))
    me.faces.new(rings[-1])
    me.normal_update()
    bmesh.ops.recalc_face_normals(me, faces=me.faces)
    return bm.emit(me, name, collection)


def rake_in_mesh(ob, pivot, angle):
    """Rotate a mesh about the world Y through `pivot`, **in mesh space**.

    For raking a part whose centre is baked into its vertices -- a
    `timber.beam`, a `bm.box` -- where a `rotation_euler` would swing it
    around the world origin instead of around itself. Mesh space also keeps
    Object coordinates world-aligned, which is what the procedural grain
    reads -- so the grain still runs along the board's own length after the
    rake.
    """
    px, _, pz = pivot
    ca, sa = cos(angle), sin(angle)
    for v in ob.data.vertices:
        dx, dz = v.co.x - px, v.co.z - pz
        v.co.x = px + dx * ca + dz * sa
        v.co.z = pz - dx * sa + dz * ca


def rake_in_mesh_x(ob, pivot, angle):
    """The YZ counterpart: rotate about the world X through `pivot`.

    Walls that rake in y/z rather than x/z need this one. Same reasoning
    about mesh space, and the same reason it is not a `rotation_euler`.
    """
    _, py, pz = pivot
    ca, sa = cos(angle), sin(angle)
    for v in ob.data.vertices:
        dy, dz = v.co.y - py, v.co.z - pz
        v.co.y = py + dy * ca - dz * sa
        v.co.z = pz + dy * sa + dz * ca

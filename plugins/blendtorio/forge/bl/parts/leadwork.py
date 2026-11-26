"""Leadwork: the wiped joint and the burned bead.

Lead is joined by fusing, not fastening (K7, `construction-lead-joints.md`): pipe to pipe, or pipe
to a cast tail, by a wiped joint, a smooth lathed swelling about 0.15 long standing about 0.035
proud; sheet to sheet and seat to shell by a burned bead along the seam, radius 0.009 to 0.010 and
half sunk into its host. No rivets through lead. At game size a joint reads as a smooth swelling
and a bead as a dark band, never as fastener dots.

Promoted from the copper mixer exchanger's `kettle_parts.wiped_joint` and `beads`, where seven
wiped joints and eight seam beads were first written. That bundle keeps its own copy, because its
approved build stays pinned; this one is the same geometry with the kettle's module state removed.

`wiped_profile` is pure arithmetic, so `tests/test_construction_rules.py` checks it without
Blender. Each helper takes `tag=(material, form)`, normally `("lead", "joint")`, and tags what it
builds.
"""

from __future__ import annotations

from . import tags

JOINT = ("lead", "joint")


def wiped_profile(r: float, length: float = 0.15, swell: float = 0.035):
    """The `(radius, z)` lathe profile of a wiped joint over a pipe of radius `r`.

    Seven stations: the ends tuck 0.004 under the pipe surface so the joint overlaps the pipe
    instead of abutting it, and the swelling eases to `swell` proud at the middle."""
    h = length / 2
    return [(r - 0.004, -h), (r + swell * 0.3, -h * 0.78), (r + swell * 0.85, -h * 0.4),
            (r + swell, 0.0), (r + swell * 0.85, h * 0.4), (r + swell * 0.3, h * 0.78),
            (r - 0.004, h)]


def _frame(origin, axis):
    """A matrix whose Z runs along `axis`, placed at `origin`: `kettle_parts.frame`."""
    from mathutils import Matrix, Vector

    z = Vector(axis).normalized()
    up = Vector((0.0, 0.0, 1.0))
    if abs(z.dot(up)) > 0.98:
        up = Vector((0.0, 1.0, 0.0)) if abs(z.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    x = up.cross(z).normalized()
    y = z.cross(x)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = Vector(origin)
    return m


def wiped_joint(name: str, at, axis, r: float, *, length: float | None = None,
                swell: float | None = None, material=None, collection=None,
                segments: int = 36, tag=JOINT):
    """A plumber's wiped joint: a smooth lead swelling over a lead pipe joint at `at`.

    `axis` is the pipe's direction and `r` its outer radius. `material` is the Blender material."""
    import bmesh

    from .. import bm

    length = tags.size(tag, "wiped_length", length, 0.15)
    swell = tags.size(tag, "wiped_swell", swell, 0.035)
    dims = {"wiped_length": length, "wiped_swell": swell, "host_r": r}
    tags.enforce(tags.record(name, tag, role="joint", dims=dims))
    msh = bmesh.new()
    bm.revolve_into(msh, wiped_profile(r, length, swell), segments=segments,
                    matrix=_frame(at, axis))
    msh.normal_update()
    bmesh.ops.recalc_face_normals(msh, faces=msh.faces)
    ob = bm.emit(msh, name, collection)
    if material is not None:
        ob.data.materials.append(material)
    bm.shade_auto(ob, 60.0)
    return tags.write([ob], tag, role="joint", dims=dims)[0]


def beads(name: str, runs, r: float | None = None, *, material=None, collection=None,
          closed: bool = False, tag=JOINT):
    """A burned lead bead along one or more runs of points: one curve object.

    Sink the runs half a bead into the host; break a run where another part crosses it."""
    import bpy

    from .. import bm

    r = tags.size(tag, "bead_r", r, 0.0095)
    dims = {"bead_r": r}
    tags.enforce(tags.record(name, tag, role="bead", dims=dims))
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.resolution_u = '3D', r, 4, 2
    cu.use_fill_caps = True
    for pts in runs:
        sp = cu.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        for pt, p in zip(sp.points, pts):
            pt.co = (*p, 1.0)
        sp.use_cyclic_u = closed
    ob = bpy.data.objects.new(name, cu)
    target = bm._collection(collection) if collection else bpy.context.scene.collection
    target.objects.link(ob)
    if material is not None:
        cu.materials.append(material)
    return tags.write([ob], tag, role="bead", dims=dims)[0]

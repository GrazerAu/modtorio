"""Mesh integrity, loop closure and the floating probe, in one Blender run.

    blender -b -P scripts/integrity.py -- --build my_building

Three verification checks that had no script: they were written ad hoc,
revision after revision, which is how the trap in each of them gets
re-stepped-in. Each trap is guarded here once.

**Loop closure is KD-tree nearest-vertex, never a per-index diff.** A part on a
fractional turn lands the same *shape* on different vertex indices, so an
index-wise comparison screams about a bolt ring that is pixel-identical. The
whole-scene cloud is the verdict; per collection is the diagnostic; per object
is noise.

**Mesh integrity is the only gate that sees a generator bug** -- it is what
caught `spur_gear(bore=...)` capping the hole it was asked to make.

**The floating probe fires from an object's genuinely lowest vertices**, never
from its bbox footprint at z_min: a raked board's footprint is mostly air under
the high end, so a footprint probe reports every board in a building as
floating. Self-hits are skipped, or a ray re-enters the part it started on.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from collections import defaultdict

import bpy
import bmesh
from mathutils import Vector
from mathutils.kdtree import KDTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from forge import entities, loop_seam  # noqa: E402


def _world_verts(dg, ob):
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    m = ev.matrix_world
    out = [m @ v.co for v in me.vertices]
    ev.to_mesh_clear()
    return out


def _collection_of(ob):
    for col in ob.users_collection:
        return col.name
    return "<none>"


def loop_closure(spec):
    """The base pass's loop seam: the scene frames of output frame 0 and of the frame after the
    last (`loop_seam.pass_frames`), which differ from 0 and `frames` when the build folds its
    source range."""
    first, after_last = loop_seam.pass_frames(spec, "base") or (0, spec.frames)
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    snap = {}
    for f in (first, after_last):
        scene.frame_set(f)
        dg.update()
        cloud, owner = [], []
        for ob in bpy.data.objects:
            if ob.type != "MESH":
                continue
            vs = _world_verts(dg, ob)
            cloud += vs
            owner += [_collection_of(ob)] * len(vs)
        snap[f] = (cloud, owner)

    a, owner_a = snap[first]
    b, _ = snap[after_last]
    tree = KDTree(len(b))
    for i, v in enumerate(b):
        tree.insert(v, i)
    tree.balance()

    per_col = defaultdict(float)
    worst = 0.0
    for v, col in zip(a, owner_a):
        _co, _i, d = tree.find(v)
        worst = max(worst, d)
        per_col[col] = max(per_col[col], d)

    px = float(spec.projection.ppt)              # the build's render pixels per tile
    print(f"[integrity] loop closure, KD-tree nearest vertex, scene frame "
          f"{first} vs {after_last}, {len(a)} verts")
    print(f"[integrity]   WHOLE SCENE  {worst * px:.4f} px  ({worst:.6f} tiles)")
    for col in sorted(per_col, key=lambda k: -per_col[k]):
        print(f"[integrity]     {col:18s} {per_col[col] * px:8.4f} px")
    return worst * px


def mesh_integrity():
    dg = bpy.context.evaluated_depsgraph_get()
    totals = dict(zero_area=0, dup_vert=0, non_manifold=0, loose=0)
    bad = []
    n = 0
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        n += 1
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        bm = bmesh.new()
        bm.from_mesh(me)
        za = sum(1 for f in bm.faces if f.calc_area() < 1e-12)
        dv = sum(1 for f in bm.faces
                 if len({v.index for v in f.verts}) != len(f.verts))
        nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
        lo = sum(1 for v in bm.verts if not v.link_edges)
        bm.free()
        ev.to_mesh_clear()
        if za or dv or nm or lo:
            bad.append((ob.name, za, dv, nm, lo))
        totals["zero_area"] += za
        totals["dup_vert"] += dv
        totals["non_manifold"] += nm
        totals["loose"] += lo
    print(f"[integrity] mesh integrity: {n} meshes, "
          f"{totals['zero_area']} zero-area faces, "
          f"{totals['dup_vert']} duplicate-vertex faces, "
          f"{totals['non_manifold']} non-manifold edges, "
          f"{totals['loose']} loose vertices")
    for name, za, dv, nm, lo in bad[:20]:
        print(f"[integrity]   {name}: za {za} dup {dv} nm {nm} loose {lo}")
    return sum(totals.values())


def floating(limit=0.02):
    dg = bpy.context.evaluated_depsgraph_get()
    scene = bpy.context.scene
    flagged = []
    n = 0
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        n += 1
        vs = _world_verts(dg, ob)
        if not vs:
            continue
        z0 = min(v.z for v in vs)
        feet = [v for v in vs if v.z < z0 + 0.012]
        if not feet:
            continue
        supported = False
        for v in feet:
            if v.z <= 0.004:
                supported = True
                break
            origin = Vector((v.x, v.y, v.z - 0.0015))
            hit, _loc, _nrm, _idx, hit_ob, _m = scene.ray_cast(
                dg, origin, Vector((0.0, 0.0, -1.0)), distance=limit)
            if hit and hit_ob is not None and hit_ob.name != ob.name:
                supported = True
                break
        if not supported:
            flagged.append(ob.name)
    print(f"[integrity] floating probe: {len(flagged)} of {n} meshes have "
          f"nothing within {limit} tiles under their lowest vertices")
    return flagged


def main():
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="integrity")
    ap.add_argument("--build", required=True)
    a = ap.parse_args(tail)

    mod = entities.load(a.build)
    spec = mod.SPEC
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    mod.build(spec)

    bad = mesh_integrity()
    worst = loop_closure(spec)
    flagged = floating()
    print(f"[integrity] SUMMARY: integrity defects {bad}, loop closure "
          f"{worst:.4f} px, floating {len(flagged)}")


if __name__ == "__main__":
    main()

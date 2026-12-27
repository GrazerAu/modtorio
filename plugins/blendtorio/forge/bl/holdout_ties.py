"""Scene side of the holdout-tie check: in each pass, at each of its frames, which drawn
faces lie in a holdout's faces.

The pass's own context (`render._pass`) decides who is drawn and who is held out, so the
check reads the flags the renderer reads: `is_holdout`, `hide_render` after the frame's
keys, `visible_camera`. A pass with no held-out solid in any frame is not a holdout pass.
"""

from __future__ import annotations

import hashlib
import time
from collections import defaultdict

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .. import holdout_ties as ties
from . import render, rig

GEOMETRY = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
SURVEY_COS = 0.9962  # 5 degrees


def _render_collections() -> set[str]:
    """Names of collections the view layer renders."""
    names = set()

    def walk(layer, parent_on):
        on = parent_on and not layer.exclude and not layer.collection.hide_render
        if on:
            names.add(layer.collection.name)
        for child in layer.children:
            walk(child, on)
    walk(bpy.context.view_layer.layer_collection, True)
    return names


def _renders(ob, collections: set[str]) -> bool:
    return (not ob.hide_render and ob.visible_camera
            and any(c.name in collections for c in ob.users_collection))


def _draws_surface(ob) -> bool:
    """False for an object whose every material is volume only: a tie at a volume's
    boundary integrates the same smoke whichever face the ray meets first."""
    materials = [slot.material for slot in ob.material_slots]
    if not materials or any(m is None or not m.use_nodes or m.node_tree is None for m in materials):
        return True
    for m in materials:
        outputs = [n for n in m.node_tree.nodes
                   if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
        if not outputs or any(n.inputs["Surface"].is_linked for n in outputs):
            return True
    return False


class _Shape:
    """One object's evaluated triangles in world space at one frame."""

    __slots__ = ("name", "local", "matrix", "tri", "normal", "area", "face_lo", "face_hi",
                 "lo", "hi", "centre", "reach", "_bvh")

    def __init__(self, name, local, matrix, tri):
        self.name, self.local, self.matrix, self.tri = name, local, matrix, tri
        self.normal, self.area = ties.normals_areas(tri)
        self.face_lo, self.face_hi = tri.min(axis=1), tri.max(axis=1)
        self.lo, self.hi = self.face_lo.min(axis=0), self.face_hi.max(axis=0)
        self.centre = tri.mean(axis=1)
        self.reach = np.linalg.norm(tri - self.centre[:, None], axis=2).max(axis=1)
        self._bvh = None

    def bvh(self) -> BVHTree:
        if self._bvh is None:
            flat = self.tri.reshape(-1, 3)
            self._bvh = BVHTree.FromPolygons(flat.tolist(),
                                             np.arange(len(flat)).reshape(-1, 3).tolist(),
                                             epsilon=0.0)
        return self._bvh


def _shape(ob, depsgraph) -> _Shape | None:
    ev = ob.evaluated_get(depsgraph)
    try:
        me = ev.to_mesh()
    except RuntimeError:
        return None
    if me is None:
        return None
    try:
        me.calc_loop_triangles()
        n_v, n_t = len(me.vertices), len(me.loop_triangles)
        if not n_t:
            return None
        co = np.empty(n_v * 3, np.float32)
        me.vertices.foreach_get("co", co)
        idx = np.empty(n_t * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", idx)
    finally:
        ev.to_mesh_clear()
    m = np.array(ev.matrix_world, np.float64)
    local = hashlib.blake2b(co.tobytes() + idx.tobytes(), digest_size=16).hexdigest()
    world = co.reshape(-1, 3).astype(np.float64) @ m[:3, :3].T + m[:3, 3]
    return _Shape(ob.name, local, m, ties.triangles(world, idx.reshape(-1, 3)))


def _pair_key(a: _Shape, b: _Shape) -> tuple:
    """A pair is measured again only when a shape, the pose between them or the world
    metric changes (`ties.pose_key`)."""
    return a.name, a.local, b.name, b.local, ties.pose_key(a.matrix, b.matrix)


def _box(ob, depsgraph) -> tuple[np.ndarray, np.ndarray]:
    """World bounds of the evaluated object from its bound box, before any mesh is read."""
    ev = ob.evaluated_get(depsgraph)
    m = np.array(ev.matrix_world, np.float64)
    corners = np.array([tuple(c) for c in ev.bound_box], np.float64) @ m[:3, :3].T + m[:3, 3]
    return corners.min(axis=0), corners.max(axis=0)


def _tied(a: _Shape, b: _Shape, radius: float, gaps: list | None) -> np.ndarray:
    """Per face of `a`, how many of its samples tie with `b`. With `gaps`, also append each
    sample's separation from the nearest face of `b` it projects into within `radius`
    whose normal is within 5 degrees of its own, for the survey."""
    counts = np.zeros(len(a.tri), np.int64)
    faces = np.nonzero(ties.near_box(a.face_lo, a.face_hi, b.lo, b.hi, radius)
                       & (a.area > ties.MIN_AREA))[0]
    if not len(faces):
        return counts
    tree = b.bvh()
    tri, centre, reach = a.tri[faces], a.centre[faces], a.reach[faces] + radius
    # One query per grid cell, then one per face, rules out what nothing of `b` comes near.
    middle, cover, inverse = ties.cells(centre, reach)
    near = np.array([tree.find_nearest(Vector(m), r)[0] is not None
                     for m, r in zip(middle, cover)])[inverse]
    for row in np.nonzero(near)[0]:
        if tree.find_nearest(Vector(centre[row]), reach[row])[0] is None:
            continue
        face = faces[row]
        normal = a.normal[face]
        for p in ties.samples(tri[row:row + 1])[0]:
            best, tied = None, False
            for co, n, _i, d in tree.find_nearest_range(Vector(p), radius):
                if n is None:
                    continue
                tied = tied or ties.is_tie(p, normal, co, n)
                if gaps is None:
                    if tied:
                        break
                elif ties.is_tie(p, normal, co, n, distance=radius, cos=SURVEY_COS):
                    best = d if best is None else min(best, d)
            counts[face] += tied
            if best is not None:
                gaps.append(best)
    return counts


def holdout_frames(spec, name: str) -> list[float]:
    count = max(spec.frames_for(name), 1)
    return sorted({spec.source_position(i, name) for i in range(count)})


def check_pass(spec, name: str, *, survey: float = 0.0) -> dict:
    """Every drawn-holdout pair of pass `name` over its frames. `survey`, a radius in tiles
    larger than `DISTANCE`, also collects the near-parallel gaps under it."""
    scene = bpy.context.scene
    started = time.time()
    radius = max(survey, ties.DISTANCE)
    pairs = defaultdict(lambda: {"frames": [], "samples": 0, "drawn_cm2": 0.0,
                                 "held_cm2": 0.0, "at": None})
    done: dict = {}
    gaps: list = []
    frames = holdout_frames(spec, name)
    held_any = drawn_any = measured = 0
    with render._pass(name, spec):
        collections = _render_collections()
        for frame in frames:
            scene.frame_set(int(frame), subframe=frame % 1)
            dg = bpy.context.evaluated_depsgraph_get()
            live = [ob for ob in scene.objects
                    if ob.type in GEOMETRY and not ob.name.startswith(rig.PREFIX)
                    and _renders(ob, collections)]
            held = [ob for ob in live if ob.is_holdout]
            drawn = [ob for ob in live if not ob.is_holdout and _draws_surface(ob)]
            held_any = max(held_any, len(held))
            drawn_any = max(drawn_any, len(drawn))
            if not held or not drawn:
                continue
            d_shapes = [x for x in (_shape(ob, dg) for ob in drawn) if x]
            near = []
            for ob in held:
                lo, hi = _box(ob, dg)
                if any(ties.boxes_meet(lo, hi, d.lo, d.hi, radius) for d in d_shapes):
                    near.append(ob)
            h_shapes = [x for x in (_shape(ob, dg) for ob in near) if x]
            for d in d_shapes:
                for h in h_shapes:
                    if not ties.boxes_meet(d.lo, d.hi, h.lo, h.hi, radius):
                        continue
                    key = _pair_key(d, h)
                    if key not in done:
                        measured += 1
                        sink = gaps if survey else None
                        dc = _tied(d, h, radius, sink)
                        hc = _tied(h, d, radius, sink)
                        at = None
                        for shape, c in ((d, dc), (h, hc)):
                            if at is None and c.any():
                                centre = shape.tri[int(np.argmax(c))].mean(axis=0)
                                at = [round(float(v), 4) for v in centre]
                        done[key] = (int(dc.sum() + hc.sum()), ties.tied_area(d.area, dc) * 1e4,
                                     ties.tied_area(h.area, hc) * 1e4, at)
                    n, d_cm2, h_cm2, at = done[key]
                    if n:
                        row = pairs[(d.name, h.name)]
                        row["frames"].append(frame)
                        row["samples"] = max(row["samples"], n)
                        row["drawn_cm2"] = max(row["drawn_cm2"], round(d_cm2, 3))
                        row["held_cm2"] = max(row["held_cm2"], round(h_cm2, 3))
                        row["at"] = row["at"] or at
    found = [{"drawn": k[0], "held": k[1], **v} for k, v in sorted(pairs.items())]
    return {"frames": len(frames), "held_max": held_any, "drawn_max": drawn_any,
            "pairs_measured": measured,
            "holdout_pass": held_any > 0, "ties": found, "verdict": ties.verdict(found),
            "gaps": gaps, "seconds": round(time.time() - started, 1)}

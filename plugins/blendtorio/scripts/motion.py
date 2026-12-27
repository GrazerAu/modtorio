"""What moves in a build, how soon each motion repeats and which could repeat sooner.

    python scripts/forge.py diag motion <build> [--source <candidate.blend>] [--json FILE]

Run it before setting a loop's length or a build's moving groups, and on a finished model whose
sheets are large. It renders nothing and changes nothing. Per view it reports each moving part's
box in tiles from the entity centre (y down), pixels moved per picture, turns, cycle and advice,
then the parts joined into groups by overlap. A part is the outermost parent and what it carries;
loose items that share a name but for a number are one part.

It reads transforms and visibility at every output frame, so a part keyed hidden at the start is
still found. It does not see a mesh that changes shape or a material that changes.
"""

from __future__ import annotations

import argparse
import json
from math import pi
from pathlib import Path
import re
import sys

import bpy
from mathutils import Matrix, kdtree
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import motion  # noqa: E402
from forge.bl import build_views, rig  # noqa: E402
from forge.contract import geometry  # noqa: E402

POINTS = 160
"""Vertices read per object."""
MOVED = 0.05
"""Pixels per picture under which an object counts as still."""
SYMMETRIES = range(2, 61)
"""Repeats per turn tried, up to a 60-tooth gear."""


def _vertices(ob) -> np.ndarray:
    if ob.type != "MESH" or not len(ob.data.vertices):
        return np.array([tuple(corner) for corner in ob.bound_box], np.float32)
    found = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", found)
    return found.reshape(-1, 3)


def _turn(poses: list[np.ndarray]):
    """The turns made over the loop and their axis, `(0.0, None)` when it is not an even turn. The
    usual step counts, so a part keyed to jump back by one tooth still reads as turning."""
    axis, angles = None, []
    for one, two in zip(poses, poses[1:] + poses[:1]):
        quat = Matrix((two @ one.T).tolist()).to_quaternion()
        if quat.angle < 1e-4:
            angles.append(0.0)
            continue
        axis = axis or quat.axis.copy()
        if abs(quat.axis.dot(axis)) < 0.999:
            return 0.0, None
        angles.append(quat.angle * (1 if quat.axis.dot(axis) > 0 else -1))
    usual = float(np.median(angles))
    if axis is None or np.mean(np.abs(np.array(angles) - usual) < 0.01) < 0.8:
        return 0.0, None
    return usual * len(angles) / (2 * pi), axis


def _symmetry(ob, world: np.ndarray, axis) -> int:
    """How many times the object maps onto itself in one turn about `axis` through its origin."""
    points = _vertices(ob) @ world[:3, :3].T
    tree = kdtree.KDTree(len(points))
    for i, point in enumerate(points):
        tree.insert(point, i)
    tree.balance()
    slack = 0.012 * max(np.linalg.norm(points, axis=1).max(), 0.3)
    probe = points[::max(1, len(points) // 600)]
    best = 1
    for count in SYMMETRIES:
        spun = probe @ np.array(Matrix.Rotation(2 * pi / count, 3, axis)).T
        if max(tree.find(point)[2] for point in spun) <= slack:
            best = count
    return best


def _moving_pass(spec) -> str:
    """The pass whose frames the parts move on: a held body's machinery is in `mechanism`."""
    drawn = [name for name in ("base", "mechanism") if name in spec.passes] or list(spec.passes)
    return max(drawn, key=spec.frames_for)


def _parts(spec) -> list[motion.Part]:
    scene = bpy.context.scene
    ppt = spec.projection.ppt
    offset = np.array(geometry(spec, "base").shift_tiles) * ppt
    rig.camera(spec)
    lens = scene.camera
    objects = rig.subject_objects()
    local = {}
    for ob in objects:
        found = _vertices(ob)
        found = found[::max(1, len(found) // POINTS)]
        local[ob.name] = np.c_[found, np.ones(len(found))]
    seen = {ob.name: [] for ob in objects}
    where = {ob.name: [] for ob in objects}
    name = _moving_pass(spec)
    for k in range(spec.frames_for(name)):
        at = spec.source_position(k, name)
        scene.frame_set(int(at), subframe=at % 1)
        graph = bpy.context.evaluated_depsgraph_get()
        view = np.array(lens.evaluated_get(graph).matrix_world.inverted())
        for ob in objects:
            world = np.array(ob.evaluated_get(graph).matrix_world)
            where[ob.name].append(world)
            flat = (local[ob.name] @ (view @ world).T)[:, :2] * (ppt, -ppt) + offset
            seen[ob.name].append(np.full_like(flat, np.nan) if ob.hide_render else flat)
    groups: dict[str, list] = {}
    for ob in objects:
        points = np.stack(seen[ob.name])
        shown = np.isfinite(points[:, 0, 0])
        if not shown.any() or (shown.all() and motion.steps(points).max() < MOVED):
            continue
        top = ob
        while top.parent:
            top = top.parent
        groups.setdefault(re.sub(r"[ ._-]*\d+", "", top.name), []).append(ob)
    parts = []
    for name, members in sorted(groups.items()):
        turns, counts = 0.0, {}
        for ob in members:
            poses = [m[:3, :3] / np.linalg.norm(m[:3, :3], axis=0) for m in where[ob.name]]
            made, axis = _turn(poses)
            if abs(made) >= 0.5:
                turns = max(turns, made, key=abs)
                counts[ob.name] = _symmetry(ob, where[ob.name][0], axis)
        shared = int(np.gcd.reduce(list(counts.values()))) if counts else 1
        odd = next((one for one in counts if len(counts) > 1 and np.gcd.reduce(
            [v for k, v in counts.items() if k != one]) > shared), "")
        points = np.concatenate([np.stack(seen[ob.name]) for ob in members], axis=1)
        parts.append(motion.Part(name, points, turns, shared, odd))
    return parts


def report(spec) -> dict:
    rows = [motion.read(part) for part in _parts(spec)]
    for row in rows:
        row["box"] = [round(v / spec.projection.ppt, 2) for v in row["box"]]
    return {"frames": spec.frames_for(_moving_pass(spec)), "parts": rows, "groups": motion.clusters(rows)}


def show(build: str, key: str, found: dict) -> None:
    print(f"[motion] {build} {key}: {len(found['parts'])} moving part(s) over "
          f"{found['frames']} pictures")
    shaking = [row for row in found["parts"] if row["shakes"]]
    for row in (row for row in found["parts"] if not row["shakes"]):
        turned = (f", {row['turns']:.3g} turn(s), shape repeats {row['symmetry']} per turn"
                  if abs(row["turns"]) >= 0.5 else "")
        print(f"[motion]   {row['name']}: box {row['box']}, {row['typical_px']:.1f} px a picture"
              f"{turned}, cycle {row['cycle']}")
        for line in row["advice"]:
            print(f"[motion]     - {line}")
    if shaking:
        far = max(row["fastest_px"] for row in shaking)
        print(f"[motion]   only shake, by {far:.1f} px at most, and could be held still: "
              + ", ".join(row["name"] for row in shaking))
    print("[motion]   joined by overlap:")
    for group in found["groups"]:
        print(f"[motion]     {group['box']}: {', '.join(group['names'])}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="motion")
    ap.add_argument("build")
    ap.add_argument("--json", type=Path, help="also write the report here")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
    mod, spec, rows = build_views.load(a.build, bpy.data.filepath or None)
    found = {}
    for view in rows:
        key = build_views.label(view)
        with build_views.prepared(mod, spec, view) as view_spec:
            found[key] = report(view_spec)
        show(spec.id, key, found[key])
    if a.json:
        a.json.write_text(json.dumps(found, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

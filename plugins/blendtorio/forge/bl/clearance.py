"""Whole-scene interpenetration gate: no two solids may pass through each other.

    blender -b -P run.py -- --build my_building --stage clearance

`forge run` runs it among the production profile's model gates, before the render, so a build
that has a part driven through another part cannot reach a sheet.

Why this exists, and what it replaces
-------------------------------------
The check it replaces named its pairs: `DriveWheel` against the two rollers,
`DriveWheel` against the barrel. It reported **0 overlaps through every
revision** while `WheelRib` -- a different object on the same wheel -- ran
through `RollerL` with 440 overlapping faces, and the crusher's back grate strap
ran through the drive wheel, the wheel's arm and the mainspring barrel.

**A clearance gate that names its pairs stops covering the thing it was written
for the moment someone splits a part into two objects.** The wheel's rim and its
web are one wheel to a human and two objects to the gate. So this one enumerates
nothing: it tests *every* pair of meshes in the scene, except glow-only and
smoke-only effects (`forge.lights.effect_only`), and fails on anything that is
not on an explicit allow-list.

The allow-list, and why there has to be one
-------------------------------------------
`no booleans, overlap solids instead of drilling` is a modelling rule in this
repo, so a large number of overlaps are not merely tolerable, they are the
correct construction: a hub keyed on its shaft, a bolt head driven into the
flange it fixes, masonry courses bedded 10% into each other, a raked board
seated on its bearer. Those are listed in the build module as

    CLEARANCE_ALLOW = ((selector_a, selector_b, "one line of reason"), ...)

beside the geometry, where the next edit to the geometry can see them. A
selector is a `fnmatch` pattern over the object name, optionally qualified by
collection as ``COLLECTION:pattern``; an entry matches a pair in either order.
Every entry carries a reason, and the gate prints the entries that no longer
match anything, so an allow-list cannot quietly outlive the geometry that needed
it.

**There is deliberately no blanket "same collection is fine" rule.** The two
crushing rolls are one collection and they *mesh*: exempting a collection from
itself would delete the oldest check on this building.

Sampling: source windows and rotating parts
------------------------------------------
An explicit `source_frame_range` is an inclusive authored interval, sampled at
its actual frame numbers without changing actions or extrapolation. Only
render-visible source solids participate at each sample. Evaluated geometry,
poses and visibility are checked throughout that interval; only solids proven
constant across those samples use the one-sample shortcut. Disposable viewport
suppression is cleared and modifiers use their render enable flags while the
source is evaluated; those settings and the incoming frame are restored.

Without an explicit source range, the legacy procedural gate sweeps a **full
relative-engagement cycle** -- the smallest whole number of animation loops
after which every animated object is back where it started, so every relative
phase any two parts can reach has been visited. For the crusher that is 18 loops
(the rolls turn 1/2 a revolution per loop, the barrel 7/9), i.e. 648 samples,
which is the density the hand-rolled gear sweep used: 0.39 of a tooth pitch per
sample on the fastest toothed part.

The animation's f-curves are keyed LINEAR from frame 0 to `FRAMES`, so the gate
temporarily sets their extrapolation to LINEAR and reads past the last key
rather than re-timing anything. It restores it afterwards.

Three things that cost real time to get right:

* **Evaluated meshes, not the base ones.** Bevel, displace and solidify are
  where the growth is, and the pair that motivated all of this only overlaps
  once the modifiers are on.
* **A source sweep compares each mesh exactly at every sample**, as arrays. A part whose shape and
  visibility never change is then only placed again when it moves; any other is read again.
* **Legacy rigid animation only.** Local vertices are extracted once and re-used with
  each sample's `matrix_world`, which is what makes 648 samples affordable. The
  gate verifies that assumption at the far end of the sweep and says so if a
  mesh actually deforms.
"""

from __future__ import annotations

import time
from fnmatch import fnmatchcase
from math import isclose

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

from ..lights import effect_only
from .anim import fcurves

# How many animation loops the gate is willing to search for a common cycle
# before it gives up and sweeps this many instead. 18 is what the crusher needs.
MAX_CYCLE_LOOPS = 64

# Face overlaps at or below this many pairs on parts that only *touch* are
# coincident-surface noise rather than interpenetration -- two bevelled solids
# laid face to face. Zero, deliberately: nothing in this repo relies on it, and
# a tolerance here is how a gate starts drifting.
TOLERATED_FACES = 0


# --------------------------------------------------------------- selectors


def _split(sel: str) -> tuple[str | None, str]:
    if ":" in sel:
        coll, pat = sel.split(":", 1)
        return coll, pat
    return None, sel


def _matches(sel: str, name: str, coll: str) -> bool:
    want_coll, pat = _split(sel)
    if want_coll is not None and not fnmatchcase(coll, want_coll):
        return False
    return fnmatchcase(name, pat)


class AllowList:
    """The build's `CLEARANCE_ALLOW`, plus a record of what it actually used."""

    def __init__(self, entries):
        self.entries = list(entries)
        for e in self.entries:
            if len(e) != 3 or not str(e[2]).strip():
                raise ValueError(
                    f"CLEARANCE_ALLOW entry {e!r} needs (selector, selector, "
                    "reason) and the reason may not be blank")
        self.used = [0] * len(self.entries)

    def allows(self, a, ca, b, cb) -> int | None:
        for i, (sa, sb, _why) in enumerate(self.entries):
            if ((_matches(sa, a, ca) and _matches(sb, b, cb))
                    or (_matches(sa, b, cb) and _matches(sb, a, ca))):
                self.used[i] += 1
                return i
        return None

    def unused(self):
        return [(e, i) for i, e in enumerate(self.entries) if not self.used[i]]


def stale_entries(module, used: set) -> int:
    """Report the `CLEARANCE_ALLOW` entries no swept scene matched (`check(..., used=)`);
    returns how many, or 0 for a build without an allow-list."""
    if not hasattr(module, "CLEARANCE_ALLOW"):
        return 0
    stale = [(e, i) for i, e in enumerate(module.CLEARANCE_ALLOW) if i not in used]
    for e, i in stale:
        print(f"[clearance]   STALE allow-list entry {i}: {e[0]} x {e[1]} "
              f"-- no view's scene matches it any more; delete it")
    return len(stale)


# ----------------------------------------------------------------- motion


def _animated_root(ob):
    """The nearest object in `ob`'s parent chain that carries an action.

    Two objects with the same answer move together rigidly, so their relative
    pose is constant and one sample settles them.
    """
    node = ob
    while node is not None:
        ad = node.animation_data
        if ad is not None and ad.action is not None:
            return node.name
        node = node.parent
    return None


def _turns_per_loop(ob) -> float:
    """Revolutions across one animation loop, from the object's own f-curves."""
    ad = ob.animation_data
    if ad is None or ad.action is None:
        return 0.0
    worst = 0.0
    for fc in fcurves(ad.action):
        if fc.data_path != "rotation_euler":
            continue
        kps = sorted(fc.keyframe_points, key=lambda k: k.co[0])
        if len(kps) < 2:
            continue
        span = abs(kps[-1].co[1] - kps[0].co[1]) / (2.0 * 3.141592653589793)
        worst = max(worst, span)
    return worst


def _slide_loops(ob) -> int:
    """Loops before a **translating** object is back at its frame-0 position.

    **This is a gap that was real and is now closed.** The sweep itself has
    always handled a sliding part correctly -- every sample reads `matrix_world`
    and a translation is as rigid as a rotation -- but `cycle_loops` only ever
    inspected `rotation_euler`, so a part that *slid* got no vote on how long
    the sweep had to be. A slide whose period did not divide the loop would then
    have had only a fraction of its travel visited, and the gate would have
    reported PASS on positions it never sampled.

    A location f-curve that starts and ends a loop at the same value closes in
    one loop and constrains nothing. One that does not close is not a longer
    cycle, it is a part that drifts a little further every loop -- so the honest
    answer is the longest sweep the gate is willing to do, plus the warning
    `check` prints, rather than a period invented from two keyframes.
    """
    ad = ob.animation_data
    if ad is None or ad.action is None:
        return 1
    worst = 1
    for fc in fcurves(ad.action):
        if fc.data_path != "location":
            continue
        kps = sorted(fc.keyframe_points, key=lambda k: k.co[0])
        if len(kps) < 2:
            continue
        if not isclose(kps[0].co[1], kps[-1].co[1], abs_tol=1e-6):
            worst = MAX_CYCLE_LOOPS
    return worst


def cycle_loops(objects) -> int:
    """Loops after which every animated object is back at its frame-0 pose.

    Rotation AND translation: see `_slide_loops` for why the second half of
    that sentence had to be added.
    """
    slide = max((_slide_loops(o) for o in objects), default=1)
    turns = [t for t in (_turns_per_loop(o) for o in objects) if t > 1e-9]
    if not turns:
        return slide
    for n in range(1, MAX_CYCLE_LOOPS + 1):
        if n >= slide and all(isclose(t * n, round(t * n), abs_tol=1e-6)
                              for t in turns):
            return n
    return MAX_CYCLE_LOOPS


# ------------------------------------------------------------------ meshes


def _local(ob, dg):
    """(local verts, polygons) of the EVALUATED mesh -- bevel, displace and all."""
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    verts = [v.co.copy() for v in me.vertices]
    polys = [tuple(p.vertices) for p in me.polygons]
    ev.to_mesh_clear()
    return verts, polys


def _arrays(ob, dg):
    """The EVALUATED mesh of `ob` as arrays: vertex positions, face sizes and face corners."""
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    sizes = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", sizes)
    corners = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", corners)
    ev.to_mesh_clear()
    return co.reshape(-1, 3), sizes, corners


def _placed(co, matrix):
    """`matrix @ v` for every row of `co`, rounded as mathutils rounds it: each product to 32 bits,
    then the sum in 64. Faces that only just meet would otherwise change sides."""
    m = matrix[:3].astype(np.float32)
    p = (co[:, None, :] * m[None, :, :3]).astype(np.float64)
    return (p[..., 0] + p[..., 1] + p[..., 2] + m[:, 3]).astype(np.float32)


def _box(co):
    # A NaN vertex must not hide the rest of its part.
    lo, hi = np.fmin.reduce(co, axis=0), np.fmax.reduce(co, axis=0)
    return (lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])


def _world(local_verts, mw):
    return [mw @ v for v in local_verts]


def _aabb(pts):
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    zs = [p.z for p in pts]
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


def _aabb_hit(a, b, pad=0.0):
    return (a[0] <= b[1] + pad and b[0] <= a[1] + pad
            and a[2] <= b[3] + pad and b[2] <= a[3] + pad
            and a[4] <= b[5] + pad and b[4] <= a[5] + pad)


def _grow(a, b):
    return (min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]),
            max(a[3], b[3]), min(a[4], b[4]), max(a[5], b[5]))


def _collection_of(ob) -> str:
    for c in ob.users_collection:
        return c.name
    return "-"


def _render_collections(layer_collection) -> set:
    """Collections with a render-enabled path in the current view layer.

    Viewport hiding does not affect the render. An object linked through more
    than one collection remains visible through any enabled path.
    """
    visible = set()

    def visit(layer):
        if layer.exclude or layer.collection.hide_render:
            return
        visible.add(layer.collection)
        for child in layer.children:
            visit(child)

    visit(layer_collection)
    return visible


def _source_viewport_settings(scene, view_layer) -> list:
    """Remember viewport switches before adapting the disposable depsgraph."""
    settings = []
    for ob in scene.objects:
        settings.append((ob, "hide_viewport", ob.hide_viewport))
        settings.append((ob, "hide_set", ob.hide_get()))
        for modifier in ob.modifiers:
            settings.append((modifier, "show_viewport", modifier.show_viewport))
    collections = set()

    def visit(layer):
        settings.append((layer, "hide_viewport", layer.hide_viewport))
        collection = layer.collection
        if collection not in collections:
            collections.add(collection)
            settings.append((collection, "hide_viewport", collection.hide_viewport))
        for child in layer.children:
            visit(child)

    visit(view_layer.layer_collection)
    return settings


def _source_viewport_curves(settings) -> list:
    """Only assigned action/NLA channels and drivers for viewport switches."""
    paths = {}
    for block, attribute, _original in settings:
        if attribute == "hide_set":
            continue  # Per-view-layer hiding is not an animatable RNA path.
        if getattr(getattr(block, "bl_rna", None), "identifier", None) == "LayerCollection":
            continue  # LayerCollection does not support animation path creation.
        owner = getattr(block, "id_data", block)
        path = block.path_from_id(attribute) if hasattr(block, "path_from_id") else attribute
        identity = owner.as_pointer() if hasattr(owner, "as_pointer") else id(owner)
        paths.setdefault(identity, (owner, set()))[1].add(path)

    def assigned(action, slot):
        if action is None:
            return
        if hasattr(action, "fcurves"):
            yield from action.fcurves
        elif slot is not None:
            for action_layer in action.layers:
                for strip in action_layer.strips:
                    for bag in getattr(strip, "channelbags", ()):
                        if bag.slot_handle == slot.handle:
                            yield from bag.fcurves

    def nla_curves(strips):
        for strip in strips:
            if getattr(strip, "mute", False):
                continue
            yield from assigned(getattr(strip, "action", None), getattr(strip, "action_slot", None))
            yield from nla_curves(getattr(strip, "strips", ()))

    curves, seen = [], set()
    for owner, targets in paths.values():
        data = getattr(owner, "animation_data", None)
        if data is None:
            continue
        candidates = list(assigned(data.action, getattr(data, "action_slot", None)))
        candidates.extend(getattr(data, "drivers", ()))
        tracks = getattr(data, "nla_tracks", ())
        solo = any(getattr(track, "is_solo", False) for track in tracks)
        if getattr(data, "use_nla", True):
            for track in tracks:
                if not getattr(track, "mute", False) and (not solo or getattr(track, "is_solo", False)):
                    candidates.extend(nla_curves(track.strips))
        for curve in candidates:
            identity = curve.as_pointer() if hasattr(curve, "as_pointer") else id(curve)
            if curve.data_path in targets and identity not in seen:
                seen.add(identity)
                curves.append(curve)
    return curves


def _source_depsgraph(settings):
    """Evaluate render-enabled geometry even when disabled in the viewport.

    `evaluated_depsgraph_get` supplies a viewport graph. Its disable switches
    would otherwise freeze a render-visible object's pose or omit a modifier.
    Refresh after frame_set because these switches can themselves be animated.
    """
    for block, attribute, _original in settings:
        if attribute == "hide_set":
            if block.hide_get():
                block.hide_set(False)
            continue
        value = block.show_render if attribute == "show_viewport" else False
        if getattr(block, attribute) != value:
            setattr(block, attribute, value)
    return bpy.context.evaluated_depsgraph_get()


# ------------------------------------------------------------------- gate


def check(spec, module, *, stride: int = 1, verbose: bool = True,
          show_allowed: bool = False, used: set | None = None) -> int:
    """Sweep the built scene. Returns the number of disallowed pairs, plus the stale entries.

    A caller that sweeps several scenes of one build (a variant source's views) passes `used`,
    a set this adds the indices of the entries the scene matched to; the sweep then leaves
    staleness to the caller (`stale_entries`), since an entry may earn its place in one
    scene only."""
    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()

    frames = int(getattr(module, "FRAMES", getattr(spec, "max_frames", 1)) or 1)
    source_range = getattr(spec, "source_frame_range", None)
    original_frame = scene.frame_current
    original_subframe = getattr(scene, "frame_subframe", 0.0)
    # A build that has never declared an allow-list is *advisory*: the sweep runs
    # and prints, but it does not fail the standard run. Adopting the gate means
    # writing `CLEARANCE_ALLOW = (...)` -- an empty tuple is a real declaration
    # and is enforced -- so an existing build cannot be blocked from rendering by
    # a gate it has not been triaged against, and cannot quietly opt out either,
    # because the sweep still prints its pairs every time.
    declared = hasattr(module, "CLEARANCE_ALLOW")
    allow = AllowList(getattr(module, "CLEARANCE_ALLOW", ()))

    # A glow-only or smoke-only effect is no solid: a flame may fill the hearth it lights.
    obs = [o for o in scene.objects if o.type == "MESH" and not effect_only(o)]
    if source_range is not None:
        start, end = source_range
        samples = list(range(start, end + 1, max(1, stride)))
        if samples[-1] != end:
            samples.append(end)
    else:
        loops = cycle_loops(obs)
        last = frames * loops
        samples = list(range(0, last, max(1, stride)))

    saved = []
    viewport_settings = (_source_viewport_settings(scene, bpy.context.view_layer)
                         if source_range is not None else [])
    viewport_curves = _source_viewport_curves(viewport_settings)
    muted = []
    worst: dict[tuple[str, str], int] = {}
    swept: dict[str, tuple] = {}
    t0 = time.perf_counter()
    try:
        if source_range is not None:
            for curve in viewport_curves:
                muted.append((curve, curve.mute))
                curve.mute = True
            _source_depsgraph(viewport_settings)
            scene.frame_set(samples[0])
            dg = _source_depsgraph(viewport_settings)
        parts = {}
        for ob in obs:
            verts, polys = _local(ob, dg)
            arrays = _arrays(ob, dg) if source_range is not None else None
            # A source modifier can create geometry later in the interval.
            if not polys and source_range is None:
                continue
            parts[ob.name] = {
                "ob": ob,
                "local": verts,
                "polys": polys,
                "coll": _collection_of(ob),
                "root": _animated_root(ob),
                # Source sweeps only. `fixed`: one shape and one visibility at every sample.
                # `constant`: fixed, and never moves either. `mats`: its placement per sample.
                "arrays": arrays, "fixed": True, "constant": True, "mats": [],
            }
        names = sorted(parts)

        if verbose:
            moving = sum(1 for n in names if parts[n]["root"] is not None)
            sliding = sorted(
                o.name for o in obs
                if o.animation_data is not None and o.animation_data.action
                is not None and any(fc.data_path == "location"
                                    for fc in fcurves(o.animation_data.action)))
            print(f"[clearance] {len(names)} meshes ({moving} animated, "
                  f"{len(sliding)} translating), "
                  f"{len(allow.entries)} allow-list entries")
            if source_range is not None:
                print(f"[clearance] authored source interval = {start}..{end} "
                      f"inclusive; sampling {len(samples)} with authored "
                      "extrapolation and render visibility")
            else:
                for n in sliding:
                    if _slide_loops(bpy.data.objects[n]) > 1:
                        print(f"[clearance] WARNING: {n} does not return to its "
                              f"frame-0 position at the loop boundary -- it drifts, "
                              f"and the sweep below is the longest one available "
                              f"rather than a full cycle of its travel")
                print(f"[clearance] full relative-engagement cycle = {loops} loop(s) "
                      f"= {last} frames; sampling {len(samples)}")

        # Only the legacy procedural cycle extends motion past authored keys.
        if source_range is None:
            for ob in obs:
                ad = ob.animation_data
                if ad is None or ad.action is None:
                    continue
                for fc in fcurves(ad.action):
                    saved.append((fc, fc.extrapolation))
                    fc.extrapolation = "LINEAR"

        # Pass 1 -- swept AABB per object over the whole cycle, so the pair
        # shortlist is built once instead of 648 times.
        visible_counts = []
        for si, f in enumerate(samples):
            scene.frame_set(f)
            d = (_source_depsgraph(viewport_settings) if source_range is not None
                 else bpy.context.evaluated_depsgraph_get())
            collections = (_render_collections(bpy.context.view_layer.layer_collection)
                           if source_range is not None else None)
            visible_count = 0
            for n in names:
                p = parts[n]
                if source_range is None and p["root"] is None and n in swept:
                    continue
                ev = p["ob"].evaluated_get(d)
                verts, polys = p["local"], p["polys"]
                if source_range is not None:
                    visible = (not ev.hide_render and any(
                        c in collections for c in p["ob"].users_collection))
                    if si == 0:
                        p["visible"] = visible
                    elif visible != p["visible"]:
                        p["constant"] = p["fixed"] = False
                    if not visible:
                        continue
                    now = _arrays(p["ob"], d)
                    if p["fixed"] and not all(
                            np.array_equal(x, y) for x, y in zip(now, p["arrays"])):
                        p["constant"] = p["fixed"] = False
                    matrix = np.array(ev.matrix_world, dtype=np.float64)
                    p["mats"].append(matrix)
                    if not np.array_equal(matrix, p["mats"][0]):
                        p["constant"] = False
                    if not len(now[1]) or not len(now[0]):
                        continue
                    visible_count += 1
                    box = _box(_placed(now[0], matrix))
                else:
                    box = _aabb(_world(verts, ev.matrix_world))
                swept[n] = _grow(swept[n], box) if n in swept else box
            if source_range is not None:
                visible_counts.append(visible_count)

        if source_range is not None and verbose:
            print(f"[clearance] evaluated render-visible solids per sample = "
                  f"{min(visible_counts)}..{max(visible_counts)}")

        # The whole sweep re-uses each object's local vertices with a fresh
        # `matrix_world`, which is only sound if the animation is rigid. It is
        # here -- `bm.spin_driver` keyframes `rotation_euler` and nothing in
        # `forge.bl.mod` is frame-dependent -- but the assumption is worth a
        # second of checking rather than a comment, because a shape key or a
        # driven modifier would silently make every sample after the first a
        # measurement of frame 0's mesh.
        deforming = []
        for n in names:
            if source_range is not None or parts[n]["root"] is None:
                continue
            v2, _p2 = _local(parts[n]["ob"], bpy.context.evaluated_depsgraph_get())
            v1 = parts[n]["local"]
            if len(v2) != len(v1) or any(
                    (a - b).length > 1e-6 for a, b in zip(v1, v2)):
                deforming.append(n)
        if deforming and verbose:
            print(f"[clearance] WARNING: {len(deforming)} animated mesh(es) "
                  f"deform rather than move rigidly -- {deforming[:4]} -- so "
                  "the cached-local-vertex sweep is measuring frame 0's shape")

        shortlist = []
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if (a not in swept or b not in swept
                        or not _aabb_hit(swept[a], swept[b])):
                    continue
                shortlist.append((a, b))
        static_pair = [
            (a, b) for a, b in shortlist
            if (parts[a]["constant"] and parts[b]["constant"]
                if source_range is not None
                else parts[a]["root"] == parts[b]["root"])
        ]
        rigid = set(static_pair)
        moving_pair = [p for p in shortlist if p not in rigid]
        if verbose:
            print(f"[clearance] {len(shortlist)} pairs share a swept AABB "
                  f"({len(static_pair)} rigid, {len(moving_pair)} in relative "
                  f"motion)")

        # Pass 2 -- the sweep. Rigidly-related pairs are settled by one sample. A source part of
        # fixed shape is placed from pass 1's record, and its tree is kept until it moves.
        live = source_range is None or any(
            not parts[n]["fixed"] for pair in moving_pair for n in pair)
        still = {}
        for si, f in enumerate(samples):
            todo = shortlist if si == 0 else moving_pair
            if not todo:
                break
            if live or si == 0:
                scene.frame_set(f)
                d = (_source_depsgraph(viewport_settings) if source_range is not None
                     else bpy.context.evaluated_depsgraph_get())
            world, trees, boxes = {}, {}, {}
            collections = (_render_collections(bpy.context.view_layer.layer_collection)
                           if source_range is not None else None)

            def prep(n):
                if n in boxes:
                    return
                p = parts[n]
                if source_range is not None and p["fixed"]:
                    if not p["visible"] or not len(p["arrays"][1]):
                        return
                    matrix = p["mats"][si]
                    kept = still.get(n)
                    if kept is None or not np.array_equal(kept[0], matrix):
                        co = _placed(p["arrays"][0], matrix)
                        kept = still[n] = [matrix, co, _box(co), None]
                    boxes[n] = kept[2]
                    return
                ev = p["ob"].evaluated_get(d)
                verts, polys = p["local"], p["polys"]
                if source_range is not None:
                    if ev.hide_render or not any(
                            c in collections for c in p["ob"].users_collection):
                        return
                    verts, polys = _local(p["ob"], d)
                    if not polys or not verts:
                        return
                w = _world(verts, ev.matrix_world)
                world[n] = w
                boxes[n] = _aabb(w)
                trees[n] = BVHTree.FromPolygons(
                    [tuple(v) for v in w], polys)

            def tree(n):
                if n in trees:
                    return trees[n]
                kept = still[n]
                if kept[3] is None:
                    kept[3] = BVHTree.FromPolygons(kept[1].tolist(), parts[n]["polys"])
                return kept[3]

            for a, b in todo:
                prep(a)
                prep(b)
                if (a not in boxes or b not in boxes
                        or not _aabb_hit(boxes[a], boxes[b])):
                    continue
                n_faces = len(tree(a).overlap(tree(b)))
                if n_faces > TOLERATED_FACES:
                    key = (a, b)
                    worst[key] = max(worst.get(key, 0), n_faces)
    finally:
        for fc, ex in saved:
            fc.extrapolation = ex
        if source_range is not None:
            for curve, original in reversed(muted):
                curve.mute = original
            for block, attribute, original in viewport_settings:
                if attribute == "hide_set":
                    block.hide_set(original)
                else:
                    setattr(block, attribute, original)
            scene.frame_set(original_frame, subframe=original_subframe)
        else:
            scene.frame_set(0)

    dt = time.perf_counter() - t0

    # ------------------------------------------------------------- verdict
    allowed, failures = [], []
    for (a, b), n in sorted(worst.items(), key=lambda kv: -kv[1]):
        idx = allow.allows(a, parts[a]["coll"], b, parts[b]["coll"])
        row = (n, a, parts[a]["coll"], b, parts[b]["coll"], idx)
        (allowed if idx is not None else failures).append(row)

    if used is not None:
        used.update(i for i, n in enumerate(allow.used) if n)
        stale = []
    else:
        stale = allow.unused()
    if verbose:
        print(f"[clearance] swept in {dt:.1f} s: {len(worst)} intersecting "
              f"pairs, {len(allowed)} allowed, {len(failures)} NOT allowed")
        if show_allowed:
            for i, (sa, sb, why) in enumerate(allow.entries):
                print(f"[clearance]   allow[{i}] {allow.used[i]:4d} pairs  "
                      f"{sa}  x  {sb}\n[clearance]        {why}")
        for n, a, ca, b, cb, _i in failures:
            print(f"[clearance]   FAIL {n:6d} faces  {a} [{ca}]  x  {b} [{cb}]")
        for e, i in stale:
            print(f"[clearance]   STALE allow-list entry {i}: {e[0]} x {e[1]} "
                  f"-- nothing matches it any more; delete it")
        if not failures and not stale:
            print("[clearance] PASS -- every intersection is on the allow-list "
                  "and every entry is still earning its place")
        if not declared:
            print(f"[clearance] ADVISORY -- {module.__name__} has no "
                  "CLEARANCE_ALLOW, so nothing above fails the build. Triage "
                  "the list and declare one (an empty tuple counts) to turn "
                  "the gate on for it")
    return (len(failures) + len(stale)) if declared else 0

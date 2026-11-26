"""A moving part's finish: bake it to the part's UVs at rest, and check that it holds on the part.

A worn finish reads the scene as rendered: occlusion, the lip ray cast up from each face, the
height and facing of each point. On a part that moves those answers change with its pose and its
neighbours', so the grime slides over the metal while every geometric and loop check passes.
`Per Part` 0 (`mat.weather_fields`) only stops per-part noise swapping places on a turning
assembly; the scene-read terms still slide.

`bake_world_reads` bakes what each moving part's finish reads of the world once, at rest:
occlusion and ray casts into an atlas on UVs of its own, and positions, facings and other objects'
coordinates through a frame stored on each face. A Bevel normal or local occlusion, which samples
the part's own geometry differently at each pose, bakes into the atlas too. The rest of the finish
stays live.
`texture_swim` and `wear_hold` measure the slide (`forge.finish` holds the limits);
`certify` proves, without baking, that a saved rest bake holds by construction (BRIEF C6), and
certifies with no bake a part whose reads hold still on it (`ff.frame_kind`, `attached_objects`),
as a group built in local coordinates (`forge.bl.materials.wear.local_coordinates`) reads;
`scripts/finish_check.py` runs them on a build's saved source.

A finish group is a shader node group whose one Principled BSDF feeds its `Shader` output and
whose materials send that output straight to the surface: `FORGE_WornMetal`, `FORGE_WornTimber`
and their copies. A part is a mesh with a material whose surface that output reaches, or with a
material that reads the world directly, outside those finish-group branches, into its surface
BSDF's colour, roughness or metal (`_reads`, `direct_reads`, `forge.finish.WORLD_READS`); the
checks bake the BSDF's inputs on a copy of that material. A finish group that does not reach its
material's surface makes no part and hides no read. A part moves when a corner of its bounds
travels over 0.1 mm from rest.

Keys may hide a part for part of the loop, as the pyrolytic retort's coal drains. A part counts
at the frames it shows at (`shows`), whatever frame the checks start from, and is neither measured
nor baked where it is hidden.
"""

from __future__ import annotations

import hashlib
import json
import time
from math import radians
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from .. import finish as ff
from . import gpu_queue

RENDERED = ("MESH", "CURVE", "CURVES", "SURFACE", "META", "FONT", "POINTCLOUD", "VOLUME")
# Only geometry this close reaches a finish group: the widest occlusion (0.5 m) all round, and
# above it the lip ray cast straight up (1.9 m, `mat.grime_runs`) with its short return. A direct
# reader reaches as far as its own reads (`ff.neighbour_reach`). The checks hide everything
# further while a neighbourhood of parts bakes (`ff.kept_box`), on a grid of CELL metres.
REACH, RISE, CELL = 0.5, 1.95, 1.5
CHECK_RES, CHECK_SAMPLES, CHECK_UV = 96, 16, "forge_finish_check"


# --- Finish groups, parts and their motion -------------------------------------------------------

def _principled(group):
    """The group's Principled BSDF and output when the BSDF alone feeds `Shader`, past reroutes
    (`ff.feeder`), else None."""
    bsdfs = [n for n in group.nodes if n.type == "BSDF_PRINCIPLED"]
    out = next((n for n in group.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output), None)
    if len(bsdfs) != 1 or out is None or "Shader" not in out.inputs:
        return None
    fed = ff.feeder(out.inputs["Shader"])
    return (bsdfs[0], out) if fed and fed[0] == bsdfs[0] else None


def finish_groups(names=None) -> list:
    """The finish groups `names` that exist, or every group that is one and is named with `Worn`
    or is a local-coordinates twin (`mat.wear.local_twin`), such as `FORGE_Metal Local`."""
    if names is not None:
        return [g for g in (bpy.data.node_groups.get(n) for n in names) if g]
    return [g for g in bpy.data.node_groups
            if ("Worn" in g.name or g.get("forge_coordinates") == "local") and _principled(g)]


def _surface_bsdf(tree):
    """The Principled BSDF and Material Output when the BSDF alone feeds the surface, past
    reroutes (`ff.feeder`), else None."""
    out = tree.get_output_node("CYCLES")
    fed = ff.feeder(out.inputs["Surface"]) if out is not None else None
    return (fed[0], out) if fed and fed[0].type == "BSDF_PRINCIPLED" else None


def _reads(m, groups) -> tuple[list, set, bool, float]:
    """What material `m`'s surface takes from the finish groups `groups` and from the world.

    Returns the finish groups whose `Shader` output reaches the surface, whose bake measures that
    branch and all that feeds it; the world reads outside those branches (`ff.world_reads`);
    whether one Principled BSDF drives the surface (`_surface_bsdf`); and how far those reads look
    at other geometry (`ff.neighbour_reach`). When one BSDF drives the surface, the reads are
    traced from its measured inputs (`forge.finish.MEASURED`), entering any finish group met
    there, and a check can bake them. Nodes that do not reach the surface count for nothing."""
    out = m.node_tree.get_output_node("CYCLES") if m.node_tree else None
    if out is None:
        return [], set(), False, 0.0
    met, readers = [], []
    reads = ff.world_reads([out.inputs["Surface"]], groups, met, readers)
    site = _surface_bsdf(m.node_tree)
    if site is not None:
        readers = []
        reads = ff.world_reads([site[0].inputs[s] for s in ff.MEASURED], groups, readers=readers)
    return met, reads, site is not None, ff.neighbour_reach(readers)


def direct_reads(groups) -> dict:
    """Each material whose surface reads the world outside the finish groups' measured branches
    (`_reads`): material to (reads, measurable, reach). It is measurable when one Principled BSDF
    drives its surface; reach is how far its reads look at other geometry, in metres."""
    out = {}
    for m in bpy.data.materials:
        _, reads, measurable, reach = _reads(m, groups)
        if reads:
            out[m] = (sorted(reads), measurable, reach)
    return out


def shows(o) -> bool:
    """Whether `o` renders at the current frame where the checks can read it: rendered, and
    enabled and visible in the view layer. An object disabled in viewports keeps the pose it was
    last evaluated at, and a bake cannot take it as its active object."""
    return not o.hide_render and o.visible_get()


def parts_with(groups, direct: bool = False, frames=None) -> list:
    """Meshes with a material whose surface one of `groups` reaches (`_reads`), or with `direct` a
    material that reads the world outside them (`direct_reads`), that show (`shows`) at the
    current frame or, given `frames`, at any of them, in scene order."""
    worn = {m for m in bpy.data.materials if _reads(m, groups)[0]}
    if direct:
        worn |= set(direct_reads(groups))
    cands = [o for o in bpy.context.scene.objects if o.type == "MESH"
             and any(s.material in worn for s in o.material_slots)]
    if frames is None:
        return [o for o in cands if shows(o)]
    seen = set()
    for f in frames:
        bpy.context.scene.frame_set(f)
        seen.update(o.name for o in cands if shows(o))
    return [o for o in cands if o.name in seen]


def boxes(obs, frame, keep=None) -> dict:
    """World bounds at `frame` of each object, or of each that `keep` takes there: name to (low
    corner, high corner, eight corners)."""
    bpy.context.scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for o in obs:
        if keep is not None and not keep(o):
            continue
        e = o.evaluated_get(dg)
        c = np.array([e.matrix_world @ Vector(b) for b in e.bound_box])
        out[o.name] = (c.min(0), c.max(0), c)
    return out


def motion(objects, frames, *, pick: int = 2, rest: int = 0):
    """Each object's largest corner travel from `rest` at each of `frames`, for those that move,
    and the `pick` frames that carry the motion furthest (`forge.finish.pick_frames`).

    Travel counts only at the frames an object shows at (`shows`) and is 0 elsewhere. An object
    hidden at `rest` travels from the first of `frames` it shows at, and one that never shows is
    left out."""
    poses = [boxes(objects, f, shows) for f in (rest, *frames)]
    travel = {}
    for o in objects:
        seen = [p[o.name][2] for p in poses if o.name in p]
        if seen:
            travel[o.name] = [float(np.linalg.norm(p[o.name][2] - seen[0], axis=1).max())
                              if o.name in p else 0.0 for p in poses[1:]]
    moving = {n: np.array(t) for n, t in travel.items() if t and max(t) > 1e-4}
    return moving, ff.pick_frames(moving, tuple(frames), pick)


def moving_parts(groups, frames, *, pick: int = 2, rest: int = 0, direct: bool = False,
                 deforming: bool = False):
    """The parts of `groups`, and with `direct` the direct readers, that show at `rest` or any of
    `frames` and move over them, in scene order, and the picked frames. With `deforming`, also
    the parts whose evaluated mesh changes there with their bounds still (`_changes`), as
    `certify` takes them; the rest bake cannot take those."""
    cands = parts_with(groups, direct, (rest, *frames))
    moving, picked = motion(cands, frames, pick=pick, rest=rest)
    changed = _changes(cands, (rest, *frames), CHECK_UV, CHECK_UV) if deforming else {}
    return [o for o in cands if o.name in moving or o.name in changed], picked


def _source(sock, made):
    """The socket feeding `sock` (`ff.feeder`), or a new node holding its default, recorded in
    `made`."""
    fed = ff.feeder(sock)
    if fed is not None:
        return fed[1]
    v = sock.node.id_data.nodes.new("ShaderNodeRGB" if sock.type == "RGBA" else "ShaderNodeValue")
    v.outputs[0].default_value = sock.default_value
    made.append(v)
    return v.outputs[0]


# --- The checks ----------------------------------------------------------------------------------

def _wear_emit(g, pb, made):
    """Colour value, roughness and metal, for the wear hold."""
    pack, bw = g.nodes.new("ShaderNodeCombineXYZ"), g.nodes.new("ShaderNodeRGBToBW")
    g.links.new(_source(pb.inputs["Base Color"], made), bw.inputs[0])
    g.links.new(bw.outputs[0], pack.inputs[0])
    g.links.new(_source(pb.inputs["Roughness"], made), pack.inputs[1])
    g.links.new(_source(pb.inputs["Metallic"], made), pack.inputs[2])
    return pack.outputs[0], [pack, bw]


def _albedo_emit(g, pb, made):
    """The shaded albedo, for texture swim."""
    return _source(pb.inputs["Base Color"], made), []


def unmeasured(parts, groups, direct: bool) -> list[str]:
    """With `direct`, the parts holding a direct reader no check can bake: its surface is not one
    Principled BSDF (`direct_reads`)."""
    if not direct:
        return []
    reads = direct_reads(groups)
    return sorted(o.name for o in parts if any(
        s.material in reads and not reads[s.material][1] for s in o.material_slots))


def _bake_frame(group, images, uv, blank) -> tuple[dict, list, list]:
    """Bake the parts of `group` that render at the current frame, each into its image from
    transparent, and return their texels by name, the parts the bake cannot take and the parts
    keyed out of the render here.

    A part keyed out of the render is skipped, since no frame shows its finish. A part that
    renders while disabled or hidden in the view layer is returned as one the bake cannot take,
    since a bake fails its poll on an active object disabled in viewports."""
    off = [o.name for o in group if o.hide_render]
    on = [o for o in group if not o.hide_render]
    live = [o for o in on if o.visible_get()]
    blocked = [o.name for o in on if not o.visible_get()]
    if not live:
        return {}, blocked, off
    for o in bpy.context.scene.objects:
        o.select_set(o in live)
    bpy.context.view_layer.objects.active = live[0]
    # The bake's own clear leaves a lone part's unbaked texels opaque, which would count as
    # unchanged; texels start transparent and only those the part covers are kept.
    for o in live:
        images[o.name].pixels.foreach_set(blank)
    with gpu_queue.hold():
        bpy.ops.object.bake(type="EMIT", margin=0, use_clear=False, uv_layer=uv)
    px, out = np.empty_like(blank), {}
    for o in live:
        images[o.name].pixels.foreach_get(px)
        out[o.name] = px.reshape(-1, 4).copy()
    return out, blocked, off


def _check_samples(o, samples: int) -> int:
    """The bake samples the hold checks give part `o`: `samples`, raised to
    `ff.FINE_CHECK_SAMPLES` when its finish reads an attached Bevel (`ff.attached_sampler`), whose
    hold the bake noise at fewer would hide. Only a local-coordinates group's Bevel takes the
    samples that make it attached (`mat.wear.local_coordinates`), so other parts keep `samples`."""
    fine = any(n.type == "BEVEL" and not getattr(n, "mute", False) and ff.attached_sampler(n)
               for t in _node_trees(o) for n in t.nodes)
    return max(samples, ff.FINE_CHECK_SAMPLES) if fine else samples


def _bake_rows(groups, parts, frames, emit, *, base, res, samples, uv, reach, rise, cell,
               direct=False):
    """Bake each part's emission to its own UVs at `base` and each of `frames`, a neighbourhood at
    a time with everything out of reach hidden, and compare each frame with `base`.

    `emit` replaces each finish group's shader and, with `direct`, each part's copy of a measurable
    direct reader's surface (`direct_reads`). A neighbourhood keeps shown what its finish groups
    and direct readers reach (`ff.kept_box`).

    Parts gather in neighbourhoods on a grid of `cell` metres, or one part each when `cell` is
    None. Blender bakes each selected object in a session of its own, which compiles every shader
    the visible scene uses, so a smaller neighbourhood bakes faster and a larger one shares nothing.
    Parts baked at more samples than `samples` (`_check_samples`) gather apart from the rest, so
    the rest bake as they would alone. World and emitter sampling are off while it bakes.

    A part bakes at the frames it renders at (`_bake_frame`), and a part keyed out of the render
    at `base` compares with the first of `frames` it shows at. A part no baked frame shows, or one
    that renders where the view layer hides it, did not bake.

    Returns the rows (part, frame, mean, p99) in bake order, the parts that did not bake, each
    neighbourhood's (parts, objects shown) and the (part, frame) pairs keyed out of the render,
    which `forge.finish.keyed_samples` reads back. The scene, its materials and meshes are
    restored."""
    sc = bpy.context.scene
    keep_frame = sc.frame_current
    every = [o for o in sc.objects if o.type in RENDERED]
    entry = {o.name: o.hide_render for o in every}
    # Each object's reach over the baked frames it renders at, the first of them each part shows
    # at, and the parts gathered on a grid.
    spans, first_shown = {}, {}
    for f in (base, *frames):
        for name, (lo, hi, _) in boxes(every, f, lambda o: not o.hide_render).items():
            a, b = spans.get(name, (lo, hi))
            spans[name] = (np.minimum(a, lo), np.maximum(b, hi))
        for o in parts:
            if o.name not in first_shown and shows(o):
                first_shown[o.name] = f
    shown = [o for o in every if o.name in spans]
    rows, counts, keyed_out = [], [], []
    unbaked = {o.name for o in parts if o.name not in first_shown}
    parts = [o for o in parts if o.name in first_shown]
    cells = {}
    for o in parts:
        lo, hi = spans[o.name]
        key = o.name if cell is None else tuple(np.floor((lo + hi) / 2 / cell).astype(int))
        cells.setdefault((key, _check_samples(o, samples)), []).append(o)
    keep = (sc.render.engine, sc.cycles.samples, sc.render.bake.margin)
    world = sc.world
    sampling = (world and world.cycles.sampling_method,
                [(m, m.cycles.emission_sampling) for m in bpy.data.materials])
    hidden = {o.name: entry[o.name] for o in shown}
    wired, slots, images, uvs, temp, made, added = [], [], {}, [], [], [], []
    try:
        # An emission bake reads each surface's own emission and samples no light, yet each part's
        # session built the world's importance map and a light tree over every emitting surface,
        # about a third of its time. The copies made below inherit this.
        if world:
            world.cycles.sampling_method = "NONE"
        for m, _ in sampling[1]:
            m.cycles.emission_sampling = "NONE"
        for g in groups:
            pb = next(n for n in g.nodes if n.type == "BSDF_PRINCIPLED")
            out = next(n for n in g.nodes if n.type == "GROUP_OUTPUT")
            shader = out.inputs["Shader"].links[0].from_socket
            em = g.nodes.new("ShaderNodeEmission")
            sock, extra = emit(g, pb, made)
            g.links.new(sock, em.inputs["Color"])
            g.links.new(em.outputs["Emission"], out.inputs["Shader"])
            wired.append((g, out, shader))
            added += [(g, n) for n in (em, *extra)]
        sites = {m: far for m, (_, measurable, far) in direct_reads(groups).items()
                 if measurable} if direct else {}
        far_of = {o.name: max([sites[s.material] for s in o.material_slots if s.material in sites],
                              default=0.0) for o in parts}
        for o in parts:
            img = images[o.name] = bpy.data.images.new(f"finish-{o.name}", res, res, alpha=True, float_buffer=True)
            for i, slot in enumerate(o.material_slots):
                if slot.material is None:
                    continue
                reader = slot.material in sites
                slots.append((o, i, slot.link, slot.material))
                m = slot.material.copy()
                temp.append(m)
                slot.link = "OBJECT"
                slot.material = m
                if reader:
                    # The copy goes with its nodes, so nothing here is listed for removal.
                    pb, surface = _surface_bsdf(m.node_tree)
                    em = m.node_tree.nodes.new("ShaderNodeEmission")
                    sock, _ = emit(m.node_tree, pb, [])
                    m.node_tree.links.new(sock, em.inputs["Color"])
                    m.node_tree.links.new(em.outputs["Emission"], surface.inputs["Surface"])
                tn = m.node_tree.nodes.new("ShaderNodeTexImage")
                tn.image = img
                for n in m.node_tree.nodes:
                    n.select = False
                tn.select = True
                m.node_tree.nodes.active = tn
            # Each part is unwrapped on its own, so it fills its own image.
            me = o.data
            if any(me is u[0] for u in uvs):
                continue
            uvs.append((me, me.uv_layers.active.name if me.uv_layers.active else None,
                        next((u.name for u in me.uv_layers if u.active_render), None)))
            me.uv_layers.active = me.uv_layers.new(name=uv)
            # Edit mode needs the part enabled in viewports, so a part keyed out here unwraps at
            # the first baked frame it shows at.
            if not shows(o):
                sc.frame_set(first_shown[o.name])
            for x in sc.objects:
                x.select_set(x is o)
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=0.003)
            bpy.ops.object.mode_set(mode="OBJECT")
        sc.render.engine, sc.cycles.samples, sc.render.bake.margin = "CYCLES", samples, 0
        blank = np.zeros(res * res * 4, np.float32)
        # Each part compares with the first frame it shows at, which is `base` unless keys hide it
        # there; once that frame passes, a failed bake leaves the part without a reference.
        first, opened = {}, set()
        for (_, cell_samples), group in cells.items():
            sc.cycles.samples = cell_samples
            lo, hi = ff.kept_box(np.min([spans[o.name][0] for o in group], 0),
                                 np.max([spans[o.name][1] for o in group], 0),
                                 reach, rise, max(far_of[o.name] for o in group))
            near = 0
            for o in shown:
                a, b = spans[o.name]
                o.hide_render = hidden[o.name] or bool((a > hi).any() or (b < lo).any())
                near += not o.hide_render
            counts.append((len(group), near))
            for f in (base, *frames):
                sc.frame_set(f)
                texels, blocked, off = _bake_frame(group, images, uv, blank)
                unbaked.update(blocked)
                keyed_out += [(name, f) for name in off]
                for name, a in texels.items():
                    if not ff.baked(a, res):
                        unbaked.add(name)
                    elif name not in opened:
                        first[name] = a
                    elif name in first:
                        d = ff.change(a, first[name])
                        if d is None:
                            unbaked.add(name)
                        else:
                            rows.append((name, f, *d))
                opened.update(texels, blocked)
    finally:
        for name, state in hidden.items():
            bpy.data.objects[name].hide_render = state
        for g, out, shader in wired:
            g.links.new(shader, out.inputs["Shader"])
        for tree, n in added:
            tree.nodes.remove(n)
        for v in made:
            v.id_data.nodes.remove(v)
        for o, i, link, mat in reversed(slots):
            o.material_slots[i].material = mat if link == "OBJECT" else None
            o.material_slots[i].link = link
        for m in temp:
            bpy.data.materials.remove(m)
        for img in images.values():
            bpy.data.images.remove(img)
        for me, active, render in uvs:
            if uv in me.uv_layers:
                me.uv_layers.remove(me.uv_layers[uv])
            if active:
                me.uv_layers.active = me.uv_layers[active]
            if render:
                me.uv_layers[render].active_render = True
        for o in sc.objects:
            o.select_set(False)
        sc.render.engine, sc.cycles.samples, sc.render.bake.margin = keep
        if world:
            world.cycles.sampling_method = sampling[0]
        for m, state in sampling[1]:
            m.cycles.emission_sampling = state
        sc.frame_set(keep_frame)
    return rows, unbaked, counts, keyed_out


def wear_hold(groups=None, scan=range(4, 64, 4), *, rest: int = 0, pick: int = 2,
              mean: float = ff.WEAR_MEAN, p99: float = ff.WEAR_P99, res: int = CHECK_RES,
              samples: int = CHECK_SAMPLES, uv: str = CHECK_UV, reach: float = REACH,
              rise: float = RISE, cell: float = CELL, direct: bool | None = None,
              every: bool = False, deforming: bool = False, parts=None,
              rows_out: list | None = None) -> dict:
    """Every moving part's colour value, roughness and metal hold still on it through the loop.

    `groups` names the finish groups (default `finish_groups()`); `scan` is the frames the motion
    is read at, of which the `pick` that carry it furthest are baked against `rest`. `direct`, by
    default on when `groups` is None, adds the parts whose materials read the world outside the
    groups (`direct_reads`). A part fails when, at either frame, its mean change passes `mean` or
    its 99th percentile passes `p99`, in 0-255 levels, or when no check can bake it
    (`unmeasured`); each part reports its frame nearest failing. With `every` it bakes every one
    of `scan` in place of the picked frames; `deforming` passes to `moving_parts`. Named `parts`
    keep only those of the moving parts, and the frames are picked over their motion, or over all
    the moving parts' when none of them travels. A part that reads an attached Bevel bakes at
    more than `samples` (`_check_samples`). `rows_out`, when given, receives every (part,
    frame, mean, p99) row."""
    t0 = time.time()
    direct = groups is None if direct is None else direct
    groups = finish_groups(groups)
    named = parts
    parts, frames = moving_parts(groups, tuple(scan), pick=pick, rest=rest, direct=direct,
                                 deforming=deforming)
    if named is not None:
        parts = [o for o in parts if o.name in set(named)]
        frames = motion(parts, tuple(scan), pick=pick, rest=rest)[1] or frames
    if every:
        frames = tuple(scan)
    rows, unbaked, counts, keyed_out = _bake_rows(
        groups, parts, frames, _wear_emit, base=rest, res=res, samples=samples, uv=uv, reach=reach,
        rise=rise, cell=cell, direct=direct)
    blind = unmeasured(parts, groups, direct)
    if rows_out is not None:
        rows_out.extend(rows)
    worst = ff.worst_by_limit(rows, mean, p99)
    bad = ff.failures(worst, mean, p99)
    return {"status": "PASS" if worst and not bad and not unbaked and not blind else "FAIL",
            "measurements": {"moving_parts": len(parts), "frames": [rest, *frames],
                             "measured_parts": sorted({row[0] for row in rows}),
                             "sample_count": len(rows),
                             "limits": {"mean": mean, "p99": p99},
                             "failures": bad, "unbaked": sorted(unbaked), "unmeasured": blind,
                             "keyed_out": sorted([name, f] for name, f in keyed_out),
                             "largest (mean, p99, frame)": ff.largest(worst),
                             "neighbourhoods (parts, objects shown)": counts,
                             "seconds": round(time.time() - t0, 1)}}


def texture_swim(groups=None, frames=range(1, 64), *, scan=None, rest: int = 0,
                 mean: float = ff.SWIM_MEAN, p99: float = ff.SWIM_P99, res: int = CHECK_RES,
                 samples: int = CHECK_SAMPLES, uv: str = CHECK_UV, reach: float = REACH,
                 rise: float = RISE, cell: float | None = None, parts=None,
                 rows_out: list | None = None, direct: bool | None = None,
                 deforming: bool = False) -> dict:
    """Every moving part's shaded albedo holds still on it at each of `frames` against `rest`, or
    against the first of them it shows at when keys hide it at `rest` (`_bake_rows`).

    A part fails when, at any frame, its mean change passes `mean` or its 99th percentile passes
    `p99`, in 0-255 levels, or when no check can bake it (`unmeasured`); each part reports its
    frame nearest failing. The parts are those of `groups` that move at any of `scan` (default
    `frames`), with the direct readers as `wear_hold` takes them, or the named `parts`; with
    `deforming`, also the parts `moving_parts` adds for it. Each bakes alone with its reach shown,
    at more than `samples` when it reads an attached Bevel (`_check_samples`). `rows_out`, when
    given, receives every (part, frame, mean, p99) row."""
    t0 = time.time()
    frames = tuple(frames)
    direct = groups is None if direct is None else direct
    groups = finish_groups(groups)
    found, _ = moving_parts(groups, tuple(scan) if scan is not None else frames, rest=rest,
                            direct=direct, deforming=deforming)
    if parts is not None:
        found = [o for o in found if o.name in set(parts)]
    rows, unbaked, counts, keyed_out = _bake_rows(
        groups, found, frames, _albedo_emit, base=rest, res=res, samples=samples, uv=uv, reach=reach,
        rise=rise, cell=cell, direct=direct)
    blind = unmeasured(found, groups, direct)
    if rows_out is not None:
        rows_out.extend(rows)
    worst = ff.worst_by_limit(rows, mean, p99)
    bad = ff.failures(worst, mean, p99)
    shown = sorted(n for _, n in counts)
    return {"status": "PASS" if worst and not bad and not unbaked and not blind else "FAIL",
            "measurements": {"moving_parts": len(found), "base": rest, "frames": list(frames),
                             "measured_parts": sorted({row[0] for row in rows}),
                             "sample_count": len(rows),
                             "limits": {"mean": mean, "p99": p99},
                             "failures": bad, "unbaked": sorted(unbaked), "unmeasured": blind,
                             "keyed_out": sorted([name, f] for name, f in keyed_out),
                             "largest (mean, p99, frame)": ff.largest(worst),
                             "objects shown per bake (least, median, most)":
                                 [shown[0], shown[len(shown) // 2], shown[-1]] if shown else [],
                             "seconds": round(time.time() - t0, 1)}}


# --- The baked finish ----------------------------------------------------------------------------

def _ancestors(ob):
    out = []
    while ob.parent:
        ob = ob.parent
        out.append(ob)
    return out


def _worlds(obs, frame):
    bpy.context.scene.frame_set(frame)
    dg = bpy.context.evaluated_depsgraph_get()
    return {o.name: np.array(o.evaluated_get(dg).matrix_world) for o in obs}


def _own_fcurves(ob):
    ad = ob.animation_data
    if not (ad and ad.action and ad.action_slot):
        return []
    return [fc for layer in ad.action.layers for strip in layer.strips
            for bag in [strip.channelbag(ad.action_slot)] if bag for fc in bag.fcurves]


_CREASE = float(np.cos(radians(30.0)))
"""Faces meeting at a sharper angle than this, or marked sharp, or of different materials, meet
on a crease, which a representative region crosses last."""


def _orbits(members, turn, at0):
    """The set's faces under one loop's `turn`: whether each is its orbit's representative, for
    every other face the representative's corner each of its corners copies, by object pair, each
    face's power, the turns that carry its representative onto it (`ff.orbit_powers`), and by
    object the metres of edge between faces of different powers."""
    from mathutils.kdtree import KDTree
    faces, centres, pos, pairs, edges = [], [], {}, [], []
    for o in members:
        me = o.data
        base = len(faces)
        co = np.empty(3 * len(me.vertices), np.float32)
        me.vertices.foreach_get("co", co)
        world = co.reshape(-1, 3) @ at0[o.name][:3, :3].T + at0[o.name][:3, 3]
        lv = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get("vertex_index", lv)
        pos[o.name] = world[lv]
        starts, totals = (np.empty(len(me.polygons), np.int32) for _ in range(2))
        me.polygons.foreach_get("loop_start", starts)
        me.polygons.foreach_get("loop_total", totals)
        mats = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", mats)
        centres.append(np.add.reduceat(pos[o.name], starts) / totals[:, None])
        faces += [(o, int(s), int(t), o.material_slots[m].material if o.material_slots else None)
                  for s, t, m in zip(starts, totals, mats)]
        # Faces that share an edge, at the distance between their centres, ten times over a crease.
        le = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get("edge_index", le)
        order = np.argsort(le, kind="stable")
        e, f = le[order], np.repeat(np.arange(len(me.polygons)), totals)[order]
        same = (e[1:] == e[:-1]) & (f[1:] != f[:-1])
        a, b, e = f[:-1][same], f[1:][same], e[1:][same]
        normal = np.empty(3 * len(me.polygons), np.float32)
        me.polygons.foreach_get("normal", normal)
        normal = normal.reshape(-1, 3)
        crease = ((normal[a] * normal[b]).sum(axis=1) < _CREASE) | (mats[a] != mats[b])
        sharp = me.attributes.get("sharp_edge")
        if sharp is not None and sharp.domain == "EDGE":
            flags = np.zeros(len(me.edges), bool)
            sharp.data.foreach_get("value", flags)
            crease |= flags[e]
        ev = np.empty(2 * len(me.edges), np.int32)
        me.edges.foreach_get("vertices", ev)
        ev = ev.reshape(-1, 2)[e]
        gap = np.linalg.norm(centres[-1][a] - centres[-1][b], axis=1)
        pairs += zip((base + a).tolist(), (base + b).tolist(), (gap * np.where(crease, 10.0, 1.0)).tolist())
        edges.append((o.name, base + a, base + b, np.linalg.norm(world[ev[:, 0]] - world[ev[:, 1]], axis=1)))
    centres = np.concatenate(centres)
    tree = KDTree(len(faces))
    for i, c in enumerate(centres):
        tree.insert(c, i)
    tree.balance()
    sigma = np.empty(len(faces), np.int64)
    for i, c in enumerate(centres @ turn[:3, :3].T + turn[:3, 3]):
        _, j, d = tree.find(c)
        if d >= 1e-3:
            raise ValueError(f"{faces[i][0].name} face {i} has no image under the loop's turn")
        sigma[i] = j
    if len(set(sigma.tolist())) != len(faces):
        raise ValueError("the loop's turn does not map the set's faces one to one")
    rep, power = ff.orbit_powers(sigma.tolist(), pairs)
    copies = {}
    for g in np.flatnonzero(rep != np.arange(len(faces))):
        (go, gs, gt, gm), (fo, fs, ft, fm) = faces[g], faces[rep[g]]
        if gt != ft or gm != fm:
            raise ValueError(f"{go.name} differs from the face it lands on")
        step = np.linalg.matrix_power(turn, int(power[g]))
        d = np.linalg.norm(pos[go.name][gs:gs + gt, None]
                           - (pos[fo.name][fs:fs + ft] @ step[:3, :3].T + step[:3, 3])[None], axis=2)
        if d.min(axis=1).max() >= 1e-3:
            raise ValueError(f"{go.name} corners do not land on the face they turn onto")
        pair = copies.setdefault((go.name, fo.name), ([], []))
        pair[0].append(gs + np.arange(gt))
        pair[1].append(fs + d.argmin(axis=1))
    is_rep, powers, k = {}, {}, 0
    for o in members:
        n = len(o.data.polygons)
        is_rep[o.name], powers[o.name] = rep[k:k + n] == np.arange(k, k + n), power[k:k + n]
        k += n
    seams = {name: round(float(length[power[a] != power[b]].sum()), 3)
             for name, a, b, length in edges}
    return (is_rep, {key: (np.concatenate(a), np.concatenate(b)) for key, (a, b) in copies.items()},
            powers, {name: m for name, m in seams.items() if m})


# --- The world-read rest bake ----------------------------------------------------------------------

def _site(m, groups):
    """Where material `m`'s measured inputs are: the Principled BSDF of the finish group of
    `groups` feeding its surface, inside that group, or the Principled BSDF that is its surface.
    Returns the BSDF and the group nodes it sits in, or None when neither drives the surface."""
    tree = m.node_tree
    out = tree.get_output_node("CYCLES") if tree else None
    fed = ff.feeder(out.inputs["Surface"]) if out is not None else None
    if fed is None:
        return None
    node = fed[0]
    if node.type == "GROUP" and node.node_tree in groups:
        found = _principled(node.node_tree)
        return (found[0], (node,)) if found else None
    return (node, ()) if node.type == "BSDF_PRINCIPLED" else None


def _plan_input(m, groups):
    """Material `m`'s entry for `ff.plan_rest_reads`, or None when it has no site (`_site`). Its
    live shading paths take the AOV outputs a view layer receives, as `certify` does."""
    found = _site(m, groups)
    if found is None:
        return None
    pb, ctx = found
    out = m.node_tree.get_output_node("CYCLES")
    aovs = {a.name for layer in bpy.context.scene.view_layers for a in layer.aovs}
    other = [(s, ctx) for s in pb.inputs if s.name not in ff.MEASURED]
    other += [(out.inputs[n], ()) for n in ("Volume", "Displacement") if n in out.inputs]
    other += [(s, ()) for n in m.node_tree.nodes
              if n.type == "OUTPUT_AOV" and n.aov_name in aovs for s in n.inputs]
    return m.name, m.node_tree, [(pb.inputs[s], ctx) for s in ff.MEASURED], other


_TEMP = ff.TAG + "bake:"
"""The name prefix of the nodes only the bake reads, which it removes when done."""


def _tagged(tree, kind: str, name: str):
    node = tree.nodes.new(kind)
    node.name = f"{ff.TAG}{name}"
    return node


def _attribute(tree, name: str, cache: dict, label: str = "attribute"):
    """A tagged geometry Attribute node reading `name` in `tree`, one per tree and name."""
    key = (tree.as_pointer(), name)
    if key not in cache:
        cache[key] = _tagged(tree, "ShaderNodeAttribute", label)
        cache[key].attribute_type, cache[key].attribute_name = "GEOMETRY", name
    return cache[key]


def _route(sock, ctx, made: dict):
    """Output `sock` inside group nodes `ctx` carried out to the material's tree through a tagged
    output on each group, recorded in `made` by tree and socket; returns the socket there."""
    for node in reversed(ctx):
        tree = node.node_tree
        key = (tree.as_pointer(), sock.as_pointer())
        if key not in made:
            kind = "NodeSocketFloat" if ff.width(sock) == 1 else "NodeSocketVector"
            item = tree.interface.new_socket(f"{ff.TAG}{len(made)}", in_out="OUTPUT",
                                             socket_type=kind)
            gout = next(n for n in tree.nodes if n.type == "GROUP_OUTPUT" and n.is_active_output)
            tree.links.new(sock, ff.by_identifier(gout.inputs, item.identifier))
            made[key] = (tree, item)
        sock = ff.by_identifier(node.outputs, made[key][1].identifier)
    return sock


def _unroute(made: dict) -> None:
    for tree, item in made.values():
        tree.interface.remove(item)
    made.clear()


def _channels(chans: dict, slot: int, sock, tree) -> None:
    """Record `sock` at channel `slot` of `chans`, a vector's components at `slot` to `slot` + 2."""
    if ff.width(sock) == 1:
        chans[slot] = sock
        return
    sep = _tagged(tree, "ShaderNodeSeparateXYZ", "bake:channels")
    tree.links.new(sock, sep.inputs[0])
    for i in range(3):
        chans[slot + i] = sep.outputs[i]


def _splice(tree, sock, live, baked, selector, kind: str):
    """Feed input `sock` a tagged Mix of `live` and `baked` by `selector`; returns the Mix."""
    mix = _tagged(tree, "ShaderNodeMix", ff.SPLICE[len(ff.TAG):])
    mix.data_type = kind
    a, b = ff.MIX_AB[kind]
    tree.links.new(selector, mix.inputs[0])
    tree.links.new(live, mix.inputs[a])
    tree.links.new(baked, mix.inputs[b])
    tree.links.new(mix.outputs[ff.MIX_OUT[kind]], sock)
    return mix


def _affine(tree, cols, vec, start):
    """`cols[0] x + cols[1] y + cols[2] z + start` in `tree` for the components of vector output
    `vec`, through tagged nodes. Each column and `start` is a vector output or a constant; `start`
    None is zero. Returns the output."""
    sep = _tagged(tree, "ShaderNodeSeparateXYZ", "frame")
    tree.links.new(vec, sep.inputs[0])
    out = start
    for c, col in enumerate(cols):
        step = _tagged(tree, "ShaderNodeVectorMath", "frame")
        step.operation = "MULTIPLY_ADD"
        for sock, value in ((step.inputs[0], col), (step.inputs[2], out)):
            if value is None:
                sock.default_value = (0.0, 0.0, 0.0)
            elif isinstance(value, tuple):
                sock.default_value = value
            else:
                tree.links.new(value, sock)
        tree.links.new(sep.outputs[c], step.inputs[1])
        out = step.outputs[0]
    return out


def _bend(tree, a, n, v):
    """`v` turned by the least rotation carrying unit vector output `a` onto unit vector output
    `n`, through tagged nodes: v c + w x v + w (w . v) / (1 + c), with c = a . n and w = a x n.
    Returns the output."""
    def node(kind, op, *ins):
        made = _tagged(tree, kind, "turn")
        made.operation = op
        for i, value in enumerate(ins):
            if isinstance(value, float):
                made.inputs[i].default_value = value
            elif value is not None:
                tree.links.new(value, made.inputs[i])
        return made.outputs["Value" if op == "DOT_PRODUCT" or kind == "ShaderNodeMath" else 0]

    vec = "ShaderNodeVectorMath"
    c = node(vec, "DOT_PRODUCT", a, n)
    w = node(vec, "CROSS_PRODUCT", a, n)
    k = node("ShaderNodeMath", "DIVIDE", node(vec, "DOT_PRODUCT", w, v),
             node("ShaderNodeMath", "ADD", 1.0, c))
    along = node(vec, "ADD", node(vec, "SCALE", v, None, None, c), node(vec, "CROSS_PRODUCT", w, v))
    return node(vec, "ADD", along, node(vec, "SCALE", w, None, None, k))


def _uv_of(me, name: str) -> np.ndarray:
    co = np.empty(2 * len(me.loops), np.float32)
    me.uv_layers[name].data.foreach_get("uv", co)
    return co.reshape(-1, 2)


def _faces(me) -> tuple[np.ndarray, np.ndarray]:
    starts, totals = (np.empty(len(me.polygons), np.int32) for _ in range(2))
    me.polygons.foreach_get("loop_start", starts)
    me.polygons.foreach_get("loop_total", totals)
    return starts, totals


def _face_faults(o, uv: str, chosen, safe, have, covered, origin: str) -> np.ndarray:
    """Per face of `o`'s mesh, whether a triangle its evaluated mesh grows from a `chosen` face
    would read an unfinished texel through UV map `uv` (`ff.footprint_faults`,
    `ff.degenerate_faults`) or covers an unbaked one (`ff.holes`), as `certify` reads it. Each
    face carries its own index in face attribute `origin`, which a modifier's faces take from the
    faces they grow from."""
    o.data.update()
    me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    size = have.shape[0]
    grown = np.empty(len(me.polygons), np.int32)
    me.attributes[origin].data.foreach_get("value", grown)
    T = len(me.loop_triangles)
    loops, poly = np.empty(3 * T, np.int32), np.empty(T, np.int32)
    me.loop_triangles.foreach_get("loops", loops)
    me.loop_triangles.foreach_get("polygon_index", poly)
    from_face = grown[poly]
    pick = chosen[from_face]
    c = _uv_of(me, uv)[loops.reshape(-1, 3)[pick]].astype(np.float64) * size
    a, b, d = c[:, 0], c[:, 1], c[:, 2]
    bad = (ff.footprint_faults(a, b, d, safe) | ff.holes(a, b, d, have)
           | ff.degenerate_faults(a, b, d, covered))
    out = np.zeros(len(o.data.polygons), bool)
    out[from_face[pick][bad]] = True
    return out


def _reads_at_rest(entry, attached=()) -> bool:
    """Whether the measured inputs of a material planned from `entry` (`_plan_input`) take a world
    read or a read of the part's own geometry (`ff.own_read`) that is not attached to the part
    (`ff.attached_sampler`), which the rest bake replaces. `attached` names the objects whose
    Object coordinates read the part (`attached_objects`)."""
    own = []
    return bool(ff.world_reads(entry[2], own=own, attached=attached)
                or any(not ff.attached_sampler(n) for n in own))


def _select_only(obs) -> None:
    """Select exactly `obs`, the first active. Each is selected itself first: a view layer lists
    the objects linked since it last synced only once something syncs it, as selecting one does."""
    layer = bpy.context.view_layer
    for ob in obs:
        ob.select_set(True)
    for ob in layer.objects:
        ob.select_set(ob in obs)
    layer.objects.active = obs[0]


def _stand_in(name: str, parts, dg, layers, part: str, gap: float | None = None):
    """One world-space object joined from `parts` as they evaluate now, keeping UV maps `layers`,
    each face carrying its part's number, counted from 1, in face attribute `part`. Given `gap`,
    each part is moved, unturned, into a cell of its own on a grid, `gap` metres clear of every
    other."""
    sc = bpy.context.scene
    target = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    for layer in layers:
        target.data.uv_layers.new(name=layer)
    sc.collection.objects.link(target)
    obs = [target]
    evals = [o.evaluated_get(dg) for o in parts]
    shift = [Matrix()] * len(parts)
    if gap is not None:
        low = [np.array([e.matrix_world @ Vector(b) for b in e.bound_box]) for e in evals]
        cell = max(float(np.ptp(c, axis=0).max()) for c in low) + gap
        side = max(1, int(np.ceil(len(parts) ** (1 / 3) - 1e-9)))
        for n, c in enumerate(low):
            at = np.array([n % side, n // side % side, n // side // side]) * cell
            shift[n] = Matrix.Translation(Vector(at - c.min(axis=0)))
    for n, (o, e) in enumerate(zip(parts, evals), 1):
        me = bpy.data.meshes.new_from_object(e, preserve_all_data_layers=True, depsgraph=dg)
        me.materials.clear()
        for s in o.material_slots:
            me.materials.append(s.material)
        me.attributes.new(part, "FLOAT", "FACE").data.foreach_set(
            "value", np.full(len(me.polygons), n, np.float32))
        ob = bpy.data.objects.new(f"{name}_{n}", me)
        ob.matrix_world = shift[n - 1] @ e.matrix_world
        sc.collection.objects.link(ob)
        obs.append(ob)
    _select_only(obs)
    meshes = [ob.data for ob in obs[1:]]
    bpy.ops.object.join()
    target.select_set(False)
    for me in meshes:
        if me.users == 0:
            bpy.data.meshes.remove(me)
    if (any(layer not in target.data.uv_layers for layer in layers)
            or part not in target.data.attributes or not len(target.data.polygons)):
        raise ValueError(f"{name} joined without its UV maps, part numbers or faces")
    return target


def _drop_object(ob) -> None:
    me = ob.data
    bpy.data.objects.remove(ob)
    if me.users == 0:
        bpy.data.meshes.remove(me)


def _bake_image(obs, img, targets, uv_layer: str) -> np.ndarray:
    """Bake the emission of `obs` into `img` from transparent; returns its RGBA texels."""
    px = np.zeros(img.size[0] * img.size[1] * 4, np.float32)
    img.pixels.foreach_set(px)
    for tn in targets.values():
        tn.image = img
    _select_only(obs)
    with gpu_queue.hold():
        bpy.ops.object.bake(type="EMIT", target="IMAGE_TEXTURES", margin=0, use_clear=False,
                            use_selected_to_active=False, uv_layer=uv_layer)
    img.pixels.foreach_get(px)
    return px


SELF_TOLERANCE = 0.002
"""Metres: a ray's hit this close to the texel's own part hits that part."""


def bake_world_reads(parts, groups, *, loop: int, rest: int = 0, res: int = 1024,
                     uv: str = "forge_rest", on: str = "forge_rest_on",
                     frame: str = "forge_rest_frame", margin: int = 2, samples: int = 64,
                     readback_samples: int = 8) -> dict:
    """Bake what each moving part's finish reads of the world, once, at rest, and keep the rest
    of the finish live.

    `parts` are the moving parts (`moving_parts`, direct readers included), each with a mesh of
    its own; `groups` names their finish groups. Each material whose measured inputs read the
    world, inside the finish group feeding its surface or on the surface's own Principled BSDF,
    is planned by `ff.plan_rest_reads`:

    - occlusion and ray casts, with the arithmetic over them alone, bake at rest into float
      images `<uv>_rest_<k>`, three channels each, on UV map `uv`; the finish reads them there on
      faces where face attribute `on` is 1;
    - a point's world position and facing take their value in a rest frame whose columns face
      attributes `<frame>_x`, `_y`, `_z` and `_t` hold, and another object's coordinates are that
      object's view, at rest, of the point there;
    - a read of the part's own geometry (`ff.own_read`) bakes at rest into images after those, on
      the parts set apart, twice its reach clear of each other, and is spliced where it is made,
      so every consumer reads the bake. A Bevel normal turns with the part: its rest value is
      taken back to the object through the inverse rest frame, `<frame>_ix`, `_iy`, `_iz`, and
      out to the world as the object stands, then bent by the least rotation that carries the
      surface normal at rest, baked and turned the same way, onto the live one (`ff.TURN`).

    Noise, colour and edge maths stay live. The parts bake as one joined stand-in at rest. On an
    indexing set, whose loop turn carries each face onto another, each orbit has a representative
    face (`ff.orbit_powers`). Every face of the orbit bakes into a tile of its own at the
    representative's texels and the tiles are averaged, which is the mean over the places the set
    visits; and each face's rest frame is its representative's, so it reads the world as its
    representative does at rest. A read of the part's own geometry keeps the representative's tile
    alone, which its splice turns onto each face. These close the loop on the finish. Where faces
    of one mesh with different representatives meet, the frame changes: the report gives those
    seams in metres. On the stand-in every part is a ray's own object, so a ray's self hit counts
    only where its hit lies on the texel's own part. A face whose evaluated faces' filter
    footprints would read an unfinished texel is snapped to the texel centre of the nearest face
    that reads cleanly, and keeps the live finish when there is none.

    Faces a modifier adds take their UVs and face attributes from the faces they grow from, and
    `certify` checks what they read. It first takes any earlier rest bake off the parts' trees
    (`strip_rest_bake`). It raises when the plan refuses a read or a material reads the world with
    no site; and after the bake, when the images read back off it or the rest frame does not
    reproduce the live reads at rest. It packs the atlas's baked and finished texels in
    `<uv>_rest_mask` and records what it read in the scene property `ff.PROVENANCE`
    (`fingerprints`), which `certify` reads back. The scene is left at `rest`; the caller saves.

    Returns the report: parts by places visited, the frame seams, the slots and images, the share
    of the atlas used, faces snapped and left live, the self-hit correction, the readback, the
    frame check and seconds by phase."""
    from mathutils.bvhtree import BVHTree
    from mathutils.kdtree import KDTree
    began = clock = time.time()
    seconds = {}

    def lap(name):
        nonlocal clock
        seconds[name] = round(seconds.get(name, 0.0) + time.time() - clock, 1)
        clock = time.time()

    sc, layer = bpy.context.scene, bpy.context.view_layer
    groups = finish_groups(groups)
    parts = list(parts)
    shared = [o.name for o in parts if o.data.users != 1]
    if shared:
        raise ValueError(f"moving parts share meshes: {shared}")
    trees = {t.as_pointer(): t for o in parts for t in _node_trees(o)}
    report = {"stripped_splices": sum(strip_rest_bake(t) for t in trees.values())}

    # --- The plan, refused before anything bakes.
    mats = list({s.material.name: s.material for o in parts for s in o.material_slots
                 if s.material and s.material.node_tree}.values())
    entries, refusals = [], []
    for m in mats:
        entry = _plan_input(m, groups)
        if entry is None:
            met, reads, _, _ = _reads(m, groups)
            if met or reads:
                refusals.append(f"{m.name} reads the world, but neither a finish group nor a "
                                "Principled BSDF alone drives its surface")
        elif _reads_at_rest(entry):
            entries.append(entry)
    plan = ff.plan_rest_reads(entries)
    refusals += plan["refusals"]
    baked = {e[0] for e in entries}
    users = {name: [o for o in parts if any(s.material and s.material.name == name
                                            for s in o.material_slots)] for name in baked}
    if not entries and not refusals:
        refusals.append("no moving part's finish reads the world")
    if refusals:
        raise ValueError("the rest bake cannot replace these reads:\n  "
                         + "\n  ".join(sorted(set(refusals))))
    sc.frame_set(rest)
    lap("plan")

    # --- The places each part visits: the loop's net turn of it and of its ancestors.
    tracked = {x for o in parts for x in (o, *_ancestors(o))}
    at0, at1 = _worlds(tracked, rest), _worlds(tracked, rest + loop)
    net = {o.name: at1[o.name] @ np.linalg.inv(at0[o.name]) for o in tracked}
    count, pivot = {}, {}
    for o in parts:
        count[o.name] = ff.order(net[o.name])
        if not count[o.name]:
            raise ValueError(f"{o.name} never returns to its rest pose")
        if count[o.name] > 1:
            pivot[o.name] = [x for x in (o, *_ancestors(o)) if ff.order(net[x.name]) != 1][-1]
    pivots = set(pivot.values())
    if any(set(_ancestors(p)) & pivots for p in pivots):
        raise ValueError("indexing pivots are nested")
    tiles = max(count.values())
    report["places"] = {str(n): sum(1 for v in count.values() if v == n)
                        for n in sorted(set(count.values()))}
    is_rep = {o.name: np.ones(len(o.data.polygons), bool) for o in parts}
    power = {o.name: np.zeros(len(o.data.polygons), np.int64) for o in parts}
    copies, seams = {}, {}
    for p in pivots:
        found, pairs, pw, cut = _orbits([o for o in parts if pivot.get(o.name) is p], net[p.name], at0)
        is_rep.update(found)
        power.update(pw)
        copies.update(pairs)
        seams.update(cut)
    report["frame seams (m)"] = seams
    site = {}
    for o in parts:
        mi = np.empty(len(o.data.polygons), np.int32)
        o.data.polygons.foreach_get("material_index", mi)
        slots = np.array([bool(s.material) and s.material.name in baked
                          for s in o.material_slots] or [False])
        site[o.name] = slots[np.clip(mi, 0, len(slots) - 1)]
    sc.frame_set(rest)
    lap("orbits")

    # --- One atlas: each orbit's representative site face is unwrapped and the others take its
    # texels; every other face collapses to a point that covers no texel.
    bake_uv, part_attr = f"{uv}_bake", f"{uv}_part"
    keep_active = {}
    for ob in layer.objects:
        ob.select_set(ob in parts)
    layer.objects.active = parts[0]
    for ob in parts:
        me = ob.data
        keep_active[me.name] = (me.uv_layers.active.name if me.uv_layers.active else None,
                                next((u.name for u in me.uv_layers if u.active_render), None))
        for name in (uv, bake_uv):
            if name in me.uv_layers:
                me.uv_layers.remove(me.uv_layers[name])
        me.uv_layers.active = me.uv_layers.new(name=uv)
    # With selection sync on, selecting every UV selects every face, so the copies would be packed too.
    sync, sc.tool_settings.use_uv_select_sync = sc.tool_settings.use_uv_select_sync, False
    bpy.ops.object.mode_set(mode="EDIT")
    for ob in parts:
        bm = bmesh.from_edit_mesh(ob.data)
        bm.faces.ensure_lookup_table()
        for f in bm.faces:
            f.select_set(False)
        for i in np.flatnonzero(is_rep[ob.name] & site[ob.name]):
            bm.faces[i].select_set(True)
        bmesh.update_edit_mesh(ob.data)
    bpy.ops.uv.smart_project(angle_limit=radians(66), island_margin=0.0, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=False)
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(rotate=True, margin_method="FRACTION", margin=2 * margin / res)
    bpy.ops.object.mode_set(mode="OBJECT")
    sc.tool_settings.use_uv_select_sync = sync
    for ob in layer.objects:
        ob.select_set(False)

    def spread_copies():
        for (dst_name, src_name), (dst, src) in copies.items():
            to = _uv_of(bpy.data.objects[dst_name].data, uv)
            to[dst] = _uv_of(bpy.data.objects[src_name].data, uv)[src]
            bpy.data.objects[dst_name].data.uv_layers[uv].data.foreach_set("uv", to.ravel())

    for ob in parts:
        co = _uv_of(ob.data, uv)
        starts, totals = _faces(ob.data)
        co[~np.repeat(is_rep[ob.name] & site[ob.name], totals)] = 0.0
        ob.data.uv_layers[uv].data.foreach_set("uv", co.ravel())
    spread_copies()
    # The bake reads a copy of the atlas UVs with each face moved into the tile of its power.
    for ob in parts:
        co = _uv_of(ob.data, uv)
        _, totals = _faces(ob.data)
        co[:, 0] = (co[:, 0] + np.repeat(power[ob.name], totals)) / tiles
        ob.data.uv_layers.new(name=bake_uv).data.foreach_set("uv", co.ravel())
    lap("unwrap")

    # --- Channels: each scene splice's output, routed out to its material, then each ray's self
    # hit's part number and hit position, which only the bake reads.
    offset, stored = ff.pack_slots(plan["scene"], plan["trees"])
    cuts = {fk: e for fk, e in plan["scene"].items() if (e["node"].type, e["socket"].name) in ff.CUT}
    rays = list({(e["tree"].as_pointer(), e["node"].as_pointer()): fk for fk, e in cuts.items()}.values())
    part_slot = stored if rays else None
    ray_slot = {fk: stored + 1 + 3 * j for j, fk in enumerate(rays)}
    total = stored + (1 + 3 * len(rays) if rays else 0)
    # The parts' own reads bake after the rest, on whole images of their own, and are stored after
    # the scene's images.
    # A tree that turns a Bevel normal also stores its surface normal at rest, which the turn
    # bends onto the live one where the surface bends with its object still.
    normal_of = {}
    for e in [e for e in plan["own"].values() if e["kind"] == ff.DIRECTION]:
        t = e["tree"].as_pointer()
        if t not in normal_of:
            geo = _tagged(e["tree"], "ShaderNodeNewGeometry", "bake:normal")
            normal_of[t] = (t, "normal")
            plan["own"][normal_of[t]] = {"tree": e["tree"], "node": geo,
                                         "socket": geo.outputs["Normal"], "width": 3,
                                         "kind": None, "contexts": {}}
        plan["own"][normal_of[t]]["contexts"].update(e["contexts"])
    own_rel, own_stored = ff.pack_slots(plan["own"], plan["own_trees"])
    first_own, base_own = 3 * -(-total // 3), 3 * -(-stored // 3)
    passes = first_own // 3 + -(-own_stored // 3)
    turned = any(e["kind"] == ff.DIRECTION for e in plan["own"].values())
    report["slots"] = {"stored": stored, "rays": len(rays), "own": own_stored,
                       "baked images": passes}
    routed, attrs, hits, chans = {}, {}, {}, {}
    for key, mtree, _, _ in entries:
        ch = chans.setdefault(key, {})
        for fk, e in plan["scene"].items():
            if key in e["contexts"]:
                _channels(ch, offset[fk], _route(e["socket"], e["contexts"][key], routed), mtree)
        if rays:
            ch[part_slot] = _attribute(mtree, part_attr, attrs, "bake:part").outputs["Fac"]
        for fk in rays:
            e = plan["scene"][fk]
            if key not in e["contexts"]:
                continue
            if fk not in hits:
                hits[fk] = _tagged(e["tree"], "ShaderNodeVectorMath", "bake:hit")
                hits[fk].operation = "SCALE"
                e["tree"].links.new(e["node"].outputs["Hit Position"], hits[fk].inputs[0])
                e["tree"].links.new(e["socket"], hits[fk].inputs["Scale"])
            _channels(ch, ray_slot[fk], _route(hits[fk].outputs[0], e["contexts"][key], routed), mtree)
        for fk, e in plan["own"].items():
            if key in e["contexts"]:
                _channels(ch, first_own + own_rel[fk],
                          _route(e["socket"], e["contexts"][key], routed), mtree)
    emitters = {}
    for key, mtree, _, _ in entries:
        out = mtree.get_output_node("CYCLES")
        keep = next((lk.from_socket for lk in out.inputs["Surface"].links), None)
        comb = _tagged(mtree, "ShaderNodeCombineXYZ", "bake:emit")
        em = _tagged(mtree, "ShaderNodeEmission", "bake:emit")
        mtree.links.new(comb.outputs[0], em.inputs["Color"])
        emitters[key] = (mtree, comb, em, out, keep)

    def emit(k, ch_of):
        """Route channels 3k to 3k + 2 of `ch_of` to every baked material's surface."""
        for key, (mtree, comb, em, out, _) in emitters.items():
            for i in range(3):
                for lk in list(comb.inputs[i].links):
                    mtree.links.remove(lk)
                comb.inputs[i].default_value = 0.0
                s = ch_of.get(key, {}).get(3 * k + i)
                if s is not None:
                    mtree.links.new(s, comb.inputs[i])
            mtree.links.new(em.outputs["Emission"], out.inputs["Surface"])

    def unemit():
        for mtree, comb, em, out, keep in emitters.values():
            if keep is not None:
                mtree.links.new(keep, out.inputs["Surface"])
            else:
                for lk in list(out.inputs["Surface"].links):
                    mtree.links.remove(lk)

    targets = {}
    for m in mats:
        tn = _tagged(m.node_tree, "ShaderNodeTexImage", "bake:target")
        for nd in m.node_tree.nodes:
            nd.select = False
        tn.select = True
        m.node_tree.nodes.active = tn
        targets[m.name] = tn
    engine = sc.render.engine
    kept = (sc.cycles.samples, sc.cycles.sample_clamp_direct, sc.cycles.sample_clamp_indirect)
    sc.render.engine = "CYCLES"
    sc.cycles.samples, sc.cycles.sample_clamp_direct, sc.cycles.sample_clamp_indirect = samples, 0.0, 0.0
    lap("channels")

    # --- The bake: the scene's channels on one joined stand-in at rest, then the parts' own reads
    # on the parts set apart, far enough that none reads another. An own read keeps only the
    # representatives' tile: its value turns with the part, and the splice turns it.
    shown = [o for o in parts if not o.hide_render]
    temp = bpy.data.images.new(f"{ff.TAG}temp", tiles * res, res, alpha=True, float_buffer=True)
    keep_tiles = {part_slot} if rays else set()
    for fk in rays:
        keep_tiles |= {offset[fk], *range(ray_slot[fk], ray_slot[fk] + 3)}
    hit, mismatch, sums, per_tile, own_px, stand_ins = None, 0, {}, {}, {}, []
    # A plan of geometric reads alone stores nothing but still needs one bake for the coverage.
    for k in range(max(passes, 1)):
        if k in (0, first_own // 3):
            apart = k == first_own // 3
            for ob in stand_ins:
                ob.hide_render = True
            stand_ins.append(_stand_in(
                f"{ff.TAG}{'apart' if apart else 'stand_in'}", parts,
                bpy.context.evaluated_depsgraph_get(), (uv, bake_uv), part_attr,
                gap=2 * plan["own_reach"] + 0.01 if apart else None))
            for o in shown:
                o.hide_render = True
            lap("stand_in")
        emit(k, chans)
        px = _bake_image(stand_ins[-1:], temp, targets, bake_uv).reshape(res, tiles, res, 4)
        now = px[..., 3] > ff.COVERED
        if hit is None:
            hit = now
        else:
            mismatch += int((now != hit).sum())
        for c in range(3):
            slot = 3 * k + c
            if slot >= first_own:
                if slot - first_own < own_stored:
                    own_px[slot - first_own] = px[:, 0, :, c].copy()
                continue
            if slot >= total:
                break
            if slot in keep_tiles:
                per_tile[slot] = px[..., c].copy()
            if slot < stored:
                sums[slot] = np.where(hit, px[..., c], 0.0).sum(axis=1)
        lap("bake")
    if mismatch:
        raise ValueError(f"the channel bakes cover different texels ({mismatch})")
    unemit()
    for o in shown:
        o.hide_render = False
    for ob in stand_ins:
        _drop_object(ob)
    bpy.data.images.remove(temp)

    # --- Self hits on the stand-in are any hit: one counts where it lies on the texel's own part.
    self_report = {}
    if rays:
        ids = np.rint(per_tile[part_slot]).astype(int)
        if (hit & ((np.abs(per_tile[part_slot] - ids) > 0.01) | (ids < 1) | (ids > len(parts)))).any():
            raise ValueError("a baked texel carries no part number")
        dg = bpy.context.evaluated_depsgraph_get()
        bvh = {}
        for fk in rays:
            s = per_tile[offset[fk]]
            pos = np.stack([per_tile[ray_slot[fk] + i] for i in range(3)], -1)
            near = hit & (s > 1e-6)
            own = np.zeros(s.shape, bool)
            for n in np.unique(ids[near]):
                o = parts[n - 1]
                sel = np.argwhere(near & (ids == n))
                at = tuple(sel.T)
                inv = np.linalg.inv(at0[o.name])
                loc = (pos[at] / s[at][:, None]) @ inv[:3, :3].T + inv[:3, 3]
                tol = SELF_TOLERANCE / abs(np.linalg.det(at0[o.name][:3, :3])) ** (1 / 3)
                tree = bvh.setdefault(o.name, BVHTree.FromObject(o, dg))
                mine = np.array([tree.find_nearest(Vector(p), tol)[0] is not None for p in loc], bool)
                own[tuple(sel[mine].T)] = True
            sums[offset[fk]] = np.where(hit & own, s, 0.0).sum(axis=1)
            e = plan["scene"][fk]
            self_report[ff.label(e["node"], e["socket"])] = {"hits": int(near.sum()),
                                                               "own": int(own.sum())}
    lap("self_hit")

    # --- The tiles averaged, grown into the margin and stored.
    seen = hit.sum(axis=1)
    have = seen > 0
    vals = {}
    for k in range(-(-stored // 3)):
        v = np.zeros((res, res, 3), np.float32)
        for c in range(3):
            if 3 * k + c < stored:
                v[..., c] = np.where(have, sums[3 * k + c] / np.maximum(seen, 1), 0.0)
        vals[k] = v
    covered = ff.dilate(have, vals, margin)
    # The own reads hold the representatives' texels, grown over every texel the atlas holds.
    first = hit[:, 0, :]
    own_vals = {}
    for j in range(-(-own_stored // 3)):
        v = np.zeros((res, res, 3), np.float32)
        for c in range(3):
            if 3 * j + c < own_stored:
                v[..., c] = np.where(first, own_px[3 * j + c], 0.0)
        own_vals[base_own // 3 + j] = v
    if own_vals and (covered & ~ff.dilate(first, own_vals, margin + 1)).any():
        raise ValueError("the representatives' tile does not cover the atlas")
    vals.update(own_vals)
    kept_slots = set(range(stored)) | set(range(base_own, base_own + own_stored))
    images = []
    for k, v in vals.items():
        name = f"{uv}_rest_{k}"
        _drop_image(name)
        img = bpy.data.images.new(name, res, res, alpha=False, float_buffer=True)
        img.colorspace_settings.name = "Non-Color"
        img.pixels.foreach_set(np.concatenate([v, np.ones((res, res, 1), np.float32)], axis=2).ravel())
        img.pack()
        images.append(img)
    k = len(images)
    while bpy.data.images.get(f"{uv}_rest_{k}") is not None:
        _drop_image(f"{uv}_rest_{k}")
        k += 1
    _write_mask(f"{uv}_rest_mask", have, covered)
    report["atlas_used"] = round(float(have.mean()), 3)
    lap("store")

    # --- A face that would read an unfinished texel takes the nearest clean face's texel centre.
    safe = ff.safe_cells(covered)
    centre, cue, faulty = {}, {}, {}
    origin = f"{ff.TAG}face"
    for o in parts:
        o.data.attributes.new(origin, "INT", "FACE").data.foreach_set(
            "value", np.arange(len(o.data.polygons), dtype=np.int32))
    for o in parts:
        me, chosen = o.data, is_rep[o.name] & site[o.name]
        co = _uv_of(me, uv)
        starts, totals = _faces(me)
        faulty[o.name] = _face_faults(o, uv, chosen, safe, have, covered, origin)
        vco = np.empty(3 * len(me.vertices), np.float32)
        me.vertices.foreach_get("co", vco)
        lv = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get("vertex_index", lv)
        world = vco.reshape(-1, 3)[lv] @ at0[o.name][:3, :3].T + at0[o.name][:3, 3]
        centre[o.name] = np.add.reduceat(world, starts) / totals[:, None] if len(starts) else world[:0]
        cue[o.name] = np.add.reduceat(co, starts) / totals[:, None] if len(starts) else co[:0]
    clean = [(o.name, i) for o in parts
             for i in np.flatnonzero(is_rep[o.name] & site[o.name] & ~faulty[o.name])]
    snapped = {}
    if clean and any(f.any() for f in faulty.values()):
        def kd(items):
            t = KDTree(len(items))
            for j, (name, i) in enumerate(items):
                t.insert(centre[name][i], j)
            t.balance()
            return t, items
        anywhere = kd(clean)
        for o in parts:
            bad = np.flatnonzero(faulty[o.name])
            if not len(bad):
                continue
            mine = [c for c in clean if c[0] == o.name]
            tree, items = kd(mine) if mine else anywhere
            co = _uv_of(o.data, uv)
            starts, totals = _faces(o.data)
            for i in bad:
                _, j, _ = tree.find(centre[o.name][i])
                name, t = items[j]
                co[starts[i]:starts[i] + totals[i]] = (np.floor(cue[name][t] * res) + 0.5) / res
            o.data.uv_layers[uv].data.foreach_set("uv", co.ravel())
            snapped[o.name] = len(bad)
        spread_copies()
    # Each site face reads the atlas unless it still would read an unfinished texel.
    live = {}
    for o in parts:
        me = o.data
        faults = _face_faults(o, uv, site[o.name], safe, have, covered, origin)
        me.attributes.remove(me.attributes[origin])
        reads = (site[o.name] & ~faults).astype(np.float32)
        if (site[o.name] & faults).any():
            live[o.name] = int((site[o.name] & faults).sum())
        if on in me.attributes:
            me.attributes.remove(me.attributes[on])
        me.attributes.new(on, "FLOAT", "FACE").data.foreach_set("value", reads)
        me.uv_layers.remove(me.uv_layers[bake_uv])
        # Each face's frame is its representative's at rest: the face turned back its power.
        back = np.linalg.inv(net[pivot[o.name].name]) if o.name in pivot else np.eye(4)
        turns = np.stack([np.linalg.matrix_power(back, k) @ at0[o.name]
                          for k in range(int(power[o.name].max(initial=0)) + 1)])
        cols = turns[power[o.name]]
        inverse = np.linalg.inv(cols[:, :3, :3])
        for c, axis in enumerate(("x", "y", "z", "t", "ix", "iy", "iz")):
            name = f"{frame}_{axis}"
            if name in me.attributes:
                me.attributes.remove(me.attributes[name])
            if c > 3 and not turned:
                continue
            col = cols[:, :3, c] if c <= 3 else inverse[:, :, c - 4]
            me.attributes.new(name, "FLOAT_VECTOR", "FACE").data.foreach_set(
                "vector", col.astype(np.float32).ravel())
    report["snapped_faces"], report["live_faces"] = snapped, live
    for me_name, (active, render) in keep_active.items():
        me = bpy.data.meshes[me_name]
        if active:
            me.uv_layers.active = me.uv_layers[active]
        if render:
            me.uv_layers[render].active_render = True
    lap("snap")

    # --- The splices: each tree reads the images where a face carries them, and each geometric
    # read its rest-frame value.
    _unroute(routed)
    uv_nodes, image_nodes, value_of = {}, {}, {}

    def channel(tree, slot):
        """Channel `slot` of the images, read in `tree` through UV map `uv`."""
        k, c = divmod(slot, 3)
        t = tree.as_pointer()
        if t not in uv_nodes:
            uv_nodes[t] = _tagged(tree, "ShaderNodeUVMap", "uv")
            uv_nodes[t].uv_map = uv
        if (t, k) not in image_nodes:
            tex = _tagged(tree, "ShaderNodeTexImage", "texture")
            tex.image, tex.interpolation, tex.extension = images[k], "Linear", "EXTEND"
            tree.links.new(uv_nodes[t].outputs["UV"], tex.inputs["Vector"])
            image_nodes[t, k] = _tagged(tree, "ShaderNodeSeparateColor", "image")
            tree.links.new(tex.outputs["Color"], image_nodes[t, k].inputs["Color"])
        return image_nodes[t, k].outputs[c]

    def read(tree, slot, kind):
        """The value of Mix data type `kind` stored from channel `slot` on, read in `tree`."""
        if kind == "FLOAT":
            return channel(tree, slot)
        comb = _tagged(tree, "ShaderNodeCombineXYZ" if kind == "VECTOR"
                       else "ShaderNodeCombineColor", "value")
        for c in range(3):
            tree.links.new(channel(tree, slot + c), comb.inputs[c])
        return comb.outputs[0]

    for fk, e in plan["scene"].items():
        tree = e["tree"]
        kind = {"VECTOR": "VECTOR", "RGBA": "RGBA"}.get(e["socket"].type, "FLOAT")
        value = value_of[fk] = read(tree, offset[fk], kind)
        selector = _attribute(tree, on, attrs).outputs["Fac"]
        for sock in e["inputs"].values():
            _splice(tree, sock, e["socket"], value, selector, kind)
    # A point read in another object's frame is that object's view of the point's rest position,
    # with the object at rest.
    sources = {g["object"].name: g["object"] for g in plan["geo"] if g["object"] is not None}
    held = _worlds(set(sources.values()), rest) if sources else {}
    rest_of, positions, geo_values = {}, {}, []
    for g in plan["geo"]:
        tree, t, x = g["tree"], g["tree"].as_pointer(), g["object"]
        world = g["source"]
        if x is not None:
            if t not in positions:
                positions[t] = _tagged(tree, "ShaderNodeNewGeometry", "position").outputs["Position"]
            world = positions[t]
        key = (t, world.as_pointer(), g["kind"])
        if key not in rest_of:
            vt = _tagged(tree, "ShaderNodeVectorTransform", "frame")
            vt.convert_from, vt.convert_to = "WORLD", "OBJECT"
            vt.vector_type = "POINT" if g["kind"] == ff.POINT else "VECTOR"
            tree.links.new(world, vt.inputs[0])
            cols = [_attribute(tree, f"{frame}_{axis}", attrs).outputs["Vector"] for axis in "xyz"]
            start = (_attribute(tree, f"{frame}_t", attrs).outputs["Vector"]
                     if g["kind"] == ff.POINT else None)
            rest_of[key] = _affine(tree, cols, vt.outputs[0], start)
        value = rest_of[key]
        if x is not None:
            if (key, x.name) not in rest_of:
                inv = np.linalg.inv(held[x.name])
                rest_of[key, x.name] = _affine(tree, [tuple(inv[:3, c]) for c in range(3)], value,
                                               tuple(inv[:3, 3]))
            value = rest_of[key, x.name]
        geo_values.append((g, value, _splice(tree, g["input"], g["source"], value,
                                             _attribute(tree, on, attrs).outputs["Fac"], "VECTOR")))
    # A read of the part's own geometry is spliced where it is made, so every consumer, a geometric
    # splice's included, reads the splice. A Bevel normal turns from the face's rest frame to the
    # object's and out to the world as the object stands, then bends with its surface.
    own_value, turn_values, bends = {}, [], {}

    def turn(tree, value):
        """Baked world direction `value` turned from the face's rest frame to the object's and out
        to the world as the object stands."""
        back = [_attribute(tree, f"{frame}_i{axis}", attrs).outputs["Vector"] for axis in "xyz"]
        vt = _tagged(tree, "ShaderNodeVectorTransform", "turn")
        vt.convert_from, vt.convert_to, vt.vector_type = "OBJECT", "WORLD", "VECTOR"
        tree.links.new(_affine(tree, back, value, None), vt.inputs[0])
        return vt.outputs[0]

    for fk, e in plan["own"].items():
        tree, sock = e["tree"], e["socket"]
        fed = [lk.to_socket for lk in sock.links if not lk.to_node.name.startswith(_TEMP)]
        if not fed:
            continue
        kind = {"VECTOR": "VECTOR", "RGBA": "RGBA"}.get(sock.type, "FLOAT")
        value = own_value[fk] = read(tree, base_own + own_rel[fk], kind)
        if e["kind"] == ff.DIRECTION:
            t = tree.as_pointer()
            if t not in bends:
                nk = normal_of[t]
                own_value[nk] = read(tree, base_own + own_rel[nk], "VECTOR")
                unit = _tagged(tree, "ShaderNodeVectorMath", "turn")
                unit.operation = "NORMALIZE"
                tree.links.new(turn(tree, own_value[nk]), unit.inputs[0])
                bends[t] = (unit.outputs[0],
                            _tagged(tree, "ShaderNodeNewGeometry", "turn").outputs["Normal"])
            rigid = turn(tree, value)
            turn_values.append((e, rigid, value))
            value = _bend(tree, *bends[t], rigid)
        mix = _splice(tree, fed[0], sock, value, _attribute(tree, on, attrs).outputs["Fac"], kind)
        if e["kind"] == ff.DIRECTION:
            mix.name = ff.TURN
        for s in fed[1:]:
            tree.links.new(mix.outputs[ff.MIX_OUT[kind]], s)
    lap("splice")

    # --- The images read back where the splices read them, against what they store: a miswired
    # channel or a misplaced face shows as a gap well over the image's own spread.
    sc.cycles.samples = readback_samples
    dg = bpy.context.evaluated_depsgraph_get()
    whole = _stand_in(f"{ff.TAG}readback", parts, dg, (uv,), part_attr)
    for o in shown:
        o.hide_render = True
    back = {}
    for key, mtree, _, _ in entries:
        ch = back.setdefault(key, {})
        for fk, e in plan["scene"].items():
            if key in e["contexts"]:
                _channels(ch, offset[fk], _route(value_of[fk], e["contexts"][key], routed), mtree)
        for fk, e in plan["own"].items():
            if key in e["contexts"] and fk in own_value:
                _channels(ch, base_own + own_rel[fk],
                          _route(own_value[fk], e["contexts"][key], routed), mtree)
    temp = bpy.data.images.new(f"{ff.TAG}readback", res, res, alpha=True, float_buffer=True)
    gaps, worst = {}, 0.0
    for k, v in vals.items():
        emit(k, back)
        px = _bake_image([whole], temp, targets, uv).reshape(res, res, 4)
        both = (px[..., 3] > ff.COVERED) & have
        for c in range(3):
            if 3 * k + c not in kept_slots or not both.any():
                continue
            spread = float(np.ptp(v[..., c][have])) if have.any() else 0.0
            gap = float(np.abs(px[..., c] - v[..., c])[both].mean())
            gaps[3 * k + c] = round(gap, 4)
            worst = max(worst, gap / max(spread, 1e-3))
    unemit()
    _unroute(routed)
    _drop_object(whole)
    for o in shown:
        o.hide_render = False
    report["readback (slot: mean gap)"] = gaps
    lap("readback")

    # --- The rest frame at rest is the live frame: on a part that visits one place, each
    # geometric splice's rest value against what it reads live, and a turned own read against
    # its baked value.
    def kind_of(g):
        return ("direction" if g["kind"] == ff.DIRECTION else "point"
                if g["object"] is None else "point in an object's frame")

    pairs = ([(kind_of(g), g, r, ff.feeder(mix.inputs[ff.MIX_AB["VECTOR"][0]])[1])
              for g, r, mix in geo_values]
             + [("turning direction", e, turn, baked) for e, turn, baked in turn_values])
    check = {}
    for kind in ("point", "point in an object's frame", "direction", "turning direction"):
        pick = next(((g, r, live, name, o) for k, g, r, live in pairs if k == kind
                     for name in g["contexts"] for o in users.get(name, ())
                     if count[o.name] == 1), None)
        if pick is None:
            continue
        g, r, live, name, o = pick
        tree = g["tree"]
        sub = _tagged(tree, "ShaderNodeVectorMath", "bake:check")
        sub.operation = "SUBTRACT"
        tree.links.new(r, sub.inputs[0])
        tree.links.new(live, sub.inputs[1])
        size = _tagged(tree, "ShaderNodeVectorMath", "bake:check")
        size.operation = "LENGTH"
        tree.links.new(sub.outputs[0], size.inputs[0])
        sock = _route(size.outputs["Value"], g["contexts"][name], routed)
        emit(0, {name: {0: sock}})
        px = _bake_image([o], temp, targets, uv).reshape(-1, 4)
        unemit()
        _unroute(routed)
        lit = px[:, 3] > ff.COVERED
        check[kind] = {"part": o.name,
                       "most": round(float(px[lit, 0].max()), 6) if lit.any() else None}
    report["frame_check"] = check or "no geometric splice on a part that visits one place"
    bpy.data.images.remove(temp)
    for t in trees.values():
        for n in [n for n in t.nodes if n.name.startswith(_TEMP)]:
            t.nodes.remove(n)
    sc.render.engine = engine
    sc.cycles.samples, sc.cycles.sample_clamp_direct, sc.cycles.sample_clamp_indirect = kept
    for ob in layer.objects:
        ob.select_set(False)
    lap("check")
    if worst > 0.02:
        raise ValueError(f"the images read back off their bake: {gaps}")
    if any(v["most"] is None or v["most"] > 1e-3 for v in check.values()):
        raise ValueError(f"the rest frame does not reproduce the live reads at rest: {check}")
    report["self_hit"] = self_report
    sc[ff.PROVENANCE] = json.dumps({
        "version": ff.BAKE_VERSION, "rest": rest, "loop": loop, "uv": uv, "on": on, "frame": frame,
        "parameters": {"res": res, "margin": margin, "samples": samples,
                       "readback_samples": readback_samples},
        "families": {"rest": f"{uv}_rest_mask"}, "images": [i.name for i in images],
        **fingerprints(parts, rest, loop, {o.name: "rest" for o in parts})})
    sc.frame_set(rest)
    lap("record")
    report["seconds"] = {**seconds, "total": round(time.time() - began, 1)}
    return report


# --- The certified rest bake (BRIEF C6) ----------------------------------------------------------
#
# `bake_world_reads` records what it read in the scene property `ff.PROVENANCE` and each atlas's
# texels in a mask image; `certify` reads both back on the saved source and refuses each moving
# part it cannot certify with reasons from `ff.REASONS`.

_ATLAS_NODES = ("ATTRIBUTE", "TEX_IMAGE", "UVMAP", "SEPARATE_COLOR", "SEPRGB")


def _atlas_splices(tree) -> list:
    """Splices that mix a whole colour, roughness or metal input of `tree`'s Principled BSDF from an
    atlas: a Mix whose factor is a geometry Attribute and whose B is an Image Texture read through
    a UV Map, directly or through a Separate Color. Found by shape, not by name. Returns (mix, BSDF
    input) for each."""
    found = []
    for pb in (n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"):
        for name in ff.MEASURED:
            fed = ff.feeder(pb.inputs[name])
            if fed is None or fed[0].type != "MIX" or fed[0].data_type not in ff.MIX_AB:
                continue
            mix = fed[0]
            fac, src = ff.feeder(mix.inputs[0]), ff.feeder(mix.inputs[ff.MIX_AB[mix.data_type][1]])
            if not (fac and fac[0].type == "ATTRIBUTE" and fac[0].attribute_type == "GEOMETRY"):
                continue
            if src and src[0].type in ("SEPARATE_COLOR", "SEPRGB"):
                src = ff.feeder(src[0].inputs[0])
            vec = src and src[0].type == "TEX_IMAGE" and ff.feeder(src[0].inputs["Vector"])
            if vec and vec[0].type == "UVMAP":
                found.append((mix, pb.inputs[name]))
    return found


def _strip_atlas_splices(tree) -> int:
    spliced, upstream = _atlas_splices(tree), set()
    for mix, inp in spliced:
        a, b = ff.MIX_AB[mix.data_type]
        stack = [mix.inputs[0], mix.inputs[b]]
        while stack:
            fed = ff.feeder(stack.pop())
            if fed is not None and fed[0].type in _ATLAS_NODES and fed[0].name not in upstream:
                upstream.add(fed[0].name)
                stack.extend(fed[0].inputs)
        live = ff.feeder(mix.inputs[a])
        if live is not None:
            tree.links.new(live[1], inp)
        else:
            for link in list(inp.links):
                tree.links.remove(link)
            inp.default_value = mix.inputs[a].default_value
        tree.nodes.remove(mix)
    while True:
        idle = [n for n in (tree.nodes.get(x) for x in upstream)
                if n is not None and not any(s.links for s in n.outputs)]
        if not idle:
            return len(spliced)
        for n in idle:
            upstream.discard(n.name)
            tree.nodes.remove(n)


def strip_rest_bake(tree) -> int:
    """Take every rest bake off `tree`: each splice (`ff.SPLICE`) gives what it feeds back its live
    side, and the bake's other nodes and group outputs (`ff.TAG`) go. On a finish group it also
    takes off splices that mix a whole BSDF input from an atlas (`_atlas_splices`). Returns the
    splices taken off."""
    count = 0
    for mix in [n for n in tree.nodes if n.name.startswith(ff.SPLICE)]:
        a = ff.MIX_AB[mix.data_type][0] if mix.type == "MIX" and mix.data_type in ff.MIX_AB else None
        live = ff.feeder(mix.inputs[a]) if a is not None else None
        fed = [lk.to_socket for out in mix.outputs for lk in out.links]
        tree.nodes.remove(mix)
        if live is not None:
            for sock in fed:
                tree.links.new(live[1], sock)
        count += 1
    for n in [n for n in tree.nodes if n.name.startswith(ff.TAG)]:
        tree.nodes.remove(n)
    for item in [i for i in tree.interface.items_tree
                 if i.item_type == "SOCKET" and i.name.startswith(ff.TAG)]:
        tree.interface.remove(item)
    if not tree.is_embedded_data and _principled(tree):
        count += _strip_atlas_splices(tree)
    return count


def _drop_image(name: str) -> None:
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)


def _write_mask(name: str, have: np.ndarray, covered: np.ndarray) -> None:
    """Pack an atlas's baked texels (red) and finished texels, its margin included (green), into
    image `name`, kept with a fake user since no node reads it."""
    size = have.shape[0]
    _drop_image(name)
    px = np.zeros((size, size, 4), np.float32)
    px[..., 0], px[..., 1], px[..., 3] = have, covered, 1.0
    img = bpy.data.images.new(name, size, size, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(px.ravel())
    img.pack()
    img.use_fake_user = True


def read_mask(name: str) -> tuple[np.ndarray, np.ndarray] | None:
    """An atlas's (baked, finished) texel masks from its mask image (`_write_mask`), or None."""
    img = bpy.data.images.get(name)
    if img is None or img.size[0] == 0:
        return None
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)
    return px[..., 0] > 0.5, px[..., 1] > 0.5


# Fingerprints. Each is a sha256 over what a bake read: the part's own mesh and modifiers, its
# world matrix at every frame `ff.scan_frames` reads and at the loop's end, its materials' node
# trees with every group they reach, the images those read, and the whole scene's evaluated
# geometry at rest, which any neighbour's occlusion reads.

_UI = {"rna_type", "name", "label", "location", "location_absolute", "width", "height",
       "dimensions", "select", "hide", "use_custom_color", "color", "color_tag", "parent",
       "warning_propagation", "is_override_data", "execution_time", "node_warnings"}
_ATTR = {"FLOAT": ("value", 1, np.float32), "INT": ("value", 1, np.int32),
         "INT8": ("value", 1, np.int8), "BOOLEAN": ("value", 1, bool),
         "FLOAT2": ("vector", 2, np.float32), "INT32_2D": ("value", 2, np.int32),
         "FLOAT_VECTOR": ("vector", 3, np.float32), "FLOAT_COLOR": ("color", 4, np.float32),
         "BYTE_COLOR": ("color", 4, np.float32), "QUATERNION": ("value", 4, np.float32),
         "FLOAT4X4": ("value", 16, np.float32)}
_UNSTORED = (".select", ".uv_select", ".hide")


def _value(v):
    if isinstance(v, float):
        return round(v, 6)
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, bpy.types.ID):
        return v.name
    try:
        return [_value(x) for x in v]
    except TypeError:
        return str(v)


def _props(x, depth: int = 0, skip=()) -> dict:
    """`x`'s RNA properties that change what it computes, an ID by its name, for a fingerprint;
    `skip` names properties the caller digests itself."""
    out = {}
    for p in x.bl_rna.properties:
        k = p.identifier
        if k in _UI or k.startswith(("show_", "bl_")) or k in ("inputs", "outputs",
                                                               "internal_links") or k in skip:
            continue
        try:
            v = getattr(x, k)
        except AttributeError:
            continue
        if p.type == "POINTER":
            if v is None or isinstance(v, bpy.types.ID):
                out[k] = getattr(v, "name", None)
            elif depth < 3:
                out[k] = _props(v, depth + 1)
        elif p.type == "COLLECTION":
            if depth < 3:
                out[k] = [_props(item, depth + 1) for item in v]
        else:
            out[k] = _value(v)
    return out


def _tree(tree, groups: dict, memo: dict) -> dict:
    """Node tree `tree` as plain data, adding each group it reaches to `groups` by name. `memo`
    keeps each tree's data by pointer across calls."""
    key = tree.as_pointer()
    if key not in memo:
        nodes = {n.name: {"type": n.bl_idname, "props": _props(n),
                          "inputs": [[s.identifier, _value(getattr(s, "default_value", None))]
                                     for s in n.inputs]} for n in tree.nodes}
        links = sorted([lk.from_node.name, lk.from_socket.identifier, lk.to_node.name,
                        lk.to_socket.identifier, bool(lk.is_muted)] for lk in tree.links)
        memo[key] = ({"nodes": nodes, "links": links},
                     [n.node_tree for n in tree.nodes if n.type == "GROUP" and n.node_tree])
    data, inner = memo[key]
    for t in inner:
        if t.name not in groups:
            groups[t.name] = None
            groups[t.name] = _tree(t, groups, memo)
    return data


def _trees_of(o, memo: dict) -> tuple[dict, dict]:
    """The part's materials' trees and the groups they reach, both as plain data by name."""
    mats, groups = {}, {}
    for s in o.material_slots:
        m = s.material
        if m is not None and m.name not in mats:
            mats[m.name] = _tree(m.node_tree, groups, memo) if m.node_tree else {}
    return mats, groups


def _node_trees(o):
    """Every node tree the part's materials reach, each once."""
    return _trees_from([s.material.node_tree for s in o.material_slots
                        if s.material and s.material.node_tree])


def _trees_from(trees):
    """`trees` and every group tree they reach, each once."""
    trees = list(trees)
    seen = set()
    while trees:
        t = trees.pop()
        if t.as_pointer() in seen:
            continue
        seen.add(t.as_pointer())
        yield t
        trees.extend(n.node_tree for n in t.nodes if n.type == "GROUP" and n.node_tree)


def _images_of(o) -> list:
    seen = {n.image.name: n.image for t in _node_trees(o) for n in t.nodes
            if getattr(n, "image", None) is not None}
    return [seen[k] for k in sorted(seen)]


def _image_digest(img, cache: dict) -> str:
    if img.name not in cache:
        h = hashlib.sha256(json.dumps([img.source, list(img.size), img.colorspace_settings.name,
                                       img.alpha_mode]).encode())
        if img.source == "FILE" and img.packed_file is None:
            path = Path(bpy.path.abspath(img.filepath))
            h.update(path.read_bytes() if path.is_file() else b"missing")
        elif img.source in ("FILE", "GENERATED") and img.size[0]:
            px = np.empty(len(img.pixels), np.float32)
            img.pixels.foreach_get(px)
            h.update(px.tobytes())
        cache[img.name] = h.hexdigest()
    return cache[img.name]


def _mesh_digest(o) -> str:
    me, h = o.data, hashlib.sha256()
    starts = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", starts)
    h.update(starts.tobytes())
    for a in sorted(me.attributes, key=lambda a: a.name):
        if a.name.startswith(_UNSTORED) or a.data_type not in _ATTR:
            continue
        key, comps, dtype = _ATTR[a.data_type]
        data = np.empty(len(a.data) * comps, dtype)
        a.data.foreach_get(key, data)
        h.update(f"{a.name}:{a.domain}:{a.data_type}".encode())
        h.update(data.tobytes())
    for kb in (me.shape_keys.key_blocks if me.shape_keys else ()):
        co = np.empty(3 * len(kb.data), np.float32)
        kb.data.foreach_get("co", co)
        props = {**_props(kb, skip=("data", "points", "relative_key")),
                 "relative_key": kb.relative_key.name}
        h.update(json.dumps(props, sort_keys=True, default=str).encode())
        h.update(co.tobytes())
    h.update(json.dumps([[m.type, _props(m)] for m in o.modifiers], sort_keys=True,
                        default=str).encode())
    return h.hexdigest()


def _scene_digest(rest: int) -> str:
    """Every rendered object's name, visibility, world matrix and evaluated geometry at `rest`,
    and the world's shader."""
    sc = bpy.context.scene
    sc.frame_set(rest)
    dg = bpy.context.evaluated_depsgraph_get()
    h = hashlib.sha256()
    for o in sorted((o for o in sc.objects if o.type in RENDERED), key=lambda o: o.name):
        e = o.evaluated_get(dg)
        h.update(json.dumps([o.name, o.hide_render,
                             _value(np.array(e.matrix_world).ravel().tolist())]).encode())
        if o.type == "MESH":
            co = np.empty(3 * len(e.data.vertices), np.float32)
            e.data.vertices.foreach_get("co", co)
            h.update(co.tobytes())
        else:
            h.update(np.array([tuple(b) for b in e.bound_box], np.float32).tobytes())
    if sc.world and sc.world.node_tree:
        h.update(json.dumps(_tree(sc.world.node_tree, {}, {}), sort_keys=True, default=str).encode())
    return h.hexdigest()


def fingerprints(parts, rest: int, loop: int, family: dict | None = None) -> dict:
    """The provenance a bake records and a certification compares (`ff.stale_inputs`): the scene
    digest and, by part, its family and its mesh, motion, trees and images digests."""
    sc = bpy.context.scene
    keep = sc.frame_current
    frames = (rest, *ff.scan_frames(rest, loop), rest + loop)
    poses = {o.name: [] for o in parts}
    for f in frames:
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        for o in parts:
            poses[o.name].append(_value(np.array(o.evaluated_get(dg).matrix_world)
                                        .ravel().tolist()))
    sc.frame_set(rest)
    cache, memo, out = {}, {}, {}
    for o in parts:
        mats, groups = _trees_of(o, memo)
        out[o.name] = {"family": (family or {}).get(o.name), "mesh": _mesh_digest(o),
                       "motion": ff.digest(poses[o.name]),
                       "trees": ff.digest({"materials": mats, "groups": groups}),
                       "images": ff.digest({i.name: _image_digest(i, cache)
                                            for i in _images_of(o)})}
    scene = _scene_digest(rest)
    sc.frame_set(keep)
    return {"scene": scene, "parts": out}


# The survey.

def _animated(idb) -> bool:
    ad = getattr(idb, "animation_data", None)
    return bool(ad and (ad.action or len(ad.drivers) or len(ad.nla_tracks)))


def _material_animated(o) -> bool:
    """Whether a material, node tree or image the part reads changes over the loop, or an object
    property its shader reads is animated."""
    if any(_animated(s.material) for s in o.material_slots if s.material):
        return True
    reads_object = False
    for t in _node_trees(o):
        if _animated(t):
            return True
        for n in t.nodes:
            img = getattr(n, "image", None)
            if img is not None and img.source in ("SEQUENCE", "MOVIE"):
                return True
            reads_object |= n.type == "OBJECT_INFO" or (
                n.type == "ATTRIBUTE" and n.attribute_type in ("OBJECT", "INSTANCER"))
    if not reads_object:
        return False
    ad = o.animation_data
    paths = [fc.data_path for fc in _own_fcurves(o)] + [d.data_path for d in
                                                        (ad.drivers if ad else ())]
    return any(p.split(".")[0].split("[")[0] not in ff.TRANSFORM_PROPERTIES for p in paths)


def _attribute_reads(trees):
    """`(tree, node, name)` of each node in `trees` that reads a mesh attribute by name."""
    for t in trees:
        for n in t.nodes:
            if n.type == "ATTRIBUTE" and n.attribute_type == "GEOMETRY":
                yield t, n, n.attribute_name
            elif n.type == "VERTEX_COLOR" and n.layer_name:
                yield t, n, n.layer_name


def _geometry_attributes(o) -> set[str]:
    """The mesh attributes the part's shaders read by name."""
    return {name for _, _, name in _attribute_reads(_node_trees(o))}


def reserved_attribute_reads(objects, dg=None) -> list[dict]:
    """Each shader node that reads by name a mesh attribute its object's evaluated mesh carries
    under a Cycles standard attribute name (`ff.CYCLES_STANDARD_ATTRIBUTES`), where Cycles gives
    the node its own standard attribute in place of the mesh's: one row per material, node
    group (None for the material's own tree), node and attribute, with the objects
    (`ff.reserved_attribute_note`). A material that reads a standard
    name its mesh does not carry asks for the standard attribute and is not listed."""
    dg = dg or bpy.context.evaluated_depsgraph_get()
    rows: dict[tuple, dict] = {}
    for o in objects:
        if o.type != "MESH":
            continue
        reserved = _geometry_attributes(o) & ff.CYCLES_STANDARD_ATTRIBUTES
        if not reserved:
            continue
        carried = reserved & set(o.evaluated_get(dg).data.attributes.keys())
        for slot in o.material_slots:
            m = slot.material
            if m is None or m.node_tree is None:
                continue
            for tree, node, name in _attribute_reads(_trees_from([m.node_tree])):
                if name in carried:
                    group = None if tree == m.node_tree else tree.name
                    row = rows.setdefault((m.name, group or "", node.name, name), {
                        "material": m.name, "group": group, "node": node.name,
                        "attribute": name, "objects": []})
                    if o.name not in row["objects"]:
                        row["objects"].append(o.name)
    return [rows[k] for k in sorted(rows)]


def _may_deform(o) -> bool:
    """Whether the part's evaluated mesh can differ from its own data: modifiers, shape keys or a
    deforming parent."""
    return bool(o.modifiers or o.data.shape_keys or o.parent_type in ("ARMATURE", "LATTICE"))


def _evaluated(o, dg, uv: str, names) -> dict:
    """The part's evaluated mesh: vertex positions in its own space, counts, baked UVs and the
    attributes `names`."""
    me = o.evaluated_get(dg).data
    co = np.empty(3 * len(me.vertices), np.float32)
    me.vertices.foreach_get("co", co)
    out = {"co": co.reshape(-1, 3), "counts": (len(me.vertices), len(me.polygons), len(me.loops)),
           "uv": None, "attrs": {}}
    layer = me.uv_layers.get(uv)
    if layer is not None:
        out["uv"] = np.empty(2 * len(me.loops), np.float32)
        layer.data.foreach_get("uv", out["uv"])
    for name in names:
        a = me.attributes.get(name)
        if a is not None and a.data_type in _ATTR:
            key, comps, dtype = _ATTR[a.data_type]
            out["attrs"][name] = np.empty(len(a.data) * comps, dtype)
            a.data.foreach_get(key, out["attrs"][name])
    return out


def _rigid(mats) -> bool:
    """Whether world matrices `mats` are each a rigid motion of the first: no animated scale or
    shear. A first matrix that collapses an axis, as on a part keyed to zero scale at rest, has
    no rigid motion to compare against, so the part deforms."""
    rest = np.asarray(mats[0])[:3, :3]
    if np.linalg.matrix_rank(rest) < 3:
        return False
    base = np.linalg.inv(rest)
    for m in mats[1:]:
        lin = np.asarray(m)[:3, :3] @ base
        if np.abs(lin @ lin.T - np.eye(3)).max() > 1e-4:
            return False
    return True


def _shader_paths(m, groups, aovs, attached=()) -> set[str]:
    """`ff.SHADER_PATH` reasons for material `m`: a world read reaching a shader input the bake
    does not replace. That is a Principled BSDF input other than colour, roughness and metal on
    the surface or inside the finish group feeding it, its normals walked by `ff.normal_reads`;
    the output's volume and displacement; and an AOV a view layer receives."""
    tree = m.node_tree
    out = tree.get_output_node("CYCLES") if tree else None
    if out is None:
        return set()
    found = set()
    for name in ("Volume", "Displacement"):
        if name in out.inputs and ff.world_reads([out.inputs[name]], attached=attached):
            found.add(f"{ff.SHADER_PATH}:{name}")
    for n in tree.nodes:
        if n.type == "OUTPUT_AOV" and n.aov_name in aovs and ff.world_reads(list(n.inputs),
                                                                             attached=attached):
            found.add(f"{ff.SHADER_PATH}:AOV {n.aov_name}")
    fed = ff.feeder(out.inputs["Surface"])
    sites = []
    if fed and fed[0].type == "GROUP" and fed[0].node_tree in groups:
        site = _principled(fed[0].node_tree)
        if site is not None:
            sites.append((site[0], (fed[0],)))
    elif fed and fed[0].type == "BSDF_PRINCIPLED":
        sites.append((fed[0], ()))
    for pb, inside in sites:
        for sock in pb.inputs:
            if sock.name in ff.MEASURED or not sock.links:
                continue
            reads = (ff.normal_reads(sock, inside, attached=attached) if "Normal" in sock.name
                     else ff.world_reads([(sock, inside)], attached=attached))
            if reads:
                found.add(f"{ff.SHADER_PATH}:{sock.name}")
    return found


def _baked_tris(o, dg, uv: str, on: str, finish_mats) -> dict | None:
    """The part's evaluated mesh at rest as the atlas sees it: corner UVs, triangles by corner and
    polygon with their world corners, each polygon's atlas selector, whether it carries a finish
    material and its corner UVs; None when the bake's UV map or selector is missing."""
    ob = o.evaluated_get(dg)
    me = ob.data
    layer, attr = me.uv_layers.get(uv), me.attributes.get(on)
    if layer is None or attr is None or attr.domain != "FACE" or attr.data_type != "FLOAT":
        return None
    P = len(me.polygons)
    u = np.empty(2 * len(me.loops), np.float32)
    layer.data.foreach_get("uv", u)
    u = u.reshape(-1, 2).astype(np.float64)
    sel = np.empty(P, np.float32)
    attr.data.foreach_get("value", sel)
    mats = np.empty(P, np.int32)
    me.polygons.foreach_get("material_index", mats)
    slots = np.array([s.material in finish_mats for s in o.material_slots] or [False])
    starts, totals = (np.empty(P, np.int32) for _ in range(2))
    me.polygons.foreach_get("loop_start", starts)
    me.polygons.foreach_get("loop_total", totals)
    T = len(me.loop_triangles)
    loops, poly = np.empty(3 * T, np.int32), np.empty(T, np.int32)
    me.loop_triangles.foreach_get("loops", loops)
    me.loop_triangles.foreach_get("polygon_index", poly)
    co = np.empty(3 * len(me.vertices))
    me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", lv)
    m = np.array(ob.matrix_world)
    world = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    return {"uv": u, "loops": loops.reshape(-1, 3), "poly": poly, "sel": sel,
            "world": world[lv[loops.reshape(-1, 3)]],
            "finish": slots[np.clip(mats, 0, len(slots) - 1)],
            "faces": [u[s:s + t].tolist() for s, t in zip(starts, totals)]}


def _changes(cands, frames, uv: str, on: str) -> dict:
    """What changes on each candidate that can deform (`_may_deform`) over `frames` against the
    first: `ff.TOPOLOGY`, `ff.DEFORMS` (local vertex travel over 1 micrometre), `ff.ANIMATED_UV`,
    `ff.ANIMATED_SELECTOR`, and `ff.ANIMATED_MATERIAL` for an attribute its shaders read."""
    sc = bpy.context.scene
    watch = {o.name: _geometry_attributes(o) | {on} for o in cands if _may_deform(o)}
    first, out = {}, {}
    for f in frames:
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        for o in cands:
            if o.name not in watch:
                continue
            now = _evaluated(o, dg, uv, watch[o.name])
            was = first.setdefault(o.name, now)
            if was is now:
                continue
            why = out.setdefault(o.name, set())
            if now["counts"] != was["counts"]:
                why.add(ff.TOPOLOGY)
                continue
            if np.abs(now["co"] - was["co"]).max(initial=0.0) > 1e-6:
                why.add(ff.DEFORMS)
            if (now["uv"] is None) != (was["uv"] is None) or (
                    now["uv"] is not None and not np.array_equal(now["uv"], was["uv"])):
                why.add(ff.ANIMATED_UV)
            for name in set(now["attrs"]) | set(was["attrs"]):
                a, b = now["attrs"].get(name), was["attrs"].get(name)
                if a is None or b is None or not np.array_equal(a, b):
                    why.add(ff.ANIMATED_SELECTOR if name == on else ff.ANIMATED_MATERIAL)
    return {k: v for k, v in out.items() if v}


def _atlas_faults(members, mask, reasons, details) -> None:
    """Live faces, filter-footprint coverage, atlas holes and overlapping islands for the parts
    `members` ((part, `_baked_tris`) pairs) reading one atlas, whose masks `mask` holds. Islands
    overlap where their points at a shared texel lie further apart than the atlas's mean texel
    in the world."""
    have, covered = mask
    size = have.shape[0]
    safe = ff.safe_cells(covered)
    labels = ff.islands([face for _, t in members for face in t["faces"]])
    A, B, C, W, owner, label, k = [], [], [], [], [], [], 0
    for n, (o, t) in enumerate(members):
        live = t["finish"] & (t["sel"] < 1 - 1e-6)
        if live.any():
            reasons[o.name].add(ff.LIVE_FACES)
            details[o.name][ff.LIVE_FACES] = int(live.sum())
        reading = t["finish"][t["poly"]] & (t["sel"][t["poly"]] > 1e-6)
        corners = t["uv"][t["loops"][reading]] * size
        a, b, c = corners[:, 0], corners[:, 1], corners[:, 2]
        for reason, hit in ((ff.COVERAGE, ff.footprint_faults(a, b, c, safe)
                             | ff.degenerate_faults(a, b, c, covered)),
                            (ff.ATLAS_HOLE, ff.holes(a, b, c, have))):
            if hit.any():
                reasons[o.name].add(reason)
                details[o.name][reason] = int(hit.sum())
        A.append(a), B.append(b), C.append(c), W.append(t["world"][reading])
        owner.append(np.full(len(a), n))
        label.append(labels[k + t["poly"][reading]])
        k += len(t["faces"])
    A, B, C, W = (np.concatenate(x) for x in (A, B, C, W))
    atlas = np.abs(ff._area2(A, B, C))
    spread = atlas > ff.FLAT
    mesh = np.linalg.norm(np.cross(W[:, 1] - W[:, 0], W[:, 2] - W[:, 0]), axis=1)
    texel = float(np.sqrt(mesh[spread].sum() / atlas[spread].sum())) if spread.any() else 0.0
    shared = ff.overlaps(A, B, C, np.concatenate(label), size, world=W, reach=texel)
    owner = np.concatenate(owner)
    for n in np.unique(owner[shared]):
        o = members[int(n)][0]
        reasons[o.name].add(ff.OVERLAP)
        details[o.name][ff.OVERLAP] = int((shared & (owner == n)).sum())


def _rest_plan(m, groups, attached=()):
    """Whether material `m`'s measured inputs read the world and what of that the rest bake has
    not replaced (`ff.plan_rest_reads`); None when it has no site (`_site`). `attached` is the
    part's `attached_objects`."""
    entry = _plan_input(m, groups)
    if entry is None:
        return None
    if not _reads_at_rest(entry, attached):
        return False, []
    plan = ff.plan_rest_reads([entry])
    left = ([f"{ff.label(e['node'], e['socket'])} is read live"
             for e in (*plan["scene"].values(), *plan["own"].values())]
            + [f"{ff.label(g['input'].node, g['input'])} takes a live world position or facing"
               for g in plan["geo"]] + plan["refusals"])
    return True, left


def attached_objects(o, frames, tol: float = 1e-5) -> frozenset:
    """The objects whose Object coordinates `o`'s materials read and that move rigidly with `o`
    over `frames`, `o` among them: each one's transform relative to `o`'s holds within `tol`.
    A point in such an object's frame holds still on the part, as one in the part's own does.
    While `o` is scaled to nothing it has no frame to hold still in, so no other object is."""
    named = {n.object.name: n.object for t in _node_trees(o) for n in t.nodes
             if n.type == "TEX_COORD" and getattr(n, "object", None) is not None
             and n.object.name != o.name}
    if not named:
        return frozenset({o.name})
    obs = [o, *named.values()]
    rel = {name: [] for name in named}
    for f in frames:
        w = _worlds(obs, f)
        if np.linalg.matrix_rank(w[o.name][:3, :3]) < 3:
            return frozenset({o.name})
        inv = np.linalg.inv(w[o.name])
        for name in named:
            rel[name].append(inv @ w[name])
    return frozenset({o.name} | {name for name, ms in rel.items()
                                 if all(np.abs(m - ms[0]).max() <= tol for m in ms[1:])})


def _has_frame(o, frame: str) -> bool:
    """Whether `o`'s mesh carries the rest frame `bake_world_reads` writes."""
    at = o.data.attributes
    return all((a := at.get(f"{frame}_{axis}")) is not None and a.domain == "FACE"
               and a.data_type == "FLOAT_VECTOR" for axis in "xyzt")


def certify(groups=None, *, rest: int = 0, loop: int) -> dict:
    """Certify each moving part's rest bake on the open source, or refuse it with reasons.

    The parts are those `parts_with` takes, direct readers included, that show at `rest` or a scan
    frame (`ff.scan_frames`) and move there (`motion`), or whose evaluated mesh, baked UVs, atlas
    selector or read attributes change there (`_changes`). A part is certified when no reason in
    `ff.REASONS` applies: every world read its materials' measured inputs take is replaced, which
    `ff.plan_rest_reads` finds on the saved trees, or holds still on the part (`ff.frame_kind`,
    with Object coordinates from its `attached_objects`), which needs no bake; a part that needs
    the bake is in the bake's
    provenance, carries its rest frame and nothing the bake read has changed (`fingerprints`);
    its motion is rigid; its evaluated mesh, UVs, selector and read attributes hold still; no
    material, tree or image it reads is animated; every face of a baked material reads the
    atlas; every filter footprint reads finished texels only; no texel centre deeper than
    `ff.DEEP` inside a reading face was left unbaked or is shared with another island whose point
    there lies over a texel away (`_atlas_faults`); and no
    shader path the bake does not replace reads the world.

    Returns the status (PASS, FAIL or NO_MOVING_FINISH), each refused part's reasons and details,
    the certified parts and every part's `fingerprints`, which an expert decision binds to. The
    scene is left at `rest`."""
    t0 = time.time()
    sc = bpy.context.scene
    groups = finish_groups(groups)
    scan = tuple(ff.scan_frames(rest, loop))
    frames = (rest, *scan)
    try:
        prov = json.loads(sc.get(ff.PROVENANCE) or "null")
    except ValueError:
        prov = None
    prov = prov if isinstance(prov, dict) else None
    uv, on = (prov or {}).get("uv", "forge_rest"), (prov or {}).get("on", "forge_rest_on")
    frame = (prov or {}).get("frame", "forge_rest_frame")
    cands = parts_with(groups, direct=True, frames=frames)
    moving, _ = motion(cands, scan, rest=rest)
    changes = _changes(cands, frames, uv, on)
    subjects = [o for o in cands if o.name in moving or o.name in changes]
    if not subjects:
        sc.frame_set(rest)
        return {"status": "NO_MOVING_FINISH", "subjects": 0, "parts": {}, "details": {},
                "certified": [], "seconds": round(time.time() - t0, 1)}

    reasons = {o.name: set(changes.get(o.name, ())) for o in subjects}
    details: dict[str, dict] = {o.name: {} for o in subjects}
    readers = direct_reads(groups)
    aovs = {a.name for layer in sc.view_layers for a in layer.aovs}
    mats = {o.name: {s.material for s in o.material_slots if s.material} for o in subjects}
    attached = {o.name: attached_objects(o, frames) for o in subjects}
    plans = {(m, attached[o.name]): None for o in subjects for m in mats[o.name]}
    plans = {key: _rest_plan(key[0], groups, key[1]) for key in plans}
    worlds = {o.name: [] for o in subjects}
    for f in frames:
        for name, m in _worlds(subjects, f).items():
            worlds[name].append(m)
    needs = {o.name: set() for o in subjects}
    for o in subjects:
        why = reasons[o.name]
        if not _rigid(worlds[o.name]):
            why.add(ff.DEFORMS)
        if _material_animated(o):
            why.add(ff.ANIMATED_MATERIAL)
        att = attached[o.name]
        for m in mats[o.name]:
            why.update(_shader_paths(m, set(groups), aovs, att))
            reason = ff.DIRECT_READ if m in readers else ff.NOT_BAKED
            if plans[m, att] is None:
                if m in readers:
                    why.add(ff.DIRECT_READ)
                    details[o.name].setdefault(ff.DIRECT_READ, []).extend(readers[m][0])
                elif _reads(m, groups)[0] and ff.world_reads(
                        [m.node_tree.get_output_node("CYCLES").inputs["Surface"]], attached=att):
                    why.add(ff.NOT_BAKED)
                continue
            need, left = plans[m, att]
            if not need:
                continue
            needs[o.name].add(m)
            if left:
                why.add(reason)
                details[o.name].setdefault(reason, []).extend(left)
        if needs[o.name] and (prov is None or o.name not in prov.get("parts", {})
                              or not _has_frame(o, frame)):
            why.add(ff.NOT_BAKED)
    for o in subjects:
        for k in (ff.DIRECT_READ, ff.NOT_BAKED):
            if k in details[o.name]:
                details[o.name][k] = sorted(set(details[o.name][k]))
    baked = [o for o in subjects if needs[o.name] and ff.NOT_BAKED not in reasons[o.name]]
    now = fingerprints(subjects, rest, loop)
    for o in baked:
        rec = dict(prov["parts"][o.name], version=prov.get("version"), scene=prov.get("scene"))
        cur = dict(now["parts"][o.name], family=rec.get("family"), version=ff.BAKE_VERSION,
                   scene=now["scene"])
        stale = ff.stale_inputs(rec, cur)
        if stale:
            reasons[o.name].add(ff.STALE)
            details[o.name][ff.STALE] = stale
    sc.frame_set(rest)
    dg = bpy.context.evaluated_depsgraph_get()
    by_family: dict[str, list] = {}
    for o in baked:
        fam = prov["parts"][o.name].get("family")
        tris = _baked_tris(o, dg, uv, on, needs[o.name])
        if tris is None or fam not in prov.get("families", {}):
            reasons[o.name].add(ff.NOT_BAKED)
        else:
            by_family.setdefault(fam, []).append((o, tris))
    for fam, members in by_family.items():
        mask = read_mask(prov["families"][fam])
        if mask is None:
            for o, _ in members:
                reasons[o.name].add(ff.NOT_BAKED)
        else:
            _atlas_faults(members, mask, reasons, details)
    sc.frame_set(rest)
    parts = {name: sorted(why) for name, why in reasons.items() if why}
    return {"status": "FAIL" if parts else "PASS", "subjects": len(subjects), "parts": parts,
            "details": {k: v for k, v in details.items() if v},
            "certified": sorted(o.name for o in subjects if not reasons[o.name]),
            "bake_version": (prov or {}).get("version"), "fingerprints": now,
            "seconds": round(time.time() - t0, 1)}

"""A moving part's finish: check that it holds still on the part.

A worn finish reads the scene as rendered: occlusion, the lip ray cast up from each face, the
height and facing of each point. On a part that moves those answers change with its pose and its
neighbours', so the grime slides over the metal while every geometric and loop check passes.
`Per Part` 0 (`mat.weather_fields`) only stops per-part noise swapping places on a turning
assembly; the scene-read terms still slide.

A moving part therefore uses a finish that reads the part: a group built in local coordinates
(`forge.bl.materials.wear.localize`), or a group no builder made, pinned
(`forge.bl.materials.pin.pin_parts`). `certify` proves, without baking or rendering, that each
moving part's finish holds (BRIEF C6): every read holds still on the part (`ff.frame_kind`,
`attached_objects`) and, where the part bends, on its surface (`ff.bend_reads`).
`scripts/finish_check.py` runs it on a build's saved source.

A finish group is a shader node group whose one Principled BSDF feeds its `Shader` output and
whose materials send that output straight to the surface: `FORGE_WornMetal`, `FORGE_WornTimber`
and their copies. A part is a mesh with a material whose surface that output reaches, or with a
material that reads the world directly, outside those finish-group branches, into its surface
BSDF's colour, roughness or metal (`_reads`, `direct_reads`, `forge.finish.WORLD_READS`). A finish
group that does not reach its material's surface makes no part and hides no read. A part moves
when a corner of its bounds travels over 0.1 mm from rest.

Keys may hide a part for part of the loop, as the pyrolytic retort's coal drains. A part counts
at the frames it shows at (`shows`), whatever frame the check starts from.
"""

from __future__ import annotations

import time

import bpy
import numpy as np
from mathutils import Vector

from .. import finish as ff


def __getattr__(name):
    if name in ("bake_world_reads", "strip_rest_bake"):
        raise AttributeError(
            f"{name} is gone since Forge 0.6, which never bakes a finish. Pin the moving parts with "
            "wear.localize or pin.pin_parts (technique-machine-grime.md, Moving parts); "
            "forge.bl.unbake.unbake() takes an old bake off a model")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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

    Returns the finish groups whose `Shader` output reaches the surface, each judged with all that
    feeds that branch; the world reads outside those branches (`ff.world_reads`);
    whether one Principled BSDF drives the surface (`_surface_bsdf`); and how far those reads look
    at other geometry (`ff.neighbour_reach`). When one BSDF drives the surface, the reads are
    traced from its measured inputs (`forge.finish.MEASURED`), entering any finish group met
    there. Nodes that do not reach the surface count for nothing."""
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
    last evaluated at."""
    return not o.hide_render and o.visible_get()


def parts_with(groups, direct: bool = False, frames=None, also=()) -> list:
    """Meshes with a material whose surface one of `groups` reaches (`_reads`), or with `direct` a
    material that reads the world outside them (`direct_reads`), and those named in `also`, that
    show (`shows`) at the current frame or, given `frames`, at any of them, in scene order."""
    worn = {m for m in bpy.data.materials if _reads(m, groups)[0]}
    if direct:
        worn |= set(direct_reads(groups))
    cands = [o for o in bpy.context.scene.objects if o.type == "MESH"
             and (o.name in also or any(s.material in worn for s in o.material_slots))]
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
    `certify` takes them. The scene is left at `rest`, where `pin.pin_parts` must run."""
    cands = parts_with(groups, direct, (rest, *frames))
    moving, picked = motion(cands, frames, pick=pick, rest=rest)
    changed = _changes(cands, (rest, *frames)) if deforming else {}
    bpy.context.scene.frame_set(rest)
    return [o for o in cands if o.name in moving or o.name in changed], picked


# --- What moves and what each material reads ------------------------------------------------------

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


def _slides(m, groups, attached=()) -> list[str]:
    """The nodes through which material `m`'s finish does not hold still on a part whose
    `attached_objects` are `attached`: the world reads its colour, roughness and metal take
    (`ff.world_reads`), and reads of the part's own geometry too coarse to hold still
    (`ff.attached_sampler`). Without one Principled BSDF to trace those from (`_site`), the world
    reads its whole surface takes."""
    out = m.node_tree.get_output_node("CYCLES") if m.node_tree else None
    if out is None:
        return []
    found, readers, own = _site(m, groups), [], []
    if found is None:
        ff.world_reads([out.inputs["Surface"]], readers=readers, attached=attached)
    else:
        ff.world_reads([(found[0].inputs[s], found[1]) for s in ff.MEASURED], readers=readers,
                       own=own, attached=attached)
    return sorted({f"{n.id_data.name}: {n.name} ({n.type})"
                   for n in (*readers, *(n for n in own if not ff.attached_sampler(n)))})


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


_ATTR = {"FLOAT": ("value", 1, np.float32), "INT": ("value", 1, np.int32),
         "INT8": ("value", 1, np.int8), "BOOLEAN": ("value", 1, bool),
         "FLOAT2": ("vector", 2, np.float32), "INT32_2D": ("value", 2, np.int32),
         "FLOAT_VECTOR": ("vector", 3, np.float32), "FLOAT_COLOR": ("color", 4, np.float32),
         "BYTE_COLOR": ("color", 4, np.float32), "QUATERNION": ("value", 4, np.float32),
         "FLOAT4X4": ("value", 16, np.float32)}


def _evaluated(o, dg, names) -> dict:
    """The part's evaluated mesh: vertex positions in its own space, counts and the attributes
    `names`."""
    me = o.evaluated_get(dg).data
    co = np.empty(3 * len(me.vertices), np.float32)
    me.vertices.foreach_get("co", co)
    out = {"co": co.reshape(-1, 3), "counts": (len(me.vertices), len(me.polygons), len(me.loops)),
           "attrs": {}}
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
    """`ff.SHADER_PATH` reasons for material `m`: a world read reaching a shader input
    besides colour, roughness and metal. That is a Principled BSDF input on the surface or inside the finish group feeding it, its normals walked by `ff.normal_reads`;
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


def _changes(cands, frames) -> dict:
    """What changes on each candidate that can deform (`_may_deform`) over `frames` against the
    first: `ff.TOPOLOGY`, `ff.DEFORMS` (local vertex travel over 1 micrometre) and
    `ff.ANIMATED_MATERIAL` for an attribute its shaders read."""
    sc = bpy.context.scene
    watch = {o.name: _geometry_attributes(o) for o in cands if _may_deform(o)}
    first, out = {}, {}
    for f in frames:
        sc.frame_set(f)
        dg = bpy.context.evaluated_depsgraph_get()
        for o in cands:
            if o.name not in watch:
                continue
            now = _evaluated(o, dg, watch[o.name])
            was = first.setdefault(o.name, now)
            if was is now:
                continue
            why = out.setdefault(o.name, set())
            if now["counts"] != was["counts"]:
                why.add(ff.TOPOLOGY)
                continue
            if np.abs(now["co"] - was["co"]).max(initial=0.0) > 1e-6:
                why.add(ff.DEFORMS)
            for name in set(now["attrs"]) | set(was["attrs"]):
                a, b = now["attrs"].get(name), was["attrs"].get(name)
                if a is None or b is None or not np.array_equal(a, b):
                    why.add(ff.ANIMATED_MATERIAL)
    return {k: v for k, v in out.items() if v}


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


def _bend_reads(o, mats) -> list[str]:
    """The reads of part `o`'s materials `mats` that slide over it as it bends (`ff.bend_reads`),
    given whether its evaluated mesh carries rest positions."""
    me = o.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    held = o.add_rest_position_attribute and ff.REST_POSITION in me.attributes
    found = set()
    for m in mats:
        out = m.node_tree.get_output_node("CYCLES") if m.node_tree else None
        if out is not None:
            found |= ff.bend_reads([out.inputs["Surface"], out.inputs["Displacement"]], held)
    return sorted(found)


def certify(groups=None, *, rest: int = 0, loop: int) -> dict:
    """Certify that each moving part's finish on the open source holds still on it, or refuse the
    part with reasons.

    The parts are those `parts_with` takes, direct readers included, that show at `rest` or a scan
    frame (`ff.scan_frames`) and move there (`motion`), or whose evaluated mesh or read attributes
    change there (`_changes`). A part is certified when no reason in `ff.REASONS` applies: every
    read its materials' colour, roughness and metal take holds still on the part (`_slides`, with
    Object coordinates from its `attached_objects`); no other shader input reads the world
    (`_shader_paths`); its motion is rigid, or it bends with no read sliding over its surface
    (`ff.bend_reads`); its topology holds; and no material, tree or image it reads is animated.
    A part that still carries a texture bake from before 0.6 is refused for it
    (`forge.bl.unbake.baked_parts`), whatever its live finish does.

    Returns the status (PASS, FAIL or NO_MOVING_FINISH), each refused part's reasons and details,
    and the certified parts. The scene is left at `rest`."""
    from .unbake import baked_parts     # unbake.py imports this module, and goes with the last bake
    t0 = time.time()
    sc = bpy.context.scene
    baked = baked_parts(sc)
    groups = finish_groups(groups)
    scan = tuple(ff.scan_frames(rest, loop))
    frames = (rest, *scan)
    # A baked part may read nothing of the scene any more, and is refused all the same.
    cands = parts_with(groups, direct=True, frames=frames, also=baked)
    moving, _ = motion(cands, scan, rest=rest)
    changes = _changes(cands, frames)
    subjects = [o for o in cands if o.name in moving or o.name in changes]
    if not subjects:
        sc.frame_set(rest)
        return {"status": "NO_MOVING_FINISH", "subjects": 0, "parts": {}, "details": {},
                "certified": [], "seconds": round(time.time() - t0, 1)}

    reasons = {o.name: set(changes.get(o.name, ())) for o in subjects}
    details: dict[str, dict] = {o.name: {} for o in subjects}
    readers = direct_reads(groups)
    aovs = {a.name for layer in sc.view_layers for a in layer.aovs}
    worlds = {o.name: [] for o in subjects}
    for f in frames:
        for name, m in _worlds(subjects, f).items():
            worlds[name].append(m)
    slides = {}
    for o in subjects:
        why, notes = reasons[o.name], details[o.name]
        mats = {s.material for s in o.material_slots if s.material}
        att = attached_objects(o, frames)
        if o.name in baked:
            why.add(ff.BAKED)
        if _material_animated(o):
            why.add(ff.ANIMATED_MATERIAL)
        for m in mats:
            why.update(_shader_paths(m, set(groups), aovs, att))
            if (m, att) not in slides:
                slides[m, att] = _slides(m, groups, att)
            if slides[m, att]:
                reason = ff.DIRECT_READ if m in readers else ff.NOT_PINNED
                why.add(reason)
                notes[reason] = sorted({*notes.get(reason, ()), *slides[m, att]})
        if ff.DEFORMS in why:
            bend = _bend_reads(o, mats)
            if bend:
                notes[ff.DEFORMS] = bend
            else:
                why.discard(ff.DEFORMS)
        if not _rigid(worlds[o.name]):
            why.add(ff.DEFORMS)
            notes.setdefault(ff.DEFORMS, []).append("its scale or shear is animated")
    sc.frame_set(rest)
    parts = {name: sorted(why) for name, why in reasons.items() if why}
    return {"status": "FAIL" if parts else "PASS", "subjects": len(subjects), "parts": parts,
            "details": {k: v for k, v in details.items() if v},
            "certified": sorted(o.name for o in subjects if not reasons[o.name]),
            "seconds": round(time.time() - t0, 1)}

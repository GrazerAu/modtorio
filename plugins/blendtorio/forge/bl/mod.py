"""Modifier helpers. The half of Blender this repo was not using.

`CLAUDE.md` says *bmesh, never `bpy.ops`*, and that rule is right -- operators
depend on context, selection and mode, which is what breaks headless. But it
was read as forbidding modifiers too, and that was a mistake that cost the
whole look: no subdivision surface, no bevel stack, no bend, no displacement,
so every form came out a faceted box or a straight lathe.

Modifiers are the **data** API. `ob.modifiers.new(name, type)` sets properties
on a datablock; nothing about it touches context, selection or mode, and it
evaluates identically in `blender -b`. Verified on 5.1.2: SUBSURF, BEVEL,
SIMPLE_DEFORM, DISPLACE, SOLIDIFY, ARRAY, CAST and SMOOTH all construct and
evaluate headlessly.

Two rules that still apply:

* **Deterministic.** Displacement textures get a fixed noise basis and an
  explicit object-space coordinate, never `random`, or the surface crawls
  between animation frames.
* **Object coordinates.** Displace runs in LOCAL space by default, which is
  what procedural materials already assume, so the two stay registered.
"""

from __future__ import annotations

import bpy


def subsurf(ob, levels: int = 1, render: int | None = None, simple: bool = False):
    """Catmull-Clark. The cheapest way to stop a solid reading as a cube.

    `shade_auto` still decides which edges stay sharp, so run this first and
    shade after -- a bevel-weighted crease survives subdivision.
    """
    m = ob.modifiers.new("Subsurf", "SUBSURF")
    m.subdivision_type = "SIMPLE" if simple else "CATMULL_CLARK"
    m.levels = levels
    m.render_levels = levels if render is None else render
    m.use_limit_surface = False
    return m


def bevel(ob, width: float = 0.012, segments: int = 2, angle_deg: float = 34.0):
    """Rounded arrises as a modifier, so they survive later deformation.

    `skills/forge/references/model-buildings.md` § Form asks for rounded arrises: the
    bright rim plus the shadow in the joint is what separates parts at game
    zoom. Doing it in the modifier stack means it re-runs after a bend instead
    of being baked flat by one.
    """
    m = ob.modifiers.new("Bevel", "BEVEL")
    m.width = width
    m.segments = segments
    m.limit_method = "ANGLE"
    m.angle_limit = angle_deg * 3.14159265358979 / 180.0
    m.harden_normals = False
    m.miter_outer = "MITER_ARC"
    return m


def _texture(name: str, kind: str, size: float, depth: int, seed: int):
    tex = bpy.data.textures.get(name)
    if tex is None:
        tex = bpy.data.textures.new(name, type=kind)
    tex.noise_scale = size
    if hasattr(tex, "noise_depth"):
        tex.noise_depth = depth
    # Fixed basis: a re-render has to reproduce the same surface, or the
    # damage crawls across the 24 animation frames.
    if hasattr(tex, "noise_basis"):
        tex.noise_basis = "BLENDER_ORIGINAL"
    if hasattr(tex, "nabla"):
        tex.nabla = 0.025
    return tex


def displace(ob, strength: float = 0.02, size: float = 0.35, *, seed: int = 0,
             kind: str = "CLOUDS", depth: int = 3, mid: float = 0.5):
    """Real geometric damage, not a bump map.

    A bump only perturbs the shading normal -- the silhouette stays perfectly
    straight, which is the tell that reads as CG. Displacing the mesh puts
    dents in the outline itself, and at game size the outline is most of
    what the player sees.
    """
    tex = _texture(f"FORGE_disp_{kind}_{seed}", kind, size, depth, seed)
    m = ob.modifiers.new("Displace", "DISPLACE")
    m.texture = tex
    m.texture_coords = "LOCAL"
    m.strength = strength
    m.mid_level = mid
    return m


def array(ob, count: int, offset=(0.0, 0.0, 0.0), *, name: str = "Array"):
    """Repeat a solid `count` times at a constant offset.

    **For parts that genuinely are one part repeated** -- a bolt ring, ladder
    rungs, balusters, stair treads, the pales of a fence, sprocket lugs. There
    the repeat is the truth about the object, and one authored solid plus one
    modifier is both cheaper to evaluate and far easier to read than a loop
    placing objects.

    **Never for masonry.** An array can only repeat the block it is handed, and
    block *width* is the most legible property of real stonework, so an arrayed
    wall is a lattice however much noise is thrown at it -- including at the
    corners: quoins are mitred corner return blocks now, not an arrayed column
    of one dressed stone. Build a course run as one bmesh and let the walk give
    every block its own width. The argument and the evidence are in
    `docs/history/learnings/masonry-timber-and-detail.md`, 2026-07-30, *"An array cannot vary
    block width"*; do not re-derive it here.

    The trick that keeps a legitimate array from looking stamped: put a
    `displace` **after** the array in the stack. Displace runs in the object's
    LOCAL space, so every copy sits at a different local coordinate and samples
    a different part of the noise field -- one authored solid, a row of copies
    that are all slightly different. That hides wear and seating; it cannot
    invent a dimension the copies do not have, which is exactly why it does not
    rescue a wall.
    """
    m = ob.modifiers.new(name, "ARRAY")
    m.fit_type = "FIXED_COUNT"
    m.count = count
    m.use_relative_offset = False
    m.use_constant_offset = True
    m.constant_offset_displace = offset
    return m


def bend(ob, angle_deg: float, axis: str = "Z", *, deform: str = "BEND"):
    """Simple Deform. BEND, TWIST, TAPER or STRETCH about one axis."""
    m = ob.modifiers.new("Deform", "SIMPLE_DEFORM")
    m.deform_method = deform
    m.deform_axis = axis
    if deform in ("BEND", "TWIST"):
        m.angle = angle_deg * 3.14159265358979 / 180.0
    else:
        m.factor = angle_deg
    return m


def cast(ob, factor: float = 0.3, kind: str = "SPHERE", radius: float = 0.0):
    """Push a mesh toward a sphere/cylinder/cuboid.

    This is how a straight lathe becomes a bulged barrel without hand-placing
    a bilge curve: cast the cylinder toward a sphere and the middle swells
    while the ends stay put.
    """
    m = ob.modifiers.new("Cast", "CAST")
    m.cast_type = kind
    m.factor = factor
    m.radius = radius
    return m


def solidify(ob, thickness: float = 0.02, offset: float = -1.0):
    m = ob.modifiers.new("Solidify", "SOLIDIFY")
    m.thickness = thickness
    m.offset = offset
    return m


def weld(ob, distance: float = 0.0008):
    m = ob.modifiers.new("Weld", "WELD")
    m.merge_threshold = distance
    return m


def slumped(ob, *, seed: int, amp: float = 0.014, size: float = 0.42,
            levels: int = 3, round_: float = 0.014):
    """The mud tier's costume: subdivide, wander, then round.

    `worn` is the used-metal stack and subdivides Catmull-Clark; a mud wall
    **slumps, it does not inflate**, and CC pulls a battered face off the angle
    it was derived at, so this uses SIMPLE subdivision and nothing else differs.
    Order is `worn`'s and for its reason: rounding after the displacement means
    the arrises follow the slumped surface instead of cutting across it.

    `amp` is the silhouette's wander and it is bounded from both sides: below
    about half a shipped pixel it does nothing, and it must stay under whatever
    clearance the mass has been given from a water aperture or a neighbour,
    because the displaced solid — not the box — is what the gate has to hold.
    """
    subsurf(ob, levels=levels, simple=True)
    displace(ob, strength=amp, size=size, seed=seed)
    bevel(ob, width=round_, segments=2, angle_deg=28.0)
    return ob


def worn(ob, *, round_: float = 0.010, dents: float = 0.010,
         dent_size: float = 0.30, seed: int = 0, smooth: int = 0):
    """The standard stack for a part that should look used.

    Order matters: subdivide, then dent, then bevel. Denting before the bevel
    means the arrises follow the dented surface instead of cutting across it,
    which is the difference between a worn edge and a clean edge on a lumpy
    face.
    """
    if smooth:
        subsurf(ob, levels=smooth, simple=False)
    if dents > 0:
        displace(ob, strength=dents, size=dent_size, seed=seed)
    if round_ > 0:
        bevel(ob, width=round_, segments=2)
    return ob


def applied(ob):
    """`ob` with its modifier stack applied to a new mesh through the evaluated depsgraph, the
    modifiers removed and the old mesh freed."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), depsgraph=dg)
    ob.modifiers.clear()
    old, ob.data = ob.data, me
    bpy.data.meshes.remove(old)
    return ob


def clean(me, dist: float = 1e-6):
    """Merge coincident vertices, dissolve zero-area faces and make the normals consistent, which
    the construction check (`forge.construction.topology_metrics`) otherwise refuses."""
    import bmesh

    b = bmesh.new()
    b.from_mesh(me)
    bmesh.ops.remove_doubles(b, verts=b.verts, dist=dist)
    bmesh.ops.dissolve_degenerate(b, edges=b.edges, dist=dist)
    bmesh.ops.recalc_face_normals(b, faces=b.faces)
    b.to_mesh(me)
    b.free()


def require_closed(ob, single: bool = True):
    """Raise unless `ob` is closed and, when `single`, one solid, as the construction check
    measures it; return `ob`."""
    from forge.construction import topology_metrics

    me = ob.data
    m = topology_metrics([ob.matrix_world @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons],
                         mirrored=ob.matrix_world.is_negative)
    bad = [k for k in ("boundary_edges", "nonmanifold_edges", "inconsistent_edges", "degenerate_faces",
                       "coincident_vertices", "loose_vertices") if m[k]]
    if bad or (single and not m["closed_single_solid"]):
        raise RuntimeError(f"{ob.name} is not {'one closed solid' if single else 'closed'}: {m}")
    return ob


def union(name: str, names, collection: str, bevel: float, widths=None):
    """The objects `names`, each a closed solid, as one closed solid `name` in `collection`, with
    crisp arrises: each part bevelled `bevel` (2 segments) at arrises over 35 degrees, or its own
    width in `widths` (less where its faces lie closer than two bevels, more where an arris is
    eased), then one exact boolean union that keeps each face's material. The parts are removed.

    For a mass the construction check measures as one solid: a battered wall with its coping,
    deck and step, a basin with its ledge and dividers. A plain join leaves overlapping shells,
    which the check refuses; a bevel over the finished union breaks its slivers open; and a voxel
    remesh softens every arris into dough at game size (a brewery's v5, owner 2026-11-21: "The
    meshes are all soft, low quality with no detail"). Raises when a part or the result is not
    closed, leaving the operands' collection (`<name> operands`) in the scene for inspection.
    """
    from math import radians

    from forge.bl.bm import _collection

    parts = [bpy.data.objects[n] for n in names]
    mats = []
    for o in parts:
        for m in o.data.materials:
            if m not in mats:
                mats.append(m)
    solids = []
    for i, o in enumerate(parts):
        me = o.data.copy()
        me.transform(o.matrix_world)
        index = [mats.index(m) for m in me.materials]
        face_index = [index[p.material_index] if index else 0 for p in me.polygons]
        me.materials.clear()
        for m in mats:
            me.materials.append(m)
        for p, k in zip(me.polygons, face_index):
            p.material_index = k
        bpy.data.objects.remove(o, do_unlink=True)
        part = bpy.data.objects.new(f"{name} part {i}", me)
        _collection(collection).objects.link(part)
        mod = part.modifiers.new("Soft arris", "BEVEL")
        mod.width = (widths or {}).get(names[i], bevel)
        mod.segments, mod.limit_method, mod.angle_limit = 2, "ANGLE", radians(35.0)
        clean(applied(part).data)
        part.name = f"{name} part {names[i]}"
        solids.append(require_closed(part, single=False))
    ob = solids[0]
    tmp = bpy.data.collections.new(name + " operands")
    bpy.context.scene.collection.children.link(tmp)
    for part in solids[1:]:
        _collection(collection).objects.unlink(part)
        tmp.objects.link(part)
    mod = ob.modifiers.new("Union", "BOOLEAN")
    mod.operation, mod.solver, mod.operand_type, mod.collection = "UNION", "EXACT", "COLLECTION", tmp
    mod.material_mode = "INDEX"
    applied(ob)
    ob.name = ob.data.name = name
    clean(ob.data)
    require_closed(ob)
    for part in solids[1:]:
        d = part.data
        bpy.data.objects.remove(part, do_unlink=True)
        bpy.data.meshes.remove(d)
    bpy.data.collections.remove(tmp)
    return ob

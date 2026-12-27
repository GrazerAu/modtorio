"""Coat: a film caked onto a moving part, such as ore dust on a millstone or slurry on a roller.

A coat is a **detachable object** in `skills/forge-model/SKILL.md`'s sense: what lies on a turning
stone reads no datum of the building, only the part it rides on. Its first consumer is
a stone crusher's pass 08, whose millstones carry the ore's dust.

`shell_on` builds it as a shell: the part's mesh pushed out along its normals, a float point
attribute holding the caller's cover per vertex in the part's local frame, the faces no cover
reaches cut away, parented to the part so it turns with it, casting no shadow. `cover_alpha`
wires that attribute onto the caller's look, a material whose one Principled BSDF drives the
surface.

**The cover is that BSDF's own Alpha, never a mix with a Transparent BSDF.** The finish-certified
gate traces only the measured inputs of a surface one Principled BSDF drives
(`forge.bl.finish._surface_bsdf`, `forge.finish.MEASURED`); a mixed surface is traced through
every input, so the look's Bevel and Bump on the normal count as world reads and the gate refuses
the moving part. That refused the crusher's dust until its cover moved onto the BSDF's alpha.

**Two bounds are refused rather than left to the caller.** The shell must stand further off the
part than the holdout-ties gate's `DISTANCE`, or the tint pass's tie check fails on the pair
(0.5 mm cleared it on the crusher; the clearance to whatever the part rolls over is the caller's,
and 1.5 mm grazed the crusher's bed). And the cut must lie where the wiring already draws nothing
(`clear_below`), so the mesh border the cut leaves is invisible and the coat does not end on a
straight line (`model-materials.md`).

The bounds are pure Python, so `tests/test_coat.py` checks them in system Python; `shell_on` and
`cover_alpha` import Blender inside their bodies.
"""

from __future__ import annotations

from ... import finish as _ff
from ... import holdout_ties as _ties

COAT = "forge_coat"
"""Material property: the point attribute `cover_alpha` wired the material's alpha to."""
CLEAR = "forge_coat_clear"
"""Material property: the cover under which that wiring draws nothing (`clear_below`)."""


def clear_below(ease_low: float, edge_shift: float) -> float:
    """The cover under which `cover_alpha`'s alpha is 0 wherever the edge noise falls: the
    noise moves the cover by at most half `edge_shift` either way, and the ease starts at
    `ease_low`."""
    return ease_low - abs(edge_shift) / 2.0


def check_offset(offset: float) -> None:
    """Refuse a shell closer to its part than the holdout-ties gate's tie distance."""
    if offset <= _ties.DISTANCE:
        raise ValueError(f"the coat's offset {offset:g} lies within the holdout-ties distance "
                         f"{_ties.DISTANCE:g} of its part; raise it")


def check_cut(cut: float, clear: float) -> None:
    """Refuse a cut above the cover where the material draws nothing: the border it leaves
    would show as a straight edge."""
    if cut > clear:
        raise ValueError(f"the coat's cut {cut:g} is over {clear:g}, where its material still "
                         f"draws; the cut border would show. Lower the cut")


def cut_away(covers, cut: float) -> bool:
    """Whether a face whose vertices carry `covers` is cut: only when every one is under `cut`,
    so a face with any covered corner keeps the fall of its cover."""
    return all(c < cut for c in covers)


def cover_alpha(m, attribute: str, *, edge_scale: float = 9.0, edge_detail: float = 3.0,
                edge_rough: float = 0.55, edge_shift: float = 1.2, ease=(0.3, 0.7),
                body_scale: float = 18.0, body_detail: float = 4.0, body_rough: float = 0.6,
                body_from=(0.35, 0.65), body_to=(0.4, 0.92)):
    """Wire point attribute `attribute` onto material `m`'s Principled BSDF Alpha, in place;
    copy a shared look first. Returns `m`.

    `m`'s surface must be driven by one Principled BSDF whose Alpha nothing feeds yet. The
    cover is shifted by `edge_shift` times an object-space noise (`edge_*`) less a half, so the
    edge wanders, eased by a smoothstep over `ease`, and thinned by a finer noise (`body_*`)
    mapped from `body_from` to `body_to`, so the part shows through the coat in patches. Every
    read is in the part's own frame, so the coat holds still on the part as it turns, and
    as it bends once `wear.hold_rest` is on. Records
    the attribute and `clear_below` on `m` for `shell_on`."""
    from ..materials.wear import Wire

    nt = m.node_tree
    out = nt.get_output_node("CYCLES") if nt is not None else None
    fed = _ff.feeder(out.inputs["Surface"]) if out is not None else None
    if not fed or fed[0].type != "BSDF_PRINCIPLED":
        raise ValueError(f"{m.name}: a coat's cover is its one Principled BSDF's Alpha, and "
                         f"{'nothing' if not fed else fed[0].bl_idname} drives the surface")
    bsdf = fed[0]
    if _ff.feeder(bsdf.inputs["Alpha"]) is not None:
        raise ValueError(f"{m.name}: the Principled BSDF's Alpha is already fed")
    w = Wire(nt, local=True)
    p = w.position()
    cover = w.node("ShaderNodeAttribute", attribute_type="GEOMETRY",
                   attribute_name=attribute).outputs["Fac"]
    edge = w.add(cover, w.mul(w.sub(w.noise(p, edge_scale, edge_detail, edge_rough), 0.5),
                              edge_shift))
    body = w.node("ShaderNodeMapRange", clamp=True)
    w.feed(body.inputs["Value"], w.noise(p, body_scale, body_detail, body_rough))
    for key, value in zip(("From Min", "From Max", "To Min", "To Max"), (*body_from, *body_to)):
        body.inputs[key].default_value = value
    w.feed(bsdf.inputs["Alpha"], w.mul(w.remap(edge, ease[0], ease[1], smooth=True),
                                       body.outputs["Result"]))
    m[COAT] = attribute
    m[CLEAR] = clear_below(ease[0], edge_shift)
    return m


def shell_on(part, cover, material, *, offset: float, cut: float, name: str | None = None,
             collection: str | None = None, smooth_angle: float = 60.0):
    """Dust, fines or slurry caked onto rigid mesh object `part`, as a shell that turns with it:
    a new object `name` (default `<part> coat`), replacing one of that name, in `collection`
    (default the part's first).

    Built from the part's evaluated mesh, so its modifiers are in the coat. `cover(co)` gives
    each vertex's cover from its local position, before the shell moves `offset` out along
    the normals; it is stored in the attribute `material` was wired with (`cover_alpha`). A
    face is cut when every vertex is under `cut` (`cut_away`), then loose vertices go. The
    object is parented to `part` with identity parent inverse and basis, so it turns with it,
    takes `material` and casts no shadow. The caller copies the part's pass membership
    (`forge_passes`) and anything else the coat shares with it."""
    import bmesh
    import bpy
    from mathutils import Matrix

    from .. import bm as fbm

    attribute = material.get(COAT)
    if attribute is None:
        raise ValueError(f"{material.name}: wire the coat's material with cover_alpha first")
    check_offset(offset)
    check_cut(cut, material[CLEAR])
    b = bmesh.new()
    b.from_object(part, bpy.context.evaluated_depsgraph_get())
    b.normal_update()
    layer = b.verts.layers.float.new(attribute)
    for v in b.verts:
        v[layer] = cover(v.co.copy())
    for v in b.verts:
        v.co += v.normal * offset
    bmesh.ops.delete(b, geom=[f for f in b.faces if cut_away([v[layer] for v in f.verts], cut)],
                     context="FACES")
    bmesh.ops.delete(b, geom=[v for v in b.verts if not v.link_faces], context="VERTS")
    if not b.faces:
        b.free()
        raise ValueError(f"{part.name}: the cover reaches no face of the part")
    name = name or f"{part.name} coat"
    old = bpy.data.objects.get(name)
    if old is not None:
        me = old.data
        bpy.data.objects.remove(old)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    ob = fbm.emit(b, name, collection)
    if collection is None and part.users_collection[0] is not bpy.context.scene.collection:
        bpy.context.scene.collection.objects.unlink(ob)
        part.users_collection[0].objects.link(ob)
    ob.data.materials.append(material)
    fbm.shade_auto(ob, smooth_angle)
    ob.parent = part
    ob.matrix_parent_inverse = Matrix.Identity(4)
    ob.matrix_basis = Matrix.Identity(4)
    ob.visible_shadow = False
    return ob

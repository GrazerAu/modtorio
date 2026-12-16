"""The vanilla heat pipe on a building's own tubes.

A heat pipe a building draws must read as the vanilla heat pipe it meets on the next tile, and a
copper lit by the building's own lights does not: vanilla lights its run across the screen dark
with a faint highlight and its run up the screen bright, though their tops face the same way. So
the tubes carry vanilla's own pixels. `material` emits, at each surface point, the pixel of
vanilla's straight heat pipe at the same place across and along its tube:

- across, the point's offset on screen from its tube's axis in tube radii, `-N . normalize(I x T)`,
  on the line vanilla's tube of the same role is centred on (`forge.heat_pipe.roles`);
- along, the point's distance along its tube on screen, which `tag` writes.

The pixels are vanilla's six straight variants laid end to end with the clamp cut out
(`forge.heat_pipe.strips`), through the forge's view in reverse, so the render saves them as they
are, with per-line gains calibrated through the render (`scripts/heat_pipe_match.py
--calibrate`). They are emission for the camera alone, labelled `render.SURFACE_EMISSION` so the
base pass keeps them and the emission-only passes do not, and the grade passes them by
(`grade.UNGRADED`). Other rays see a diffuse of the copper's mean colour, so the tubes neither
light the building nor go black in what reflects them.

At `HeatGlow` 1 the tubes draw vanilla's heated heat pipe instead, at its alpha, through the same
view, for the glow layer. Every pass that draws the material refuses a scene with another view;
`repaint` paints the surfaces for a pass that renders through its own view (a `khronos_ao`
building's Khronos base and linear glow) before that check.

`tag` reads each connected tube of an object as straight or a circular arc and writes the
attributes the material reads, for the scene's camera and the object's placement; the passes
that draw the material refuse a mesh tagged for another. Tubes are `RADIUS` thick and `HALF_GAP` from their run's centre line. `run_axis` puts a
connection's tubes on the lines of the vanilla heat pipe on the next tile, `view_cut` ends them
on that tile's edge on screen, and `ground_shadow` lays vanilla's baked shadow beside a run on the
ground.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector, kdtree

from .. import connections as conn
from .. import heat_pipe as hp
from ..heat_pipe import HALF_GAP, RADIUS
from ..paths import factorio_data
from . import grade, rig
from .render import SURFACE_EMISSION, SURFACE_TAG, SURFACE_TAGGED, SURFACE_VIEW, surface_tag, view_key

AXIS, ALONG, TUBE, ACROSS = "heat_axis", "heat_along", "heat_tube", "heat_across"
GLOW = "HeatGlow"
RECORD = "forge_heat_pipe"
RAMP = "forge_heat_pipe_ramp"
"""A `ground_shadow` material's lines, RGBA levels, so `repaint` can paint it for another view."""
Z = Vector((0.0, 0.0, 1.0))

__all__ = ["RADIUS", "HALF_GAP", "material", "paint", "repaint", "tag", "tile_centre", "run_axis", "view_cut",
           "ground_shadow", "straight_run", "ppt", "squash", "socket", "socket_measure", "body_trees"]


def _load(path: Path) -> np.ndarray:
    im = bpy.data.images.load(str(path), check_existing=False)
    im.colorspace_settings.name = "Non-Color"    # a 16-bit PNG loads as float, linearised otherwise
    try:
        return np.array(im.pixels[:], np.float64).reshape(im.size[1], im.size[0], 4)[::-1] * 255.0
    finally:
        bpy.data.images.remove(im)


def vanilla(kind: str, run: str) -> list[np.ndarray]:
    """A run's six vanilla variants, lines down axis 0."""
    folder = factorio_data() / hp.SPRITE_DIR
    return [hp.across_first(_load(folder / n), run) for n in hp.sprite_names(kind, run)]


def _basis(scene):
    m = scene.camera.matrix_world.to_3x3()
    return ((m @ Vector((0, 0, 1))).normalized(), (m @ Vector((1, 0, 0))).normalized(),
            (m @ Vector((0, 1, 0))).normalized())


def _screen(scene):
    """World vector to sprite pixels on screen, x right and y down, at 64 per tile."""
    _, right, up = _basis(scene)
    return lambda v: Vector((v.dot(right), -v.dot(up))) * hp.PX


def squash(scene) -> float:
    """The ground's depth on screen per unit."""
    return abs(_basis(scene)[2].y)


def ppt(scene) -> int:
    return round(scene.render.resolution_x / scene.camera.data.ortho_scale)


def _run(d: Vector) -> str:
    return "vertical" if abs(d[1]) > abs(d[0]) else "horizontal"


# --- Colour -------------------------------------------------------------------------------------

def view_curve(scene, current: bool = False):
    """The forge view per channel (`rig.view`), or with `current` the view the scene is set to
    now: linear inputs and the sRGB levels they save as. The curve is measured on grey, so it
    is exact for a per-channel view (the forge view, `LINEAR_VIEW`); a view that couples
    channels, as Khronos PBR Neutral does above its shoulder, is matched on grey only."""
    xs = np.concatenate([[0.0], np.geomspace(1e-5, 1.0, 4096), np.linspace(1.0, 4.0, 257)[1:]])
    im = bpy.data.images.new("FORGE_ViewCurve", len(xs), 1, alpha=True, float_buffer=True)
    vs, st = scene.view_settings, scene.render.image_settings
    kept = ({k: getattr(vs, k) for k in ("view_transform", "look", "exposure", "gamma")},
            {k: getattr(st, k) for k in ("file_format", "color_mode", "color_depth")})
    path = Path(tempfile.mkdtemp()) / "view-curve.png"
    try:
        if not current:
            rig.view(scene)
        st.file_format, st.color_mode, st.color_depth = "PNG", "RGBA", "16"
        im.pixels.foreach_set(np.column_stack([xs, xs, xs, np.ones_like(xs)]).astype(np.float32).ravel())
        im.save_render(str(path), scene=scene)
        key = view_key(scene)
    finally:
        for k, v in kept[0].items():
            setattr(vs, k, v)
        for k, v in kept[1].items():
            setattr(st, k, v)
        bpy.data.images.remove(im)
    ys = _load(path)[0, :, :3]
    path.unlink()
    path.parent.rmdir()
    return xs, np.maximum.accumulate(ys, 0), key


def _through(curve, c):
    """The linear values that save as sRGB levels c through `curve`."""
    xs, ys, _ = curve
    flat = np.asarray(c, np.float64).reshape(-1, 3)
    out = [np.interp(flat[:, k], ys[:, k] + np.arange(len(xs)) * 1e-9, xs) for k in range(3)]
    return np.stack(out, 1).reshape(np.shape(c))


def _srgb(c):
    """The linear reflectance of sRGB levels c."""
    c = np.asarray(c, np.float64) / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _image(name: str, px: np.ndarray):
    im = bpy.data.images.get(name)
    h, w = px.shape[:2]
    if im is not None and tuple(im.size) != (w, h):
        bpy.data.images.remove(im)
        im = None
    if im is None:
        im = bpy.data.images.new(name, w, h, alpha=True, float_buffer=True)
        im.colorspace_settings.name = "Non-Color"
    full = np.ones((h, w, 4), np.float32)
    full[..., :px.shape[2]] = px
    im.pixels.foreach_set(full[::-1].ravel())
    im.update()
    im.pack()
    return im


# --- Material -----------------------------------------------------------------------------------

def _graph(nt):
    def node(kind, **props):
        n = nt.nodes.new(kind)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def link(source, target):
        if isinstance(source, (int, float, tuple)):
            target.default_value = source
        else:
            nt.links.new(source, target)

    def math(op, a, b, c=None):
        n = node("ShaderNodeMath", operation=op)
        for i, v in enumerate((a, b, c)):
            if v is not None:
                link(v, n.inputs[i])
        return n.outputs[0]

    def vec(op, a, b=None):
        n = node("ShaderNodeVectorMath", operation=op)
        link(a, n.inputs[0])
        if b is not None:
            link(b, n.inputs[1])
        return n.outputs["Value" if op == "DOT_PRODUCT" else "Vector"]

    def attr(name, out="Fac"):
        return node("ShaderNodeAttribute", attribute_type="GEOMETRY", attribute_name=name).outputs[out]

    def mix(factor, a, b):
        n = node("ShaderNodeMix", data_type="RGBA")
        ins = {s.identifier: s for s in n.inputs}
        link(factor, ins["Factor_Float"])
        link(a, ins["A_Color"])
        link(b, ins["B_Color"])
        return next(s for s in n.outputs if s.identifier == "Result_Color")

    def shader_mix(factor, a, b):
        n = node("ShaderNodeMixShader")
        link(factor, n.inputs[0])
        link(a, n.inputs[1])
        link(b, n.inputs[2])
        return n.outputs[0]

    return node, link, math, vec, attr, mix, shader_mix


def _names(name, run):
    return {k: f"{name}_{run}_{k}" for k in ("base", "heated", "heated_alpha")}


def material(name: str, scene, gains: dict | None = None):
    """The vanilla heat pipe material `name`, rebuilt if it exists. `gains` per run, (64, 3) per
    strip line, default the calibrated `forge.heat_pipe.GAINS` for the forge view at this scene's
    pixels per tile. Adds the `grade.UNGRADED` AOV to every view layer and feeds it to each
    scene's grade."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    node, link, math, vec, attr, mix, shader_mix = _graph(nt)
    sq = squash(scene)
    T = node("ShaderNodeVectorTransform", vector_type="VECTOR", convert_from="OBJECT", convert_to="WORLD")
    link(attr(AXIS, "Vector"), T.inputs["Vector"])
    geo = node("ShaderNodeNewGeometry")
    across = vec("NORMALIZE", vec("CROSS_PRODUCT", geo.outputs["Incoming"], T.outputs["Vector"]))
    off = math("MULTIPLY", vec("DOT_PRODUCT", geo.outputs["Normal"], across), -1.0)
    tube, along, run_across = attr(TUBE), attr(ALONG), attr(ACROSS)
    colour = {}
    for run in hp.RUNS:
        first = vanilla("base", run)[0]
        c0, c1 = hp.roles(first, run, sq)
        line = math("MULTIPLY_ADD", off, RADIUS * hp.PX, math("MULTIPLY_ADD", tube, c1 - c0, c0))
        uv = node("ShaderNodeCombineXYZ")
        link(math("DIVIDE", along, float(hp.STRIP_WIDTH)), uv.inputs["X"])
        link(math("DIVIDE", math("SUBTRACT", float(hp.PX), line), float(hp.PX)), uv.inputs["Y"])
        for kind, image_name in _names(name, run).items():
            tx = node("ShaderNodeTexImage", interpolation="Closest", extension="REPEAT", name=image_name)
            link(uv.outputs[0], tx.inputs["Vector"])
            colour[run, kind] = tx.outputs["Color"]
    look = {k: mix(run_across, colour["vertical", k], colour["horizontal", k])
            for k in ("base", "heated", "heated_alpha")}
    surface = node("ShaderNodeEmission", label=SURFACE_EMISSION)
    link(look["base"], surface.inputs["Color"])
    hot = node("ShaderNodeEmission")
    link(look["heated"], hot.inputs["Color"])
    clear = node("ShaderNodeBsdfTransparent").outputs[0]
    heated = shader_mix(math("MULTIPLY", look["heated_alpha"], 1.0), clear, hot.outputs[0])
    glow = node("ShaderNodeValue", name=GLOW, label=GLOW)
    glow.outputs[0].default_value = 0.0
    shown = shader_mix(glow.outputs[0], surface.outputs[0], heated)
    bounce = node("ShaderNodeBsdfDiffuse", name="Bounce")
    camera = node("ShaderNodeLightPath").outputs["Is Camera Ray"]
    out = node("ShaderNodeOutputMaterial")
    link(shader_mix(camera, bounce.outputs[0], shown), out.inputs["Surface"])
    aov = node("ShaderNodeOutputAOV", aov_name=grade.UNGRADED)
    aov.inputs["Value"].default_value = 1.0
    m[SURFACE_TAGGED] = True
    paint(m, scene, gains)
    _ungraded()
    return m


def gains_key(scene, curve=None) -> dict:
    """What the gains for `scene` must be calibrated for (`forge.heat_pipe.gains_key`)."""
    return hp.gains_key((curve or view_curve(scene))[2], ppt(scene), scene.cycles.filter_width,
                        squash(scene), hp.sources(factorio_data()))


def paint(m, scene, gains: dict | None = None, flat: bool = False, current: bool = False) -> dict:
    """Write material `m`'s images for the forge view, or with `current` the scene's view now
    (`view_curve`): the base strips times `gains`, or per line their mean when `flat`, for
    calibrating, and the heated strips. Records the view, sources and gains on the material.
    Returns the strips."""
    curve = view_curve(scene, current)
    if gains is None:
        gains = hp.read_gains(gains_key(scene, curve))
    made, mean = {}, []
    for run in hp.RUNS:
        s = hp.strips(vanilla("base", run), vanilla("heated", run))
        made[run] = s
        base = s["base"][..., :3]
        if flat:
            base = np.repeat(base.mean(1, keepdims=True), base.shape[1], 1)
        names = _names(m.name, run)
        images = {"base": _image(names["base"], _through(curve, np.clip(base * gains[run][:, None, :], 0, 255))),
                  "heated": _image(names["heated"], _through(curve, s["heated"][..., :3])),
                  "heated_alpha": _image(names["heated_alpha"],
                                         np.repeat(s["heated"][..., 3:] / 255.0, 3, -1))}
        for kind, im in images.items():
            m.node_tree.nodes[names[kind]].image = im
        mean.append(base.reshape(-1, 3).mean(0))
    bounce = m.node_tree.nodes["Bounce"]
    bounce.inputs["Color"].default_value = (*_srgb(np.mean(mean, 0)).tolist(), 1.0)
    m[SURFACE_VIEW] = curve[2]
    m[RECORD] = json.dumps({"sources": hp.sources(factorio_data()), "flat": flat,
                            "gains": {run: np.asarray(gains[run]).round(4).tolist() for run in hp.RUNS}})
    return made


def _ramp_colours(m, lines, curve) -> None:
    els = sorted(next(n for n in m.node_tree.nodes if n.type == "VALTORGB").color_ramp.elements,
                 key=lambda e: e.position)
    colours = _through(curve, np.array([c[:3] for c in lines], np.float64))
    for e, c, line in zip(els, colours, lines):
        e.color = (*c.tolist(), float(line[3]) / 255.0)


def repaint(scene) -> list[str]:
    """Repaint every heat pipe surface (`material`, `ground_shadow`) drawn for another view than
    the scene's now, for that view, and return their names.

    A building pass can render through its own view: under a project's `khronos_ao` building
    grade the base pass renders through Khronos PBR Neutral and the shadow and glow through
    `LINEAR_VIEW` (`render.pass_view`). The surfaces carry vanilla's pixels through the view in
    reverse, so each pass needs them painted for its view: call this after the pass's view is
    set and before its surface check (`render._require_surfaces`) refuses a stale surface.

    A repaint keeps the gains the material was made with, which `scripts/heat_pipe_match.py
    --calibrate` measured through the forge view. The view itself is inverted from its measured
    curve; that the gains hold through another view is assumed, not calibrated."""
    key = view_key(scene)
    stale = [m for m in bpy.data.materials if hasattr(m, "get") and m.get(SURFACE_VIEW) is not None
             and m.get(SURFACE_VIEW) != key and (m.get(RECORD) is not None or m.get(RAMP) is not None)]
    if not stale:
        return []
    curve = view_curve(scene, current=True)
    for m in stale:
        if m.get(RECORD) is not None:
            record = json.loads(m[RECORD])
            gains = {run: np.asarray(record["gains"][run], np.float64) for run in hp.RUNS}
            paint(m, scene, gains, flat=bool(record.get("flat")), current=True)
        else:
            _ramp_colours(m, json.loads(m[RAMP]), curve)
            m[SURFACE_VIEW] = curve[2]
    return sorted(m.name for m in stale)


def _ungraded():
    """Give every view layer the `grade.UNGRADED` AOV and feed it to each scene's grade; raise
    where a scene's grade does not take it."""
    for sc in bpy.data.scenes:
        for layer in sc.view_layers:
            if grade.UNGRADED not in layer.aovs:
                aov = layer.aovs.add()
                aov.name, aov.type = grade.UNGRADED, "VALUE"
        if grade._group_node(sc) is not None and not grade.link_ungraded(sc):
            raise ValueError(f"the compositor of scene {sc.name} shows no {grade.UNGRADED} output "
                             "for its grade to take")


# --- Tagging --------------------------------------------------------------------------------------

def _face_axes(me, mw):
    """Per face, the axis its tube turns about: the main direction of the cross products of its
    normal with those of its smooth neighbours. Zero on a face with none, such as an end cap."""
    count = len(me.polygons)
    rot = np.array(mw.to_3x3().inverted().transposed())
    normals = np.zeros(count * 3)
    me.polygons.foreach_get("normal", normals)
    normals = normals.reshape(count, 3) @ rot.T
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    faces = {}
    for poly in me.polygons:
        for key in poly.edge_keys:
            faces.setdefault(key, []).append(poly.index)
    pairs = np.array([f[:2] for f in faces.values() if len(f) >= 2], int).reshape(-1, 2)
    same = (normals[pairs[:, 0]] * normals[pairs[:, 1]]).sum(1)
    smooth = pairs[same >= 0.7071]
    turn = np.cross(normals[smooth[:, 0]], normals[smooth[:, 1]])
    tensor = np.zeros((count, 3, 3))
    outer = turn[:, :, None] * turn[:, None, :]
    np.add.at(tensor, smooth[:, 0], outer)
    np.add.at(tensor, smooth[:, 1], outer)
    w, v = np.linalg.eigh(tensor)
    axis = v[:, :, 2].copy()
    axis[w[:, 2] < 1e-12] = 0
    return axis


def _islands(bm):
    comp = [-1] * len(bm.verts)
    comps = []
    for v in bm.verts:
        if comp[v.index] >= 0:
            continue
        stack, island = [v], []
        while stack:
            u = stack.pop()
            if comp[u.index] >= 0:
                continue
            comp[u.index] = len(comps)
            island.append(u.index)
            stack.extend(e.other_vert(u) for e in u.link_edges)
        comps.append(island)
    return comp, comps


def _oriented(n: Vector) -> Vector:
    """`n` or `-n`, whichever points up, else east, else north: an eigenvector carries no sign."""
    for k in (2, 0, 1):
        if abs(n[k]) > 0.1:
            return n if n[k] > 0 else -n
    return n


def tag(ob, scene) -> dict:
    """Write the material's attributes on tube mesh `ob` for the scene's camera and `ob`'s
    placement: per corner the tube's axis (`heat_axis`, object space, pointing right or up the
    screen, a face's corners alike), per point its distance along the tube on screen in sprite
    pixels (`heat_along`) and how nearly it runs across the screen (`heat_across`), per face which
    tube of its pair it belongs to (`heat_tube`, 0 the front or right one), and on the mesh the
    camera and placement they hold for (`render.SURFACE_TAG`), which the passes that draw it
    check. Each connected part is a tube: straight when nearly all its faces turn about one axis,
    else a circular arc fitted in its plane. Each tube has a partner, the nearest of its kind
    within three radii and a hand's breadth, and is within a pixel of vanilla's width; raises
    otherwise. An arc pair shares one plane and counts along from the same angle, so its two
    tubes keep one phase."""
    inc = _basis(scene)[0]
    scr = _screen(scene)
    me, mw = ob.data, ob.matrix_world
    fax = _face_axes(me, mw)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    pos = [mw @ v.co for v in bm.verts]
    comp, comps = _islands(bm)
    cfaces = [[] for _ in comps]
    for f in bm.faces:
        cfaces[comp[f.verts[0].index]].append(f.index)
    fcentre = np.array([(mw @ f.calc_center_median())[:] for f in bm.faces]).reshape(-1, 3)
    centres = [mw @ f.calc_center_median() for f in bm.faces]
    corners = [list(me.polygons[f.index].loop_indices) for f in bm.faces]
    bm.free()

    info = []
    for ci, island in enumerate(comps):
        P = np.array([pos[i][:] for i in island])
        c0 = P.mean(0)
        keep = np.linalg.norm(fax[cfaces[ci]], axis=1) > 0.5
        A, F = fax[cfaces[ci]][keep], fcentre[cfaces[ci]][keep]
        if len(A) < 3:
            raise ValueError(f"{ob.name}: part {ci} has no smooth tube faces to read an axis from")
        w, v = np.linalg.eigh((A[:, :, None] * A[:, None, :]).sum(0))
        main = v[:, 2]
        if (np.abs(A @ main) > np.cos(np.radians(12))).mean() > 0.95:
            info.append(dict(kind="line", c0=Vector(c0), T=Vector(main)))
            continue
        n = _oriented(Vector(v[:, 0]))
        e1 = n.cross(Z if abs(n.z) < 0.9 else Vector((1, 0, 0))).normalized()
        info.append(dict(kind="arc", n=n, e1=e1, e2=n.cross(e1), P=P,
                         C=Vector(hp.arc_centre(F, A, c0, e1, n.cross(e1)))))

    def radial(I_, p):
        r = p - I_["C"]
        return r - I_["n"] * r.dot(I_["n"])

    def centre(ci, p):
        I_ = info[ci]
        if I_["kind"] == "line":
            return I_["c0"] + I_["T"] * (p - I_["c0"]).dot(I_["T"])
        return I_["C"] + radial(I_, p).normalized() * I_["r"]

    def tangent(ci, p):
        I_ = info[ci]
        return I_["T"].copy() if I_["kind"] == "line" else I_["n"].cross(radial(I_, p)).normalized()

    def canon(T):
        d = scr(T)
        return -T if d[0] - d[1] < 0 else T

    trees = []
    for island in comps:
        kd = kdtree.KDTree(len(island))
        for j, i in enumerate(island):
            kd.insert(pos[i], j)
        kd.balance()
        trees.append(kd)
    partner = {}
    for ci, island in enumerate(comps):
        best = None
        for cj in range(len(comps)):
            if cj != ci and info[cj]["kind"] == info[ci]["kind"]:
                d = float(np.median([trees[cj].find(pos[i])[2] for i in island[::max(1, len(island) // 40)]]))
                if d < 3 * RADIUS + 0.16 and (best is None or d < best[1]):
                    best = (cj, d)
        partner[ci] = best[0] if best else None
    lonely = [ci for ci, cj in partner.items() if cj is None or partner[cj] != ci]
    if lonely:
        raise ValueError(f"{ob.name}: tubes {lonely} have no partner of their kind; a heat pipe is a pair")
    for ci, cj in partner.items():
        I_, J_ = info[ci], info[cj]
        if ci < cj and I_["kind"] == "arc":
            tilt = abs(I_["n"].dot(J_["n"]))
            if tilt < 0.99:
                raise ValueError(f"{ob.name}: arcs {ci} and {cj} of a pair lie in planes "
                                 f"{np.degrees(np.arccos(min(1.0, tilt))):.1f} degrees apart")
            J_.update(n=I_["n"], e1=I_["e1"], e2=I_["e2"])
    for I_ in info:
        if I_["kind"] == "arc":
            rel = I_.pop("P") - np.array(I_["C"])
            rel -= np.outer(rel @ np.array(I_["n"]), np.array(I_["n"]))
            I_["r"] = float(np.linalg.norm(rel, axis=1).mean())
    wide = {}
    for ci, island in enumerate(comps):
        width = 2 * float(np.median([(pos[i] - centre(ci, pos[i])).length for i in island])) * hp.PX
        if abs(width - 2 * RADIUS * hp.PX) >= 1.0:
            wide[ci] = round(width, 2)
    if wide:
        raise ValueError(f"{ob.name}: tubes {wide} px across; vanilla's are {2 * RADIUS * hp.PX:g}")

    def angles(c):
        I_ = info[c]
        return [float(np.arctan2(radial(I_, pos[i]).dot(I_["e2"]), radial(I_, pos[i]).dot(I_["e1"])))
                for i in comps[c]]

    along = [0.0] * len(pos)
    for ci, island in enumerate(comps):
        I_ = info[ci]
        if I_["kind"] == "line":
            T = canon(I_["T"])
            d = scr(T)
            k = d.length * (-1.0 if abs(d[1]) > abs(d[0]) else 1.0)
            for i in island:
                along[i] = k * pos[i].dot(T)
            continue
        cj = partner[ci]
        start = hp.arc_start(angles(ci) + angles(cj))
        rr = (I_["r"] + info[cj]["r"]) / 2
        th = start + np.linspace(0.0, 2 * np.pi, 1441)
        speed = np.array([scr(I_["n"].cross(I_["e1"] * np.cos(t) + I_["e2"] * np.sin(t))).length for t in th])
        arc = np.concatenate([[0], np.cumsum((speed[1:] + speed[:-1]) / 2 * np.diff(th))]) * rr
        for i, a in zip(island, angles(ci)):
            along[i] = float(np.interp(np.mod(a - start, 2 * np.pi), th - start, arc))

    role, axis = [], [None] * len(me.loops)
    for fi, fc in enumerate(centres):
        ci = comp[me.loops[corners[fi][0]].vertex_index]
        cj = partner[ci]
        Tf = tangent(ci, fc)
        sign = 1.0 if canon(Tf) == Tf else -1.0
        for li in corners[fi]:
            axis[li] = tangent(ci, pos[me.loops[li].vertex_index]) * sign
        q = pos[comps[cj][trees[cj].find(fc)[1]]]
        w = inc.cross(Tf * sign).normalized()
        role.append(0.0 if (centre(ci, fc) - centre(cj, q)).dot(w) < 0 else 1.0)
    inv = mw.to_3x3().inverted()
    for name in (AXIS, ALONG, TUBE, ACROSS):
        if name in me.attributes:
            me.attributes.remove(me.attributes[name])
    me.attributes.new(AXIS, "FLOAT_VECTOR", "CORNER").data.foreach_set(
        "vector", [c for T in axis for c in (inv @ T)])
    me.attributes.new(ALONG, "FLOAT", "POINT").data.foreach_set("value", along)
    me.attributes.new(TUBE, "FLOAT", "FACE").data.foreach_set("value", role)
    flat = [scr(tangent(comp[i], p)) for i, p in enumerate(pos)]
    me.attributes.new(ACROSS, "FLOAT", "POINT").data.foreach_set(
        "value", [abs(d[0]) / max(d.length, 1e-9) for d in flat])
    me[SURFACE_TAG] = surface_tag(ob, scene)
    return {"tubes": [(i["kind"], round(i.get("r", 0.0), 3)) for i in info],
            "partners": partner, "faces": len(role), "role 1": int(sum(role))}


# --- Placement ------------------------------------------------------------------------------------

def tile_centre(spec, east: float, south: float) -> Vector:
    """The ground point the engine draws at the entity's position plus (`east`, `south`) tiles:
    a tile's centre for whole offsets on an odd footprint, half offsets on an even one. The
    entity's position is not the ground origin but where the registration puts it
    (`forge.connections.ground_y`)."""
    return Vector((east, conn.ground_y(spec, south), 0.0))


def run_axis(scene, tile, axis, z: float) -> Vector:
    """The point at height `z` on the centre line of a run along ground direction `axis` whose tubes
    land on the lines of the vanilla heat pipe drawn on the tile centred at ground point `tile`.
    Its position along the run is the tile centre's; across the run it is exact to the sub-pixel."""
    scr = _screen(scene)
    axis = Vector(axis).normalized()
    run = _run(scr(axis))
    k = 1 if run == "horizontal" else 0
    across = Z.cross(axis).normalized()
    target = hp.roles(vanilla("base", run)[0], run, squash(scene))[0] - hp.PX / 2
    tile = Vector(tile)
    start = Vector((tile.x, tile.y, z))
    tubes = [across * (u * HALF_GAP[run]) for u in (-1, 1)]
    front = max(tubes, key=lambda t: scr(start + t - tile)[k])
    t = (target - scr(start + front - tile)[k]) / scr(across)[k]
    return start + across * t


def view_cut(ob, edge, outward, scene) -> None:
    """End the tubes of `ob` on a plane through ground point `edge` that holds the view and the
    ground across `outward`, and drop what lies beyond: the cut faces edge-on, and the tubes'
    image stops on the screen line where the next tile's sprite starts. A tube must reach past
    the plane first; one ending face-on to the camera shows its end as a lighter disc."""
    inc = _basis(scene)[0]
    outward = Vector(outward).normalized()
    normal = Z.cross(outward).cross(-inc).normalized()
    if normal.dot(outward) < 0:
        normal = -normal
    inv = ob.matrix_world.inverted()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], plane_co=inv @ Vector(edge),
                           plane_no=(ob.matrix_world.to_3x3().transposed() @ normal).normalized(),
                           clear_outer=True)
    bm.to_mesh(ob.data)
    bm.free()


def straight_run(name: str, centre, axis, length: float, scene=None):
    """A run of the vanilla heat pipe's two tubes on the ground, centred on `centre` along ground
    direction `axis`, smooth sides and flat ends, linked to the scene and untagged."""
    axis = Vector(axis).normalized()
    across = Z.cross(axis).normalized()
    gap = HALF_GAP[_run(_screen(scene or bpy.context.scene)(axis))]
    bm = bmesh.new()
    for u in (-1, 1):
        frame = Matrix.Translation(Vector(centre) + across * (u * gap) + Z * RADIUS)
        frame @= axis.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=RADIUS, radius2=RADIUS,
                              depth=length, matrix=frame)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = abs(p.normal.dot(axis)) < 0.9
    ob = bpy.data.objects.new(name, me)
    (scene or bpy.context.scene).collection.objects.link(ob)
    return ob


# --- Sockets ---------------------------------------------------------------------------------------
#
# A heat connection's socket at the edge (the contact chamber's pass 15): two tube ends of the
# vanilla heat pipe in a gland, so the vanilla heat pipe on the next tile meets the gland's nut
# rings. The tubes lie on the lines of the vanilla heat pipe on the target tile (`run_axis`) and
# end on the edge as the camera sees it (`view_cut`). The rings' outer face stands `RING_IN` inside
# the edge; where what stands behind the gland is proud of the gland's face, the rings, shortened,
# and the bolts seat on that instead.

def body_trees(scene) -> list:
    """(name, BVH tree) of every drawn body mesh a socket can seat on: not connection hardware,
    not the rig."""
    from mathutils.bvhtree import BVHTree
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for ob in scene.objects:
        if ob.type != "MESH" or ob.hide_render or ob.get(conn.KEY) or ob.name.startswith("FORGE_"):
            continue
        e = ob.evaluated_get(dg)
        me = e.to_mesh()
        verts = [ob.matrix_world @ v.co for v in me.vertices]
        faces = [list(p.vertices) for p in me.polygons]
        e.to_mesh_clear()
        if faces:
            out.append((ob.name, BVHTree.FromPolygons(verts, faces)))
    return out


def _seat(trees, d: Vector, points, radius: float, deepest: float) -> float:
    """How far inside the edge parts at `points` (on the edge, `radius` round each) seat: `deepest`,
    or less where a body face stands proud of it."""
    c = Z.cross(d)
    out = deepest
    for p in points:
        for k in range(13):
            a = k * np.pi / 6
            q = p if k == 12 else p + c * (radius * np.cos(a)) + Z * (radius * np.sin(a))
            for _, t in trees:
                hit = t.ray_cast(q + d * 0.1, -d, 0.1 + deepest)
                if hit[0] is not None:
                    out = min(out, hit[3] - 0.1)
    return out


def socket_geometry(spec, scene, record) -> dict:
    """Where socket `record`'s parts go: its target tile's ground point, outward direction, the
    ground point on the edge its tubes are cut on, and the tube pair's axis point there."""
    d = Vector(conn.OUTWARD[record.edge])
    tile = tile_centre(spec, *record.target)
    p = run_axis(scene, tile, d, record.z)
    w, depth = spec.tiles
    if record.run == "vertical":
        g0 = Vector((p.x, depth / 2.0 * d.y, 0.0))
    else:
        g0 = Vector((w / 2.0 * d.x, p.y, 0.0))
    return {"tile": tile, "outward": d, "edge": g0, "axis": g0 + Z * record.z}


def _hex(bm, at: Vector, d: Vector, radius: float, height: float, sunk: float = 0.0):
    from .bm import revolve_into
    revolve_into(bm, [(0.0, -sunk), (radius, -sunk), (radius, height * 0.75), (radius * 0.8, height),
                      (0.0, height)], segments=6, matrix=conn._frame(at, d))


def socket(spec, scene, record, material, gland_material, trees=None) -> list:
    """The socket at heat place `record`, drawn with the body: the tube pair (`straight_run`, cut on
    the edge, `material` the building's `material`, tagged), the gland (`hp.GLAND_W` across,
    `hp.GLAND_DEPTH` deep, to `hp.gland_top`), its two nut rings and three bolts, the last three in
    `gland_material`. `trees` are `body_trees(scene)`. Raises where the body stands at the edge and
    leaves no room for the rings. Returns the parts, each carrying the place's props."""
    import bmesh as _bmesh
    from . import bm as fbm
    if record.kind != "heat":
        raise ValueError(f"{record.key} is a {record.kind} connection, not a heat one")
    trees = body_trees(scene) if trees is None else trees
    g = socket_geometry(spec, scene, record)
    d, g0, A, z = g["outward"], g["edge"], g["axis"], record.z
    c, gap = Z.cross(d), HALF_GAP[record.run]
    face = hp.RING_IN + hp.RING_T
    top = hp.gland_top(z)
    rings = _seat(trees, d, [A + c * (u * gap) for u in (-1, 1)], hp.RING_R, face)
    t = rings - hp.RING_IN
    if t <= 0.012:
        raise ValueError(f"{record.key}: the body stands {rings:.3f} inside the edge; no room for the "
                         "socket's nut rings")
    bolts = [g0 + c * u + Z * (top - 0.045) for u in hp.BOLTS]
    sunk = [_seat(trees, d, [p], hp.BOLT_R, face) for p in bolts]
    col = conn._collection(conn.COLLECTION, scene)
    tube = straight_run(f"Socket {record.key} tubes",
                        g0 + Z * (z - RADIUS) + d * ((hp.TUBE_OUT - face - hp.TUBE_IN) / 2), d,
                        face + hp.TUBE_IN + hp.TUBE_OUT, scene)
    for users in list(tube.users_collection):
        users.objects.unlink(tube)
    col.objects.link(tube)
    view_cut(tube, g0, d, scene)
    tube.data.materials.append(material)
    b = _bmesh.new()
    size = Matrix.Diagonal((hp.GLAND_W, hp.GLAND_DEPTH, top, 1.0))
    basis = Matrix((c, -d, Z)).transposed().to_4x4()
    basis.translation = g0 - d * (face + hp.GLAND_DEPTH / 2) + Z * (top / 2)
    _bmesh.ops.create_cube(b, size=1.0, matrix=basis @ size)
    gland = fbm.emit(b, f"Socket {record.key} gland", col.name)
    bevel = gland.modifiers.new("Bevel", "BEVEL")
    bevel.width, bevel.segments, bevel.limit_method = 0.008, 2, "ANGLE"
    b = _bmesh.new()
    for u in (-1, 1):
        r0 = RADIUS - 0.004
        fbm.revolve_into(b, [(r0, 0.0), (hp.RING_R, 0.0), (hp.RING_R, t - 0.01), (RADIUS + 0.008, t), (r0, t),
                             (r0, 0.0)], segments=20, matrix=conn._frame(A + c * (u * gap) - d * rings, d))
    b.normal_update()
    _bmesh.ops.recalc_face_normals(b, faces=b.faces)
    ring = fbm.emit(b, f"Socket {record.key} rings", col.name)
    b = _bmesh.new()
    for p, s in zip(bolts, sunk):
        _hex(b, p - d * s, d, hp.BOLT_R, 0.016, sunk=0.004)
    b.normal_update()
    _bmesh.ops.recalc_face_normals(b, faces=b.faces)
    bolt = fbm.emit(b, f"Socket {record.key} bolts", col.name)
    for ob in (gland, ring, bolt):
        ob.data.materials.append(gland_material)
    parts = []
    for part, ob in (("tubes", tube), ("gland", gland), ("rings", ring), ("bolts", bolt)):
        ob[conn.KEY], ob[conn.KIND], ob[conn.PART] = record.key, "heat", part
        ob["connection_seat"] = round(float(rings if part != "bolts" else min(sunk)), 5)
        parts.append(ob)
    tube[conn.HEAT_TAG] = True
    tag(tube, scene)
    return parts


def socket_measure(spec, scene, record, parts) -> dict:
    """Socket `record` measured: each tube's line on screen against the vanilla heat pipe's on the
    target tile (the front or right tube within 0.02 px, the other within 0.5, as pass 15 held
    them), what of the tubes draws past the edge (under 0.02 px), the rings' outer face and their
    room, how far the tubes reach in, their tagging for this scene and camera, and that the
    socket draws with the body. Returns the row with its `problems`."""
    by = {o[conn.PART]: o for o in parts}
    row = {"parts": sorted(by)}
    want_parts = {"tubes", "gland", "rings", "bolts"}
    if set(by) != want_parts:
        row["problems"] = [f"parts {sorted(by)}, want {sorted(want_parts)}"]
        return row
    problems = []
    g = socket_geometry(spec, scene, record)
    d, g0, tile = g["outward"], g["edge"], g["tile"]
    scr = _screen(scene)
    tube = by["tubes"]
    bm_ = bmesh.new()
    bm_.from_mesh(tube.data)
    bm_.verts.ensure_lookup_table()
    comp, comps = _islands(bm_)
    bm_.free()
    world = [tube.matrix_world @ v.co for v in tube.data.vertices]
    row["tubes"] = len(comps)
    if len(comps) != 2:
        problems.append(f"{len(comps)} tubes, want a pair")
    else:
        k = 0 if record.run == "vertical" else 1
        want = hp.roles(vanilla("base", record.run)[0], record.run, squash(scene))
        got = sorted((scr(sum((world[i] for i in island), Vector()) / len(island) - tile)[k] + hp.PX / 2
                      for island in comps), reverse=True)
        err = [round(a - b, 3) for a, b in zip(got, want)]
        row["line error px"] = err
        if abs(err[0]) >= 0.02 or abs(err[1]) >= 0.5:
            problems.append(f"tubes off the vanilla heat pipe's lines by {err} px (front within 0.02, other 0.5)")
    j = 1 if record.run == "vertical" else 0
    sign = 1.0 if scr(d)[j] > 0 else -1.0
    over = max((scr(p - g0)[j]) * sign for p in world)
    row["past edge px"] = round(over, 3)
    if over >= 0.02:
        problems.append(f"the tubes draw {over:.3f} px past the edge")
    inward = [(p - g0).dot(d) for p in world]
    row["tube reach"] = round(-min(inward), 4)
    mw = by["rings"].matrix_world
    ring = [(mw @ v.co - g0).dot(d) for v in by["rings"].data.vertices]
    row["ring face"] = round(-max(ring), 4)
    row["ring room"] = round(max(ring) - min(ring), 4)
    if abs(row["ring face"] - hp.RING_IN) > 1e-3:
        problems.append(f"the rings' outer face stands {row['ring face']} inside the edge, want {hp.RING_IN}")
    if row["ring room"] <= 0.012:
        problems.append(f"the rings have {row['ring room']} room; the body stands at the edge")
    deepest = hp.RING_IN + hp.RING_T + hp.TUBE_IN
    if row["tube reach"] > deepest + 1e-3:
        problems.append(f"the tubes reach {row['tube reach']} inside the edge, past the gland's {deepest:.3f}")
    if row["tube reach"] < -min(ring) - 1e-3:
        problems.append(f"the tubes stop {row['tube reach']} inside the edge, short of the rings' seat")
    m = tube.active_material
    if m is None or not m.get(SURFACE_TAGGED):
        problems.append("the tubes are not in a heat pipe material")
    if not tube.get(conn.HEAT_TAG):
        problems.append(f"the tubes lack `{conn.HEAT_TAG}`, so the glow would leave them out")
    if list(tube.data.get(SURFACE_TAG, [])) != surface_tag(tube, scene):
        problems.append("the tubes are not tagged for this camera and placement")
    if any(o.hide_render for o in parts):
        problems.append("a socket part is hidden from the body render; sockets draw with the body")
    row["problems"] = problems
    return row


# --- Baked shadow ---------------------------------------------------------------------------------

def _ramp_material(name, scene, lines, curve):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    node, link, math, vec, attr, mix, shader_mix = _graph(nt)
    sep = node("ShaderNodeSeparateXYZ")
    link(node("ShaderNodeTexCoord").outputs["UV"], sep.inputs[0])
    ramp = node("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    els = ramp.color_ramp.elements
    while len(els) < len(lines):
        els.new(0.99)
    for k, e in enumerate(sorted(els, key=lambda e: e.position)):
        e.position = k / len(lines)
    _ramp_colours(m, lines, curve)
    link(sep.outputs["X"], ramp.inputs["Fac"])
    shown = node("ShaderNodeEmission", label=SURFACE_EMISSION)
    link(ramp.outputs["Color"], shown.inputs["Color"])
    clear = node("ShaderNodeBsdfTransparent").outputs[0]
    lit = shader_mix(ramp.outputs["Alpha"], clear, shown.outputs[0])
    camera = node("ShaderNodeLightPath").outputs["Is Camera Ray"]
    link(shader_mix(camera, clear, lit), node("ShaderNodeOutputMaterial").inputs["Surface"])
    aov = node("ShaderNodeOutputAOV", aov_name=grade.UNGRADED)
    aov.inputs["Value"].default_value = 1.0
    m[SURFACE_VIEW] = curve[2]
    m[RAMP] = json.dumps([[float(v) for v in line] for line in lines])
    return m


def ground_shadow(name: str, scene, centre, axis, length: float) -> list:
    """Vanilla's baked shadow beside a run of `straight_run` on the ground: flat strips a pixel per
    line outward from each side of the pair, each line vanilla's mean colour and alpha there. The
    camera alone sees them, so they cast nothing."""
    scr = _screen(scene)
    axis = Vector(axis).normalized()
    run = _run(scr(axis))
    k = 1 if run == "horizontal" else 0
    across = Z.cross(axis).normalized()
    if scr(across)[k] < 0:
        across = -across
    per_px = 1.0 / scr(across)[k]
    lines = hp.shadow_lines(vanilla("base", run)[0])
    curve = view_curve(scene)
    centre = Vector(centre)
    made = []
    for side, sign in (("after", 1.0), ("before", -1.0)):
        if not lines[side]:
            continue
        # The ground point on the screen line of the pair's outer silhouette on this side.
        edge = scr(Z * RADIUS)[k] + sign * (scr(across)[k] * HALF_GAP[run] + RADIUS * hp.PX)
        inner = centre + across * (edge * per_px)
        outer = inner + across * (sign * per_px * len(lines[side]))
        me = bpy.data.meshes.new(f"{name}_{side}")
        bm = bmesh.new()
        uv = bm.loops.layers.uv.new("UVMap")
        half = axis * (length / 2)
        corners = [inner - half, inner + half, outer + half, outer - half]
        face = bm.faces.new([bm.verts.new((p.x, p.y, 0.0005)) for p in corners])
        for loop, t in zip(face.loops, (0.0, 0.0, 1.0, 1.0)):
            loop[uv].uv = (t, 0.0)
        bm.to_mesh(me)
        bm.free()
        me.materials.append(_ramp_material(f"{name}_{side}", scene, lines[side], curve))
        ob = bpy.data.objects.new(f"{name}_{side}", me)
        scene.collection.objects.link(ob)
        made.append(ob)
    _ungraded()
    return made

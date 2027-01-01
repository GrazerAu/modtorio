"""Build the camera / sun / ground rig that realises the projection contract.

Every object this creates is named FORGE_*. Nothing else in the scene is
touched, so calling `rig.apply(spec)` in the middle of a live sculpting session
is safe -- it re-points the camera, it does not eat your work.

The sun's DIRECTION -- elevation and azimuth -- lives in `forge.sun`, which
carries how it was calibrated against vanilla and how to re-derive it. It is
there rather than here because it is geometry: `forge.rotated` sizes a shadow
frame from the same two numbers in system Python, where there is no bpy.

How the light looks -- strength, colour, the fill, the ambient gradient -- and
the camera and colour management constants are the scene standard's
(`forge.scene`, `skills/forge/references/render-contract.md`). This file builds the
scene from them. The item class lights through its own physical studio
(`item_studio`, `forge.scene.ITEM_STUDIO`) rather than the building sun and fill.
"""

from __future__ import annotations

from contextlib import contextmanager
from math import cos, isclose, radians, sin
import os

import bpy
import mathutils

from .. import cameras
from .. import scene as standard
from .. import sun as sunmod
from . import gpu_queue
from ..contract import EntitySpec, geometry, source_render_settings_problems

PREFIX = "FORGE_"

CAM = PREFIX + "Camera"
SUN = sunmod.LAMP   # "FORGE_Sun"; a render record names it, so forge.sun owns it
FILL = PREFIX + "Fill"
GROUND = PREFIX + "Ground"
COLLECTION = PREFIX + "Rig"

# Sun placement is NOT here. `forge.sun` is the single owner of elevation and
# azimuth and carries the derivation; `sun()` below reads it at call time, and
# `forge.rotated` reads the same values to size a shadow frame with no bpy in
# the process. Re-exporting them as module globals here is exactly what would
# let the rendered shadow and the derived envelope drift apart, so there is no
# `rig.SUN_AZIMUTH`. Override through `forge.sun.override()`.

# How the light looks -- strength, colour, the fill and the ambient gradient -- is the scene
# standard's default tier, and its values and their reasons are in `forge.scene`, where a project
# default can replace them and a scene check can read them without bpy. `apply` takes the
# effective defaults (`forge.scene.defaults`); without them it applies the engine's.


def _collection() -> bpy.types.Collection:
    """The rig's collection, linked into the context scene, so a second scene of the file (a
    flipped twin) renders through the same rig."""
    col = bpy.data.collections.get(COLLECTION)
    if col is None:
        col = bpy.data.collections.new(COLLECTION)
    scene = bpy.context.scene
    if col not in scene.collection.children_recursive:
        scene.collection.children.link(col)
    return col


def _obj(name: str, data) -> bpy.types.Object:
    """Fetch or create an object by name, keeping it in the rig collection."""
    ob = bpy.data.objects.get(name)
    if ob is None:
        ob = bpy.data.objects.new(name, data)
    col = _collection()
    if ob.name not in col.objects:
        for other in list(ob.users_collection):
            other.objects.unlink(ob)
        col.objects.link(ob)
    return ob


def _yaw(v, yaw_deg: float) -> "mathutils.Vector":
    """Spin a vector about world Z. Exactly the identity at yaw 0."""
    if not yaw_deg:
        return mathutils.Vector(v)
    return mathutils.Matrix.Rotation(radians(yaw_deg), 3, "Z") @ mathutils.Vector(v)


def camera(spec: EntitySpec, yaw_deg: float = 0.0,
           pass_name: str = "base") -> bpy.types.Object:
    """Orthographic camera pinned to the tile grid.

    ortho_scale is the frame width in tiles and sensor_fit is HORIZONTAL, so
    one rendered pixel is exactly 1/ppt of a tile across. Nothing downstream
    ever has to search a rendered image for the building.

    `yaw_deg` spins the whole rig about world Z through the footprint centre --
    the world origin -- and is used *only* by the turntable diagnostic
    (`scripts/turntable.py`). It defaults to 0, which is the shipping path and
    is bit-for-bit today's behaviour. It cannot disturb the contract: tilt stays
    `spec.projection.tilt_deg` in the euler's X slot, `ortho_scale` and the
    resolution are untouched, so density stays at `ppt` px per tile whatever the
    yaw. Rotating the rig rather than the model is deliberate -- every material
    in this repo reads Object coordinates, so turning the objects would
    re-texture the building and you would be reviewing something else.
    """
    cameras.require_renderable(spec)
    g = geometry(spec, pass_name)
    t = radians(spec.projection.tilt_deg)

    data = bpy.data.cameras.get(CAM) or bpy.data.cameras.new(CAM)
    data.name = CAM
    data.type = "ORTHO"
    data.sensor_fit = "HORIZONTAL"
    data.ortho_scale = g.ortho_scale
    data.clip_start = standard.CLIP_START
    data.clip_end = standard.CLIP_END
    data.shift_x = 0.0
    data.shift_y = 0.0

    ob = _obj(CAM, data)
    ob.data = data
    ob.rotation_mode = "XYZ"
    # Blender's XYZ euler composes as Rz @ Ry @ Rx, so the yaw is applied
    # *outside* the tilt: the camera is tilted 45 deg and then swung about world
    # Z, never tilted about some other axis.
    ob.rotation_euler = (t, 0.0, radians(yaw_deg))

    # View direction and camera-plane up for rotation_euler = (t, 0, 0).
    view = mathutils.Vector((0.0, sin(t), -cos(t)))
    up = mathutils.Vector((0.0, cos(t), sin(t)))

    # Sit back along the view axis, then slide up the camera plane so the image
    # centre lands v_centre tiles above the entity origin, and across it so the
    # centre lands u_centre tiles to its right. `u_centre` is zero for any mesh
    # pass with symmetric side margins -- which is every build that has shipped,
    # so this is the identity there -- and non-zero for the shadow pass, whose
    # frame sits off to the sun's side. Without the slide the camera would keep
    # pointing at the building and the wide shadow frame would simply hold more
    # empty ground on the wrong side.
    right = mathutils.Vector((1.0, 0.0, 0.0))
    dist = standard.CAMERA_DISTANCE
    ob.location = _yaw(
        (-view * dist) + (up * g.v_centre) + (right * g.u_centre), yaw_deg
    )

    bpy.context.scene.camera = ob
    return ob


def sun(
    elevation_deg: float | None = None,
    azimuth_deg: float | None = None,
    yaw_deg: float = 0.0,
    values: dict | None = None,
    light: sunmod.Sun | None = None,
) -> bpy.types.Object:
    """Key light. Direction is set from a vector, never from hand-typed eulers.

    Defaults resolve at call time from `forge.sun`, not at def time, so
    `forge.sun.override()` (which is what `--sun-az` / `--sun-el` call) takes
    effect here AND in the shadow frame `forge.rotated` derives. One owner, read
    twice, so the rendered shadow and the frame sized to hold it cannot disagree.

    The travel vector itself is `forge.sun.travel` rather than trigonometry
    written out again here -- it was duplicated in both places, which is two
    chances to get a sign wrong and no way to notice.

    `yaw_deg` carries the key round with the camera for the turntable
    diagnostic, so every direction is lit the same way relative to the viewer.
    Elevation -- the thing calibration actually pins alongside azimuth -- is
    untouched. Leave it at 0 for anything that ships.

    `values` are the effective scene defaults (`forge.scene.defaults`), the
    engine's when None; they set the key's strength and colour. `light` is the
    spec's camera sun (`forge.sun.of`); None lights with `vanilla-45`'s.
    """
    d = values or standard.engine_defaults()
    elevation_deg = (sunmod.body_elevation(light) if elevation_deg is None
                     else elevation_deg)
    azimuth_deg = (sunmod.SUN_AZIMUTH if azimuth_deg is None
                   else azimuth_deg) + yaw_deg

    data = bpy.data.lights.get(SUN) or bpy.data.lights.new(SUN, type="SUN")
    data.name = SUN
    data.type = "SUN"
    data.energy = d["sun_strength"]
    data.angle = radians(sunmod.body_angle(light))
    data.color = d["sun_color"]

    direction = mathutils.Vector(sunmod.travel(elevation_deg, azimuth_deg))

    ob = _obj(SUN, data)
    ob.data = data
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = direction.to_track_quat("-Z", "Y")
    ob.location = (0.0, 0.0, 20.0)
    return ob


def fill(spec: EntitySpec, yaw_deg: float = 0.0,
         values: dict | None = None) -> bpy.types.Object:
    """Cool bounce from the shadow side so unlit faces keep their material read.

    Without this the anti-key faces crush to black at game zoom and the
    silhouette loses its material identity, which the mod's art direction
    treats as a defect ("material legibility at zoom"). `values` as for `sun`.
    """
    d = values or standard.engine_defaults()
    data = bpy.data.lights.get(FILL) or bpy.data.lights.new(FILL, type="AREA")
    data.name = FILL
    data.type = "AREA"
    # At a 45 degree tilt the front face turns away from a key light placed to
    # read well on the roof, so without a real fill the whole front crushes to
    # black at game zoom and the building loses its material identity -- which
    # the mod's art direction treats as a defect, not a mood.
    data.energy = d["fill_strength"]
    data.size = max(spec.tiles) * standard.FILL_SIZE
    data.color = d["fill_color"]

    # The fill must not cast. Factorio draws exactly one shadow per entity, so a
    # second light throws a second offset silhouette into the shadow pass and
    # the sprite ships with two overlapping shadows.
    for attr in ("use_shadow", "cast_shadow"):
        if hasattr(data, attr):
            setattr(data, attr, False)
    if hasattr(data, "cycles"):
        for attr in ("cast_shadow", "use_shadow"):
            if hasattr(data.cycles, attr):
                setattr(data.cycles, attr, False)

    ob = _obj(FILL, data)
    ob.data = data
    ob.location = _yaw(standard.fill_location(spec), yaw_deg)
    direction = mathutils.Vector((0.0, 0.0, 0.0)) - mathutils.Vector(ob.location)
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = direction.to_track_quat("-Z", "Y")
    return ob


def item_camera(points, yaw_deg: float, tilt_deg: float,
                margin: float) -> tuple[bpy.types.Object, dict]:
    """The item path of `camera` (`forge.item`): orthographic at `tilt_deg` from vertical, swung
    `yaw_deg` about world Z like `camera`'s yaw, and fitted to the subject's projected box rather
    than pinned to a footprint, with `margin` of the frame empty on each side.

    `points` are the subject's evaluated world vertices. The frame is square, as the item still
    is, and centred on the box's projection; the camera sits `CAMERA_DISTANCE` behind the box
    centre along the view axis. Returns the camera and its framing record."""
    data = bpy.data.cameras.get(CAM) or bpy.data.cameras.new(CAM)
    data.name = CAM
    data.type = "ORTHO"
    data.sensor_fit = "HORIZONTAL"
    data.clip_start = standard.CLIP_START
    data.clip_end = standard.CLIP_END
    data.shift_x = 0.0
    data.shift_y = 0.0
    ob = _obj(CAM, data)
    ob.data = data
    ob.rotation_mode = "XYZ"
    ob.rotation_euler = (radians(tilt_deg), 0.0, radians(yaw_deg))
    basis = ob.rotation_euler.to_matrix()
    right = basis @ mathutils.Vector((1.0, 0.0, 0.0))
    up = basis @ mathutils.Vector((0.0, 1.0, 0.0))
    back = basis @ mathutils.Vector((0.0, 0.0, 1.0))
    points = [mathutils.Vector(p) for p in points]
    us = [p.dot(right) for p in points]
    vs = [p.dot(up) for p in points]
    lo = mathutils.Vector([min(p[i] for p in points) for i in range(3)])
    hi = mathutils.Vector([max(p[i] for p in points) for i in range(3)])
    centre = (lo + hi) / 2.0
    u0, u1, v0, v1 = min(us), max(us), min(vs), max(vs)
    span = max(u1 - u0, v1 - v0)
    ortho = span * (1.0 + 2.0 * margin)
    data.ortho_scale = ortho
    ob.location = (right * (u0 + u1) / 2.0 + up * (v0 + v1) / 2.0
                   + back * (centre.dot(back) + standard.CAMERA_DISTANCE))
    bpy.context.scene.camera = ob
    return ob, {"ortho_scale": ortho, "projected_span": [u1 - u0, v1 - v0],
                "box_min": list(lo), "box_max": list(hi),
                "toward_camera": list(back.normalized())}


def item_fill(centre, side: float, yaw_deg: float = 0.0,
              values: dict | None = None) -> bpy.types.Object:
    """The item path of `fill`: the subject's box in place of the footprint. Size and offset
    scale with the box's longer horizontal side `side` as they scale with a footprint's longer
    side, and the power with `side` squared, so the subject's centre gets the light a 1x1
    building's footprint gets at any model size (`docs/evidence/item-render-trial/README.md`).
    It casts no shadow, as `fill` does not."""
    d = values or standard.engine_defaults()
    data = bpy.data.lights.get(FILL) or bpy.data.lights.new(FILL, type="AREA")
    data.name = FILL
    data.type = "AREA"
    data.energy = d["fill_strength"] * side * side
    data.size = side * standard.FILL_SIZE
    data.color = d["fill_color"]
    for owner in (data, getattr(data, "cycles", None)):
        for attr in ("use_shadow", "cast_shadow"):
            if owner is not None and hasattr(owner, attr):
                setattr(owner, attr, False)
    ob = _obj(FILL, data)
    ob.data = data
    offset = _yaw(mathutils.Vector(standard.FILL_OFFSET) * side, yaw_deg)
    ob.location = mathutils.Vector(centre) + offset
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = (-offset).to_track_quat("-Z", "Y")
    return ob


SOFTBOX = PREFIX + "Softbox"
RIM = PREFIX + "Rim"
STUDIO_LIGHTS = (SUN, SOFTBOX, RIM, FILL)
"""The item studio's lamps (`item_studio`), key first."""


def _cast(data, casts: bool) -> None:
    for owner in (data, getattr(data, "cycles", None)):
        for attr in ("use_shadow", "cast_shadow"):
            if owner is not None and hasattr(owner, attr):
                setattr(owner, attr, casts)


def _studio_world(values: dict) -> None:
    """The item studio's world: the rig's view-ray gradient, at `world_diffuse` for every ray
    but a glossy one and `world_glossy` for a glossy ray (`Light Path -> Is Glossy Ray`), so a
    conductor reflects a bright light-tent dome while a dielectric keeps its contrast."""
    scene = bpy.context.scene
    w = scene.world or bpy.data.worlds.new("FORGE_World")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_WORLD":
            nt.nodes.remove(n)
    output = next((n for n in nt.nodes if n.type == "OUTPUT_WORLD"), None) \
        or nt.nodes.new("ShaderNodeOutputWorld")
    coords = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(coords.outputs["Generated"], sep.inputs["Vector"])
    height = nt.nodes.new("ShaderNodeMapRange")
    height.inputs["From Min"].default_value = standard.AMBIENT_RANGE[0]
    height.inputs["From Max"].default_value = standard.AMBIENT_RANGE[1]
    nt.links.new(sep.outputs["Z"], height.inputs["Value"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (*values["world_ground"], 1.0)
    els[1].position, els[1].color = 1.0, (*values["world_sky"], 1.0)
    els.new(standard.AMBIENT_HORIZON_AT).color = (*values["world_horizon"], 1.0)
    nt.links.new(height.outputs["Result"], ramp.inputs["Fac"])
    path = nt.nodes.new("ShaderNodeLightPath")
    diffuse = nt.nodes.new("ShaderNodeBackground")
    diffuse.name = "Background"   # the strength `render._world_strengths` zeroes
    diffuse.inputs["Strength"].default_value = values["world_diffuse"]
    glossy = nt.nodes.new("ShaderNodeBackground")
    glossy.name = "Glossy Background"
    glossy.inputs["Strength"].default_value = values["world_glossy"]
    for bg in (diffuse, glossy):
        nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(path.outputs["Is Glossy Ray"], mix.inputs["Fac"])
    nt.links.new(diffuse.outputs["Background"], mix.inputs[1])
    nt.links.new(glossy.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], output.inputs["Surface"])


def _disk(name: str, centre, side: float, yaw_deg: float, offset, size: float, energy: float,
          color, casts: bool) -> bpy.types.Object:
    data = bpy.data.lights.get(name) or bpy.data.lights.new(name, type="AREA")
    data.name = name
    data.type = "AREA"
    data.shape = "DISK"
    data.size = size * side
    data.energy = energy * side * side
    data.color = tuple(color)
    _cast(data, casts)
    ob = _obj(name, data)
    ob.data = data
    reach = _yaw(mathutils.Vector(offset) * side, yaw_deg)
    ob.location = mathutils.Vector(centre) + reach
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = (-reach).to_track_quat("-Z", "Y")
    return ob


def item_studio(centre, side: float, yaw_deg: float = 0.0, values: dict | None = None,
                light: sunmod.Sun | None = None) -> dict:
    """The item class's physical studio (`forge.scene.ITEM_STUDIO`, D9: B) about a subject
    centred on `centre` whose longest side is `side` metres, swung `yaw_deg` with the camera:
    the `Is Glossy Ray` world, a soft key sun on the Factorio sun vector of `light` (the item
    profile's), an overhead front-left softbox and a warm back-left rim that cast, and a wide
    cool-neutral front-right fill that does not. Disk sizes scale with `side` and powers with
    `side` squared, so a subject's centre gets the same light at any model size. `values` are
    `forge.scene.item_look(...)["studio"]`, the engine's when None. Returns the lamps' record."""
    v = values or standard.item_look()["studio"]
    _studio_world(v)
    data = bpy.data.lights.get(SUN) or bpy.data.lights.new(SUN, type="SUN")
    data.name = SUN
    data.type = "SUN"
    data.energy = v["key_energy"]
    data.angle = radians(v["key_angle_deg"])
    data.color = tuple(v["key_color"])
    key = _obj(SUN, data)
    key.data = data
    key.rotation_mode = "QUATERNION"
    key.rotation_quaternion = mathutils.Vector(sunmod.travel(
        sunmod.body_elevation(light), sunmod.SUN_AZIMUTH + yaw_deg)).to_track_quat("-Z", "Y")
    key.location = mathutils.Vector(centre) + mathutils.Vector((0.0, 0.0, 5.0 * side))
    disks = {name: _disk(name, centre, side, yaw_deg, v[f"{part}_offset"], v[f"{part}_size"],
                         v[f"{part}_energy"], v[f"{part}_color"], casts)
             for name, part, casts in ((SOFTBOX, "softbox", True), (RIM, "rim", True),
                                       (FILL, "fill", False))}
    record = {SUN: {"type": "SUN", "energy": data.energy, "angle_deg": v["key_angle_deg"],
                    "color": list(data.color)}}
    for name, ob in disks.items():
        record[name] = {"type": "AREA", "shape": "DISK", "energy": ob.data.energy,
                        "size": ob.data.size, "color": list(ob.data.color),
                        "location": list(ob.location)}
    return {"side_m": side, "lights": record}


def set_view(scene, view_transform: str, look: str, exposure: float, gamma: float = 1.0) -> None:
    """Set `scene`'s colour management. A look Blender does not offer under the view raises."""
    vs = scene.view_settings
    vs.view_transform = view_transform
    vs.look = look
    vs.exposure = exposure
    vs.gamma = gamma


@contextmanager
def viewed(scene, view_transform: str, look: str, exposure: float, gamma: float = 1.0):
    """`set_view` while the block runs; the scene's view as it was afterwards."""
    vs = scene.view_settings
    kept = (vs.view_transform, vs.look, vs.exposure, vs.gamma)
    try:
        set_view(scene, view_transform, look, exposure, gamma)
        yield
    finally:
        vs.view_transform = kept[0]
        vs.look = kept[1]
        vs.exposure, vs.gamma = kept[2], kept[3]


def linear_view(scene):
    """`viewed` at `forge.scene.LINEAR_VIEW`: Standard, no look, 0 EV."""
    return viewed(scene, *standard.LINEAR_VIEW)


def khronos_view(scene, exposure: float = standard.KHRONOS_EXPOSURE):
    """`viewed` at Khronos PBR Neutral, no look, `exposure` EV."""
    return viewed(scene, standard.KHRONOS_VIEW_TRANSFORM, standard.KHRONOS_LOOK, exposure)


def ground(spec: EntitySpec) -> bpy.types.Object:
    """Shadow-catcher plane at z=0. Invisible to camera, catches the shadow pass."""
    # A tall narrow asset can cast far beyond a footprint-scaled plane. Size
    # the catcher from the same sun reach and soft-edge bound as the shadow
    # frame, with two world tiles of dead band on every side. Otherwise the
    # plane itself cuts the shadow into a straight line even when the camera
    # frame is large enough (the 6.4-tile chimney exposed this at 14 tiles).
    size = standard.ground_size(spec)
    mesh = bpy.data.meshes.get(GROUND)
    if mesh is None:
        mesh = bpy.data.meshes.new(GROUND)
    mesh.clear_geometry()
    h = size / 2.0
    mesh.from_pydata(
        [(-h, -h, 0.0), (h, -h, 0.0), (h, h, 0.0), (-h, h, 0.0)], [], [(0, 1, 2, 3)]
    )
    mesh.update()

    ob = _obj(GROUND, mesh)
    ob.data = mesh
    ob.location = (0.0, 0.0, 0.0)
    ob.is_shadow_catcher = True
    ob.visible_diffuse = False
    ob.visible_glossy = False
    return ob


def world(values: dict | None = None) -> None:
    """A sky-to-ground gradient for metal to reflect.

    `film_transparent` is on, so none of this appears in the image directly --
    it exists only in reflections and ambient. The key and fill still do the
    shaping; this gives conductors something to shape *with*. `values` as for
    `sun`.
    """
    d = values or standard.engine_defaults()
    scene = bpy.context.scene
    w = scene.world or bpy.data.worlds.new("FORGE_World")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_WORLD":
            nt.nodes.remove(n)

    # Generated coordinates on a world shader are the view ray, so Z is "how
    # far up am I looking".
    coords = nt.nodes.new("ShaderNodeTexCoord")
    coords.location = (-800, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-620, 0)
    nt.links.new(coords.outputs["Generated"], sep.inputs["Vector"])

    height = nt.nodes.new("ShaderNodeMapRange")
    height.location = (-440, 0)
    height.inputs["From Min"].default_value = standard.AMBIENT_RANGE[0]
    height.inputs["From Max"].default_value = standard.AMBIENT_RANGE[1]
    nt.links.new(sep.outputs["Z"], height.inputs["Value"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.location = (-260, 0)
    els = ramp.color_ramp.elements
    els[0].position = 0.0
    els[0].color = tuple(d["ambient_ground"]) + (1.0,)
    els[1].position = 1.0
    els[1].color = tuple(d["ambient_sky"]) + (1.0,)
    mid = ramp.color_ramp.elements.new(standard.AMBIENT_HORIZON_AT)
    mid.color = tuple(d["ambient_horizon"]) + (1.0,)
    nt.links.new(height.outputs["Result"], ramp.inputs["Fac"])

    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (-60, 0)
    bg.inputs["Strength"].default_value = d["ambient_strength"]
    nt.links.new(ramp.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"],
                 nt.nodes["World Output"].inputs["Surface"])


def _preserved_lighting(spec: EntitySpec) -> None:
    """Validate the saved rig without changing its light or world controls."""
    scene = bpy.context.scene
    for name, kind in ((SUN, "SUN"), (FILL, "AREA")):
        ob = scene.objects.get(name)
        if ob is None or ob.type != "LIGHT" or ob.data.type != kind:
            raise ValueError(f"preserved source lighting requires scene light {name!r} of type {kind}")
        if ob.hide_render:
            raise ValueError(f"preserved source lighting requires visible light {name!r}")
    validate_preserved_sun(spec)
    for light in fills():
        for owner in (light.data, getattr(light.data, "cycles", None)):
            for attr in ("use_shadow", "cast_shadow"):
                if owner is not None and hasattr(owner, attr) and getattr(owner, attr):
                    raise ValueError(f"preserved source fill {light.name!r} must not cast a second shadow")
    w = scene.world
    if w is None or not w.use_nodes or w.node_tree is None:
        raise ValueError("preserved source lighting requires a node-based world")
    outputs = [n for n in w.node_tree.nodes
               if n.type == "OUTPUT_WORLD" and n.is_active_output]
    if not outputs:
        raise ValueError("preserved source world requires an active World Output")

    def has_background(node, seen):
        if node in seen:
            return False
        seen.add(node)
        return node.type == "BACKGROUND" or any(
            has_background(link.from_node, seen)
            for socket in node.inputs for link in socket.links
        )

    surface = outputs[0].inputs.get("Surface")
    if surface is None or not any(has_background(link.from_node, set()) for link in surface.links):
        raise ValueError("preserved source world requires a Background connected to World Output Surface")
    preserved_world_strengths()


def validate_preserved_sun(spec: EntitySpec, pass_name: str = "base", *, yaw_deg=0.0) -> None:
    """Check evaluated light data and world pose, including parents and constraints."""
    if spec.source_lighting != "preserve" and not getattr(spec, "chamber_lighting", False):
        return
    key = bpy.context.scene.objects.get(SUN)
    if key is None or key.type != "LIGHT" or key.data.type != "SUN":
        raise ValueError("preserved source lighting requires scene light 'FORGE_Sun' of type SUN")
    key = key.evaluated_get(bpy.context.evaluated_depsgraph_get())
    direction = (key.matrix_world.to_3x3() @ mathutils.Vector((0.0, 0.0, -1.0))).normalized()
    light = sunmod.of(spec)
    elevation = (sunmod.resolve_shadow_elevation(spec.shadow_sun_elevation_deg, sun=light)
                 if pass_name == "shadow" else sunmod.body_elevation(light))
    expected = _yaw(mathutils.Vector(sunmod.travel(elevation_deg=elevation)), yaw_deg)
    if (direction - expected).length > 1e-5:
        raise ValueError("preserved source sun direction differs from the calibrated Forge sun")
    angle = sunmod.shadow_angle(light) if pass_name == "shadow" else sunmod.body_angle(light)
    if not isclose(key.data.angle, radians(angle), abs_tol=1e-6):
        raise ValueError("preserved source sun angle differs from the calibrated Forge sun disc")


def _world_strength_has_control(socket) -> bool:
    """Match this socket's RNA path only in its assigned actions and drivers."""
    data = socket.id_data.animation_data
    if data is None:
        return False
    path = socket.path_from_id("default_value")

    def action_writes(action, slot):
        if action is None:
            return False
        if hasattr(action, "fcurves"):
            curves = action.fcurves
        elif slot is not None:
            curves = (fc for layer in action.layers for strip in layer.strips
                      for bag in getattr(strip, "channelbags", ())
                      if bag.slot_handle == slot.handle for fc in bag.fcurves)
        else:
            return False
        return any(fc.data_path == path for fc in curves)

    def strips_write(strips):
        return any(action_writes(getattr(strip, "action", None), getattr(strip, "action_slot", None))
                   or strips_write(getattr(strip, "strips", ())) for strip in strips)

    return (action_writes(data.action, getattr(data, "action_slot", None))
            or any(fc.data_path == path for fc in getattr(data, "drivers", ()))
            or any(strips_write(track.strips) for track in getattr(data, "nla_tracks", ())))


def preserved_world_strengths():
    """Reject strength controls that frame evaluation could restore during a pass."""
    world = bpy.context.scene.world
    if world is None or not world.use_nodes or world.node_tree is None:
        raise ValueError("preserved source lighting requires a node-based world")
    sockets = [node.inputs[1] for node in world.node_tree.nodes if node.type == "BACKGROUND"]
    for socket in sockets:
        if socket.links:
            raise ValueError("preserved source world Background Strength must be unlinked")
        if _world_strength_has_control(socket):
            raise ValueError("preserved source world Background Strength must be static; assigned action, NLA or driver controls are unsupported")
    return [(socket, socket.default_value) for socket in sockets]


def _device_override() -> str | None:
    value = os.environ.get("FORGE_CYCLES_DEVICE")
    if value is not None and value not in ("CPU", "GPU", "EITHER"):
        raise ValueError("FORGE_CYCLES_DEVICE must be CPU, GPU or EITHER")
    return value


def _thread_override() -> int | None:
    value = os.environ.get("FORGE_RENDER_THREADS")
    if value is None:
        return None
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 1024:
        raise ValueError("FORGE_RENDER_THREADS must be an integer from 1 to 1024")
    return int(value)


def render_settings(spec: EntitySpec | None, samples: int = 128,
                    res: tuple[int, int] | None = None) -> None:
    """Cycles on the GPU, transparent film, fixed seed.

    Fixed seed matters: re-rendering one frame of a 32-frame sheet must not
    produce a frame that denoises differently from its neighbours.

    `res` overrides the resolution the entity contract derives. It exists for
    the belt path, whose frame comes from `forge.belt` rather than from a
    footprint plus margins -- everything else here (engine, film, colour
    management, GPU) is identical for a belt and must not be forked. Leave it
    None on the building path; the contract is then the only source of the
    resolution, which is the rule that outranks everything. The item path has no
    `EntitySpec`: it passes None and its still's `res` (`forge.item`).
    """
    if spec is None and not res:
        raise ValueError("render_settings needs an EntitySpec or a resolution")
    g = geometry(spec) if spec is not None else None
    scene = bpy.context.scene
    r = scene.render
    _device_override()
    threads = _thread_override()

    try:
        import addon_utils

        addon_utils.enable("cycles", default_set=False, persistent=True)
    except Exception:
        pass

    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y = res if res else (g.res_x, g.res_y)
    r.resolution_percentage = 100
    r.pixel_aspect_x = 1.0
    r.pixel_aspect_y = 1.0        # never stretch: vanilla does not, see contract.py
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    r.image_settings.compression = 15
    if threads is not None:
        r.threads_mode = "FIXED"
        r.threads = threads

    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.seed = 0
    scene.cycles.use_animated_seed = False
    scene.cycles.max_bounces = 8
    scene.cycles.transparent_max_bounces = 8
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = False
    scene.cycles.film_transparent_glass = True

    _gpu()
    view(scene)


def view(scene) -> None:
    """The view every pass renders through."""
    # The scene standard's colour management (`forge.scene`).
    scene.view_settings.view_transform = standard.VIEW_TRANSFORM
    scene.view_settings.exposure = standard.EXPOSURE
    scene.view_settings.gamma = standard.GAMMA
    for look in (*standard.LOOKS, "None"):
        try:
            scene.view_settings.look = look
            break
        except TypeError:
            continue


def select_gpu() -> tuple[str, list[str]] | None:
    """Select the first Cycles GPU backend present, OptiX, then CUDA, HIP and oneAPI, in the
    preferences only, and return it with its device names, or None when there is none.

    It changes no scene data, so a GUI Blender's boot script calls it too: under
    `--factory-startup` no device is selected, and a scene set to the GPU renders on the CPU.
    """
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
    except KeyError:
        return None
    available = [t[0] for t in prefs.get_device_types(bpy.context)]
    for backend in ("OPTIX", "CUDA", "HIP", "ONEAPI"):
        if backend not in available:
            continue
        prefs.compute_device_type = backend
        prefs.refresh_devices()
        gpus = [d for d in prefs.devices if d.type == backend]
        if not gpus:
            continue
        for d in prefs.devices:
            d.use = d.type == backend
        return backend, [d.name for d in gpus]
    return None


def gui_device() -> None:
    """Give a GUI Blender's Cycles a GPU device unless `FORGE_CYCLES_DEVICE` is CPU. The GUI
    never joins the GPU queue (`forge.bl.gpu_queue`): it cannot wait without blocking its window."""
    if _device_override() == "CPU":
        print("[forge] GUI Cycles device: CPU (FORGE_CYCLES_DEVICE)")
        return
    chosen = select_gpu()
    if chosen:
        print(f"[forge] GUI Cycles device: {chosen[0]}: {', '.join(chosen[1])}")
    else:
        print("[forge] GUI Cycles device: WARNING no GPU backend, Cycles renders on the CPU")


def _gpu() -> None:
    """Prefer OptiX, fall back to CUDA, then CPU. Never silently render on CPU.

    Selecting a GPU backend also joins the per-user GPU queue
    (`forge.bl.gpu_queue`), so concurrent headless renders take the GPU one
    job at a time. `FORGE_CYCLES_DEVICE=EITHER` lets the queue move this process
    to the CPU when the GPU is taken, and the queue logs that it did. A process that renders
    only on the CPU, by `FORGE_CYCLES_DEVICE=CPU` or for want of a GPU backend, joins the
    queue's single CPU slot instead.
    """
    device = _device_override()
    if device == "CPU":
        bpy.context.scene.cycles.device = "CPU"
        print("[forge] Cycles on CPU (FORGE_CYCLES_DEVICE)")
        gpu_queue.install(cpu=True)
        return
    try:
        bpy.context.preferences.addons["cycles"]
    except KeyError:
        if device == "GPU":
            raise ValueError("FORGE_CYCLES_DEVICE=GPU requires an available Cycles GPU backend")
        return
    chosen = select_gpu()
    if chosen:
        backend, names = chosen
        bpy.context.scene.cycles.device = "GPU"
        print(f"[forge] Cycles on {backend}: {', '.join(names)}")
        gpu_queue.install(either=device == "EITHER")
        return
    if device == "GPU":
        raise ValueError("FORGE_CYCLES_DEVICE=GPU requires an available Cycles GPU backend")
    bpy.context.scene.cycles.device = "CPU"
    print("[forge] WARNING no GPU backend available, rendering on CPU")
    gpu_queue.install(cpu=True)


def apply(spec: EntitySpec, samples: int = 128, yaw_deg: float = 0.0,
          defaults: dict | None = None) -> None:
    """Build or refresh the whole rig for a spec. Idempotent.

    Only ever creates or updates FORGE_* objects, which is what makes it safe to
    call in the middle of a live sculpting session -- it re-points the camera, it
    does not eat your work. That still holds with a yaw.

    `yaw_deg` swings camera, key and fill together about world Z through the
    footprint centre, for `scripts/turntable.py`. The shipping path never passes
    it and the default is today's behaviour exactly.

    `defaults` are the effective scene defaults, `forge.scene.defaults(project)`
    for a project that sets its own; None applies the engine's.
    """
    problems = source_render_settings_problems(spec)
    if problems:
        raise ValueError("invalid source render settings: " + "; ".join(problems))
    values = {} if defaults is None else {"values": defaults}
    saved_lights = None
    chamber = getattr(spec, "chamber_lighting", False)
    if spec.source_lighting == "preserve" and not chamber:
        _preserved_lighting(spec)
        saved_lights = _light_names()
    else:
        world(**values)
    camera(spec, yaw_deg=yaw_deg)
    if chamber or spec.source_lighting == "forge":
        key = sun(yaw_deg=yaw_deg, light=sunmod.of(spec), **values)
        fill(spec, yaw_deg=yaw_deg, **values)
        if chamber:
            from .look import chamber_lights
            key.hide_render = False
            chamber_lights(spec, yaw_deg)
    ground(spec)
    if saved_lights is not None and (added := _light_names() - saved_lights):
        # The camera and ground live in the file's one rig collection (`_collection`), so placing
        # them in a scene that does not link it brings the lights another scene keeps there.
        raise ValueError(f"preserved source lighting: {COLLECTION} would add lights "
                         f"{sorted(added)} to scene {bpy.context.scene.name!r}; link {COLLECTION} "
                         "in every scene and keep a light of one scene only outside it")
    render_settings(spec, samples=samples)


def observed_sun() -> dict | None:
    """The sun stamp: azimuth, elevation and disc of the evaluated `FORGE_Sun`.

    Read from the evaluated lamp, as `validate_preserved_sun` reads it, so a
    shadow pass records the shadow elevation it was repointed to. None when the
    scene has no sun lamp; a packer treats that as an unstamped pass.
    """
    key = bpy.context.scene.objects.get(SUN)
    if key is None or key.type != "LIGHT" or key.data.type != "SUN":
        return None
    key = key.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return sunmod.lamp_sun(key.matrix_world, key.data.angle)


def runtime_render_setup(spec: EntitySpec) -> dict:
    """Observed Blender settings after a successful render, never requests."""
    scene = bpy.context.scene
    r = scene.render
    build_hash = bpy.app.build_hash
    lights = {}
    for ob in [scene.objects.get(SUN), *fills()]:
        if ob is None:
            continue
        name = ob.name
        data = ob.data
        controls = {"type": data.type, "energy": data.energy,
                    "color": list(data.color), "hide_render": ob.hide_render,
                    "matrix_world": [list(row) for row in ob.matrix_world]}
        for attr in ("angle", "size", "size_y", "shape", "use_shadow", "cast_shadow"):
            if hasattr(data, attr):
                controls[attr] = getattr(data, attr)
        linking = getattr(ob, "light_linking", None)
        receivers = getattr(linking, "receiver_collection", None)
        if receivers is not None:
            controls["receivers"] = {member.name: entry.light_linking.link_state
                                     for member, entry in zip(receivers.objects,
                                                              receivers.collection_objects)}
        lights[name] = controls
    world_record = None
    w = scene.world
    if w is not None:
        world_record = {"name": w.name, "use_nodes": w.use_nodes, "nodes": [], "links": []}
        if w.use_nodes and w.node_tree is not None:
            for node in w.node_tree.nodes:
                controls = {"name": node.name, "type": node.type, "inputs": {}}
                for socket in node.inputs:
                    if hasattr(socket, "default_value"):
                        value = socket.default_value
                        if isinstance(value, (bool, int, float, str)):
                            controls["inputs"][socket.name] = value
                        elif socket.type in {"RGBA", "VECTOR"}:
                            controls["inputs"][socket.name] = list(value)
                if hasattr(node, "color_ramp"):
                    controls["color_ramp"] = {
                        "interpolation": node.color_ramp.interpolation,
                        "elements": [{"position": e.position, "color": list(e.color)}
                                     for e in node.color_ramp.elements],
                    }
                world_record["nodes"].append(controls)
            world_record["links"] = [
                {"from_node": link.from_node.name, "from_socket": link.from_socket.name,
                 "to_node": link.to_node.name, "to_socket": link.to_socket.name}
                for link in w.node_tree.links
            ]
    return {
        "blender": {"binary": bpy.app.binary_path, "version": bpy.app.version_string,
                    "build_hash": build_hash.decode("ascii") if isinstance(build_hash, bytes) else build_hash},
        "device": scene.cycles.device, "threads_mode": r.threads_mode, "threads": r.threads,
        "samples": scene.cycles.samples, "use_denoising": scene.cycles.use_denoising,
        "filter_width": getattr(scene.cycles, "filter_width", None),
        "resolution": [r.resolution_x, r.resolution_y], "frame": scene.frame_current,
        "source_lighting": "chamber" if spec.chamber_lighting else spec.source_lighting,
        "sun": observed_sun(),
        "lights": lights, "world": world_record,
        "view_settings": {attr: getattr(scene.view_settings, attr)
                          for attr in ("view_transform", "look", "exposure", "gamma")},
    }


def _light_names() -> set[str]:
    return {ob.name for ob in bpy.context.scene.objects if ob.type == "LIGHT"}


def presentation_lights():
    """Lamps from the authoring scene outside the shared building rig."""
    names = {SUN, FILL, FILL + "_Front"}
    return [ob for ob in bpy.context.scene.objects if ob.type == "LIGHT" and ob.name not in names]


def fills() -> list[bpy.types.Object]:
    """Every rig fill: `FORGE_Fill` and any further light named `FORGE_Fill...`.

    A preserved source may add fills. Each passes wherever the fill does: lit
    in the body, hidden from the shadow and from the emission-only passes.
    """
    return [ob for ob in bpy.context.scene.objects
            if ob.type == "LIGHT" and ob.name.startswith(FILL)]


def subject_objects() -> list[bpy.types.Object]:
    """Everything that is not rig -- i.e. the art."""
    return [
        ob
        for ob in bpy.context.scene.objects
        if not ob.name.startswith(PREFIX) and ob.type in {"MESH", "CURVE", "SURFACE"}
    ]

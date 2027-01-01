"""Drive the render passes and the frame loop.

Three passes, each mapping onto one Factorio sprite layer:

  base    the building. Ground hidden, so no shadow is baked in -- Factorio
          composites the shadow itself and needs it separable.
  shadow  building hidden from camera but still casting; the ground plane is a
          Cycles shadow catcher, so the alpha channel comes back as shadow
          density. Post-processed to black RGB + that alpha.
  glow    lights off, world black. Only emission survives, correctly occluded
          by the (now black) geometry, and with `glow_bounces` its light on
          that geometry. Becomes an additive draw_as_glow layer.

A project that sets `bands.building.grade` in its style.json renders the base pass through the
body grade (`forge.bl.look.body_ao`), unless the build pins its own compositor; every other pass
stays linear (`_building_graded`). Under the D9: B `khronos_ao` preset the base pass instead
renders through Khronos PBR Neutral at +0.22 EV and the shared linear compositor
(`forge.bl.grade.linear`), the mechanism through the same view, and the shadow, glow and tint
passes through `forge.scene.LINEAR_VIEW` (`pass_view`); the sun, fill and world do not change.

Frames come from stepping the scene: builds animate with drivers or keyframes
on their own objects, so a gear turning is just rotation over the frame range
and the renderer stays ignorant of what is moving.
"""

from __future__ import annotations

import copy
import os
import shutil
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from math import radians

import bpy
import mathutils

from ..contract import (EntitySpec, check_sheet, describe, geometry,
                        source_render_settings_problems, view_pictures, yaw_for)
from .. import sun as sunmod
from ..views import (View, effective_footprint, resolve as resolve_views,
                     source_plane_affine, source_yaw)
from ..lights import (
    CASTER_FOR,
    GLOW_ONLY,
    HOLDOUT_FOR,
    PASS_MEMBERSHIP,
    RECEIVED,
    SMOKE_ONLY,
    is_tint,
    pass_names,
    require_no_stray_lights,
    tint_memberships,
)
from ..scene import known_pass
from . import anim, gpu_queue, line_shaft, rig


def _node_trees():
    """Every shader tree that can contribute emission.

    Materials and the node groups they nest: a group's insides are not in the
    material's own `nodes` collection, so a walk of materials alone misses an
    emitter that lives one group deep.
    """
    for m in bpy.data.materials:
        if m.use_nodes and m.node_tree is not None:
            yield m.node_tree
    for g in bpy.data.node_groups:
        yield g


# The label of an Emission node that is a surface's colour, not light: the vanilla heat pipe's
# pixels on a building's tubes (`forge.bl.heat_pipe`). It stays on in the base and shadow passes,
# which mute every other Emission node, and goes off in the passes that keep emission alone.
SURFACE_EMISSION = "forge_surface"


# A material's record of the view its surface emission was made for (`view_key`).
SURFACE_VIEW = "forge_surface_view"


def _surface(n) -> bool:
    return getattr(n, "label", "") == SURFACE_EMISSION


# The label of a Value node that reads 1 in a tint pass and 0 in every other (`drawn_as`), so a
# member's material can hold out patches of its surface in the tint alone
# (model-glow.md § Masking a lit tint).
TINT_SWITCH = "forge_tint_switch"


def _tint_switch(n) -> bool:
    return n.type == "VALUE" and getattr(n, "label", "") == TINT_SWITCH


def view_key(scene) -> str:
    v = scene.view_settings
    return (f"{v.view_transform}|{v.look}|{v.exposure:.4f}|{v.gamma:.4f}|"
            f"{scene.display_settings.display_device}")


# A material whose users carry attributes written for one camera and placement, as the vanilla
# heat pipe's across and along are, and each user's mesh's record of them (`surface_tag`).
SURFACE_TAGGED = "forge_surface_tagged"
SURFACE_TAG = "forge_surface_tag"


def surface_tag(ob, scene) -> list:
    """The camera's rotation and the object's placement its surface attributes are written for."""
    camera = [list(row)[:3] for row in list(scene.camera.matrix_world)[:3]]
    return [round(float(c), 6) for row in [*camera, *ob.matrix_world] for c in row]


def _surface_trees() -> set:
    """The trees holding a surface colour, directly or in a group they nest, by id."""
    trees, found, grew = list(_node_trees()), set(), True
    while grew:
        grew = False
        for nt in trees:
            if id(nt) not in found and any(
                    (n.type == "EMISSION" and _surface(n))
                    or (n.type == "GROUP" and id(getattr(n, "node_tree", None)) in found)
                    for n in nt.nodes):
                found.add(id(nt))
                grew = True
    return found


def _require_surfaces(scene) -> None:
    """A surface drawn as emission is made for one view, and one drawn from attributes for one
    camera and placement; through another, or with no record, it renders wrong without an error."""
    if any(hasattr(m, "get") and (m.get("forge_heat_pipe") is not None
           or m.get("forge_heat_pipe_ramp") is not None) for m in bpy.data.materials):
        from .heat_pipe import repaint  # lazy: heat_pipe imports this module
        repaint(scene)
    surfaced, made, unmade = _surface_trees(), [], []
    for m in bpy.data.materials:
        view = m.get(SURFACE_VIEW) if hasattr(m, "get") else None
        tree = m.node_tree if getattr(m, "use_nodes", False) else None
        if view is not None:
            made.append((m.name, view))
        elif tree is not None and id(tree) in surfaced:
            unmade.append(m.name)
    if unmade:
        raise ValueError(f"{', '.join(sorted(unmade))} draw a surface colour ({SURFACE_EMISSION}) "
                         f"with no record of the view it was made for ({SURFACE_VIEW})")
    if made:
        key = view_key(scene)
        stale = sorted(name for name, view in made if view != key)
        if stale:
            raise ValueError(f"{', '.join(stale)} drawn for another view than {key}; "
                             "rebuild with forge.bl.heat_pipe.material")
    tagged = {id(m) for m in bpy.data.materials if hasattr(m, "get") and m.get(SURFACE_TAGGED)}
    if not tagged:
        return
    stale = []
    for ob in scene.objects:
        if ob.type != "MESH" or ob.hide_render or not any(
                s.material is not None and id(s.material) in tagged for s in ob.material_slots):
            continue
        have, want = ob.data.get(SURFACE_TAG), surface_tag(ob, scene)
        if have is None or len(have) != len(want) or max(abs(a - b) for a, b in zip(have, want)) > 1e-4:
            stale.append(ob.name)
    if stale:
        raise ValueError(f"{', '.join(sorted(stale))} carry no surface attributes for this camera and "
                         "placement; tag them again (forge.bl.heat_pipe.tag)")


def _require_ungraded(scene) -> None:
    """A surface that writes the grade's ungraded AOV keeps its colour only if the grade takes it."""
    if not getattr(getattr(scene, "render", None), "use_compositing", False):
        return
    shown = {id(s.material): s.material for ob in scene.objects
             if getattr(ob, "type", None) == "MESH" and not ob.hide_render
             for s in ob.material_slots if s.material is not None}
    if shown:
        from . import grade
        grade.require_ungraded(scene, shown.values())


def _require_occlusion(scene) -> None:
    """A grade reads its AO pass at the occlusion distance its caller chose, never Blender's
    unchosen 10 m default (`grade.require_occlusion`)."""
    from . import grade
    grade.require_occlusion(scene)


def _emission_nodes():
    """Every standalone Emission node in the file that is light."""
    return [n for nt in _node_trees() for n in nt.nodes if n.type == "EMISSION" and not _surface(n)]


@contextmanager
def _no_surface_emission():
    """Mute the surface-colour Emission nodes; restore their mute states on exit."""
    nodes = [(n, n.mute) for nt in _node_trees() for n in nt.nodes
             if n.type == "EMISSION" and _surface(n)]
    try:
        for n, _ in nodes:
            n.mute = True
        yield
    finally:
        for n, was in nodes:
            n.mute = was


def _emission_strength_sockets():
    """Every `Emission Strength` input in the file, as (tree, socket).

    Matched on the SOCKET name, not the node type, and deliberately. Blender
    has at least three emitters and they are not one type: Principled BSDF
    (the cone kiln's tap), Principled Volume (the firebox's fire), and
    whatever is added next. All of them name this socket the same way, while a
    standalone Emission node names its own "Strength" and is handled by muting
    instead -- so this matches every one of them and double-handles none.
    """
    out = []
    for nt in _node_trees():
        for n in nt.nodes:
            s = n.inputs.get("Emission Strength") if hasattr(n, "inputs") else None
            if s is not None:
                out.append((nt, s))
    return out


def _animation_curves(properties):
    """Curves writing these exact (owner, attribute) controls: the active action's
    and each NLA strip's, in the slot assigned to the owner's ID, and drivers."""
    targets = {}
    for owner, attr in properties:
        targets.setdefault(owner.id_data, set()).add(owner.path_from_id(attr))

    def nla_actions(strips):
        for strip in strips:
            yield getattr(strip, "action", None), getattr(strip, "action_slot", None)
            yield from nla_actions(getattr(strip, "strips", ()))

    for tree, paths in targets.items():
        data = tree.animation_data
        if data is None:
            continue
        actions = [(data.action, getattr(data, "action_slot", None))]
        for track in getattr(data, "nla_tracks", ()):
            actions.extend(nla_actions(track.strips))
        for action, slot in actions:
            if action is None:
                continue
            selected = None
            if slot is not None and not hasattr(action, "fcurves"):
                # A shared layered action may use the same RNA path in several
                # slots. Only the slot assigned to this tree controls it.
                selected = {
                    fc.as_pointer()
                    for layer in action.layers for strip in layer.strips
                    for bag in getattr(strip, "channelbags", ())
                    if bag.slot_handle == slot.handle for fc in bag.fcurves
                }
            for fc in anim.fcurves(action):
                if fc.data_path in paths and (selected is None or
                                              fc.as_pointer() in selected):
                    yield fc
        for fc in getattr(data, "drivers", ()):
            if fc.data_path in paths:
                yield fc


@contextmanager
def _no_emission():
    """Suppress emission while preserving authored shaders and animation.

    Standalone Emission nodes can be muted. Principled surface and volume
    shaders must retain their other channels, so disconnect their Emission
    Strength inputs and zero the fallback values instead. Mute only curves
    and drivers writing these overridden controls: rendering and frame_set
    both reevaluate animation and would otherwise restore their emission.
    Restore links, values and the exact original mute states on every exit.
    """
    nodes = [(n, n.mute) for n in _emission_nodes()]
    sockets = [(nt, s, tuple(link.from_socket for link in s.links),
                s.default_value) for nt, s in _emission_strength_sockets()]
    properties = [(n, "mute") for n, _ in nodes]
    properties += [(s, "default_value") for _, s, _, _ in sockets]
    curves = [(fc, fc.mute) for fc in _animation_curves(properties)]
    try:
        for fc, _ in curves:
            fc.mute = True
        for n, _ in nodes:
            n.mute = True
        for nt, s, _, _ in sockets:
            for link in list(s.links):
                nt.links.remove(link)
            s.default_value = 0.0
        yield
    finally:
        try:
            for n, was in nodes:
                n.mute = was
            for nt, s, sources, value in sockets:
                s.default_value = value
                for link in list(s.links):
                    nt.links.remove(link)
                for src in sources:
                    nt.links.new(src, s)
        finally:
            for fc, was in reversed(curves):
                fc.mute = was


@contextmanager
def _restore(objects, attrs):
    """Save/restore object attributes so a pass cannot leak into the next one."""
    saved = [(ob, {a: getattr(ob, a) for a in attrs}) for ob in objects]
    try:
        yield
    finally:
        for ob, values in saved:
            for a, v in values.items():
                setattr(ob, a, v)


@contextmanager
def _hidden_from_pass(objects):
    """Hide these for the whole pass, keyframed visibility included.

    `hide_render` written once before the frame loop does not survive it:
    `frame_set` re-evaluates the object's F-curve and silently puts the keyed
    value back, so an effect that is keyed visible for part of the loop renders
    into every pass that was supposed to exclude it. The shadow pass escapes
    this only because it excludes by `visible_camera`, which nothing keys.

    So mute the curves for the duration -- and only for the passes doing the
    excluding. An effect's own pass leaves them running, because there the keys
    are what confine it to the frames it belongs in. Drivers and NLA strips
    write visibility as keys do. Objects sharing an action share its curves,
    so each curve is muted once and gets back the state it had before.
    """
    animated = [ob for ob in objects if ob.animation_data]
    controls = [(ob, attr) for ob in animated for attr in ("hide_render", "hide_viewport")]
    curves = list({fc.as_pointer(): fc for fc in _animation_curves(controls)}.values())
    muted = [(fc, fc.mute) for fc in curves]
    try:
        for fc in curves:
            fc.mute = True
        for ob in objects:
            ob.hide_render = True
        yield
    finally:
        for fc, was in muted:
            fc.mute = was


def pass_exclusions(name: str, spec: EntitySpec | None = None):
    """(hidden, casters, touched) for pass `name`: what the pass hides outright, what it
    keeps only as an unseen shadow caster, and every object whose flags it changes.
    `_pass` applies these; the shadow gates (`forge/bl/shadow_source.py`) read them so they
    measure the casters the shadow pass renders. A tint pass needs `spec` for the other tint
    passes' modes."""
    # A flame has no cold solid counterpart. Muting its emission alone leaves
    # a black flame in the body and an impossible flame-shaped cast shadow.
    effects = [ob for ob in bpy.context.scene.objects
               if ob.get(GLOW_ONLY, False)]
    # Smoke occludes rather than emits, so it belongs to neither the body nor
    # the glow: it is hidden everywhere except its own pass, and the glow's
    # effects are hidden from that pass in turn. Without the second half a
    # firebox's flame would render inside the smoke layer as well.
    fumes = [ob for ob in bpy.context.scene.objects
             if ob.get(SMOKE_ONLY, False)]
    # Working-preview lights may illuminate the full Cycles beauty, but the
    # shipping glow layer must contain emission only.
    declared = [ob for ob in bpy.context.scene.objects
                if pass_names(ob.get(PASS_MEMBERSHIP))]
    # The received pass draws the base's members; the mechanism's other members cast on them.
    drawn = "base" if name == RECEIVED else name
    outside = [ob for ob in declared
               if drawn not in pass_names(ob.get(PASS_MEMBERSHIP))]
    casters = [ob for ob in outside if name in pass_names(ob.get(CASTER_FOR))
               or (name == RECEIVED and "mechanism" in pass_names(ob.get(PASS_MEMBERSHIP)))]
    occluders = [ob for ob in outside
                 if name in pass_names(ob.get(HOLDOUT_FOR)) or _other_tint_solid(ob, name, spec)]
    hidden = [ob for ob in effects if name != "glow" or ob.type == "LIGHT"]
    hidden += [ob for ob in fumes if name != "smoke"]
    hidden += [ob for ob in outside if ob not in casters and ob not in occluders]
    extra = rig.presentation_lights() if getattr(spec, "chamber_lighting", False) else []
    hidden += extra
    touched = list(dict.fromkeys(effects + fumes + declared + extra))
    return hidden, casters, touched


def _other_tint_solid(ob, name: str, spec: EntitySpec | None) -> bool:
    """Whether `ob` is a solid of another tint pass, held out in tint pass `name`.

    Each tint pass draws its own members only. A lit tint's member is a surface, and so is any
    member the base draws, so it occludes the members of every other tint pass. A glow tint's
    member the base does not draw is light, a flame, and stays hidden from the others as the
    glow's flames are: the engine adds it over them, it covers nothing. A lit member outside
    the base is the crucible's molten metal, drawn over a separate cast surface."""
    if not is_tint(name):
        return False
    names = pass_names(ob.get(PASS_MEMBERSHIP))
    others = tint_memberships(names) - {name}
    lit = spec is not None and any(
        spec.tint(p) is not None and spec.tint(p).mode == "lit" for p in others)
    return bool(others) and ("base" in names or lit)


def require_one_tint_per_member(objects) -> None:
    """Refuse an object tagged into more than one tint pass: each layer the engine recolours
    must hold its own members only."""
    shared = sorted((ob.name, sorted(tint_memberships(ob.get(PASS_MEMBERSHIP))))
                    for ob in objects
                    if len(tint_memberships(ob.get(PASS_MEMBERSHIP))) > 1)
    if shared:
        raise ValueError(
            "a member belongs to one tint pass; these name more than one in "
            f"{PASS_MEMBERSHIP}: " + ", ".join(f"{n!r} {t}" for n, t in shared))


def require_parts_out_of_body(objects) -> None:
    """Refuse a carried-shadow build whose held body keeps a moving part or the shadow it casts:
    the layer would lay the moving shadow over the one drawn there."""
    both = sorted(ob.name for ob in objects if "mechanism" in pass_names(ob.get(PASS_MEMBERSHIP))
                  and "base" in (pass_names(ob.get(PASS_MEMBERSHIP)) | pass_names(ob.get(CASTER_FOR))))
    if both:
        raise ValueError("carried_shadow: these mechanism members also draw or cast in base "
                         f"({PASS_MEMBERSHIP}, {CASTER_FOR}): {both}")


@contextmanager
def _tint_switches(name: str):
    """Set every tint switch's output to 1 in a tint pass and 0 in any other; restore on exit.

    A master may be saved with a switch at 1 to preview the tint's holes, so every pass sets it.
    A keyed or driven switch is refused before anything changes: frame_set and the render
    re-evaluate its curve and put the authored value back over the pass's."""
    owners = {id(m.node_tree): m.name for m in bpy.data.materials
              if m.use_nodes and m.node_tree is not None}
    switches = [(owners.get(id(nt)) or f"node group {nt.name}", n.outputs[0])
                for nt in _node_trees() for n in nt.nodes if _tint_switch(n)]
    animated = sorted({owner for owner, s in switches
                       if next(_animation_curves([(s, "default_value")]), None) is not None})
    if animated:
        raise ValueError(f"{', '.join(animated)} animate a tint switch ({TINT_SWITCH}); remove "
                         "its keys and drivers, the render sets it for each pass")
    saved = [(s, s.default_value) for _, s in switches]
    try:
        for s, _ in saved:
            s.default_value = 1.0 if is_tint(name) else 0.0
        yield
    finally:
        for s, was in saved:
            s.default_value = was


@contextmanager
def drawn_as(name: str, spec: EntitySpec | None = None):
    """Show only what pass `name` draws: its hidden objects out of the render, its shadow-only
    casters unseen by the camera, its tint switches set (`TINT_SWITCH`), every change restored on
    exit. An evidence still of the body renders under `drawn_as("base")`, so a critic sees the
    idle body the game draws, not a glow-only flame or a smoke volume (`forge.bl.evidence`)."""
    hidden, casters, touched = pass_exclusions(name, spec)
    with _tint_switches(name), _restore(touched, ["hide_render"]), \
            _restore(casters, ["visible_camera"]), _hidden_from_pass(hidden):
        for ob in casters:
            ob.visible_camera = False
        yield


@contextmanager
def _pass(name: str, spec: EntitySpec):
    chamber = getattr(spec, "chamber_lighting", False)
    if not chamber:
        require_no_stray_lights(bpy.context.scene.objects, rig.PREFIX)
    require_one_tint_per_member(bpy.context.scene.objects)
    with drawn_as(name, spec):
        if chamber:
            require_no_stray_lights(bpy.context.scene.objects, rig.PREFIX)
        with _pass_settings(name, spec):
            yield


BUILDING_GRADED = ("base", RECEIVED)
"""The passes the project's building grade composites. `RECEIVED` is the body under the
mechanism's shadow, and the carried shadow is its darkening against the graded base, so it takes
the base's grade. Every other pass stays linear."""


def building_grade(spec: EntitySpec) -> dict | None:
    """The body grade spec `spec`'s project sets for its buildings (`forge.style.building_grade_for_spec`)."""
    from .. import style
    return style.building_grade_for_spec(spec)


@contextmanager
def _building_graded(name: str, spec: EntitySpec):
    """The scene compositor is the project's building grade (`look.body_ao`) while pass `name`
    renders, when it is a `BUILDING_GRADED` pass and `building_grade(spec)` is set. On exit the
    scene's compositing switch and node group, the world's occlusion distance and the view
    layers' pass flags return to what they were, and the grade's node groups go. The
    `KHRONOS_AO` preset composites through the shared linear compositor
    (`grade.linear_graded`) instead; its view is `_pass_view`'s."""
    graded = building_grade(spec) if name in BUILDING_GRADED else None
    if graded is None:
        yield
        return
    scene = bpy.context.scene
    if graded["preset"] == KHRONOS_AO:
        from .. import scene as standard
        from . import grade

        values = standard.building_khronos(graded["parameters"])
        with grade.linear_graded(scene, ao_strength=values["ao_strength"],
                                 sharpen=values["sharpen"], blur_px=values["blur_px"],
                                 clamp=tuple(values["clamp"]), distance=graded["distance"]):
            yield
        return
    from . import grade, look

    kept = (scene.render.use_compositing, scene.compositing_node_group)
    world = scene.world
    distance = world.light_settings.distance if world is not None else None
    passes = [(view_layer, {attr: getattr(view_layer, attr) for attr in (
        "use_pass_ambient_occlusion", "use_pass_normal", "use_pass_position", "use_pass_z")})
        for view_layer in scene.view_layers]
    try:
        look.body_ao(scene, distance=graded["distance"], values=graded["parameters"])
        yield
    finally:
        scene.render.use_compositing, scene.compositing_node_group = kept
        for tree_name in (grade.TREE, grade.GROUP):
            tree = bpy.data.node_groups.get(tree_name)
            if tree is not None:
                bpy.data.node_groups.remove(tree)
        if world is not None:
            world.light_settings.distance = distance
        for view_layer, flags in passes:
            for attr, value in flags.items():
                setattr(view_layer, attr, value)


KHRONOS_AO = "khronos_ao"
"""The D9: B building preset (`forge.style.building_grade`)."""
KHRONOS_PASSES = ("base", RECEIVED, "mechanism")
"""The lit body passes that render through Khronos PBR Neutral under `KHRONOS_AO`. The
mechanism's solids draw over the base and must match its tone; only `BUILDING_GRADED` passes
take the compositor."""
LINEAR_PASSES = ("shadow", "glow")
"""With every tint pass, the passes that render through `forge.scene.LINEAR_VIEW` under
`KHRONOS_AO`: alpha and emission the game composites itself. The smoke keeps the scene's view."""


def pass_view(name: str, spec: EntitySpec) -> tuple | None:
    """The `(view_transform, look, exposure)` pass `name` renders through, or None for the
    scene's own view: none unless the project's building grade is `KHRONOS_AO`."""
    from .. import scene as standard

    if name in KHRONOS_PASSES or name in LINEAR_PASSES or is_tint(name):
        graded = building_grade(spec)
    else:
        return None
    if graded is None or graded["preset"] != KHRONOS_AO:
        return None
    if name in KHRONOS_PASSES:
        values = standard.building_khronos(graded["parameters"])
        return (standard.KHRONOS_VIEW_TRANSFORM, standard.KHRONOS_LOOK, values["exposure"])
    return tuple(standard.LINEAR_VIEW)


@contextmanager
def _pass_view(name: str, spec: EntitySpec):
    """The scene's view is `pass_view(name, spec)` while the pass renders, when it has one."""
    view = pass_view(name, spec)
    if view is None:
        yield
        return
    with rig.viewed(bpy.context.scene, *view):
        yield


@contextmanager
def _entity_pass(name: str, spec: EntitySpec, *, calibration=None, replay=False):
    """An entity's pass `name` (`_pass`) under its project's building grade (`_building_graded`)
    and the view that grade gives the pass (`_pass_view`). Both are set first, so the base
    pass's checks see them."""
    with _building_graded(name, spec), _pass_view(name, spec), _pass(name, spec):
        if name in BUILDING_GRADED:
            from . import gen3
            options = {}
            if getattr(spec, "chamber_lighting", False):
                options["tuning"] = building_grade(spec)["gen3"]
            with gen3.optimised(bpy.context.scene, **options) as controls:
                # A sheet or preview owns a fit. Diagnostic passes and raw
                # replay must not issue additional Cycles renders.
                if controls and calibration is not None and not replay:
                    from . import building_fit
                    if name == "base":
                        calibration["gains"] = building_fit.fit(bpy.context.scene, spec, controls)
                    elif "gains" in calibration:
                        building_fit.apply(controls, calibration["gains"])
                yield
        else:
            yield


@contextmanager
def _shadow_sun(spec: EntitySpec):
    """Repoint the renderer-owned sun to the shadow elevation and disc for the shadow pass."""
    light = sunmod.of(spec)
    elevation = sunmod.resolve_shadow_elevation(getattr(spec, "shadow_sun_elevation_deg", None),
                                                sun=light)
    sun = bpy.data.objects.get(rig.SUN)
    if sun is None or sun.type != "LIGHT" or sun.data.type != "SUN":
        raise ValueError("shadow elevation requires the renderer-owned sun light")
    mode = sun.rotation_mode
    attr = ("rotation_quaternion" if mode == "QUATERNION" else
            "rotation_axis_angle" if mode == "AXIS_ANGLE" else "rotation_euler")
    value = getattr(sun, attr)
    rotation = value.copy() if hasattr(value, "copy") else tuple(value)
    angle = sun.data.angle
    try:
        sun.rotation_mode = "QUATERNION"
        sun.rotation_quaternion = mathutils.Vector(
            sunmod.travel(elevation_deg=elevation)).to_track_quat("-Z", "Y")
        sun.data.angle = radians(sunmod.shadow_angle(light))
        yield
    finally:
        sun.data.angle = angle
        sun.rotation_mode = mode
        setattr(sun, attr, rotation)


@contextmanager
def _smoke_holdout_materials(objects):
    """Pure holdout closures keep authored BSDFs out of smoke coverage.

    Object-linked overrides avoid changing shared mesh/curve material data or
    an effect that shares an authored material. Every slot and the temporary
    material are restored even when rendering raises.
    """
    material = bpy.data.materials.new("FORGE_SmokeHoldout")
    saved = []
    try:
        material.use_nodes = True
        tree = material.node_tree
        tree.nodes.clear()
        holdout = tree.nodes.new("ShaderNodeHoldout")
        output = tree.nodes.new("ShaderNodeOutputMaterial")
        tree.links.new(holdout.outputs[0], output.inputs["Surface"])
        for ob in objects:
            for slot in ob.material_slots:
                saved.append((slot, slot.link, slot.material))
                slot.link = "OBJECT"
                slot.material = material
        yield
    finally:
        try:
            for slot, link, original in reversed(saved):
                slot.material = original
                slot.link = link
        finally:
            bpy.data.materials.remove(material, do_unlink=True)


@contextmanager
def _pass_settings(name: str, spec: EntitySpec):
    if spec.source_lighting == "preserve":
        rig.preserved_world_strengths()
    with _source_compositor(name, spec), _render_pass_settings(name, spec):
        yield


def missing_node_groups(tree, seen=None) -> list[str]:
    """Group nodes in `tree`, at any depth, whose node tree is gone.

    Deleting a node group leaves the nodes that used it empty; an empty group in
    a compositor passes nothing, and Cycles writes an opaque black frame.
    """
    seen = set() if seen is None else seen
    if tree is None or id(tree) in seen:
        return []
    seen.add(id(tree))
    missing = []
    for node in getattr(tree, "nodes", ()):
        if not hasattr(node, "node_tree"):
            continue
        if node.node_tree is None:
            missing.append(f"{tree.name}/{node.name}")
        else:
            missing += missing_node_groups(node.node_tree, seen)
    return missing


@contextmanager
def _source_compositor(name: str, spec: EntitySpec):
    """Route an opted-in source grade without changing either compositor API."""
    problems = source_render_settings_problems(spec)
    if problems:
        raise ValueError("invalid source render settings: " + "; ".join(problems))
    graded = "base" if name == RECEIVED else name
    if getattr(spec, "chamber_lighting", False):
        enabled_pass = name in BUILDING_GRADED
    else:
        enabled_pass = spec.source_compositor_passes is None or graded in spec.source_compositor_passes
    if enabled_pass:
        scene = bpy.context.scene
        if getattr(getattr(scene, "render", None), "use_compositing", False):
            tree = (getattr(scene, "compositing_node_group", None)
                    or getattr(scene, "node_tree", None))
            missing = missing_node_groups(tree)
            if missing:
                raise ValueError(f"the saved compositor for {name} has group nodes with no node tree, "
                                 f"so it would render black: {', '.join(missing)}")
        yield
        return
    scene = bpy.context.scene
    enabled = scene.render.use_compositing
    has_group = hasattr(scene, "compositing_node_group")
    group = scene.compositing_node_group if has_group else None
    try:
        scene.render.use_compositing = False
        if has_group:
            scene.compositing_node_group = None
        yield
    finally:
        try:
            if has_group:
                scene.compositing_node_group = group
        finally:
            scene.render.use_compositing = enabled


@contextmanager
def _render_pass_settings(name: str, spec: EntitySpec):
    scene = bpy.context.scene
    ground = bpy.data.objects.get(rig.GROUND)
    sun = bpy.data.objects.get(rig.SUN)
    fills = rig.fills()
    subjects = rig.subject_objects()

    if name in ("base", RECEIVED):
        # The base sheet is the building IDLE, so nothing on it may emit.
        # Emission needs no lights, so without this the fire renders into the
        # base sprite as well and the building glows while it is doing nothing
        # -- there would be no idle-versus-working contrast at all.
        _require_surfaces(scene)
        _require_ungraded(scene)
        _require_occlusion(scene)
        with _no_emission(), _restore([ground] if ground else [], ["hide_render"]):
            if ground:
                ground.hide_render = True
            yield

    elif name == "shadow":
        world_strengths = _world_strengths(spec)
        denoise = scene.cycles.use_denoising
        others = [ob for ob in scene.objects if ob.type == "LIGHT" and ob is not sun]
        with _no_emission(), _shadow_sun(spec), _restore(subjects, ["visible_camera"]), _restore(
            [ground] if ground else [], ["hide_render", "is_shadow_catcher"]
        ), _restore(others, ["hide_render"]), _hidden_from_pass(others):
            # Blender 5.1 no longer honours the old per-light no-shadow flags
            # consistently in Cycles. The shadow layer is the calibrated sun's
            # alone: the fills and any light a build adds, such as the canal's
            # bank sun, are hidden here, keyed visibility included. A light
            # left on adds an offset silhouette or changes the catcher's
            # penumbra alpha.
            for ob in subjects:
                ob.visible_camera = False
            if ground:
                ground.hide_render = False
                ground.is_shadow_catcher = True
            # Ambient world light leaves a low-alpha rectangle across the
            # catcher in Cycles' combined result. A shadow layer needs only the
            # calibrated sun contribution; suppress the world for this pass.
            for socket, _ in world_strengths:
                socket.default_value = 0.0
            # Cycles' denoiser does not understand the transparent-film edge of
            # a shadow catcher. It smears that boundary back into the image as
            # one-pixel horizontal and vertical lines, including at the render
            # border. Those lines become a black rectangle after shadow
            # post-processing and can also masquerade as a clipped cast shadow.
            # The shadow is a single cheap frame, so preserve its raw alpha and
            # buy smoothness with samples instead of denoising it.
            scene.cycles.use_denoising = False
            try:
                yield
            finally:
                scene.cycles.use_denoising = denoise
                for socket, strength in world_strengths:
                    socket.default_value = strength

    elif name == "glow":
        with _emission_only(spec, scene, (sun, *fills), ground, bounces=spec.glow_bounces):
            yield
    elif is_tint(name) and spec.additive(name):
        # The glow's render of the recipe-tinted members alone. Every other
        # solid is a holdout, so the body still cuts into the tinted light and
        # no untinted emitter, a lamp or a radium dial, lands in the layer the
        # engine recolours per recipe.
        with _others_held_out(name, subjects, spec), _emission_only(
            spec, scene, (sun, *fills), ground
        ):
            yield
    elif name in ("mechanism", "smoke") or is_tint(name):
        # The puff alone, but not in isolation: every solid becomes a holdout
        # so the stack and cap still cut into it and it does not draw over the
        # building it rises from. A lit tint's heap renders as a mechanism
        # does: lit, its shadows still cast by the holdouts round it. The ground goes entirely, since a shadow
        # catcher would punch the puff out where the two overlap.
        #
        # Smoke renders without denoising. On a thin volume edge against alpha
        # the denoiser rings a pale halo, which composites as a grey fringe
        # round the smoke. Mechanism keeps the scene's denoiser: its solids
        # draw over the denoised base and must match its grain.
        denoise = scene.cycles.use_denoising
        with _others_held_out(name, subjects, spec) as solids, _restore(
            [ground] if ground else [], ["hide_render"]
        ):
            if ground:
                ground.hide_render = True
            if name == "smoke":
                scene.cycles.use_denoising = False
            try:
                # Object holdout alone leaves a small BSDF-derived alpha over
                # reflective/refractive solids even when volume density is zero.
                # Only smoke uses pure holdout materials; mechanisms retain
                # their historical authored shading and occlusion behaviour.
                with (_smoke_holdout_materials(solids) if name == "smoke"
                      else nullcontext()):
                    yield
            finally:
                scene.cycles.use_denoising = denoise
    else:
        raise ValueError(f"unknown pass {name!r}")


@contextmanager
def _emission_only(spec: EntitySpec, scene, lights, ground, bounces: int = 0):
    """Lights, world and ground off, at `bounces` bounces, zero by default.

    The glow pass passes the spec's `glow_bounces` (4 unless the spec says
    otherwise), so the layer carries the emitters' light on the surfaces round
    them; the tint pass keeps zero, where only emission visible directly to the
    camera renders. A surface's colour drawn as emission (`SURFACE_EMISSION`)
    is not light, so it goes dark with the lights.
    """
    _require_surfaces(scene)
    world_strengths = _world_strengths(spec)
    saved_bounces = scene.cycles.max_bounces
    lights = [o for o in lights if o]
    with _restore(lights, ["hide_render"]), _restore(
        [ground] if ground else [], ["hide_render"]
    ), _no_surface_emission(), _hidden_from_pass(lights):
        if ground:
            ground.hide_render = True
        for socket, _ in world_strengths:
            socket.default_value = 0.0
        scene.cycles.max_bounces = bounces
        try:
            yield
        finally:
            scene.cycles.max_bounces = saved_bounces
            for socket, strength in world_strengths:
                socket.default_value = strength


@contextmanager
def _others_held_out(name: str, subjects, spec: EntitySpec):
    """Make every solid outside pass `name` a holdout; yields those solids.

    Static solids occlude effect passes by default. A descriptor can also name
    a pass explicitly, keeping the contract clear for objects with unusual
    membership.
    """
    members = {
        ob.name for ob in bpy.context.scene.objects
        if name in pass_names(ob.get(PASS_MEMBERSHIP))
    }
    if name == "smoke":
        members.update(ob.name for ob in bpy.context.scene.objects
                       if ob.get(SMOKE_ONLY, False))
    solids = [ob for ob in subjects
              if ob.type in {"MESH", "CURVE", "SURFACE"} and ob.name not in members]
    with _restore(solids, ["is_holdout"]):
        for ob in solids:
            declared_holdouts = pass_names(ob.get(HOLDOUT_FOR))
            ob.is_holdout = (not declared_holdouts or name in declared_holdouts
                             or _other_tint_solid(ob, name, spec))
        yield solids


def _world_strengths(spec: EntitySpec):
    """Saved worlds may name their Background nodes differently from the rig."""
    world = bpy.context.scene.world
    if world is None or not world.use_nodes:
        return []
    if spec.source_lighting == "preserve":
        return rig.preserved_world_strengths()
    else:
        node = world.node_tree.nodes.get("Background")
        backgrounds = [node] if node is not None else []
    return [(node.inputs[1], node.inputs[1].default_value) for node in backgrounds]


@contextmanager
def turned(yaw_deg: float):
    """Turn the built art about world Z by `yaw_deg`, then put it back exactly.

    A RIGID turn and nothing else. This context used to be able to scale world
    Y as well (`Projection.depth_stretch`), which meant the art in the scene
    was not the art that shipped; authoring the ground plan deeper replaced it
    (`forge/contract.py`, "Covering the footprint").

    The mechanism `_facing` and `forge.bl.rotated_render` share, so a four-facing
    building and a 256-yaw vehicle turn the model in exactly one way. Yaw 0 is a
    no-op by construction -- nothing is touched, so the orientation that already
    shipped is bit-for-bit what it was.

    Only PARENTLESS subjects move, so a build assembled under one root turns as
    one rigid body about the world origin, which is where Factorio rotates an
    entity. Restoring the saved matrices rather than turning back by -yaw keeps
    the sweep from accumulating float error over hundreds of steps.
    """
    if not yaw_deg:
        yield
        return

    roots = [ob for ob in bpy.context.scene.objects
             if ob.parent is None and not ob.name.startswith(rig.PREFIX)]
    turn = mathutils.Matrix.Rotation(radians(yaw_deg), 4, "Z")
    saved = [(ob, ob.matrix_world.copy()) for ob in roots]
    try:
        for ob, m in saved:
            ob.matrix_world = turn @ m
        bpy.context.view_layer.update()
        yield
    finally:
        for ob, m in saved:
            ob.matrix_world = m
        bpy.context.view_layer.update()


def apply_source_plane_alignment(view: View | None) -> None:
    """Apply a declared XY registration affine to a disposable source scene.

    The ordinary asset root intentionally does not use Forge's ``FORGE_``
    prefix: ``turned`` must rotate it after this local alignment. Parenting the
    source roots preserves keyed child transforms across later frame changes.
    """
    if view is None or (
        view.source_plane_scale == (1.0, 1.0)
        and view.source_plane_offset == (0.0, 0.0)
    ):
        return
    rows = source_plane_affine(view)
    transform = mathutils.Matrix((
        (rows[0][0], rows[0][1], 0.0, rows[0][2]),
        (rows[1][0], rows[1][1], 0.0, rows[1][2]),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    ))
    root = bpy.data.objects.new("SourcePlaneAlignment", None)
    bpy.context.scene.collection.objects.link(root)
    for ob in list(bpy.context.scene.objects):
        if ob is root or ob.parent is not None or ob.name.startswith(rig.PREFIX):
            continue
        world = ob.matrix_world.copy()
        ob.parent = root
        ob.matrix_world = world
    root.matrix_world = transform
    bpy.context.view_layer.update()


@contextmanager
def _facing(direction: str, spec: EntitySpec):
    """Turn the built art to face `direction`, then put it back exactly.

    **The model turns, the rig does not** -- the same doctrine as
    `forge.bl.belt_render` and `forge.bl.structure_render`, and for the same
    reason: the sun and the camera are fixed in the game world, so an
    east-facing building has to be the same casting as a north-facing one, seen
    from the same side and lit by the same key. `turntable` below swings the
    *rig* instead; that is a diagnostic and must never ship.

    Only PARENTLESS subjects move, so a build assembled under one root turns as
    one rigid body about the world origin -- which is the footprint centre, and
    is where Factorio rotates an entity.

    Materials in this repo read Object coordinates, so they ride round with the
    geometry and no facing is re-textured. A build whose materials or geometry
    nodes read WORLD space is the exception and has to undo this rotation
    itself; a water wheel build's `assemble` module was the worked example.

    North is a no-op by construction -- nothing is touched at yaw 0, so the
    direction that already shipped is bit-for-bit what it was.
    """
    with turned(yaw_for(direction)):
        yield


def _feeds(tree, links: dict) -> dict:
    """Each node's source nodes in `tree` by node name, through valid unmuted links, kept in
    `links` by tree. `NodeSocket.links` scans every link in its tree on each call, so a walk
    reads `tree.links` once."""
    key = tree.as_pointer()
    if key not in links:
        feeds = links[key] = {}
        for link in tree.links:
            if link.is_valid and not link.is_muted:
                feeds.setdefault(link.to_node.name, []).append(link.from_node)
    return links[key]


def _upstream(tree, start, seen, links: dict | None = None) -> list:
    """The nodes feeding `start` in `tree`, `start` included, entering each group they use."""
    links = {} if links is None else links
    feeds = _feeds(tree, links)
    out, todo = [], [start]
    while todo:
        node = todo.pop()
        if (id(tree), node.name) in seen:
            continue
        seen.add((id(tree), node.name))
        out.append(node)
        group = getattr(node, "node_tree", None) if node.type == "GROUP" and not node.mute else None
        if group is not None:
            out += [n for g in group.nodes if g.type == "GROUP_OUTPUT"
                    for n in _upstream(group, g, seen, links)]
        todo += feeds.get(node.name, ())
    return out


def _lit(node) -> bool:
    """Whether `node` emits light: an unmuted Emission node that is not a surface colour, or an
    `Emission Strength` input (Principled surface or volume) that is driven or above zero."""
    if node.mute:
        return False
    if node.type == "EMISSION":
        return not _surface(node)
    strength = node.inputs.get("Emission Strength") if hasattr(node, "inputs") else None
    return strength is not None and (strength.is_linked or strength.default_value > 0.0)


def _material_emits(m, memo: dict) -> bool:
    """Whether a node feeding `m`'s active output emits light. `memo` keeps each material's
    answer by pointer, and each tree's links under None, so objects sharing a material walk its
    tree once."""
    key = m.as_pointer()
    if key not in memo:
        outputs = [n for n in m.node_tree.nodes
                   if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
        seen: set = set()
        links = memo.setdefault(None, {})
        memo[key] = any(_lit(n) for o in outputs for n in _upstream(m.node_tree, o, seen, links))
    return memo[key]


def _emits(ob, memo: dict | None = None) -> bool:
    """Whether `ob` draws in the glow pass and one of its materials emits light there.

    The glow pass renders every emission the scene's shown objects carry (`_emission_only`), so
    an emitter needs no pass tag: `forge.bl.mat.ember` coals are solids in the base pass and
    fire in the glow. Only nodes feeding a material's active output count. A caller testing
    many objects passes one `memo` to all of them."""
    if (ob.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT", "VOLUME") or ob.hide_render
            or ob.get(SMOKE_ONLY, False)
            or (ob.users_collection and all(c.hide_render for c in ob.users_collection))):
        return False
    declared = pass_names(ob.get(PASS_MEMBERSHIP))
    if declared and "glow" not in declared:
        return False
    memo = {} if memo is None else memo
    for slot in getattr(ob, "material_slots", ()):
        m = slot.material
        if m is None or not m.use_nodes or m.node_tree is None:
            continue
        if _material_emits(m, memo):
            return True
    return False


def _pass_has_subject(name: str) -> bool:
    """Whether an optional isolated pass has anything renderable to draw.

    Mechanism, tint and smoke render only their members, so they need a tagged object. Glow
    renders all emission, so a shown emitter is a subject as well as a tagged or glow-only
    object."""
    if name not in ("mechanism", "glow", "smoke") and not is_tint(name):
        return True
    memo: dict = {}
    for ob in bpy.context.scene.objects:
        if ob.type == "LIGHT":
            continue
        tagged = name in pass_names(ob.get(PASS_MEMBERSHIP))
        effect = ((name == "glow" and (ob.get(GLOW_ONLY, False) or _emits(ob, memo))) or
                  (name == "smoke" and ob.get(SMOKE_ONLY, False)))
        if tagged or effect:
            return True
    return False


@contextmanager
def _kept_between_frames(scene):
    """Keep the synced scene between one pass's renders, so each frame syncs only what changed.

    Each pass starts from a fresh sync. Kept across passes, the copper mixer's smoke rendered
    a different noise pattern from a fresh render's, up to 254 codes apart on 2 percent of its pixels
    with the same mean; kept within each pass only, every pass of it and of a contact chamber
    matched a fresh render within the renderer's run-to-run noise
    (docs/evidence/forge-render-speed-2026-10-24)."""
    keep = scene.render.use_persistent_data
    # Turning it off frees what an earlier render kept.
    scene.render.use_persistent_data = False
    scene.render.use_persistent_data = True
    try:
        yield
    finally:
        scene.render.use_persistent_data = keep


def _reuse_device(scene):
    """Conservative eligibility for replay of a saved, self-contained scene."""
    data = bpy.data
    trees = [*data.node_groups, *(x.node_tree for group in (data.worlds, data.materials, data.lights)
                                  for x in group if x.node_tree)]
    ids = (item for prop in data.bl_rna.properties if prop.type == "COLLECTION"
           for item in getattr(data, prop.identifier))
    if (scene.render.engine != "CYCLES" or scene.rigidbody_world or data.libraries
            or any(getattr(x, "animation_data", None) and x.animation_data.drivers for x in ids)
            or any(t.animation_data and t.animation_data.drivers for t in trees)
            or any(font.filepath != "<builtin>" and not font.packed_file for font in data.fonts)
            or any(img.source in {"MOVIE", "SEQUENCE", "TILED"} for img in data.images)
            or data.cache_files or data.volumes or data.movieclips or data.particles
            or any(img.source not in {"GENERATED", "VIEWER"} and not img.packed_file
                   for img in data.images)
            or any(m.type in {"NODES", "FLUID", "CLOTH", "SOFT_BODY", "MESH_CACHE",
                              "MESH_SEQUENCE_CACHE", "DYNAMIC_PAINT", "PARTICLE_SYSTEM"}
                   for ob in scene.objects for m in ob.modifiers)
            or any(n.type == "SCRIPT" for t in trees for n in t.nodes)
            or any(t.use_module for t in data.texts)):
        return None
    if scene.cycles.device == "CPU":
        return ["CPU", os.getenv("PROCESSOR_IDENTIFIER")]
    prefs = bpy.context.preferences.addons.get("cycles")
    if not prefs:
        return None
    prefs = prefs.preferences
    devices = sorted(d.id for d in prefs.devices if d.use)
    return [prefs.compute_device_type, devices] if devices else None


def _frames(spec: EntitySpec, dest: str, label: str = "",
            absent_passes: tuple[str, ...] = (),
            runtime_setup: dict | None = None,
            frames: tuple[int, ...] | None = None, preview_passes=(), replay=None) -> dict[str, list[str]]:
    """Walk every pass over every frame into `dest`. Returns paths per pass.

    `frames` limits each pass to the output indices a review reads, folded
    onto the pass's own length as the compositor folds them.
    """
    scene = bpy.context.scene
    scene.frame_start = 0
    scene.frame_end = max(0, spec.max_frames - 1)

    written: dict[str, list[str]] = {}
    calibration = {}
    passes = spec.passes
    # A review's limited frames composite the raw passes and never pack, so they skip it.
    if spec.carried_shadow is not None and frames is None and (
            "mechanism" not in absent_passes and _pass_has_subject("mechanism")):
        require_parts_out_of_body(scene.objects)
        passes += (RECEIVED,)
    for name in passes:
        if preview_passes and name not in preview_passes:
            continue
        if not known_pass(name) and name != RECEIVED:
            raise ValueError(f"unknown pass {name!r} in spec {spec.id}")
        if name in absent_passes or not _pass_has_subject(name):
            what = "tagged geometry or emitter" if name == "glow" else "tagged geometry"
            pdir = os.path.join(dest, name)
            os.makedirs(pdir, exist_ok=True)
            with open(os.path.join(pdir, ".absent"), "w", encoding="utf-8") as handle:
                handle.write(f"{name} has no {what} in this facing\n")
            written[name] = []
            print(f"[forge] {label}{name}: absent (no {what})")
            continue
        marker = os.path.join(dest, name, ".absent")
        if os.path.isfile(marker):
            os.remove(marker)
        # Each pass frames its OWN content (contract v3): the mesh passes share
        # the building's frame, and the shadow gets the frame its cast shadow
        # needs. Repointing the camera HERE rather than once before the loop is
        # the whole fix -- before v3 the shadow was rendered into a frame sized
        # for the mesh, so the sun threw it straight off the edge.
        g = geometry(spec, name)
        rig.camera(spec, pass_name=name)
        scene.render.resolution_x = g.res_x
        scene.render.resolution_y = g.res_y
        # Passes can have different lengths: a static body with a pulsing fire
        # is one base frame against sixteen glow frames.
        count = spec.frames_for(name)
        pdir = os.path.join(dest, name)
        os.makedirs(pdir, exist_ok=True)
        paths: list[str] = []
        with _entity_pass(name, spec, calibration=calibration, replay=bool(replay)), _kept_between_frames(scene):
            wanted = range(count) if frames is None else sorted({f % count for f in frames})
            gpu_queue.expect(len(wanted), " ".join(f"{label}{name}".split()))
            for i in wanted:
                scene.frame_set(**spec.source_time(i, name))
                rig.validate_preserved_sun(spec, name)
                path = os.path.join(pdir, f"{i:04d}.png")
                scene.render.filepath = path
                if os.getenv("FORGE_WORKER_REQUEST"):
                    print(f"[forge] rendering {label.strip()} {name} {i:04d}", flush=True)
                if replay:
                    previous = os.path.join(replay, label.strip(), name, f"{i:04d}.png")
                    shutil.copyfile(previous, path)
                else:
                    result = bpy.ops.render.render(write_still=True)
                    if result != {"FINISHED"}:
                        raise RuntimeError(f"render did not finish: {path} {result}")
                if not paths and runtime_setup is not None:
                    setup = rig.runtime_render_setup(spec)
                    if name in BUILDING_GRADED and "gains" in calibration:
                        setup["building_fit"] = list(calibration["gains"])
                    if frames is not None:
                        try:
                            setup["reuse_device"] = _reuse_device(scene)
                        except (AttributeError, TypeError, RuntimeError, ReferenceError):
                            setup["reuse_device"] = None
                    modern = hasattr(scene, "compositing_node_group")
                    tree = (scene.compositing_node_group if modern else
                            getattr(scene, "node_tree", None))
                    setup["source_compositor_passes"] = (
                        list(spec.source_compositor_passes)
                        if spec.source_compositor_passes is not None else None)
                    setup["compositor"] = {
                        "api": "compositing_node_group" if modern else "node_tree",
                        "use_compositing": scene.render.use_compositing,
                        "node_tree": tree.name if tree is not None else None,
                    }
                    if not modern:
                        setup["compositor"]["use_nodes"] = scene.use_nodes
                    runtime_setup[name] = setup
                paths.append(path)
        written[name] = paths
        print(f"[forge] {label}{name}: {len(paths)} frame(s) at "
              f"{g.res_x}x{g.res_y} -> {pdir}")

    # Leave the rig on the BASE frame. The pass loop repoints the camera, and
    # the canonical live-review inspection validates the live camera against
    # `geometry(spec)` -- the base frame -- so a spec whose last pass is the
    # shadow would otherwise fail its own contract check after a clean render.
    base = geometry(spec)
    rig.camera(spec)
    scene.render.resolution_x = base.res_x
    scene.render.resolution_y = base.res_y
    return written


@contextmanager
def _oriented(spec, view):
    with turned(source_yaw(view)):
        line_shaft.check_direction(spec, bpy.context.scene,
                                   view.factorio_key or view.name, view.yaw_deg)
        yield


def _repeat(root: str, source: str, direction: str,
            paths: dict[str, list[str]]) -> dict[str, list[str]]:
    """Give `direction` the frames and empty-pass markers `source` rendered, for a view that
    draws the same picture (`view_pictures`). Returns its paths per pass."""
    written: dict[str, list[str]] = {}
    for name, frames in paths.items():
        have, dest = os.path.join(root, source, name), os.path.join(root, direction, name)
        os.makedirs(dest, exist_ok=True)
        marker = os.path.join(dest, ".absent")
        if os.path.isfile(os.path.join(have, ".absent")):
            shutil.copyfile(os.path.join(have, ".absent"), marker)
        elif os.path.isfile(marker):
            os.remove(marker)
        written[name] = [shutil.copyfile(path, os.path.join(dest, os.path.basename(path)))
                         for path in frames]
    print(f"[forge] {direction}: the same picture as {source}, not rendered again")
    return written


def render(spec: EntitySpec, outdir: str, samples: int = 128,
           *, allow_directions: bool = False, prepare_view=None,
           views: tuple[View, ...] | None = None, clean_scene=None,
           runtime_setup: dict | None = None, frames: tuple[int, ...] | None = None,
           preview_facings=(), preview_passes=(), replay=None):
    """Render every pass in the spec across every frame, for every facing.

    Returns `{pass: [paths]}` for the ordinary single-view build, and
    `{direction: {pass: [paths]}}` for one that declares `directions`. Each
    facing derives its own frame from the rotated footprint, so rectangular
    entities remain correctly registered when width and depth exchange places.
    """
    problems = check_sheet(spec)
    if problems:
        raise SystemExit("[forge] spec rejected:\n  " + "\n  ".join(problems))
    if len(spec.directions) > 1 and not allow_directions:
        raise SystemExit(
            "[forge] directional body render rejected: rerun with the explicit "
            "directional-production switch"
        )

    print("[forge] " + describe(spec).replace("\n", "\n[forge] "))
    rows = views or resolve_views(None, spec.directions)
    scene = bpy.context.scene
    scene.frame_start = 0
    scene.frame_end = max(0, spec.max_frames - 1)

    if not spec.directions:
        view = rows[0]
        view_spec = replace(spec, tiles=effective_footprint(spec.tiles, view.yaw_deg))
        if prepare_view is not None:
            if clean_scene is None:
                raise ValueError("prepare_view requires clean_scene")
            clean_scene()
            prepare_view(view)
        rig.apply(view_spec, samples=samples)
        with _oriented(spec, view):
            return _frames(
                view_spec, os.path.join(outdir, spec.id),
                absent_passes=view.absent_passes,
                runtime_setup=(runtime_setup.setdefault(view.factorio_key or view.name, {})
                               if runtime_setup is not None else None),
                frames=frames, preview_passes=preview_passes, replay=replay,
            )

    written: dict[str, dict[str, list[str]]] = {}
    by_name = {view.factorio_key or view.name: view for view in rows}
    wanted = [d for d in spec.directions if not preview_facings or d in preview_facings]
    for direction in wanted:
        if direction not in by_name:
            raise ValueError(f"no declared view produces output {direction!r}")
    # Without prepare_view the scene is not reloaded per view, so nothing is shared.
    pictures = view_pictures(spec, rows) if prepare_view is not None else {}
    drawn: dict[str, str] = {}
    for direction in wanted:
        view = by_name[direction]
        picture = pictures.get(direction, direction)
        if picture in drawn:
            written[direction] = _repeat(os.path.join(outdir, spec.id), drawn[picture],
                                         direction, written[drawn[picture]])
            if runtime_setup is not None:
                runtime_setup[direction] = copy.deepcopy(runtime_setup[drawn[picture]])
            continue
        drawn[picture] = direction
        view_spec = replace(spec, tiles=effective_footprint(spec.tiles, view.yaw_deg))
        if prepare_view is not None:
            if clean_scene is None:
                raise ValueError("prepare_view requires clean_scene")
            clean_scene()
            prepare_view(view)
            rig.apply(view_spec, samples=samples)
            with _oriented(spec, view):
                # The repeats' shafts are checked here: their scene is this one.
                for other in wanted:
                    if other != direction and pictures.get(other) == picture:
                        line_shaft.check_direction(spec, bpy.context.scene, other,
                                                   by_name[other].yaw_deg)
                written[direction] = _frames(
                    view_spec, os.path.join(outdir, spec.id, direction),
                    label=f"{direction:<6} ", absent_passes=view.absent_passes,
                    runtime_setup=(runtime_setup.setdefault(direction, {})
                                   if runtime_setup is not None else None), frames=frames,
                    preview_passes=preview_passes, replay=replay)
        else:
            rig.apply(view_spec, samples=samples)
            with _oriented(spec, view):
                written[direction] = _frames(
                    view_spec, os.path.join(outdir, spec.id, direction),
                    label=f"{direction:<6} ",
                    runtime_setup=(runtime_setup.setdefault(direction, {})
                                   if runtime_setup is not None else None), frames=frames,
                    preview_passes=preview_passes, replay=replay)
    return written


TURNTABLE_YAWS = (0, 90, 180, 270)
CARDINAL_EVIDENCE_YAWS = {
    "north": 0, "east": 90, "south": 180, "west": 270,
}


def cardinal_evidence(
    spec: EntitySpec,
    outdir: str,
    *,
    views: tuple[View, ...],
    prepare_view,
    clean_scene,
    samples: int = 48,
    frame: int = 0,
) -> list[str]:
    """Render the actual four shipping views, including source variants.

    Unlike the legacy diagnostic turntable, this reloads and resolves every
    declared view before rendering it.  It therefore cannot silently present
    four rotations of the first source when a build maps cardinal directions
    to different preserved BlendSource variants.
    """
    by_key = {view.factorio_key or view.name: view for view in views}
    if set(by_key) != set(CARDINAL_EVIDENCE_YAWS):
        raise ValueError("cardinal evidence requires north/east/south/west views")
    side = max(
        dimension
        for view in views
        for dimension in effective_footprint(spec.tiles, view.yaw_deg)
    )
    evidence_spec = replace(spec, tiles=(side, side))
    g = geometry(evidence_spec)
    print(f"[forge] cardinal evidence frame {g.frame_w_tiles:.2f} x "
          f"{g.frame_h_tiles:.2f} tiles = {g.res_x}x{g.res_y} px")

    paths: list[str] = []
    for key in ("north", "east", "south", "west"):
        view = by_key[key]
        clean_scene()
        prepare_view(view)
        rig.apply(evidence_spec, samples=samples)
        scene = bpy.context.scene
        scene.frame_set(**spec.source_time(frame, "base"))
        rig.validate_preserved_sun(spec)
        yaw = CARDINAL_EVIDENCE_YAWS[key]
        path = os.path.join(outdir, spec.id, "_turntable", f"yaw{yaw:03d}.png")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _oriented(spec, view):
            with _entity_pass("base", spec):
                scene.render.filepath = path
                bpy.ops.render.render(write_still=True)
        paths.append(path)
        print(f"[forge] cardinal evidence {key:<5} source variant "
              f"{view.source_variant or '<default>'} -> {path}")
    print(f"[forge] cardinal evidence: {len(paths)} resolved views at "
          f"{g.res_x}x{g.res_y} px")
    return paths


def _fitted(spec: EntitySpec, yaws) -> EntitySpec:
    """A spec whose frame holds the whole model at every yaw in `yaws`.

    The shipped frame is sized for the footprint's *width*, so a building that
    reaches out in y -- free at direction 0, where depth only buys v -- runs off
    the side of the frame the moment the rig turns 90 degrees. Measured on the
    crusher: 169 px of content off the left edge at 90 and off the right at 270.
    A review sheet that silently crops the thing being reviewed is worse than no
    review sheet, so the diagnostic frame is fitted to the geometry.

    Only the footprint and the margins move. `ppt` and `tilt_deg` are untouched,
    so density stays exactly ppt px per tile and the tilt is the contract's --
    the panels remain comparable with each other and with the shipped sprite.
    This is NOT the shipped frame; judging the shipped framing is placement.png's
    job.
    """
    from dataclasses import replace
    from math import cos, radians, sin

    from ..contract import Margins

    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in rig.subject_objects():
        try:
            ev = ob.evaluated_get(dg)      # modifiers move the silhouette, and
        except Exception:                  # displace is standard here
            ev = ob
        m = ev.matrix_world
        pts += [m @ mathutils.Vector(c) for c in ev.bound_box]
    if not pts:
        return spec

    # Authored (unstretched) points measured with the stretch folded into the
    # ground term, as `Projection.ground_squash` does for the shipping frame.
    gs, hs = spec.projection.ground_squash, spec.projection.height_squash
    us, vs = [], []
    for yaw in yaws:
        a = radians(yaw)
        ca, sa = cos(a), sin(a)
        for p in pts:
            # Camera right and ground-forward after swinging the rig about Z.
            us.append(p.x * ca + p.y * sa)
            vs.append((-p.x * sa + p.y * ca) * gs + p.z * hs)

    side = max(spec.tiles)
    v_lo = -gs * side / 2.0
    v_hi = gs * side / 2.0 + hs * spec.model_height
    slack = 0.15                            # tiles, for bevels the bbox misses
    m = spec.margins
    return replace(
        spec,
        tiles=(side, side),
        margins=Margins(
            left=max(m.left, -min(us) - side / 2.0 + slack),
            right=max(m.right, max(us) - side / 2.0 + slack),
            top=max(m.top, max(vs) - v_hi + slack),
            bottom=max(m.bottom, v_lo - min(vs) + slack),
        ),
    )


def turntable(
    spec: EntitySpec,
    outdir: str,
    samples: int = 48,
    yaws: tuple[int, ...] = TURNTABLE_YAWS,
    frame: int = 0,
) -> list[str]:
    """One cheap base frame per direction, for the four-direction review gate.

    Diagnostic only -- see scripts/turntable.py, which composes these into a
    labelled contact sheet. Nothing here ships: the game only ever draws
    direction 0.

    The *rig* turns, not the model. Materials in this repo are procedural off
    Object coordinates, so rotating objects would re-orient every material and
    the reviewer would be looking at a different building.

    The frame is fitted to the model over all four yaws -- see `_fitted` -- so
    nothing is cropped from the view that is meant to reveal it. Density and
    tilt are the contract's either way.
    """
    view_spec = _fitted(spec, yaws)
    g = geometry(view_spec)
    print(f"[forge] turntable frame {g.frame_w_tiles:.2f} x {g.frame_h_tiles:.2f} "
          f"tiles = {g.res_x}x{g.res_y} px at {spec.projection.ppt} px/tile")

    paths: list[str] = []
    for yaw in yaws:
        rig.apply(view_spec, samples=samples, yaw_deg=yaw)
        scene = bpy.context.scene
        scene.frame_set(**spec.source_time(frame, "base"))
        rig.validate_preserved_sun(spec, yaw_deg=yaw if spec.chamber_lighting else 0.0)
        path = os.path.join(outdir, spec.id, "_turntable", f"yaw{int(yaw):03d}.png")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _entity_pass("base", spec):
            scene.render.filepath = path
            bpy.ops.render.render(write_still=True)
        paths.append(path)
        print(f"[forge] turntable yaw {yaw:>3} deg -> {path}")

    # Leave the rig where the shipping path expects it, so nothing later in the
    # process inherits a rotated camera.
    rig.apply(spec, samples=samples)
    print(f"[forge] turntable: {len(paths)} views at {g.res_x}x{g.res_y} px")
    return paths


def evidence_still(path: str) -> str:
    """Render the caller's current camera, frame and settings for diagnostic evidence.

    The caller owns its temporary scene changes; the renderer owns the render
    operator and restores the output path even when rendering fails.
    """
    scene = bpy.context.scene
    target = os.fspath(path)
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    saved = scene.render.filepath
    try:
        scene.render.filepath = target
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError(f"evidence render failed: {target}")
    finally:
        scene.render.filepath = saved
    return target


def preview(spec: EntitySpec, path: str, samples: int = 48, frame: int = 0) -> str:
    """One fast base-pass frame, for looking at mid-session.

    Deliberately cheap: this is the feedback loop, not the deliverable.
    """
    rig.apply(spec, samples=samples)
    scene = bpy.context.scene
    line_shaft.check_direction(spec, scene)
    scene.frame_set(**spec.source_time(frame, "base"))
    rig.validate_preserved_sun(spec)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _entity_pass("base", spec, calibration={}):
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
    print(f"[forge] preview -> {path}")
    return path

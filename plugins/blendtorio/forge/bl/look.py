"""The chamber look: the contact chamber's sun, two soft fills and body grade, at any footprint.

A contributor's edit of the contact chamber (docs/evidence/contact-chamber-composite-2026-10-09
in the control workspace) lit the body with a weaker sun and two bright fills and graded it. The
chamber, the copper mixer and the solid-fuel firebox each copied it by hand. The cyan fill comes
from the side opposite the warm sun, so warm metals and cool greys separate and copper reads
orange: on a test boiler the library copper's median saturation went from 0.54 under the rig
alone to 0.56, and its 90th percentile from 0.64 to 0.73, against the mixer's 0.49 and 0.74.

`chamber` builds it on a standard scene (`forge.bl.standard.setup`). The fills sit where the 7x7
chamber's sat, scaled with the footprint's longer side L: on the rig fill's circle (radius 2L at
height L, `forge.scene.fill_location`), FILL_SIZE * L square, aimed at the origin. Every length
scales with L, so the power scales with L squared to light the model as the chamber's did.

The build pins what this changes, `source_lighting="preserve"` and
`source_compositor_passes=("base",)`, and sets the grade's exposure against the tone check
(skills/forge/references/render-compositing.md).

`body_ao` is the opt-in alternative that keeps the standard rig's lights and colour: the grade's
AO contact darkening, its mild sharpen and an exposure that holds the median, with every stage
that shifts hue or value by fake light or normal mask off (`BODY_AO_PRESET`).
"""

from __future__ import annotations

from math import cos, hypot, radians, sin

import bpy
import mathutils

from .. import scene as standard
from . import grade, rig

SUN_STRENGTH = 6.0
# (object name, azimuth in degrees, colour): cyan from the right front, white from near the
# camera's bearing so curved metal has something bright to reflect.
FILLS = ((rig.FILL, -21.04, (0.2731, 0.5697, 0.96)),
         (rig.FILL + "_Front", -86.06, (0.96, 0.96, 0.96)))
# Watts per fill at a longer side of 7 tiles: half the contributor's 7000 W, which put the chamber
# inside the vanilla 2.0 building band.
FILL_POWER = (7, 3500.0)
FILTER_WIDTH = 1.0


def fill_power(spec) -> float:
    """Watts per fill for `spec`'s footprint."""
    side, watts = FILL_POWER
    return watts * (max(spec.tiles) / side) ** 2


def chamber(scene, spec, subjects=None, *, exposure: float = 0.0, distance: float | None = None,
            values: dict | None = None, **geometry):
    """Light and grade `scene` with the chamber look for `spec`. Returns the grade's tree.

    `subjects` are the graded meshes, every non-rig mesh when None. `exposure` is the grade's
    Exposure in stops, set against the tone check. `distance` is the world occlusion distance in
    metres (`grade.build`). `values` set other grade inputs; `geometry` overrides mask geometry.
    """
    key = bpy.data.objects.get(rig.FILL)
    if key is None or key.type != "LIGHT" or key.data.type != "AREA":
        raise ValueError(f"the chamber look needs the standard scene's {rig.FILL}: "
                         "run forge.bl.standard.setup first")
    bpy.data.objects[rig.SUN].data.energy = SUN_STRENGTH
    x, y, height = standard.fill_location(spec)
    radius = hypot(x, y)
    for name, azimuth, colour in FILLS:
        ob = bpy.data.objects.get(name)
        if ob is None:
            ob = key.copy()
            ob.data = key.data.copy()
            ob.name = ob.data.name = name
            for collection in key.users_collection:
                collection.objects.link(ob)
        data = ob.data
        data.energy = fill_power(spec)
        data.color = colour
        data.shape = "SQUARE"
        data.size = max(spec.tiles) * standard.FILL_SIZE
        for owner in (data, getattr(data, "cycles", None)):
            for attr in ("use_shadow", "cast_shadow"):
                if owner is not None and hasattr(owner, attr):
                    setattr(owner, attr, False)
        a = radians(azimuth)
        ob.location = (radius * cos(a), radius * sin(a), height)
        ob.rotation_mode = "QUATERNION"
        ob.rotation_quaternion = (-mathutils.Vector(ob.location)).to_track_quat("-Z", "Y")
    if subjects is None:
        subjects = [ob for ob in rig.subject_objects() if ob.type == "MESH"]
    tree = grade.build(scene, subjects, values={**(values or {}), "Exposure": exposure},
                       distance=distance, **geometry)
    scene.cycles.filter_width = FILTER_WIDTH
    return tree


# The hue-preserving body grade: the AO stage's contact darkening and the finish's 0.05 sharpen,
# every normal-, position- and depth-mask stage off, saturation neutral. The owner locked it as
# `standard_ao_tuned` on 2026-12-11 (D14-final: A) from the Round 2 trial of three accepted
# buildings (4x4 to 7x7, Standard view, 0.35 m occlusion;
# store:_workspace/evidence/forge-d14b-compositor-trial-r2/metrics.json). Round 1's 0.7 and
# 0.4 stops (store:_workspace/evidence/forge-d14b-compositor-trial/) read too dark in the
# crevices. At 0.55 and 0.15 stops the ungraded p5 of 14 to 31 fell to 4 to 19, the median held
# at 0.91 to 1.00 of the ungraded render's, and saturation moved by 0.01 at most.
BODY_AO_PRESET: dict[str, float] = {
    "AO Strength": 0.55,
    "Side Overlay": 0.0,
    "Side Darken": 0.0,
    "Grey Darken": 0.0,
    "Height Dodge": 0.0,
    "Edge": 0.0,
    "Light A": 0.0,
    "Light B": 0.0,
    "Sharpen": 0.05,
    "Saturation": 1.0,
    "Exposure": 0.15,
}
# The grade stages that move hue or value by a mask rather than by the AO pass; the preset
# holds each at 0.
HUE_SHIFTING = ("Side Overlay", "Side Darken", "Grey Darken", "Height Dodge", "Edge",
                "Light A", "Light B")
BODY_AO_DISTANCE = 0.35


def body_ao(scene, subjects=None, *, distance: float = BODY_AO_DISTANCE,
            values: dict | None = None):
    """Grade `scene`'s body with `BODY_AO_PRESET` under the lights it has. Returns the grade's tree.

    Unlike `chamber` it adds, moves and re-powers no light, so the standard rig's sun, fill and
    world light the body as they do ungraded. `subjects` are the graded meshes, every non-rig mesh
    when None. `distance` is the world occlusion distance in metres, always set, never Blender's
    10 m. `values` override preset inputs.
    """
    if distance is None:
        raise ValueError("body_ao needs an occlusion distance in metres")
    if subjects is None:
        subjects = [ob for ob in rig.subject_objects() if ob.type == "MESH"]
    return grade.build(scene, subjects, values={**BODY_AO_PRESET, **(values or {})},
                       distance=distance)

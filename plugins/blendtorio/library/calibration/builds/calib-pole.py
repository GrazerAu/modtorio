"""Calibration target for the sun: a square column of exactly known height.

Not mod art. Vanilla states its sun as numbers in the electric poles' wire
connection points: each wire end and its shadow are the same point, and
`scripts/calibrate.py` reads their angle and reach from the game's data. A
vertical caster is what those numbers describe: the shadow's long axis is the
light's screen direction, and its reach over the caster's screen height is
fixed by the shadow elevation alone.

The column is a tile wide, not pole-thin. The 6-degree sun disc leaves a thin
caster no umbra a tile or so out, so a pole's shadow fades out before its tip
and the tip cannot be measured. A tile-wide top keeps a full umbra past the
tip at this height, so the half-alpha edge is the geometric edge.
"""

from __future__ import annotations

from forge.contract import EntitySpec, Margins, Projection

RADIUS = 0.5   # half the column's width
HEIGHT = 4.0

SPEC = EntitySpec(
    id="calib-pole",
    mod="__forge-calibration__",
    tiles=(1, 1),
    model_height=HEIGHT,
    frames=1,
    passes=("base", "shadow"),
    margins=Margins(left=0.5, right=0.5, top=0.5, bottom=0.5),
    projection=Projection(tilt_deg=45.0),
)


def build(spec: EntitySpec) -> None:
    import bpy

    from forge.bl import bm

    pole = bm.box(2 * RADIUS, 2 * RADIUS, HEIGHT, centre=(0.0, 0.0, 0.0),
                  name="CalibPole")
    bm.shade_auto(pole, 32.0)
    mat = bpy.data.materials.new("CalibGrey")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.55, 0.56, 0.58, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.45
    bm.set_material(pole, mat)

"""Calibration target: a cylinder of exactly known size.

Not mod art. This exists so the projection can be checked with a ruler instead
of an opinion.

A cylinder's lid is a circle lying flat on the ground, so in the render it must
come back as an ellipse whose minor:major ratio equals cos(tilt) precisely.
scripts/calibrate.ps1 measures that ratio off the rendered PNG and compares it
to both the contract's own value and the 0.73 measured off vanilla's
storage-tank sprite.

Known dimensions, in tiles:
    radius 1.0  ->  lid major axis must render at 2.0 * ppt px
    height 1.0  ->  content height must be (2.0 + 1.0) * cos(tilt) * ppt px
"""

from __future__ import annotations

from forge.contract import EntitySpec, Margins, Projection

RADIUS = 1.0
HEIGHT = 1.0

SPEC = EntitySpec(
    id="calib-tank",
    mod="__forge-calibration__",
    tiles=(2, 2),
    model_height=HEIGHT,
    frames=1,
    passes=("base", "shadow"),
    margins=Margins(left=1.0, right=1.0, top=1.0, bottom=1.0),
    projection=Projection(tilt_deg=45.0),
)


def build(spec: EntitySpec) -> None:
    import bpy

    from forge.bl import bm

    body = bm.cylinder(RADIUS, HEIGHT, segments=96, name="CalibBody")
    bm.shade_auto(body, 32.0)

    # A raised rim makes the lid ellipse unambiguous to measure -- a plain flat
    # top can blend into the body under a single light.
    rim = bm.tube(RADIUS * 1.02, RADIUS * 0.88, 0.06, z=HEIGHT, segments=96,
                  name="CalibRim")
    bm.shade_auto(rim, 32.0)

    mat = bpy.data.materials.new("CalibGrey")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.55, 0.56, 0.58, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.45
    bsdf.inputs["Metallic"].default_value = 0.0
    for ob in (body, rim):
        bm.set_material(ob, mat)

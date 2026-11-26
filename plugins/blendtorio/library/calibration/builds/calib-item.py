"""Calibration target for the item render class: a cube and a cylinder of exactly known size.

Not mod art. `python scripts/forge.py render calib-item --stage item` renders both through the
`item` camera profile and packs their strips (`forge.item`). The acceptance it proves:

* each strip's subject box on the 64 px mip is centred within half a pixel;
* the icon's long axis there is 62 px within the `item-fit` tolerance;
* the mips sit at x 0, 64, 96 and 112 of the 120x64 strip.

Two poses, each its own collection, so the pose rule is exercised too: the icon shows the cube
alone and the picture the cylinder alone, turned 30 degrees. Their sizes are round numbers so a
framing fault reads as a wrong number: the cube is 0.5 m on a side, the cylinder 0.4 m across and
0.6 m tall.
"""

from __future__ import annotations

from forge.item import ItemSpec, Pose

CUBE = 0.5
CYLINDER_RADIUS = 0.2
CYLINDER_HEIGHT = 0.6

ITEM = ItemSpec(
    id="calib-item",
    mod="forge-calibration",
    icon=Pose(yaw_deg=0.0, collection="cube"),
    pictures=(Pose(yaw_deg=30.0, collection="cylinder"),),
)


def build_item(ispec: ItemSpec) -> None:
    """Both solids, each in its own collection, on the ground at the origin."""
    import bpy

    from forge.bl import bm

    grey = bpy.data.materials.new("CalibItemGrey")
    grey.use_nodes = True
    bsdf = grey.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.55, 0.56, 0.58, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.45
    cube = bm.box(CUBE, CUBE, CUBE, name="CalibItemCube", collection="cube")
    cylinder = bm.cylinder(CYLINDER_RADIUS, CYLINDER_HEIGHT, segments=48,
                           name="CalibItemCylinder", collection="cylinder")
    for ob in (cube, cylinder):
        bm.shade_auto(ob, 32.0)
        bm.set_material(ob, grey)

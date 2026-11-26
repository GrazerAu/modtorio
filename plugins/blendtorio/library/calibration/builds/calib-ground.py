"""Calibration target for the ground: a flat 3x3 checkerboard of whole tiles.

Not mod art. Each tile of the footprint is a 1 x 1 slab 0.02 tiles thick, in two alternating
greys, so the render shows exactly where the camera puts each tile of ground. Loaded in game with
`forge diag mod-load --build calib-ground --grid`, it sits on the game's own one-tile checkerboard
with the footprint outlined, which measures the camera's ground projection against the engine's
tile grid with a ruler: the slab's width against the footprint's width, its depth against the
footprint's depth, and its front edge against the footprint's south edge.

Known dimensions, in tiles: 3 wide and 3 deep at z = 0. The contract maps the slab to
`3 * ppt` px wide and `3 * cos(tilt) * ppt` px deep, its front edge registered on the
footprint's south edge (`forge/contract.py`, Registration).
"""

from __future__ import annotations

from forge.contract import EntitySpec, Margins, Projection

TILES = 3
THICKNESS = 0.02

SPEC = EntitySpec(
    id="calib-ground",
    mod="__forge-calibration__",
    tiles=(TILES, TILES),
    model_height=THICKNESS,
    frames=1,
    passes=("base", "shadow"),
    margins=Margins(left=0.5, right=0.5, top=0.5, bottom=0.5),
    projection=Projection(tilt_deg=45.0),
)


def build(spec: EntitySpec) -> None:
    import bpy

    from forge.bl import bm

    greys = []
    for name, value in (("CalibLight", 0.62), ("CalibDark", 0.18)):
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = (value, value, value, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.6
        greys.append(mat)
    half = TILES / 2.0
    for i in range(TILES):
        for j in range(TILES):
            cx, cy = -half + i + 0.5, -half + j + 0.5
            tile = bm.box(1.0, 1.0, THICKNESS, centre=(cx, cy, 0.0), name=f"CalibTile_{i}_{j}")
            bm.set_material(tile, greys[(i + j) % 2])

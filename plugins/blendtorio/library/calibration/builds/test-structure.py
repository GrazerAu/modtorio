"""test-structure -- a fixture that proves the structure pipeline. NOT ART.

This build exists to exercise `forge.structure`, `forge.bl.structure_render` and
`forge.sheet.pack_structure` end to end without spending a design brief or an
entity's worth of GPU. It is deliberately three boxes: a pier on each bank and a
lintel spanning the channel between them, i.e. the smallest thing that can be
wrong in the way a real gatehouse would be wrong -- a pier standing in the water,
a model that overruns its fixed frame, an entry piece packed into the exit row.

**It must never ship.** Real structure art needs an approved
brief first (`skills/forge/CORPUS.md § Stage 0`), and the contract facts an
underground-belt or splitter brief carries live in
`skills/forge/references/class-belts-structures.md`.

What it demonstrates, and each is a rule a real build inherits
--------------------------------------------------------------
* **The model turns, the rig does not.** Geometry is authored facing NORTH and
  the objects are rotated by `structure.yaw_for(direction)`. Rotating the
  objects (not the rig) carries Object-coordinate materials round with them, so
  all four facings are one casting under one fixed sun.
* **The frame is fixed and the model is asserted into it.** Nothing here fits a
  frame to the geometry; `--stage structure-geometry` fails if the content
  leaves the declared cell.
* **The water aperture is a gate, not a hope.** The piers' spans are handed to
  `structure.aperture_intrusions` in canonical coordinates, so a pier moved into
  the channel fails before a pixel is rendered. The lintel crosses the aperture
  and is legal, because it does so above the clear band.
* **Entry and exit are one model, two parameters.** `direction_in*` mirrors the
  canonical geometry about the across-flow axis and flips the marker block that
  stands in for a flow chevron -- never a second model.
"""

from __future__ import annotations

from math import radians

from forge.contract import EntitySpec, Margins, Projection
from forge.structure import (
    StructureSpec,
    aperture_intrusions,
    yaw_for,
)

# `bpy`, `bmesh` and everything under `forge.bl` are imported *inside* the
# functions that need them, never at module scope: system Python has none of
# them and still has to import this module to read STRUCTURE (the packer, the
# tests).

# --------------------------------------------------------------------------
# The spec
# --------------------------------------------------------------------------

# Vanilla's underground-belt structure cell is 192x192 px at scale 0.5, which is
# 192/64 = 3.0 tiles of camera plane; at the standard 64 px/tile the cell is the
# same 192 px and the sheet 768x768. Derivation and evidence:
# `references/class-belts-structures.md`. Nothing here is measured off a render.
FRAME_TILES = (3.0, 3.0)

STRUCTURE = StructureSpec(
    id="test-structure",
    kind="sprite4way",
    frames=1,
    frame_tiles=FRAME_TILES,
    lanes=(0.0,),
    aperture_half=0.400,
    aperture_z=-0.200,
    aperture_top=0.100,
    mod="__forge-calibration__",
)

# The rig's spec. Only the sun, fill, ground and render settings are taken from
# it -- the camera and the resolution come from STRUCTURE, which is the whole
# reason the structure path exists.
SPEC = EntitySpec(
    id="test-structure",
    tiles=(1, 1),
    model_height=0.50,
    passes=("base", "shadow"),
    margins=Margins(left=0.5, right=0.5, top=0.5, bottom=0.3),
    projection=Projection(),
    mod="__forge-calibration__",
)

# --------------------------------------------------------------------------
# The massing, in canonical (north-facing) coordinates: the channel runs along
# y, so across-flow is x and the aperture is the band |x| <= 0.400.
# --------------------------------------------------------------------------

PIER_INNER = 0.420        # outboard of the aperture, with 0.02 t of daylight
PIER_OUTER = 0.620
PIER_HEIGHT = 0.360
PIER_DEPTH = 0.900        # along flow

LINTEL_Z = 0.360          # sits on the piers
LINTEL_H = 0.140
LINTEL_DEPTH = 0.450      # only the closed half; the mouth stays open

MARK = 0.120              # the block standing in for a flow chevron


def _solids() -> tuple[tuple[str, float, float, float, float], ...]:
    """The massing as (name, u_min, u_max, z_min, z_max) in canonical tiles.

    Handed straight to `structure.aperture_intrusions`, so the gate reads the
    same numbers the geometry is built from -- there is no second table to drift.
    """
    return (
        ("pier_west", -PIER_OUTER, -PIER_INNER, 0.0, PIER_HEIGHT),
        ("pier_east", PIER_INNER, PIER_OUTER, 0.0, PIER_HEIGHT),
        ("lintel", -PIER_OUTER, PIER_OUTER, LINTEL_Z, LINTEL_Z + LINTEL_H),
    )


def _materials():
    from forge.bl import mat

    return (mat.stone_brick("TestStructureBrick", scale=7.0),
            mat.timber("TestStructureTimber"))


def build_structure(sspec: StructureSpec, direction: str, variant: str) -> None:
    """The art for one cell of the structure sheet.

    Signature is the contract `forge.bl.structure_render.render_set` calls; a
    real build implements exactly this.
    """
    from forge.bl import bm

    problems_ = aperture_intrusions(sspec, _solids())
    if problems_:
        raise SystemExit("[test-structure] the massing stands in the water:\n  "
                         + "\n  ".join(problems_))

    brick, timber = _materials()

    # `direction_in*` is the same gatehouse mirrored about the across-flow axis,
    # with the flow marker reversed -- one model, two parameters.
    mirror = -1.0 if variant.startswith("direction_in") else 1.0

    parts = []
    for name, u0, u1 in (("PierWest", -PIER_OUTER, -PIER_INNER),
                         ("PierEast", PIER_INNER, PIER_OUTER)):
        ob = bm.box(u1 - u0, PIER_DEPTH, PIER_HEIGHT,
                    centre=((u0 + u1) / 2.0, 0.0, 0.0),
                    name=name, collection="Structure", bevel=0.012)
        bm.set_material(ob, brick)
        parts.append(ob)

    lintel = bm.box(
        2 * PIER_OUTER, LINTEL_DEPTH, LINTEL_H,
        centre=(0.0, mirror * (PIER_DEPTH / 2.0 - LINTEL_DEPTH / 2.0), LINTEL_Z),
        name="Lintel", collection="Structure", bevel=0.010)
    bm.set_material(lintel, timber)
    parts.append(lintel)

    # The flow marker: a small block on the lintel, offset toward the mouth on
    # an `out` cell and away from it on an `in` cell. It is what makes a
    # mirrored variant visibly different in the packed sheet.
    marker = bm.box(
        MARK, MARK, 0.05,
        centre=(0.0, mirror * -0.15, LINTEL_Z + LINTEL_H),
        name="FlowMark", collection="Structure", bevel=0.006)
    bm.set_material(marker, timber)
    parts.append(marker)

    yaw = radians(yaw_for(direction))
    for ob in parts:
        bm.shade_auto(ob, 34.0)
        # The OBJECT turns, never the rig: Object-coordinate materials rotate
        # with it, so every facing is the same casting under the same sun.
        ob.rotation_mode = "XYZ"
        ob.rotation_euler = (0.0, 0.0, yaw)

    _assert_cell(sspec, direction, variant, parts)


def _assert_cell(sspec, direction, variant, parts) -> None:
    """Placement asserts, beside the geometry, against feature EDGES.

    Runs at `--stage structure-geometry` with no GPU spent.
    """
    from math import cos, sin

    import mathutils

    names = {ob.name for ob in parts}
    assert names == {"PierWest", "PierEast", "Lintel", "FlowMark"}, names

    yaw = radians(yaw_for(direction))
    ca, sa = cos(yaw), sin(yaw)

    def world_span(ob):
        m = ob.matrix_world
        pts = [m @ mathutils.Vector(c) for c in ob.bound_box]
        return (min(p.x for p in pts), max(p.x for p in pts),
                min(p.y for p in pts), max(p.y for p in pts),
                min(p.z for p in pts), max(p.z for p in pts))

    # Across-flow in world space is the canonical x turned by the yaw. On an
    # east/west facing that is world y, which is exactly the swap this assert
    # exists to catch.
    across = mathutils.Vector((ca, sa, 0.0))
    for ob in parts:
        if not ob.name.startswith("Pier"):
            continue
        m = ob.matrix_world
        us = [(m @ mathutils.Vector(c)) @ across for c in ob.bound_box]
        assert min(abs(u) for u in us) >= sspec.aperture_half - 1e-6, (
            f"{ob.name} at {direction}: reaches {min(abs(u) for u in us):+.4f} "
            f"across flow, inside the {sspec.aperture_half} aperture")

    _, _, _, _, z0, z1 = world_span(
        next(ob for ob in parts if ob.name == "Lintel"))
    assert z0 >= sspec.aperture_top, (
        f"lintel underside at {z0:+.4f} is inside the clear band "
        f"(top {sspec.aperture_top})")
    assert z1 <= SPEC.model_height + 1e-6, (
        f"lintel top {z1:+.4f} above the declared model_height "
        f"{SPEC.model_height}")


def build(spec: EntitySpec) -> None:
    """The ordinary building path, so `--stage geometry`/`preview` still work.

    Draws the canonical north-facing exit piece. Nothing ships from here.
    """
    build_structure(STRUCTURE, "north", "direction_out")

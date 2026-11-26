"""PLACEHOLDER -- a solid that proves the `rotated` render class. NOT ART.

This build exists to exercise `forge.rotated`, `forge.bl.rotated_render` and
`forge.sheet.pack_rotated` end to end without spending any of the hull geometry
a reed boat's brief (s9 stage 2) owned. It is deliberately three boxes,
and it must never ship: real vehicle art needs its brief's stages in order, and
stage 1 is explicitly "no geometry".

It stands in at the skiff's declared size -- 1.8 x 5.0 tiles, floor -0.12,
crown 1.0 -- so the numbers `--stage rotated-geometry` prints are the numbers
the real hull will be framed by, and the 256-yaw page split is proved at the
size that has to survive it.

What it demonstrates, and each is a rule the real build inherits
---------------------------------------------------------------
* **The model is authored facing NORTH and nothing else.** The sweep turns it;
  the build never sees a yaw. Compare `library/calibration/builds/test-structure.py`, which does see
  a direction, because a structure's entry and exit are genuinely different
  models and a vehicle's 256 headings are one model.
* **The model lives inside the declared hull box.** `--stage rotated-geometry`
  fails if it does not, because one envelope frame serves every yaw and an
  overrun clips at some headings and not others.
* **The build declares; it does not tune.** No `scale`, no `shift`, no camera:
  the envelope and its centre are `forge.rotated`'s in closed form.
* **The prow marker is asymmetric on purpose.** A symmetric solid sweeps
  through 256 yaws looking identical at 0 and 180, so a sign error in the
  direction order would be invisible. The wedge at +y makes yaw 0 point up the
  screen and yaw index N/4 point right, which is what "clockwise from north"
  has to look like on the contact sheet.
"""

from __future__ import annotations

from forge.contract import EntitySpec, Margins, Projection
from forge.rotated import RotatedSpec

# The ordinary building spec, present only so the shared rig -- sun, fill,
# ground, render settings -- has the footprint and height it reads. The rotated
# path never frames from it.
SPEC = EntitySpec(
    id="proto-rotated-solid",
    mod="__forge-calibration__",
    tiles=(2, 5),
    model_height=1.0,
    frames=1,
    passes=("base", "shadow"),
    margins=Margins(left=0.5, right=0.5, top=0.5, bottom=0.5),
    projection=Projection(tilt_deg=45.0),
)

ROTATED = RotatedSpec(
    id="proto-rotated-solid",
    mod="__forge-calibration__",
    hull_tiles=(1.8, 5.0),
    model_height=1.0,
    model_floor=-0.12,
    projection=Projection(tilt_deg=45.0),
)

# Inside the declared box on every axis, with room for the bevel: the box is the
# contract, and geometry that fills it exactly leaves nothing for the rounding.
HULL_W, HULL_D = 1.60, 4.60
HULL_Z0, HULL_H = -0.10, 0.55
PROW_W, PROW_D, PROW_H = 0.40, 0.60, 0.95
MAST_W, MAST_D, MAST_H = 0.24, 0.24, 0.50


def build(spec: EntitySpec) -> None:
    """The building-class builder. One call, so the ordinary stages work.

    The rotated stages call `build_rotated`; this is here because the module
    declares an `EntitySpec` too, and a class declared without its builder is a
    render-class gate failure.
    """
    build_rotated(ROTATED)


def build_rotated(rspec: RotatedSpec) -> None:
    """The placeholder solid, authored facing north. No yaw anywhere."""
    from forge.bl import bm, mat

    body = mat.stone_brick("ProtoRotatedBody", base_color=(0.42, 0.36, 0.20, 1.0))
    accent = mat.stone_brick("ProtoRotatedAccent", base_color=(0.24, 0.16, 0.09, 1.0))

    hull = bm.box(HULL_W, HULL_D, HULL_H, centre=(0.0, 0.0, HULL_Z0),
                  name="ProtoHull", bevel=0.04)
    bm.set_material(hull, body)

    # +y is north, so the wedge is the bow and yaw 0 points it up the screen.
    prow = bm.box(PROW_W, PROW_D, PROW_H,
                  centre=(0.0, (HULL_D - PROW_D) / 2.0, HULL_Z0),
                  name="ProtoProw", bevel=0.03)
    bm.set_material(prow, accent)

    # Off-centre in x as well, so a mirrored sweep is distinguishable from a
    # reversed one -- the two failures a symmetric marker cannot tell apart.
    mast = bm.box(MAST_W, MAST_D, MAST_H, centre=(0.45, -1.10, HULL_Z0 + HULL_H),
                  name="ProtoMast", bevel=0.02)
    bm.set_material(mast, accent)

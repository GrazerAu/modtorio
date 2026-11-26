"""Where the key light comes from: its direction, its disc, and the record of both
that a render keeps.

Pure Python. No bpy, no PIL. Same rule as `forge.contract`, `forge.belt`,
`forge.structure` and `forge.rotated`: both interpreters import it, so nothing
here may grow a dependency.

Why the direction lives here and the rest of the rig does not
------------------------------------------------------------
`forge.bl.rig` still owns everything about how the sun *looks* -- strength,
colour, the fill and the ambient gradient. Those are Blender-side and only
Blender ever asks for them.

The direction and the disc are different, because they are geometry. Where a
shadow lands on the ground is a closed-form function of elevation, azimuth and
the caster's height, and `forge.rotated` has to size a shadow frame from it in
system Python, with no bpy in the process. Two copies of these numbers is
exactly the drift the corpus forbids, so there is one copy and it is here.

Where the numbers come from
---------------------------
`skills/forge/references/projection-sun.md` states the standard these values
implement, the vanilla measurement they agree with, the sun stamp a render
records and how `scripts/calibrate.py` re-derives them. The numbers are not
restated here.
"""

from __future__ import annotations

import json
import os
from math import asin, atan2, cos, degrees, isfinite, radians, sin, sqrt, tan

# Degrees. Do not hand-tune: change them, then re-run scripts/calibrate.py and
# show the numbers.
#
# These are the ONLY copy. `forge.bl.rig` reads them to point the lamp and
# `forge.rotated` reads them to size a shadow frame, both at call time, so a
# calibration override moves the rendered shadow and the derived envelope
# together. A second copy anywhere -- including a convenience re-export -- is
# how those two silently disagree.
SUN_ELEVATION = 51.0
# The user's standard: light from due west, shadows due east with no north or
# south component. projection-sun.md; changing it needs the user's ruling.
SUN_AZIMUTH = 0.0

# Elevation of the light that casts the shadow pass. An asset's
# `shadow_sun_elevation_deg` replaces this one and leaves the body at SUN_ELEVATION.
SHADOW_ELEVATION = 51.0

# Angular diameter of the key on the body, in degrees. The body and the cast
# shadow share the sharp disc: the user ruled out the soft 6-degree body key
# (projection-sun.md).
#
# The discs live here, with elevation and azimuth, for the same reason they do:
# they are geometry, not look. A disc does not cast a hard edge, it casts a
# gradient whose width grows with how far the light travels -- so a frame sized
# to the hard-shadow envelope alone clips a faint fringe on every side.
# `forge.bl.rig` reads them to set the lamp and `forge.contract` reads the
# shadow disc to size a shadow frame; the strength, colour and fill stay with
# the rig, because nothing but Blender ever asks for those.
SUN_ANGLE = 1.0

# Angular diameter of the key while it casts the shadow pass, in degrees. The
# cast shadow is matched to vanilla's sheets, whose edges fall off within a few
# pixels: at 64 px per tile the storage tank's falls 90-to-10% in 3 px and the
# oil refinery's tall stacks in 4 to 11. A 6-degree disc gave the 5x5 kettle 24
# (control workspace docs/evidence/mixer-liquor-sim-2026-10-18). `penumbra` and
# the shadow frame use this one; the body uses SUN_ANGLE.
SHADOW_SUN_ANGLE = 1.0


def override(elevation_deg: float | None = None,
             azimuth_deg: float | None = None,
             shadow_elevation_deg: float | None = None) -> None:
    """Repoint the sun for this process. The ONE entry point for `--sun-*`.

    `scripts/calibrate.py` sweeps the sun to re-derive the calibration, and the
    sweep is only meaningful if everything downstream moves with it. Rebinding
    the module globals here means the lamp `rig.sun()` builds and the shadow
    envelope `rotated.shadow_envelope()` derives are always the same sun -- a
    render whose shadow lands outside its own derived frame is not a diagnostic,
    it is a broken measurement.
    """
    global SUN_ELEVATION, SUN_AZIMUTH, SHADOW_ELEVATION
    if elevation_deg is not None:
        SUN_ELEVATION = elevation_deg
    if azimuth_deg is not None:
        SUN_AZIMUTH = azimuth_deg
    if shadow_elevation_deg is not None:
        SHADOW_ELEVATION = shadow_elevation_deg


def travel(elevation_deg: float | None = None,
           azimuth_deg: float | None = None) -> tuple[float, float, float]:
    """Unit vector the light travels along, in world space.

    The same vector `forge.bl.rig.sun` points the lamp down, written once here
    so the pure side and the Blender side cannot disagree about which way the
    shadow falls.
    """
    e = radians(SUN_ELEVATION if elevation_deg is None else elevation_deg)
    a = radians(SUN_AZIMUTH if azimuth_deg is None else azimuth_deg)
    return (cos(a) * cos(e), sin(a) * cos(e), -sin(e))


def resolve_shadow_elevation(elevation_deg: float | None) -> float:
    """Resolve an asset's shadow-only elevation without changing the body sun."""
    if elevation_deg is None:
        return SHADOW_ELEVATION
    if (isinstance(elevation_deg, bool) or not isinstance(elevation_deg, (int, float))
            or not isfinite(elevation_deg) or not SHADOW_SUN_ANGLE / 2 < elevation_deg <= 90):
        raise ValueError("shadow sun elevation must be finite, above the sun-disc horizon and at most 90 degrees")
    return float(elevation_deg)


def ground_offset(height_tiles: float,
                  elevation_deg: float | None = None,
                  azimuth_deg: float | None = None) -> tuple[float, float]:
    """Where a point `height_tiles` above the ground casts its shadow, in tiles.

    Ground displacement `(dx, dy)` from the point's own footprint position. The
    light travels `(cos a cos e, sin a cos e, -sin e)`, so reaching z = 0 from
    height h takes h/sin(e) of travel, of which the horizontal part is
    h/tan(e) in the azimuth direction.

    Together with `penumbra` this is the whole of what a shadow frame needs: the
    shadow of a solid is the footprint swept along this vector, so its extent is
    the footprint's extent widened by `(dx, dy)` and then by the soft edge.
    """
    e = radians(SHADOW_ELEVATION if elevation_deg is None else elevation_deg)
    a = radians(SUN_AZIMUTH if azimuth_deg is None else azimuth_deg)
    reach = height_tiles / tan(e)
    return (reach * cos(a), reach * sin(a))


def penumbra(height_tiles: float,
             elevation_deg: float | None = None,
             angle_deg: float | None = None) -> float:
    """Conservative ground-plane radius of the sun's soft edge, in tiles.

    The key casts at angular diameter `SHADOW_SUN_ANGLE`, not a point, so a shadow
    edge is a gradient rather than a line. The furthest ray is lower than the
    centre ray by half the angular diameter, so its reach is
    ``h/tan(e-t/2)`` rather than ``h/tan(e)``. That difference is larger than
    the perpendicular-cone approximation previously used here, especially for
    tall assets, and is used as an isotropic bound for the whole penumbra.

    It is ISOTROPIC. The blur widens the shadow in every direction, including
    back toward the sun, where the hard shadow never reaches -- so a frame sized
    to `ground_offset` alone clips a faint fringe on all four edges, not just
    the two the sun throws toward. Measured on the cone kiln before this term
    existed: max alpha 53 top, 38 bottom, 23 left, on a frame whose hard-shadow
    envelope was contained with a quarter tile to spare.
    """
    e = radians(SHADOW_ELEVATION if elevation_deg is None else elevation_deg)
    half = radians(SHADOW_SUN_ANGLE if angle_deg is None else angle_deg) / 2.0
    if e <= half:
        raise ValueError("sun disc reaches the horizon; shadow envelope is unbounded")
    return height_tiles * (1.0 / tan(e - half) - 1.0 / tan(e))


# A recorded sun matches when each value is within this many degrees. A lamp's
# world matrix is float32, which puts the angles derived from it about 1e-5 deg
# from the values that posed it; a real change to the sun is whole degrees.
STAMP_TOLERANCE = 1e-3

# Object name of the key lamp in a render scene (`forge.bl.rig.SUN`).
LAMP = "FORGE_Sun"

# The file a belt or structure pass directory keeps its stamp in. It holds `{"sun": <stamp>}`,
# the form of a pass record in `render-setup.json`, so `recorded_sun` reads both.
STAMP_FILE = "sun.json"


def pass_sun(pass_name: str, shadow_elevation_deg: float | None = None) -> dict:
    """The sun a pass must be lit by, in the form its stamp records.

    The shadow pass is cast at the shadow elevation, resolved with the asset's
    `shadow_sun_elevation_deg`, by the `SHADOW_SUN_ANGLE` disc. Every other pass is lit at the
    body elevation by the `SUN_ANGLE` disc.
    """
    shadow = pass_name == "shadow"
    elevation = resolve_shadow_elevation(shadow_elevation_deg) if shadow else SUN_ELEVATION
    return {"azimuth_deg": float(SUN_AZIMUTH), "elevation_deg": float(elevation),
            "angle_deg": float(SHADOW_SUN_ANGLE if shadow else SUN_ANGLE)}


def _record(value: float) -> float:
    return round(value, 4) + 0.0   # + 0.0 turns -0.0 into 0.0


def lamp_sun(matrix_world, angle_rad: float) -> dict:
    """The sun a lamp with this world matrix and disc lights a pass with.

    `matrix_world` is the lamp's 4x4 (or 3x3) rows. A sun lamp shines down its
    local -Z, so the light travels along minus the matrix's third column, the
    inverse of `travel`. Values are rounded to 1e-4 deg, inside
    `STAMP_TOLERANCE`, so the record reads as the numbers that posed the lamp.
    """
    x, y, z = (-float(matrix_world[row][2]) for row in range(3))
    length = sqrt(x * x + y * y + z * z)
    return {"azimuth_deg": _record(degrees(atan2(y, x))),
            "elevation_deg": _record(degrees(asin(max(-1.0, min(1.0, -z / length))))),
            "angle_deg": _record(degrees(angle_rad))}


def recorded_sun(pass_record):
    """The sun a pass record in `render-setup.json` shows, or None.

    A record written since the stamp holds `sun`. One written from 2026-10-05
    until then holds the lamp's `matrix_world` and `angle` under
    `lights.FORGE_Sun`, read after the same first frame, and `lamp_sun`
    recovers the same values from them. An older record shows no sun.
    """
    if not isinstance(pass_record, dict):
        return None
    if "sun" in pass_record:
        return pass_record["sun"]
    lights = pass_record.get("lights")
    lamp = lights.get(LAMP) if isinstance(lights, dict) else None
    try:
        return lamp_sun(lamp["matrix_world"], lamp["angle"])
    except (TypeError, KeyError, IndexError, ValueError, ZeroDivisionError):
        return None


def write_stamp(pass_dir: str, observed) -> None:
    """Write a pass directory's stamp: `observed` is the sun that lit the pass, or None."""
    with open(os.path.join(pass_dir, STAMP_FILE), "w", encoding="utf-8", newline="\n") as handle:
        json.dump({"sun": observed}, handle, indent=2, sort_keys=True)
        handle.write("\n")


def read_stamp(pass_dir: str):
    """The sun a pass directory's stamp records, or None when it records none."""
    try:
        with open(os.path.join(pass_dir, STAMP_FILE), encoding="utf-8") as handle:
            return recorded_sun(json.load(handle))
    except (OSError, ValueError):
        return None


def stamp_problems(recorded, pass_name: str,
                   shadow_elevation_deg: float | None = None) -> list[str]:
    """How a pass's recorded sun differs from this module's. Empty means current.

    `recorded` is the stamp a render wrote, or None when it wrote none. A pass
    with no stamp cannot show which sun lit it, so that is a problem too.
    """
    if not isinstance(recorded, dict):
        return ["no sun recorded"]
    problems = []
    for key, want in pass_sun(pass_name, shadow_elevation_deg).items():
        got = recorded.get(key)
        if isinstance(got, bool) or not isinstance(got, (int, float)) or not isfinite(got):
            problems.append(f"{key} {got!r}, forge/sun.py {want:g}")
            continue
        delta = got - want
        if key == "azimuth_deg":
            delta = (delta + 180.0) % 360.0 - 180.0
        if abs(delta) > STAMP_TOLERANCE:
            problems.append(f"{key} {got:g}, forge/sun.py {want:g}")
    return problems

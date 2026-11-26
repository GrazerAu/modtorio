"""The scene standard (BRIEF C2): what a render scene holds after `forge.bl.rig.apply`.

Pure Python. No bpy, no PIL, like `forge.contract` and `forge.sun`: system Python validates a
project's defaults and compares a recorded scene, and Blender reads the same values to build the
scene. `skills/forge/references/spec-scene.md` states the three tiers; the values are here.

Tiers
-----
invariant  camera projection and pose, frame, pixels per tile, pass set and output, holdouts,
           colour management. Derived from the build's contract or fixed here. Any difference
           fails and nothing overrides it.
default    sun, fill, world, ground and shadow catcher, compositing grade. `rig.apply` applies
           them. A project may set the keys in `PROJECT_KEYS` to other values (`defaults`).
pinned     an approved build's preserved lighting (`source_lighting="preserve"`) or compositor
           (`source_compositor_passes`). The pinned part replaces its defaults and still passes
           the preserved-lighting checks in `forge.bl.rig`.

`problems` compares a scene recorded by `forge.bl.standard.snapshot` with the standard.

Why the numbers moved here
--------------------------
The look values lived in `forge/bl/rig.py`, where only Blender could read them. A check that
compares a scene with them, and a project default that replaces one, both need them without bpy,
so this module is their one copy and the rig reads it at call time.
"""

from __future__ import annotations

from math import cos, isclose, radians, sin
from typing import Any, Mapping

from . import sun as sunmod
from .contract import SHADOW_FRAME_PAD, EntitySpec, TintPass, geometry
from .lights import CASTER_FOR, HOLDOUT_FOR, PASS_MEMBERSHIP, TINT, is_tint, pass_names

# ------------------------------------------------------------------------------- invariants

# The passes a scene renders. Each has its own route in `forge.bl.render`.
PASSES: tuple[str, ...] = ("base", "shadow", "mechanism", "glow", "tint", "smoke")


def known_pass(name: str) -> bool:
    """One of `PASSES`, or a further tint pass `tint-<label>`, which renders as `tint` does."""
    return name in PASSES or is_tint(name)

# The camera sits this far back along the view axis, inside these clip planes (tiles).
CAMERA_DISTANCE = 100.0
CLIP_START = 1.0
CLIP_END = 400.0

# Standard, not AgX. AgX is right for a beauty render; Factorio art is graded flat and contrasty
# so it survives being drawn at 32 px per tile. The look's name differs between Blender versions,
# so the first one Blender accepts is set.
VIEW_TRANSFORM = "Standard"
LOOKS: tuple[str, ...] = ("Medium High Contrast", "Standard - Medium High Contrast")
EXPOSURE = 0.30
GAMMA = 1.0
DISPLAY_DEVICE = "sRGB"

# What every pass writes: 8-bit RGBA PNG on a transparent film.
OUTPUT = {"film_transparent": True, "file_format": "PNG", "color_mode": "RGBA",
          "color_depth": "8"}

# Object properties that route an object through the passes.
PASS_TAGS: tuple[str, ...] = (PASS_MEMBERSHIP, HOLDOUT_FOR, CASTER_FOR)

RIG_PREFIX = "FORGE_"

# A float32 world matrix puts a posed value about 1e-6 from the number that posed it.
TOLERANCE = 1e-4

# ------------------------------------------------------------------------------ defaults

# The key carries the highlight end of the range. Vanilla sprites reach p95 luminance 185-203;
# dropping the fill to fix washed-out midtones also took the arris highlights down to 163, and
# without those bright rims the individual blocks stop separating. Key up, fill down: same
# midtones, more definition. Its direction and disc are geometry and live in `forge.sun`.
SUN_STRENGTH = 8.6
SUN_COLOR = (1.0, 0.930, 0.822)

# Measured against vanilla, not chosen by eye. Base sprites sample median luminance 60-79 and
# saturation 0.38-0.62; a first pass at these lights gave median 116 at saturation 0.275. A cool
# fill this strong lifts the midtones and desaturates warm stone together, and vanilla runs
# deeper darks (p5 of 5-18 against our 21), so the shadow side may go. Its size and position
# scale with the footprint's longer side.
FILL_STRENGTH = 78.0
FILL_COLOR = (0.72, 0.80, 0.96)
FILL_SIZE = 3.5
FILL_OFFSET = (1.6, -1.2, 1.0)

# The environment is a gradient, not a flat colour: a conductor has no diffuse lobe, so under a
# constant world every point of a curved metal surface shows the same value and its curvature
# vanishes. Cool sky overhead, a warmer band at the horizon, warm bounce off the ground below.
AMBIENT_STRENGTH = 0.78
AMBIENT_SKY = (0.400, 0.470, 0.620)
AMBIENT_HORIZON = (0.540, 0.480, 0.408)
AMBIENT_GROUND = (0.300, 0.212, 0.140)
AMBIENT_HORIZON_AT = 0.46
AMBIENT_RANGE = (-0.55, 0.55)

# The shadow catcher holds the sun's reach and soft edge plus this many tiles on every side.
GROUND_DEAD_BAND = 2.0

# The body grade's tunable inputs (`forge.bl.grade`), with the contributor's values.
GRADE_PARAMETERS: tuple[tuple[str, float], ...] = (
    ("AO Strength", 1.0),
    ("Side Overlay", 0.2),
    ("Side Darken", 0.45),
    ("Grey Darken", 0.25),
    ("Height Dodge", 0.5),
    ("Edge", 0.0),
    ("Light A", 1.0),
    ("Light B", 1.0),
    ("Sharpen", 0.05),
    ("Saturation", 1.1),
    ("Exposure", 0.0),
)

# The default keys a project may set. The sun's direction and disc are defaults too, but
# `forge.sun` owns them: the contract sizes every shadow frame and the packer checks every sun
# stamp against them, so a project value would clip its shadows and fail its packs.
PROJECT_KEYS: dict[str, str] = {
    "sun_strength": "number",
    "sun_color": "rgb",
    "fill_strength": "number",
    "fill_color": "rgb",
    "ambient_strength": "number",
    "ambient_sky": "rgb",
    "ambient_horizon": "rgb",
    "ambient_ground": "rgb",
    "grade": "grade",
}

INVARIANT_KEYS = ("camera", "frame", "pixels_per_tile", "passes", "output", "holdouts",
                  "view_transform", "look", "exposure", "gamma", "display_device")


def engine_defaults() -> dict[str, Any]:
    """The defaults `rig.apply` applies when no project sets any."""
    return {
        "sun_strength": SUN_STRENGTH,
        "sun_color": SUN_COLOR,
        "fill_strength": FILL_STRENGTH,
        "fill_color": FILL_COLOR,
        "ambient_strength": AMBIENT_STRENGTH,
        "ambient_sky": AMBIENT_SKY,
        "ambient_horizon": AMBIENT_HORIZON,
        "ambient_ground": AMBIENT_GROUND,
        "grade": dict(GRADE_PARAMETERS),
    }


def _number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and value == value


def defaults(project: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The effective defaults: the engine's, with a project's values over them.

    Raises ValueError on an invariant, an unknown key or a malformed value, so a project can set
    a different default but never an invariant (BRIEF C2).
    """
    out = engine_defaults()
    for key, value in (project or {}).items():
        if key in INVARIANT_KEYS:
            raise ValueError(f"project defaults may not set {key!r}: it is a scene invariant")
        kind = PROJECT_KEYS.get(key)
        if kind is None:
            raise ValueError(f"unknown project scene default {key!r}; known: {sorted(PROJECT_KEYS)}")
        if kind == "number" and not (_number(value) and value >= 0):
            raise ValueError(f"project scene default {key!r} must be a number from 0")
        if kind == "rgb" and not (isinstance(value, (list, tuple)) and len(value) == 3
                                  and all(_number(v) and 0 <= v <= 1 for v in value)):
            raise ValueError(f"project scene default {key!r} must be three values from 0 to 1")
        if kind == "grade":
            names = dict(GRADE_PARAMETERS)
            if not isinstance(value, Mapping) or any(
                    name not in names or not _number(v) for name, v in value.items()):
                raise ValueError(f"project grade defaults must map grade inputs {sorted(names)} "
                                 "to numbers")
            out["grade"] = {**out["grade"], **value}
            continue
        out[key] = tuple(value) if kind == "rgb" else float(value)
    return out


# ------------------------------------------------------------------------------ expectation

def camera_pose(spec: EntitySpec, pass_name: str = "base") -> list[list[float]]:
    """The camera's world matrix for a pass: tilted about X, then placed on the frame centre.

    The same pose `forge.bl.rig.camera` builds at yaw 0.
    """
    g = geometry(spec, pass_name)
    t = radians(spec.projection.tilt_deg)
    view = (0.0, sin(t), -cos(t))
    up = (0.0, cos(t), sin(t))
    location = [-view[i] * CAMERA_DISTANCE + up[i] * g.v_centre + (g.u_centre if i == 0 else 0.0)
                for i in range(3)]
    return [[1.0, 0.0, 0.0, location[0]],
            [0.0, cos(t), -sin(t), location[1]],
            [0.0, sin(t), cos(t), location[2]],
            [0.0, 0.0, 0.0, 1.0]]


def fill_location(spec: EntitySpec) -> tuple[float, float, float]:
    m = max(spec.tiles)
    return tuple(m * k for k in FILL_OFFSET)


def ground_size(spec: EntitySpec) -> float:
    """Side of the square shadow catcher: the shadow frame's reach, soft edge and overhang pad,
    plus the dead band."""
    light = sunmod.of(spec)
    elevation = sunmod.resolve_shadow_elevation(spec.shadow_sun_elevation_deg, sun=light)
    dx, dy = sunmod.ground_offset(spec.model_height, elevation_deg=elevation, sun=light)
    blur = (sunmod.penumbra(spec.model_height, elevation_deg=elevation, sun=light)
            + SHADOW_FRAME_PAD)
    half_x = spec.tiles[0] / 2.0 + abs(dx) + blur
    half_y = spec.tiles[1] / 2.0 + abs(dy) + blur
    return 2.0 * max(half_x, half_y) + 2.0 * GROUND_DEAD_BAND


def pinned(spec: EntitySpec) -> dict[str, bool]:
    """Which parts of the scene the build pins: its lighting, its compositor or neither."""
    return {"lighting": spec.source_lighting == "preserve",
            "compositor": spec.source_compositor_passes is not None}


# ------------------------------------------------------------------------------ comparison

def _close(a, b, tol: float = TOLERANCE) -> bool:
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        return (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b)
                and all(_close(x, y, tol) for x, y in zip(a, b)))
    return _number(a) and _number(b) and isclose(a, b, rel_tol=0.0, abs_tol=tol)


def invariant_problems(observed: Mapping, spec: EntitySpec,
                       absent_passes: tuple[str, ...] = ()) -> list[str]:
    """Every invariant the recorded scene breaks, one line each."""
    g = geometry(spec)
    cam = observed.get("camera") or {}
    out = observed.get("render") or {}
    view = observed.get("view") or {}
    problems: list[str] = []

    def want(label, got, expected, close=False):
        same = _close(got, expected) if close else got == expected
        if not same:
            problems.append(f"invariant {label}: {got!r}, standard {expected!r}")

    want("camera.object", cam.get("name"), RIG_PREFIX + "Camera")
    want("camera.type", cam.get("type"), "ORTHO")
    want("camera.sensor_fit", cam.get("sensor_fit"), "HORIZONTAL")
    want("camera.ortho_scale", cam.get("ortho_scale"), g.ortho_scale, close=True)
    want("camera.shift", cam.get("shift"), [0.0, 0.0], close=True)
    want("camera.clip", cam.get("clip"), [CLIP_START, CLIP_END], close=True)
    want("camera.pose", cam.get("matrix_world"), camera_pose(spec), close=True)
    want("frame.resolution", out.get("resolution"), [g.res_x, g.res_y])
    want("frame.percentage", out.get("percentage"), 100)
    want("frame.pixel_aspect", out.get("pixel_aspect"), [1.0, 1.0], close=True)
    want("frame.border", out.get("use_border"), False)
    for key, value in OUTPUT.items():
        want(f"output.{key}", out.get(key), value)
    unknown = sorted(p for p in spec.passes if not known_pass(p))
    if unknown:
        problems.append(f"invariant passes: {unknown} have no render route; the set is {PASSES} "
                        "and tint-<label>")
    for item in observed.get("holdouts") or ():
        name = item.get("name")
        if item.get("is_holdout") and name.startswith(RIG_PREFIX):
            problems.append(f"invariant holdouts: rig object {name!r} is a holdout")
        elif item.get("is_holdout") and item.get("visible_shadow"):
            problems.append(f"invariant holdouts: holdout {name!r} casts a shadow")
        for tag, value in (item.get("tags") or {}).items():
            unknown = sorted(p for p in pass_names(value) if not known_pass(p))
            if unknown:
                problems.append(f"invariant holdouts: {name!r} {tag} names unknown passes "
                                f"{unknown}")
    problems += tint_member_problems(observed.get("holdouts") or (), spec, absent_passes)
    want("view_transform", view.get("view_transform"), VIEW_TRANSFORM)
    if view.get("look") not in LOOKS:
        problems.append(f"invariant look: {view.get('look')!r}, standard one of {LOOKS}")
    want("exposure", view.get("exposure"), EXPOSURE, close=True)
    want("gamma", view.get("gamma"), GAMMA, close=True)
    want("curve_mapping", view.get("use_curve_mapping"), False)
    want("display_device", view.get("display_device"), DISPLAY_DEVICE)
    return problems


def tint_member_problems(items, spec: EntitySpec,
                         absent_passes: tuple[str, ...] = ()) -> list[str]:
    """The scene's tint tags against the build's tint passes, from `observed["holdouts"]`.

    A tag naming a tint pass the build does not declare (`tint`, or a `TintPass` in `tints`)
    is a misspelling: its object leaves every pass that tag was meant to put it in. A build
    that renders `base` renders every tint pass its members name: a member of an unrendered
    one is hidden from every pass outside its `forge_passes` and drawn by none. A variant
    without `base`, such as the Stone Crusher's lamplight build of shadow and glow, renders a
    part of the scene and leaves the rest. A tint pass in `passes` that no object's
    `forge_passes` names renders nothing, and the wiring drops it, except in a view that
    declares it in `absent_passes`."""
    problems: list[str] = []
    declared = {TINT, *(t.name for t in spec.tints if isinstance(t, TintPass))}
    whole = "base" in spec.passes
    tagged: set[str] = set()
    for item in items:
        name, tags = item.get("name"), item.get("tags") or {}
        for tag, value in tags.items():
            undeclared = sorted(p for p in pass_names(value) if is_tint(p) and p not in declared)
            if undeclared:
                problems.append(f"invariant tints: {name!r} {tag} names {undeclared}, which the "
                                f"build does not declare; its tint passes are {sorted(declared)}")
        members = pass_names(tags.get(PASS_MEMBERSHIP))
        unrendered = sorted(p for p in members & declared if p not in spec.passes)
        if whole and unrendered:
            problems.append(f"invariant tints: {name!r} {PASS_MEMBERSHIP} names {unrendered}, "
                            "which the build does not render; add it to passes")
        tagged |= members
    for p in spec.passes:
        if is_tint(p) and p not in tagged and p not in absent_passes:
            problems.append(f"invariant tints: no object's {PASS_MEMBERSHIP} names {p!r}, so the "
                            "pass would render nothing and ship no layer")
    return problems


def lighting_contract_problems(observed: Mapping, spec: EntitySpec) -> list[str]:
    """Light geometry and caster rules that a preserved look cannot override."""
    problems: list[str] = []

    def want(label, got, expected):
        if not _close(got, expected):
            problems.append(f"default {label}: {got!r}, standard {expected!r}")

    sun = observed.get("sun") or {}
    fill = observed.get("fill") or {}
    if sun.get("type") != "SUN":
        problems.append(f"default sun: {sun.get('type')!r}, standard a SUN lamp named "
                        f"{sunmod.LAMP!r}")
    else:
        light = sunmod.of(spec)
        want("sun.direction", sun.get("direction"), list(sunmod.travel(sun=light)))
        want("sun.angle_deg", sun.get("angle_deg"), sunmod.body_angle(light))
    if fill.get("casts"):
        problems.append("default fill: casts a shadow; only the sun casts")
    if pinned(spec)["lighting"]:
        problems += [f"pinned lighting: {p}" for p in observed.get("preserved") or ()]
    return problems


def contract_problems(observed: Mapping, spec: EntitySpec,
                      absent_passes: tuple[str, ...] = ()) -> list[str]:
    """Production failures: projection, output and light geometry, independent of look."""
    return (invariant_problems(observed, spec, absent_passes)
            + lighting_contract_problems(observed, spec))


def default_problems(observed: Mapping, spec: EntitySpec,
                     effective: Mapping[str, Any] | None = None) -> list[str]:
    """Every default the recorded scene departs from, skipping what the build pins."""
    d = effective if effective is not None else engine_defaults()
    pins = pinned(spec)
    problems = lighting_contract_problems(observed, spec)

    def want(label, got, expected):
        if not _close(got, expected):
            problems.append(f"default {label}: {got!r}, standard {expected!r}")

    sun = observed.get("sun") or {}
    fill = observed.get("fill") or {}
    if fill.get("type") != "AREA":
        problems.append(f"default fill: {fill.get('type')!r}, standard an AREA lamp")
    if not pins["lighting"]:
        if sun.get("type") == "SUN":
            want("sun.strength", sun.get("energy"), d["sun_strength"])
            want("sun.color", sun.get("color"), list(d["sun_color"]))
        if fill.get("type") == "AREA":
            want("fill.strength", fill.get("energy"), d["fill_strength"])
            want("fill.color", fill.get("color"), list(d["fill_color"]))
            want("fill.size", fill.get("size"), max(spec.tiles) * FILL_SIZE)
            want("fill.location", fill.get("location"), list(fill_location(spec)))
        world = observed.get("world") or {}
        want("world.strength", world.get("strength"), d["ambient_strength"])
        want("world.ramp", world.get("ramp"),
             [[0.0, [*d["ambient_ground"], 1.0]], [AMBIENT_HORIZON_AT, [*d["ambient_horizon"], 1.0]],
              [1.0, [*d["ambient_sky"], 1.0]]])
        want("world.range", world.get("range"), list(AMBIENT_RANGE))
    ground = observed.get("ground") or {}
    if not ground.get("present"):
        problems.append(f"default ground: no {RIG_PREFIX}Ground shadow catcher")
    else:
        if not ground.get("is_shadow_catcher") or ground.get("visible_diffuse") \
                or ground.get("visible_glossy"):
            problems.append("default ground: must be a shadow catcher unseen by diffuse and "
                            "glossy rays")
        want("ground.size", ground.get("size"), ground_size(spec))
        want("ground.location", ground.get("location"), [0.0, 0.0, 0.0])
    grade = observed.get("grade")
    if grade is not None and not pins["compositor"]:
        for name, value in d["grade"].items():
            want(f"grade.{name}", grade.get(name), value)
    return problems


def problems(observed: Mapping, spec: EntitySpec,
             effective: Mapping[str, Any] | None = None,
             absent_passes: tuple[str, ...] = ()) -> list[str]:
    """Invariant and default problems of a recorded scene. Empty means standard. A view's
    `absent_passes` need no subject."""
    return (invariant_problems(observed, spec, absent_passes)
            + default_problems(observed, spec, effective))

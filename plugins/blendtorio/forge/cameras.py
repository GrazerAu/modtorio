"""Camera profiles: the named camera a build renders through, its tilt and its sun.

A profile is `<content>/cameras/<name>.toml`:

    name = "foundry-30"
    tilt_deg = 30.0            # from vertical; 0 < tilt < 90
    sun_elevation_deg = 60.2   # optional; lights the body and casts the shadow
    sun_angle_deg = 1.0        # optional; the disc's angular diameter
    note = "..."               # optional

The camera is orthographic, faces north with no yaw or roll, and its light comes from the west,
so a profile has no azimuth. One sun lights the body and casts the shadow. With no
`sun_elevation_deg` a profile keeps the shadow reach `vanilla-45`'s sun casts, in caster heights
on screen, `cot(elevation) / sin(tilt)`, rounded to a tenth of a degree.

The built-in `vanilla-45` is today's camera and the default. The built-in `item` (`ITEM`) is the
item render class's camera (`forge.item`): every `ItemSpec` renders through it, and no build,
project or file may choose it or replace it. Neither name can be a file. A project chooses its
profile in `<content>/<project>/style.json` as `"camera": "<name>"` and a build module may
override it with `CAMERA = "<name>"`. `forge.entities.load` resolves the camera by build id and
stores it on every spec the module declares (`stamp`), so `asdict` and `repr` of a spec carry it.

Design: `docs/design/inflight/camera-profiles/SPEC.md`. Until its phase 3 ships, Forge renders an
entity through `vanilla-45` only and an item through `item` (`require_renderable`).

Standard library only: Blender's bundled Python imports this too.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass, replace
import json
from math import atan, atan2, degrees, isfinite, radians, sin, tan
from pathlib import Path
import re
import tomllib

from . import paths
from . import sun as sunmod
from .sun import Sun

FOLDER = paths._CAMERAS
"""The content-root folder that holds the profiles; `forge.paths` scans no project there."""

BUILT_IN = "vanilla-45"
SPEC_DOC = "docs/design/inflight/camera-profiles/SPEC.md"
ITEM_DOC = "docs/design/inflight/item-render-class/BRIEF.md"
RESERVED = {
    BUILT_IN: "the built-in vanilla camera",
    "item": f"reserved for the item render class ({ITEM_DOC})",
}
"""Profile names no file may take, and why."""

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
KEYS = ("name", "tilt_deg", "sun_elevation_deg", "sun_angle_deg", "note")
TILT_TOLERANCE = 1e-6
"""Degrees within which a spec's tilt agrees with its profile's."""
DEFAULT_ANGLE = 1.0


@dataclass(frozen=True)
class Camera:
    """The camera a spec renders through: the profile's name, its tilt and its `Sun`."""

    name: str
    tilt_deg: float
    sun: Sun


@dataclass(frozen=True)
class Profile:
    """A resolved profile: its camera, its note, the file it came from (None when built in) and
    where each value came from, as `(key, source)` pairs."""

    camera: Camera
    note: str = ""
    path: Path | None = None
    sources: tuple[tuple[str, str], ...] = ()


class ProfileError(ValueError):
    """A profile that cannot be read, or a choice of one that cannot be honoured."""


VANILLA_45 = Profile(
    Camera(BUILT_IN, 45.0, sunmod.VANILLA),
    note="Vanilla's camera: orthographic, 45 degrees from vertical, the sun at 51 degrees from "
         "the west with a 1-degree disc.",
    sources=tuple((key, "built in") for key in KEYS[1:4]),
)

ITEM_NAME = "item"
ITEM = Profile(
    Camera(ITEM_NAME, 45.0, sunmod.VANILLA),
    note="The item render class's camera: orthographic, 45 degrees from vertical, the buildings' "
         "sun from the west. Every ItemSpec renders through it and nothing chooses it.",
    sources=tuple((key, "built in") for key in KEYS[1:4]),
)
"""The `item` profile (`forge.item`, design `docs/design/inflight/item-render-class/BRIEF.md`):
the entity contract's tilt, so a building's icon can share it later, and the same body light as
the buildings."""

REACH = 1.0 / tan(radians(VANILLA_45.camera.sun.elevation_deg)) / sin(radians(VANILLA_45.camera.tilt_deg))
"""The shadow reach `vanilla-45`'s sun casts, in caster heights on screen: about 1.145, vanilla's
1.15 measured (`skills/forge/references/render-projection.md`)."""


def reach(camera: Camera) -> float:
    """The shadow reach a camera's sun casts, in caster heights on screen."""
    return 1.0 / tan(radians(camera.sun.elevation_deg)) / sin(radians(camera.tilt_deg))


def default_elevation(tilt_deg: float) -> float:
    """The sun elevation that keeps `vanilla-45`'s reach at `tilt_deg`, to 0.1 degree: 51.0 at
    45 and 60.2 at 30."""
    return round(degrees(atan(1.0 / (REACH * sin(radians(tilt_deg))))), 1)


def _number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


def name_problem(name) -> str | None:
    """Why `name` cannot name a profile file, or None."""
    if not isinstance(name, str) or not NAME.match(name):
        return (f"camera profile name {name!r} is not lower-case words joined by hyphens, "
                "such as foundry-30")
    if name in RESERVED:
        return f"camera profile name {name!r} is {RESERVED[name]}; choose another name"
    return None


def values_problems(tilt_deg, sun_elevation_deg=None, sun_angle_deg=None) -> list[str]:
    """Why these values cannot make a profile. Empty means valid."""
    problems = []
    if not _number(tilt_deg) or not 0.0 < tilt_deg < 90.0:
        problems.append(f"tilt_deg {tilt_deg!r} must be a number above 0 and below 90 degrees "
                        "from vertical")
    angle = DEFAULT_ANGLE if sun_angle_deg is None else sun_angle_deg
    if not _number(angle) or not 0.0 < angle < 180.0:
        problems.append(f"sun_angle_deg {sun_angle_deg!r} must be a number above 0 degrees")
        angle = DEFAULT_ANGLE
    if sun_elevation_deg is not None and (not _number(sun_elevation_deg)
                                          or not angle / 2.0 < sun_elevation_deg <= 90.0):
        problems.append(f"sun_elevation_deg {sun_elevation_deg!r} must be a number above the "
                        f"sun disc's half angle ({angle / 2.0:g}) and at most 90 degrees")
    return problems


def parse(text: str, stem: str, path: Path | None = None) -> Profile:
    """The profile a TOML file named `<stem>.toml` holds. Raises ProfileError naming each
    problem."""
    where = paths.display(path) if path is not None else f"{stem}.toml"
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ProfileError(f"{where}: not TOML: {error}") from None
    problems = []
    unknown = sorted(set(data) - set(KEYS))
    for key in unknown:
        reason = ("the light always comes from the west, so a profile has no azimuth"
                  if "azimuth" in key else f"a profile holds only {', '.join(KEYS)}")
        problems.append(f"unknown key {key!r}: {reason}")
    if (problem := name_problem(stem)) is not None:
        problems.append(problem)
    if data.get("name") != stem:
        problems.append(f"name {data.get('name')!r} must be the file's name, {stem!r}")
    if "tilt_deg" not in data:
        problems.append("tilt_deg is required")
    else:
        problems += values_problems(data["tilt_deg"], data.get("sun_elevation_deg"),
                                    data.get("sun_angle_deg"))
    note = data.get("note", "")
    if not isinstance(note, str):
        problems.append("note must be a string")
    if problems:
        raise ProfileError(f"{where}: " + "; ".join(problems))
    tilt = float(data["tilt_deg"])
    sources = [("tilt_deg", where)]
    if "sun_elevation_deg" in data:
        elevation = float(data["sun_elevation_deg"])
        sources.append(("sun_elevation_deg", where))
    else:
        elevation = default_elevation(tilt)
        sources.append(("sun_elevation_deg", f"default: keeps vanilla-45's shadow reach of "
                                             f"{REACH:.3f} caster heights"))
    if "sun_angle_deg" in data:
        angle = float(data["sun_angle_deg"])
        sources.append(("sun_angle_deg", where))
    else:
        angle = DEFAULT_ANGLE
        sources.append(("sun_angle_deg", "default"))
    return Profile(Camera(stem, tilt, Sun(elevation, angle)), note=note, path=path,
                   sources=tuple(sources))


def folder() -> Path | None:
    """`<content>/cameras/`, or None when no content root is configured."""
    content = paths.content_root()
    return None if content is None else content / FOLDER


def files() -> dict[str, Path]:
    """Every profile file by its name (the file's stem)."""
    where = folder()
    if where is None or not where.is_dir():
        return {}
    return {path.stem: path for path in sorted(where.glob("*.toml"))}


def load(name: str) -> Profile:
    """The profile named `name`: the built-in, else its file. Raises ProfileError."""
    if name == BUILT_IN:
        return VANILLA_45
    if not isinstance(name, str):
        raise ProfileError(f"a camera profile is named by a string, not {name!r}")
    if name in RESERVED:
        raise ProfileError(f"camera profile {name!r} is {RESERVED[name]}, and no build or "
                           "project may choose it")
    path = files().get(name)
    if path is None:
        known = ", ".join([BUILT_IN, *files()])
        where = folder()
        raise ProfileError(f"no camera profile named {name!r}; profiles: {known}"
                           + ("" if where is None else f" (files in {paths.display(where)})"))
    return parse(path.read_text(encoding="utf-8"), name, path)


def parsed_files() -> dict[str, Profile | ProfileError]:
    """Every profile file by name, parsed; a file that does not parse, or that takes a reserved
    name, maps to its error."""
    found: dict[str, Profile | ProfileError] = {}
    for name, path in files().items():
        try:
            found[name] = parse(path.read_text(encoding="utf-8"), name, path)
        except (ProfileError, OSError) as error:
            found[name] = error if isinstance(error, ProfileError) else ProfileError(str(error))
    return found


def available() -> dict[str, Profile | ProfileError]:
    """Every profile by name, the built-in first and never replaced by a file."""
    found: dict[str, Profile | ProfileError] = {BUILT_IN: VANILLA_45}
    found.update({name: value for name, value in parsed_files().items() if name != BUILT_IN})
    return found


def project_choice(project_dir: Path | None) -> tuple[str | None, str]:
    """The profile a project's `style.json` names under `camera`, and where that was read.
    `(None, ...)` when the project names none. Raises ProfileError for an unreadable choice."""
    if project_dir is None:
        return None, "no project"
    profile = project_dir / "style.json"
    if not profile.is_file():
        return None, f"{paths.display(project_dir)} has no style.json"
    try:
        data = json.loads(profile.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ProfileError(f"{paths.display(profile)}: {error}") from None
    choice = data.get("camera") if isinstance(data, dict) else None
    if choice is None:
        return None, f"{paths.display(profile)} names no camera"
    if not isinstance(choice, str):
        raise ProfileError(f"{paths.display(profile)}: camera must be a profile name, "
                           f"not {choice!r}")
    return choice, paths.display(profile)


def resolve(build: str, module=None) -> tuple[Profile, str]:
    """The profile build `build` renders through and why: the module's `CAMERA`, then its
    project's `style.json` `camera`, then `vanilla-45`. Raises ProfileError."""
    from . import entities

    found = entities.find(build)
    choice = getattr(module, "CAMERA", None) if module is not None else None
    if choice is not None:
        if not isinstance(choice, str):
            raise ProfileError(f"{build}: CAMERA must be a profile name, not {choice!r}")
        return load(choice), f"CAMERA in {paths.display(found.path)}"
    project_dir = found.bundle.parent if found.bundle is not None else None
    choice, where = project_choice(project_dir)
    if choice is not None:
        return load(choice), where
    return VANILLA_45, "default"


def _declared(module) -> dict[str, object]:
    """The specs a build module declares: each top-level value with a `camera` field."""
    return {name: value for name, value in vars(module).items()
            if is_dataclass(value) and not isinstance(value, type)
            and any(f.name == "camera" for f in fields(value))}


def _fixed_profile(spec) -> Profile | None:
    """The built-in profile a spec's class always renders through, or None. An `ItemSpec`
    declares `camera_profile = "item"`."""
    return ITEM if getattr(type(spec), "camera_profile", None) == ITEM_NAME else None


def stamp(module, build: str) -> Camera:
    """Store the build's camera on every spec its module declares. A spec whose tilt disagrees
    with the profile's fails, naming both. Returns the camera.

    An item spec always gets `ITEM`. A module that declares only items takes no camera choice:
    its `CAMERA` fails, naming the item profile, and its project's `style.json` `camera` does not
    apply."""
    declared = _declared(module)
    fixed = {name: _fixed_profile(spec) for name, spec in declared.items()}
    if declared and all(fixed.values()):
        choice = getattr(module, "CAMERA", None)
        if choice is not None:
            raise ProfileError(f"{build}: CAMERA = {choice!r} cannot apply: an item renders "
                               f"only through the built-in {ITEM_NAME!r} profile, which no build "
                               "or project may change")
        camera = None
    else:
        profile, source = resolve(build, module)
        camera = profile.camera
    # A spec that already carries its camera stays the same object, and one object bound to
    # several names is stamped once, so a module that reuses another build's spec
    # (`UNFLIPPED = base.SPEC`) still holds that build's object.
    stamped: dict[int, object] = {}
    for name, spec in declared.items():
        if id(spec) in stamped:
            setattr(module, name, stamped[id(spec)])
            continue
        wanted = fixed[name].camera if fixed[name] is not None else camera
        if fixed[name] is None:
            tilt = spec.projection.tilt_deg
            if abs(tilt - camera.tilt_deg) > TILT_TOLERANCE:
                raise ProfileError(
                    f"{build}: {name} has tilt {tilt:g} degrees and its camera profile "
                    f"{camera.name!r} ({source}) has tilt {camera.tilt_deg:g}; give the spec "
                    f"Projection(tilt_deg={camera.tilt_deg:g}) or choose a profile at "
                    f"{tilt:g} degrees")
        stamped[id(spec)] = spec if spec.camera == wanted else replace(spec, camera=wanted)
        setattr(module, name, stamped[id(spec)])
    return camera if camera is not None else ITEM.camera


def require_renderable(spec) -> None:
    """Refuse to render a spec whose camera is not `vanilla-45`, until the camera-profiles
    design's phase 3 ships. A spec with no camera renders as `vanilla-45`; an item spec renders
    through `item`."""
    camera = getattr(spec, "camera", None)
    fixed = _fixed_profile(spec)
    if fixed is not None and camera is not None and camera.name == fixed.camera.name:
        return
    if camera is not None and camera.name != BUILT_IN:
        raise ProfileError(
            f"{getattr(spec, 'id', spec)}: camera profile {camera.name!r} cannot render yet; "
            f"Forge renders only {BUILT_IN!r} until phase 3 of the camera-profiles design "
            f"({SPEC_DOC}) ships. Choose {BUILT_IN!r} to render.")


def problems() -> list[str]:
    """Every profile file that does not parse and every project choice of a profile that does
    not resolve, for `forge setup --check`."""
    out = [str(value) for value in parsed_files().values() if isinstance(value, ProfileError)]
    for project in paths._project_dirs():
        try:
            choice, where = project_choice(project)
            if choice is not None:
                load(choice)
        except ProfileError as error:
            out.append(f"{project.name}: {error}")
    return out


def toml_text(name: str, tilt_deg: float, sun_elevation_deg: float | None = None,
              sun_angle_deg: float | None = None, note: str | None = None) -> str:
    """The TOML file `forge camera new` writes. Raises ProfileError for invalid values."""
    problem = [p for p in (name_problem(name),) if p]
    problem += values_problems(tilt_deg, sun_elevation_deg, sun_angle_deg)
    if problem:
        raise ProfileError("; ".join(problem))
    elevation = default_elevation(tilt_deg) if sun_elevation_deg is None else sun_elevation_deg
    lines = [f"name = {json.dumps(name)}",
             f"tilt_deg = {float(tilt_deg)!r}                 # from vertical; 0 < tilt < 90",
             f"sun_elevation_deg = {float(elevation)!r}"
             + ("        # keeps vanilla-45's shadow reach" if sun_elevation_deg is None
                else "        # body and shadow"),
             f"sun_angle_deg = {float(DEFAULT_ANGLE if sun_angle_deg is None else sun_angle_deg)!r}"]
    if note:
        lines.append(f"note = {json.dumps(note)}")
    return "\n".join(lines) + "\n"


def write(name: str, text: str) -> Path:
    """Write a new profile file; refuses to replace one. Raises ProfileError."""
    where = folder()
    if where is None:
        raise ProfileError("no content root is configured; camera profiles live in "
                           f"<content>/{FOLDER}/")
    path = where / f"{name}.toml"
    if path.exists():
        raise ProfileError(f"{paths.display(path)} already exists; edit it, or choose another "
                           "name")
    parse(text, name, path)
    where.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


# ------------------------------------------------------------------------ --from <file.blend>

ORIENTATION_TOLERANCE = 1e-3
"""Largest component, of a unit vector, that counts as zero when a camera is checked for yaw and
roll: about 0.06 degrees."""


def tilt_from_record(record: dict) -> float:
    """The tilt of the active scene camera `forge/bl/camera_read.py` recorded. Refuses a file with
    no camera, a perspective or panoramic camera, and a camera with yaw or roll, naming what it
    found. Raises ProfileError."""
    source = record.get("file", "the file")
    camera = record.get("camera")
    if not camera:
        others = record.get("cameras") or []
        found = (f"its camera objects ({', '.join(others)}) are not the scene's active camera"
                 if others else "it holds no camera object")
        raise ProfileError(f"{source}: scene {record.get('scene')!r} has no active camera; "
                           f"{found}")
    name, kind = camera.get("name"), camera.get("type")
    if kind != "ORTHO":
        raise ProfileError(f"{source}: camera {name!r} is {kind}, not orthographic; a profile "
                           "camera is orthographic")
    # Columns of the world rotation: the camera's right (+x), up (+y) and back (+z) axes.
    matrix = camera["matrix_world"]
    right = [matrix[row][0] for row in range(3)]
    back = [matrix[row][2] for row in range(3)]
    view = [-v for v in back]
    if abs(view[0]) > ORIENTATION_TOLERANCE:
        raise ProfileError(f"{source}: camera {name!r} has yaw: it looks along "
                           f"({view[0]:.4f}, {view[1]:.4f}, {view[2]:.4f}), not due north; a "
                           "profile camera faces north")
    if abs(right[0] - 1.0) > ORIENTATION_TOLERANCE or max(abs(right[1]), abs(right[2])) > \
            ORIENTATION_TOLERANCE:
        raise ProfileError(f"{source}: camera {name!r} has roll or yaw: its right axis is "
                           f"({right[0]:.4f}, {right[1]:.4f}, {right[2]:.4f}), not world +X")
    if view[1] <= 0.0 or view[2] >= 0.0:
        raise ProfileError(f"{source}: camera {name!r} does not look north and down: it looks "
                           f"along ({view[0]:.4f}, {view[1]:.4f}, {view[2]:.4f})")
    tilt = round(degrees(atan2(view[1], -view[2])), 3)
    if not 0.0 < tilt < 90.0:
        raise ProfileError(f"{source}: camera {name!r} has tilt {tilt:g}, outside 0 to 90")
    return tilt


def lines(profile: Profile) -> list[str]:
    """`forge camera show`: the resolved values and where each came from."""
    camera, sources = profile.camera, dict(profile.sources)
    rows = [f"name               {camera.name}"
            + (" (built in)" if profile.path is None else f" ({paths.display(profile.path)})"),
            f"tilt_deg           {camera.tilt_deg:g}    {sources.get('tilt_deg', '')}",
            f"sun_elevation_deg  {camera.sun.elevation_deg:g}    "
            f"{sources.get('sun_elevation_deg', '')}",
            f"sun_angle_deg      {camera.sun.angle_deg:g}    {sources.get('sun_angle_deg', '')}",
            f"sun_azimuth        west, every profile",
            f"shadow reach       {reach(camera):.3f} caster heights on screen"]
    if profile.note:
        rows.append(f"note               {profile.note}")
    if camera.name != BUILT_IN:
        rows.append(f"renders            not yet: Forge renders only {BUILT_IN} until phase 3 "
                    f"of {SPEC_DOC} ships")
    return rows


def read_blend(path: Path, blender: str) -> dict:
    """Open `path` in background Blender and return its camera record
    (`forge/bl/camera_read.py`). Raises ProfileError when Blender fails."""
    from . import worker_admission as workers
    import subprocess
    import tempfile

    script = Path(__file__).resolve().parent / "bl" / "camera_read.py"
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(scratch) / "camera.json"
        result = workers.run(
            [blender, "-b", "--factory-startup", "--python-exit-code", "1", str(path),
             "--python", str(script), "--", str(out)], stage="camera",
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if result.returncode or not out.is_file():
            tail = ((result.stdout or "") + (result.stderr or "")).strip().splitlines()[-5:]
            raise ProfileError(f"Blender could not read the camera of {path}: "
                               + (" / ".join(tail) or f"exit {result.returncode}"))
        return json.loads(out.read_text(encoding="utf-8"))

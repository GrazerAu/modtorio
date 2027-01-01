"""The item render class: a modelled item's icon and its belt and ground pictures.

A build module declares `ITEM = ItemSpec(...)` and, for a procedural source, `build_item(ispec)`,
and no entity spec (`refuse_beside_entity`).
The build chooses what the item shows: its model, a yaw and an optional collection per pose. The
engine owns everything else, so items from every build and every repository match:

- the camera: the built-in `item` camera profile (`forge.cameras.ITEM`), orthographic at 45
  degrees from vertical, lit by the buildings' sun from the west; no project or build chooses
  another;
- the light: the D9: B physical studio (`rig.item_studio`, `forge.scene.ITEM_STUDIO`): a soft
  15-degree key sun on that profile's sun vector, an overhead front-left softbox, a warm
  back-left rim and a wide shadowless front-right fill, sized by the subject's longest side and
  powered by its square, under a world split by `Is Glossy Ray`, all swung with the pose's yaw;
- the look (`grade`, `forge.scene.item_look`): every pose's still renders through Khronos PBR
  Neutral at +0.22 EV and the shared linear compositor (`forge.bl.grade.linear`: the AO curve,
  a coverage-aware interior sharpen), in float before the 8-bit PNG, so nothing is relit or
  re-saturated after it; the build's project may tune it with `bands.item.grade`;
- the framing: a `RESOLUTION` px square still with `MARGIN` each side, the subject boxed by alpha
  above `ALPHA_CUT`, centred, and its long axis on the 64 px icon `FIT_PX`, measured after
  resizing and corrected once (`window`);
- the icon: one 64x64 RGBA image per pose resized from the still with premultiplied Lanczos, with
  no baked mipmaps. Factorio 2.0 infers an icon's mipmap count from `icon_size` and the image
  size, so the engine makes the smaller sizes; an in-game probe showed no visible difference from
  baked Lanczos mips (owner decision 2026-12-09). Readers still accept a legacy 120x64 strip by
  its first 64x64 (`icon_of`).

- the contact shadow, when the build's project sets `bands.item.contact_shadow`
  (`contact_shadow`): a separate pass of the ground's occlusion near the subject, framed to
  64x64 and drawn under every pose's icon before it is saved (`shade`); without the entry no
  shadow;
- the material mask: the icon pose's materials as flat colours on the 64 px icon's framing
  (`mask`), with each colour's material in the receipt's `materials` list. It and the contact
  pass render through `forge.scene.LINEAR_VIEW` (Standard, no look, 0 EV).

`forge render <build> --stage item` writes `<out>/<id>/item/`: `icon.png`, `picture-<n>.png`,
`material-mask.png`, `item.lua`, `board.png`, `orbit.png` and `item-receipt.json`. Design:
`docs/design/inflight/item-render-class/BRIEF.md`.

Standard library only at import: Blender's bundled Python reads the declaration. The image
functions import Pillow and NumPy when called, in system Python.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
import hashlib
import json
from math import isfinite
from pathlib import Path
from typing import ClassVar

from .cameras import Camera
from .sources import BlendSource, ProceduralSource, Source, VariantSource

PROFILE = "item"
"""The camera profile every item renders through (`forge.cameras.ITEM`)."""

RESOLUTION = 512
"""Side of the square still each pose renders at, in pixels."""
MARGIN = 0.04
"""Empty share of the still on each side of the subject's projected box."""
FIT_PX = 62
"""The icon's long axis on the 64 px icon, in pixels, by alpha above `ALPHA_CUT`."""
FIT_TOLERANCE_PX = 1
"""How far the measured long axis may sit from `FIT_PX` before `item-fit` fails."""
ALPHA_CUT = 2
"""Alpha, of 255, above which a pixel is subject."""
FRAME_PX = 64
"""Side of every icon and picture Forge writes: one 64x64 image, no baked mipmaps."""
LEGACY_STRIP = (120, 64)
"""The 64, 32, 16 and 8 px mip strip Forge wrote before 2026-12-09; a reader takes its first
64x64 (`icon_of`)."""
PICTURE_SCALE = 0.5
ORBIT_YAWS = tuple(float(k * 40) for k in range(9))
"""The review orbit's yaws, added to the icon pose's."""
ORBIT_RESOLUTION = 256
OUTPUT_DIR = "item"
RAW_DIR = "raw"
RECEIPT = "item-receipt.json"
RENDER_RECORD = "render.json"
LUA = "item.lua"
BOARD = "board.png"
ORBIT = "orbit.png"
MASK = "material-mask.png"
"""The icon pose's material mask, beside `icon.png`."""
MASK_TOLERANCE = 8
"""How far, per 8-bit channel, a mask still's pixel may sit from its material's colour."""
CONTACT_REACH = 0.10
"""How far the contact shadow's occlusion looks, as a share of the pose's projected span: on
the 64 px icon about six pixels, so ground further from the subject is not darkened."""
CONTACT_TILT_DEG = 35.0
"""How far the occlusion's hemisphere leans from vertical toward the sun, so the shadow lies on
the side away from the light, the lower and right edges, as vanilla's does."""
CONTACT_RAMP = 40.0
"""The occlusion alpha, of 255, over which the shadow rises from nothing at the band's `cut` to
its full `strength`, with a smoothstep."""
CONTACT_SAMPLES = 64
"""Render samples of the contact pass."""
LOCKED = ("PROFILE", "RESOLUTION", "MARGIN", "FIT_PX", "FIT_TOLERANCE_PX", "ALPHA_CUT",
          "FRAME_PX", "PICTURE_SCALE", "MASK_TOLERANCE",
          "CONTACT_REACH", "CONTACT_TILT_DEG", "CONTACT_RAMP", "CONTACT_SAMPLES")
"""Module constants a build may not assign: the render-class scan flags `item.<NAME> = ...`."""
PACK_FINDINGS = 1
PACK_ABORT = 2
"""`scripts/pack_item.py` exits `PACK_FINDINGS` after writing a receipt whose icon or fit check
failed, and `PACK_ABORT` with a message when it packed nothing."""
RIG_KEYWORDS = ("camera", "projection", "tilt_deg", "sun", "light", "resolution", "res",
                "margin", "fit", "fit_px", "ortho_scale")
"""Keywords an item declaration may not pass: the camera, light and framing are the engine's."""


@dataclass(frozen=True)
class Pose:
    """What one output shows: the model turned `yaw_deg` about its centre, the camera, sun and
    fill turning with it so materials that read Object coordinates stay put on the model.

    `collection` names a collection of the source shown alone for this pose, such as a jar lying
    down. A pose without one shows the source less every collection another pose names."""

    yaw_deg: float = 0.0
    collection: str | None = None


@dataclass(frozen=True)
class ItemFinish:
    """Gen 3 coefficients for exact Blender material names across all poses.

    The six controls are midtones, highlights, detail suppression, chroma, cool
    shift and recess. A second profile blends by key light and height in metres.
    """

    materials: tuple[str, ...]
    dark: tuple[float, ...]
    lit: tuple[float, ...] | None = None
    height_m: float | None = None


def finish_problems(finish) -> list[str]:
    if not isinstance(finish, tuple):
        return ["finish must be a tuple of ItemFinish"]
    names = set()
    errors = []

    def number(v):
        return type(v) in (int, float) and isfinite(v)

    for i, row in enumerate(finish):
        label = f"finish[{i}]"
        if not isinstance(row, ItemFinish):
            errors.append(f"{label} must be an ItemFinish")
            continue
        if not isinstance(row.materials, tuple) or not row.materials:
            errors.append(f"{label} needs material names")
        else:
            for name in row.materials:
                if not isinstance(name, str) or not name.strip():
                    errors.append(f"{label} needs nonempty material names")
                elif name in names:
                    errors.append(f"duplicate finish for {name!r}")
                else:
                    names.add(name)
        for field_name, profile in (("dark", row.dark), ("lit", row.lit)):
            if field_name == "lit" and profile is None:
                continue
            if (not isinstance(profile, tuple) or len(profile) != 6
                    or not all(number(v) and -1 < v <= 1.5 for v in profile)):
                errors.append(f"{label}.{field_name} needs six coefficients in (-1, 1.5]")
        if row.lit is None:
            if row.height_m is not None:
                errors.append(f"{label} sets height_m without a lit profile")
        elif not number(row.height_m) or row.height_m <= 0:
            errors.append(f"{label} needs positive height_m for its lit profile")
    return errors


@dataclass(frozen=True)
class ItemSpec:
    """An item's icon and its belt and ground pictures (`forge.item`).

    `id` names the item and the output files; `mod` the mod folder its Lua paths start with,
    with or without its underscores; `icon` the inventory icon's pose; `pictures` the belt and
    ground poses in Lua order; `scale_as` another item build whose pixels per metre this one
    uses, so a smaller item of a family draws smaller, capped at the fit; `source` the model,
    as for `EntitySpec`: promotion needs a digest-pinned `BlendSource`."""

    id: str
    mod: str | None = None
    icon: Pose = Pose()
    pictures: tuple[Pose, ...] = ()
    scale_as: str | None = None
    source: Source = ProceduralSource("build_item")
    # Stamped by `forge.entities.load` (`forge.cameras.stamp`): always the `item` profile.
    camera: Camera | None = field(default=None, kw_only=True)
    # Keep the digest of existing, unfitted declarations stable.
    finish: tuple[ItemFinish, ...] = field(default=(), kw_only=True, repr=False)

    camera_profile: ClassVar[str] = PROFILE
    """The built-in profile this class renders through; no `CAMERA` or style.json changes it."""

    def poses(self) -> tuple[tuple[str, Pose], ...]:
        """`(output name, pose)` for the icon, then each picture from 1."""
        return (("icon", self.icon),) + tuple(
            (f"picture-{n}", pose) for n, pose in enumerate(self.pictures, 1))

    def named_collections(self) -> tuple[str, ...]:
        """Every collection a pose shows alone."""
        return tuple(dict.fromkeys(p.collection for _, p in self.poses() if p.collection))



def render_count(spec: ItemSpec, contact: bool, orbit: bool) -> int:
    """The renders `forge.bl.item_render.render_set` makes: each pose's still and contact pass,
    and the icon's material mask and orbit. The GPU queue widget shows the job's frame of it."""
    count = 0
    for name, _ in spec.poses():
        count += 1 + contact
        if name == "icon":
            count += 1 + (len(ORBIT_YAWS) if orbit else 0)
    return count

@dataclass(frozen=True)
class ItemGeometry:
    """What `forge-render` derives for one pose; a build sets none of it."""

    tilt_deg: float
    sun_elevation_deg: float
    sun_angle_deg: float
    resolution: int
    margin: float
    fit_px: int
    alpha_cut: int
    ortho_scale: float
    still_px_per_m: float


def mod_folder(spec: ItemSpec) -> str:
    """`__<mod>__`, the folder the Lua paths start with. Raises ValueError naming the item."""
    name = spec.mod.strip("_") if isinstance(spec.mod, str) else ""
    if not name:
        raise ValueError(f"{spec.id}: the item names no mod for its Lua paths; set "
                         "mod=\"<mod-name>\" on its ItemSpec")
    return f"__{name}__"


def problems(spec) -> list[str]:
    """Why `spec` cannot render. Empty means it can."""
    out = []
    if not isinstance(spec, ItemSpec):
        return [f"ITEM must be an ItemSpec, not {type(spec).__name__}"]
    if not isinstance(spec.id, str) or not spec.id or spec.id != spec.id.strip() or "/" in spec.id:
        out.append(f"item id {spec.id!r} must be a non-empty name without spaces or slashes")
    out.extend(finish_problems(spec.finish))
    for name, pose in spec.poses():
        if not isinstance(pose, Pose):
            out.append(f"{name} must be a Pose, not {type(pose).__name__}")
            continue
        if isinstance(pose.yaw_deg, bool) or not isinstance(pose.yaw_deg, (int, float)) \
                or not isfinite(pose.yaw_deg):
            out.append(f"{name} yaw_deg {pose.yaw_deg!r} must be a number of degrees")
        if pose.collection is not None and (not isinstance(pose.collection, str)
                                            or not pose.collection.strip()):
            out.append(f"{name} collection {pose.collection!r} must name a collection")
    if not isinstance(spec.pictures, tuple):
        out.append("pictures must be a tuple of Pose")
    if spec.scale_as is not None and (not isinstance(spec.scale_as, str) or not spec.scale_as):
        out.append(f"scale_as {spec.scale_as!r} must name another item build")
    if isinstance(spec.source, VariantSource):
        out.append("an item's source is one ProceduralSource or BlendSource; a pose shows a "
                   "collection of it instead of a variant")
    elif not isinstance(spec.source, (ProceduralSource, BlendSource)):
        out.append(f"source must be a ProceduralSource or BlendSource, not "
                   f"{type(spec.source).__name__}")
    if spec.camera is not None and spec.camera.name != PROFILE:
        out.append(f"camera {spec.camera.name!r}: an item renders only through the {PROFILE!r} "
                   "profile")
    return out


def geometry(spec: ItemSpec, span: float, resolution: int = RESOLUTION) -> ItemGeometry:
    """The derived numbers of a pose whose projected box's longer side is `span` metres."""
    from . import cameras

    if not span > 0.0:
        raise ValueError(f"{spec.id}: the pose shows no geometry, so there is nothing to frame")
    camera = spec.camera or cameras.ITEM.camera
    ortho = span * (1.0 + 2.0 * MARGIN)
    return ItemGeometry(tilt_deg=camera.tilt_deg, sun_elevation_deg=camera.sun.elevation_deg,
                        sun_angle_deg=camera.sun.angle_deg, resolution=resolution, margin=MARGIN,
                        fit_px=FIT_PX, alpha_cut=ALPHA_CUT, ortho_scale=ortho,
                        still_px_per_m=resolution / ortho)


def describe(spec: ItemSpec) -> str:
    """The declaration and the engine's fixed numbers, folded into the clean-source digest."""
    from . import cameras

    camera = spec.camera or cameras.ITEM.camera
    rows = [f"item {spec.id}", f"camera {camera.name} tilt {camera.tilt_deg:g} sun "
            f"{camera.sun.elevation_deg:g}/{camera.sun.angle_deg:g}",
            f"still {RESOLUTION} margin {MARGIN:g} fit {FIT_PX} alpha>{ALPHA_CUT}",
            f"scale_as {spec.scale_as}"]
    rows += [f"{name} yaw {pose.yaw_deg:g} collection {pose.collection}"
             for name, pose in spec.poses()]
    return "\n".join(rows)


ENTITY_DATUMS = ("SPEC", "BELT", "STRUCTURE", "ROTATED")
"""The entity specs a build module may declare; an item build declares none of them."""


def refuse_beside_entity(module, build: str) -> None:
    """Refuse a module that declares `ITEM` beside an entity spec. The verify, run and review
    paths of such a build take the entity route and would leave the item's icons unchecked, so
    a building's own item icon waits for phase 4 of
    `docs/design/inflight/item-render-class/BRIEF.md`; until then the item is its own build."""
    if not isinstance(getattr(module, "ITEM", None), ItemSpec):
        return
    beside = [name for name in ENTITY_DATUMS if hasattr(module, name)]
    if beside:
        raise ValueError(
            f"{build}: ITEM cannot share a build module with {', '.join(beside)} yet; declare "
            "the item in its own build. A building's item icon on ITEM is phase 4 of the item "
            "render class (docs/design/inflight/item-render-class/BRIEF.md)")


def item_only(module) -> bool:
    """Whether a build module declares `ITEM` and no building `SPEC`."""
    return isinstance(getattr(module, "ITEM", None), ItemSpec) and not hasattr(module, "SPEC")


def output_dir(out: Path, spec: ItemSpec) -> Path:
    return Path(out) / spec.id / OUTPUT_DIR


def icon_names(spec: ItemSpec) -> list[str]:
    """The file of each pose: `icon.png`, then `picture-<n>.png`."""
    return [f"{name}.png" for name, _ in spec.poses()]


def game_path(spec: ItemSpec, name: str) -> str:
    """The path the Lua names for output `name` (`icon` or `picture-<n>`): the consumer copies
    `icon.png` to `graphics/icons/<id>.png` and `picture-<n>.png` to `<id>-<n>.png`."""
    stem = spec.id if name == "icon" else f"{spec.id}-{name.removeprefix('picture-')}"
    return f"{mod_folder(spec)}/graphics/icons/{stem}.png"


def lua(spec: ItemSpec) -> str:
    """`icon`, `icon_size` and the `pictures` table for the item prototype, with no `scale`,
    `icon_mipmaps` or `mipmap_count`: the engine makes each image's mipmaps."""
    lines = [f'icon = "{game_path(spec, "icon")}",', f"icon_size = {FRAME_PX},"]
    if spec.pictures:
        lines.append("pictures = {")
        for name, _ in spec.poses()[1:]:
            lines.append(f'  {{filename = "{game_path(spec, name)}", size = {FRAME_PX}, '
                         f"scale = {PICTURE_SCALE:g}}},")
        lines.append("},")
    return "\n".join(lines) + "\n"


def spec_digest(spec: ItemSpec) -> str:
    """A digest of the declaration with any source pin masked, as review targets mask it."""
    import re

    text = re.sub(r"expected_sha256='[0-9a-fA-F]{64}'", "expected_sha256='<accepted-source>'",
                  repr(spec))
    if spec.finish:
        text += repr(spec.finish)
    return hashlib.sha256(text.encode()).hexdigest()


def contact_shadow(build) -> dict | None:
    """The contact shadow `build`, an id or a loaded build module, draws: its project's
    `bands.item.contact_shadow` (`forge.style.item_contact_shadow`), or None for a build outside
    a project or a project that sets none. Raises ValueError for a malformed entry."""
    from . import entities, style

    if isinstance(build, str):
        found = entities.find(build)
    else:
        name = getattr(build, "__name__", "")
        found = next((b for b in entities.index().values() if b.module == name), None)
    if found is None or found.project is None:
        return None
    return style.item_contact_shadow(found.project)


def grade(build) -> dict:
    """The look `build`, an id or a loaded build module, renders with
    (`forge.scene.item_look`): the Khronos view, the linear compositor and the studio, the
    engine's values tuned by its project's `bands.item.grade` (`forge.style.item_grade`) when
    it has one. A build outside a project, or whose project sets none, renders the engine's.
    `render.json` and the receipt record it as `grade`. Raises ValueError for a malformed
    entry."""
    from . import entities, style
    from .scene import item_look

    if isinstance(build, str):
        found = entities.find(build)
    else:
        name = getattr(build, "__name__", "")
        found = next((b for b in entities.index().values() if b.module == name), None)
    project = None if found is None else found.project
    look = item_look(None if project is None else style.item_grade(project))
    module = entities.load(build) if isinstance(build, str) and found else build
    finish = getattr(getattr(module, "ITEM", None), "finish", ())
    if finish:
        from dataclasses import asdict

        # Use JSON types both here and when reading a packed receipt.
        look["gen3"] = json.loads(json.dumps([asdict(row) for row in finish]))
    return look


def mask_colours(count: int) -> list[tuple[int, int, int]]:
    """`count` distinct 8-bit colours for the material mask, the same for every build: hues a
    golden angle apart at two saturations and values, none near black, white or grey."""
    import colorsys

    out: list[tuple[int, int, int]] = []
    k = 0
    while len(out) < count:
        if k > 4096:
            raise ValueError(f"the material mask has no {count} distinct colours; an item shows "
                             f"at most {len(out)} materials")
        hue = (k * 0.6180339887498949) % 1.0
        sat, val = ((0.9, 0.95), (0.6, 0.7))[k % 2]
        colour = tuple(round(c * 255) for c in colorsys.hsv_to_rgb(hue, sat, val))
        if all(max(abs(a - b) for a, b in zip(colour, other)) > 3 * MASK_TOLERANCE
               for other in out):
            out.append(colour)
        k += 1
    return out


def srgb_to_linear(channel: int) -> float:
    """An 8-bit sRGB channel as the linear value Blender's Standard view writes back as it."""
    c = channel / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


# ------------------------------------------------------------------ images (system Python)

def alpha_box(alpha, cut: int = ALPHA_CUT) -> tuple[int, int, int, int] | None:
    """`(x0, y0, x1, y1)`, exclusive at the far edge, of the pixels with alpha above `cut`; None
    when there are none. `alpha` is a 2-D NumPy array."""
    import numpy as np

    ys, xs = np.nonzero(np.asarray(alpha) > cut)
    if not len(xs):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def long_axis(box) -> int:
    return max(box[2] - box[0], box[3] - box[1])


def _padded(still, reach: float = 0.0):
    """The still padded on every side by its own size or `reach` px, whichever is more, so a
    resize window may reach past the still's edge and the filter reads transparent pixels
    there. Returns the image and the pad."""
    from math import ceil

    from PIL import Image

    image = still.convert("RGBA")
    pad = max(*image.size, ceil(reach))
    padded = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad), (0, 0, 0, 0))
    padded.paste(image, (pad, pad))
    return padded, pad


def _premultiplied(still, reach: float = 0.0):
    """`_padded`, premultiplied."""
    padded, pad = _padded(still, reach)
    return padded.convert("RGBa"), pad


def resample(still, centre: tuple[float, float], side: float):
    """The 64x64 icon resized with premultiplied Lanczos from the square window of the still
    `side` px across centred on `centre`."""
    from PIL import Image

    padded, pad = _premultiplied(still, side + 8)
    cx, cy = centre[0] + pad, centre[1] + pad
    window = (cx - side / 2.0, cy - side / 2.0, cx + side / 2.0, cy + side / 2.0)
    return padded.resize((FRAME_PX, FRAME_PX), Image.Resampling.LANCZOS,
                         box=window).convert("RGBA")


def unclipped_box(still, centre: tuple[float, float], side: float):
    """The alpha box the 64 px icon of this window would measure if its frame did not clip it, in
    that icon's pixels from its frame's corner: the same scale resized into a frame half as wide
    again, so a subject the spread pushes onto the edge still measures its whole length. None
    when nothing shows."""
    from PIL import Image
    import numpy as np

    padded, pad = _premultiplied(still, side * 1.5 + 8)
    cx, cy = centre[0] + pad, centre[1] + pad
    wide = side * 1.5
    size = round(FRAME_PX * 1.5)
    window = (cx - wide / 2.0, cy - wide / 2.0, cx + wide / 2.0, cy + wide / 2.0)
    image = padded.resize((size, size), Image.Resampling.LANCZOS, box=window).convert("RGBA")
    box = alpha_box(np.asarray(image)[..., 3])
    if box is None:
        return None
    inset = (size - FRAME_PX) / 2.0
    return tuple(v - inset for v in box)


def icon_of(image):
    """The 64x64 RGBA icon of `image`: the image itself, or the first 64x64 of a legacy 120x64
    strip (`LEGACY_STRIP`); None for any other size."""
    size = tuple(image.size)
    if size == (FRAME_PX, FRAME_PX):
        return image.convert("RGBA")
    if size == LEGACY_STRIP:
        return image.convert("RGBA").crop((0, 0, FRAME_PX, FRAME_PX))
    return None


def downscale(icon, size: int):
    """The 64x64 `icon`, or a legacy strip's first 64x64, at `size` px by premultiplied Lanczos:
    the smaller reads a review board shows, in place of the mipmaps the engine makes. Raises
    ValueError for an image of any other size."""
    from PIL import Image

    image = icon_of(icon)
    if image is None:
        raise ValueError(f"an item icon is {FRAME_PX}x{FRAME_PX}, not "
                         f"{icon.size[0]}x{icon.size[1]}")
    if size == FRAME_PX:
        return image
    return image.convert("RGBa").resize((size, size), Image.Resampling.LANCZOS).convert("RGBA")


def measure(icon, subject=None) -> dict:
    """The 64 px icon's alpha box, long axis, and box centre offset from the frame centre; a
    legacy strip is measured by its first 64x64. `subject`, a 64x64 alpha array, replaces the
    icon's alpha: the material mask's, where the icon holds a contact shadow beside the
    subject."""
    import numpy as np

    alpha = np.asarray(icon_of(icon))[..., 3] if subject is None else np.asarray(subject)
    box = alpha_box(alpha)
    if box is None:
        return {"box": None, "long_axis_px": 0, "centre_offset_px": None}
    return {"box": list(box), "long_axis_px": long_axis(box),
            "centre_offset_px": [(box[0] + box[2]) / 2.0 - FRAME_PX / 2.0,
                                 (box[1] + box[3]) / 2.0 - FRAME_PX / 2.0]}


def frame(still, still_px_per_m: float, *, scale_as_px_per_m: float | None = None
          ) -> tuple[object, dict]:
    """The 64x64 icon of one still and how it was framed. `still_px_per_m` is the still's pixels
    per metre (`ItemGeometry.still_px_per_m`).

    The window is centred on the still's alpha box. Without `scale_as_px_per_m` its side puts the
    long axis at `FIT_PX` before resizing; Lanczos spreads the edge, so the 64 px icon is measured
    by the same alpha, in a frame wide enough that the spread is not clipped (`unclipped_box`),
    and the side is corrected once by the ratio of the measured axis to `FIT_PX`. The spread can
    differ at the two ends, a pale point ringing above `ALPHA_CUT` where a dark one does not, so
    the window is moved once to centre the box that icon measures: centred on the still's box, a
    62 px subject can sit a pixel off centre and touch the frame. With `scale_as_px_per_m` the side
    gives the 64 px icon that many pixels per metre, unless that would draw the item larger than
    the fit. `px_per_m` records the result, and `window_centre` the still point the icon is
    centred on."""
    import numpy as np

    still = still.convert("RGBA")
    box = alpha_box(np.asarray(still)[..., 3])
    if box is None:
        raise ValueError(f"the still is empty: nothing above alpha {ALPHA_CUT} to frame")
    centre = ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
    length = long_axis(box)
    side = length * FRAME_PX / FIT_PX
    measured = unclipped_box(still, centre, side)
    first = long_axis(measured) if measured else 0
    fitted = side * first / FIT_PX if first else side
    if measured:
        centre = (centre[0] + ((measured[0] + measured[2]) / 2.0 - FRAME_PX / 2.0) * side / FRAME_PX,
                  centre[1] + ((measured[1] + measured[3]) / 2.0 - FRAME_PX / 2.0) * side / FRAME_PX)
    record = {"still_box": list(box), "still_long_axis_px": length, "first_window_px": side,
              "first_long_axis_px": first, "fit_window_px": fitted,
              "window_centre": list(centre)}
    refit = _refit(still, centre, fitted)
    if refit is not None:
        fitted = refit
        record["refit_window_px"] = refit
    window = fitted
    if scale_as_px_per_m is not None:
        wanted = FRAME_PX * still_px_per_m / scale_as_px_per_m
        record.update(scale_as_px_per_m=scale_as_px_per_m, scale_as_window_px=wanted,
                      capped_at_fit=wanted < fitted)
        window = max(fitted, wanted)
    icon = resample(still, centre, window)
    record.update(window_px=window, px_per_m=FRAME_PX * still_px_per_m / window,
                  **measure(icon))
    return icon, record


REFIT_STEPS = tuple(1.0 + sign * k * 0.004 for k in range(1, 13) for sign in (1, -1))
"""Window sides `_refit` tries, as factors of the corrected side, nearest first."""


def _fits(still, centre, side: float) -> bool:
    """Whether the icon of this window passes `item-fit` with nothing clipped at the frame."""
    axis = measure(resample(still, centre, side))["long_axis_px"]
    whole = unclipped_box(still, centre, side)
    return (abs(axis - FIT_PX) <= FIT_TOLERANCE_PX and whole is not None
            and long_axis(whole) == axis)


def _refit(still, centre, side: float) -> float | None:
    """The side nearest `side` whose icon passes `item-fit` unclipped, when `side`'s does not;
    None when it does or no side in `REFIT_STEPS` does. Lanczos ringing at a faint edge can
    cross `ALPHA_CUT` at one scale and not the next, so the measured axis jumps by pixels as the
    window changes and the one proportional correction can land outside the tolerance."""
    if _fits(still, centre, side):
        return None
    for step in REFIT_STEPS:
        if _fits(still, centre, side * step):
            return side * step
    return None


def window_of(record: dict) -> tuple[tuple[float, float], float]:
    """The still window a `frame` record resized the icon from: its centre and its side."""
    return tuple(record["window_centre"]), record["window_px"]


def shadow_icon(shadow_still, record: dict, contact: dict):
    """The contact shadow's 64x64 image at the subject's framing (`frame`'s `record`): black,
    its alpha the pass's occlusion alpha resized as the subject's icon is, then nothing up to
    the band's `cut`, rising by a smoothstep over `CONTACT_RAMP` to `strength` of 255. Its edge
    rows and columns are clear, so the shadow never reaches the frame edge."""
    from PIL import Image
    import numpy as np

    alpha = shadow_still.convert("RGBA").getchannel("A")
    black = Image.new("RGBA", shadow_still.size, (0, 0, 0, 0))
    black.putalpha(alpha)
    centre, side = window_of(record)
    occlusion = np.asarray(resample(black, centre, side))[..., 3].astype(float)
    t = np.clip((occlusion - contact["cut"]) / CONTACT_RAMP, 0.0, 1.0)
    shade_alpha = t * t * (3.0 - 2.0 * t) * contact["strength"] * 255.0
    shade_alpha[0, :] = shade_alpha[-1, :] = shade_alpha[:, 0] = shade_alpha[:, -1] = 0.0
    tile = np.zeros((FRAME_PX, FRAME_PX, 4), np.uint8)
    tile[..., 3] = np.rint(shade_alpha).astype(np.uint8)
    return Image.fromarray(tile, "RGBA")


shadow_strip = shadow_icon
"""`shadow_icon`'s name from when it packed a strip; a content root's shared item board still
calls it."""


def shade(icon, shadow):
    """`icon` drawn over its contact shadow."""
    from PIL import Image

    return Image.alpha_composite(shadow.convert("RGBA"), icon.convert("RGBA"))


def shadow_pixels(subject_icon, shaded_icon) -> dict:
    """The contact shadow on the 64 px icon: the pixels it adds beside the subject, by alpha
    above `ALPHA_CUT`, and their median alpha."""
    import numpy as np

    subject = np.asarray(icon_of(subject_icon))[..., 3]
    shaded = np.asarray(icon_of(shaded_icon))[..., 3]
    beside = (subject <= ALPHA_CUT) & (shaded > ALPHA_CUT)
    return {"pixels": int(beside.sum()),
            "median_alpha": float(np.median(shaded[beside])) if beside.any() else None}


def mask(still, record: dict, subject_icon, colours: list) -> tuple[object, list[int]]:
    """The 64x64 material mask of the icon pose and each colour's pixel count in it.

    `still` is the pose's mask render, every material a flat colour of `colours`; it is resized
    to the subject's framing (`frame`'s `record`) without blending. A subject pixel is one above
    `ALPHA_CUT` in `subject_icon`, the pixels `item-fit` measures; it takes its
    sample's colour, or where the sample is clear, at the subject's soft edge and its Lanczos
    ring, the colour of the nearest sample that has one. Every other pixel is clear. Raises ValueError for a still
    pixel of no listed colour, such as a material the mask render did not replace."""
    from PIL import Image
    import numpy as np

    palette = np.asarray(colours, np.int16).reshape(-1, 3)
    image = still.convert("RGBA")

    def labels_of(pixels):
        rgb = pixels[..., :3].astype(np.int16)
        if not len(palette):
            return np.full(pixels.shape[:2], -1), pixels[..., 3] >= 128
        distance = np.abs(rgb[..., None, :] - palette).max(axis=-1)
        label = distance.argmin(axis=-1)
        near = distance.min(axis=-1) <= MASK_TOLERANCE
        opaque = pixels[..., 3] >= 128
        return np.where(opaque & near, label, -1), opaque & ~near

    _, stray = labels_of(np.asarray(image))
    if stray.any():
        raise ValueError(f"{int(stray.sum())} pixels of the mask render match no material's "
                         "colour")
    centre, side = window_of(record)
    padded, pad = _padded(image, side + 8)
    cx, cy = centre[0] + pad, centre[1] + pad
    box = (cx - side / 2.0, cy - side / 2.0, cx + side / 2.0, cy + side / 2.0)
    sampled = padded.resize((FRAME_PX, FRAME_PX), Image.Resampling.NEAREST, box=box)
    labels, _ = labels_of(np.asarray(sampled))
    subject = np.asarray(icon_of(subject_icon))[..., 3] > ALPHA_CUT
    while (subject & (labels < 0)).any():
        grown = labels.copy()
        around = np.pad(labels, 1, constant_values=-1)
        for dy, dx in ((0, 1), (1, 0), (0, -1), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            near = around[1 + dy:1 + dy + FRAME_PX, 1 + dx:1 + dx + FRAME_PX]
            take = (grown < 0) & (near >= 0)   # through clear pixels too: Lanczos rings
            grown[take] = near[take]
        if np.array_equal(grown, labels):
            raise ValueError("the mask render shows no material where the icon shows its subject")
        labels = grown
    labels[~subject] = -1
    pixels = np.zeros((FRAME_PX, FRAME_PX, 4), np.uint8)
    shown = labels >= 0
    pixels[shown, :3] = palette[labels[shown]]
    pixels[shown, 3] = 255
    counts = np.bincount(labels[shown], minlength=len(palette))
    return Image.fromarray(pixels, "RGBA"), [int(n) for n in counts]


def icon_problems(image, name: str, subject=None) -> list[str]:
    """The `item-strip` gate: the size, an empty icon, or subject pixels on the 64 px frame's
    edge. A legacy 120x64 strip is judged by its first 64x64 (`icon_of`). `subject`, a 64x64
    alpha array, is the subject's alpha for the edge rule, as in `measure`; without it the
    icon's alpha is judged, which a contact shadow never reaches the edge of (`shadow_icon`)."""
    import numpy as np

    icon = icon_of(image)
    if icon is None:
        return [f"{name} is {image.size[0]}x{image.size[1]}, not {FRAME_PX}x{FRAME_PX}"]
    out = []
    own = np.asarray(icon)[..., 3]
    if not (own > ALPHA_CUT).any():
        out.append(f"{name} is empty: no pixel above alpha {ALPHA_CUT}")
    alpha = (own if subject is None else np.asarray(subject)) > ALPHA_CUT
    edges = {"top": alpha[0].any(), "bottom": alpha[-1].any(), "left": alpha[:, 0].any(),
             "right": alpha[:, -1].any()}
    touched = [side for side, hit in edges.items() if hit]
    if touched:
        out.append(f"{name}: subject pixels touch the 64 px frame's {', '.join(touched)} edge")
    return out


def fit_problem(record: dict) -> str | None:
    """`item-fit` for the icon's framing record; None when it passes or `scale_as` set it."""
    if "scale_as_px_per_m" in record:
        return None
    axis = record.get("long_axis_px", 0)
    if abs(axis - FIT_PX) > FIT_TOLERANCE_PX:
        return (f"the icon's long axis on the 64 px icon is {axis} px by alpha above "
                f"{ALPHA_CUT}, not {FIT_PX} within {FIT_TOLERANCE_PX}")
    return None


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_receipt(out: Path, spec_id: str) -> dict:
    path = Path(out) / spec_id / OUTPUT_DIR / RECEIPT
    return json.loads(path.read_text(encoding="utf-8"))


def scale_reference(spec_id: str, *roots: Path) -> tuple[float, Path]:
    """The pixels per metre of `spec_id`'s icon, which a `scale_as` item draws at, and the
    receipt it came from: the first of `roots` holding that item's receipt. A review renders
    into its packet, so its pack passes the packet and then the configured output, where the
    reference build's own render wrote its receipt. Raises `LookupError` naming every root
    looked in."""
    tried = []
    for root in roots:
        path = Path(root) / spec_id / OUTPUT_DIR / RECEIPT
        tried.append(str(path))
        if not path.is_file():
            continue
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
            return float(receipt["poses"]["icon"]["framing"]["px_per_m"]), path
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise LookupError(f"{path} records no icon pixels per metre ({exc})") from None
    raise LookupError(f"no item receipt for {spec_id} at {' or '.join(tried)}")


def declared_fields() -> tuple[str, ...]:
    return tuple(f.name for f in fields(ItemSpec))

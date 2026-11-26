"""The item render class: a modelled item's icon and its belt and ground pictures.

A build module declares `ITEM = ItemSpec(...)` and, for a procedural source, `build_item(ispec)`,
and no entity spec (`refuse_beside_entity`).
The build chooses what the item shows: its model, a yaw and an optional collection per pose. The
engine owns everything else, so items from every build and every repository match:

- the camera: the built-in `item` camera profile (`forge.cameras.ITEM`), orthographic at 45
  degrees from vertical, lit by the buildings' sun from the west; no project or build chooses
  another;
- the light: that sun, the engine's fill sized and powered from the subject's box (`rig.item_fill`)
  and the engine's world, with the engine's scene defaults rather than a project's;
- the framing: a `RESOLUTION` px square still with `MARGIN` each side, the subject boxed by alpha
  above `ALPHA_CUT`, centred, and its long axis on the 64 px mip `FIT_PX`, measured after resizing
  and corrected once (`window`);
- the strip: mips of 64, 32, 16 and 8 px resized from the still with premultiplied Lanczos and
  packed at x 0, 64, 96 and 112 of a 120x64 strip (`MIPS`), the form vanilla 2.1 icons take.

`forge render <build> --stage item` writes `<out>/<id>/item/`: `icon.png`, `picture-<n>.png`,
`item.lua`, `board.png`, `orbit.png` and `item-receipt.json` (`OUTPUTS`). Design:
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
"""The icon's long axis on the 64 px mip, in pixels, by alpha above `ALPHA_CUT`."""
FIT_TOLERANCE_PX = 1
"""How far the measured long axis may sit from `FIT_PX` before `item-fit` fails."""
ALPHA_CUT = 2
"""Alpha, of 255, above which a pixel is subject."""
FRAME_PX = 64
MIPS = ((64, 0), (32, 64), (16, 96), (8, 112))
"""Each mip's side and its x in the strip."""
STRIP = (120, 64)
MIPMAP_COUNT = len(MIPS)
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
LOCKED = ("PROFILE", "RESOLUTION", "MARGIN", "FIT_PX", "FIT_TOLERANCE_PX", "ALPHA_CUT",
          "FRAME_PX", "MIPS", "STRIP", "MIPMAP_COUNT", "PICTURE_SCALE")
"""Module constants a build may not assign: the render-class scan flags `item.<NAME> = ...`."""
PACK_FINDINGS = 1
PACK_ABORT = 2
"""`scripts/pack_item.py` exits `PACK_FINDINGS` after writing a receipt whose strip or fit check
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

    camera_profile: ClassVar[str] = PROFILE
    """The built-in profile this class renders through; no `CAMERA` or style.json changes it."""

    def poses(self) -> tuple[tuple[str, Pose], ...]:
        """`(output name, pose)` for the icon, then each picture from 1."""
        return (("icon", self.icon),) + tuple(
            (f"picture-{n}", pose) for n, pose in enumerate(self.pictures, 1))

    def named_collections(self) -> tuple[str, ...]:
        """Every collection a pose shows alone."""
        return tuple(dict.fromkeys(p.collection for _, p in self.poses() if p.collection))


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
    paths of such a build take the entity route and would leave the item's strips unchecked, so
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


def strip_names(spec: ItemSpec) -> list[str]:
    return [f"{name}.png" for name, _ in spec.poses()]


def game_path(spec: ItemSpec, name: str) -> str:
    """The path the Lua names for output `name` (`icon` or `picture-<n>`): the consumer copies
    `icon.png` to `graphics/icons/<id>.png` and `picture-<n>.png` to `<id>-<n>.png`."""
    stem = spec.id if name == "icon" else f"{spec.id}-{name.removeprefix('picture-')}"
    return f"{mod_folder(spec)}/graphics/icons/{stem}.png"


def lua(spec: ItemSpec) -> str:
    """`icon`, `icon_size` and the `pictures` table in vanilla's form, for the item prototype."""
    lines = [f'icon = "{game_path(spec, "icon")}",', f"icon_size = {FRAME_PX},"]
    if spec.pictures:
        lines.append("pictures = {")
        for name, _ in spec.poses()[1:]:
            lines.append(f'  {{size = {FRAME_PX}, filename = "{game_path(spec, name)}", '
                         f"scale = {PICTURE_SCALE:g}, mipmap_count = {MIPMAP_COUNT}}},")
        lines.append("},")
    return "\n".join(lines) + "\n"


def spec_digest(spec: ItemSpec) -> str:
    """A digest of the declaration with any source pin masked, as review targets mask it."""
    import re

    text = re.sub(r"expected_sha256='[0-9a-fA-F]{64}'", "expected_sha256='<accepted-source>'",
                  repr(spec))
    return hashlib.sha256(text.encode()).hexdigest()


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


def _premultiplied(still, reach: float = 0.0):
    """The still padded on every side by its own size or `reach` px, whichever is more,
    premultiplied, so a resize window may reach past the still's edge and the filter reads
    transparent pixels there."""
    from math import ceil

    from PIL import Image

    image = still.convert("RGBA")
    pad = max(*image.size, ceil(reach))
    padded = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad), (0, 0, 0, 0))
    padded.paste(image, (pad, pad))
    return padded.convert("RGBa"), pad


def mips(still, centre: tuple[float, float], side: float) -> dict[int, object]:
    """Each mip of `MIPS`, resized with premultiplied Lanczos from the square window of the still
    `side` px across centred on `centre`."""
    from PIL import Image

    padded, pad = _premultiplied(still, side + 8)
    cx, cy = centre[0] + pad, centre[1] + pad
    window = (cx - side / 2.0, cy - side / 2.0, cx + side / 2.0, cy + side / 2.0)
    return {size: padded.resize((size, size), Image.Resampling.LANCZOS, box=window).convert("RGBA")
            for size, _ in MIPS}


def unclipped_long_axis(still, centre: tuple[float, float], side: float) -> int:
    """The long axis the 64 px mip of this window would measure if its frame did not clip it:
    the same scale resized into a frame half as wide again, so a subject the spread pushes onto
    the edge still measures its whole length."""
    from PIL import Image
    import numpy as np

    padded, pad = _premultiplied(still, side * 1.5 + 8)
    cx, cy = centre[0] + pad, centre[1] + pad
    wide = side * 1.5
    size = round(FRAME_PX * 1.5)
    window = (cx - wide / 2.0, cy - wide / 2.0, cx + wide / 2.0, cy + wide / 2.0)
    image = padded.resize((size, size), Image.Resampling.LANCZOS, box=window).convert("RGBA")
    box = alpha_box(np.asarray(image)[..., 3])
    return 0 if box is None else long_axis(box)


def pack_strip(images: dict[int, object]):
    """The 120x64 strip of `MIPS` from `mips`."""
    from PIL import Image

    strip = Image.new("RGBA", STRIP, (0, 0, 0, 0))
    for size, x in MIPS:
        strip.paste(images[size], (x, 0))
    return strip


def mip(strip, size: int):
    """Mip `size` cut from a strip."""
    x = dict(MIPS)[size]
    return strip.crop((x, 0, x + size, size))


def measure(strip) -> dict:
    """The 64 px mip's alpha box, long axis, and box centre offset from the frame centre."""
    import numpy as np

    alpha = np.asarray(mip(strip, FRAME_PX).convert("RGBA"))[..., 3]
    box = alpha_box(alpha)
    if box is None:
        return {"box": None, "long_axis_px": 0, "centre_offset_px": None}
    return {"box": list(box), "long_axis_px": long_axis(box),
            "centre_offset_px": [(box[0] + box[2]) / 2.0 - FRAME_PX / 2.0,
                                 (box[1] + box[3]) / 2.0 - FRAME_PX / 2.0]}


def frame(still, still_px_per_m: float, *, scale_as_px_per_m: float | None = None
          ) -> tuple[object, dict]:
    """The strip of one still and how it was framed. `still_px_per_m` is the still's pixels per
    metre (`ItemGeometry.still_px_per_m`).

    The window is centred on the still's alpha box. Without `scale_as_px_per_m` its side puts the
    long axis at `FIT_PX` before resizing; Lanczos spreads the edge, so the 64 px mip is measured
    by the same alpha, in a frame wide enough that the spread is not clipped
    (`unclipped_long_axis`), and the side is corrected once by the ratio of the measured axis to
    `FIT_PX`. With it (`scale_as`) the side gives the 64 px mip that many pixels per metre, unless
    that would draw the item larger than the fit. `px_per_m` records the result."""
    import numpy as np

    still = still.convert("RGBA")
    box = alpha_box(np.asarray(still)[..., 3])
    if box is None:
        raise ValueError(f"the still is empty: nothing above alpha {ALPHA_CUT} to frame")
    centre = ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
    length = long_axis(box)
    side = length * FRAME_PX / FIT_PX
    first = unclipped_long_axis(still, centre, side)
    fitted = side * first / FIT_PX if first else side
    record = {"still_box": list(box), "still_long_axis_px": length, "first_window_px": side,
              "first_long_axis_px": first, "fit_window_px": fitted}
    window = fitted
    if scale_as_px_per_m is not None:
        wanted = FRAME_PX * still_px_per_m / scale_as_px_per_m
        record.update(scale_as_px_per_m=scale_as_px_per_m, scale_as_window_px=wanted,
                      capped_at_fit=wanted < fitted)
        window = max(fitted, wanted)
    strip = pack_strip(mips(still, centre, window))
    record.update(window_px=window, px_per_m=FRAME_PX * still_px_per_m / window,
                  **measure(strip))
    return strip, record


def strip_problems(strip, name: str) -> list[str]:
    """`item-strip`: the size, an empty mip, or subject pixels on the 64 px frame's edge."""
    import numpy as np

    if tuple(strip.size) != STRIP:
        return [f"{name} is {strip.size[0]}x{strip.size[1]}, not {STRIP[0]}x{STRIP[1]}"]
    out = []
    for size, _ in MIPS:
        alpha = np.asarray(mip(strip, size).convert("RGBA"))[..., 3]
        if not (alpha > ALPHA_CUT).any():
            out.append(f"{name}: the {size} px mip is empty")
    alpha = np.asarray(mip(strip, FRAME_PX).convert("RGBA"))[..., 3] > ALPHA_CUT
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
        return (f"the icon's long axis on the 64 px mip is {axis} px by alpha above "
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

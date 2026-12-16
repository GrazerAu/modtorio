"""Pack an item build's stills into its icons, Lua, board, orbit sheet and receipt, or check them.

    python scripts/pack_item.py <build> [--out DIR]
    python scripts/pack_item.py <build> --check strip|fit [--out DIR]

`forge render <build> --stage item` renders the stills (`forge/bl/item_render.py`) and runs this.
It writes `<out>/<id>/item/`:

- `icon.png` and `picture-<n>.png`: one 64x64 RGBA image each with no baked mipmaps, the engine
  making them, framed by `forge.item.frame`: centred on the alpha box, the long axis fitted to
  62 px and corrected once after resizing, or at the `scale_as` build's pixels per metre. When
  the render recorded a `contact_shadow`, each pose's contact pass is framed the same way and
  drawn under the icon (`forge.item.shadow_icon`, `shade`) before it is saved and hashed;
- `material-mask.png`: the icon pose's 64x64 material mask (`forge.item.mask`);
- `item.lua`: `icon`, `icon_size = 64` and `pictures` of `size = 64, scale = 0.5`, with no
  mipmap fields;
- `board.png`: every icon at 64 px and downscaled to 32 and 16 px on the inventory slot and on a
  transport belt, with base icons for scale; `orbit.png`: the icon pose from nine yaws;
- `item-receipt.json`: the camera, the framing of every pose, the contact shadow drawn, the
  grade the stills rendered through and each pose's top light, the `materials` of the mask, the
  source and spec digests, the checks and a sha256 per file.

`--check strip` is the `item-strip` gate (every icon 64x64 and not empty, no subject pixel on its
frame's edge); `--check fit` is `item-fit` (the icon's long axis 62 within 1 px, by alpha above 2
of 255, unless `scale_as` set it). Both read the files on disk, not the receipt, and judge the
icon's subject by the material mask's alpha, which holds no shadow. A picture's shadow never
reaches its frame's edge, so its own alpha serves the edge rule. A legacy 120x64 strip on disk is
read by its first 64x64 (`forge.item.icon_of`).

A `scale_as` item reads its reference's icon pixels per metre from the reference's receipt under
`--out`, else under the configured output (`forge.item.scale_reference`), and records which.

Exit status: 0 when every check passes; 1 (`FINDINGS`) when the receipt is written and an icon or
fit check fails; 2 (`ABORT`) with a message on stderr when nothing could be packed, such as a
missing render record or `scale_as` reference, an empty still, or any error.

Board scale: the inventory slot is the core `slot` graphic at 1.25 times the icon; on the belt an
item is drawn half a tile across, its icon over a belt tile twice its size. The belt scale is an
approximation for review, not a measurement of the game's item-on-belt draw.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import __version__, entities, paths  # noqa: E402
from forge import item as itemmod  # noqa: E402
from forge.sources import BlendSource, blend_sources, sha256 as source_sha256  # noqa: E402

SLOT = (0, 424, 80, 504)
"""The core `slot` style's default graphical set in `core/graphics/gui-new.png`."""
BELT = ("base/graphics/entity/transport-belt/transport-belt.png", 128)
"""The transport belt sheet and its frame side; row 0, frame 0 is the belt running east."""
PEERS = (("barrel", "fluid/barreling/empty-barrel.png"), ("pipe", "pipe.png"),
         ("wooden chest", "wooden-chest.png"))
SIZES = (64, 32, 16)
BACKGROUND = (36, 35, 36)
SLOT_FALLBACK = (62, 60, 62)
BELT_FALLBACK = (88, 84, 70)
FINDINGS = itemmod.PACK_FINDINGS
ABORT = itemmod.PACK_ABORT


class PackAbort(Exception):
    """Nothing was packed; the message says why. `main` prints it and exits `ABORT`, which a
    caller tells apart from the `FINDINGS` exit of a pack whose checks failed."""


def _spec(build: str):
    module = entities.load(build)
    spec = getattr(module, "ITEM", None)
    if not isinstance(spec, itemmod.ItemSpec):
        raise PackAbort(f"[pack_item] {build} declares no ITEM = ItemSpec(...)")
    return spec


def _game_data() -> Path | None:
    try:
        return paths.factorio_data()
    except FileNotFoundError:
        return None


def _slot(data: Path | None, cell: int):
    from PIL import Image

    if data is not None and (data / "core/graphics/gui-new.png").is_file():
        slot = Image.open(data / "core/graphics/gui-new.png").convert("RGBA").crop(SLOT)
        return slot.resize((cell, cell), Image.Resampling.LANCZOS)
    return Image.new("RGBA", (cell, cell), SLOT_FALLBACK + (255,))


def _belt(data: Path | None, cell: int):
    from PIL import Image

    if data is not None and (data / BELT[0]).is_file():
        side = BELT[1]
        belt = Image.open(data / BELT[0]).convert("RGBA").crop((0, 0, side, side))
        return belt.resize((cell, cell), Image.Resampling.LANCZOS)
    return Image.new("RGBA", (cell, cell), BELT_FALLBACK + (255,))


def board(spec: itemmod.ItemSpec, folder: Path, data: Path | None):
    """Each icon, then base peers, at 64 px and downscaled to 32 and 16 px on the slot; the icons
    again on a belt. A base icon is a 64x64 image or a legacy 120x64 strip, read by its first
    64x64 (`forge.item.icon_of`)."""
    from PIL import Image, ImageDraw

    icons = [(name, Image.open(folder / f"{name}.png").convert("RGBA"))
             for name, _ in spec.poses()]
    peers = []
    if data is not None:
        for label, rel in PEERS:
            path = data / "base/graphics/icons" / rel
            if path.is_file():
                peer = Image.open(path).convert("RGBA")
                peer = itemmod.icon_of(peer) or peer.crop((0, 0, peer.height, peer.height)).resize(
                    (itemmod.FRAME_PX, itemmod.FRAME_PX), Image.Resampling.LANCZOS)
                peers.append((f"base {label}", peer))
    columns = [(name, icon, "slot") for name, icon in icons]
    columns += [(label, icon, "slot") for label, icon in peers]
    columns += [(f"{name} belt", icon, "belt") for name, icon in icons]
    col_w, label_h, pad = 140, 30, 10
    rows = [max(round(s * 1.25), 2 * s) + pad for s in SIZES]
    image = Image.new("RGB", (40 + col_w * len(columns), label_h + sum(rows) + 26), BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.text((6, 4), f"{spec.id}: item tilt 45, sun from the west"
              + ("" if data is not None else "; no game data, plain slot and belt"),
              fill=(230, 230, 230))
    for i, (label, _, _) in enumerate(columns):
        draw.text((40 + i * col_w + 4, 18), label[:20], fill=(220, 220, 220))
    y = label_h + 6
    for size, height in zip(SIZES, rows):
        draw.text((6, y + height // 2 - 8), str(size), fill=(200, 200, 200))
        for i, (_, source, ground) in enumerate(columns):
            icon = itemmod.downscale(source, size)
            cell = round(size * 1.25) if ground == "slot" else 2 * size
            under = _slot(data, cell) if ground == "slot" else _belt(data, cell)
            under.alpha_composite(icon, ((cell - size) // 2, (cell - size) // 2))
            x = 40 + i * col_w + (col_w - cell) // 2
            image.paste(under.convert("RGB"), (x, y), under)
        y += height
    return image


def orbit(raw: Path, record: dict):
    """The orbit stills in a 3 x 3 grid, each labelled with its yaw."""
    from PIL import Image, ImageDraw

    cells = record.get("orbit", [])
    if not cells:
        return None
    side = itemmod.ORBIT_RESOLUTION
    cols = 3
    rows = (len(cells) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * side, rows * (side + 16)), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    for k, cell in enumerate(cells):
        still = Image.open(raw / cell["still"]).convert("RGBA")
        x, y = (k % cols) * side, (k // cols) * (side + 16)
        sheet.paste(still.convert("RGB"), (x, y + 16), still)
        draw.text((x + 4, y + 2), f"yaw {cell['yaw_deg']:g}", fill=(220, 220, 220))
    return sheet


def _source(build: str, spec: itemmod.ItemSpec) -> dict:
    root = entities.source_root(build)
    row = {"kind": type(spec.source).__name__,
           "build_files": {paths.display(p): source_sha256(p) for p in entities.source_files(build)}}
    if isinstance(spec.source, BlendSource):
        row["blends"] = []
        for item in blend_sources(spec.source):
            master = (root / item.path).resolve()
            row["blends"].append({"path": item.path, "pin": item.expected_sha256.upper(),
                                  "sha256": source_sha256(master) if master.is_file() else None})
    else:
        row["builder"] = spec.source.builder
    return row


def _subject(folder: Path, problems: list[str]):
    """The icon's subject alpha from `material-mask.png` on disk, or None with a problem when
    the mask is missing or not 64x64."""
    from PIL import Image
    import numpy as np

    path = folder / itemmod.MASK
    if not path.is_file():
        problems.append(f"{itemmod.MASK} is missing")
        return None
    image = Image.open(path).convert("RGBA")
    if image.size != (itemmod.FRAME_PX, itemmod.FRAME_PX):
        problems.append(f"{itemmod.MASK} is {image.size[0]}x{image.size[1]}, not "
                        f"{itemmod.FRAME_PX}x{itemmod.FRAME_PX}")
        return None
    return np.asarray(image)[..., 3]


def checks(spec: itemmod.ItemSpec, folder: Path) -> dict:
    """The `item-strip` and `item-fit` results for the icons on disk."""
    from PIL import Image

    icon_problems, framing = [], {}
    subject = _subject(folder, icon_problems)
    for name in itemmod.icon_names(spec):
        path = folder / name
        if not path.is_file():
            icon_problems.append(f"{name} is missing")
            continue
        image = Image.open(path)
        alpha = subject if name == "icon.png" else None
        icon_problems += itemmod.icon_problems(image, name, alpha)
        if itemmod.icon_of(image) is not None:
            framing[name] = itemmod.measure(image, alpha)
    icon = framing.get("icon.png", {"long_axis_px": 0})
    if spec.scale_as:
        fit = {"enforced": False, "reason": f"scale_as {spec.scale_as} sets the scale",
               "long_axis_px": icon.get("long_axis_px")}
    else:
        problem = itemmod.fit_problem(icon)
        fit = {"enforced": True, "problem": problem, "long_axis_px": icon.get("long_axis_px")}
    return {"item-strip": icon_problems, "item-fit": fit, "measured": framing}


def _mask(raw: Path, rendered: dict, framing: dict, icon, path: Path) -> list[dict]:
    """Write the icon's material mask to `path`; return the receipt's `materials` rows, one per
    material the mask shows, with its pixel count."""
    from PIL import Image

    row = rendered.get("mask")
    if not row or not (raw / row["still"]).is_file():
        raise PackAbort(f"[pack_item] the render recorded no material mask for the icon in {raw}; "
                        "render again")
    rows = row["materials"]
    try:
        image, counts = itemmod.mask(Image.open(raw / row["still"]), framing, icon,
                                     [entry["colour"] for entry in rows])
    except ValueError as exc:
        raise PackAbort(f"[pack_item] material mask: {exc}") from None
    image.save(path, optimize=True)
    return [{"colour": entry["colour"], "material": entry["material"], "look": entry["look"],
             "variant": entry["variant"], "pixels": count}
            for entry, count in zip(rows, counts) if count]


def _contact(raw: Path, rendered: dict, framing: dict, contact: dict, name: str):
    """The pose's 64x64 contact shadow from its contact pass."""
    from PIL import Image

    row = rendered.get("contact")
    if not row or not (raw / row["still"]).is_file():
        raise PackAbort(f"[pack_item] the render recorded a contact shadow but no contact pass "
                        f"for {name}; render again")
    return itemmod.shadow_icon(Image.open(raw / row["still"]), framing, contact)


def pack(build: str, out: Path) -> dict:
    from PIL import Image

    spec = _spec(build)
    folder = itemmod.output_dir(out, spec)
    raw = folder / itemmod.RAW_DIR
    record_path = raw / itemmod.RENDER_RECORD
    if not record_path.is_file():
        raise PackAbort(f"[pack_item] no {record_path}: run `forge render {build} --stage item`")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    scale = scale_receipt = None
    if spec.scale_as:
        reference = _spec(spec.scale_as)
        try:
            scale, scale_receipt = itemmod.scale_reference(reference.id, out, paths.out_dir())
        except LookupError as exc:
            raise PackAbort(f"[pack_item] scale_as {spec.scale_as}: {exc}; render "
                            f"{spec.scale_as} with `forge render {spec.scale_as} --stage item` "
                            "first") from None
    contact = record.get("contact_shadow")
    poses, materials = {}, []
    for name, pose in spec.poses():
        rendered = record["poses"].get(name)
        if rendered is None:
            raise PackAbort(f"[pack_item] {record_path} has no {name}; render again")
        still = Image.open(raw / rendered["still"])
        try:
            icon, framing = itemmod.frame(still, rendered["geometry"]["still_px_per_m"],
                                          scale_as_px_per_m=scale)
        except ValueError as exc:
            raise PackAbort(f"[pack_item] {name}: {exc}") from None
        if name == "icon":
            materials = _mask(raw, rendered, framing, icon, folder / itemmod.MASK)
        if contact:
            shadow = _contact(raw, rendered, framing, contact, name)
            shaded = itemmod.shade(icon, shadow)
            framing["contact_shadow"] = itemmod.shadow_pixels(icon, shaded)
            icon = shaded
        icon.save(folder / f"{name}.png", optimize=True)
        poses[name] = {"yaw_deg": pose.yaw_deg, "collection": pose.collection,
                       "objects": rendered.get("objects"), "geometry": rendered["geometry"],
                       "framing": framing, "sun": rendered.get("sun"),
                       "fill": rendered.get("fill"), "contact": rendered.get("contact"),
                       "top_light": rendered.get("top_light")}
        print(f"[pack_item] {name}: long axis {framing['long_axis_px']} px at 64, centre "
              f"offset {framing['centre_offset_px']}, {framing['px_per_m']:.2f} px per metre"
              + (f"; contact shadow {framing['contact_shadow']['pixels']} px beside it, median "
                 f"alpha {framing['contact_shadow']['median_alpha']}" if contact else ""))
    (folder / itemmod.LUA).write_text(itemmod.lua(spec), encoding="utf-8", newline="\n")
    data = _game_data()
    board(spec, folder, data).save(folder / itemmod.BOARD, optimize=True)
    sheet = orbit(raw, record)
    if sheet is not None:
        sheet.save(folder / itemmod.ORBIT, optimize=True)
    result = checks(spec, folder)
    files = [*itemmod.icon_names(spec), itemmod.MASK, itemmod.LUA, itemmod.BOARD]
    files += [itemmod.ORBIT] if sheet is not None else []
    receipt = {
        "schema": 1, "build": build, "id": spec.id, "engine": __version__,
        "camera": record["camera"], "samples": record.get("samples"),
        "blender": record.get("blender"),
        "framing": {"resolution": itemmod.RESOLUTION, "margin": itemmod.MARGIN,
                    "fit_px": itemmod.FIT_PX, "fit_tolerance_px": itemmod.FIT_TOLERANCE_PX,
                    "alpha_cut": itemmod.ALPHA_CUT, "frame_px": itemmod.FRAME_PX,
                    "scale_as": spec.scale_as, "scale_as_px_per_m": scale,
                    "scale_as_receipt": str(scale_receipt) if scale_receipt else None},
        "contact_shadow": {**contact, "reach": itemmod.CONTACT_REACH,
                           "tilt_deg": itemmod.CONTACT_TILT_DEG, "ramp": itemmod.CONTACT_RAMP,
                           "samples": itemmod.CONTACT_SAMPLES} if contact else None,
        "grade": record.get("grade"),
        "spec_sha256": itemmod.spec_digest(spec), "source": _source(build, spec),
        "render_record_sha256": itemmod.file_sha256(record_path),
        "poses": poses, "materials": materials,
        "checks": {k: v for k, v in result.items() if k != "measured"},
        "board_game_data": data is not None,
        "outputs": {name: itemmod.file_sha256(folder / name) for name in files},
        "lua": itemmod.lua(spec),
    }
    (folder / itemmod.RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n",
                                          encoding="utf-8", newline="\n")
    print(f"[pack_item] {spec.id} -> {folder}")
    for problem in failures(receipt):
        print(f"[pack_item] FAIL {problem}")
    return receipt


def failures(receipt: dict) -> list[str]:
    """The icon and fit problems a packed receipt records."""
    checks = receipt["checks"]
    return checks["item-strip"] + ([checks["item-fit"]["problem"]]
                                   if checks["item-fit"].get("problem") else [])


def check(build: str, out: Path, which: str) -> int:
    spec = _spec(build)
    folder = itemmod.output_dir(out, spec)
    result = checks(spec, folder)
    if which == "strip":
        for name, row in result["measured"].items():
            print(f"[item-strip] {name}: 64x64 box {row['box']}")
        for problem in result["item-strip"]:
            print(f"[item-strip] FAIL {problem}")
        print(f"[item-strip] {'FAIL' if result['item-strip'] else 'PASS'}")
        return 1 if result["item-strip"] else 0
    fit = result["item-fit"]
    if not fit["enforced"]:
        print(f"[item-fit] SCALE_AS {fit['reason']}; long axis {fit['long_axis_px']} px")
        return 0
    if fit["problem"]:
        print(f"[item-fit] FAIL {fit['problem']}")
        return 1
    print(f"[item-fit] PASS long axis {fit['long_axis_px']} px")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("build", help="build id, or its module-style name")
    p.add_argument("--out", default=None, help="output root; default the configured output")
    p.add_argument("--check", choices=("strip", "fit"), default=None)
    a = p.parse_args(argv)
    out = Path(a.out) if a.out else paths.out_dir()
    try:
        if a.check:
            return check(a.build, out, a.check)
        receipt = pack(a.build, out)
    except PackAbort as exc:
        print(exc, file=sys.stderr)
        return ABORT
    except Exception:  # noqa: BLE001 - a crash must not read as the FINDINGS exit
        traceback.print_exc()
        return ABORT
    return FINDINGS if failures(receipt) else 0


if __name__ == "__main__":
    raise SystemExit(main())

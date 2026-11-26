"""Pack an item build's stills into its strips, Lua, board, orbit sheet and receipt, or check them.

    python scripts/pack_item.py <build> [--out DIR]
    python scripts/pack_item.py <build> --check strip|fit [--out DIR]

`forge render <build> --stage item` renders the stills (`forge/bl/item_render.py`) and runs this.
It writes `<out>/<id>/item/`:

- `icon.png` and `picture-<n>.png`: 120x64 strips of the 64, 32, 16 and 8 px mips, each framed by
  `forge.item.frame`: centred on the alpha box, the long axis fitted to 62 px on the 64 px mip
  and corrected once after resizing, or at the `scale_as` build's pixels per metre;
- `item.lua`: `icon`, `icon_size` and `pictures` in vanilla's form;
- `board.png`: every strip at 64, 32 and 16 px on the inventory slot and on a transport belt,
  with base icons for scale; `orbit.png`: the icon pose from nine yaws;
- `item-receipt.json`: the camera, the framing of every pose, the source and spec digests, the
  checks and a sha256 per file.

`--check strip` is the `item-strip` gate (every strip 120x64, no empty mip, no subject pixel on
the 64 px frame's edge); `--check fit` is `item-fit` (the icon's long axis 62 within 1 px, by
alpha above 2 of 255, unless `scale_as` set it). Both read the strips on disk, not the receipt.

A `scale_as` item reads its reference's icon pixels per metre from the reference's receipt under
`--out`, else under the configured output (`forge.item.scale_reference`), and records which.

Exit status: 0 when every check passes; 1 (`FINDINGS`) when the receipt is written and a strip or
fit check fails; 2 (`ABORT`) with a message on stderr when nothing could be packed, such as a
missing render record or `scale_as` reference, an empty still, or any error.

Board scale: the inventory slot is the core `slot` graphic at 1.25 times the mip; on the belt an
item is drawn half a tile across, its mip over a belt tile twice its size. The belt scale is an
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
    """Each strip, then base peers, at 64, 32 and 16 px on the slot; the strips again on a belt."""
    from PIL import Image, ImageDraw

    strips = [(name, Image.open(folder / f"{name}.png").convert("RGBA"))
              for name, _ in spec.poses()]
    peers = []
    if data is not None:
        for label, rel in PEERS:
            path = data / "base/graphics/icons" / rel
            if path.is_file():
                peers.append((f"base {label}", Image.open(path).convert("RGBA")))
    columns = [(name, strip, "slot") for name, strip in strips]
    columns += [(label, strip, "slot") for label, strip in peers]
    columns += [(f"{name} belt", strip, "belt") for name, strip in strips]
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
        for i, (_, strip, ground) in enumerate(columns):
            icon = itemmod.mip(strip, size) if strip.size == itemmod.STRIP else \
                strip.crop((0, 0, strip.height, strip.height)).resize((size, size))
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


def checks(spec: itemmod.ItemSpec, folder: Path) -> dict:
    """The `item-strip` and `item-fit` results for the strips on disk."""
    from PIL import Image

    strip_problems, framing = [], {}
    for name in itemmod.strip_names(spec):
        path = folder / name
        if not path.is_file():
            strip_problems.append(f"{name} is missing")
            continue
        strip = Image.open(path)
        strip_problems += itemmod.strip_problems(strip, name)
        framing[name] = itemmod.measure(strip.convert("RGBA"))
    icon = framing.get("icon.png", {"long_axis_px": 0})
    if spec.scale_as:
        fit = {"enforced": False, "reason": f"scale_as {spec.scale_as} sets the scale",
               "long_axis_px": icon.get("long_axis_px")}
    else:
        problem = itemmod.fit_problem(icon)
        fit = {"enforced": True, "problem": problem, "long_axis_px": icon.get("long_axis_px")}
    return {"item-strip": strip_problems, "item-fit": fit, "measured": framing}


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
    poses = {}
    for name, pose in spec.poses():
        rendered = record["poses"].get(name)
        if rendered is None:
            raise PackAbort(f"[pack_item] {record_path} has no {name}; render again")
        still = Image.open(raw / rendered["still"])
        try:
            strip, framing = itemmod.frame(still, rendered["geometry"]["still_px_per_m"],
                                           scale_as_px_per_m=scale)
        except ValueError as exc:
            raise PackAbort(f"[pack_item] {name}: {exc}") from None
        strip.save(folder / f"{name}.png", optimize=True)
        poses[name] = {"yaw_deg": pose.yaw_deg, "collection": pose.collection,
                       "objects": rendered.get("objects"), "geometry": rendered["geometry"],
                       "framing": framing, "sun": rendered.get("sun"),
                       "fill": rendered.get("fill")}
        print(f"[pack_item] {name}: long axis {framing['long_axis_px']} px at 64, centre "
              f"offset {framing['centre_offset_px']}, {framing['px_per_m']:.2f} px per metre")
    (folder / itemmod.LUA).write_text(itemmod.lua(spec), encoding="utf-8", newline="\n")
    data = _game_data()
    board(spec, folder, data).save(folder / itemmod.BOARD, optimize=True)
    sheet = orbit(raw, record)
    if sheet is not None:
        sheet.save(folder / itemmod.ORBIT, optimize=True)
    result = checks(spec, folder)
    files = [*itemmod.strip_names(spec), itemmod.LUA, itemmod.BOARD]
    files += [itemmod.ORBIT] if sheet is not None else []
    receipt = {
        "schema": 1, "build": build, "id": spec.id, "engine": __version__,
        "camera": record["camera"], "samples": record.get("samples"),
        "blender": record.get("blender"),
        "framing": {"resolution": itemmod.RESOLUTION, "margin": itemmod.MARGIN,
                    "fit_px": itemmod.FIT_PX, "fit_tolerance_px": itemmod.FIT_TOLERANCE_PX,
                    "alpha_cut": itemmod.ALPHA_CUT, "mips": [list(m) for m in itemmod.MIPS],
                    "scale_as": spec.scale_as, "scale_as_px_per_m": scale,
                    "scale_as_receipt": str(scale_receipt) if scale_receipt else None},
        "spec_sha256": itemmod.spec_digest(spec), "source": _source(build, spec),
        "render_record_sha256": itemmod.file_sha256(record_path),
        "poses": poses, "checks": {k: v for k, v in result.items() if k != "measured"},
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
    """The strip and fit problems a packed receipt records."""
    checks = receipt["checks"]
    return checks["item-strip"] + ([checks["item-fit"]["problem"]]
                                   if checks["item-fit"].get("problem") else [])


def check(build: str, out: Path, which: str) -> int:
    spec = _spec(build)
    folder = itemmod.output_dir(out, spec)
    result = checks(spec, folder)
    if which == "strip":
        for name, row in result["measured"].items():
            print(f"[item-strip] {name}: 64 px box {row['box']}")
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

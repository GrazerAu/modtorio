"""Options for a player-coloured part, one row each, at game size with the player colour applied.

    python scripts/tint_options.py --build ee-arrival-idle --cells 4:0,4:4,2:0 --out board.png \
        "A loincloth|<out>/a/ee-arrival-idle/rotated/base" \
        "C mosaic|<out>/c/ee-arrival-idle/rotated/base|<out>/c/ee-arrival-idle-mask/rotated/base" \
        "C blue player|<out>/c/ee-arrival-idle/rotated/base|<out>/c/ee-arrival-idle-mask/rotated/base|blue"

`forge review` shows one candidate at game size with no player colour. This board shows two to four
options side by side as the game draws them, so an owner can choose before a full render.

An option is `label|base dir[|mask dir[|tint]]`. The mask is the layer the game draws with
`apply_runtime_tint`, here a frame folder rendered at the base's frame size. The tint is `r,g,b`
or `r,g,b,a` from 0 to 1, or a name from the game's `player_colors` (`blue`, `red` ...), and a
mask with no tint takes the default player colour. Three components take alpha 0.5, the alpha of
every vanilla player colour.

A cell is `yaw:frame`, the frame `<yaw:04d>-<frame:03d>.png` of an animated rotated pass, or
`yaw`, the still `<yaw:04d>.png`. Every row shows the same cells.

Each tile is the base over the ground with the mask over it at the tint, each layer first brought
to screen size, as the game samples each sprite before it blends. Screen size is the declared
`scale` of `--build` (its `ROTATED` spec when it has one), or `--scale`. The row shows each tile
`--zoom` times nearest-neighbour, then the row's tiles again at true size.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.composite import GROUND, PLAYER_COLOUR, runtime_tinted, to_screen  # noqa: E402
from forge.sheet import _over  # noqa: E402

BACKDROP = (60, 60, 60)
LABEL_H = 20
GAP = 16
PLAYER_ALPHA = 0.5


class OptionError(ValueError):
    """An option, cell or frame the board cannot draw; the message names it."""


@dataclass(frozen=True)
class Option:
    label: str
    base: Path
    mask: Path | None
    tint: tuple[float, float, float, float]


def player_colours(data: Path) -> dict[str, tuple[float, ...]]:
    """The game's `player_colors` table by name, from `core/prototypes/utility-constants.lua`."""
    text = (data / "core" / "prototypes" / "utility-constants.lua").read_text(encoding="utf-8")
    rows = re.findall(r'name\s*=\s*"([\w-]+)"\s*,\s*player_color\s*=\s*\{([^}]*)\}', text)
    return {name: tuple(float(v) for v in values.split(",")) for name, values in rows}


def parse_tint(text: str, colours=None) -> tuple[float, float, float, float]:
    """`r,g,b[,a]` or a player colour name; `colours` maps names, else the game data is read."""
    if re.fullmatch(r"[A-Za-z][\w-]*", text):
        table = player_colours(paths.factorio_data()) if colours is None else colours
        if text not in table:
            raise OptionError(f"no player colour {text!r}; the game has {', '.join(table)}")
        values = table[text]
    else:
        try:
            values = tuple(float(v) for v in text.split(","))
        except ValueError:
            raise OptionError(f"tint {text!r} is neither r,g,b[,a] nor a player colour") from None
        if len(values) not in (3, 4) or not all(0.0 <= v <= 1.0 for v in values):
            raise OptionError(f"tint {text!r} needs 3 or 4 components from 0 to 1")
    return tuple(values) + (PLAYER_ALPHA,) * (4 - len(values))


def parse_option(text: str, colours=None) -> Option:
    fields = text.split("|")
    if not 2 <= len(fields) <= 4:
        raise OptionError(f"option {text!r} is not label|base dir[|mask dir[|tint]]")
    label, base, mask, tint = (fields + ["-", "-"])[:4]
    if mask == "-" and tint != "-":
        raise OptionError(f"option {label!r} has a tint and no mask to apply it to")
    return Option(label, Path(base), None if mask == "-" else Path(mask),
                  PLAYER_COLOUR if tint == "-" else parse_tint(tint, colours))


def parse_cells(text: str) -> list[tuple[int, int | None]]:
    """`yaw:frame` or `yaw`, comma separated."""
    cells = []
    for item in text.split(","):
        yaw, _, frame = item.strip().partition(":")
        try:
            cells.append((int(yaw), int(frame) if frame else None))
        except ValueError:
            raise OptionError(f"cell {item!r} is not yaw:frame or yaw") from None
    return cells


def build_scale(build: str) -> float:
    """The `scale` the build declares for its rotated frames, else for its building frames."""
    module = entities.load(build)
    return (getattr(module, "ROTATED", None) or module.SPEC).projection.scale


def _frame(folder: Path, cell: tuple[int, int | None]) -> Image.Image:
    yaw, frame = cell
    path = folder / (f"{yaw:04d}.png" if frame is None else f"{yaw:04d}-{frame:03d}.png")
    if not path.is_file():
        raise OptionError(f"no frame {path}")
    return Image.open(path).convert("RGBA")


def tile(option: Option, cell, scale: float, ground=GROUND) -> Image.Image:
    """One cell of one option at screen size, over the ground."""
    base = _frame(option.base, cell)
    shown = np.asarray(to_screen(base, scale))
    floor = np.empty_like(shown)
    floor[:, :] = tuple(ground) + (255,)
    image = _over(shown, floor)
    if option.mask is not None:
        mask = _frame(option.mask, cell)
        if mask.size != base.size:
            raise OptionError(f"{option.label}: mask frame {mask.size[0]}x{mask.size[1]} is not the "
                              f"base's {base.size[0]}x{base.size[1]}, so it would not register")
        image = runtime_tinted(np.asarray(to_screen(mask, scale)), image, option.tint)
    return Image.fromarray(image).convert("RGB")


def board(rows: list[tuple[str, list[Image.Image]]], zoom: int = 3) -> Image.Image:
    """Each row's label over its tiles at `zoom`, then the same tiles at true size."""
    w = max(im.width for _, ims in rows for im in ims)
    h = max(im.height for _, ims in rows for im in ims)
    count = max(len(ims) for _, ims in rows)
    true_left = count * w * zoom + GAP
    row_h = h * zoom + LABEL_H + 2
    sheet = Image.new("RGB", (true_left + count * w + 8, len(rows) * row_h), BACKDROP)
    draw = ImageDraw.Draw(sheet)
    for r, (label, ims) in enumerate(rows):
        top = r * row_h
        draw.text((4, top + 4), label, fill=(255, 255, 255))
        for c, im in enumerate(ims):
            sheet.paste(im.resize((im.width * zoom, im.height * zoom), Image.Resampling.NEAREST),
                        (c * w * zoom, top + LABEL_H))
            sheet.paste(im, (true_left + c * w, top + LABEL_H))
    return sheet


def _rgb(text: str) -> tuple[int, int, int]:
    values = tuple(int(v) for v in text.split(","))
    if len(values) != 3 or not all(0 <= v <= 255 for v in values):
        raise argparse.ArgumentTypeError(f"{text!r} is not r,g,b from 0 to 255")
    return values


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="tint-options", description=__doc__.splitlines()[0])
    size = p.add_mutually_exclusive_group(required=True)
    size.add_argument("--build", help="the build whose declared scale brings frames to game size")
    size.add_argument("--scale", type=float, help="the scale, for frames of no build")
    p.add_argument("--cells", required=True, help="yaw:frame or yaw, comma separated")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--zoom", type=int, default=3)
    p.add_argument("--ground", type=_rgb, default=GROUND, help="r,g,b from 0 to 255")
    p.add_argument("options", nargs="+", metavar="label|base dir[|mask dir[|tint]]")
    a = p.parse_args(argv)
    try:
        cells = parse_cells(a.cells)
        options = [parse_option(text) for text in a.options]
        scale = a.scale if a.build is None else build_scale(a.build)
        rows = [(o.label, [tile(o, cell, scale, a.ground) for cell in cells]) for o in options]
    except (OptionError, LookupError, FileNotFoundError) as exc:
        p.error(str(exc))
    image = board(rows, a.zoom)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    image.save(a.out)
    print(f"[tint-options] {len(rows)} options x {len(cells)} cells at scale {scale} -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

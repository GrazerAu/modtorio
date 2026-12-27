"""Split an animated sheet made outside Forge into one held frame and animated tiles.

    python scripts/forge.py diag split-sheet <sheet.png> [<sheet.png> ...] --frame W H --frames N
        --scale S --speed A --shift X Y --mod <mod> --entity <id> --out <new dir>
        [--additive] [--draw-as draw_as_glow] [--repeat N] [--name <stem>]
        [--group NAME LEFT TOP RIGHT BOTTOM CYCLE ... --rest hold|cut]

Run it on a downloaded or video-made animation before wiring it, or on one already in a mod. A
Forge build declares `split_passes` instead. The sheets are one loop in frame order, each read
left to right in rows. `--scale`, `--speed` and `--shift` (`util.by_pixel` pixels) are the
layer's present values, `--repeat` its `repeat_count`. `--additive` is for a layer drawn with
`blend_mode = "additive"`. Each `--group` ships one mechanism as one layer
(`forge.contract.MovingGroup`): its box in tiles from the entity centre, y down, and the pictures
it repeats after, 0 for the whole loop. Run it on a build's packed full sheet to try groups before
the build declares them.

Writes the static sheet, the tiles and `layers.lua` to `--out`, which must be new or empty, and
prints the sprite memory before and after. When the split saves under `MIN_SAVING` it says so and
writes nothing. The source sheets are only read. Retire it when every consumer's animated art is
built by Forge.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import atlas  # noqa: E402
from forge.budget import MIB, load_calibration  # noqa: E402
from forge.contract import SHEET_MAX_PX, MovingGroup, MovingGroups  # noqa: E402
from forge.lua import TILE_PX, _split_layers  # noqa: E402
from forge.sheet import _split_pass  # noqa: E402

MIN_SAVING = 0.10
"""Below this share the extra layers are not worth drawing."""
MAX_FRAMES = 255
"""The engine's cap on a `frame_sequence` and on a layer's repeated frames."""


def read_frames(sheets: list[Path], width: int, height: int, count: int) -> np.ndarray:
    """The loop's `count` frames, read across `sheets` in order."""
    frames = []
    for path in sheets:
        if frames and not frames[-1][:, :, 3].any():
            raise SystemExit(f"a sheet before {path} ends in a blank frame; fill every sheet but "
                             "the last")
        with Image.open(path) as image:
            pixels = np.asarray(image.convert("RGBA"))
        if pixels.shape[1] % width or pixels.shape[0] % height:
            raise SystemExit(f"{path} is {pixels.shape[1]}x{pixels.shape[0]}, not whole "
                             f"{width}x{height} frames")
        frames += [pixels[y:y + height, x:x + width]
                   for y in range(0, pixels.shape[0], height)
                   for x in range(0, pixels.shape[1], width)]
    if len(frames) < count:
        raise SystemExit(f"the sheets hold {len(frames)} frames, fewer than --frames {count}")
    return np.stack(frames[:count])


def split_sheet(a: argparse.Namespace) -> bool:
    """Write the split to `a.out`; False, writing nothing, when it saves too little."""
    width, height = a.frame
    if a.frames < 2 or a.repeat < 1 or a.frames * a.repeat > MAX_FRAMES:
        raise SystemExit(f"--frames times --repeat must be 2 to {MAX_FRAMES}")
    if a.out.exists() and (not a.out.is_dir() or any(a.out.iterdir())):
        raise SystemExit(f"{a.out} is not a new or empty folder")
    if not a.out.parent.is_dir():
        raise SystemExit(f"{a.out.parent} does not exist")
    frames = read_frames(a.sheets, width, height, a.frames)
    rate = load_calibration()["bytes_per_pixel"]["color_hq"]
    before = sum(atlas.frame_cost(frame[:, :, 3]) for frame in frames) * rate
    # What the packer's own writers read of a spec, so both routes ship the same layers.
    spec = SimpleNamespace(
        id=a.entity, entity_id=a.entity, mod=f"__{a.mod.strip('_')}__", line_length=max(1, min(8, SHEET_MAX_PX // width)),
        animation_speed=a.speed, projection=SimpleNamespace(ppt=TILE_PX / a.scale),
        additive=lambda name: a.additive, runs_at_loop_time=lambda count: False)
    stem = a.name or a.sheets[0].stem
    with tempfile.TemporaryDirectory(dir=a.out.parent, prefix=".split-") as folder:
        work = Path(folder)
        split = _split_pass(spec, stem, list(frames), str(work / f"{stem}.png"),
                            [v / TILE_PX for v in a.shift], {}, a.moving)
        layers = [dict(split["static"], frame_count=1, line_length=1)] if split["static"] else []
        layers += split["tiles"]
        after = 0.0
        for layer in layers:
            with Image.open(work / layer["file"]) as image:
                if max(image.size) > SHEET_MAX_PX:
                    raise SystemExit(f"{layer['file']} would be {image.size[0]}x{image.size[1]}, "
                                     f"past the engine's {SHEET_MAX_PX} px; use fewer frames")
                alpha = np.asarray(image.convert("RGBA"))[:, :, 3]
            after += rate * sum(atlas.sheet_costs(alpha, layer["width"], layer["height"],
                                                  layer["line_length"], layer["frame_count"]))
        print(f"[split] {before / MIB:.2f} -> {after / MIB:.2f} MiB in {len(layers)} layer(s); "
              f"largest rebuild error {split['stats']['error_max']:g} of 255")
        if after > before * (1 - MIN_SAVING):
            print(f"[split] nothing written: the saving is under {MIN_SAVING:.0%}")
            return False
        lua = _split_layers(spec, split, indent="  ", frames=a.frames, span=a.frames * a.repeat,
                            scale=a.scale, draw_as=a.draw_as,
                            blend_mode="additive" if a.additive else None, priority="high")
        (work / "layers.lua").write_text(f"layers = {{\n{lua}\n}}\n", encoding="utf-8", newline="\n")
        a.out.mkdir(exist_ok=True)
        for path in sorted(work.iterdir()):
            shutil.move(str(path), a.out / path.name)
    print(f"[split] wrote {a.out}")
    return True


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="split_sheet", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sheets", nargs="+", type=Path)
    p.add_argument("--frame", nargs=2, type=int, required=True, metavar=("W", "H"))
    p.add_argument("--frames", type=int, required=True)
    p.add_argument("--scale", type=float, required=True)
    p.add_argument("--speed", type=float, required=True)
    p.add_argument("--shift", nargs=2, type=float, required=True, metavar=("X", "Y"))
    p.add_argument("--mod", required=True)
    p.add_argument("--entity", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--additive", action="store_true")
    p.add_argument("--draw-as", choices=("draw_as_glow", "draw_as_light"))
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--name")
    p.add_argument("--group", nargs=6, action="append", default=[],
                   metavar=("NAME", "LEFT", "TOP", "RIGHT", "BOTTOM", "CYCLE"))
    p.add_argument("--rest", choices=("hold", "cut"), help="needed with --group")
    a = p.parse_args(argv)
    if bool(a.group) != bool(a.rest):
        p.error("--group and --rest go together")
    a.moving = MovingGroups(tuple(
        MovingGroup(name, tuple(map(float, box)), int(cycle) or None)
        for name, *box, cycle in a.group), a.rest) if a.group else None
    split_sheet(a)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

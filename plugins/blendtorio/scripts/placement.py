"""Write the normal placement evidence and optional operating loop."""

from __future__ import annotations

import argparse
import importlib
from pathlib import Path
import sys

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, loop_gif, paths  # noqa: E402
from forge.composite import _frame_with_origin, on_game_grid, outline_footprint  # noqa: E402
from forge.contract import yaw_for  # noqa: E402
from forge.views import effective_footprint, output_names  # noqa: E402


def placed(spec, out: Path, index: int = 0) -> Image.Image:
    """Frame `index` on the game's square tile grid at render size, its footprint outlined."""
    directions = output_names(spec.views, spec.directions)
    direction = directions[0] if directions else None
    subject, origin = _frame_with_origin(spec, out, index, direction)
    ppt = spec.projection.ppt
    footprint = effective_footprint(spec.tiles, yaw_for(direction)) if direction else spec.tiles
    image, origin = on_game_grid(subject, origin, footprint, ppt)
    return outline_footprint(image, origin, footprint, ppt)


def main() -> int:
    parser = argparse.ArgumentParser(prog="placement")
    parser.add_argument("build")
    parser.add_argument("--out", default=str(paths.out_dir()))
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    spec = entities.load(args.build).SPEC
    out = Path(args.out)
    dest = out / spec.id
    dest.mkdir(parents=True, exist_ok=True)
    placement = placed(spec, out)
    placement.save(dest / "placement.png")
    print(f"[placement] -> {dest / 'placement.png'}")
    if args.loop and spec.max_frames > 1:
        frames = [placed(spec, out, i).convert("RGB") for i in range(spec.max_frames)]
        target = dest / loop_gif.NAME
        delays = loop_gif.delays_ms(spec, len(frames), gif=target.suffix == ".gif")
        loop_gif.encode(frames, target, delays)
        print(f"[placement] -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

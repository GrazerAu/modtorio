"""Composite a rendered building beside vanilla neighbours, at true game size.

    python scripts/context.py my_building

This is the check that a render in isolation cannot give you. A sprite only has
to do two things in the real game: be the right size next to its neighbours, and
be distinguishable from them at a glance. Both are invisible when the thing is
alone on a flat backdrop at 4x. `forge review` writes the same board, `context.png`, into each
review packet from that packet's fresh render and the bundle's `review.json` vanilla peers; this
command boards the packed sheet in the output folder.

Everything is brought to screen pixels first -- source width times its declared
`scale` -- so the comparison is honest. Each neighbour is the whole entity the game
draws, captured once per game version (`forge.vanilla_peers`). Each stands at its
entity position on the game's square tile grid with its footprint outlined. Then the whole strip is upscaled with nearest-neighbour, so
what you are judging is genuinely what the game draws.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.composite import board, flight_offset, to_screen_at  # noqa: E402
from forge.vanilla_peers import peers  # noqa: E402
from forge.sheet import filename_for  # noqa: E402
from forge.views import output_names  # noqa: E402
from forge.workflow import require_fresh_sheets  # noqa: E402

# `review.json` `vanilla_peers` rows; the sprite is drawn, marked partial, only when the game
# cannot be asked for the whole entity.
NEIGHBOURS = [
    {"label": "stone-furnace", "entity": "stone-furnace",
     "sprite": "base/graphics/entity/stone-furnace/stone-furnace.png", "frame": [151, 146], "scale": 0.5,
     "tiles": [2, 2]},
    {"label": "assembling-machine-1", "entity": "assembling-machine-1",
     "sprite": "base/graphics/entity/assembling-machine-1/assembling-machine-1-base.png", "frame": [198, 184],
     "scale": 0.5, "tiles": [3, 3]},
]


def main() -> int:
    p = argparse.ArgumentParser(prog="context")
    p.add_argument("build")
    p.add_argument("--zoom", type=int, default=4)
    p.add_argument("--out", default=None)
    a = p.parse_args()

    mod = entities.load(a.build)
    spec = mod.SPEC
    from forge.contract import geometry, yaw_for
    from forge.views import effective_footprint

    sprite_out = paths.out_dir()
    require_fresh_sheets(a.build, spec, sprite_out)

    directions = output_names(spec.views, spec.directions)
    direction = directions[0] if directions else None
    g = geometry(spec, direction=direction)

    panels = []

    # Crop frame 0 out of the sheet. The vanilla panels below already do this;
    # ours did not, so an animated build composited its whole 24-frame sheet
    # as one image and reported a 5-tile machine at 1077 screen px.
    ours = Image.open(
        sprite_out / spec.id / filename_for(spec, "base")).convert("RGBA")
    ours = ours.crop((0, 0, g.res_x, g.res_y))
    fx, fy = flight_offset(spec, "base")
    origin = (g.res_x / 2 - g.shift_tiles[0] * spec.projection.ppt - fx,
              g.res_y / 2 - g.shift_tiles[1] * spec.projection.ppt - fy)
    footprint = effective_footprint(spec.tiles, yaw_for(direction)) if direction else spec.tiles
    image, at = to_screen_at(ours, origin, g.scale)
    panels.append((spec.id, image, footprint, at))

    for peer in peers(NEIGHBOURS, paths.factorio_data()):
        panels.append((peer.board_label, peer.image, peer.footprint, peer.origin))

    out = Path(a.out) if a.out else sprite_out / spec.id / "context.png"
    board(panels, a.zoom).convert("RGB").save(out)
    print(f"[context] -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

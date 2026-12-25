"""`loop.gif`: an animated build's every output frame, composited as the game draws them and played
as one loop, which `forge review` writes into the packet for the owner's approval.

Each frame is the review composite of every pass (shadow, body, mechanism, glow, tint), at render
size on the game's square background grid for ground buildings, at `ppt` pixels a tile, zoom 2 for a
64-ppt build. A build with several views shows them side by side. The loop plays at the declared
`animation_speed` frames a tick and 60 ticks a second: each frame's delay is its stretch of the
game's timeline rounded to the hundredths of a second a GIF stores, so frames at 0.5 alternate
30 and 40 ms and the loop lasts as long as in game. No delay is under `MIN_DELAY`, because
browsers hold a shorter one for 100 ms, so a loop faster than 50 frames a second plays slower than
in game; the record states both lengths. A prototype that scales its animation speed (a burner
generator's output, a machine's crafting speed) plays at another rate in game.

Every frame is mapped without dithering to one palette taken from all frames, so a pixel that does
not change keeps its colour index and static parts do not shimmer.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from .composite import GROUND, _frame_with_origin, on_game_grid
from .views import effective_footprint, output_names, resolve

NAME = "loop.gif"
MIN_DELAY = 20
"""Milliseconds; browsers hold a GIF delay under 20 ms for 100 ms."""


def frame_count(spec) -> int:
    """The output loop's length: the longest pass's frame count."""
    return max(spec.frames_for(name) for name in spec.passes)


def loop_frames(spec) -> list[int]:
    """Every output frame of an animated build, or none for a still one."""
    count = frame_count(spec)
    return list(range(count)) if count > 1 else []


def delays_ms(spec, count: int) -> list[int]:
    """The delay in milliseconds of each of `count` GIF frames at the declared `animation_speed`."""
    tick = 1000 / (60 * spec.animation_speed)
    edges = [10 * round(i * tick / 10) for i in range(count + 1)]
    return [max(MIN_DELAY, end - start) for start, end in zip(edges, edges[1:])]


def write(spec, raw: Path, target: Path, shadow_opacity: float = 1.0) -> dict:
    """Write `target` from the rendered frames under `raw`; returns its frames, delay and size."""
    directions = output_names(spec.views, spec.directions) or (None,)
    views = resolve(spec.views, spec.directions)
    grounded = "base" in spec.passes and not spec.flying
    pictures = []
    for index in range(frame_count(spec)):
        row = []
        for direction, view in zip(directions, views, strict=True):
            image, origin = _frame_with_origin(spec, raw, index, direction,
                                                shadow_opacity=shadow_opacity)
            if grounded:
                footprint = effective_footprint(spec.tiles, view.yaw_deg)
                image, _ = on_game_grid(image, origin, footprint, spec.projection.ppt,
                                        margin_tiles=0.25)
            row.append(image)
        picture = Image.new("RGB", (sum(i.width for i in row), max(i.height for i in row)), GROUND)
        x = 0
        for image in row:
            picture.paste(image, (x, 0), image)
            x += image.width
        pictures.append(picture)
    width, height = pictures[0].size
    montage = Image.new("RGB", (width, height * len(pictures)))
    for i, picture in enumerate(pictures):
        montage.paste(picture, (0, i * height))
    palette = montage.quantize(colors=256, method=Image.Quantize.MEDIANCUT,
                               dither=Image.Dither.NONE)
    indexed = [picture.quantize(palette=palette, dither=Image.Dither.NONE) for picture in pictures]
    delays = delays_ms(spec, len(indexed))
    indexed[0].save(target, save_all=True, append_images=indexed[1:], duration=delays, loop=0,
                    disposal=1, optimize=False)
    return {"frames": len(indexed), "delays_ms": delays, "loop_ms": sum(delays),
            "game_loop_ms": round(len(indexed) * 1000 / (60 * spec.animation_speed), 1),
            "size": [width, height], "pixels_per_tile": spec.projection.ppt}

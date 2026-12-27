"""Composite each build frame on the game grid, with views side by side.

Use lossless WebP at millisecond resolution. GIF fallback uses a shared palette and
centiseconds. Keep a 20 ms playback floor for viewers that stretch shorter delays.
"""
from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, features

from .composite import GROUND, _frame_with_origin, on_game_grid
from .views import effective_footprint, output_names, resolve

USE_WEBP = os.environ.get("FACTORIO_CAPTURE_FORMAT", "").lower() != "gif" and features.check("webp")
NAME = "loop.webp" if USE_WEBP else "loop.gif"
MIN_DELAY = 20
"""Milliseconds; browsers hold a GIF delay under 20 ms for 100 ms."""


def frame_count(spec) -> int:
    """The output loop's length: the longest pass's frame count."""
    return max(spec.frames_for(name) for name in spec.passes)


def loop_frames(spec) -> list[int]:
    """Every output frame of an animated build, or none for a still one."""
    count = frame_count(spec)
    return list(range(count)) if count > 1 else []


def delays_ms(spec, count: int, *, gif=False) -> list[int]:
    """The delay in milliseconds of each of `count` frames at the declared `animation_speed`."""
    tick = 1000 / (60 * spec.animation_speed)
    unit = 10 if gif else 1
    edges = [unit * round(i * tick / unit) for i in range(count + 1)]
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
        pictures.append(view_grid(row))
    width, height = pictures[0].size
    delays = delays_ms(spec, len(pictures), gif=target.suffix == ".gif")
    encode(pictures, target, delays)
    return {"frames": len(pictures), "delays_ms": delays, "loop_ms": sum(delays),
            "game_loop_ms": round(len(pictures) * 1000 / (60 * spec.animation_speed), 1),
            "size": [width, height], "pixels_per_tile": spec.projection.ppt}


def encode(pictures, target, delays):
    """Use the original RGB frames for WebP. Quantize only for GIF compatibility."""
    if target.suffix == ".webp":
        pictures[0].save(target, save_all=True, append_images=pictures[1:], duration=delays,
                         loop=0, lossless=True, allow_mixed=False)
        return
    if target.suffix != ".gif":
        raise ValueError(f"unsupported animation format: {target.suffix}")
    width, height = pictures[0].size
    montage = Image.new("RGB", (width, height * len(pictures)))
    for i, picture in enumerate(pictures):
        montage.paste(picture, (0, i * height))
    palette = montage.quantize(colors=256, method=Image.Quantize.MEDIANCUT,
                               dither=Image.Dither.NONE)
    indexed = [picture.quantize(palette=palette, dither=Image.Dither.NONE) for picture in pictures]
    indexed[0].save(target, save_all=True, append_images=indexed[1:], duration=delays, loop=0,
                    disposal=1, optimize=False)


def view_grid(views):
    """Wrap wide rotations at WebP's dimension limit, preserving the view order."""
    positions = []
    width = x = y = height = 0
    for image in views:
        if x and x + image.width > 16383:
            y += height
            height = x = 0
        positions.append((x, y))
        x += image.width
        width = max(width, x)
        height = max(height, image.height)
    picture = Image.new("RGB", (width, y + height), GROUND)
    for image, position in zip(views, positions):
        picture.paste(image, position, image)
    return picture

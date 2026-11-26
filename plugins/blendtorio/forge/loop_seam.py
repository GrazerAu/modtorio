"""Loop seam: does the frame after the last render as the first?

Pure numpy, so system Python can test it; `scripts/loop_seam.py` renders the two frames.

A loop can close on every vertex and every material value and still pop at its seam,
because the renderer reads more than positions: sharp-edge flags, how an n-gon is split,
per-object values such as `Object Info > Random`. A part that ends the loop on another
part's place must agree with it on all of them. Rendering decides the question directly:
render output frame `count` (the frame the game would draw after the last) and frame 0
through the pass's production settings and compare what the engine draws.

Both frames render with the rig's fixed seed, so sampling noise is the same pattern on both
and cancels where the scene is the same. Each frame is compared as its layer ships
(`as_shipped`), and the engine premultiplies sprites on load, so colour under zero alpha does
not count. A pixel counts when its change passes `split.STRONG`, the change at which the split
first ships a pixel as moving. Every animated pass is checked,
because each ships as its own layer and a seam in any one of them pops.
"""

from __future__ import annotations

import numpy as np

from . import post
from .split import STRONG, _premultiplied

LIMIT = 4
"""Pixels over `STRONG` levels that a closed loop may show. At the production 128 samples, 18
closed builds show none in any pass but the contact chamber's glow, which shows 1 (its dial
needle, 15 levels). The smallest seam seeded into the chamber, one port shroud given a live
finish, shows 81. So 4 sits 4 times over the floor and 20 times under that seam. A mismatched
sharp-edge flag alone shows 1 and passes; `review_chamber.shading_closure` finds it by part."""


def pass_frames(spec, name: str) -> tuple[int, int] | None:
    """Scene frames of output frame 0 and output frame `count`, or None for a still pass."""
    count = spec.frames_for(name)
    if count <= 1:
        return None
    return spec.source_frame(0, name), spec.source_frame(count, name)


def as_shipped(spec, name: str, frame: np.ndarray) -> np.ndarray:
    """Rendered frame `frame` of pass `name` as the seam compares it.

    An additive pass goes through the packer's own rule, `post.post`, which rebuilds alpha from
    brightness. The glow's render draws its occluders as opaque black solids, which ship
    transparent, so a drive whose loop is longer than the glow's may stand in another pose at
    the glow's frame `count` without changing what ships. A normal-blend pass ships its render's
    alpha as coverage and is compared as rendered.
    """
    if not spec.additive(name):
        return frame
    return post.post(name, frame, 1.0, post.post_mode(spec, name))


def delta(first: np.ndarray, after_last: np.ndarray) -> np.ndarray:
    """Each pixel's largest premultiplied channel change, in levels."""
    if first.shape != after_last.shape:
        raise ValueError(f"frame sizes differ: {first.shape} and {after_last.shape}")
    return np.abs(_premultiplied(first) - _premultiplied(after_last)).max(axis=2)


def seam(first: np.ndarray, after_last: np.ndarray, *, strong: int = STRONG) -> dict:
    """Compare two RGBA uint8 frames as the engine draws them."""
    change = delta(first, after_last)
    over = change > strong
    drawn = (first[..., 3] > 0) | (after_last[..., 3] > 0)
    ys, xs = np.nonzero(over)
    return {
        "pixels_over": int(over.sum()),
        "drawn_pixels": int(drawn.sum()),
        "max": round(float(change.max()), 1),
        "mean_drawn": round(float(change[drawn].mean()), 3) if drawn.any() else 0.0,
        "p999_drawn": round(float(np.percentile(change[drawn], 99.9)), 1) if drawn.any() else 0.0,
        "box": [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1] if over.any() else None,
    }


def verdict(stats: dict, *, limit: int = LIMIT) -> str:
    return "PASS" if stats["pixels_over"] <= limit else "FAIL"

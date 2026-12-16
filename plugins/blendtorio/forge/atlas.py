"""The atlas space Factorio 2.1.25 gives one sprite frame.

Measured by a sprite VRAM probe. Unless a sprite sets `flags = {"no-crop"}`, the engine
trims each frame of its requested rectangle in whole 4 px steps from each edge: a 4 px strip is dropped only when
every pixel in it has alpha 0. The kept `w x h` frame then takes `ceil4(w + 2) x ceil4(h + 2)`
atlas pixels. The trim matched all 1,450 frames of one building in the probe's crop cache. Packing
the frames into atlases is not modelled; the probe measured it at -8% to +14% of this figure.

The render fingerprint hashes the modules `run.py` imports. Keep this module out of them, so a
pricing change never invalidates a render.
"""

from __future__ import annotations

STEP = 4
PAD = 2


def ceil4(value: int) -> int:
    return -(-value // STEP) * STEP


def padded(width: int, height: int) -> int:
    """Atlas pixels a kept `width x height` frame occupies; 0 for a frame with nothing kept.
    The probe saw no all-transparent frame, so its 0 is not measured."""
    if width <= 0 or height <= 0:
        return 0
    return ceil4(width + PAD) * ceil4(height + PAD)


def trimmed(alpha) -> tuple[int, int, int, int]:
    """`(x, y, w, h)` of the frame the engine keeps, inside the frame whose alpha channel is the
    2-D array `alpha`. Each edge loses whole 4 px strips of alpha 0, counted from that edge;
    transparent pixels inside the kept box stay. `(0, 0, 0, 0)` when every pixel is alpha 0."""
    import numpy as np

    height, width = alpha.shape
    cols = np.flatnonzero(alpha.any(axis=0))
    if not len(cols):
        return 0, 0, 0, 0
    rows = np.flatnonzero(alpha.any(axis=1))
    left = int(cols[0]) // STEP * STEP
    right = (width - 1 - int(cols[-1])) // STEP * STEP
    top = int(rows[0]) // STEP * STEP
    bottom = (height - 1 - int(rows[-1])) // STEP * STEP
    return left, top, width - left - right, height - top - bottom


def frame_cost(alpha) -> int:
    """Atlas pixels of one frame: `padded` of its `trimmed` box."""
    _, _, width, height = trimmed(alpha)
    return padded(width, height)


def sheet_costs(alpha, width: int, height: int, line_length: int, frames: int) -> list[int]:
    """`frame_cost` of each of the first `frames` frames of a sheet laid out as Factorio reads
    one: `width x height` cells, `line_length` to a row, from the top left. `alpha` is the
    sheet's alpha channel. Raises ValueError when the sheet is too small to hold them."""
    rows = -(-frames // line_length)
    columns = min(frames, line_length)
    if alpha.shape[0] < rows * height or alpha.shape[1] < columns * width:
        raise ValueError(f"a {alpha.shape[1]}x{alpha.shape[0]} sheet cannot hold {frames} "
                         f"{width}x{height} frame(s) at {line_length} a row")
    costs = []
    for i in range(frames):
        row, col = divmod(i, line_length)
        costs.append(frame_cost(alpha[row * height:(row + 1) * height,
                                      col * width:(col + 1) * width]))
    return costs

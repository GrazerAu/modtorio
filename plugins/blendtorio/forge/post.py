"""Each pass's render as its Factorio layer ships. Pure numpy, no Pillow and no bpy.

`forge.sheet` packs every frame through `post`, and the checks that judge a pass as it ships,
such as the loop seam's Blender script, call it here because Blender bundles no Pillow.
"""

from __future__ import annotations

from typing import TYPE_CHECKING


from .lights import is_tint

if TYPE_CHECKING:
    import numpy as np


def post_mode(spec, name: str) -> str:
    """The `tint_mode` `post` packs pass `name` with: its tint's mode, "glow" for any other."""
    tint = spec.tint(name)
    return tint.mode if tint is not None else "glow"


def post(name: str, arr: np.ndarray, shadow_opacity: float,
         tint_mode: str = "glow") -> np.ndarray:
    """Pass `name`'s render as its layer ships. Every tint pass packs as `tint` does, in
    `tint_mode`."""
    import numpy as np
    if is_tint(name):
        name = "tint"
    if name == "base":
        return arr
    if name == "shadow":
        out = np.zeros_like(arr)
        out[:, :, 3] = (arr[:, :, 3].astype(np.float32) * shadow_opacity).clip(0, 255)
        return out
    if name == "tint" and tint_mode == "lit":
        # Lit, normal blend: the render's alpha is the coverage, as for the
        # mechanism. The engine multiplies the RGB by the recipe's tint, so it
        # ships as value alone, the render's Rec. 709 luma.
        out = arr.copy()
        luma = arr[:, :, :3].astype(np.float32) @ np.array([0.2126, 0.7152, 0.0722], np.float32)
        out[:, :, :3] = np.rint(luma).clip(0, 255).astype(arr.dtype)[:, :, None]
        out[out[:, :, 3] == 0, :3] = 0
        return out
    if name in ("glow", "tint"):
        out = arr.copy()
        # Transparent PNG pixels can retain nonzero RGB. Replacing coverage
        # with luminance resurrects that invisible background as a rectangle.
        # Standard's 8-bit black floor is also one code value: it is not glow.
        lum = (arr[:, :, :3].max(axis=2).astype(np.int16)-1).clip(0,255)
        out[:, :, 3] = np.rint(lum*arr[:, :, 3].astype(np.float32)/255).astype(np.uint8)
        if name == "tint":
            # The engine multiplies this layer by the recipe's tint, so it
            # ships as value alone: the brightest channel, as for coverage.
            out[:, :, :3] = arr[:, :, :3].max(axis=2, keepdims=True)
        out[out[:, :, 3] == 0, :3] = 0
        return out
    if name in ("mechanism", "smoke"):
        # Normal blend, not additive: the render's own alpha already IS the
        # coverage, so there is nothing to rebuild from luminance the way the
        # glow needs. Clearing RGB under zero alpha only stops the invisible
        # background bleeding grey into mipmapped edges.
        out = arr.copy()
        out[out[:, :, 3] == 0, :3] = 0
        return out
    raise ValueError(f"unknown pass {name!r}")

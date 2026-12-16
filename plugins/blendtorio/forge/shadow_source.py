"""The shadow gates' numbers: what counts as a ground plane, and how far a cast shadow reaches
against its frame.

The scene side, `forge/bl/shadow_source.py`, collects each caster's evaluated world vertices
and triangles; this module measures them, so the rules test without Blender. The rules are
`render-projection.md § What the source casts`.
"""

from __future__ import annotations

import numpy as np

GROUND_Z = 0.01
"""A face whose every vertex lies within this many tiles of z = 0 lies on the catcher."""
GROUND_AREA = 0.05
"""Square tiles of a flat object beyond the footprint that count as a ground plane."""
HEIGHT_TOL = 0.02
"""Tiles a caster may stand above `model_height` before the reach report names it."""


def ground_area(verts: np.ndarray, tris: np.ndarray, half_w: float, half_d: float) -> float:
    """Area outside the footprint of a flat object lying on the ground, such as a ground
    plane or a painted pad.

    Its faces are coplanar with the rig's catcher, so the catcher darkens under them: a dark
    sheet beyond the building that nothing casts. A solid standing on the ground is not
    measured, since its underside lies inside its own shadow.
    """
    if not len(tris) or verts[:, 2].max() >= GROUND_Z:
        return 0.0
    t = verts[tris]
    flat = np.abs(t[:, :, 2]).max(axis=1) < GROUND_Z
    c = t.mean(axis=1)
    outside = (np.abs(c[:, 0]) > half_w) | (np.abs(c[:, 1]) > half_d)
    keep = flat & outside
    if not keep.any():
        return 0.0
    k = t[keep]
    cross = np.cross(k[:, 1] - k[:, 0], k[:, 2] - k[:, 0])
    return float(np.linalg.norm(cross, axis=1).sum() / 2.0)


def cast_extent(verts: np.ndarray, offset: tuple[float, float], soft: float):
    """Ground bounds `(lo, hi)` of what these vertices cast.

    `offset` and `soft` are `sun.ground_offset(1)` and `sun.penumbra(1)`: both scale with
    height, so a vertex at height z lands `z * offset` from its foot and blurs `z * soft` in
    every direction. A vertex below ground casts from its foot.
    """
    z = np.maximum(verts[:, 2], 0.0)
    blur = z * soft
    gx, gy = verts[:, 0] + z * offset[0], verts[:, 1] + z * offset[1]
    return (np.array([(gx - blur).min(), (gy - blur).min()]),
            np.array([(gx + blur).max(), (gy + blur).max()]))


def clearances(lo, hi, g, ground_squash: float) -> dict[str, float]:
    """Tiles between the cast bounds and each border of shadow frame `g` (a
    `contract.Geometry`), measured on the ground. Negative: the frame cuts the shadow."""
    left, right = g.u_centre - g.frame_w_tiles / 2.0, g.u_centre + g.frame_w_tiles / 2.0
    south = (g.v_centre - g.frame_h_tiles / 2.0) / ground_squash
    north = (g.v_centre + g.frame_h_tiles / 2.0) / ground_squash
    return {"left": round(float(lo[0] - left), 4), "right": round(float(right - hi[0]), 4),
            "bottom": round(float(lo[1] - south), 4), "top": round(float(north - hi[1]), 4)}


def reach_problems(r: dict) -> list[str]:
    """Each side whose clearance is negative."""
    return [f"the shadow and its soft edge pass the frame's {side} border by {-value:.3f} "
            f"tiles; raise model_height to the tallest point or set shadow_margins.{side}"
            for side, value in r.get("clear", {}).items() if value < 0]


def height_note(r: dict) -> str | None:
    """The tallest caster when it stands above `model_height`. A note, not a failure: the
    frame's pad absorbs a small excess, and the clearances say whether it did."""
    if r.get("casters") and r["top"] > r["model_height"] + HEIGHT_TOL:
        return (f"{r['top_object']} stands {r['top']:.3f} tiles at frame {r['top_frame']}, "
                f"above model_height {r['model_height']:g}")
    return None

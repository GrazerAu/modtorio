"""Holdout ties: drawn faces that lie in a held-out solid's faces.

Pure numpy, so system Python can test it; `scripts/holdout_ties.py` reads the scene.

The tint, mechanism and smoke passes draw their members and make the other solids
holdouts. Where a drawn face and a holdout face share a plane, a camera ray meets both at
one distance, and which wins depends on the BVH, which changes as anything in the scene
moves. The contact chamber's pump fluid ended in its end bosses' faces, and the west
cylinder's far cap dropped out of the tint layer on frames 23, 32 and 37 of 64
(`docs/evidence/contact-chamber-composite-2026-10-09` in the control workspace, "Pump
flicker"). The fix stops the drawn part 5 mm inside the holdout face.

A tie is a point on one face, sampled at `WEIGHTS`, that lies within `DISTANCE` of the
other face, along that face's normal, with the two normals within `ANGLE_DEG` of parallel
or antiparallel. Both senses count: the pump caps faced into the bosses and the bosses
faced back.

`DISTANCE` is 1e-4 tile (0.1 mm). On OptiX at the forge camera, two overlapping quads
facing the camera resolve wrongly at separations up to 1e-5 tile and correctly from 2e-5;
lying at 45 degrees to the ray, correctly from 1e-5; at 0 and 1e-7 the winner changes with
the BVH (`codification-2026-10-11/loop/tie-scale.log` in the evidence store). 1e-4 is 10
times the largest wrong separation and 50 times below the 5 mm fix. In chamber v2 and v7
the near-parallel separations under 1 mm are v2's pump caps at 0 (608 samples), then none
below 0.14 mm, where the syringe fluid passes its nose on frame 18. That passage is 7 times
the smallest separation that always resolved correctly, and a 0.2 mm tolerance flags it.

`ANGLE_DEG` is 1 degree. Faces further from parallel come within 1e-5 of each other only
in a band 2 x 1e-5 / tan(1 degree) = 1.15 mm wide about the line where their planes meet,
0.07 px at 64 px a tile; where that line runs inside both faces they interpenetrate, which
the clearance gate owns.

`LATERAL` keeps faces that only abut in one plane, a drawn panel flush with a holdout
frame, from counting: the sample's offset to the nearest point must run along the
holdout face's normal, so the sample projects into that face and not past its edge.
"""

from __future__ import annotations

import math

import numpy as np

DISTANCE = 1e-4
"""Tile. A sample this close to the other face, along its normal, ties."""

ANGLE_DEG = 1.0
COS = math.cos(math.radians(ANGLE_DEG))

LATERAL = 1e-5
"""Tile. The largest offset across the other face's normal that still projects into it:
room for float32 error in the nearest point, ten times the spacing of a coordinate 8 to 16
tiles from the origin."""

WEIGHTS = np.array([
    [1 / 3, 1 / 3, 1 / 3],
    [2 / 3, 1 / 6, 1 / 6],
    [1 / 6, 2 / 3, 1 / 6],
    [1 / 6, 1 / 6, 2 / 3],
])
"""Barycentric samples: the centroid and one point toward each corner, all inside the
face, so a face that only shares an edge with the other is not sampled on that edge."""

MIN_AREA = 1e-12
"""Tile squared. Smaller faces have no usable normal."""


def triangles(verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """(n, 3, 3) corner positions from vertex and triangle index arrays."""
    return np.asarray(verts, float)[np.asarray(tris, np.int64)]


def normals_areas(tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Unit normals and areas; a degenerate face gets a zero normal."""
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(cross, axis=1)
    areas = length / 2
    unit = np.zeros_like(cross)
    ok = areas > MIN_AREA
    unit[ok] = cross[ok] / length[ok, None]
    return unit, areas


def samples(tri: np.ndarray) -> np.ndarray:
    """(n, len(WEIGHTS), 3) sample points inside each face."""
    return np.einsum("sk,nkd->nsd", WEIGHTS, tri)


def near_box(face_lo: np.ndarray, face_hi: np.ndarray, lo, hi,
             distance: float = DISTANCE) -> np.ndarray:
    """Faces, given by their bounds, that reach within `distance` of the box `lo`..`hi`."""
    return ((face_lo <= np.asarray(hi) + distance).all(axis=1)
            & (face_hi >= np.asarray(lo) - distance).all(axis=1))


CELL = 0.02
"""Tile. Grid cell for grouping faces, so one nearest-face query can rule out every face
whose centre lies in a cell."""


def cells(centre: np.ndarray, reach: np.ndarray, size: float = CELL):
    """Group faces by the grid cell holding their centre. Returns each cell's middle, the
    radius about it that covers every face in it with its own `reach`, and each face's
    cell index."""
    key = np.floor(np.asarray(centre) / size).astype(np.int64)
    key -= key.min(axis=0)
    span = key.max(axis=0) + 1
    flat = (key[:, 0] * span[1] + key[:, 1]) * span[2] + key[:, 2]
    unique, first, inverse = np.unique(flat, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    middle = (np.floor(np.asarray(centre)[first] / size) + 0.5) * size
    cover = np.zeros(len(unique))
    np.maximum.at(cover, inverse, np.linalg.norm(centre - middle[inverse], axis=1) + reach)
    return middle, cover, inverse


def boxes_meet(lo_a, hi_a, lo_b, hi_b, distance: float = DISTANCE) -> bool:
    return bool((np.asarray(lo_a) <= np.asarray(hi_b) + distance).all()
                and (np.asarray(lo_b) <= np.asarray(hi_a) + distance).all())


def pose_key(a_matrix, b_matrix) -> bytes:
    """What fixes every distance, angle and area between two meshes of known shape: the
    second's pose in the first's frame, and the metric of the first's frame in the world.
    A rigid move both share leaves it unchanged, so a pair that moves together is measured
    once; a scale both share changes the separation in tiles, and the key."""
    a = np.asarray(a_matrix, np.float64)
    relative = np.linalg.solve(a, np.asarray(b_matrix, np.float64))
    metric = a[:3, :3].T @ a[:3, :3]
    return (np.round(np.concatenate([relative.ravel(), metric.ravel()]), 6) + 0.0).tobytes()


def is_tie(point, normal, nearest, nearest_normal, *, distance: float = DISTANCE,
           cos: float = COS, lateral: float = LATERAL) -> bool:
    """Whether a sample with face normal `normal` ties with the face whose nearest point
    to it is `nearest`, with unit normal `nearest_normal`."""
    offset = np.asarray(point, float) - np.asarray(nearest, float)
    gap = float(np.linalg.norm(offset))
    if gap > distance:
        return False
    if abs(float(np.dot(normal, nearest_normal))) < cos:
        return False
    along = abs(float(np.dot(offset, nearest_normal)))
    return math.sqrt(max(gap * gap - along * along, 0.0)) <= lateral


def tied_area(areas: np.ndarray, tied_samples: np.ndarray) -> float:
    """Estimated tied area: each face's area times the share of its samples that tie."""
    return float((np.asarray(areas) * np.asarray(tied_samples) / len(WEIGHTS)).sum())


def verdict(ties: list) -> str:
    return "PASS" if not ties else "FAIL"

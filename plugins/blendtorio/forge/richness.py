"""Model richness: advisory numbers that tell a candidate built from plain boxes from a built one.

`forge review` writes them to the packet's `richness.json`, and `forge diag richness` measures a
build or a candidate on its own. No number here passes or fails anything: each row carries its
value and a `note` saying what it means, beside the brief's vanilla peers where the game's data
is configured.

Rows:

- `sharp_edge_share`: of the length of convex edges sharper than `SHARP_DEG`, the share with no
  bevel. An edge counts as bevelled when a bevel weight is set on it, when either face is a
  narrow chamfer (`CHAMFER_TILES` wide and the edge under `CHAMFER_MAX_DEG`), or when either
  face's material bends its normal with a Bevel shader node whose radius reads at game size
  (`rounds_at_game_size`). A BEVEL modifier is measured by its
  result: the evaluated mesh carries the chamfer faces it cut. An edge shorter than `MIN_EDGE_TILES`, far
  below a pixel, is left out.
- `primitive_objects`: objects whose evaluated mesh is an untouched plane, box, cylinder, cone or
  sphere (`primitive`), and their share of the measured surface area.
- `axis_aligned_silhouette_share`: of the alpha outline of the first view's frame at rest (the
  base with any mechanism over it, `forge.sheet.resting_frame`), the share that runs straight
  along image x or y for more than `STRAIGHT_RUN_PX`.
- `detail_gradient`: the luma gradient inside that outline eroded by `ERODE_PX`, in levels per
  pixel, and the shares of interior pixels over 8 and over 16 levels
  (`skills/forge/references/model-mechanisms.md`, Detail inside the outline).
- `untextured_materials`: render-visible materials whose node graph has no texture, attribute or
  other varying input, and their share of the measured surface area.

Both image rows read the frame at `PX_PER_TILE`, so a build rendered at another density, and a
vanilla sprite at its own scale, compare on one footing.

The rows advise. `plain_parts` blocks: per render-visible object it records the projected area at
game size and why the part reads plain (`plain_reasons`): an untouched primitive, only untextured
materials, or a box-like body (`box_like_share`) whose hard edges carry no bevel. `forge review`
turns each plain part over `MIN_PART_PX` into a finding unless `review.json` `plain_parts` waives
it with the owner's tag (`apply_waivers`). Forge's pass objects, exempt below, draw no surface
and are not judged.

`material_library` lists every material on the measured objects that carries no `LOOK` tag,
the mark a style's material library sets on each material it makes, with the objects that use it.
Forge's own objects and materials are exempt: rig objects (`FORGE_*`, among them the ground's
shadow catcher), holdouts, shadow catchers, glow-only objects (`forge_glow_only`) and smoke-only
objects (`forge_smoke_only`), engine materials (`FORGE_*`) and the vanilla heat pipe's surface (`forge_surface_view`). `forge review`
reports each one as a finding when the build's style sets `materials.library_required`, else as
an advisory, unless `review.json` `local_materials` waives it with the owner's tag
(`library_findings`).

`reserved_attributes` lists each shader node that reads a mesh attribute under a Cycles standard
attribute name, such as `heat`, which Cycles answers with its own attribute in place of the
mesh's; `forge review` reports each as an advisory (`reserved_attribute_notes`).

The Blender half is `forge/bl/richness.py`; it measures the evaluated scene through the pure
functions here. Pixel work runs in system Python, where Pillow is.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
import json
import math
from pathlib import Path
import re
from . import worker_admission as workers
import subprocess
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


SCHEMA = 1
NAME = "richness.json"

SHARP_DEG = 60.0
"""A convex edge whose faces turn more than this reads as a hard edge."""
CHAMFER_TILES = 0.04
"""A face narrower than this across a hard edge is a chamfer, about 2.5 px at 64 px per tile."""
CHAMFER_MAX_DEG = 85.0
"""A chamfer turns less than a right angle; a plate's 90-degree side is not one."""
PX_PER_TILE = 64
MIN_EDGE_TILES = 1 / (16 * PX_PER_TILE)
"""A sixteenth of a pixel at `PX_PER_TILE`, about 0.001 tiles: a shorter edge is not a hard edge.
The slivers a clamped bevel leaves, 1e-7 to 1e-5 tiles long, fall far below it, and a part
bevelled everywhere else read as 100% unbevelled on their length alone. A visible curve's
segments stay above it: a bolt 0.02 tiles across on 32 segments has edges of 0.002 tiles."""
STRAIGHT_RUN_PX = 16
SHADER_BEVEL_MIN_PX = 1.0
"""A shader Bevel rounds an edge only where its radius spans this many pixels at game size
(`GAME_PX_PER_TILE`), the size the shipped sprite is drawn at: a narrower rounding falls inside
the edge's own pixel and the edge still reads square. One project's library bent every surface's
normal through a 0.02-tile Bevel, 0.64 px at game size, and counting it passed every part."""
LOOK = "forge_look"
"""The material property a style's material library sets on each material it makes, such as
`my-project/mud_plaster@1`."""
ENGINE_PREFIX = "FORGE_"
"""Forge's own objects and materials: the rig and the pass materials it adds."""
"""A quarter tile at `PX_PER_TILE`: an outline run longer than this is a straight edge."""
ERODE_PX = 3
WORST = 5

PRIMITIVE_KINDS = ("plane", "box", "cylinder", "cone", "sphere")

GAME_PX_PER_TILE = 32
"""Factorio's screen pixels per tile at zoom 1 (`forge.contract.TILE_PX`): game size."""
MIN_PART_PX = 16.0
"""A part whose projection covers fewer game-size pixels than this, a 4 by 4 px patch, is not
judged plain: it has no room for the one-pixel bevel highlight and the texture variation the
plain-part check asks for, so its plainness cannot read in game."""
BOX_TOLERANCE_DEG = 5.0
"""A face within this of one of three perpendicular axes faces along the box's frame. A
battered wall leaning more than this is not box-like."""
BOX_LIKE_SHARE = 0.9
"""The share of surface area facing along one perpendicular frame that makes a body box-like."""
UNBEVELLED_SHARE = 0.9
"""A box-like part with at least this share of its hard edge length unbevelled is unbevelled:
bevelling one or two edges of a box does not stop it reading as a box."""

VARYING_NODES = frozenset({
    "ATTRIBUTE", "VERTEX_COLOR", "AMBIENT_OCCLUSION", "NEW_GEOMETRY", "OBJECT_INFO", "UVMAP",
    "TEX_COORD", "LAYER_WEIGHT", "FRESNEL", "WIREFRAME", "SCRIPT", "POINT_INFO",
    "PARTICLE_INFO", "HAIR_INFO", "CURVES_INFO", "LIGHT_PATH",
})
"""Shader node types whose output varies over a surface; every `TEX_*` node is one too."""


# ------------------------------------------------------------------------------- materials

def rounds_at_game_size(radius: float | None) -> bool:
    """Whether a shader Bevel of `radius` tiles rounds an edge visibly in game."""
    return radius is not None and radius * GAME_PX_PER_TILE >= SHADER_BEVEL_MIN_PX


def varies(node_types) -> bool:
    """Whether a material graph with these upstream node types varies over its surface."""
    return any(t.startswith("TEX_") or t in VARYING_NODES for t in node_types)


# -------------------------------------------------------------------------------- geometry

def _by_size(faces) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Faces grouped by corner count: `{k: (face indices, (m, k) vertex indices)}`."""
    import numpy as np
    groups: dict[int, list[int]] = {}
    for i, face in enumerate(faces):
        groups.setdefault(len(face), []).append(i)
    return {k: (np.array(ids), np.array([faces[i] for i in ids], dtype=np.int64))
            for k, ids in groups.items() if k >= 3}


def _face_geometry(verts: np.ndarray, faces) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each face's unit normal (Newell's method), area and centroid."""
    import numpy as np
    count = len(faces)
    normals, areas, centres = np.zeros((count, 3)), np.zeros(count), np.zeros((count, 3))
    for ids, corners in _by_size(faces).values():
        p = verts[corners]
        q = np.roll(p, -1, axis=1)
        n = np.stack([np.sum((p[..., 1] - q[..., 1]) * (p[..., 2] + q[..., 2]), axis=1),
                      np.sum((p[..., 2] - q[..., 2]) * (p[..., 0] + q[..., 0]), axis=1),
                      np.sum((p[..., 0] - q[..., 0]) * (p[..., 1] + q[..., 1]), axis=1)], axis=1)
        length = np.linalg.norm(n, axis=1)
        areas[ids] = length / 2.0
        normals[ids] = n / np.where(length > 0, length, 1.0)[:, None]
        centres[ids] = p.mean(axis=1)
    return normals, areas, centres


def edge_sharpness(verts, faces, bevel_weight: dict | None = None,
                   rounded_faces=()) -> dict:
    """The hard convex edges of one mesh, in world units, and how many of them are bevelled.

    `verts` are world positions and `faces` vertex index tuples. `bevel_weight` maps an edge
    `(low, high)` vertex pair to its weight; `rounded_faces` are face indices whose material
    rounds edges in the shader. Edges with other than two faces, and edges shorter than
    `MIN_EDGE_TILES`, are skipped."""
    import numpy as np
    verts = np.asarray(verts, dtype=float)
    normals, areas, centres = _face_geometry(verts, faces)
    starts, ends, owners = [], [], []
    for ids, corners in _by_size(faces).values():
        starts.append(corners.ravel())
        ends.append(np.roll(corners, -1, axis=1).ravel())
        owners.append(np.repeat(ids, corners.shape[1]))
    if not starts:
        return {"sharp_length": 0.0, "unbevelled_length": 0.0, "area": 0.0}
    a, b, owner = np.concatenate(starts), np.concatenate(ends), np.concatenate(owners)
    low, high = np.minimum(a, b), np.maximum(a, b)
    key = low * (len(verts) + 1) + high
    order = np.argsort(key, kind="stable")
    key, low, high, owner = key[order], low[order], high[order], owner[order]
    first = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    counts = np.diff(np.r_[first, len(key)])
    pairs = first[counts == 2]
    f, g = owner[pairs], owner[pairs + 1]
    lo, hi = low[pairs], high[pairs]
    cosine = np.clip(np.einsum("ij,ij->i", normals[f], normals[g]), -1.0, 1.0)
    mid = (verts[lo] + verts[hi]) / 2.0
    # Convex: the second face lies behind the first face's plane. A crease or a flat run is not
    # an outside edge.
    convex = np.einsum("ij,ij->i", normals[f], centres[g] - mid) < -1e-9
    length = np.linalg.norm(verts[lo] - verts[hi], axis=1)
    hard = convex & (cosine < math.cos(math.radians(SHARP_DEG))) & (length >= MIN_EDGE_TILES)
    angle = np.degrees(np.arccos(cosine))
    narrow = np.minimum(areas[f], areas[g]) / np.where(length > 0, length, 1.0) < CHAMFER_TILES
    bevelled = (angle < CHAMFER_MAX_DEG) & narrow
    if rounded_faces:
        rounded = np.zeros(len(faces), dtype=bool)
        rounded[list(rounded_faces)] = True
        bevelled |= rounded[f] | rounded[g]
    if bevel_weight:
        weighted = {k for k, w in bevel_weight.items() if w > 0}
        bevelled |= np.array([(int(x), int(y)) in weighted for x, y in zip(lo, hi)], dtype=bool)
    return {"sharp_length": float(length[hard].sum()),
            "unbevelled_length": float(length[hard & ~bevelled].sum()),
            "area": float(areas.sum())}


def _levels(values: np.ndarray, tolerance: float) -> list[np.ndarray]:
    """Indices of `values` grouped into levels no wider than `tolerance`."""
    import numpy as np
    order = np.argsort(values)
    groups, current = [], [order[0]]
    for previous, index in zip(order, order[1:]):
        if values[index] - values[previous] > tolerance:
            groups.append(np.array(current))
            current = []
        current.append(index)
    groups.append(np.array(current))
    return groups


def _equidistant(points: np.ndarray, centre: np.ndarray, tolerance: float = 0.01) -> bool:
    import numpy as np
    radii = np.linalg.norm(points - centre, axis=1)
    mean = float(radii.mean())
    return mean > 0 and float(np.abs(radii - mean).max()) <= tolerance * mean


def _ring(points: np.ndarray, axis: int, centre: np.ndarray, scale: float):
    """A level's ring: `(radius, count)` of its points around `centre` across `axis`, with at
    most one point on the axis, or None when the points are not one even ring."""
    import numpy as np
    other = [i for i in range(3) if i != axis]
    radii = np.linalg.norm(points[:, other] - centre[other], axis=1)
    on_axis = radii <= 1e-4 * scale
    ring = radii[~on_axis]
    if on_axis.sum() > 1:
        return None
    if not len(ring):
        return 0.0, 0
    mean = float(ring.mean())
    if float(np.abs(ring - mean).max()) > 0.01 * mean:
        return None
    return mean, len(ring)


def primitive(verts, faces) -> str | None:
    """Which untouched primitive a mesh is, in its own coordinates, or None.

    A plane is one polygon; a box is eight vertices and six quads whose normals pair off
    opposite; a cylinder or cone is two levels along an axis, each one even ring of at least five
    points (or a single apex), with at most one cap centre each; a sphere has every vertex the
    same distance from its centre, after scaling each axis to its extent for an ellipsoid, on a
    sphere that touches its bounds. A loop cut, an extrusion, a bevel or any edit breaks the
    pattern."""
    import numpy as np
    verts = np.asarray(verts, dtype=float)
    count = len(verts)
    if count < 3 or not faces:
        return None
    sizes = [len(face) for face in faces]
    if len(faces) == 1:
        return "plane"
    if count == 8 and len(faces) == 6 and all(size == 4 for size in sizes):
        normals, _, _ = _face_geometry(verts, faces)
        unpaired = list(range(6))
        while unpaired:
            first = unpaired.pop()
            match = next((j for j in unpaired if np.dot(normals[first], normals[j]) < -0.999), None)
            if match is None:
                break
            unpaired.remove(match)
        else:
            return "box"
    low, high = verts.min(axis=0), verts.max(axis=0)
    scale = float(np.max(high - low))
    if scale <= 0:
        return None
    centre = (low + high) / 2.0
    for axis in range(3):
        levels = _levels(verts[:, axis], 1e-4 * scale)
        if len(levels) != 2:
            continue
        rings = [_ring(verts[level], axis, centre, scale) for level in levels]
        if any(r is None for r in rings):
            continue
        counts = sorted(n for _, n in rings)
        if counts[1] < 5 or counts[0] not in (0, counts[1]) or len(faces) > 3 * counts[1] + 2:
            continue
        (r1, _), (r2, _) = rings
        if abs(r1 - r2) <= 0.01 * max(r1, r2):
            return "cylinder"
        return "cone"
    if count >= 12 and len(faces) >= 20:
        half = (high - low) / 2.0
        if np.all(half > 0) and (_spherical(verts - centre, half)
                                 or _spherical((verts - centre) / half, np.ones(3))):
            return "sphere"
    return None


def _spherical(points: np.ndarray, half: np.ndarray) -> bool:
    """Whether points about their bounds' centre lie on one sphere that touches those bounds.
    Any box's corners, bevelled or turned, and the ends of a capped tube are equidistant from
    the centre too, but they lie well outside the sphere through the bounds' nearest faces; a
    tessellated sphere's vertices reach within 15 percent of its bounds on every axis."""
    import numpy as np
    radii = np.linalg.norm(points, axis=1)
    return _equidistant(points, np.zeros(3)) and float(radii.mean()) <= 1.25 * float(half.min())


def projected_area(verts, faces, tilt_deg: float) -> float:
    """The area, in square tiles, that a mesh's camera-facing faces cover through the shipping
    camera at `tilt_deg` (`forge.bl.rig.camera`, yaw 0). Faces hidden behind the mesh's own front
    still count, so a folded mesh reads larger than its outline; a closed convex one is exact."""
    import numpy as np
    verts = np.asarray(verts, dtype=float)
    if not len(faces):
        return 0.0
    normals, areas, _ = _face_geometry(verts, faces)
    t = math.radians(tilt_deg)
    view = np.array([0.0, math.sin(t), -math.cos(t)])
    facing = -(normals @ view)
    return float((areas * np.clip(facing, 0.0, None)).sum())


def box_like_share(verts, faces) -> float:
    """The largest share of a mesh's surface area whose faces point along one set of three
    perpendicular axes, within `BOX_TOLERANCE_DEG`. A box, a loop-cut box or a stepped block
    scores 1; a cylinder about a half; a sphere little. The frame is tried from each of the
    largest faces, so a body rotated in edit mode is measured in its own frame."""
    import numpy as np
    verts = np.asarray(verts, dtype=float)
    if not len(faces):
        return 0.0
    normals, areas, _ = _face_geometry(verts, faces)
    total = float(areas.sum())
    if total <= 0:
        return 0.0
    aligned = math.cos(math.radians(BOX_TOLERANCE_DEG))
    across = math.sin(math.radians(BOX_TOLERANCE_DEG))
    order = np.argsort(-areas)
    best = 0.0
    tried: list[np.ndarray] = []
    for first in order[:8]:
        a = normals[first]
        if not areas[first] or any(abs(float(a @ t)) >= aligned for t in tried):
            continue
        tried.append(a)
        side = next((i for i in order if areas[i] and abs(float(normals[i] @ a)) <= across), None)
        if side is None:
            helper = np.eye(3)[int(np.argmin(np.abs(a)))]
            b = helper - (helper @ a) * a
        else:
            b = normals[side] - (normals[side] @ a) * a
        b = b / np.linalg.norm(b)
        frame = np.stack([a, b, np.cross(a, b)])
        along = np.abs(normals @ frame.T).max(axis=1) >= aligned
        best = max(best, float(areas[along].sum()) / total)
    return best


# ---------------------------------------------------------------------------------- images

def _runs(mask: np.ndarray) -> np.ndarray:
    """Lengths of the True runs along each row of `mask`."""
    import numpy as np
    padded = np.pad(mask.astype(np.int8), ((0, 0), (1, 1)))
    step = np.diff(padded, axis=1)
    starts, ends = np.nonzero(step == 1)[1], np.nonzero(step == -1)[1]
    return ends - starts


def axis_aligned_share(alpha: np.ndarray, run_px: int = STRAIGHT_RUN_PX) -> float | None:
    """Of the outline of `alpha` over half, the share in straight runs along x or y longer than
    `run_px`. The outline is the pixel edges between inside and outside, so a diagonal is a
    staircase of short runs. None when nothing is opaque."""
    import numpy as np
    inside = np.pad(np.asarray(alpha) >= 128, 1)
    if not inside.any():
        return None
    total = straight = 0
    for along_x in (True, False):
        grid = inside if along_x else inside.T
        above, below = grid[:-1], grid[1:]
        for boundary in (above & ~below, below & ~above):
            runs = _runs(boundary)
            total += int(runs.sum())
            straight += int(runs[runs > run_px].sum())
    return straight / total if total else None


def detail_gradient(rgba: np.ndarray) -> dict | None:
    """The luma gradient inside the alpha outline eroded by `ERODE_PX`, as
    `model-mechanisms.md` measures it: mean levels per pixel and the shares of interior pixels
    over 8 and over 16 levels. None when no interior is left."""
    import numpy as np
    f = np.asarray(rgba, dtype=np.float32)
    inside = f[..., 3] > 127
    luma = np.where(inside, 0.2126 * f[..., 0] + 0.7152 * f[..., 1] + 0.0722 * f[..., 2], 0)
    mask = inside
    for _ in range(ERODE_PX):
        mask = (mask & np.roll(mask, 1, 0) & np.roll(mask, -1, 0)
                & np.roll(mask, 1, 1) & np.roll(mask, -1, 1))
    gx = (np.roll(luma, -1, 1) - np.roll(luma, 1, 1)) / 2
    gy = (np.roll(luma, -1, 0) - np.roll(luma, 1, 0)) / 2
    g = np.hypot(gx, gy)[mask]
    if not g.size:
        return None
    return {"grad_mean": round(float(g.mean()), 2),
            "share_over_8": round(float((g > 8).mean()), 3),
            "share_over_16": round(float((g > 16).mean()), 3)}


def normalised(image, px_per_tile: float):
    """`image` resampled to `PX_PER_TILE`, as an RGBA array."""
    import numpy as np
    from PIL import Image
    image = image.convert("RGBA")
    factor = PX_PER_TILE / float(px_per_tile)
    if abs(factor - 1.0) > 1e-6:
        image = image.resize((max(1, round(image.width * factor)),
                              max(1, round(image.height * factor))), Image.Resampling.LANCZOS)
    return np.asarray(image)


def image_rows(rgba: np.ndarray) -> dict:
    """The two image rows of one frame already at `PX_PER_TILE`."""
    share = axis_aligned_share(rgba[..., 3])
    return {"axis_aligned_silhouette_share": None if share is None else round(share, 3),
            "detail_gradient": detail_gradient(rgba)}


def frame_rows(frame: Path, ppt: float) -> dict:
    from PIL import Image
    with Image.open(frame) as image:
        return image_rows(normalised(image, ppt))


def peer_rows(peers: list[dict], data: Path | None) -> tuple[dict, list[str], list[str]]:
    """The image rows of each `review.json` vanilla peer, by label, why any is missing, and
    which were measured as a partial sprite and why. Without the game's data there are no peers
    and no reasons: the column is left out.

    A peer is the whole entity `context.png` draws (`forge.vanilla_peers`), taken at the game's
    zoom 2 (`vanilla_peers.DENSE_PX`), with its shadow cleared (`vanilla_peers.body`) as the
    candidate's base frame has none. A partial sprite peer is its sprite at its own scale."""
    from PIL import Image
    from . import vanilla_peers
    if data is None:
        return {}, [], []
    rows, missing, partial = {}, [], []
    found = {}
    try:
        found = dict(zip(range(len(peers)), vanilla_peers.peers(peers, data)))
    except Exception:  # a row without art fails the batch; each row is then read alone
        for i, row in enumerate(peers):
            try:
                found[i] = vanilla_peers.peers([row], data)[0]
            except Exception as exc:
                found[i] = exc
    for i, row in enumerate(peers):
        label = row.get("label", row.get("sprite", "?"))
        try:
            peer = found[i]
            if isinstance(peer, Exception):
                raise peer
            if not peer.partial:
                rows[label] = image_rows(normalised(vanilla_peers.body(peer.dense), vanilla_peers.DENSE_PX))
                continue
            partial.append(f"{label}: {peer.record['partial_reason']}")
            relative = Path(row["sprite"])
            w, h = row["frame"]
            crop = tuple(row.get("crop", [0, 0, w, h]))
            with Image.open(data / relative) as sheet:
                image = sheet.convert("RGBA").crop(crop)
            # A sprite at `scale` s draws 32 / s of its pixels per tile.
            rows[label] = image_rows(normalised(image, 32.0 / float(row["scale"])))
        except Exception as exc:  # a peer that cannot be read is named, not fatal
            missing.append(f"{label}: {type(exc).__name__}: {exc}")
    return rows, missing, partial


# ----------------------------------------------------------------------------- the record

def _share(part: float, whole: float) -> float | None:
    return round(part / whole, 3) if whole > 0 else None


def _beside(value: float | None, peers: list[float]) -> str:
    if value is None or not peers:
        return ""
    low, high = min(peers), max(peers)
    where = ("below every peer" if value < low else "above every peer" if value > high
             else "within the peers' range")
    span = f"{low:g}" if low == high else f"{low:g} to {high:g}"
    return f"; {where} ({span})"


_TRAILING_NUMBER = re.compile(r"(?:[\s._-]*\d+)+$")
_OWNER_TAG = re.compile(r"\[owner \d{4}-\d{2}-\d{2}[^\]]*\]\s*$")


def stem(name: str) -> str:
    """An object name without its trailing numbers: `Door lintel 2` and `Brick.012` are parts of
    `Door lintel` and `Brick`."""
    return _TRAILING_NUMBER.sub("", name).strip() or name


def plain_reasons(row: dict) -> list[str]:
    """Why one measured object reads as a plain part, or nothing."""
    reasons = []
    if row["primitive"]:
        reasons.append(f"untouched {row['primitive']}")
    if row["flat"]:
        names = ", ".join(row["materials"]) or "no material"
        reasons.append(f"only untextured materials ({names})")
    unbevelled = _share(row["unbevelled_length"], row["sharp_length"])
    if (row["box_like"] >= BOX_LIKE_SHARE and unbevelled is not None
            and unbevelled >= UNBEVELLED_SHARE):
        reasons.append(f"box-like ({row['box_like']:.0%} of its surface on one axis frame) with "
                       f"{unbevelled:.0%} of its hard edge length unbevelled")
    return reasons


def plain_rows(objects: list[dict]) -> list[dict]:
    """Each measured object's plain-part row: its projected area at game size, whether it is
    judged (large enough and not a pass object that draws no surface), and why it reads plain."""
    rows = []
    for o in objects:
        px = o["projected_area"] * GAME_PX_PER_TILE ** 2
        rows.append({"object": o["name"], "projected_px": round(px, 1),
                     "judged": px >= MIN_PART_PX and not o.get("library_exempt"),
                     "primitive": o["primitive"],
                     "flat_materials": o["flat"], "materials": o["materials"],
                     "box_like": round(o["box_like"], 3),
                     "unbevelled_share": _share(o["unbevelled_length"], o["sharp_length"]),
                     "reasons": plain_reasons(o)})
    return rows


def waiver_owned(reason) -> bool:
    """Whether a `review.json` waiver ends with the owner's tag, `[owner YYYY-MM-DD ...]`."""
    return isinstance(reason, str) and bool(_OWNER_TAG.search(reason))


def _owned(field: str, waivers: dict, covers: str) -> tuple[dict, list[str]]:
    """The waivers in `review.json` `field` that end with the owner's tag, and a finding for each
    that does not, since a waiver without the owner's words waives nothing."""
    owned, findings = {}, []
    for key, reason in waivers.items():
        if waiver_owned(reason):
            owned[key] = reason
        else:
            findings.append(f"review.json {field} waiver {key!r} has no [owner YYYY-MM-DD] "
                            f"tag, so it waives nothing; {covers} needs the owner's words")
    return owned, findings


def _waiver_for(name: str, owned: dict) -> str | None:
    """The first owned waiver key that is `name` or an `fnmatch` glob matching it."""
    return next((k for k in owned if k == name or fnmatchcase(name, k)), None)


def apply_waivers(rows: list[dict], waivers: dict) -> tuple[list[str], list[str], dict]:
    """The blocking findings for the plain parts `review.json` `plain_parts` does not waive, the
    advisories, and the waivers applied by object name. A key is an object name or an `fnmatch`
    glob; its reason must end with the owner's tag, or the waiver is itself a finding and waives
    nothing. Each row it covers records the waiver."""
    owned, findings = _owned("plain_parts", waivers, "a plain part")
    applied, used = {}, set()
    for row in rows:
        if not row["judged"] or not row["reasons"]:
            continue
        key = _waiver_for(row["object"], owned)
        if key is None:
            findings.append(f"plain part {row['object']}: {'; '.join(row['reasons'])}; "
                            f"{row['projected_px']:g} px at game size. Give it a profile, "
                            "bevelled edges and a textured material, or waive it in review.json "
                            "plain_parts with the owner's words")
            continue
        used.add(key)
        row["waived"] = {"pattern": key, "reason": owned[key]}
        applied[row["object"]] = row["waived"]
    advisories = [f"review.json plain_parts waiver {key!r} matches no plain part; remove it"
                  for key in owned if key not in used]
    return findings, advisories, applied


def material_library(scene: dict) -> dict:
    """The materials on the measured objects that carry no `LOOK`, each with the objects that use
    it and their count, the looks the tagged ones name, and what was exempt. `required` and
    `style` start unset; `forge review` fills them from the build's style."""
    looks = scene.get("materials", {})
    users: dict[str, list[str]] = {}
    exempt = {}
    for row in scene.get("objects", []):
        if row.get("library_exempt"):
            exempt[row["name"]] = row["library_exempt"]
            continue
        for name in row.get("materials", []):
            users.setdefault(name, []).append(row["name"])
    engine = sorted(name for name in users if looks.get(name, {}).get("engine"))
    tagged = {name: looks[name]["look"] for name in sorted(users)
              if name not in engine and looks.get(name, {}).get("look")}
    untagged = [{"material": name, "count": len(objects), "objects": sorted(objects)}
                for name, objects in sorted(users.items()) if name not in engine and name not in tagged]
    return {"required": None, "style": None, "untagged": untagged, "tagged": tagged,
            "exempt": {"objects": exempt, "materials": engine,
                       "rig": scene.get("skipped", {}).get("rig", [])}}


def library_findings(record: dict, required: bool, style: str | None,
                     waivers: dict | None = None) -> tuple[list[str], list[str]]:
    """The findings and advisories for `record`'s `material_library`, with the requirement
    recorded in it. Each untagged material that `review.json` `local_materials` does not waive is
    a finding when the build's style requires its library, else an advisory. A waiver key is a
    material name or an `fnmatch` glob; its reason must end with the owner's tag, or the waiver is
    itself a finding and waives nothing. One that matches no untagged material is an advisory.
    Each row it covers records the waiver."""
    library = record["material_library"]
    library["required"], library["style"] = required, style
    owned, findings = _owned("local_materials", waivers or {}, "a local material")
    lines, used = [], set()
    for row in library["untagged"]:
        key = _waiver_for(row["material"], owned)
        if key is not None:
            used.add(key)
            row["waived"] = {"pattern": key, "reason": owned[key]}
            continue
        lines.append(f"material {row['material']} carries no {LOOK} tag, so it is not from "
                     f"{style or 'a style'}'s material library; used by {row['count']} "
                     "object(s): " + ", ".join(row["objects"]))
    unused = [f"review.json local_materials waiver {key!r} matches no untagged material; "
              "remove it" for key in owned if key not in used]
    return (findings + lines, unused) if required else (findings, lines + unused)


def outline_row(frame: dict | None, peers: dict, frame_note: str | None = None) -> dict:
    """The `axis_aligned_silhouette_share` row from the frame's image rows and each peer's
    (`frame_rows`, `peer_rows`): the share, the peers' shares and a one-line note placing the
    share among them. `forge review --preview` prints it without the scene measurement."""
    silhouette = (frame or {}).get("axis_aligned_silhouette_share")
    peer_silhouette = {name: peers[name]["axis_aligned_silhouette_share"] for name in sorted(peers)}
    row = {"value": silhouette, "run_px": STRAIGHT_RUN_PX, "px_per_tile": PX_PER_TILE}
    if peers:
        row["peers"] = peer_silhouette
    row["note"] = (frame_note or "no opaque outline") if silhouette is None else (
        f"{silhouette:.0%} of the outline runs straight along x or y for more than "
        f"{STRAIGHT_RUN_PX} px at {PX_PER_TILE} px per tile"
        + _beside(silhouette, [v for v in peer_silhouette.values() if v is not None]))
    return row


def summarise(scene: dict, frame: dict | None, peers: dict, peer_gaps: list[str],
              frame_note: str | None = None) -> dict:
    """The `richness.json` rows from the Blender scene measurement (`forge.bl.richness.measure`),
    the frame's image rows and each peer's."""
    objects = scene.get("objects", [])
    total_area = sum(o["area"] for o in objects)
    sharp = sum(o["sharp_length"] for o in objects)
    unbevelled = sum(o["unbevelled_length"] for o in objects)
    worst_edges = sorted((o for o in objects if o["unbevelled_length"] > 0),
                         key=lambda o: -o["unbevelled_length"])[:WORST]
    value = _share(unbevelled, sharp)
    rows = {"sharp_edge_share": {
        "value": value, "sharp_length": round(sharp, 3), "unbevelled_length": round(unbevelled, 3),
        "note": ("no hard convex edge to measure" if value is None else
                 f"{value:.0%} of hard convex edge length (over {SHARP_DEG:g} degrees) has no "
                 "bevel; unbevelled hard edges are the main tell of a model built from boxes"),
        "worst": [{"object": o["name"], "unbevelled_length": round(o["unbevelled_length"], 3),
                   "share": _share(o["unbevelled_length"], o["sharp_length"])}
                  for o in worst_edges]}}

    plain = sorted((o for o in objects if o.get("primitive")), key=lambda o: -o["area"])
    value = _share(sum(o["area"] for o in plain), total_area)
    rows["primitive_objects"] = {
        "value": value, "count": len(plain), "objects": len(objects), "measure": "surface area",
        "note": (f"{len(plain)} of {len(objects)} objects are untouched primitives, "
                 f"{value or 0:.0%} of the surface; a primitive part needs shaping, bevels or "
                 "detail to read as built"),
        "worst": [{"object": o["name"], "kind": o["primitive"],
                   "area_share": _share(o["area"], total_area)} for o in plain[:WORST * 2]]}

    peer_names = sorted(peers)
    rows["axis_aligned_silhouette_share"] = outline_row(frame, peers, frame_note)

    gradient = (frame or {}).get("detail_gradient")
    peer_gradient = {name: peers[name]["detail_gradient"] for name in peer_names}
    row = dict(gradient or {"grad_mean": None, "share_over_8": None, "share_over_16": None})
    row["px_per_tile"] = PX_PER_TILE
    if peers:
        row["peers"] = peer_gradient
    row["note"] = (frame_note or "no interior inside the eroded outline") if gradient is None else (
        f"mean luma gradient {gradient['grad_mean']:g} levels per pixel inside the outline, "
        f"{gradient['share_over_8']:.0%} of it over 8 levels; seams, bolts, ribs and dark gaps "
        "raise it, smooth masses and soft bevels lower it"
        + _beside(gradient["grad_mean"], [v["grad_mean"] for v in peer_gradient.values() if v]))
    rows["detail_gradient"] = row

    materials = scene.get("materials", {})
    flat = sorted(((name, m) for name, m in materials.items() if not m["varies"]),
                  key=lambda item: -item[1]["area"])
    value = _share(sum(m["area"] for _, m in flat), total_area)
    rows["untextured_materials"] = {
        "value": value, "count": len(flat), "materials_measured": len(materials),
        "note": (f"{len(flat)} of {len(materials)} materials have a constant colour and no "
                 f"texture, noise or other varying input, {value or 0:.0%} of the surface"),
        "worst": [{"material": name, "surface_share": _share(m["area"], total_area)}
                  for name, m in flat[:WORST]]}
    record = {"schema": SCHEMA, "advisory": True, "rows": rows,
              "plain_parts": {"blocking": True, "threshold_px": MIN_PART_PX,
                              "px_per_tile": GAME_PX_PER_TILE, "objects": plain_rows(objects)},
              "objects_measured": len(objects), "skipped": scene.get("skipped", {}),
              "material_library": material_library(scene)}
    if peer_gaps:
        record["peers_missing"] = peer_gaps
    for key in ("reserved_attributes", "reserved_attributes_error"):
        if scene.get(key):
            record[key] = scene[key]
    return record


def reserved_attribute_notes(record: dict) -> list[str]:
    """An advisory per shader node in `record` that reads a mesh attribute under a Cycles
    standard attribute name (`forge.finish.CYCLES_STANDARD_ATTRIBUTES`), which renders Cycles'
    value, not the mesh's, and one when the scan failed (`reserved_attributes_error`).
    `forge review` reports each; none blocks."""
    from .finish import reserved_attribute_note

    notes = [reserved_attribute_note(row) for row in record.get("reserved_attributes", [])]
    if record.get("reserved_attributes_error"):
        notes.append("Cycles standard attribute names not checked: "
                     + record["reserved_attributes_error"])
    return notes


def manifest_entry(record: dict) -> dict:
    """The packet manifest's `richness`: each row's numbers and note, without the offenders, and
    the plain parts with the waivers applied."""
    entry = {name: {k: v for k, v in row.items() if k != "worst"}
             for name, row in record["rows"].items()}
    plain = record.get("plain_parts")
    if plain:
        flagged = [r for r in plain["objects"] if r["judged"] and r["reasons"]]
        entry["plain_parts"] = {
            "threshold_px": plain["threshold_px"],
            "plain": [r["object"] for r in flagged if "waived" not in r],
            "waived": {r["object"]: r["waived"] for r in flagged if "waived" in r}}
    library = record.get("material_library")
    if library:
        entry["material_library"] = {
            "required": library["required"], "style": library["style"],
            "untagged": {row["material"]: row["count"] for row in library["untagged"]
                         if "waived" not in row},
            "waived": {row["material"]: row["waived"] for row in library["untagged"]
                       if "waived" in row}}
    return entry


def _number(value) -> str:
    return "-" if value is None else f"{value:g}"


def table(record: dict) -> str:
    """A short text table of the rows, the peers beside the candidate when measured."""
    rows = record["rows"]
    peers = sorted(rows["axis_aligned_silhouette_share"].get("peers", {}))
    gradient = rows["detail_gradient"]
    lines = [("row", "candidate", *peers)]
    lines.append(("sharp_edge_share", _number(rows["sharp_edge_share"]["value"]), *[""] * len(peers)))
    plain = rows["primitive_objects"]
    lines.append(("primitive_objects", f"{_number(plain['value'])} ({plain['count']}/{plain['objects']})",
                  *[""] * len(peers)))
    silhouette = rows["axis_aligned_silhouette_share"]
    lines.append(("axis_aligned_silhouette_share", _number(silhouette["value"]),
                  *[_number(silhouette["peers"][p]) for p in peers]))
    for key in ("grad_mean", "share_over_8", "share_over_16"):
        lines.append((f"detail_gradient {key}", _number(gradient[key]),
                      *[_number((gradient["peers"][p] or {}).get(key)) for p in peers]))
    flat = rows["untextured_materials"]
    lines.append(("untextured_materials", f"{_number(flat['value'])} ({flat['count']})",
                  *[""] * len(peers)))
    widths = [max(len(line[i]) for line in lines) for i in range(len(lines[0]))]
    text = ["richness (advisory)"]
    text += ["  " + "  ".join(cell.ljust(width) for cell, width in zip(line, widths)).rstrip()
             for line in lines]
    for name in ("sharp_edge_share", "primitive_objects", "untextured_materials"):
        worst = rows[name].get("worst") or []
        if worst:
            label = "material" if name == "untextured_materials" else "object"
            text.append(f"  worst {name}: " + ", ".join(w[label] for w in worst))
    for gap in record.get("peers_missing", []):
        text.append(f"  peer not measured: {gap}")
    for note in record.get("peers_partial", []):
        text.append(f"  peer measured as a partial sprite: {note}")
    plain = [r for r in record.get("plain_parts", {}).get("objects", [])
             if r["judged"] and r["reasons"]]
    if plain:
        text.append(f"plain parts (blocking in forge review), over "
                    f"{record['plain_parts']['threshold_px']:g} px at game size")
        text += [f"  {r['object']}: {'; '.join(r['reasons'])}"
                 + (f" (waived: {r['waived']['reason']})" if "waived" in r else "")
                 for r in plain]
    library = record.get("material_library") or {}
    if library.get("untagged"):
        verdict = "blocking" if library.get("required") else "advisory"
        if all("waived" in row for row in library["untagged"]):
            verdict = "all waived"
        text.append(f"materials without a {LOOK} tag ({verdict})")
        text += [f"  {row['material']}: {row['count']} object(s): {', '.join(row['objects'])}"
                 + (f" (waived: {row['waived']['reason']})" if "waived" in row else "")
                 for row in library["untagged"]]
    notes = reserved_attribute_notes(record)
    if notes:
        text.append("Cycles standard attribute names read from the mesh (advisory)")
        text += [f"  {note}" for note in notes]
    return "\n".join(text)


# ------------------------------------------------------------------------------ measuring

ROOT = Path(__file__).resolve().parents[1]

_SCENE_EXPR = (
    "import sys; sys.path.insert(0, {root!r}); "
    "from forge.bl import richness; richness.main({out!r}, {build!r}, {source!r})")


def measure_scene(build: str | None, source: Path | None, blender: str | None = None) -> dict:
    """The Blender half: open `source` (else prepare `build`'s declared source) in headless
    Blender and measure its render-visible meshes. Nothing is saved."""
    from . import gates
    exe = blender or gates.blender()
    if not Path(exe).is_file():
        raise RuntimeError(f"Blender not found: {exe}")
    with tempfile.TemporaryDirectory() as scratch:
        out = Path(scratch) / "scene.json"
        expr = _SCENE_EXPR.format(root=str(ROOT), out=str(out), build=build,
                                  source=str(source) if source else None)
        result = workers.run([exe, "-b", "--factory-startup", "--python-exit-code", "1",
                                 "--python-expr", expr], stage="richness", capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=False)
        if result.returncode or not out.is_file():
            raise RuntimeError("richness scene measurement failed: "
                               + (result.stderr or result.stdout)[-1200:])
        return json.loads(out.read_text(encoding="utf-8"))


_PARTS_EXPR = (
    "import sys; sys.path.insert(0, {root!r}); "
    "from forge.bl import richness; "
    "richness.parts_main({out!r}, {build!r}, {source!r}, {groups!r}, {receipt!r}, {focus!r})")


def render_parts(build: str, source: Path | None, groups: dict[str, list[str]], out: Path,
                 blender: str | None = None, focus: dict[str, dict] | None = None) -> dict:
    """Render the close-up of each part group, `{slug: [object names]}`, to `out/<slug>.png` in
    headless Blender (`forge.bl.evidence.part_closeups`), each narrowed by its `focus` row
    (`review.json` `part_focus`), and return per slug what it framed or the error that stopped
    it."""
    from . import gates
    exe = blender or gates.blender()
    if not Path(exe).is_file():
        raise RuntimeError(f"Blender not found: {exe}")
    with tempfile.TemporaryDirectory() as scratch:
        wanted, receipt = Path(scratch) / "groups.json", Path(scratch) / "parts.json"
        wanted.write_text(json.dumps(groups), encoding="utf-8")
        aims = Path(scratch) / "focus.json" if focus else None
        if aims is not None:
            aims.write_text(json.dumps(focus), encoding="utf-8")
        expr = _PARTS_EXPR.format(root=str(ROOT), out=str(out), build=build,
                                  source=str(source) if source else None,
                                  groups=str(wanted), receipt=str(receipt),
                                  focus=str(aims) if aims else None)
        result = workers.run([exe, "-b", "--factory-startup", "--python-exit-code", "1",
                                 "--python-expr", expr], stage="richness-parts", capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=False)
        if result.returncode or not receipt.is_file():
            raise RuntimeError("part close-ups failed: " + (result.stderr or result.stdout)[-1200:])
        return json.loads(receipt.read_text(encoding="utf-8"))


def factorio_data_or_none() -> Path | None:
    from . import paths
    try:
        return paths.factorio_data()
    except FileNotFoundError:
        return None


def measure(build: str | None, source: Path | None, frame: Path | None, ppt: float,
            peers: list[dict]) -> dict:
    """The whole record: the scene's rows, the frame's and, where the game's data is
    configured, each vanilla peer's."""
    scene = measure_scene(build, source)
    frame_note = None
    image = None
    if frame is not None and Path(frame).is_file():
        image = frame_rows(Path(frame), ppt)
    else:
        frame_note = "no rendered base frame to measure"
    peer_data, gaps, partial = peer_rows(peers, factorio_data_or_none())
    record = summarise(scene, image, peer_data, gaps, frame_note)
    if partial:
        record["peers_partial"] = partial
    record["frame"] = str(frame) if image is not None else None
    record["source"] = str(source) if source else None
    return record


def write(record: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8", newline="\n")

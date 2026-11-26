"""A building's heat pipes in game against the vanilla heat pipe beside them
(`scripts/ingame/heat_pipe_shot.py`).

Shots are at zoom 2, `PPT` pixels a tile, where a sprite pixel at scale s spans `2 s` shot pixels.
`heat_mask` marks the shot pixels under the opaque part of the building's heat layer. A socket is
the footprint tile of a heat connection; a run's tiles are the vanilla heat pipes laid on it. A
line is a pixel row of a run across the screen, from an east or west connection, or a pixel column
of a run up it, counted from its tile's edge. `matched` compares each socket line with the same
line of the vanilla run's straight tiles, weighted by the socket's pixels on it; `noise_floor`
reads vanilla's own pixels where the sockets sit along the run. A socket pixel is interior when both its
neighbours along the run are heat pipe too: a socket with few shows only tube edges, so its reading
is not of the copper.

Standard library and numpy only, so tests import it without the game.
"""

from __future__ import annotations

import math

import numpy as np

PPT = 64                                  # shot pixels per tile at zoom 2
ZOOM = 2
OPAQUE = 128
CLAMP = slice(25, 43)                     # vanilla's clamp, along the run
WEIGHTS = np.array([0.2126, 0.7152, 0.0722])
SIDES = {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}
ORIENTATION = {"north": "vertical", "south": "vertical", "east": "horizontal", "west": "horizontal"}
AXIS = {"horizontal": 0, "vertical": 1}   # the image axis a line index runs down
REFERENCE = {"horizontal": ("east", "west"), "vertical": ("south", "north")}


def resample(alpha: np.ndarray, f: float) -> np.ndarray:
    """A layer's alpha at `f` shot pixels per sprite pixel: each k by k block's mean where f is
    1/k, each pixel repeated where f is whole."""
    alpha = np.asarray(alpha, np.float64)
    if math.isclose(f, 1):
        return alpha
    if f < 1 and math.isclose(1 / f, round(1 / f)):
        k = round(1 / f)
        h, w = alpha.shape[0] // k * k, alpha.shape[1] // k * k
        return alpha[:h, :w].reshape(h // k, k, w // k, k).mean((1, 3))
    if f > 1 and math.isclose(f, round(f)):
        return np.repeat(np.repeat(alpha, round(f), 0), round(f), 1)
    raise ValueError(f"a sprite pixel spans {f} shot pixels; only a whole number or its inverse is placed")


def to_px(point, corner, ppt: int = PPT) -> tuple[float, float]:
    """A world point in the shot whose top left is the world point `corner`."""
    return (point[0] - corner[0]) * ppt, (point[1] - corner[1]) * ppt


def heat_mask(layers: list, alphas: dict, entity, corner, shape, zoom: int = ZOOM) -> tuple[np.ndarray, int]:
    """The shot pixels under the opaque part of the heat layer, and how many such pixels fall
    outside the shot. `layers` are the helper mod's records (filename, width, height, x, y, shift,
    scale, shadow, light); `alphas` maps each filename to its file's alpha. Shadow layers are left
    out, and light layers too unless the layer has nothing else."""
    mask = np.zeros(shape, bool)
    clipped = 0
    drawn = [l for l in layers if not l["shadow"]]
    for layer in [l for l in drawn if not l.get("light")] or drawn:
        x, y, w, h = layer["x"], layer["y"], layer["width"], layer["height"]
        a = resample(alphas[layer["filename"]][y:y + h, x:x + w], layer["scale"] * zoom) > OPAQUE
        cx, cy = to_px((entity[0] + layer["shift"][0], entity[1] + layer["shift"][1]), corner, 32 * zoom)
        x0, y0 = round(cx - a.shape[1] / 2), round(cy - a.shape[0] / 2)
        ys, xs = np.nonzero(a)
        ys, xs = ys + y0, xs + x0
        inside = (ys >= 0) & (ys < shape[0]) & (xs >= 0) & (xs < shape[1])
        mask[ys[inside], xs[inside]] = True
        clipped += int((~inside).sum())
    return mask, clipped


def tile_of(entity, offset) -> tuple[int, int]:
    """The world tile, by its top left corner, holding the point `offset` tiles from `entity`."""
    return math.floor(entity[0] + offset[0]), math.floor(entity[1] + offset[1])


def box(tile, corner, ppt: int = PPT) -> tuple[int, int]:
    """A tile's top left pixel in the shot."""
    x, y = to_px(tile, corner, ppt)
    return round(x), round(y)


def vanilla_mask(alphas: list, orientation: str) -> np.ndarray:
    """The pixels opaque in every variant of vanilla's straight heat pipe, clear of the clamp."""
    m = np.all([np.asarray(a) > OPAQUE for a in alphas], 0)
    if orientation == "horizontal":
        m[:, CLAMP] = False
    else:
        m[CLAMP, :] = False
    return m


def lines(rgb: np.ndarray, tiles: list, masks: list, corner, orientation: str) -> dict:
    """Each line's pixels over `tiles`, each taken where its `PPT` square mask is set."""
    axis = AXIS[orientation]
    out = {}
    for tile, m in zip(tiles, masks):
        x0, y0 = box(tile, corner)
        block = rgb[y0:y0 + PPT, x0:x0 + PPT]
        for k in range(PPT):
            sel, px = (m[k, :], block[k, :]) if axis == 0 else (m[:, k], block[:, k])
            if sel.any():
                out.setdefault(k, []).append(px[sel])
    return {k: np.concatenate(v) for k, v in out.items()}


def crop(mask: np.ndarray, tile, corner) -> np.ndarray:
    x0, y0 = box(tile, corner)
    out = np.zeros((PPT, PPT), bool)
    part = mask[max(y0, 0):y0 + PPT, max(x0, 0):x0 + PPT]
    out[max(-y0, 0):max(-y0, 0) + part.shape[0], max(-x0, 0):max(-x0, 0) + part.shape[1]] = part
    return out


def interior(mask: np.ndarray, orientation: str) -> np.ndarray:
    """Mask pixels whose two neighbours along the run are set: along x for a run across the
    screen, along y for one up it."""
    along = 1 if orientation == "horizontal" else 0
    m = np.asarray(mask, bool)
    before, after = np.zeros_like(m), np.zeros_like(m)
    if along == 1:
        before[:, 1:], after[:, :-1] = m[:, :-1], m[:, 1:]
    else:
        before[1:], after[:-1] = m[:-1], m[1:]
    return m & before & after


def matched(socket: dict, vanilla: dict) -> dict | None:
    """The socket's lines against vanilla's, weighted by the socket's pixels on each: both means,
    the mean absolute line error in luminance, the pixels and the lines."""
    keys = sorted(k for k in socket if k in vanilla)
    if not keys:
        return None
    n = np.array([len(socket[k]) for k in keys], float)
    s = np.array([socket[k].mean(0) for k in keys])
    v = np.array([vanilla[k].mean(0) for k in keys])
    err = np.abs(s @ WEIGHTS - v @ WEIGHTS)
    return {"socket": (n @ s / n.sum()).round(1).tolist(), "vanilla": (n @ v / n.sum()).round(1).tolist(),
            "line error": round(float(n @ err / n.sum()), 1), "pixels": int(n.sum()), "lines": len(keys)}


def noise_floor(rgb: np.ndarray, tiles: list, vm: np.ndarray, sockets: list, corner, orientation: str) -> float | None:
    """The line error vanilla's own pixels would show in the sockets: on each socket line, vanilla
    read only where the sockets sit along the run, each position counted once per socket covering
    it, against vanilla's whole line, weighted by the socket's pixels on it. Vanilla's straight
    tiles are alike clear of the clamp, so this is the shading and speckle along the run that a
    socket's few pixels sample. `sockets` are the socket masks in tile coordinates."""
    count = np.sum([np.asarray(m, int) for m in sockets], 0)
    if AXIS[orientation] == 1:
        count = count.T
    vm_ = vm if AXIS[orientation] == 0 else vm.T
    whole = lines(rgb, tiles, [vm] * len(tiles), corner, orientation)
    n, err = [], []
    for k in range(PPT):
        sel = (count[k] > 0) & vm_[k]
        if k not in whole or not sel.any():
            continue
        lum, weight = 0.0, 0.0
        for t in tiles:
            x0, y0 = box(t, corner)
            block = rgb[y0:y0 + PPT, x0:x0 + PPT]
            line = block[k] if AXIS[orientation] == 0 else block[:, k]
            lum += float((line[sel] @ WEIGHTS) @ count[k][sel])
            weight += float(count[k][sel].sum())
        n.append(count[k].sum())
        err.append(abs(lum / weight - whole[k].mean(0) @ WEIGHTS))
    if not n:
        return None
    return round(float(np.dot(n, err) / np.sum(n)), 1)


def reference(runs: dict, orientation: str) -> tuple[str, list] | None:
    """The run vanilla is read from for an orientation, and its straight tiles, all but the
    ending: east before west across the screen, south before north up it, since a north run may
    lie under the building."""
    for side in REFERENCE[orientation]:
        if side in runs and len(runs[side]) >= 3:
            return side, runs[side][:-1]
    return None


def shot_problems(shots: dict) -> list[str]:
    """What fails the in-game check over `measure`'s rows, keyed by shot: a socket orientation
    whose line error is above its noise floor, and one with no vanilla run to read against. An
    `edge only` orientation is not one of them: it is `shot_skips`', neither passed nor failed."""
    problems = []
    for name, shot in shots.items():
        for orientation in ("horizontal", "vertical"):
            row = shot.get(orientation)
            if not row:
                continue
            label = f"{name} {orientation}"
            if row.get("reference") is None or row.get("noise floor") is None or "line error" not in row:
                problems.append(f"{label}: unmeasured, no vanilla run of three straight pipes to read against")
            elif row["edge only"]:
                continue
            elif row["line error"] > row["noise floor"]:
                problems.append(f"{label}: line error {row['line error']} above the noise floor "
                                f"{row['noise floor']}")
    return problems


def shot_skips(shots: dict) -> list[str]:
    """The socket orientations the in-game check cannot measure, keyed by shot: those whose sockets
    are `edge only`, with too little tube inside them to read. Each is reported "not measurable:
    edge-only" and neither passes nor fails (owner, 2026-10-17); the review board judges it by
    eye, and the shot's other orientations are still measured."""
    skips = []
    for name, shot in shots.items():
        for orientation in ("horizontal", "vertical"):
            row = shot.get(orientation)
            if row and row.get("reference") is not None and row.get("noise floor") is not None                     and "line error" in row and row["edge only"]:
                skips.append(f"{name} {orientation}: not measurable: edge-only ({row['interior pixels']} of "
                             f"{row['pixels']} pixels interior)")
    return skips


def measure(rgb: np.ndarray, mask: np.ndarray, corner, sockets: dict, runs: dict, vanilla: dict) -> dict:
    """One shot: the whole heat layer's mean, and per orientation the sockets against the vanilla
    run's straight tiles. `sockets` and `runs` map orientations and sides to world tiles, a run's
    from the building outward; `vanilla` maps each orientation to its `vanilla_mask`. A socket is
    `edge only` when under a third of its compared pixels are interior, so its tube shows less
    than three pixels along the run."""
    rgb = np.asarray(rgb, np.float64)[..., :3]
    whole = rgb[mask]
    out = {"whole": {"mean": whole.mean(0).round(1).tolist(), "luminance": round(float((whole @ WEIGHTS).mean()), 1),
                     "pixels": int(len(whole))}}
    for orientation, tiles in sockets.items():
        ref = reference(runs, orientation)
        if ref is None or not tiles:
            out[orientation] = {"sockets": len(tiles), "reference": None}
            continue
        side, rtiles = ref
        vm = vanilla[orientation]
        socket = lines(rgb, tiles, [crop(mask, t, corner) for t in tiles], corner, orientation)
        van = lines(rgb, rtiles, [vm] * len(rtiles), corner, orientation)
        inner = interior(mask, orientation)
        inside = lines(rgb, tiles, [crop(inner, t, corner) for t in tiles], corner, orientation)
        row = matched(socket, van) or {"pixels": 0}
        row.update({"sockets": len(tiles), "reference": side, "reference tiles": len(rtiles),
                    "interior pixels": int(sum(len(v) for k, v in inside.items() if k in van)),
                    "noise floor": noise_floor(rgb, rtiles, vm, [crop(mask, t, corner) for t in tiles], corner,
                                               orientation)})
        row["edge only"] = row["interior pixels"] < row["pixels"] / 3
        out[orientation] = row
    return out

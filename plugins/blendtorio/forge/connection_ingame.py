"""Crops for the in-game connection shot (`scripts/ingame/connection_shot.py`).

The shot places one building per facing in a row, and its mirrored twin in a second row when the
prototype can flip, one square cell each; every fluid connection gets a straight run of vanilla
pipes from its target tile. The game writes one screenshot per time of day at zoom 2, 64 px a
tile, centred on the grid, and an `evidence.json` of each building's position and connections in
world tiles. These helpers turn those positions into the shot's pixels and name what they cut.
"""

from __future__ import annotations

PPT = 64
EDGE = {(0, -1): "N", (1, 0): "E", (0, 1): "S", (-1, 0): "W"}


def xy(v) -> tuple[float, float]:
    """A position as the game's JSON writes it, `{x, y}` or `[x, y]`."""
    return (float(v["x"]), float(v["y"])) if isinstance(v, dict) else (float(v[0]), float(v[1]))


def pixel(world, centre, size_px, ppt: int = PPT) -> tuple[float, float]:
    """The shot pixel a world point draws at; `centre` is the world point at the shot's centre."""
    (x, y), (cx, cy) = xy(world), xy(centre)
    return (x - cx) * ppt + size_px[0] / 2, (y - cy) * ppt + size_px[1] / 2


def window(world, tiles: float, centre, size_px, ppt: int = PPT) -> tuple[int, int, int, int]:
    """The pixel box (x0, y0, x1, y1) of a square `tiles` wide centred on a world point."""
    px, py = pixel(world, centre, size_px, ppt)
    half = tiles * ppt / 2
    return round(px - half), round(py - half), round(px + half), round(py + half)


def edge(run) -> str:
    """The edge a connection faces out of: its target tile less its own, as an initial."""
    (px, py), (tx, ty) = xy(run["position"]), xy(run["target"])
    return EDGE[(round(tx - px), round(ty - py))]


def seam(run) -> tuple[float, float]:
    """The tile edge between a connection's tile and its target tile, where the body's art meets
    the pipe's flange."""
    (px, py), (tx, ty) = xy(run["position"]), xy(run["target"])
    return (px + tx) / 2, (py + ty) / 2


def label(cell, run=None) -> str:
    """`N`, `mE`: the facing's initial, `m` for a mirrored building; with a run, its fluid box and
    the edge it faces out of, `mE box 2 W`."""
    name = ("m" if cell.get("mirror") else "") + cell["facing"][0].upper()
    return name if run is None else f"{name} box {run['box']} {edge(run)}"


def runs(cell) -> list:
    """A cell's connections, in fluid box order; the game writes an empty list as `{}`."""
    found = cell.get("runs") or []
    found = list(found.values()) if isinstance(found, dict) else list(found)
    return sorted(found, key=lambda r: (r["box"], edge(r)))

"""Sockets: the part of a building that a pipe goes into, cut from the game's own machines. Used by extract.py.

A pipe that just stops at the edge of a building looks pasted on. The game always gives it a bolted plate, a hood or a welded neck on
the shell. Each socket here gives a picture and how far its middle sits from the middle of the tile outside, in pixels. That is
how the game places its own.
"""
import math

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates
from scipy.spatial import cKDTree

from kit import cut, grade, outline, solid

WORD = {"N": "north", "E": "east", "S": "south", "W": "west"}
FACE = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0)}
PIPE = 38       # how wide the game's pipe is

# Welded necks on the oil refinery: which way it faces, the side, tiles along it, and the outline from the middle of the refinery.
NECKS = {
    "weld": ("north", "S", -1, [(-84, 138), (-82, 130), (-75, 124), (-67, 121.5), (-58, 124), (-49, 130), (-44, 138), (-40, 145),
                                (-38, 154), (-39, 164), (-48, 173), (-57, 177), (-74, 177), (-84, 172), (-91, 162), (-92, 152),
                                (-88, 144)]),
    "west cone": ("west", "W", 2, [(-164, 100), (-151, 100), (-151, 104), (-142, 105), (-134, 111), (-126, 123), (-120, 134),
                                   (-122, 142), (-132, 146), (-151, 146), (-151, 156), (-164, 156)]),
    "east tail": ("east", "E", 2, [(150, 101), (164, 101), (164, 157), (150, 157), (150, 147), (130, 146), (114, 138), (106, 128),
                                   (104, 120), (120, 116), (132, 109), (150, 107)]),
}


def values(im):
    return np.asarray(im).astype(float)


def image(a):
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def shell(im, mask, paint, gain, keep):
    """Paint the part of a socket that belongs to the building. The bolts and the flange stay steel."""
    a, g, m = values(im), values(grade(im, paint, keep, gain)), mask[..., None]
    a[..., :3] = a[..., :3] * (1 - m) + g[..., :3] * m
    return image(a)


class Sockets:
    """Only tube needs upright and level. They are the game's straight pipes:

        straight = lambda way: solid(parts.frame("base/pipe/pipe-straight-" + way, 128, 128), 150)
        Sockets(parts, straight("vertical"), straight("horizontal"))
    """

    def __init__(self, parts, upright=None, level=None):
        self.parts = parts
        if upright and level:
            self.barrel_up, self.barrel_across = values(upright)[46:74, 45:84, :3], values(level)[43:83, 46:82, :3]

    def plate(self, side, paint, gain=1.25):
        """The assembling machine's square bolted plate. For flat walls."""
        name = "base/assembling-machine-3/assembling-machine-3-pipe-" + side
        im, (_, _, x, y, _) = solid(self.parts.sheet(name), 110), self.parts.layout(name)
        red, green, blue = (values(im)[..., k] + 4 for k in range(3))
        most = np.maximum(red, green)
        ours = np.clip((green / red - 0.8) / 0.08, 0, 1) * np.clip((0.66 - blue / most) / 0.1, 0, 1)
        if side == "S":         # the short neck in the middle stays steel
            ys, xs = np.mgrid[0:im.height, 0:im.width]
            rim = np.clip((np.hypot((xs - 31) / 25.0, (ys - 34) / 27.0) - 1) * 12, 0, 1) * (ys < 49)
            ours = np.maximum(rim, ours * np.clip((green - red + 1) / 3, 0, 1))
        return shell(im, np.clip(gaussian_filter(ours, 0.6) * 1.5, 0, 1), paint, gain, 0), (2 * x, 2 * y)

    def hood(self, side, paint, gain=1.2):
        """The electromagnetic plant's round hood. For curved shells."""
        name = "space-age/electromagnetic-plant/pipe-connections/electromagnetic-plant-pipe-" + WORD[side]
        im, (_, _, x, y, _) = solid(self.parts.sheet(name), 120), self.parts.layout(name)
        ys, xs = np.mgrid[0:im.height, 0:im.width]
        if side == "S":
            mask = np.clip((np.hypot((xs - 26.5) / 27.5, (ys - 34) / 21.5) - 1) * 12 + 0.5, 0, 1) * (ys < 34)
        elif side == "W":
            trim = outline(im.size, [(0, 0), (14, 3), (24, 12), (31, 20), (31, 33), (26, 42), (16, 50), (0, 52)], 0.6)
            im.putalpha(image(values(im.getchannel("A")) * values(trim) / 255))
            mask = np.clip((xs - 10.5) / 1.5, 0, 1)
        else:
            mask = np.clip((18.5 - xs) / 1.5, 0, 1)
        return shell(im, mask, paint, gain, 0.25), (2 * x, 2 * y)

    def neck(self, name, paint=(1, 1, 1), gain=1.0, keep=1.0):
        """A welded neck from the refinery."""
        turn, side, along, points = NECKS[name]
        whole = f"base/oil-refinery/{turn}/oil-refinery-{turn}"
        im, (w, h, x, y, _) = self.parts.frame(whole), self.parts.layout(whole)
        ox, oy = w / 2 - 2 * x, h / 2 - 2 * y           # the middle of the refinery in its own picture
        points = [(px + ox, py + oy) for px, py in points]
        part = cut(im, points, 0.6)
        left, top = int(min(p[0] for p in points)) - ox, int(min(p[1] for p in points)) - oy
        fx, fy = FACE[side]
        tile = (fx * 192 if fx else along * 64, fy * 192 if fy else along * 64)
        return grade(part, paint, keep, gain), (left + part.width / 2 - tile[0], top + part.height / 2 - tile[1])

    def ring(self, side):
        """One flange seen from the side, for a level pipe that ends on this side."""
        x = 32 if side == "W" else 84
        im = self.parts.frame("base/pipe/pipe-ending-" + ("left" if side == "W" else "right"), 128, 128)
        a = values(solid(im, 150).crop((x, 34, x + 12, 92)))
        fade = np.clip((np.arange(12) + 0.5) / 5, 0, 1)         # the pipe behind it blends into the bent one
        a[..., 3] *= fade[::-1] if side == "W" else fade
        return image(a)

    def look(self, barrel, axis, s, u):
        """The colour s pixels along a pipe and u across it, from -1 to 1."""
        n, w = barrel.shape[axis], barrel.shape[1 - axis]
        t = np.mod(s, 2 * n - 2)
        t, across = np.where(t < n, t, 2 * n - 2 - t), (u + 1) / 2 * (w - 1)
        at = [t, across] if axis == 0 else [across, t]
        return np.stack([map_coordinates(barrel[..., k], at, order=1, mode="nearest") for k in range(3)], -1)

    def tube(self, size, points, bends, wide):
        """The game's straight pipe along any path. Each spot is lit like the upright or the level pipe, by which way it runs.
        It starts as wide as the game's pipe and narrows to its own width just past the flange."""
        ys, xs = np.mgrid[0:size[1], 0:size[0]] + 0.5
        d, i = cKDTree(points).query(np.stack([xs, ys], -1).reshape(-1, 2))
        d, i = d.reshape(xs.shape), i.reshape(xs.shape)
        run = np.gradient(points, axis=0)
        run /= np.hypot(*run.T)[:, None]
        length = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(points, axis=0).T))])
        ox, oy, k = xs - points[i, 0], ys - points[i, 1], PIPE / wide
        r = wide / 2 + (PIPE - wide) / 2 * np.clip(1.3 - length[i] / 16, 0, 1)
        past = ox * run[i, 0] + oy * run[i, 1]
        out = ((i == 0) & (past < -0.6)) | ((i == len(points) - 1) & (past > 0.6))
        u = np.clip(d / r, 0, 1)
        up = (run[i, 1] ** 2)[..., None]
        colour = (self.look(self.barrel_up, 0, length[i] * k, np.where(ox >= 0, 1, -1) * u) * up
                  + self.look(self.barrel_across, 1, length[i] * k, np.where(oy >= 0, 1, -1) * u) * (1 - up))
        for b in bends:         # a weld at each end of a bend
            q = length[i] - length[b]
            weld, shine = np.exp(-(q / 0.8) ** 2) * 0.5, np.exp(-((q - 1.6) / 0.9) ** 2) * 0.18
            colour = colour * (1 - weld[..., None]) + 140 * shine[..., None]
        # Rust near each end and each weld, as the game's pipes have beside their flanges.
        speck = gaussian_filter(np.random.default_rng(2).random(xs.shape), 1.5)
        speck = np.clip((speck - speck.min()) / (speck.max() - speck.min()) * 2.2 - 0.4, 0, 1)
        near = np.min([abs(length[i] - at) / far for at, far in [(0, 26), (length[-1], 8), *((length[b], 5) for b in bends)]], axis=0)
        rust = (np.exp(-near ** 2) * (0.35 + 0.65 * speck))[..., None]
        colour *= 1 - rust * (1 - np.array([0.86, 0.62, 0.42]))
        return image(np.dstack([colour, np.clip((r - d) * 1.2 + 0.5, 0, 1) * ~out * 255]))


def path(corners, radius, step=0.5):
    """Straight runs joined by round bends. Gives the points along it and where each bend starts and stops."""
    out, bends = [np.array(corners[0], float)], []

    def line(b):
        a = out[-1]
        n = int(np.hypot(*(b - a)) / step)
        out.extend(a + (b - a) * k / n for k in range(1, n + 1))

    for a, b, c in zip(corners, corners[1:], corners[2:]):
        a, b, c = (np.array(p, float) for p in (a, b, c))
        u, v = (a - b) / np.hypot(*(a - b)), (c - b) / np.hypot(*(c - b))
        half = math.acos(np.clip(u @ v, -1, 1)) / 2
        reach, turn = radius / math.tan(half), math.pi - 2 * half
        line(b + u * reach)
        bends.append(len(out) - 1)
        mid = b + (u + v) / np.hypot(*(u + v)) * radius / math.sin(half)
        p, q, n = b + u * reach - mid, b + v * reach - mid, int(radius * turn / step)
        out.extend(mid + (p * math.sin(turn * (1 - k / n)) + q * math.sin(turn * k / n)) / math.sin(turn) for k in range(1, n + 1))
        bends.append(len(out) - 1)
    line(np.array(corners[-1], float))
    return np.array(out), bends

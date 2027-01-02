"""Cutting, joining and lighting helpers for kitbashed buildings.

Import these in a mod's own generator, or read cuts.py and extract.py for worked examples. Everything works at
64 pixels a tile on a canvas centred on the building. Nothing here writes to the game folder.
"""
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter
from scipy.ndimage import gaussian_filter

LANCZOS = Image.LANCZOS


class Missing(Exception):
    """A donor sheet this Factorio install does not have, or has in another version."""


class Parts:
    """Sheets read from a Factorio data folder. Give usable, a set of paths such as base/graphics/entity/a/a.png, to refuse others."""

    def __init__(self, data, usable=None):
        self.data, self.usable = Path(data), usable

    def path(self, name, end):
        mod, rest = name.split("/", 1)
        sheet = f"{mod}/graphics/entity/{rest}.png"
        if self.usable is not None and sheet not in self.usable:
            raise Missing(sheet)
        return self.data / mod / "graphics/entity" / (rest + end)

    @lru_cache(None)
    def sheet(self, name):
        """A whole game sheet. name is like base/steam-engine/steam-engine-V."""
        return Image.open(self.path(name, ".png")).convert("RGBA")

    def frame(self, name, w=None, h=None, i=0, columns=1):
        im = self.sheet(name)
        if not w:
            return im.copy()
        x, y = i % columns * w, i // columns * h
        return im.crop((x, y, x + w, y + h))

    @lru_cache(None)
    def layout(self, name):
        """Frame size, shift and columns, from the .lua file beside a newer sheet."""
        text = self.path(name, ".lua").read_text()
        one = lambda key: int(re.search(key + r" = (\d+)", text).group(1))
        x, y = re.search(r"by_pixel\(\s*([-\d.]+),\s*([-\d.]+)\)", text).groups()
        return one("width"), one("height"), float(x), float(y), one("line_length")

    def moving(self, base, layers, i):
        """A still sprite with the game's own moving layers put back on it."""
        still, (_, _, bx, by, _) = self.frame(base), self.layout(base)
        for name in layers:
            w, h, x, y, columns = self.layout(name)
            at = (round(still.width / 2 + (x - bx) * 2 - w / 2), round(still.height / 2 + (y - by) * 2 - h / 2))
            layer = Image.new("RGBA", still.size)
            layer.paste(self.frame(name, w, h, i, columns), at)
            still = Image.alpha_composite(still, layer)
        return still


def solid(im, floor=70):
    """Drop the faint shadow and dirt around a donor part."""
    a = np.asarray(im).astype(float)
    a[..., 3] = np.clip((a[..., 3] - floor) * 255 / (255 - floor), 0, 255)
    return Image.fromarray(a.astype("uint8"))


def outline(size, points, soft=0.7):
    m = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    ImageDraw.Draw(m).polygon([(x * 4, y * 4) for x, y in points], fill=255)
    m = m.resize(size, LANCZOS)
    return m.filter(ImageFilter.GaussianBlur(soft)) if soft else m


def cut(im, points, soft=0.7, holes=()):
    """One part out of a donor sprite: the inside of a polygon in the donor's own pixels, trimmed to its box."""
    m = outline(im.size, points, soft)
    for hole in holes:
        m = ImageChops.multiply(m, ImageChops.invert(outline(im.size, hole, soft)))
    out = solid(im)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), m))
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return out.crop((int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1))


def stitch(size, *pieces):
    """Pieces of donors on one strip. Each is (donor, polygon, sideways move). Later pieces lap over earlier ones."""
    out = Image.new("RGBA", size)
    for im, points, move in pieces:
        part = solid(im)
        part.putalpha(ImageChops.multiply(part.getchannel("A"), outline(im.size, points, 0.5)))
        layer = Image.new("RGBA", size)
        layer.paste(part, (move, 0))
        out = Image.alpha_composite(out, layer)
    return out


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def flip(im):
    return im.transpose(Image.FLIP_LEFT_RIGHT)


def resize(im, k):
    return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), LANCZOS)


def light(im, left=1.0, right=1.0, top=1.0, bottom=1.0):
    a = np.asarray(im).astype(float)
    h, w = a.shape[:2]
    g = np.linspace(left, right, w)[None, :] * np.linspace(top, bottom, h)[:, None]
    a[..., :3] = np.clip(a[..., :3] * g[..., None], 0, 255)
    return Image.fromarray(a.astype("uint8"))


def grade(im, colour=(1, 1, 1), keep=1.0, gain=1.0):
    """Pull a part toward the building's palette. keep is how much of its own colour stays."""
    a = np.asarray(im).astype(float)
    grey = a[..., :3] @ np.array([0.3, 0.59, 0.11])
    a[..., :3] = np.clip((grey[..., None] * (1 - keep) + a[..., :3] * keep) * np.array(colour) * gain, 0, 255)
    return Image.fromarray(a.astype("uint8"))


class Canvas:
    def __init__(self, tiles_w, tiles_h, centre_y):
        """centre_y: tiles from the top of the picture to the middle of the building."""
        self.im = Image.new("RGBA", (int(tiles_w * 64), int(tiles_h * 64)), (0, 0, 0, 0))
        self.cx, self.cy = self.im.width / 2, centre_y * 64
        self.parts = []

    def put(self, part, left, base, k=1.0, contact=0.7, drop=5, blur=5, ground=None):
        """Place a part by its left edge and its bottom edge, in pixels from the building's middle.

        contact darkens what lies behind it, which seats it on the building. ground is the ground line under the middle of the
        part, for its shadow. Without it the part stands on its own bottom edge.
        """
        part = resize(part, k) if k != 1 else part
        x, y = round(self.cx + left), round(self.cy + base - part.height)
        if contact:
            under = base - min(52, 0.3 * part.width) if ground is None else ground
            self.parts.append((part.getchannel("A"), x, y, self.cy + under))
        layer = Image.new("RGBA", self.im.size, (0, 0, 0, 0))
        layer.paste(part, (x, y))
        if contact:
            a = layer.getchannel("A")
            near = a.filter(ImageFilter.GaussianBlur(1.6))
            far = ImageChops.offset(a, 3, drop).filter(ImageFilter.GaussianBlur(blur))
            m = ImageChops.lighter(near.point(lambda v: int(min(255, v * 1.5) * contact)), far.point(lambda v: int(v * contact)))
            shade = Image.new("RGBA", self.im.size, (7, 6, 5, 255))
            shade.putalpha(ImageChops.multiply(m, self.im.getchannel("A")))
            self.im = Image.alpha_composite(self.im, shade)
        self.im = Image.alpha_composite(self.im, layer)
        return self

    def ground(self, base, reach=54, seed=3, floor=()):
        """Dark speckled dirt where the building meets the ground, as the game draws it. floor fills gaps between parts."""
        h, w = self.im.height, self.im.width
        a = np.asarray(self.im.getchannel("A")).astype(float) / 255
        gap = np.zeros((h, w))
        if floor:
            f = outline(self.im.size, [(self.cx + x, self.cy + y) for x, y in floor], 2.5)
            gap = np.asarray(f).astype(float) / 255
            a = np.maximum(a, gap)
        a[: int(self.cy + base - reach)] = 0
        speck = gaussian_filter(np.random.default_rng(seed).random((h, w)), 0.7)
        speck = (speck - speck.min()) / (speck.max() - speck.min())
        ring = np.clip(gaussian_filter(a, 8) * 2.4 - speck * 1.15, 0, 1) * 0.85
        under = np.zeros((h, w, 4), "uint8")
        under[..., :3] = (np.array([26, 21, 16]) * (0.75 + 0.5 * speck[..., None])).astype("uint8")
        under[..., 3] = (np.maximum(ring, gap) * 255).astype("uint8")
        self.im = Image.alpha_composite(Image.fromarray(under), self.im)
        return self


def runs(row):
    """Start and end of each stretch of True in a row."""
    edge = np.flatnonzero(np.diff(np.concatenate([[0], row.astype(int), [0]])))
    return edge.reshape(-1, 2)


def shadow(canvas, depth=46):
    """The shadow as the game draws it: straight to the right and as long as each part is tall, with a clean edge.

    Each slice of a part is laid on the ground as an ellipse, as deep as a round part of that width would be. Taking the parts
    one by one keeps towers and vessels apart in the shadow.
    """
    w, h, s = canvas.im.width, canvas.im.height, 2
    dst = Image.new("L", (w * 2 * s, h * s), 0)
    d = ImageDraw.Draw(dst)
    for alpha, x, y, ground in canvas.parts:
        body = np.asarray(alpha) > 150
        for n in range(body.shape[0]):
            up = ground - (y + n)
            for a, b in runs(body[n]):
                a, b = x + a, x + b
                if up > 0:
                    deep = min(depth, max(1.2, (b - a) * 0.27))
                    d.ellipse(((a + up) * s, (ground - deep) * s, (b + up) * s, (ground + deep) * s), fill=255)
                else:
                    d.rectangle((a * s, (y + n) * s, (b + 3) * s, (y + n + 1) * s), fill=255)
    m = dst.resize((w * 2, h), LANCZOS).filter(ImageFilter.GaussianBlur(0.5))
    m = m.crop((0, 0, m.getbbox()[2] + 4, h))
    black = Image.new("RGBA", m.size, (0, 0, 0, 255))
    black.putalpha(m)
    return black

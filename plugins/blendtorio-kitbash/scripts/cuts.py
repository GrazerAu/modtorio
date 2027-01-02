"""Worked cuts from Factorio's own machines: tanks, drums, housings, glass, basins and water. Used by extract.py.

Every polygon is in the donor sprite's own pixels. Set P to a kit.Parts before calling anything here.
The sheets belong to Wube Software. Use what these functions return in a Factorio mod only.
"""
import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw
from scipy.ndimage import gaussian_filter

from kit import LANCZOS, cut, flip, grade, light, outline, resize, solid, stitch

P = None

GENERATOR = "space-age/fusion-generator/east/fusion-generator-east"
REACTOR = "space-age/fusion-reactor/fusion-reactor-main"
CRYO = "space-age/cryogenic-plant/cryogenic-plant-main"
BOILER = "base/boiler/boiler-N-idle"
TURBINE = "base/steam-turbine/steam-turbine-H"


def image(a):
    return Image.fromarray(np.clip(a, 0, 255).astype("uint8"))


def pixels(im):
    return np.asarray(im).astype(float)


def generator(i):
    return P.frame(GENERATOR, 370, 230, i, 3)


# --- Tanks, capsules and switches ---

TANK_LEFT = [(72, 92), (77, 66), (84, 60), (101, 57), (104, 53), (107, 57), (164, 57), (164, 168), (80, 168), (80, 160), (73, 150)]
TANK_RIGHT = [(101, 57), (104, 53), (108, 57), (168, 57), (170, 53), (177, 60), (200, 59), (206, 66), (206, 150), (204, 173),
              (180, 173), (174, 168), (101, 168)]
CAPSULE = [(300, 126), (305, 115), (316, 114), (325, 120), (329, 132), (329, 196), (322, 206), (308, 208), (300, 204)]
CAN = [(42, 262), (50, 252), (66, 249), (82, 252), (91, 262), (92, 322), (42, 322)]
SWITCH_LEFT = [(20, 122), (20, 90), (33, 16), (36, 0), (48, 0), (66, 14), (72, 38), (88, 40), (88, 72), (76, 80), (76, 122)]
SWITCH_RIGHT = [(99, 128), (99, 42), (126, 20), (136, 20), (140, 2), (156, 2), (156, 18), (150, 22), (158, 70), (158, 128)]


def long_tank(donor):
    """The boiler's barrel made twice as long. The second half laps over the first at a riveted ring."""
    return stitch((300, 180), (donor, TANK_LEFT, 0), (donor, TANK_RIGHT, 60)).crop((70, 50, 270, 176))


def dull(im):
    """Bright red and green wires to dark rubber."""
    a = pixels(im)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    m = np.clip((np.maximum(g - np.maximum(r, b), r - np.maximum(g, b) - 45) - 18) / 25, 0, 1)[..., None]
    a[..., :3] = a[..., :3] * (1 - m) + (a[..., :3].max(-1) * 0.33)[..., None] * m
    return image(a)


# --- Drums, legs and the level glass ---

NOSE = [(31, 88), (34, 72), (42, 63), (54, 60), (82, 59), (82, 122), (60, 123), (46, 127), (36, 122), (31, 108)]
BARREL = [(100, 61), (150, 60), (152, 56), (163, 56), (163, 127), (150, 126), (100, 121)]
DOME = [(140, 22), (146, 10), (158, 3), (174, 3), (188, 12), (192, 24), (188, 36), (176, 44), (158, 44), (146, 36)]
PLUMBING = [(108, 130), (228, 130), (228, 212), (200, 218), (168, 214), (162, 186), (148, 186), (144, 204), (126, 210), (112, 204)]
LEG = [(281, 172), (298, 172), (323, 226), (304, 232), (279, 186)]
BOOT = [(306, 225), (309, 212), (322, 204), (342, 204), (356, 214), (360, 228), (360, 330), (306, 330)]
GLASS = (76, 44, -86, -8)


def long_drum():
    """The fusion generator's barrel with its nose on both ends, shaded as a lying cylinder."""
    g = generator(0)
    d = stitch((300, 180), (grade(flip(g), gain=0.84), [(369 - x, y) for x, y in NOSE], -148), (g, BARREL, -20), (g, NOSE, 0))
    a = pixels(d.crop(d.getbbox()))
    a[..., :3] *= np.interp(np.linspace(0, 1, a.shape[0]), [0, 0.3, 0.62, 1], [0.95, 1.14, 0.92, 0.42])[:, None, None]
    return image(a)


def level_glass(i, count):
    """The cryogenic plant's window, squared up, with water, naphtha and gas moving behind it. Gives the window and its light."""
    w, h = GLASS[:2]
    frame = P.frame(CRYO).transform((w, h), Image.QUAD, (150, 118, 146, 166, 233, 145, 215, 104), Image.BICUBIC)
    frame.putalpha(outline((w, h), [(5, 1), (w - 5, 1), (w - 1, 5), (w - 1, h - 5), (w - 5, h - 1), (5, h - 1), (1, h - 5), (1, 5)]))
    a, s, turn = pixels(frame), 4, 2 * math.pi * i / count
    ys, xs = np.mgrid[0:h * s, 0:w * s] / s
    u = 2 * math.pi * xs / w
    top = h * 0.42 + 1.9 * np.sin(u + turn) + 0.8 * np.sin(2 * u - 2 * turn)
    low = h * 0.72 + 1.3 * np.sin(u - turn + 1) + 0.7 * np.sin(3 * u + turn)
    grain = gaussian_filter(np.random.default_rng(7).normal(size=ys.shape), (3, 9), mode="wrap")
    grain = np.roll(grain / grain.std(), round(i / count * w * s), 1)
    colour = np.where((ys > low)[..., None], (40, 84, 104.0), np.where((ys > top)[..., None], (170, 112, 44.0), (46, 42, 54.0)))
    deep = np.where(ys > low, 1.1 - 0.9 * (ys - low) / h, np.where(ys > top, 1.15 - 1.1 * (ys - top) / h, 0.7 + ys / h))
    colour = colour * (deep * (0.72 + 0.4 * np.sin(u / 2)) * (1 + 0.09 * grain))[..., None]
    for line, tone in ((top, (236, 190, 110)), (low, (150, 190, 205))):
        k = np.clip(1 - np.abs(ys - line) / 0.8, 0, 1)[..., None] * 0.65
        colour = colour * (1 - k) + np.array(tone) * k
    # Gas bubbles rise out of the naphtha.
    for n, (x, start, size) in enumerate(np.random.default_rng(11).random((9, 3)) * (1, 1, 0.9) + (0, 0, 0.7)):
        x, y = 9 + x * (w - 18), h * (0.72 - 0.3 * ((start + i / count * (1 + n % 2)) % 1))
        ring = np.exp(-((np.hypot(xs - x, ys - y) - size) / 0.55) ** 2)[..., None] * 0.7
        colour = colour * (1 - ring) + np.array([238, 206, 140.0]) * ring
    fluid = pixels(image(colour).resize((w, h), LANCZOS))
    m = pixels(outline((w, h), [(9, 7), (w - 9, 7), (w - 7, 9), (w - 7, h - 9), (w - 9, h - 7), (9, h - 7), (7, h - 9), (7, 9)], 0.5))
    m = m[..., None] / 255
    edge = gaussian_filter(m[..., 0], 3)[..., None]
    shine = np.clip(a[..., :3].max(-1) - 45, 0, 90)[..., None] * 0.5
    seen = np.clip(fluid * np.clip(edge * 1.7 - 0.6, 0.2, 1) + shine, 0, 255)
    a[..., :3] = a[..., :3] * (1 - m) + seen * m
    return image(a), image(np.dstack([seen, m * 130]))


# --- Tall column, condenser and hot coil ---

COLUMN = [(176, 60), (176, 34), (186, 20), (200, 14), (212, 4), (228, 4), (240, 12), (258, 16), (276, 34), (280, 60), (281, 130),
          (288, 165), (292, 205), (300, 228), (300, 262), (250, 258), (196, 262), (160, 250), (138, 218), (160, 196), (166, 160),
          (174, 130), (175, 90)]
CONDENSER = [(240, 84), (262, 66), (280, 54), (284, 40), (296, 26), (308, 22), (320, 28), (324, 40), (336, 54), (339, 72),
             (344, 82), (342, 96), (338, 104), (338, 176), (326, 186), (300, 186), (276, 170), (268, 120), (244, 98)]
COIL = [(196, 52), (196, 32), (214, 14), (240, 10), (270, 14), (284, 24), (300, 14), (322, 16), (340, 30), (342, 56), (330, 72),
        (334, 110), (326, 150), (340, 156), (343, 176), (340, 198), (330, 212), (300, 210), (280, 200), (276, 224), (160, 224),
        (150, 206), (166, 180), (160, 158), (176, 142), (204, 140), (196, 112), (186, 96)]
SUMP = [(30, 130), (56, 118), (76, 120), (82, 100), (92, 102), (94, 120), (150, 138), (166, 150), (160, 160), (164, 182), (150, 206),
        (110, 206), (100, 210), (66, 212), (60, 200), (62, 180), (34, 158)]


def patch(im, source, spot, gain=1.0):
    """Cover one spot with plain plate copied from another part of the same picture."""
    x0, y0, x1, y1 = spot
    piece = grade(im.crop(source).resize((x1 - x0, y1 - y0), LANCZOS), gain=gain)
    soft = Image.new("L", im.size, 0)
    soft.paste(255, (x0 + 1, y0 + 1, x1 - 1, y1 - 1))
    layer = im.copy()
    layer.paste(piece, (x0, y0))
    return Image.composite(layer, im, image(gaussian_filter(pixels(soft), 1)))


def column(extra=2):
    """The middle of a fusion reactor, made taller by repeating one plated band and joining it on the dark seams."""
    whole = cut(P.frame(REACTOR), COLUMN)
    x0, y0, seam, up, lap = 138, 4, 133, 35, 5
    middle, w = 228 - x0, whole.width
    fade = Image.new("L", (w, up + lap), 255)
    for y in range(lap):
        fade.paste(round(255 * (y + 1) / (lap + 1)), (0, y, w, y + 1))
    out = Image.new("RGBA", (w, whole.height + up * extra))
    out.paste(whole.crop((0, 0, w, seam - y0)), (0, 0))
    band = whole.crop((0, seam - up - lap - y0, w, seam - y0))
    y = seam - y0
    for n in range(extra):
        k = 1.012 ** (n + 1)
        wide = band.resize((round(w * k), band.height), LANCZOS)
        layer = Image.new("RGBA", out.size)
        layer.paste(light(wide, 1.0, 1.0 - 0.03 * n), (round(middle - middle * k), y - lap))
        m = Image.new("L", out.size, 0)
        m.paste(fade, (0, y - lap))
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), m))
        out = Image.alpha_composite(out, layer)
        y += up
    low = Image.new("RGBA", out.size)
    low.paste(whole.crop((0, seam - y0, w, whole.height)), (0, y))
    out = Image.alpha_composite(out, low)
    # Make the repeated bands differ: plain spine and plain plate on the middle one, plain spine on the lowest.
    out = patch(out, (50, 83, 70, 96), (46, 136, 70, 153), 0.97)
    out = patch(out, (50, 83, 70, 96), (46, 171, 70, 188), 0.93)
    out = patch(out, (102, 134, 116, 156), (76, 134, 101, 158), 1.1)
    # One clean outline, so the repeated bands do not leave steps along the sides.
    left, right, bottom = 176 - x0, 280 - x0, out.height
    foot = seam - y0 + up * extra
    m = outline(out.size, [(left, 0), (right, 0), (right + 1, foot - up * extra), (right + 5, foot), (w, foot + 60), (w, bottom), (0, bottom),
                           (0, foot + 60), (left - 9, foot + 24), (left - 5, foot), (left - 1, foot - up * extra)], 0.6)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), m))
    # Sootier toward the hot foot.
    a = pixels(light(out, 1.05, 0.9))
    soot = np.interp(np.arange(out.height), [120, 260], [0, 1])[:, None, None]
    a[..., :3] *= 1 - soot * np.array([0.12, 0.17, 0.24])
    return image(a)


# --- Fan housing, rotor, basin and water ---

HOUSING = [(124, 62), (128, 30), (150, 8), (190, 1), (230, 8), (254, 30), (261, 58), (256, 78), (266, 84), (264, 116), (269, 124),
           (271, 196), (262, 200), (232, 200), (226, 212), (200, 216), (168, 212), (160, 196), (140, 206), (122, 206), (114, 194),
           (112, 172), (122, 150), (126, 118), (118, 100), (122, 84)]
BASIN = (0.98, -2, 24)      # size against the donor tank, middle of the water, height of the wall in donor pixels


def oval(size, cx, cy, rx, ry):
    m = Image.new("L", (size[0] * 4, size[1] * 4), 0)
    ImageDraw.Draw(m).ellipse([v * 4 for v in (cx - rx, cy - ry, cx + rx, cy + ry)], fill=255)
    return m.resize(size, LANCZOS)


def basin():
    """The storage tank's riveted rim and a low piece of its wall. Gives the back and the front half on the same canvas."""
    tank = P.frame("base/storage-tank/storage-tank", 219, 215)
    size, (cx, cy, wall) = (216, 215), (108, 85, BASIN[2])
    tank = tank.crop((0, 0, *size))
    ring = ImageChops.subtract(oval(size, cx, cy, 86, 64), oval(size, cx, cy, 75, 51))
    side = ImageChops.subtract(oval(size, cx, cy + wall, 86, 64), oval(size, cx, cy, 86, 64))
    front = ImageChops.lighter(ring, side)

    def half(mask, area, mirror_gain):
        keep = Image.new("L", size, 0)
        keep.paste(255, area)
        one = solid(tank, 120)
        one.putalpha(ImageChops.multiply(one.getchannel("A"), ImageChops.multiply(mask, keep)))
        other = Image.new("RGBA", size)
        other.paste(flip(one), (2 * cx - size[0], 0))
        return Image.alpha_composite(grade(other, gain=mirror_gain), one)

    tone = dict(colour=(1.03, 1.02, 0.97), keep=0.5, gain=1.12)
    return grade(half(ring, (cx, 0, size[0], 93), 0.95), **tone), grade(half(front, (0, 92, cx, size[1]), 0.78), **tone)


def pool(w, h, i, count):
    """Rippling water that loops over count frames, darker toward the lit side's rim and under the tower."""
    r, t = np.random.default_rng(5), 2 * math.pi * i / count
    a, b, f, g = (gaussian_filter(r.normal(size=(h * 2, w * 2)), s, mode="wrap") for s in ((1.6, 6), (1.6, 6), (1.2, 2.4), (1.2, 2.4)))
    v, foam = a * math.cos(t) + b * math.sin(t), f * math.cos(t) + g * math.sin(t)
    v, foam = v / v.std(), foam / foam.std()
    ys, xs = np.mgrid[-1:1:h * 2j, -1:1:w * 2j]
    rgb = np.array([40, 76, 82.0]) * (1 + 0.2 * v[..., None]) * (0.78 + 0.22 * xs + 0.16 * ys)[..., None]
    rgb += np.array([120, 150, 150.0]) * np.clip(v - 1.05, 0, 1.2)[..., None] * 0.8
    # White water where the tower's rain lands around its foot.
    near = np.exp(-((np.hypot(xs / 0.74, (ys + 0.05) / 0.82) - 1) / 0.1) ** 2)
    rgb += np.array([150, 165, 162.0]) * (near * np.clip(0.35 + 0.5 * foam, 0, 1))[..., None] * 0.75
    return image(np.dstack([np.clip(rgb, 0, 255), np.full(v.shape, 255)])).resize((w, h), LANCZOS)


def rotor(i, k):
    """The turbine's fan inside its rim, cut free of the barrel."""
    f = P.frame(TURBINE, 320, 245, i, 4)
    m = Image.new("L", (f.width * 4, f.height * 4), 0); d = ImageDraw.Draw(m)
    for y in range(0, 15): d.ellipse(((192 - 67) * 4, (1 + y) * 4, (192 + 67) * 4, (101 + y) * 4), fill=255)
    f.putalpha(Image.composite(f.getchannel("A"), Image.new("L", f.size, 0), m.resize(f.size, Image.LANCZOS)))
    return resize(f.crop((124, 0, 260, 117)), k)

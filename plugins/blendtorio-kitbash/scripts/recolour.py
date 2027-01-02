"""Move one band of hues in a sprite to another hue, keeping lightness, wear and transparency.

    python recolour.py <donor.png>                                              # show the hues it holds
    python recolour.py <donor.png> <out.png> --from-hue 120 --to-hue 250        # write a recoloured copy

Use it when a Lua tint cannot reach the colour. Hues are LCh degrees: red is near 40, yellow 100, green 135, steel blue 265.
Art made from Factorio sprites stays Wube Software's. Ship it only in a mod.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

TO_XYZ = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
WHITE = TO_XYZ.sum(axis=1)
SOLID = 8       # alpha below this is left alone, because its colour is noise


def to_lch(rgb):
    """Lightness 0 to 100, chroma, and hue in degrees, from 0 to 255 sRGB."""
    c = np.asarray(rgb, float) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    t = c @ TO_XYZ.T / WHITE
    f = np.where(t > 216 / 24389, np.cbrt(t), (24389 / 27 * t + 16) / 116)
    a, b = 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])
    return 116 * f[..., 1] - 16, np.hypot(a, b), np.degrees(np.arctan2(b, a)) % 360


def to_rgb(light, chroma, hue):
    """Linear steps back to sRGB from 0 to 1. Values outside that range are colours a screen cannot show."""
    turn, y = np.radians(hue), (light + 16) / 116
    f = np.stack([y + chroma * np.cos(turn) / 500, y, y - chroma * np.sin(turn) / 200], -1)
    t = np.where(f ** 3 > 216 / 24389, f ** 3, (116 * f - 16) * 27 / 24389)
    c = (t * WHITE) @ np.linalg.inv(TO_XYZ).T
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.maximum(c, 0) ** (1 / 2.4) - 0.055)


def select(rgba, hue, width, min_chroma=6, min_light=4):
    """The pixels of one material: near this hue, coloured enough to have one, and not black or see-through."""
    light, chroma, h = to_lch(rgba[..., :3])
    near = np.abs((h - hue + 180) % 360 - 180) <= width
    return near & (chroma >= min_chroma) & (light >= min_light) & (rgba[..., 3] >= SOLID)


def recolour(rgba, mask, hue, gain=1.0):
    """Give the masked pixels this hue. Where the screen cannot show the result, chroma drops and lightness stays."""
    out = rgba.copy()
    light, chroma, _ = to_lch(rgba[..., :3][mask])
    chroma = chroma * gain
    low, high = np.zeros_like(chroma), np.ones_like(chroma)
    fits = lambda k: ((c := to_rgb(light, chroma * k, hue)) >= -1e-4).all(-1) & (c <= 1 + 1e-4).all(-1)
    good = fits(high)
    for _ in range(12):
        middle = (low + high) / 2
        ok = fits(middle)
        low, high = np.where(ok, middle, low), np.where(ok, high, middle)
    c = to_rgb(light, chroma * np.where(good, 1, low), hue)
    out[..., :3][mask] = np.rint(np.clip(c, 0, 1) * 255).astype("uint8")
    return out


def hues(rgba, min_chroma=6):
    """Share of the solid picture in each 20 degree band of hue, and the grey rest."""
    light, chroma, h = to_lch(rgba[..., :3])
    solid = rgba[..., 3] >= SOLID
    coloured = solid & (chroma >= min_chroma) & (light >= 4)
    total = max(1, solid.sum())
    return [(a, (coloured & (h >= a) & (h < a + 20)).sum() / total) for a in range(0, 360, 20)], (solid & ~coloured).sum() / total


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("donor", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--from-hue", type=float, help="middle of the band to move")
    parser.add_argument("--width", type=float, default=40, help="reach on each side of it (default: %(default)s)")
    parser.add_argument("--to-hue", type=float)
    parser.add_argument("--chroma", type=float, default=1, help="strength of the new colour against the old (default: %(default)s)")
    parser.add_argument("--min-chroma", type=float, default=6, help="leave greyer pixels alone (default: %(default)s)")
    args = parser.parse_args()
    with Image.open(args.donor) as im:
        rgba = np.array(im.convert("RGBA"))
    if not args.out:
        bands, grey = hues(rgba, args.min_chroma)
        for start, share in bands:
            if share >= 0.002:
                print(f"{start:3}-{start + 20:<3} {share:6.1%} {'#' * round(share * 60)}")
        print(f"grey    {grey:6.1%}")
        return 0
    if args.from_hue is None or args.to_hue is None:
        parser.error("give --from-hue and --to-hue to write a picture")
    out = args.out.expanduser().resolve()
    if out == args.donor.expanduser().resolve():
        parser.error("write to another file, so the donor stays as it was")
    if any((folder / "base/info.json").is_file() for folder in out.parents):
        parser.error(f"{out} is inside Factorio's own data folder")
    mask = select(rgba, args.from_hue, args.width, args.min_chroma)
    if not mask.any():
        parser.error("no pixel falls in that band")
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(recolour(rgba, mask, args.to_hue, args.chroma)).save(out)
    print(f"{mask.sum() / max(1, (rgba[..., 3] >= SOLID).sum()):.1%} of the picture recoloured, in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

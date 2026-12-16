"""Measurements of an 8x8 resource sheet (`forge.resource`): each row's opaque coverage, spread and
semi-alpha, the 1 px cell-border alpha, stage-0 luminance, an accent mineral's share, and the
packed ripple of the dense rows on the expected packed tile. System Python (numpy, Pillow), no bpy.

Rows are richness stages (row 0 richest) and columns variations, as Factorio's
`ResourceEntityPrototype.stages` sheet lays them out (`forge.resource`).

  python -m forge.ore_metrics <sheet.png> [<more sheets>] [--rows 0,1,2,3] [--ground R,G,B]
                              [--accent NAME] [--out DIR]

prints each sheet's packed ripple per row, for a sheet beside vanilla iron and copper measured the
same way. `--accent` names a mask in ACCENTS; leave it off for vanilla sheets, whose colours a
mineral's mask misreads. `--out` saves a simulated stage-0 patch of each sheet to look at.
"""
import argparse
import os

import numpy as np
from PIL import Image

DESERT_SAND = (176, 132, 88)
"""A warm desert ground, the default a ripple is measured on."""
OPAQUE = 0.85      # alpha above this is opaque
DUST = 0.05        # alpha above this and up to OPAQUE is semi-alpha dust and grit
LUMA = np.array([0.2126, 0.7152, 0.0722])


def _image(sheet):
    return (sheet if isinstance(sheet, Image.Image) else Image.open(sheet)).convert("RGBA")


def _rgba(sheet):
    """A sheet as a float RGBA array, from a path, a PIL image or an array."""
    if isinstance(sheet, np.ndarray):
        return sheet.astype(np.float32)
    return np.asarray(_image(sheet)).astype(np.float32)


def rows(sheet):
    """Each row's mean opaque coverage, opaque spread ((max - min) / mean over its 8 cells) and
    semi-alpha share of its non-empty pixels."""
    s = _rgba(sheet)
    cell = s.shape[0] // 8
    al = s[..., 3] / 255
    out = []
    for r in range(8):
        band = al[r * cell:(r + 1) * cell]
        cov = [(band[:, k * cell:(k + 1) * cell] > OPAQUE).mean() for k in range(8)]
        mean = float(np.mean(cov))
        semi = ((band > DUST) & (band <= OPAQUE)).sum() / max(1, (band > DUST).sum())
        out.append({"opaque": mean, "spread": (max(cov) - min(cov)) / mean if mean else 0.0,
                    "semi": float(semi)})
    return out


def border_alpha(sheet):
    """The highest alpha on the outer 1 px border of any cell; the contract wants 0."""
    s = _rgba(sheet)
    cell = s.shape[0] // 8
    a = s[..., 3]
    worst = 0.0
    for r in range(8):
        for k in range(8):
            c = a[r * cell:(r + 1) * cell, k * cell:(k + 1) * cell]
            worst = max(worst, c[0].max(), c[-1].max(), c[:, 0].max(), c[:, -1].max())
    return int(worst)


def _opaque_rgb(block):
    return block[..., :3][block[..., 3] / 255 > OPAQUE]


def luminance(sheet, stage=0):
    """Mean, 5th and 95th percentile luminance of the stage's opaque pixels."""
    s = _rgba(sheet)
    cell = s.shape[0] // 8
    lum = _opaque_rgb(s[stage * cell:(stage + 1) * cell]) @ LUMA
    return float(lum.mean()), float(np.percentile(lum, 5)), float(np.percentile(lum, 95))


def accent_share(sheet, is_accent, stage=0):
    """An accent mineral's share of the stage's opaque pixels, and of each column's opaque pixels
    over all rows. `is_accent` takes an (N, 3) RGB array and returns a boolean mask."""
    s = _rgba(sheet)
    cell = s.shape[0] // 8
    share = float(is_accent(_opaque_rgb(s[stage * cell:(stage + 1) * cell])).mean())
    cols = [float(is_accent(_opaque_rgb(s[:, k * cell:(k + 1) * cell])).mean()) for k in range(8)]
    return share, cols


def is_orpiment(rgb):
    """Saturated yellow to orange pixels: galena's orpiment, not the galena or the umber grit."""
    mx, mn = rgb.max(1), rgb.min(1)
    sat = (mx - mn) / np.maximum(mx, 1)
    return (sat > 0.45) & (rgb[:, 0] > 110) & (rgb[:, 2] < rgb[:, 1] * 0.62)


def hsv_band(hue_deg, sat_min=0.45, val_min=110.0):
    """An accent mask for the hue band `hue_deg` = (low, high) in degrees, with saturation above
    `sat_min` and the brightest channel above `val_min` of 255. A band whose low end is above
    its high end wraps through red (`(330, 20)`)."""
    lo, hi = (float(h) % 360.0 for h in hue_deg)

    def is_accent(rgb):
        rgb = np.asarray(rgb, np.float32)
        mx, mn = rgb.max(1), rgb.min(1)
        delta = np.maximum(mx - mn, 1e-6)
        r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
        hue = np.where(mx == r, ((g - b) / delta) % 6.0,
                       np.where(mx == g, (b - r) / delta + 2.0, (r - g) / delta + 4.0)) * 60.0
        inside = (hue >= lo) & (hue <= hi) if lo <= hi else (hue >= lo) | (hue <= hi)
        sat = (mx - mn) / np.maximum(mx, 1)
        return inside & (sat > sat_min) & (mx > val_min) & (mx - mn > 0)

    return is_accent


ACCENTS = {"orpiment": is_orpiment}


def channels(cell, is_accent=None):
    """Premultiplied brightness, accent share and alpha of one cell, each the cell's size, from a
    float RGBA array. The accent channel is zero without `is_accent`."""
    al = cell[..., 3] / 255.0
    lum = al * (0.2126 * cell[..., 0] + 0.7152 * cell[..., 1] + 0.0722 * cell[..., 2]) / 255.0
    acc = np.zeros_like(al)
    if is_accent is not None:
        acc = al * is_accent(cell[..., :3].reshape(-1, 3)).reshape(al.shape)
    return np.stack([lum, acc, al]).astype(np.float32)


def expected_tile(mean, ground):
    """One tile of a patch packed with a row's variants picked at random, each sprite 2 x 2 tiles
    and drawn row by row, left to right, over the ground: the expected brightness, accent share and
    bare-ground share at each point. `mean` is the variants' mean `channels`, `ground` the ground's
    brightness from 0 to 1. The over operator is linear in each layer, so the expectation is exact
    for independent picks."""
    tile = mean.shape[1] // 2
    h = tile // 2
    out = np.empty((3, tile, tile), np.float32)
    for qy in (0, 1):
        for qx in (0, 1):
            c = np.zeros((3, h, h), np.float32)
            c[0], c[2] = ground, 1.0
            for dy in ((-1, 0) if qy == 0 else (0, 1)):
                for dx in ((-1, 0) if qx == 0 else (0, 1)):
                    y0, x0 = qy * h - tile * dy + h, qx * h - tile * dx + h
                    m = mean[:, y0:y0 + h, x0:x0 + h]
                    keep = 1 - m[2]
                    c[0] = m[0] + keep * c[0]
                    c[1] = m[1] + keep * c[1]
                    c[2] = keep * c[2]
            out[:, qy * h:(qy + 1) * h, qx * h:(qx + 1) * h] = c
    return out


def tile_ripple(t):
    """Column and row swing of an expected tile over eighths of a tile: brightness and accent over
    their means, bare ground as a share of the tile."""
    n = t.shape[1] // 8
    b = t.reshape(3, 8, n, 8, n).mean((2, 4))
    out = {}
    for i, name in enumerate(("lum", "accent", "bare")):
        cols, rows = b[i].mean(0), b[i].mean(1)
        div = max(b[i].mean(), 1e-6) if name != "bare" else 1.0
        out[name] = ((cols.max() - cols.min()) / div, (rows.max() - rows.min()) / div)
    return out


def visibility(abar):
    """Share of each point of a sprite that the neighbours drawn after it leave showing in a packed
    patch, from the row's mean alpha: the next sprite to the right and the three below."""
    n = abar.shape[0]
    tile = n // 2
    cover = np.zeros((4, n, n), np.float32)
    cover[0][:, tile:] = abar[:, :n - tile]               # right
    cover[1][tile:, :] = abar[:n - tile, :]               # below
    cover[2][tile:, tile:] = abar[:n - tile, :n - tile]   # below right
    cover[3][tile:, :n - tile] = abar[:n - tile, tile:]   # below left
    return np.prod(1 - cover, 0)


def packed_ripple(sheet, row, ground=DESERT_SAND, is_accent=None):
    """Packed ripple of one row on its expected packed tile: `tile_ripple`'s swings plus the mean
    accent share and bare-ground share of the tile."""
    s = _rgba(sheet)
    cell = s.shape[0] // 8
    band = s[row * cell:(row + 1) * cell]
    mean = sum(channels(band[:, k * cell:(k + 1) * cell], is_accent) for k in range(8)) / 8
    t = expected_tile(mean, float(np.asarray(ground) @ LUMA) / 255.0)
    out = tile_ripple(t)
    out["accent_mean"], out["bare_mean"] = float(t[1].mean()), float(t[2].mean())
    return out


def simulate(sheet, stage=0, tiles=14, seed=3, ground=DESERT_SAND):
    """A packed patch composited the way the game draws it, to look at: one two-tile sprite per tile
    at a one-tile pitch, a random variation each, row by row so later tiles cover earlier ones."""
    s = _image(sheet)
    cell = s.width // 8
    pitch = cell // 2
    rng = np.random.default_rng(seed)
    w = (tiles + 1) * pitch
    canvas = Image.new("RGBA", (w, w), tuple(ground) + (255,))
    for ty in range(tiles):
        for tx in range(tiles):
            v = int(rng.integers(8))
            spr = s.crop((v * cell, stage * cell, (v + 1) * cell, (stage + 1) * cell))
            canvas.alpha_composite(spr, (tx * pitch, ty * pitch))
    return canvas


def report(sheet, rows=(0, 1, 2, 3), ground=DESERT_SAND, is_accent=None):
    """One line per row: column / row swing of brightness, bare ground and, with a mask, accent."""
    lines = []
    for r in rows:
        p = packed_ripple(sheet, r, ground, is_accent)
        line = (f"row {r}: brightness {p['lum'][0]:.2f}/{p['lum'][1]:.2f}  "
                f"bare ground {p['bare'][0]:.2f}/{p['bare'][1]:.2f} (mean {p['bare_mean']:.3f})")
        if is_accent is not None:
            line += f"  accent {p['accent'][0]:.2f}/{p['accent'][1]:.2f} (mean {p['accent_mean']:.3f})"
        lines.append(line)
    return lines


def main():
    ap = argparse.ArgumentParser(description="Packed ripple of 8x8 resource sheets on the expected packed tile.")
    ap.add_argument("sheets", nargs="+")
    ap.add_argument("--rows", default="0,1,2,3", help="rows to measure")
    ap.add_argument("--ground", default=",".join(str(c) for c in DESERT_SAND), help="R,G,B of the ground")
    ap.add_argument("--accent", choices=sorted(ACCENTS), help="accent mineral mask, for the mod's own sheets")
    ap.add_argument("--out", default="", help="folder for a simulated stage-0 patch of each sheet")
    args = ap.parse_args()
    ground = tuple(int(c) for c in args.ground.split(","))
    rows = [int(r) for r in args.rows.split(",")]
    for i, p in enumerate(args.sheets):
        if args.out:
            os.makedirs(args.out, exist_ok=True)
            name = f"{i:02d}-{os.path.splitext(os.path.basename(p))[0]}-s0.png"
            simulate(p, 0, seed=0, ground=ground).convert("RGB").save(os.path.join(args.out, name))
        print(f"{p}: packed ripple, column/row swing over eighths of a tile")
        for line in report(p, rows, ground, ACCENTS.get(args.accent)):
            print("  " + line)


if __name__ == "__main__":
    main()

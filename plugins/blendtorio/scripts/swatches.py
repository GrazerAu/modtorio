"""Render every library material as a swatch, measure each and lay them out as one board.

    python scripts/swatches.py [<id> ...] [--out <dir>] [--samples N]
    python scripts/swatches.py --accept <board-dir> <id> ...

Internal; run it through `forge diag swatches`. The first form renders the materials (all of
`forge/materials/` when no id is given) under the standard scene in headless Blender
(`forge.bl.materials.swatch`), measures each swatch's luminance and writes `board.png` and
`board.json` to `--out`, by default `<store>/work/swatches/`. A material with a recorded
`tone_band` is judged: its swatch median must lie inside the band. Exit 1 reports a swatch
outside its band, 2 a swatch that could not be rendered or measured.

`--accept` is the owner's acceptance of swatches on a rendered board. For each id it writes the
band measured on that board into the material file and sets its status to `approved`. The band
is the swatch's interquartile luminance range, widened to at least `FLOOR` levels each side of
the median so a near-flat swatch does not fail on sampling noise.

Luminance is Rec. 709 luma of the 8-bit sRGB pixels over alpha above 8, as `scripts/tone.py`
measures a sprite.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import worker_admission as workers  # noqa: E402
from forge import gates, paths  # noqa: E402
from forge import materials as library  # noqa: E402

LUMA = np.array([0.2126, 0.7152, 0.0722])
ALPHA = 8
FLOOR = 3.0
"""Least half-width of a recorded band, in 8-bit luminance levels."""
BACKGROUND = (96, 96, 96, 255)
COLUMNS = 6
ZOOM = 2
"""The board shows each swatch cropped to its pixels and enlarged by whole pixels."""
LABEL_H = 46
PAD = 8
EXPR = ("import sys; sys.path.insert(0, {root!r}); from pathlib import Path; "
        "from forge.bl.materials import swatch; a = sys.argv[sys.argv.index('--') + 1:]; "
        "swatch.render_all(a[2:], Path(a[0]), int(a[1]))")


def measure(path: Path) -> dict:
    rgba = np.asarray(Image.open(path).convert("RGBA")).astype(np.float64)
    opaque = rgba[..., 3] > ALPHA
    if not opaque.any():
        raise ValueError(f"{path}: no opaque pixels")
    lum = rgba[..., :3][opaque] @ LUMA
    p25, median, p75 = (float(v) for v in np.percentile(lum, (25, 50, 75)))
    return {"median": round(median, 2), "p25": round(p25, 2), "p75": round(p75, 2),
            "p5": round(float(np.percentile(lum, 5)), 2),
            "p95": round(float(np.percentile(lum, 95)), 2), "pixels": int(opaque.sum())}


def band_of(stats: dict) -> list[float]:
    """The band an accepted swatch records: its interquartile range, at least FLOOR each side."""
    return [round(max(0.0, min(stats["p25"], stats["median"] - FLOOR)), 1),
            round(min(255.0, max(stats["p75"], stats["median"] + FLOOR)), 1)]


def verdict(stats: dict, band) -> str:
    if band is None:
        return "no band"
    return "inside" if band[0] <= stats["median"] <= band[1] else "outside"


def render(ids: list[str], out: Path, samples: int) -> None:
    command = [gates.blender(), "-b", "--factory-startup", "--python-exit-code", "1",
               "--python-expr", EXPR.format(root=str(ROOT)), "--", str(out), str(samples), *ids]
    run = workers.run(command, stage="swatches", capture_output=True, text=True)
    if run.returncode != 0:
        tail = (run.stdout + run.stderr)[-3000:]
        raise RuntimeError(f"Blender exited {run.returncode}:\n{tail}")


def board(rows: list[dict], out: Path) -> Path:
    tiles = []
    for row in rows:
        tile = Image.open(out / row["file"]).convert("RGBA")
        tile = tile.crop(tile.getchannel("A").getbbox() or (0, 0, tile.width, tile.height))
        tiles.append(tile.resize((tile.width * ZOOM, tile.height * ZOOM), Image.NEAREST))
    w = max(t.width for t in tiles)
    h = max(t.height for t in tiles)
    cols = min(COLUMNS, len(tiles))
    lines = -(-len(tiles) // cols)
    sheet = Image.new("RGBA", (cols * (w + PAD) + PAD, lines * (h + LABEL_H + PAD) + PAD),
                      BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    for k, (row, tile) in enumerate(zip(rows, tiles)):
        x = PAD + (k % cols) * (w + PAD)
        y = PAD + (k // cols) * (h + LABEL_H + PAD)
        sheet.alpha_composite(tile, (x + (w - tile.width) // 2, y))
        band = row["band"] or "-"
        text = (f"{row['id']}\n{row['family']} {row['status']}\n"
                f"med {row['stats']['median']:.0f} band {band}")
        colour = (255, 120, 110, 255) if row["verdict"] == "outside" else (235, 235, 235, 255)
        draw.multiline_text((x, y + h + 2), text, fill=colour, spacing=2)
    path = out / "board.png"
    sheet.save(path)
    return path


def run_board(ids: list[str], out: Path, samples: int) -> int:
    out.mkdir(parents=True, exist_ok=True)
    render(ids, out, samples)
    record = json.loads((out / "swatches.json").read_text(encoding="utf-8"))
    rows = []
    for swatch in record["swatches"]:
        material = library.get(swatch["id"])
        stats = measure(out / swatch["file"])
        band = library.band(material)
        rows.append({**swatch, "family": material["family"], "status": material["status"],
                     "stats": stats, "band": list(band) if band else None,
                     "proposed_band": band_of(stats), "verdict": verdict(stats, band)})
    record["swatches"] = rows
    record["board"] = board(rows, out).name
    (out / "board.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    outside = [r["id"] for r in rows if r["verdict"] == "outside"]
    for r in rows:
        print(f"{r['id']:22} {r['family']:9} median {r['stats']['median']:6.1f} "
              f"band {r['band'] or '-'} proposed {r['proposed_band']} {r['verdict']}")
    print(f"[swatches] board {out / 'board.png'}")
    if outside:
        print(f"[swatches] outside their band: {', '.join(outside)}")
        return 1
    return 0


def accept(out: Path, ids: list[str], root: Path = library.LIBRARY) -> int:
    record = json.loads((out / "board.json").read_text(encoding="utf-8"))
    rows = {r["id"]: r for r in record["swatches"]}
    missing = [i for i in ids if i not in rows]
    if missing:
        raise SystemExit(f"[swatches] not on the board {out}: {', '.join(missing)}")
    for material_id in ids:
        path = library.path(material_id, root)
        text = path.read_text(encoding="utf-8")
        low, high = rows[material_id]["proposed_band"]
        text, bands = re.subn(r"(?m)^tone_band = .*$", f"tone_band = [{low}, {high}]", text)
        text, states = re.subn(r'(?m)^status = ".*"$', 'status = "approved"', text)
        if bands != 1 or states != 1:
            raise SystemExit(f"[swatches] {path}: expected one tone_band and one status line")
        problems = library.record_problems(tomllib.loads(text), material_id)
        if problems:
            raise SystemExit(f"[swatches] {path}: " + "; ".join(problems))
        path.write_text(text, encoding="utf-8")
        print(f"[swatches] {material_id}: approved, tone_band [{low}, {high}]")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="swatches", description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--accept", type=Path, metavar="BOARD_DIR")
    a = ap.parse_args(argv)
    if a.accept:
        if not a.ids:
            raise SystemExit("[swatches] --accept needs the ids the owner accepts")
        return accept(a.accept, a.ids)
    ids = a.ids or library.ids()
    unknown = sorted(set(ids) - set(library.ids()))
    if unknown:
        print(f"[swatches] unknown material: {', '.join(unknown)}", file=sys.stderr)
        return 2
    out = a.out or paths.store() / "work" / "swatches"
    try:
        return run_board(ids, out, a.samples)
    except workers.AdmissionTimeout as exc:
        return exc.report()
    except (RuntimeError, ValueError, OSError) as error:
        print(f"[swatches] could not measure: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

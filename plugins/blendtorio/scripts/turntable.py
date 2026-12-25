"""Look at a build from all four directions. A review gate, never a deliverable.

    python scripts/turntable.py my_building

Renders one cheap frame with the rig swung 0 / 90 / 180 / 270 degrees about
world Z through the footprint centre, and composes them into a single labelled
contact sheet at `out/<entity-id>/turntable.png`.

Why it exists
-------------
Every other thing a human looks at in this repo -- `placement.png`, `context.png`
and the review packet -- is frame 0 of the *shipped* camera, so all of them are the same
one direction. Nothing ever shows the back or the far flank. This is the gate
that does, and it is what catches:

  * geometry floating with nothing under it at its own y;
  * a back face nobody modelled because nobody ever saw it;
  * a part that only reads from one side, and is a smear from the other.

**It is a diagnostic and never a shipping asset.** The projection contract pins
the camera to the tile grid and Factorio draws direction 0 and nothing else;
these other three views correspond to no sprite the game will ever composite.
Do not pack them, do not hand them to the mod, do not measure tone off them.

The trap, and it will bite a reviewer who does not know it
----------------------------------------------------------
**The projection rules in `skills/forge/references/render-projection.md` are
direction-dependent.** They are written for direction 0, where `u = x`:

  * a wheel is axled along Z so it costs no sprite width;
  * nothing flat may lie in the YZ plane, because there it projects to a line.

Swing the rig 90 degrees and the roles of x and y swap. That correct
axle-along-Z wheel is still a wheel, but a plate that was correctly *not* in YZ
now lies across the new view, and a part carefully bounded in u at 0 degrees can
sit anywhere at all at 90. **Panels 90/180/270 looking "wrong" by those rules is
expected and is not a defect.** Judge them for solidity, completeness and
support -- is there anything under that foot, is that surface modelled, does
that assembly close -- and judge silhouette, occlusion and screen width only on
the 0 degree panel, which is the one that ships.

How the rotation is done, and why that way
------------------------------------------
The **rig** turns; the model does not. Every material in this repo is procedural
off *Object coordinates*, so rotating objects would re-orient every material and
you would be reviewing a different building. Rotating camera, key and fill about
world Z is geometrically equivalent, leaves the 45 degree tilt in the euler's X
slot and `ortho_scale` untouched, and keeps density at exactly `ppt` px per tile
in all four panels -- see `forge.bl.rig.camera`. The lights travel with the
camera so every direction is lit the same way relative to the viewer; with a
fixed sun, 180 degrees comes back as a silhouette and the gate cannot see the
one thing it exists to see.

The frame is **fitted to the model**, not the shipped frame. The shipped frame
is sized for the footprint's width, and a building that reaches out in y -- free
at direction 0, where depth only buys screen height -- runs straight off the
side once the rig turns. The crusher lost 169 px of content off the edge at both
90 and 270 before this was fixed, which is exactly the geometry the gate is
supposed to show. Only the footprint and margins move; `ppt` and `tilt_deg` are
untouched, so the density is still `ppt` px per tile and the tilt is still the
contract's. Judging the *shipped* framing remains `placement.png`'s job.

Staleness
---------
`forge run` re-runs do **not** regenerate every composite, and a stale
presentation still has already been measured once as though it were current.
So this script deletes `_turntable/` and `turntable.png` before it renders, and
writes unconditionally. If a `turntable.png` exists, it is from this run.

System Python: needs Pillow. The render half runs in Blender's Python, which has
no Pillow, which is why this shells out rather than importing bpy.
"""

from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import worker_admission as workers  # noqa: E402
from forge import entities, paths  # noqa: E402
from forge.gates import LIVE_OUTPUT, blender  # noqa: E402

BLENDER = blender()

YAWS = (0, 90, 180, 270)

# Neutral dark, faintly warm, and *not* black: a true black ground crushes the
# building's own shadow side into the backdrop and the silhouette stops reading.
BACKDROP = (26, 25, 28)
VIGNETTE = (16, 15, 18)


def _ground(size: tuple[int, int]) -> Image.Image:
    """Flat backdrop with a soft radial lift, so the subject sits in a space."""
    w, h = size
    bg = Image.new("RGB", size, VIGNETTE)
    glow = Image.new("RGB", (3, 3), BACKDROP)
    glow.putpixel((1, 1), tuple(min(255, c + 14) for c in BACKDROP))
    return Image.blend(bg, glow.resize(size, Image.BICUBIC), 0.85)

# What the reviewer is actually looking at in each panel. At yaw 90 the camera
# swings to +X and looks back along -X, so the model's +X flank faces us.
CAPTIONS = {
    0: "0\u00b0   front \u2014 the only view the game draws",
    90: "90\u00b0   +X flank to camera",
    180: "180\u00b0   back",
    270: "270\u00b0   \u2212X flank to camera",
}

INK = (234, 230, 222)
DIM = (146, 142, 138)
WARN = (226, 168, 96)
RULE = (62, 60, 66)


def _font(size: int) -> ImageFont.ImageFont:
    """A real font if Windows has one, else Pillow's scalable default."""
    for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:          # Pillow < 10.1
        return ImageFont.load_default()


def views_dir(spec, out: Path) -> Path:
    return out / spec.id / "_turntable"


def render_views(build: str, spec, out: Path, samples: int) -> float:
    """Shell out to Blender for the four cheap frames. Returns seconds."""
    dest = views_dir(spec, out)
    if dest.exists():
        shutil.rmtree(dest)          # never compose last week's geometry
    if not Path(BLENDER).exists():
        raise SystemExit(f"[turntable] Blender not found at {BLENDER}")

    cmd = [
        BLENDER, "-b", "--python-exit-code", "1", *LIVE_OUTPUT,
        "-P", str(ROOT / "run.py"), "--",
        "--build", build, "--stage", "turntable",
        "--samples", str(samples), "--out", str(out),
    ]
    print(f"[turntable] rendering 4 views at {samples} samples")
    t0 = time.perf_counter()
    try:
        proc = workers.run(cmd, stage="turntable", cwd=str(ROOT))
    except workers.AdmissionTimeout as exc:
        raise SystemExit(exc.report()) from None
    dt = time.perf_counter() - t0
    if proc.returncode != 0:
        raise SystemExit(f"[turntable] render failed with exit code {proc.returncode}")
    print(f"[turntable] render took {dt:.1f} s")
    return dt


def compose(spec, out: Path, dest: Path, scale: float = 1.0) -> Path:
    """2x2 contact sheet, each panel captioned with its rotation.

    2x2 rather than 1x4: these frames are taller than they are wide, so a strip
    of four is ~2600 px across and the panels end up too far apart to compare at
    a glance -- which is the entire job.
    """
    src = views_dir(spec, out)
    panels = []
    for yaw in YAWS:
        p = src / f"yaw{yaw:03d}.png"
        if not p.exists():
            raise SystemExit(f"[turntable] missing {p} -- render first")
        img = Image.open(p).convert("RGBA")
        if scale != 1.0:
            img = img.resize((max(1, round(img.width * scale)),
                              max(1, round(img.height * scale))), Image.LANCZOS)
        panels.append((yaw, img))

    pw, ph = panels[0][1].size
    for yaw, img in panels:
        if img.size != (pw, ph):
            raise SystemExit(
                f"[turntable] yaw {yaw} is {img.size}, expected {(pw, ph)} -- "
                "the four views must share one frame or they are not comparable"
            )

    pad = 22
    cap_h = max(26, pw // 22)
    head_h = max(40, pw // 13)
    foot_h = max(58, pw // 9)
    cols, rows = 2, 2

    width = pad + cols * (pw + pad)
    height = head_h + rows * (ph + cap_h + pad) + foot_h

    board = _ground((width, height)).convert("RGBA")
    d = ImageDraw.Draw(board)

    title = _font(max(15, pw // 40))
    label = _font(max(14, pw // 44))
    small = _font(max(12, pw // 54))

    d.text((pad, head_h // 2 - 8),
           f"{spec.id}   \u2014   four-direction review", font=title, fill=INK)
    d.text((width - pad, head_h // 2 - 6),
           f"{pw}\u00d7{ph} px per panel, {spec.projection.ppt} px/tile, "
           f"tilt {spec.projection.tilt_deg:g}\u00b0, frame fitted (not the "
           "shipped frame)",
           font=small, fill=DIM, anchor="ra")

    for i, (yaw, img) in enumerate(panels):
        x = pad + (i % cols) * (pw + pad)
        y = head_h + (i // cols) * (ph + cap_h + pad)
        board.alpha_composite(img, (x, y))
        d.rectangle([x - 1, y - 1, x + pw, y + ph], outline=RULE)
        d.text((x + 2, y + ph + 5), CAPTIONS[yaw], font=label,
               fill=INK if yaw == 0 else DIM)

    fy = height - foot_h + 4
    d.line([pad, fy - 8, width - pad, fy - 8], fill=RULE)
    d.text((pad, fy),
           "Diagnostic only \u2014 never a shipping asset. The game draws 0\u00b0 "
           "and nothing else; the rest catch floating geometry, an unmodelled "
           "back, a part that reads from one side only.",
           font=small, fill=DIM)
    d.text((pad, fy + max(15, pw // 46)),
           "The projection rules are direction-dependent: at 0\u00b0 u = x, so a "
           "part that is correct there can look degenerate at 90\u00b0. That is "
           "expected, not a defect \u2014 do not \"fix\" it.",
           font=small, fill=WARN)

    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()                # delete-then-write; no stale sheet survives
    board.convert("RGB").save(dest)
    print(f"[turntable] {cols}x{rows} sheet {width}x{height} -> {dest}")
    return dest


def main() -> int:
    p = argparse.ArgumentParser(prog="turntable")
    p.add_argument("build")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--samples", type=int, default=48,
                   help="cheap on purpose; this is a look, not a ship")
    p.add_argument("--scale", type=float, default=1.0,
                   help="downscale the panels when the sheet is unwieldy")
    p.add_argument("--no-render", action="store_true",
                   help="recompose the existing views without calling Blender")
    a = p.parse_args()

    mod = entities.load(a.build)
    spec = mod.SPEC
    out = Path(a.out)

    t0 = time.perf_counter()
    if not a.no_render:
        render_views(a.build, spec, out, a.samples)
    compose(spec, out, out / spec.id / "turntable.png", scale=a.scale)
    print(f"[turntable] total {time.perf_counter() - t0:.1f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

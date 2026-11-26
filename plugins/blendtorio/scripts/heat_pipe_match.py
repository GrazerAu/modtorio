"""The vanilla heat pipe material (`forge.bl.heat_pipe`) against the vanilla heat pipe, at sprite
size, and its calibration.

    blender -b <source.blend> --python-exit-code 1 -P scripts/heat_pipe_match.py -- <build> <out-dir> [--samples N] [--calibrate N] [--ppt N] [--phases N]

Hides the build's subject and lays two runs of the material's tubes on the ground, each on a tile
of the world grid beside the entity centre: one across the screen on the tile to the west and one
up it on the tile to the east. Each is a tile long on screen, on vanilla's lines
(`heat_pipe.run_axis`), ended on its tile's edges (`view_cut`), with vanilla's baked shadow beside
it (`ground_shadow`). It renders them through the build's base pass, grade included, at the
build's pixels per tile or `--ppt N`'s, a whole multiple of vanilla's 64. Each tile is brought to
vanilla's 64 (`forge.heat_pipe.to_sprite`) and compared with vanilla's
`heat-pipe-straight-<run>-1.png` away from the clamp: mean colour,
luminance at the 5th, 50th and 95th percentiles, and each tube line's mean colour against the
same line of the strip window the tile shows (`forge.heat_pipe.window`): the strip columns its
pixels' `heat_along` values wrap to, read by casting each render pixel's ray at the run. The
window, not the strip's whole line means, is the oracle, because where a build puts the tile on
the world grid sets which columns it shows. Writes `heat-pipe-match.png`, each vanilla tile beside the render
at 4x; `heat-pipe-joins.png`, each run's tile between two vanilla tiles at 4x; and `report.json`.
It fails, after writing them, when a run's line error is above the tolerance the forge view's
calibration recorded at this pixels per tile, or its mean colour is off vanilla's by more than
`heat_pipe.MEAN_TOLERANCE` a channel (`heat_pipe.match_problems`); a pixels per tile without a
recorded tolerance fails too.

`--phases N` then renders the runs N times with their along phase moved through one strip period
and reports each line error and the worst (`line error by phase`): a tolerance is recorded as the
worst on the calibration source, `--phases 60`. The verdict stays the runs where they lie.

`--calibrate N` first renders N times with each strip line flat at its mean, each time scaling
each line's gain by vanilla's mean over ours to the 0.7, within 0.6 to 1.6, then stores the gains
in `forge/heat_pipe_gains.json` under this scene's key (`heat_pipe.gains_key`: view, pixels per
tile, pixel filter, ground squash, tube size and vanilla files), keeping other keys' gains.
Without it the material takes the stored gains for its key. A build at other pixels per tile than
its source declares is calibrated on any source of the same view with `--ppt`: the material is
emission the grade passes by, so the build's lights do not enter its gains. Nothing is saved to
the blend.
"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.interpolate import poly_3d_calc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forge import entities, heat_pipe as hp  # noqa: E402
from forge.bl import heat_pipe, render as R, rig  # noqa: E402

DAMPING, GAIN_RANGE = 0.7, (0.6, 1.6)
MATERIAL = "FORGE_HeatPipeMatch"


def setup(build: str, samples: int = 64, ppt: int | None = None):
    """The build's base pass rig on the open source, at `ppt` pixels per tile if given, with its
    subject hidden."""
    spec = entities.load(build).SPEC
    if ppt is not None:
        spec = dataclasses.replace(spec, projection=dataclasses.replace(spec.projection, ppt=ppt))
    sc = bpy.context.scene
    rig.apply(spec, samples=samples)
    g = R.geometry(spec, "base")
    rig.camera(spec, pass_name="base")
    sc.render.resolution_x, sc.render.resolution_y = g.res_x, g.res_y
    sc.render.resolution_percentage = 100
    sc.frame_set(spec.source_frame(0, "base"))
    subjects = rig.subject_objects()
    for ob in subjects:
        ob.hide_render = True
    s = sc.render.image_settings
    s.media_type, s.file_format, s.color_mode, s.color_depth = "IMAGE", "PNG", "RGBA", "8"
    if heat_pipe.ppt(sc) % hp.PX:
        raise SystemExit(f"{build} renders at {heat_pipe.ppt(sc)} px per tile; the match takes whole "
                         f"multiples of vanilla's {hp.PX}")
    return spec, g


def tiles(spec, sc):
    """Ground centres of the tiles west and east of the entity's centre tile, or of the one north
    of its centre on an even footprint."""
    dx, dy = (0.5 * (1 - n % 2) for n in spec.tiles)
    return {"horizontal": heat_pipe.tile_centre(spec, -1 - dx, -dy),
            "vertical": heat_pipe.tile_centre(spec, 1 + dx, -dy)}


def lay(spec, sc, material):
    """Each run's tubes and baked shadow on its tile; returns the objects."""
    sq = heat_pipe.squash(sc)
    made = []
    for run, tile in tiles(spec, sc).items():
        axis = Vector((1, 0, 0)) if run == "horizontal" else Vector((0, 1, 0))
        half = 0.5 if run == "horizontal" else 0.5 / sq
        centre = heat_pipe.run_axis(sc, tile, axis, hp.RADIUS)
        ob = heat_pipe.straight_run(f"HeatPipeMatch_{run}", Vector((centre.x, centre.y, 0)), axis, 3 * half)
        for sign in (-1, 1):
            heat_pipe.view_cut(ob, tile + axis * (sign * half), axis * sign, sc)
        ob.data.materials.append(material)
        print("TAG", run, heat_pipe.tag(ob, sc))
        made.append(ob)
        made += heat_pipe.ground_shadow(f"HeatPipeMatch_{run}_shadow", sc, Vector((centre.x, centre.y, 0)),
                                        axis, 2 * half)
    return made


def _pixels(path):
    return heat_pipe._load(Path(path))


def _stats(a, keep):
    m = (a[..., 3] > hp.SOLID) & keep
    lum = (a[..., :3] * hp.WEIGHTS).sum(-1)
    return {"pixels": int(m.sum()), "mean": a[m][:, :3].mean(0).round(1).tolist(),
            "luminance p5 p50 p95": np.percentile(lum[m], [5, 50, 95]).round(1).tolist()}


def along_map(ob, sc, g, x0: int, y0: int, n: int) -> np.ndarray:
    """The `heat_along` value of run `ob`'s surface seen at the centre of each render pixel of the
    `n` by `n` crop at (`x0`, `y0`), interpolated over the face hit as the renderer does; NaN where
    the ray misses the run. Rays come from the orthographic camera's frame."""
    cam = sc.camera
    frame = cam.data.view_frame(scene=sc)
    lo = Vector((min(p.x for p in frame), min(p.y for p in frame)))
    hi = Vector((max(p.x for p in frame), max(p.y for p in frame)))
    inv = ob.matrix_world.inverted()
    direction = (inv.to_3x3() @ (cam.matrix_world.to_3x3() @ Vector((0, 0, -1)))).normalized()
    me = ob.data
    along = np.zeros(len(me.vertices))
    me.attributes[heat_pipe.ALONG].data.foreach_get("value", along)
    co = [v.co.copy() for v in me.vertices]
    out = np.full((n, n), np.nan)
    for r in range(n):
        y = hi.y - (y0 + r + 0.5) / g.res_y * (hi.y - lo.y)
        for c in range(n):
            x = lo.x + (x0 + c + 0.5) / g.res_x * (hi.x - lo.x)
            origin = inv @ (cam.matrix_world @ Vector((x, y, 0.0)))
            hit, loc, _, face = ob.ray_cast(origin, direction)
            if hit:
                verts = me.polygons[face].vertices
                w = poly_3d_calc([co[i] for i in verts], loc)
                out[r, c] = sum(wi * along[i] for wi, i in zip(w, verts))
    return out


def measure(spec, sc, g, out: Path, strips: dict, flat: bool = False) -> tuple[dict, dict]:
    """Render the runs; each run's report and its tile's per line mean RGB against the oracle's,
    lines down. The oracle is the strip window the tile shows (`heat_pipe.window`); a `flat`
    calibration render's lines are flat, so its window is each line's mean."""
    out.mkdir(parents=True, exist_ok=True)
    shot = out / "heat-pipe-render.png"
    sc.render.filepath = str(shot)
    with R._pass("base", spec):
        bpy.ops.render.render(write_still=True)
    render = _pixels(shot)
    k = heat_pipe.ppt(sc) // hp.PX
    report, lines, crops = {}, {}, {}
    for run, tile in tiles(spec, sc).items():
        v = world_to_camera_view(sc, sc.camera, tile)
        x0, y0 = round(v.x * g.res_x - k * hp.PX / 2), round((1 - v.y) * g.res_y - k * hp.PX / 2)
        ours = hp.to_sprite(render[y0:y0 + k * hp.PX, x0:x0 + k * hp.PX], k)
        theirs = _pixels(heat_pipe.factorio_data() / hp.SPRITE_DIR / hp.sprite_names("base", run)[0])
        crops[run] = (theirs, ours)
        keep = np.broadcast_to(hp.KEEP[None, :] if run == "horizontal" else hp.KEEP[:, None], (hp.PX, hp.PX))
        row = {"tile": [x0, y0], "vanilla": _stats(theirs, keep), "ours": _stats(ours, keep)}
        row["mean difference"] = np.subtract(row["ours"]["mean"], row["vanilla"]["mean"]).round(1).tolist()
        base = strips[run]["base"][..., :3]
        if flat:
            base = np.repeat(base.mean(1, keepdims=True), base.shape[1], 1)
        along = along_map(bpy.data.objects[f"HeatPipeMatch_{run}"], sc, g, x0, y0, k * hp.PX)
        mine = hp.line_means(ours, run)
        solid = hp.across_first(ours, run)[:, hp.KEEP, 3] > hp.SOLID
        van = hp.line_means(hp.window(base, along, run, k), run, solid)
        ok = ~np.isnan(mine[:, 0]) & ~np.isnan(van[:, 0]) & (strips[run]["base"][..., 3].mean(1) > hp.SOLID)
        whole = strips[run]["base"][..., :3].mean(1)
        row["line error"] = round(float(np.abs(mine[ok] - van[ok]).mean()), 2)
        row["line error against the whole strip"] = round(float(np.abs(mine[ok] - whole[ok]).mean()), 2)
        row["along at the tile centre"] = round(float(np.nanmean(along[k * hp.PX // 2 - k:k * hp.PX // 2 + k])), 3)
        row["lines"] = {"ours": mine[ok].mean(1).round().astype(int).tolist(),
                        "window": van[ok].mean(1).round().astype(int).tolist()}
        report[run] = row
        lines[run] = (mine, van, ok)
    return report, lines, crops


def _save(px, path):
    img = bpy.data.images.new(Path(path).stem, px.shape[1], px.shape[0], alpha=True)
    img.pixels.foreach_set((np.ascontiguousarray(px[::-1]) / 255.0).astype(np.float32).ravel())
    img.filepath_raw, img.file_format = str(path), "PNG"
    img.save()
    bpy.data.images.remove(img)


def _flat(t, grey):
    alpha = t[..., 3:] / 255.0
    return t[..., :3] * alpha + grey * (1 - alpha)


def sheets(crops, out: Path, scale=4, pad=4, grey=96.0):
    """`heat-pipe-match.png`, vanilla beside ours per run, and `heat-pipe-joins.png`, ours between
    two vanilla tiles: across the screen side by side, up it stacked."""
    side = hp.PX * scale
    tiles_ = [t for run in hp.RUNS for t in crops[run]]
    sheet = np.full((side + 2 * pad, len(tiles_) * (side + pad) + pad, 4), 255.0)
    sheet[..., :3] = grey
    for i, t in enumerate(tiles_):
        big = np.repeat(np.repeat(_flat(t, grey), scale, 0), scale, 1)
        sheet[pad:pad + side, pad + i * (side + pad):pad + i * (side + pad) + side, :3] = big
    _save(sheet, out / "heat-pipe-match.png")
    (vh, oh), (vv, ov) = crops["horizontal"], crops["vertical"]
    canvas = np.full((3 * hp.PX, 3 * hp.PX + 16 + hp.PX, 4), 255.0)
    canvas[..., :3] = grey
    canvas[hp.PX:2 * hp.PX, :3 * hp.PX, :3] = np.concatenate([_flat(t, grey) for t in (vh, oh, vh)], 1)
    canvas[:, 3 * hp.PX + 16:, :3] = np.concatenate([_flat(t, grey) for t in (vv, ov, vv)], 0)
    _save(np.repeat(np.repeat(canvas, scale, 0), scale, 1), out / "heat-pipe-joins.png")


def phases(spec, sc, g, out: Path, strips: dict, report: dict, n: int) -> dict | None:
    """With `n`, the line error with each run's along phase moved through one strip period in `n`
    steps, the first the run where it lies: every window a tile can show, so the worst of them is
    what a tolerance is recorded from. The verdict stays the run where it lies."""
    if n < 2:
        return None
    start = {}
    for run in hp.RUNS:
        me = bpy.data.objects[f"HeatPipeMatch_{run}"].data
        start[run] = np.zeros(len(me.vertices))
        me.attributes[heat_pipe.ALONG].data.foreach_get("value", start[run])
    rows = [{"shift": 0.0, **{run: report[run]["line error"] for run in hp.RUNS}}]
    for i in range(1, n):
        shift = hp.STRIP_WIDTH * i / n
        for run in hp.RUNS:
            me = bpy.data.objects[f"HeatPipeMatch_{run}"].data
            me.attributes[heat_pipe.ALONG].data.foreach_set("value", start[run] + shift)
            me.update()
        moved, _, _ = measure(spec, sc, g, out / f"phase{i}", strips)
        rows.append({"shift": round(shift, 2), **{run: moved[run]["line error"] for run in hp.RUNS}})
    for run in hp.RUNS:
        me = bpy.data.objects[f"HeatPipeMatch_{run}"].data
        me.attributes[heat_pipe.ALONG].data.foreach_set("value", start[run])
    worst = {run: max(r[run] for r in rows) for run in hp.RUNS}
    print("PHASES", json.dumps({"worst": worst, "rows": rows}))
    return {"worst": worst, "rows": rows}


def main(argv):
    build, out = argv[0], Path(argv[1])
    opt = {a[2:]: argv[i + 1] for i, a in enumerate(argv[2:-1], 2) if a.startswith("--")}
    spec, g = setup(build, int(opt.get("samples", 64)), int(opt["ppt"]) if "ppt" in opt else None)
    sc = bpy.context.scene
    calibrate = int(opt.get("calibrate", 0))
    gains = {run: np.ones((hp.PX, 3)) for run in hp.RUNS} if calibrate else None
    old = bpy.data.materials.get(MATERIAL)
    if old is not None:
        bpy.data.materials.remove(old)
    material = heat_pipe.material(MATERIAL, sc, gains)
    lay(spec, sc, material)
    strips = None
    history = []
    for it in range(calibrate + 1):
        flat = it < calibrate
        strips = heat_pipe.paint(material, sc, gains, flat=flat)
        report, lines, crops = measure(spec, sc, g, out / (f"cal{it}" if flat else "final"), strips, flat)
        history.append({run: report[run]["line error"] for run in hp.RUNS})
        print("ROW", f"cal{it}" if flat else "final",
              json.dumps({run: {k: report[run][k] for k in ("mean difference", "line error")} for run in hp.RUNS}))
        if flat:
            for run, (mine, van, ok) in lines.items():
                step = (np.maximum(van[ok], 1) / np.maximum(mine[ok], 1)) ** DAMPING
                gains[run][ok] = np.clip(gains[run][ok] * step, *GAIN_RANGE)
    if calibrate:
        key = heat_pipe.gains_key(sc)
        hp.write_gains(key, gains)
        print("GAINS", hp.GAINS, json.dumps(key))
    sheets(crops, out)
    problems = hp.match_problems(report, heat_pipe.ppt(sc))
    by_phase = phases(spec, sc, g, out, strips, report, int(opt.get("phases", 0)))
    report = {"build": build, "ppt": heat_pipe.ppt(sc), "runs": report, "line error by render": history,
              "gains": "calibrated here" if calibrate else str(hp.GAINS.name),
              "tolerance": {"line error": hp.LINE_TOLERANCE.get(heat_pipe.ppt(sc)), "mean": hp.MEAN_TOLERANCE},
              "problems": problems}
    if by_phase:
        report["line error by phase"] = by_phase
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("HEATPIPE", json.dumps({run: {k: v[k] for k in ("mean difference", "line error")}
                                  for run, v in report["runs"].items()}))
    if problems:
        raise SystemExit("heat pipe match FAIL:\n  " + "\n  ".join(problems))
    print("heat pipe match PASS")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])

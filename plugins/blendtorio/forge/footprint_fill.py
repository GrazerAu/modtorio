"""Footprint fill: how a ground building's views fill their footprint, north and south, without
stretching the plan.

The engine draws square tiles, and a 45-degree camera foreshortens the plan, so a D-deep plan
covers only `0.707 D` of the footprint's D screen tiles (`render-projection.md`, The game's tile
grid is square). A building whose plan was not run back toward the north edge leaves a bare strip
of ground at the top of its footprint, a tile or two on a large building, which reads as squat
beside vanilla. The owner asked on 2026-12-19 that this be caught automatically, before a
candidate reaches them.

The measure reads the building at rest as the game draws it, the base with any mechanism over
it and without the shadow (`body_frame`), registered on the entity origin. The review's base
grids draw the same frame (`review_packet._write_grid(..., base_only=True)`), so the owner and the
critic see what is measured. For each pixel column inside the footprint's width it takes the
depth in tiles from the footprint's north edge down to the first pixel whose alpha passes
`ALPHA_MIN`, zero where the art reaches or crosses the edge and the footprint's depth where the
column holds no art at all. It reports the median, min and p75 per shipping view; only the median
judges, against `LIMIT_TILES`, so a courtyard or a low corner does not fail a building whose mass
reaches the edge.

A flat or deliberately low building (a canal, a solar-panel-like field) always leaves about
`0.293 D` bare; the owner accepts it in `review.json` `DECLARATION` with a ceiling. The measure is
printed either way.

The owner asked on 2026-12-24 that every rotating model keep the same rules, after the shipped
engines looked shifted between their horizontal and vertical views. Two more figures judge each
view. `south` is the gap from the footprint's south edge up to the lowest art inside its width,
negative past the edge: a view slid north by `View.source_plane_offset` to line up a shaft leaves
one, and it judges against `SOUTH_LIMIT_TILES`. `scale` is the view's `View.source_plane_scale`:
anything but (1, 1) stretches the plan, so the views show one machine in different proportions.
The south gap reads the lowest pixel, so one narrow part or a shaft stub closes it; the critic
judges whether the machine's own body does.
"""

from __future__ import annotations

import json
import math
from numbers import Real
from pathlib import Path

import numpy as np

from . import owner_tag

LIMIT_TILES = 0.5
"""The largest median bare depth, in tiles, a ground building may leave below its north edge
without the owner's declaration: half the top row, the owner's "reaching near the top of the top
cell border" (2026-12-19). It judges only in `forge review`, `--form` and `--preview`, before a
candidate reaches the owner; the `footprint-fill` gate under `forge run` and `forge verify` prints
the figure and never fails. Over the accepted ground buildings that day the median ran from 0 to
1.27 tiles; the candidate that prompted the gate left 1.73 bare, the accepted compound beside it
0.16. The owner kept half a tile and accepted the buildings over it (2026-12-19), each by a
declaration with its own ceiling."""

ALPHA_MIN = 26
"""Alpha, of 255, above which a pixel counts as art: about a tenth, so an antialiased fringe or a
faint dust decal does not count as the building and a solid part's edge does."""

DECLARATION = "footprint_fill"
"""The `review.json` key holding the owner's acceptance of a bare strip:
`{"reason": "<owner's words> [owner YYYY-MM-DD]", "max_tiles": <ceiling>}`. A view past
`LIMIT_TILES` passes only when the reason carries the owner tag and its median stays within
`max_tiles`."""

SOUTH_LIMIT_TILES = 0.25
"""The largest gap, in tiles, between a view's lowest art and its footprint's south edge without
the owner's declaration (2026-12-24). It judges where `LIMIT_TILES` does. Over the accepted ground
buildings that day the gap was 0.19 or less, or 0.30 or more; the vanilla buildings measured
whole reach the edge or pass it."""

SOUTH_DECLARATION = "footprint_south"
"""The `review.json` key holding the owner's acceptance of a gap at the south edge, in the shape
of `DECLARATION`."""

STRETCH_DECLARATION = "stretched_views"
"""The `review.json` key holding the owner's acceptance of stretched views:
`"<owner's words> [owner YYYY-MM-DD]"`."""

BODY_PASSES = ("base", "mechanism")
"""The passes the game draws as the building at rest (`sheet.resting_frame`): glow, smoke, tints
and the shadow are not its mass."""

GROUND_CLASSES = (None, "building")
"""The tonal asset classes (`gates.declared_asset_class`) the measure applies to. Flora, robots,
vessels, walls, belts and items are not buildings with a plan to run back; a build that declares
no class is measured as a building, as the tone gate measures it."""

RECORD_MARKER = "FILL_RECORD "
"""The gate prints its record on one line after this marker, for the review to read."""


def bare_depths(alpha: np.ndarray, origin: tuple[float, float], footprint: tuple[float, float],
                ppt: float, alpha_min: int = ALPHA_MIN) -> np.ndarray:
    """Each footprint column's bare depth in tiles below the north edge.

    `alpha` is the body's alpha (uint8, rows down the screen), `origin` the entity origin's pixel
    within it, `footprint` the screen footprint `(width, depth)` in tiles and `ppt` pixels a tile.
    A column is inside the footprint when its pixel centre is; a column the image does not reach
    holds no art. The north edge sits `depth / 2` tiles above the origin."""
    width, depth = footprint
    ox, oy = origin
    left, right = ox - width * ppt / 2, ox + width * ppt / 2
    north = oy - depth * ppt / 2
    columns = np.arange(int(np.floor(left)), int(np.ceil(right)) + 1)
    columns = columns[(columns + 0.5 > left) & (columns + 0.5 < right)]
    out = np.full(columns.size, float(depth))
    opaque = alpha > alpha_min
    for i, x in enumerate(columns):
        if not 0 <= x < alpha.shape[1]:
            continue
        rows = np.flatnonzero(opaque[:, x])
        if rows.size:
            out[i] = min(max((rows[0] - north) / ppt, 0.0), float(depth))
    return out


def south_gap(alpha: np.ndarray, origin: tuple[float, float], footprint: tuple[float, float],
              ppt: float, alpha_min: int = ALPHA_MIN) -> float:
    """The gap in tiles from the footprint's south edge up to the lowest art in its columns,
    negative when the art passes the edge, the footprint's depth when they hold no art. The
    arguments are `bare_depths`'."""
    width, depth = footprint
    ox, oy = origin
    centres = np.arange(alpha.shape[1]) + 0.5
    inside = (centres > ox - width * ppt / 2) & (centres < ox + width * ppt / 2)
    rows = np.flatnonzero((alpha[:, inside] > alpha_min).any(axis=1))
    if not rows.size:
        return float(depth)
    return float((oy + depth * ppt / 2 - (rows[-1] + 1)) / ppt)


def summary(depths: np.ndarray) -> dict:
    """The median, min and p75 of a view's bare depths, in tiles to two places."""
    if not depths.size:
        raise ValueError("the footprint spans no pixel column")
    return {"median": round(float(np.median(depths)), 2), "min": round(float(depths.min()), 2),
            "p75": round(float(np.percentile(depths, 75)), 2), "columns": int(depths.size)}


def body_frame(spec, raw: Path, index: int, direction: str | None):
    """The building at rest at output frame `index` under the raw root `raw` (the folder holding
    `<spec.id>/`): the base with the mechanism drawn over it, no shadow, as an RGBA image with
    the entity origin within it in source pixels.

    Each pass is placed by its own origin box, as `composite._frame_with_origin` places it. A
    mechanism pass the render did not draw is left out; a missing base frame raises."""
    from PIL import Image

    from .composite import _cell, _layout, _origin_box
    from .sheet import _over

    present = [name for name in BODY_PASSES if name in spec.passes
               and not _layout(spec, raw, name, direction).get("absent", False)]
    if "base" not in present:
        raise ValueError(f"{spec.id}: no base pass to measure")
    layers = {}
    for name in present:
        try:
            layers[name] = _cell(spec, raw, name, index, direction)
        except FileNotFoundError:
            if name == "base":
                raise
    boxes = {name: _origin_box(spec, raw, name, direction) for name in layers}
    left = min(box[0] for box in boxes.values())
    top = min(box[1] for box in boxes.values())
    right = max(box[2] for box in boxes.values())
    bottom = max(box[3] for box in boxes.values())
    canvas = np.zeros((round(bottom - top), round(right - left), 4), np.uint8)
    for name, layer in layers.items():
        target = Image.new("RGBA", (canvas.shape[1], canvas.shape[0]), (0, 0, 0, 0))
        target.alpha_composite(layer.convert("RGBA"),
                               (round(boxes[name][0] - left), round(boxes[name][1] - top)))
        canvas = _over(np.array(target), canvas)
    return Image.fromarray(canvas, "RGBA"), (-left, -top)


def measure(spec, raw: Path, index: int = 0) -> list[dict]:
    """One row per shipping view: its label (`fixed` for a one-view build), screen footprint and
    `summary` of its bare depths, its `south` gap and its plan's `scale`."""
    from .views import effective_footprint, output_names, resolve

    directions = output_names(spec.views, spec.directions) or (None,)
    rows = []
    for view, direction in zip(resolve(spec.views, spec.directions), directions, strict=True):
        image, origin = body_frame(spec, Path(raw), index, direction)
        footprint = effective_footprint(spec.tiles, view.yaw_deg)
        alpha = np.asarray(image.getchannel("A"))
        depths = bare_depths(alpha, origin, footprint, spec.projection.ppt)
        south = south_gap(alpha, origin, footprint, spec.projection.ppt)
        rows.append({"view": direction or "fixed",
                     "footprint": [round(footprint[0], 3), round(footprint[1], 3)],
                     **summary(depths), "south": round(south, 2),
                     "scale": [float(value) for value in view.source_plane_scale]})
    return rows


def applies(spec, asset_class: str | None = None) -> str | None:
    """Why the measure does not apply to `spec` of tonal class `asset_class`, or None. The gate
    already leaves out builds that are also items, resources, belts, structures or rotated
    sprites."""
    if spec.flying:
        return "a flying build draws no ground footprint"
    if "base" not in spec.passes:
        return "the build has no base pass"
    if asset_class not in GROUND_CLASSES:
        return f"asset class {asset_class!r} is not a ground building"
    from .views import resolve

    stretched = any(tuple(view.source_plane_scale) != (1, 1)
                    for view in resolve(spec.views, spec.directions))
    if tuple(spec.tiles) == (1, 1) and not stretched:
        return "a one-tile build (a pipe, post or fitting) has no plan to run back"
    return None


def declaration(config: dict, key: str = DECLARATION) -> dict | None:
    """The build's declared acceptance of a bare strip, from `key` of its `review.json`, or None.

    `owner` says whether the reason is the owner's (`owner_tag`), with the `problem` when it is not;
    only the owner's excuses a view (`judge`). A malformed declaration raises, so it never reads
    as an undeclared build."""
    value = config.get(key)
    if value is None:
        return None
    shape = f'review.json {key} must be {{"reason": "<reason> [owner YYYY-MM-DD]", ' \
            f'"max_tiles": <tiles>}}'
    if (not isinstance(value, dict) or set(value) != {"reason", "max_tiles"}
            or not isinstance(value["reason"], str) or not value["reason"].strip()
            or not isinstance(value["max_tiles"], Real) or isinstance(value["max_tiles"], bool)
            or not math.isfinite(value["max_tiles"]) or value["max_tiles"] <= 0):
        raise ValueError(shape)
    reason = value["reason"].strip()
    problem = owner_tag.problem(reason)
    return {"reason": reason, "max_tiles": float(value["max_tiles"]), "owner": problem is None,
            **({"problem": problem} if problem else {})}


def stretch_declaration(config: dict) -> dict | None:
    """The build's declared acceptance of stretched views, from its `review.json`, or None, with
    `owner` and `problem` as `declaration` gives them. A value that is no text raises."""
    value = config.get(STRETCH_DECLARATION)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'review.json {STRETCH_DECLARATION} must be '
                         f'"<reason> [owner YYYY-MM-DD]"')
    reason = value.strip()
    problem = owner_tag.problem(reason)
    return {"reason": reason, "owner": problem is None,
            **({"problem": problem} if problem else {})}


def _excused(declared: dict | None, value: float | None = None) -> dict:
    """The verdict on a view past a limit: `declared` when the owner's declaration covers it,
    within its `max_tiles` for a measured `value`, and `fail` otherwise, with a `why` naming what
    is wrong with the reason or the passed ceiling."""
    if declared is None:
        return {"verdict": "fail", "why": "no declaration"}
    if not declared["owner"]:
        return {"verdict": "fail", "why": declared["problem"]}
    if value is not None and value > declared["max_tiles"]:
        return {"verdict": "fail",
                "why": f"past the declared max_tiles {declared['max_tiles']:.2f}"}
    return {"verdict": "declared"}


def judge(rows: list[dict], declared: dict | None, limit: float = LIMIT_TILES, *,
          south: dict | None = None, stretch: dict | None = None,
          south_limit: float = SOUTH_LIMIT_TILES) -> dict:
    """The record: each row with its verdicts, and the build's. `verdict` and `why` judge the
    median north strip against `limit`, `south_verdict` and `south_why` the south gap against
    `south_limit`, `stretch_verdict` and `stretch_why` the plan's scale; each past its limit
    needs its own declaration (`_excused`)."""
    judged = []
    for row in rows:
        out = {**row, "verdict": "ok"}
        if row["median"] > limit:
            out.update(_excused(declared, row["median"]))
        checks = {
            "south": _excused(south, row["south"]) if row["south"] > south_limit else None,
            "stretch": _excused(stretch) if tuple(row["scale"]) != (1, 1) else None}
        for name, checked in checks.items():
            out.update({f"{name}_{key}": value
                        for key, value in (checked or {"verdict": "ok"}).items()})
        judged.append(out)
    verdicts = {row[key] for row in judged
                for key in ("verdict", "south_verdict", "stretch_verdict")}
    return {"limit": limit, "south_limit": south_limit, "alpha_min": ALPHA_MIN,
            "declaration": declared, "south_declaration": south, "stretch_declaration": stretch,
            "views": judged,
            "verdict": "fail" if "fail" in verdicts else "declared" if "declared" in verdicts
            else "ok"}


def line(row: dict, limit: float = LIMIT_TILES) -> str:
    """One view's figure, as the gate, the review and the preview print it."""
    return (f"{row['view']}: median {row['median']:.2f} min {row['min']:.2f} "
            f"p75 {row['p75']:.2f} tiles bare below the north edge (limit {limit:.2f})")


def south_line(row: dict, limit: float = SOUTH_LIMIT_TILES) -> str:
    """One view's south gap, as `line` prints its north strip."""
    place = "past" if row["south"] < 0 else "short of"
    return (f"{row['view']}: lowest art {abs(row['south']):.2f} tiles {place} the south edge "
            f"(limit {limit:.2f} short)")


def stretch_line(row: dict) -> str:
    """One stretched view's scale."""
    across, back = row["scale"]
    return f"{row['view']}: plan stretched by source_plane_scale ({across:.6g}, {back:.6g})"


def findings(record: dict) -> list[str]:
    """The review findings of a judged record: one per failing figure of a view, and the
    declaration errors the gate reported, if any."""
    out = [f"footprint fill: review.json declaration is invalid: {record['declaration_error']}"
           ] if record.get("declaration_error") else []
    views = record.get("views", ())
    out += [
        f"footprint fill {stretch_line(row)}, {row['stretch_why']}: draw the view at (1, 1), "
        f"lengthening the shaft neck or giving the view its own scene where a port needs it, or "
        f"record the owner's acceptance in review.json {STRETCH_DECLARATION}"
        for row in views if row.get("stretch_verdict") == "fail"]
    out += [
        f"footprint fill {south_line(row, record['south_limit'])}, {row['south_why']}: carry the "
        f"machine's own body forward, never an added plate, and check source_plane_offset, or "
        f"record the owner's acceptance in review.json {SOUTH_DECLARATION}"
        for row in views if row.get("south_verdict") == "fail"]
    return out + [
        f"footprint fill {line(row, record['limit'])}, {row.get('why', 'no declaration')}: run "
        f"the plan back toward the north edge or raise the mass behind it, or record the owner's "
        f"acceptance in review.json {DECLARATION}"
        for row in views if row["verdict"] == "fail"]


def parse(stdout: str) -> dict | None:
    """The record the gate printed after `RECORD_MARKER`, or None when it printed none."""
    for text in stdout.splitlines():
        if text.startswith(RECORD_MARKER):
            return json.loads(text[len(RECORD_MARKER):])
    return None


def table(record: dict | None) -> str:
    """The figure for a review or preview summary."""
    if not record:
        return "Footprint fill: not measured"
    if record.get("not_applicable"):
        return f"Footprint fill: not applicable ({record['not_applicable']})"
    if record.get("not_measured"):
        return f"Footprint fill: not measured ({record['not_measured']})"
    return "\n".join([f"Footprint fill ({record['verdict']}):",
                      *(f"  {text}" for text in report(record))])


def report(record: dict) -> list[str]:
    """A judged record as lines: each view's figures with their verdicts, then its declarations."""
    def verdict(row: dict, prefix: str = "") -> str:
        why = row.get(f"{prefix}why")
        return f"  {row[f'{prefix}verdict']}" + (f" ({why})" if why else "")

    out = []
    for row in record["views"]:
        out.append(line(row, record["limit"]) + verdict(row))
        if "south_verdict" in row:
            out.append(south_line(row, record["south_limit"]) + verdict(row, "south_"))
        if row.get("stretch_verdict", "ok") != "ok":
            out.append(stretch_line(row) + verdict(row, "stretch_"))
    for key, label in (("declaration", "declared"), ("south_declaration", "declared, south edge"),
                       ("stretch_declaration", "declared, stretched views")):
        decl = record.get(key)
        if decl:
            ceiling = f", max {decl['max_tiles']:.2f}" if "max_tiles" in decl else ""
            out.append(f"{label}{ceiling}: {decl['reason']}")
    if record.get("declaration_error"):
        out.append(f"invalid declaration, judged as none: {record['declaration_error']}")
    return out

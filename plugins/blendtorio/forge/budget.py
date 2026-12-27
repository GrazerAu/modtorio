"""Sprite storage estimates and alpha-crop measurements.

Pure arithmetic lives here; Pillow-backed sheet inspection is imported lazily so
Blender can still import the contract and preflight code.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path

from . import atlas
from .contract import EntitySpec, check_sheet, drawn_views, geometry, rendered_passes
from .views import output_names

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CALIBRATION = ROOT / "forge" / "calibration" / "sprite-budget-v1.json"
MIB = 1024 * 1024


@dataclass(frozen=True)
class PassBudget:
    name: str
    frame_width: int
    frame_height: int
    frames: int
    directions: int
    bytes_per_pixel: float
    estimated_bytes: int
    decoded_bytes: int


def load_calibration(path: str | Path = DEFAULT_CALIBRATION) -> dict:
    p = Path(path)
    data = json.loads(p.read_text(encoding="utf-8"))
    data["record_path"] = str(p)
    data["record_sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    return data


def direction_count(spec: EntitySpec) -> int:
    return max(1, len(output_names(spec.views, spec.directions)))


def judge(total: int, calibration: dict, what: str) -> tuple[list[str], list[str]]:
    """`(warnings, errors)` for `total` bytes of `what` against the calibration's thresholds:
    past the target a warning, past the hard or the redesign limit a second one that names it,
    which is an error when the calibration is enforced. The one budget judgment: `estimate`
    forecasts with it and `shipped` decides with it."""
    thresholds = calibration["threshold_mib"]
    warnings: list[str] = []
    errors: list[str] = []
    if total > thresholds["target"] * MIB:
        warnings.append(f"{what} {total / MIB:.2f} MiB exceeds the {thresholds['target']} MiB target")
    for limit in ("redesign", "hard"):
        if total > thresholds[limit] * MIB:
            (errors if calibration.get("enforced") else warnings).append(
                f"{what} {total / MIB:.2f} MiB exceeds the {thresholds[limit]} MiB {limit} limit")
            break
    return warnings, errors


def estimate(spec: EntitySpec, calibration: dict | None = None) -> dict:
    """The plan-time forecast: every pass at its full canvas on every frame of every view that is
    no repeat (`contract.view_pictures`). `renders` counts the images to render. It warns past any
    threshold (`judge`) and never refuses on cost, since a split, crop or held pass ships less;
    `shipped` judges the packed sheets. Its errors are the sheet contract's (`check_sheet`)."""
    calibration = calibration or load_calibration()
    rates = calibration["bytes_per_pixel"]
    directions = drawn_views(spec)
    dirs = len(directions)
    rows: list[PassBudget] = []
    for name in spec.passes or ("base",):
        frames = spec.frames_for(name)
        geometries = [geometry(spec, name, direction) for direction in directions]
        pixels = sum(g.res_x * g.res_y * frames for g in geometries)
        bpp = rates["shadow"] if "shadow" in name else rates["color_hq"]
        rows.append(PassBudget(
            name=name,
            # A rotated rectangular footprint can produce differently shaped
            # per-facing frames. Report the largest envelope while the byte
            # estimate above continues to sum the exact directional canvases.
            frame_width=max(g.res_x for g in geometries),
            frame_height=max(g.res_y for g in geometries),
            frames=frames,
            directions=dirs,
            bytes_per_pixel=bpp,
            estimated_bytes=round(pixels * bpp),
            decoded_bytes=round(pixels * rates["decoded_rgba"]),
        ))

    total = sum(r.estimated_bytes for r in rows)
    decoded = sum(r.decoded_bytes for r in rows)
    errors = check_sheet(spec)
    warnings, over = judge(total, calibration, "estimated HQ source cost")
    warnings += [f"{message}; a forecast, the packed audit decides" for message in over]
    return {
        "status": "enforced" if calibration.get("enforced") else "provisional",
        "metric": calibration["metric"],
        "calibration": {
            k: calibration[k] for k in (
                "schema_version", "factorio_version", "texture_compression",
                "record_path", "record_sha256", "uncertainty"
            )
        },
        "passes": [asdict(r) for r in rows],
        "renders": sum(spec.frames_for(name) for _, name in rendered_passes(spec)),
        "estimated_bytes": total,
        "estimated_mib": total / MIB,
        "decoded_bytes": decoded,
        "decoded_mib": decoded / MIB,
        "warnings": warnings,
        "errors": errors,
    }


def _bounds(alpha, threshold: int) -> tuple[int, int, int, int] | None:
    import numpy as np

    ys, xs = np.nonzero(alpha >= threshold)
    if not len(xs):
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def inspect_sheet(path: str | Path, spec: EntitySpec, pass_name: str,
                  *, visible_alpha: int = 8) -> dict:
    import numpy as np
    from PIL import Image

    p = Path(path)
    arr = np.array(Image.open(p).convert("RGBA"))
    frames = spec.frames_for(pass_name)
    columns = min(frames, spec.line_length)
    rows = max(1, -(-frames // spec.line_length))
    cell_w = arr.shape[1] // columns
    cell_h = arr.shape[0] // rows
    exact_union = None
    visible_union = None
    occupied = 0
    low_alpha = 0

    def union(a, b):
        if a is None:
            return b
        if b is None:
            return a
        return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])

    for i in range(frames):
        row, col = divmod(i, spec.line_length)
        cell = arr[row*cell_h:(row+1)*cell_h,
                   col*cell_w:(col+1)*cell_w, 3]
        occupied += int(np.count_nonzero(cell))
        low_alpha += int(np.count_nonzero((cell > 0) & (cell < visible_alpha)))
        exact_union = union(exact_union, _bounds(cell, 1))
        visible_union = union(visible_union, _bounds(cell, visible_alpha))

    pixels = cell_w * cell_h * frames
    return {
        "path": str(p),
        "sheet_width": int(arr.shape[1]),
        "sheet_height": int(arr.shape[0]),
        "frames": frames,
        "exact_alpha_union": list(exact_union) if exact_union else None,
        "visible_alpha_union": list(visible_union) if visible_union else None,
        "alpha_occupancy": occupied / pixels if pixels else 0.0,
        "low_alpha_pixels": low_alpha,
        "visible_alpha_threshold": visible_alpha,
    }


def cropped_estimate(spec: EntitySpec, sheets: dict[str, dict],
                     calibration: dict) -> dict:
    """Estimate aligned union-crop cost without claiming physical residency."""
    total = 0
    for key, item in sheets.items():
        name = key.rsplit("/", 1)[-1]
        bounds = item.get("visible_alpha_union")
        if not bounds:
            continue
        width, height = bounds[2] - bounds[0], bounds[3] - bounds[1]
        bpp = (calibration["bytes_per_pixel"]["shadow"]
               if "shadow" in name else calibration["bytes_per_pixel"]["color_hq"])
        total += round(width * height * spec.frames_for(name) * bpp)
    return {"estimated_bytes": total, "estimated_mib": total / MIB}


def _loads(spec: EntitySpec, name: str, layer: dict,
           direction: str | None) -> list[tuple[str, int, int, int, int]]:
    """The sheets the wiring loads for one packed pass, each as
    `(file, frame width, frame height, line_length, unique frames)`: a split pass's static frame
    and each tile's unique frames, which its `frame_sequence` replays; otherwise the pass's sheet
    at `frames_for`, one frame for a held pass."""
    split = layer.get("split")
    if split:
        static = split["static"]
        loads = [(static["file"], static["width"], static["height"], 1, 1)] if static else []
        return loads + [(t["file"], t["width"], t["height"], t["line_length"], t["frame_count"])
                        for t in split["tiles"]]
    from .sheet import filename_for

    return [(filename_for(spec, name, direction), layer["width"], layer["height"],
             layer.get("line_length", spec.line_length), spec.frames_for(name))]


def _file_costs(root: Path | None, load: tuple[str, int, int, int, int]) -> list[int] | None:
    """`atlas.sheet_costs` of one load read from `root`; None when the file cannot be read."""
    if root is None:
        return None
    import numpy as np
    from PIL import Image

    file, width, height, line_length, frames = load
    try:
        with Image.open(root / file) as image:
            alpha = np.asarray(image.convert("RGBA"))[:, :, 3]
        return atlas.sheet_costs(alpha, width, height, line_length, frames)
    except (OSError, ValueError):
        return None


def packed_cost(spec: EntitySpec, metadata: dict, calibration: dict,
                root: str | Path | None = None) -> dict:
    """What the packed build makes Factorio load, from sheet-metadata.json and the sheets in
    `root`.

    The pre-render estimate prices every pass at its full canvas on every frame. A packed
    build knows better: a crop pass ships its union crop, a held layer one frame, and a split
    pass its static frame plus each tile's unique frames. Each of those frames is priced at the
    engine's trimmed-and-padded size (`atlas.frame_cost`), read from its sheet. A row's
    `basis` is `files` when every sheet was read, `rectangles` when none was and `mixed`
    otherwise; an unread sheet (`unread`) prices each frame untrimmed, `atlas.padded` of its
    rectangle, which bounds the engine's cost from above. `requested_pixels` is the
    rectangles' area before trimming and padding. Atlas packing is not modelled; the probe
    measured it at -8% to +14% of the padded figure. `decoded` is these atlas pixels in RGBA8.
    A repeated view names the first view's files, so it has no row (`contract.view_pictures`).
    """
    rates = calibration["bytes_per_pixel"]
    folder = Path(root) if root is not None else None
    directions = drawn_views(spec)
    rows = []
    for direction in directions:
        branch = metadata.get(direction, {}) if direction else metadata
        for name in spec.passes:
            layer = branch.get(name, {})
            if layer.get("absent") or "width" not in layer:
                continue
            loads = _loads(spec, name, layer, direction)
            pixels = requested = frames = 0
            unread = []
            for load in loads:
                _, width, height, _, count = load
                costs = _file_costs(folder, load)
                if costs is None:
                    unread.append(load[0])
                    costs = [atlas.padded(width, height)] * count
                pixels += sum(costs)
                requested += width * height * count
                frames += count
            bpp = rates["shadow"] if "shadow" in name else rates["color_hq"]
            rows.append({
                "key": f"{direction}/{name}" if direction else name,
                "layers": len(loads),
                "frames": frames,
                "basis": ("rectangles" if len(unread) == len(loads)
                          else "mixed" if unread else "files"),
                "unread": unread,
                "requested_pixels": requested,
                "pixels": pixels,
                "unsplit_pixels": layer["width"] * layer["height"] * spec.frames_for(name),
                "estimated_bytes": round(pixels * bpp),
                "decoded_bytes": round(pixels * rates["decoded_rgba"]),
            })
    decoded = sum(r["decoded_bytes"] for r in rows)
    unsplit = sum(r["unsplit_pixels"] for r in rows) * rates["decoded_rgba"]
    total = sum(r["estimated_bytes"] for r in rows)
    return {
        "passes": rows,
        "estimated_bytes": total,
        "estimated_mib": total / MIB,
        "decoded_mib": decoded / MIB,
        "unsplit_decoded_mib": unsplit / MIB,
    }


def read_sheet_metadata(root: str | Path) -> dict | None:
    """`root`'s sheet-metadata.json, which pack writes; None when it cannot be read."""
    try:
        data = json.loads((Path(root) / "sheet-metadata.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def absent(metadata: dict, direction: str | None, name: str) -> bool:
    """Whether `metadata` marks pass `name` absent in `direction`, so it ships no sheet."""
    branch = metadata.get(direction, {}) if direction else metadata
    layer = branch.get(name, {}) if isinstance(branch, dict) else {}
    return bool(isinstance(layer, dict) and layer.get("absent", False))


def shipped(spec: EntitySpec, metadata: dict | None, calibration: dict, forecast: dict,
            root: str | Path | None = None) -> dict:
    """The budget verdict on what a packed build ships: `packed_cost` of the sheets in `root`
    judged by `judge`.

    The forecast (`estimate`) is judged instead when the metadata (`read_sheet_metadata`) is
    unreadable or malformed, or when a pass it does not mark absent has no packed row, so a
    sheet the metadata misses is never priced at 0. `basis` says which was judged and
    `unpriced` names the passes without a packed row. `questions` is the checklist an agent
    answers past the hard limit, empty under it."""
    packed, unpriced, reason = None, [], None
    if metadata is None:
        reason = "sheet metadata unreadable"
    else:
        try:
            packed = packed_cost(spec, metadata, calibration, root)
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            reason = f"sheet metadata malformed ({type(exc).__name__}: {exc})"
        else:
            priced = {row["key"] for row in packed["passes"]}
            for direction in drawn_views(spec):
                for name in spec.passes or ("base",):
                    key = f"{direction}/{name}" if direction else name
                    if key not in priced and not absent(metadata, direction, name):
                        unpriced.append(key)
            if unpriced:
                reason = "no packed row for " + ", ".join(unpriced)
    if reason is None:
        total, what = packed["estimated_bytes"], "packed HQ source cost"
    else:
        total, what = forecast["estimated_bytes"], f"estimated HQ source cost ({reason})"
    warnings, errors = judge(total, calibration, what)
    return {"basis": "estimate" if reason else "packed", "reason": reason,
            "unpriced": unpriced, "estimated_bytes": total, "estimated_mib": total / MIB,
            "packed": packed, "warnings": warnings, "errors": errors,
            "questions": (questions(spec, metadata, packed)
                          if total > calibration["threshold_mib"]["hard"] * MIB else [])}


MANY_LAYERS = 8     # per view; past it the checklist asks whether the split went too far


def questions(spec: EntitySpec, metadata: dict | None, packed: dict | None) -> list[str]:
    """What to check on a build past the hard limit, each with this build's own numbers. It asks
    only what the build's passes raise. Nothing refuses on it: an agent answers in its report
    (`skills/forge-render/SKILL.md`)."""
    metadata = metadata or {}
    rows = (packed or {}).get("passes", [])
    pictures = drawn_views(spec)
    branches = [metadata.get(one, {}) if one else metadata for one in pictures]
    layers = [b for b in branches if isinstance(b, dict)]

    def split(name: str) -> bool:
        return any(isinstance(b.get(name), dict) and b[name].get("split") for b in layers)

    moving = [name for name in spec.passes if spec.frames_for(name) > 1
              and not all(absent(metadata, one, name) for one in pictures)]
    whole = [name for name in moving if not split(name)]
    whole = [name for name in whole if name not in spec.crop_passes]
    solid = [name for name in whole if name in ("base", "mechanism", "shadow")]
    loose = [name for name in whole if name not in solid]
    asked = []
    if len(pictures) > 1 and len(pictures) == len(output_names(spec.views, spec.directions)):
        asked.append(f"Views: {len(pictures)} views ship {len(pictures)} pictures. Do any two look "
                     "the same? Give those one source view and it ships once.")
    if moving:
        longest = max(moving, key=spec.frames_for)
        frames = spec.frames_for(longest)
        speed = spec.speed_for(frames)
        asked.append(f"Poses: {frames} frames, a new one every {1 / speed:.1f} ticks at "
                     f"animation_speed {speed:g} and progress 1. Have you compared fewer poses per "
                     "turn side by side at game zoom?")
        asked.append(f"Loop: {frames} frames in {longest}. Which parts need the whole loop, and "
                     "which repeat sooner? `forge diag motion` lists each part's cycle.")
    if solid:
        asked.append(f"Still parts: {', '.join(solid)} store every pixel on every frame. Does all "
                     "of it move, or could moving parts be drawn over one still picture?")
    if loose:
        asked.append(f"Overlays: {', '.join(loose)} ship at the full frame. Could they be cropped "
                     "to what is visible?")
    count: dict[str, int] = {}
    for row in rows:
        view = row["key"].rpartition("/")[0]
        count[view] = count.get(view, 0) + row["layers"]
    if count and max(count.values()) > MANY_LAYERS:
        low, high = min(count.values()), max(count.values())
        asked.append(f"Layers: {low if low == high else f'{low} to {high}'} per view. Would fewer, "
                     "larger pieces cost much more?")
    if rows:
        top = sorted(rows, key=lambda row: -row["estimated_bytes"])[:3]
        asked.append("Largest: " + ", ".join(
            f"{row['key']} {row['estimated_bytes'] / MIB:.1f} MiB" for row in top)
            + ". Is each worth its share?")
    asked.append("Hand-made images: do any that ship beside these sheets, such as port covers, "
                 "gauges or masks, carry empty or unused frames?")
    return asked


def notice(build: str, verdict: dict | None) -> str | None:
    """The memory checklist to print for `verdict` (`shipped`), None under the hard limit."""
    asked = (verdict or {}).get("questions")
    if not asked:
        return None
    limit = load_calibration()["threshold_mib"]
    return "\n".join([
        f"WARNING: {build} {'packs to' if verdict.get('basis') == 'packed' else 'is forecast at'} "
        f"{verdict['estimated_mib']:.1f} MiB "
        f"(target {limit['target']}, limit {limit['hard']}). Nothing is blocked.",
        "Answer each question that applies in your report to the owner and in the model's log.md:",
        *(f"{i}. {line}" for i, line in enumerate(asked, 1))])


def packed_notice(build: str, spec: EntitySpec, root: str | Path) -> str | None:
    """`notice` for a build just packed into `root`."""
    calibration = load_calibration()
    return notice(build, shipped(spec, read_sheet_metadata(root), calibration,
                                 estimate(spec, calibration), root))

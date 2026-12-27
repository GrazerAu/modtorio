"""Preflight sprite storage and inspect packed alpha usage."""

from __future__ import annotations

import argparse
import importlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.budget import (  # noqa: E402
    absent as _absent, cropped_estimate, estimate, inspect_sheet, load_calibration, notice,
    read_sheet_metadata as _sheet_metadata, shipped,
)
from forge.contract import drawn_views  # noqa: E402
from forge.sheet import filename_for  # noqa: E402
from forge.views import output_names  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(prog="sprite_budget")
    p.add_argument("build")
    p.add_argument("--post", action="store_true", help="inspect packed sheets")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--calibration", default=None)
    p.add_argument("--json", action="store_true")
    a = p.parse_args()

    spec = entities.load(a.build).SPEC
    calibration = load_calibration(a.calibration) if a.calibration else load_calibration()
    result = estimate(spec, calibration)
    if a.post:
        root = Path(a.out) / spec.id
        read = _sheet_metadata(root)
        metadata = read or {}
        sheets = {}
        directions = output_names(spec.views, spec.directions) or (None,)
        for direction in directions:
            for pass_name in spec.passes:
                if _absent(metadata, direction, pass_name):
                    continue
                filename = filename_for(spec, pass_name, direction)
                path = root / filename
                key = f"{direction}/{pass_name}" if direction else pass_name
                if not path.exists():
                    result["errors"].append(f"missing packed sheet: {path}")
                    continue
                sheets[key] = inspect_sheet(path, spec, pass_name)
        result["sheets"] = sheets
        drawn = {name or "" for name in drawn_views(spec)}
        result["alpha_cropped_estimate"] = cropped_estimate(
            spec, {k: v for k, v in sheets.items() if k.rpartition("/")[0] in drawn}, calibration
        )
        # The packed sheets decide; the full-canvas forecast's warnings stay in the record.
        verdict = shipped(spec, read, calibration, result, root)
        result["shipped"] = verdict
        result["forecast_warnings"] = result["warnings"]
        result["warnings"] = verdict["warnings"]
        result["errors"] = result["errors"] + verdict["errors"]
        if verdict["packed"] is not None:
            result["packed"] = verdict["packed"]

    if a.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        label = "PROVISIONAL" if result["status"] == "provisional" else "ENFORCED"
        print(f"[budget] {label}: {spec.id} {result['estimated_mib']:.2f} MiB HQ "
              f"estimate; {result['decoded_mib']:.2f} MiB decoded RGBA; "
              f"{result['renders']} images to render")
        for row in result["passes"]:
            print(f"[budget] {row['name']}: {row['frames']} frame(s) x "
                  f"{row['directions']} direction(s), "
                  f"{row['frame_width']}x{row['frame_height']} -> "
                  f"{row['estimated_bytes'] / (1024*1024):.2f} MiB")
        if "alpha_cropped_estimate" in result:
            crop = result["alpha_cropped_estimate"]["estimated_mib"]
            print(f"[budget] alpha-cropped estimate: {crop:.2f} MiB")
        if "packed" in result:
            packed = result["packed"]
            for row in packed["passes"]:
                print(f"[budget] shipped {row['key']}: {row['layers']} layer(s), "
                      f"{row['frames']} frame(s), "
                      f"{row['estimated_bytes'] / (1024*1024):.2f} MiB HQ, "
                      f"{row['decoded_bytes'] / (1024*1024):.2f} MiB RGBA8 "
                      f"(unsplit {row['unsplit_pixels'] * 4 / (1024*1024):.2f}), "
                      f"priced from {row['basis']}"
                      + (f" ({', '.join(row['unread'])} unread)" if row["unread"] else ""))
            print(f"[budget] shipped total: {packed['decoded_mib']:.2f} MiB RGBA8, "
                  f"{packed['estimated_mib']:.2f} MiB HQ estimate; unsplit "
                  f"{packed['unsplit_decoded_mib']:.2f} MiB RGBA8")
        if "shipped" in result:
            verdict = result["shipped"]
            print(f"[budget] judged: {verdict['estimated_mib']:.2f} MiB HQ, from the "
                  f"{verdict['basis']}" + (f" ({verdict['reason']})" if verdict["reason"] else ""))
        for message in result["warnings"]:
            print(f"[budget] WARN: {message}")
        for message in result["errors"]:
            print(f"[budget] ERROR: {message}")
        if text := notice(a.build, result.get("shipped")):
            print(text)
    return 2 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

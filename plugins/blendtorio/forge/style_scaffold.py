"""Build the initial style.json for a project created with forge new."""
from __future__ import annotations

import json
from pathlib import Path

from .style import TEMPLATE, envelope


def starter_band(asset_class: str, rows: list[dict]) -> dict:
    """Keep the hot-pixel share advisory when all three walls measure zero."""
    band = envelope(rows)
    if asset_class == "wall" and band["hot_saturated"][1] == 0:
        del band["hot_saturated"]
    return band


def scaffold_profile(project: str, build: str, template: Path = TEMPLATE) -> dict:
    """Give a new project its own copy of the measured bands and claim its first build."""
    tpl = json.loads(template.read_text(encoding="utf-8"))
    reference = tpl["vanilla_reference"]
    bands = {}
    for asset_class, rows in reference.items():
        method = "method" if asset_class == "building" else f"{asset_class}_method"
        bands[asset_class] = {
            **starter_band(asset_class, rows),
            "derivation": f"The envelope of vanilla_reference.{asset_class} (forge.style.envelope).",
            "method": tpl[method],
        }
    if "building_grade" in tpl:
        bands["building"]["grade"] = tpl["building_grade"]
    if "overhang_tile_rows" in tpl:
        bands["building"]["overhang_tile_rows"] = tpl["overhang_tile_rows"]
    elif "height_over_footprint" in tpl:
        bands["building"]["height_over_footprint"] = tpl["height_over_footprint"]
    return {
        "$comment": "Written by `forge new` from library/style/project-template.json. "
                    "Tune the bands, add a palette and tiers, and list builds without the "
                    "project prefix under extra_builds.",
        "version": 1,
        "display_name": project,
        "build_prefix": project.replace("-", "_") + "_",
        "extra_builds": {build: "Created by forge new."},
        "palette": {},
        "tiers": {},
        "bands": bands,
        "materials": tpl.get("materials", {"version": 1, "library_required": False}),
        "vanilla_reference": reference,
    }

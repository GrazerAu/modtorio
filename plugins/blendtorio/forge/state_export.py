"""Optional native animation export between loop packing and render checks.

A build supplies STATE_EXPORT. Ordinary buildings keep the existing loop-only
receipt. The script writes a new directory and checks it before publication.
"""
from hashlib import sha256
from pathlib import Path
import json
import re
import sys
from uuid import uuid4

from . import atlas, budget, entities, paths
from .hashing import file_sha256


def phases(turn_counts, start_count, stop_counts, *, ticks=5, engage=5):
    """Slices for a rest pose, a start that ends at the first boundary, and one
    coast for each possible exit. Stays at rest if work disappears during engage.
    A restart during coast waits for that coast to finish. Offsets are zero-based.
    Store stops in arrival order (stop1, ..., stop0), immediately after startup.
    """
    n = len(turn_counts)
    if not n or len(stop_counts) != n or any(
            type(k) is not int or k < 1 for k in (*turn_counts, start_count, *stop_counts, ticks, engage)):
        raise ValueError("Each working section needs a stop and positive whole frame counts")
    if max(sum(turn_counts), 1 + start_count + sum(stop_counts)) > 255:
        raise ValueError("A state sheet exceeds the 255-frame sequence limit")
    rows = [("idle", "engage", "idle", "transitions", 0, 1, 1),
            ("engage", "start", "idle", "transitions", 0, 1, engage)]

    def moving(name, next_index, bank, offset, count):
        return (name, f"turn{next_index}", f"stop{next_index}", bank, offset, count, count * ticks)

    rows.append(moving("start", 1 % n, "transitions", 1, start_count))
    offset = 0
    for i, count in enumerate(turn_counts):
        rows.append(moving(f"turn{i}", (i + 1) % n, "steady", offset, count))
        offset += count
    offset = 1 + start_count
    stops = []
    for i, count in enumerate(stop_counts):
        stops.append((f"stop{(i + 1) % n}", "start", "idle", "transitions", offset, count, count * ticks))
        offset += count
    return rows + stops[-1:] + stops[:-1]


def inputs(build, config):
    """Track bundle helpers too, including any shared by sibling builds."""
    root = entities.source_root(build).resolve()
    script = (root / config["script"]).resolve()
    if not paths.within(script, root) or script.suffix != ".py":
        raise ValueError("State exporter must be a Python file in its bundle")
    files = [script, entities.find(build).path, Path(__file__), budget.DEFAULT_CALIBRATION]
    for name in config["inputs"]:
        target = (root / name).resolve()
        if not paths.within(target, root.parent):
            raise ValueError(f"Export input outside its project: {name}")
        files.append(target)
    return {paths.display(p): file_sha256(p) for p in files}


def inspect(folder, spec, expected):
    """Account for actual sheet dimensions and atlas space, including the shadow."""
    import numpy as np
    from PIL import Image
    manifest = json.loads((folder / "export.json").read_text(encoding="utf8"))
    layout = json.loads((folder / "placements.json").read_text(encoding="utf8"))
    files = set(expected) | {"placements.json", "wiring.lua"}
    if (folder.is_symlink() or not expected or len(set(expected)) != len(expected)
            or any(not re.fullmatch(r"[a-zA-Z0-9_-]+\.png", name) for name in expected)
            or {p.name for p in folder.iterdir()} != files | {"export.json"}
            or {key + ".png" for key in layout} != set(expected)
            or manifest["master"].lower() != spec.source.expected_sha256.lower()
            or any(p.is_symlink() or not p.is_file() for p in folder.iterdir())
            or manifest["files"] != {name: sha256((folder / name).read_bytes()).hexdigest() for name in files}):
        raise ValueError("State files, hashes or master differ from the export declaration")
    lua = (folder / "wiring.lua").read_text(encoding="utf8")
    calibration = budget.load_calibration()
    total = 0
    for name in expected:
        m = layout[Path(name).stem]
        w, h, cols, count = (m[k] for k in ("width", "height", "line_length", "frames"))
        if any(type(k) is not int or k <= 0 for k in (w, h, cols, count)) or f'/{name}"' not in lua:
            raise ValueError(f"Invalid state placement or missing wiring for {name}")
        with Image.open(folder / name) as image:
            size = w * min(cols, count), h * ((count + cols - 1) // cols)
            if image.mode != "RGBA" or image.size != size:
                raise ValueError(f"State sheet size or format differs from placement for {name}")
            costs = atlas.sheet_costs(np.asarray(image.getchannel("A")), w, h, cols, count)
            rate = calibration["bytes_per_pixel"]["shadow" if name == "shadow.png" else "color_hq"]
            total += round(sum(costs) * rate)
    warnings, errors = budget.judge(total, calibration, "state sheets")
    if errors:
        raise ValueError("; ".join(errors))
    return {"estimated_bytes": total, "warnings": warnings}


def publish(build, spec, config, root, previous, step, force):
    """Select an intact prior delivery or create a fresh one. No in-place replacement."""
    from . import workflow
    fingerprint = inputs(build, config)
    if not force and current(build, spec, config, root, previous, fingerprint):
        return previous
    script = entities.source_root(build) / config["script"]
    folder = root / "states" / uuid4().hex
    argv = [sys.executable, str(script), "--out", str(folder)]
    step("render animation states", argv)
    step("check animation states", argv + ["--check"])
    cost = inspect(folder, spec, config["sheets"])
    if fingerprint != inputs(build, config):
        raise ValueError("State exporter inputs changed during rendering")
    return {"folder": str(folder.resolve()), "inputs": fingerprint, "budget": cost,
            "master": spec.source.expected_sha256, "sheets": list(config["sheets"]),
            "outputs": workflow._plain_records(sorted(folder.iterdir()))}


def current(build, spec, config, root, state, fingerprint=None):
    if not isinstance(state, dict) or state.get("master") != getattr(spec.source, "expected_sha256", None):
        return False
    try:
        folder = Path(state["folder"])
        expected = {*config["sheets"], "wiring.lua", "export.json", "placements.json"}
        return (not folder.is_symlink() and folder.resolve().parent == (root / "states").resolve()
                and list(config["sheets"]) == state["sheets"]
                and state["inputs"] == (fingerprint or inputs(build, config))
                and {p.name for p in folder.iterdir()} == expected
                and all(p.is_file() and not p.is_symlink() for p in folder.iterdir())
                and {row["path"]: row["sha256"] for row in state["outputs"]}
                == {str(p): file_sha256(p) for p in folder.iterdir()})
    except (OSError, KeyError, ValueError, TypeError):
        return False

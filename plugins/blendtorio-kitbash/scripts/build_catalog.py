"""List every building sheet of a Factorio version again, for the maintainer after a game update.

    python build_catalog.py <data folder> <base dump> <Space Age dump>            # compare and write nothing
    python build_catalog.py <data folder> <base dump> <Space Age dump> --write    # update library/

People who use the plugin never need it, because the lists it writes ship in `library/`. To make the dumps, run that
Factorio version with `--dump-data` in two private profiles, one with only `base` on and one with `base`, `elevated-rails`,
`quality`, `recycler` and `space-age`. Each run writes `script-output/data-raw-dump.json`.

It writes `catalog.jsonl`, one row per sprite layer, and `sheets.sha256`. It never writes a picture. A new donor needs a note in
`library/donors.json` first. `library/picks.json` names the sheets on the shortlist.

The cuts in `extract.py` and `isolate.py` were traced on the old sheets, and a new checksum makes the build cut the new ones with
them. So look at every part cut from a sheet listed here as changed before publishing.
"""
import argparse
import hashlib
import json
import re
from collections import defaultdict
from functools import cache
from pathlib import Path

from PIL import Image, ImageChops

LIBRARY = Path(__file__).resolve().parent.parent / "library"
GROUPS = {
    "Processing": "assembling-machine furnace lab mining-drill agricultural-tower beacon",
    "Power": "generator reactor boiler solar-panel electric-pole accumulator heat-pipe burner-generator heat-interface electric-energy-interface lightning-attractor fusion-generator fusion-reactor",
    "Fluid": "pipe pipe-to-ground pump offshore-pump storage-tank valve infinity-pipe",
    "Handling": "transport-belt underground-belt splitter loader loader-1x1 linked-belt lane-splitter inserter roboport",
    "Storage": "container proxy-container simple-entity-with-owner simple-entity-with-force logistic-container infinity-container linked-container market",
    "Signals": "arithmetic-combinator decider-combinator selector-combinator constant-combinator power-switch display-panel programmable-speaker lamp radar",
    "Defence": "wall gate ammo-turret electric-turret fluid-turret artillery-turret land-mine",
    "Space": "rocket-silo cargo-landing-pad cargo-bay asteroid-collector thruster space-platform-hub",
    "Rail": "train-stop rail-signal rail-chain-signal rail-ramp rail-support straight-rail half-diagonal-rail curved-rail-a curved-rail-b elevated-straight-rail elevated-half-diagonal-rail elevated-curved-rail-a elevated-curved-rail-b legacy-straight-rail legacy-curved-rail",
}
TYPES = {t: group for group, ts in GROUPS.items() for t in ts.split()}
SKIP = {"circuit_connector", "circuit_connector_sprites", "water_reflection", "corpse", "dying_explosion"}
FIELDS = "frame_count line_length lines_per_file animation_speed repeat_count frame_sequence run_mode direction_count variation_count shift scale x y position draw_as_glow draw_as_light draw_as_shadow blend_mode".split()
LEFT_OUT = ("/icons/", "empty.png", "rail-segment-visualisations", "radius-visualization", "-reflection")


def sprites(obj, path=""):
    """Every sprite layer below a prototype: where it sits, its files, its cell size and its settings."""
    if isinstance(obj, list):
        for i, child in enumerate(obj):
            yield from sprites(child, f"{path}[{i + 1}]")
    if not isinstance(obj, dict):
        return
    files = obj.get("filenames") or [obj.get("filename", "")]
    if obj.get("stripes"):
        files = [stripe["filename"] for stripe in obj["stripes"]]
    if files and isinstance(files[0], str) and files[0].endswith(".png") and "/graphics/" in files[0]:
        size = obj.get("size", 0)
        w, h = size if isinstance(size, list) else (size, size)
        w, h = obj.get("width", w), obj.get("height", h)
        if w and h and not any(s in files[0] for s in LEFT_OUT):
            meta = {k: obj[k] for k in FIELDS if k in obj}
            if obj.get("stripes"):
                meta["stripes"] = obj["stripes"]
            yield path, files, w, h, meta
    for key, child in obj.items():
        if key not in SKIP and isinstance(child, (list, dict)):
            yield from sprites(child, path + "." + key if path else key)


def sheet(file):
    """`__base__/graphics/x.png` as it sits below the data folder."""
    pack, rest = file.split("/", 1)
    return f"{pack.strip('_')}/{rest}"


@cache
def size(path):
    with Image.open(path) as im:
        return im.size


def role(path, meta):
    if meta.get("draw_as_shadow") or "shadow" in path:
        return "Shadow"
    if "frozen" in path:
        return "Frozen"
    if meta.get("draw_as_glow") or meta.get("draw_as_light") or re.search("glow|emission|light", path):
        return "Light"
    if re.search("pipe|connection|connector|patch|cover", path):
        return "Fitting"
    if re.search("door|opening|closing|folding|preparing|attack|charge|discharge", path):
        return "Action"
    return "Mechanism" if meta.get("frame_count", 1) > 1 else "Structure"


def collect(data, dumps):
    """One row per distinct layer, in prototype order, the buildings without a sheet, and sheets that are not on disk."""
    rows, buildings, absent = {}, defaultdict(list), set()
    for mode, dump in dumps.items():
        raw = json.loads(dump.read_bytes())
        for kind, group in TYPES.items():
            for name, entity in raw.get(kind, {}).items():
                if name.startswith(("dummy-", "factorio-logo-", "hidden-")):
                    continue
                buildings[name].append(mode)
                for path, files, w, h, meta in sprites(entity):
                    key = (name, tuple(files), w, h, json.dumps(meta, sort_keys=True))
                    gone = {sheet(f) for f in files if not (data / sheet(f)).is_file()}
                    if gone:
                        absent |= gone
                        continue
                    if key not in rows:
                        rows[key] = dict(name=name, group=group, pack=files[0].split("/")[0].strip("_"),
                                         role=role(path + " " + files[0], meta), paths=[path], modes=[mode], files=files,
                                         sizes=[list(size(data / sheet(f))) for f in files], w=w, h=h, meta=meta)
                        continue
                    row = rows[key]
                    row["modes"] += [mode] if mode not in row["modes"] else []
                    row["paths"] += [path] if path not in row["paths"] else []
    return list(rows.values()), sorted(buildings.keys() - {r["name"] for r in rows.values()}), sorted(absent)


@cache
def changes(data, files, w, h, cols, lines, x, y, frames):
    """The box that holds every visible change across the first view, or None for a still loop."""
    if max(frames) > cols * lines * len(files):
        raise ValueError(f"{sheet(files[-1])} has no room for frame {max(frames)} of its prototype")
    first, page, opened, boxes = None, None, None, []
    for frame in frames:
        line, column = divmod(frame - 1, cols)
        number, line = divmod(line, lines)
        if page != number:
            page = number
            with Image.open(data / sheet(files[page])) as src:
                opened = src.convert("RGBA")
        left, top = x + column * w, y + line * h
        if left < 0 or top < 0 or left + w > opened.width or top + h > opened.height:
            raise ValueError(f"{sheet(files[page])} has no room for frame {frame} of its prototype")
        part = opened.crop((left, top, left + w, top + h)).convert("RGBa").convert("RGBA")
        if first is None:
            first = part
        elif box := ImageChops.difference(first, part).getbbox(alpha_only=False):
            boxes.append(box)
    return [pick(b[i] for b in boxes) for i, pick in enumerate((min, min, max, max))] if boxes else None


ONE_OFF = ("door|hatch|fold|prepar|attack|charg|raising|rising|cool-down|warm-up|arm_0|wagon_connection|open|closing|gun-extension|"
           "shooting|power_on|overlay_start|arms-|muzzle|ammo-|recoil")


def describe(data, row):
    """Add the sheet's columns and rows, what moves, and a guess at why."""
    meta, path, name = row["meta"], row["paths"][0], row["name"]
    count, x, y = meta.get("frame_count", 1), meta.get("x", 0), meta.get("y", 0)
    (width, height), stripe = row["sizes"][0], meta.get("stripes", [{}])[0]
    if x + row["w"] > width or y + row["h"] > height:
        raise ValueError(f"{sheet(row['files'][0])} is smaller than one frame of its prototype")
    row["cols"] = stripe.get("width_in_frames") or meta.get("line_length") or (width - x) // row["w"]
    row["lines"] = stripe.get("height_in_frames") or meta.get("lines_per_file") or (height - y) // row["h"]
    if count <= 1:
        row["motion"] = "Angles" if meta.get("direction_count", 1) > 1 else "Still"
        return
    frames = tuple(sorted(set(meta.get("frame_sequence") or range(1, count + 1))))
    row["bounds"] = changes(data, tuple(row["files"]), row["w"], row["h"], row["cols"], row["lines"], x, y, frames)
    if not row["bounds"]:
        row["motion"] = "No visible change"
    elif name in ("rail-signal", "rail-chain-signal") or "belt_reader" in path or "resource_indicator" in path:
        row["motion"] = "State / pose"
    elif re.search(ONE_OFF, path + " " + row["files"][0]) or name == "gate":
        row["motion"] = "Action"
    else:
        row["motion"] = "Cycle candidate"


def shortlist(rows):
    """Put each sheet that `picks.json` names on the shortlist. Every pattern must match a sheet."""
    picks = json.loads((LIBRARY / "picks.json").read_text("utf8"))
    patterns = [(group, re.compile(key), tip) for group, entries in picks.items() for key, tip in entries.items()]
    used = set()
    for row in rows:
        row["pick"] = "Other sheets"
        for group, pattern, tip in patterns:
            if pattern.fullmatch(Path(row["files"][0]).stem):
                row.update(pick=group, tip=tip)
                used.add(pattern.pattern)
                break
    return [pattern.pattern for _, pattern, _ in patterns if pattern.pattern not in used]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("data", type=Path, help="the data folder of that Factorio version, which holds base/")
    parser.add_argument("base", type=Path, help="data-raw-dump.json with only base on")
    parser.add_argument("expansion", type=Path, help="data-raw-dump.json with Space Age on")
    parser.add_argument("--write", action="store_true", help="update library/catalog.jsonl and library/sheets.sha256")
    args = parser.parse_args()
    data = args.data.resolve()
    rows, bare, absent = collect(data, {"Base": args.base, "Expansion": args.expansion})
    problems = [f"{s} is in the dump but not in {data}" for s in absent]
    for row in rows:
        try:
            describe(data, row)
        except ValueError as error:
            problems.append(str(error))
    unmatched = shortlist(rows)
    for number, row in enumerate(rows, 1):
        row["id"] = number
    notes, names = json.loads((LIBRARY / "donors.json").read_text("utf8")), {r["name"] for r in rows}
    sheets = sorted({sheet(f) for r in rows for f in r["files"]})
    sums = {s: hashlib.sha256((data / s).read_bytes()).hexdigest() for s in sheets}
    lines = [json.dumps(r, separators=(",", ":")) for r in rows]
    print(f"{len(names)} donors, {len(rows)} layers, {len(sheets)} sheets. No sheet: {', '.join(bare) or 'none'}")

    before = dict(reversed(line.split(None, 1)) for line in (LIBRARY / "sheets.sha256").read_text("utf8").splitlines())
    for label, found in (("new", sums.keys() - before), ("gone", before.keys() - sums),
                         ("changed", {s for s in sums.keys() & before if sums[s] != before[s]})):
        print(f"{len(found)} sheets {label}" + "".join(f"\n  {s}" for s in sorted(found)))
    same = lines == (LIBRARY / "catalog.jsonl").read_text("utf8").splitlines()
    print("The catalogue is " + ("unchanged" if same else "different"))

    problems += [f"no note in donors.json for {n}" for n in sorted(names - notes.keys())]
    problems += [f"donors.json still has {n}" for n in sorted(notes.keys() - names)]
    problems += [f"picks.json matches no sheet with {p}" for p in unmatched]
    if problems:
        raise SystemExit("Fix these first:\n  " + "\n  ".join(problems))
    if args.write:
        (LIBRARY / "catalog.jsonl").write_bytes(("\n".join(lines) + "\n").encode("utf8"))
        (LIBRARY / "sheets.sha256").write_bytes("".join(f"{sums[s]}  {s}\n" for s in sheets).encode("utf8"))
        print(f"Updated {LIBRARY}")


if __name__ == "__main__":
    main()

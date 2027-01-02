"""Build the kitbash parts library on this computer from its own Factorio install.

    python build_library.py --check                      # say what would be built and write nothing
    python build_library.py --factorio-data <folder>     # build into ~/blendtorio-kitbash/<Factorio version>
    python build_library.py --factorio-data <folder> --out <folder>

The plugin ships no Factorio artwork, because Wube's terms allow its art to be distributed only as part of a mod. This
script reads the sheets from the data folder of an installed copy and never writes there. Keep the built library on this
computer. Run it once, and again after a Factorio update. It needs Pillow, numpy and scipy and about 700 MB of disk.
It builds into a new or empty folder only, and never deletes or replaces a file.

Sheets that are absent (no Space Age) or that changed since the masks were traced are left out with the parts cut from them.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "library"
MARK = "kitbash-library.json"
NOTICE = """The pictures in this folder are Factorio artwork, copyright Wube Software Ltd., copied or cut from the Factorio install on
this computer. They are not covered by the licence of the plugin that built them. The one exception is basin-water, which
the plugin paints itself.

Wube's terms (https://www.factorio.com/terms-of-service) let you include and distribute works derived from Factorio assets
as part of your mod. They do not allow distributing the original art otherwise. Do not publish this folder, commit it to a
public repository, or share it as an asset pack.
"""


def find_data():
    """The data folder of a Factorio install in the usual places, or None."""
    named = os.environ.get("FACTORIO_DATA")
    home = Path.home()
    places = [named] if named else [
        "C:/Program Files (x86)/Steam/steamapps/common/Factorio/data", "C:/Program Files/Factorio/data",
        home / ".steam/steam/steamapps/common/Factorio/data", home / ".local/share/Steam/steamapps/common/Factorio/data",
        home / "Library/Application Support/Steam/steamapps/common/Factorio/factorio.app/Contents/data",
        "/Applications/factorio.app/Contents/data"]
    return next((Path(p) for p in places if (Path(p) / "base/info.json").is_file()), None)


def inspect(data):
    """Catalog rows with their files resolved, the sheets that match, and why the others do not."""
    known = dict(reversed(line.split(None, 1)) for line in (SOURCE / "sheets.sha256").read_text("utf8").splitlines())
    usable, refused = set(), {}
    for sheet, digest in known.items():
        path = data / sheet
        if not path.is_file():
            refused[sheet] = "missing"
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            refused[sheet] = "changed"
        else:
            usable.add(sheet)
    rows = [json.loads(line) for line in (SOURCE / "catalog.jsonl").read_text("utf8").splitlines()]
    for row in rows:
        mine = [f.replace("__", "", 1).replace("__/", "/", 1) for f in row["files"]]
        row.update(sheets=["sheets/" + s for s in mine], present=usable.issuperset(mine),
                   paths_on_disk=[data / s for s in mine],
                   frame=f"frames/{row['name']}/{row['id']:04}-{Path(mine[0]).stem}.png")
    return rows, usable, refused


def copy_sheets(data, out, usable):
    for sheet in sorted(usable):
        target = out / "sheets" / sheet
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(data / sheet, target)


def first_frames(rows, out):
    """The first playback step of each layer at its own cell size, as a transparent PNG."""
    opened, sheet = None, None
    for row in rows:
        meta = row["meta"]
        line, column = divmod((meta.get("frame_sequence") or [1])[0] - 1, row["cols"])
        page, line = divmod(line, row["lines"])
        if opened != row["paths_on_disk"][page]:
            opened = row["paths_on_disk"][page]
            with Image.open(opened) as src:
                sheet = src.convert("RGBA")
        x, y = meta.get("x", 0) + column * row["w"], meta.get("y", 0) + line * row["h"]
        target = out / row["frame"]
        target.parent.mkdir(parents=True, exist_ok=True)
        sheet.crop((x, y, x + row["w"], y + row["h"])).save(target)


def page(template, **values):
    text = (SOURCE / template).read_text("utf8")
    for key, value in values.items():
        text = text.replace(f"/*{key}*/", value if isinstance(value, str) else json.dumps(value).replace("<", "\\u003c"))
    return text


def refusal(data, out, usable):
    """Why this build must not start, or None."""
    if not usable:
        return "No sheet in this install matches the library, so there is nothing to build."
    if out == data or data in out.parents:
        return f"{out} is inside the Factorio data folder. Choose another folder with --out."
    if out.exists() and not out.is_dir():
        return f"{out} is a file. Choose a folder with --out."
    if (out / MARK).exists():
        return f"{out} already holds a library. To build it again, delete that folder yourself or choose another with --out."
    if out.exists() and any(out.iterdir()):
        return f"{out} holds other files or a build that did not finish. Choose an empty folder with --out."
    return None


def build(data, out, version, rows, usable, refused):
    from extract import extract
    from kit import Parts

    present = [r for r in rows if r["present"]]
    copy_sheets(data, out, usable)
    first_frames(present, out)
    items, skipped = extract(rows, Parts(data, usable), out / "components")
    guides = json.loads((SOURCE / "donors.json").read_text("utf8"))
    private = ("present", "paths_on_disk")
    shown = [{k: v for k, v in r.items() if k not in private} for r in present]
    with (out / "library.jsonl").open("w", encoding="utf8", newline="\n") as stream:
        for row in shown:
            print(json.dumps(dict(row, note=guides[row["name"]])), file=stream)
    donors = {r["name"] for r in shown}
    payload = dict(rows=shown, version=version, guides={k: v for k, v in guides.items() if k in donors}, root="sheets")
    (out / "index.html").write_text(page("index.template.html", DATA=payload), "utf8")
    coverage = json.loads((out / "components/coverage.json").read_text("utf8"))
    (out / "components/index.html").write_text(
        page("components.template.html", DATA=items, COVERAGE=coverage, VERSION=version), "utf8")
    (out / "NOTICE.txt").write_text(NOTICE, "utf8")
    record = dict(factorio=version, sheets=len(usable), layers=len(shown), parts=len(items), refused=refused, skipped=sorted(skipped))
    (out / MARK).write_text(json.dumps(record, indent=1), "utf8")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--factorio-data", type=Path, help="the data folder that holds base/ (default: FACTORIO_DATA or the usual installs)")
    parser.add_argument("--out", type=Path, help="a new or empty folder (default: ~/blendtorio-kitbash/<Factorio version>)")
    parser.add_argument("--check", action="store_true", help="compare the sheets and write nothing")
    args = parser.parse_args()
    data = args.factorio_data.expanduser() if args.factorio_data else find_data()
    if not data or not (data / "base/info.json").is_file():
        print("No Factorio data folder found. Pass --factorio-data <folder that holds base/>.", file=sys.stderr)
        return 2
    data = data.resolve()
    version = json.loads((data / "base/info.json").read_text("utf8"))["version"]
    out = (args.out or Path.home() / "blendtorio-kitbash" / version).expanduser().resolve()
    print(f"Factorio {version} at {data}")
    rows, usable, refused = inspect(data)
    layers = sum(r["present"] for r in rows)
    print(f"{len(usable)} sheets match; left out: {dict(Counter(refused.values())) or 'none'}")
    print(f"{layers} of {len(rows)} layers available")
    if args.check:
        return 0
    problem = refusal(data, out, usable)
    if problem:
        print(problem, file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    record = build(data, out, version, rows, usable, refused)
    print(f"{record['layers']} layers and {record['parts']} parts in {out}")
    if record["skipped"]:
        print(f"{len(record['skipped'])} pieces skipped; {MARK} lists them")
    print(f"Open {out / 'index.html'} or {out / 'components/index.html'}")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    raise SystemExit(main())

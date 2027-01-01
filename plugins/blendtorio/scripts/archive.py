"""Snapshot a build's presentation artefacts into an immutable, numbered folder.

    python scripts/archive.py my_building

`out/` is render scratch and every build overwrites it, so the only copy of how
revision N looked used to be the render sitting there until revision N+1 ran.
That is fine for a sprite -- it is reproducible from the build's source -- and useless
for a human, who wants to put rev. 14 next to rev. 15 and decide which roll
reads better. Recovering it meant checking out an old commit and re-rendering,
minutes of GPU to answer a question a saved PNG answers instantly.

So: after a revision is rendered and committed, archive it.

    out/<entity-id>/revisions/rev16/
        placement.png  context.png  loop.webp  turntable.png
        frame0000.png            -- one shipped base frame, unscaled
        manifest.txt             -- revision, commit, spec numbers, timestamp

**A revision folder is written once and never rewritten.** Re-running with the
same revision is an error, not an overwrite -- `--force` exists but the whole
point of the directory is that the record cannot rot. Bump `REVISION` in the
build's `layout.py` when the geometry changes; that datum is the one source of
truth for which revision the working tree is, and both this script and the
design brief read from it.

The archive lives under `out/` and so is gitignored, deliberately. It is a
local review aid, not a tracked asset -- committing a 10 MB GIF per revision
into a repo whose whole argument is "the render is reproducible from source"
would be the wrong trade. It survives everything except deleting `out/`.
"""

from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities, paths  # noqa: E402
from forge.workflow import require_fresh_sheets  # noqa: E402

# (filename, required) -- a turntable is a diagnostic and may legitimately be
# absent on a build that has not been reviewed from all four sides yet; the
# three presentation artefacts are not optional, because a revision archived
# without them cannot be compared against its neighbours, which is the point.
ARTEFACTS = (
    ("placement.png", True),
    ("context.png", True),
    ("loop.webp", False),
    ("turntable.png", False),
)

# A belt's presentation form is the animated mock-up and the labelled row map
# beside vanilla (`references/class-belts-structures.md § Showing the set to a human`); beauty/loop are
# building-path artefacts a belt build never regenerates, and archiving their
# stale copies once recorded an 08-04 render as revision 2.
BELT_ARTEFACTS = (
    ("layout_mockup.webp", True),
    ("vs_vanilla.png", True),
    ("layout_all.png", False),
)


def _animation(src, name):
    preferred = src / name
    candidates = [p for p in (preferred, preferred.with_suffix(".gif")) if p.is_file()]
    return max(candidates, key=lambda p: p.stat().st_mtime_ns, default=preferred).name


def _git(*args: str) -> str:
    """Best-effort git query; an archive is still worth writing without one."""
    try:
        out = subprocess.run(("git", *args), cwd=ROOT, capture_output=True,
                             text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else "(unavailable)"
    except (OSError, subprocess.SubprocessError):
        return "(unavailable)"


def revision(build: str) -> int:
    """The build's own `REVISION` datum. Deliberately not inferred from the
    design brief's headings or from a count of commits: the brief is prose and
    a commit is not a revision -- three commits landed rev. 15."""
    # A build is either a package with a `layout.py` of datums, or a single
    # module that holds its own. Both are archivable; only the package form was
    # before, which quietly made single-module builds unarchivable and so
    # unrecordable.
    found = entities.find(build)
    owner = entities.load(build)
    where = paths.display(found.path)
    if found.path.is_dir() and (found.path / "layout.py").is_file():
        owner = importlib.import_module(f"{owner.__name__}.layout")
        where += "/layout.py"
    rev = getattr(owner, "REVISION", None)
    if rev is None:
        raise SystemExit(
            f"[archive] {where} has no REVISION datum. Add one beside the other "
            f"datums and bump it whenever the geometry changes.")
    return int(rev)


def manifest(spec, build: str, rev: int) -> str:
    dirty = _git("status", "--porcelain")
    return "\n".join((
        f"entity      {spec.id}",
        f"build       {paths.display(entities.find(build).path)}",
        f"revision    {rev}",
        f"archived    {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"commit      {_git('rev-parse', 'HEAD')}",
        f"subject     {_git('log', '-1', '--format=%s')}",
        # A dirty tree means the archive does not correspond to any commit, so
        # say so in the file rather than letting a future reader assume it does.
        f"tree        {'DIRTY -- not reproducible from the commit above' if dirty else 'clean'}",
        "",
        f"tiles       {spec.tiles[0]}x{spec.tiles[1]}",
        f"height      {spec.model_height}",
        f"frames      {spec.frames}",
        f"speed       {spec.animation_speed}",
        f"margins     l={spec.margins.left} r={spec.margins.right} "
        f"t={spec.margins.top} b={spec.margins.bottom}",
        "",
    ))


def archive(build: str, out: Path, force: bool) -> int:
    mod = entities.load(build)
    spec = mod.SPEC
    receipt = require_fresh_sheets(build, spec, out)
    rev = revision(build)

    src = out / spec.id
    dest = src / "revisions" / f"rev{rev}"
    if dest.exists() and not force:
        raise SystemExit(
            f"[archive] {dest} already exists. A revision folder is written "
            f"once -- bump the build's REVISION, or pass "
            f"--force if you are genuinely replacing a bad snapshot.")

    is_belt = hasattr(mod, "BELT")
    artefacts = BELT_ARTEFACTS if is_belt else ARTEFACTS
    regen = ("scripts/belt_layout.py <b> mockup --animate and scripts/belt_vs_vanilla.py"
             if is_belt else "forge run <b> --full-review")
    # Old runs can have a GIF beside a newer WebP, or a later explicit GIF export.
    artefacts = [(_animation(src, name) if name.endswith(".webp") else name, required)
                 for name, required in artefacts]
    missing = [n for n, req in artefacts if req and not (src / n).exists()]
    if missing:
        raise SystemExit(
            f"[archive] {src} is missing {', '.join(missing)} -- run "
            f"{regen} first. An archive of a "
            f"half-rendered revision is worse than none.")

    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    if state := receipt.get("state_export"):
        for row in state["outputs"]:
            target = dest / "states" / Path(row["path"]).name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(row["path"], target)
            copied.append(f"states/{target.name}")
    for name, _ in artefacts:
        if (src / name).exists():
            shutil.copy2(src / name, dest / name)
            copied.append(name)

    # One shipped base frame at native size -- the only artefact here that is
    # the actual sprite rather than a presentation of it, so a later tone or
    # palette comparison has something honest to measure. A directional build
    # renders one folder deeper, and the frame taken is the first facing it
    # declares: north, the canonical view.
    if is_belt:
        frame = src / "belt" / "north" / "base" / "0000.png"
    elif spec.directions:
        frame = src / spec.directions[0] / "base" / "0000.png"
    else:
        frame = src / "base" / "0000.png"
    if frame.exists():
        shutil.copy2(frame, dest / "frame0000.png")
        copied.append("frame0000.png")

    (dest / "manifest.txt").write_text(manifest(spec, build, rev), encoding="utf-8")
    print(f"[archive] rev{rev} -> {dest}")
    for name in copied:
        print(f"[archive]   {name}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="archive")
    p.add_argument("build")
    p.add_argument("--out", default=str(paths.out_dir()))
    p.add_argument("--force", action="store_true",
                   help="replace an existing revision folder; see the module "
                        "docstring for why you almost certainly should not")
    a = p.parse_args()
    return archive(a.build, Path(a.out), a.force)


if __name__ == "__main__":
    raise SystemExit(main())

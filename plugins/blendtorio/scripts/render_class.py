"""What a render class is, what a build declares against it, and what it may not.

    python scripts/render_class.py list
    python scripts/render_class.py show building
    python scripts/render_class.py stages
    python scripts/render_class.py check                 # every build
    python scripts/render_class.py check my_building

`forge/render_classes.py` owns the class definitions and `forge/stages.py` owns
the stage table -- and that table is authoritative because `tests/` parses
`run.py`'s own dispatch and fails if a row disagrees, not because it is written
down.

`check` exits 1 if a build assigns something `forge-render` derives. BRIEF s1.3:
"Build modules do not invent their own camera or sheet conventions... Builds
declare intent/specification; they do not alter the rig to look better."
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import entities  # noqa: E402
from forge import render_classes as rc  # noqa: E402
from forge import stages  # noqa: E402


def _builds() -> list[str]:
    """Every build id the loader indexes: entity, content-root and calibration builds."""
    return sorted(entities.index())


def cmd_list(args: argparse.Namespace) -> int:
    for cls in rc.CLASSES:
        print(f"{cls.name:<11} {cls.module}.{cls.schema}   "
              f"datum {cls.datum}, builder {cls.builder}()")
        print(f"{'':<11} {cls.what}")
        print()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    cls = rc.BY_NAME[args.render_class]
    if args.json:
        print(json.dumps({
            "name": cls.name, "schema": cls.schema, "module": cls.module,
            "datum": cls.datum, "builder": cls.builder,
            "stages": list(cls.stages), "packer": cls.packer,
            "declares": list(rc.declares(cls)), "derived": list(rc.derived(cls)),
            "what": cls.what, "note": cls.note,
        }, indent=2))
        return 0
    print(f"{cls.name}  --  {cls.what}")
    print(f"  schema     {cls.module}.{cls.schema}")
    print(f"  the build  {cls.datum} = {cls.schema}(...)  and  def {cls.builder}(...)")
    print(f"  packer     {cls.packer}")
    # `declares` and `derived` are read from the dataclass at call time -- they
    # are functions on the module, not fields on the class. Reading them as
    # attributes crashed `show` for EVERY class, which is why the field lists
    # this command exists to print had never once been seen.
    print(f"  DECLARES   {', '.join(rc.declares(cls))}")
    print(f"  DERIVED    {', '.join(rc.derived(cls))}")
    print(f"             ^ forge-render computes these. A build that assigns "
          f"one has broken every other sprite.")
    print(f"  stages")
    for name in cls.stages:
        stage = stages.BY_NAME[name]
        marks = []
        if not stage.builds_scene:
            marks.append("does NOT build the scene")
        if stage.can_fail:
            marks.append("can fail")
        if stage.renders:
            marks.append("renders")
        print(f"    --stage {name:<20} {'; '.join(marks) or 'measures only'}")
        print(f"      {stage.what}")
        if stage.note:
            print(f"      {stage.note}")
    if cls.note:
        print(f"\n  {cls.note}")
    return 0


def cmd_stages(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps([{
            "name": s.name, "asset_class": s.asset_class,
            "builds_scene": s.builds_scene, "can_fail": s.can_fail,
            "fails_via": s.fails_via, "renders": s.renders,
            "what": s.what, "note": s.note,
        } for s in stages.STAGES], indent=2))
        return 0
    for stage in stages.STAGES:
        flags = "".join(("B" if stage.builds_scene else "-",
                         "F" if stage.can_fail else "-",
                         "R" if stage.renders else "-"))
        print(f"{stage.name:<20} {flags}  {stage.asset_class:<10} {stage.what}")
        if stage.note:
            print(f"{'':<20}      {stage.note}")
        if stage.fails_via:
            print(f"{'':<20}      fails via: {stage.fails_via}")
    print("\nB = builds the scene   F = can fail   R = renders")
    print("`--stage geometry` prints the numbers from the spec and does NOT "
          "build, so an assert inside build() is silent there. `--stage "
          "clearance` is the cheap stage that actually builds.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    builds = [args.build] if args.build else _builds()
    bad = 0
    for build in builds:
        declaration = rc.declaration_of(build)
        classes = "+".join(declaration.classes) or "(none)"
        print(f"[render-class] {build:<24} {classes}")
        for builder in declaration.missing_builders:
            print(f"               declares a class without its {builder}()")
            bad += 1
        for path, line, field in declaration.overrides:
            print(f"               OVERRIDE {path}:{line} assigns {field!r}, "
                  f"which forge-render derives")
            bad += 1
    if bad:
        print(f"\n[render-class] {bad} problem(s). A build declares what it IS; "
              f"the rig is not its to tune. `scale` and `shift` are derived in "
              f"closed form -- a sprite sitting wrong means the SPEC is wrong.")
        return 1
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("list", help="every render class there is")
    pl.set_defaults(func=cmd_list)

    ps = sub.add_parser("show", help="one class in full")
    ps.add_argument("render_class", choices=list(rc.BY_NAME))
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_show)

    pt = sub.add_parser("stages", help="the authoritative stage table")
    pt.add_argument("--json", action="store_true")
    pt.set_defaults(func=cmd_stages)

    pc = sub.add_parser("check", help="what each build declares, and overrides")
    pc.add_argument("build", nargs="?")
    pc.set_defaults(func=cmd_check)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

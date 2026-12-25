"""Run, or list, Forge's acceptance gates.

    python scripts/gate.py list
    python scripts/gate.py list --profile production --json
    python scripts/gate.py run my_building
    python scripts/gate.py run my_building --set model
    python scripts/gate.py run my_building --set render --frame out/x/base/0000.png --tiles 4
    python scripts/gate.py run my_building --profile expert --summary
    python scripts/gate.py run --profile maintainer
    python scripts/gate.py run my_building --set model --dry-run

`forge/gates.py` owns the definitions; this is the CLI over them. There is no
gate list in this file, and there should be none in any skill, reference or
build script either -- ask this command instead.

`run` runs one verification profile (BRIEF C6), production unless `--profile` says otherwise,
and `--set` narrows it to one stage. Under production and expert a missing required input fails;
a gate that does not apply to the build prints N/A with its reason. Gates marked concurrent in
`forge/gates.py` overlap, up to `--jobs` processes at once, and results print in registry order.

Exit code is 1 if any gate blocked -- a blocking gate failed, or a gate could not
run at all -- else 0. Three verdicts are not failures but are not passes either,
and the CLI prints them separately:

    MEASURED         an advisory gate ran; it has no threshold, so read the number.
    NOT-ENFORCED     a conditional gate ran and enforced nothing, such as `clearance`
                     on a build with no CLEARANCE_ALLOW list.
    ACCEPTED-EXPERT  the gate's finding is cleared by a fresh owner decision on expert
                     evidence, which its output names.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import gates  # noqa: E402


def _rows(profile: str | None, set_name: str = "all",
          build_classes=None) -> list[tuple[gates.Gate, str | None]]:
    """The gates of `profile`, or of every profile, in stage `set_name`, each with why it does
    not apply to a build of `build_classes`, or None."""
    stage = None if set_name == "all" else set_name
    if profile is not None:
        return gates.select(profile, stage, build_classes)
    return [(g, g.inapplicable(build_classes)) for g in gates.GATES
            if stage is None or stage in g.sets]


def _row(gate: gates.Gate) -> dict:
    return {
        "key": gate.key,
        "title": gate.title,
        "profile": gate.profile,
        "sets": list(gate.sets),
        "classes": list(gate.classes),
        "interpreter": gate.interpreter,
        "enforcement": gate.enforcement,
        "measures": gate.measures,
        "needs": list(gate.needs),
        "workspace_only": gate.workspace_only,
        "concurrent": gate.concurrent,
        "note": gate.note,
    }


def cmd_list(args: argparse.Namespace) -> int:
    rows = [gate for gate, _ in _rows(args.profile, args.set)]
    if args.json:
        print(json.dumps([_row(g) for g in rows], indent=2))
        return 0
    for gate in rows:
        classes = "" if set(gate.classes) == set(gates.ENTITY_CLASSES) \
            else f"  [{'/'.join(gate.classes)} only]"
        print(f"{gate.key:<17} {gate.profile:<11} {gate.enforcement:<12} {gate.interpreter:<8} "
              f"{gate.title}{classes}")
        print(f"{'':<17} {gate.measures}")
        if gate.note:
            print(f"{'':<17} NOTE: {gate.note}")
        print()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    gate = gates.BY_KEY.get(args.key)
    if gate is None:
        print(f"unknown gate: {args.key}", file=sys.stderr)
        return 2
    row = _row(gate)
    if args.json:
        print(json.dumps(row, indent=2))
    else:
        for key, value in row.items():
            print(f"{key}: {value}")
    return 0


SUMMARY_SKIPPED = "SKIPPED"
"""A gate that could not run outside a profile. `PASS` would be a lie and `FAIL` would blame the
build for a missing input, so the summary keeps the word."""


def _summary_verdict(res: gates.Result) -> str:
    """Collapse the verdicts onto the words a caller has to act on."""
    if res.blocks:
        return gates.FAIL
    if res.needs_reading:
        return "ADVISORY"
    if res.verdict in (gates.SKIPPED, gates.INAPPLICABLE, gates.ACCEPTED_EXPERT):
        return res.verdict
    return gates.PASS


def _print_summary(results: list[gates.Result]) -> None:
    """One line per gate and one total, and nothing else.

    A worker running a profile wants the verdict and where to read the output, not
    the output itself -- which is already on disk at `log_path` and is the part
    that floods a context window. An N/A line carries its reason in place of a log, and a gate
    interrupted before a verdict shows the reason after its log.
    """
    words = (gates.PASS, gates.ACCEPTED_EXPERT, gates.FAIL, "ADVISORY", SUMMARY_SKIPPED,
             gates.INAPPLICABLE)
    counts = dict.fromkeys(words, 0)
    for res in results:
        verdict = _summary_verdict(res)
        counts[verdict] += 1
        where = res.detail if verdict == gates.INAPPLICABLE else res.log_path or "-"
        reason = {"stalled": "stalled", "execution_timeout": "execution deadline",
                  "admission_timeout": "admission deadline", "admission_impossible": "insufficient capacity"}.get(res.detail)
        suffix = f" ({reason}, not judged)" if reason else ""
        print(f"{verdict} {res.gate.key} {where}{suffix}")
    print(f"TOTAL {len(results)} gate(s): {counts[gates.PASS]} pass, "
          f"{counts[gates.ACCEPTED_EXPERT]} accepted-expert, "
          f"{counts[gates.FAIL]} fail, {counts['ADVISORY']} advisory, "
          f"{counts[SUMMARY_SKIPPED]} skipped, {counts[gates.INAPPLICABLE]} n/a")


def cmd_run(args: argparse.Namespace) -> int:
    if args.build is None and args.profile != gates.MAINTAINER:
        print("gate.py run: a build is required except under --profile maintainer",
              file=sys.stderr)
        return 2
    build = args.build or ""
    build_classes = gates.classes_of(build) if build else None
    ctx = gates.Context(build=build, tiles=args.tiles, frame=args.frame, stride=args.stride)
    rows = _rows(args.profile, args.set, build_classes)
    if not args.json and not args.summary:
        print(f"[gate] {build or 'repository'} is {'+'.join(build_classes or ()) or 'any'}; "
              f"{len(rows)} gate(s) in profile {args.profile!r}, set {args.set!r}")

    if args.dry_run:
        # A gate whose command decides it does not apply (`gates.Inapplicable`) reports N/A, and
        # one whose input cannot be resolved (`gates.Unresolved`) FAIL with the reason, as
        # `run_gate` would, rather than stopping the listing.
        listed = []
        for gate, reason in rows:
            unresolved = None
            if not reason and not gate.missing(ctx):
                try:
                    gate.argv(ctx)
                except gates.Inapplicable as exc:
                    reason = str(exc)
                except gates.Unresolved as exc:
                    unresolved = str(exc)
            listed.append((gate, reason, unresolved))
        if args.json:
            print(json.dumps([{"key": g.key, "inapplicable": reason, "unresolved": unresolved,
                               "argv": (g.argv(ctx) if not reason and not unresolved
                                        and not g.missing(ctx) else []),
                               "missing": g.missing(ctx)} for g, reason, unresolved in listed]))
            return 0
        for gate, reason, unresolved in listed:
            missing = gate.missing(ctx)
            if reason:
                print(f"[gate] N/A {gate.key}: {reason}")
            elif unresolved:
                print(f"[gate] FAIL {gate.key}: {unresolved}")
            elif missing:
                print(f"[gate] MISSING {gate.key}: needs {', '.join(missing)}")
            else:
                print(f"[gate] {gate.key}: {' '.join(gate.argv(ctx))}")
        return 0

    results = gates.run_profile(args.profile, ctx,
                                set_name=None if args.set == "all" else args.set,
                                capture=args.json or not args.stream,
                                build_classes=build_classes, jobs=args.jobs)
    if args.json:
        print(json.dumps([{"key": r.gate.key, "verdict": r.verdict,
                           "enforcement": r.gate.enforcement, "returncode": r.returncode,
                           "detail": r.detail, "duration": r.duration,
                           "log_path": r.log_path, "status": r.status} for r in results]))
        return int(any(r.blocks for r in results))
    if args.summary:
        _print_summary(results)
        return int(any(r.blocks for r in results))
    print()
    blocked = []
    for res in results:
        line = f"[gate] {res.verdict:<15} {res.gate.key:<17} {res.gate.enforcement}"
        if res.detail:
            line += f"  -- {res.detail}"
        print(line)
        if res.blocks:
            blocked.append(res)
    if blocked:
        print(f"\n[gate] BLOCKED by {len(blocked)}: "
              f"{', '.join(r.gate.key for r in blocked)}")
        if not args.stream:
            for res in blocked:
                print(f"\n----- {res.gate.key} -----\n{res.stdout.strip()}")
        return 1
    advisory = [r for r in results if r.needs_reading or r.verdict == gates.ACCEPTED_EXPERT]
    if advisory:
        print(f"[gate] {len(advisory)} gate(s) passed without a verdict of their own or "
              f"through an owner decision -- read their output: "
              f"{', '.join(r.gate.key for r in advisory)}")
        if not args.stream:
            for res in advisory:
                print(f"\n----- {res.gate.key} -----\n{res.stdout.strip()}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sets = ["model", "render", "tools", "all"]

    pl = sub.add_parser("list", help="print the gate definitions")
    pl.add_argument("--profile", choices=gates.PROFILES, default=None,
                    help="only the gates this profile runs; default every gate")
    pl.add_argument("--set", default="all", choices=sets)
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_list)

    ps = sub.add_parser("show", help="print one gate definition")
    ps.add_argument("key")
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_show)

    pr = sub.add_parser("run", help="run a verification profile against a build")
    pr.add_argument("build", nargs="?")
    pr.add_argument("--profile", choices=gates.PROFILES, default=gates.PRODUCTION)
    pr.add_argument("--set", default="all", choices=sets,
                    help="only the profile's gates at this stage")
    pr.add_argument("--tiles", type=int, default=None,
                    help="footprint IN TILES, for the tone gate")
    pr.add_argument("--frame", default=None,
                    help="path to a base frame, for the tone gate")
    pr.add_argument("--stride", type=int, default=None,
                    help="clearance: sample every Nth frame of the cycle")
    pr.add_argument("--jobs", type=int, default=None,
                    help="gate processes at once; concurrent gates overlap, the rest run in "
                         "turn, and 1 runs every gate in turn. Default "
                         f"${gates.JOBS_ENV}, else a quarter of the processors, at most "
                         f"{gates.MAX_DEFAULT_JOBS}")
    pr.add_argument("--dry-run", action="store_true",
                    help="print the command each gate would run, run nothing")
    pr.add_argument("--stream", action="store_true",
                    help="let gates write straight to the terminal")
    pr.add_argument("--summary", action="store_true",
                    help="one 'VERDICT key log_path' line per gate plus a "
                         "totals line, and no gate output at all; each gate's "
                         "output is still written to its log under out/")
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(func=cmd_run)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

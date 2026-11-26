"""Which check discriminates this report, and what a FAIL would mean.

    python scripts/classify.py "the gear is invisible"
    python scripts/classify.py "the belt flows backwards" --build my_belt
    python scripts/classify.py list

BRIEF s6: "For machine-decidable questions, run the tool before reading
explanatory prose." This says which tool, and it does NOT open the prose --
`NEXT_CONTEXT` is what to read only if the check fails.

**A passing check ends the investigation.** That is the economy: a build that
passes costs the tool run and nothing else. Every entry says what a clean result
rules out, so a pass is an answer rather than an absence of one.

**Measurement before modification.** "The wheel is invisible" must not become
"make the wheel bigger". SCREEN_OCCLUSION and PHYSICAL_COLLISION look identical
in a render and need opposite fixes; on the crusher those two bounds were 0.71
tiles apart and conflating them cost a revision.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import classify as cl  # noqa: E402


def _fill(text: str, build: str | None) -> str:
    return text.replace("<build>", build) if build else text


def cmd_ask(args: argparse.Namespace) -> int:
    matches = cl.classify(args.symptom)
    if args.json:
        print(json.dumps([{
            "key": c.key, "tool": _fill(c.tool, args.build),
            "pass_means": c.pass_means, "next_context": c.next_context,
            "next_job": c.next_job, "fields": list(c.fields), "note": c.note,
        } for c in matches], indent=2))
        return 0
    if not matches:
        print(f"No check discriminates {args.symptom!r}.")
        print("That is a real answer: it means this is not machine-decidable "
              "from the symptom, and it wants a look in the GUI before a "
              "diagnosis. `python scripts/classify.py list` is the taxonomy.")
        return 0
    if len(matches) > 1:
        print(f"{len(matches)} checks would discriminate this. Run them in "
              f"order; the first FAIL is the answer.\n")
    for cls in matches:
        print(f"FAIL_CLASS if it fails:  {cls.key}")
        print(f"RUN FIRST:               {_fill(cls.tool, args.build)}")
        print(f"A PASS MEANS:            {cls.pass_means}")
        print(f"ONLY IF IT FAILS, open:  {cls.next_context}")
        print(f"THEN HAND TO:            {cls.next_job}")
        if cls.fields:
            print(f"REPORT BACK:             {', '.join(cls.fields)}")
        if cls.note:
            print(f"NOTE:                    {cls.note}")
        print()
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    for cls in cl.CLASSES:
        print(f"{cls.key:<22} {cls.next_job:<13} {cls.tool}")
    print(f"\n{len(cl.CLASSES)} classes. Each names the cheapest discriminating "
          f"check and the ONE context a failure opens -- never opened on a pass.")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    # A bare positional, not a subcommand: the argument is a sentence someone
    # actually said, and a subparser would try to read its first word as a verb.
    p.add_argument("symptom", nargs="?", help="what was reported, in their words")
    p.add_argument("--list", action="store_true", help="the whole taxonomy")
    p.add_argument("--build", default=None, help="fill <build> into the command")
    p.add_argument("--json", action="store_true")

    args = p.parse_args()
    if args.list or args.symptom == "list":
        return cmd_list(args)
    if not args.symptom:
        p.error("give a symptom, or --list")
    return cmd_ask(args)


if __name__ == "__main__":
    raise SystemExit(main())

"""Find the repo's preferred way to build something.

    python scripts/recipe.py search "masonry course"
    python scripts/recipe.py show construction/masonry-course
    python scripts/recipe.py list --kind construction
    python scripts/recipe.py check          # lint the corpus

`BRIEF.md` s2.1: the sequence is `intent -> find construction recipe -> find
reusable implementation -> use/extend it -> verify`, NOT `intent -> recall random
Blender techniques -> improvise a representation`. This command is the first
step of that; `python scripts/find_asset.py "<need>"` is the second.

**An empty result is a real answer.** It means the repo has not written down a
method for this, so freeform construction is the honest path -- not a gate
violation. The gate only binds to a `canonical` recipe, and then only until you
state why it cannot satisfy the requirement:

    RECIPE_MISMATCH stairs: canonical straight-stair recipe cannot satisfy
    spiral topology; freeform method permitted for this component.

`check` exits 1 if any recipe claims more than it has checked, so it can be
wired into a gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import paths, recipes  # noqa: E402

BADGE = {"canonical": "CANONICAL (the gate binds)",
         "candidate": "candidate (informs, never blocks)",
         "deprecated": "DEPRECATED"}


def _one_line(recipe: recipes.Recipe) -> str:
    return (f"{recipe.name:<34} {recipe.status:<11} "
            f"{'impl: ' + recipe.impl if recipe.has_implementation else 'impl: none'}")


def cmd_search(args: argparse.Namespace) -> int:
    hits = recipes.search(args.intent)
    if args.json:
        print(json.dumps([{"score": s, "name": r.name, "status": r.status,
                           "impl": r.impl, "exemplar": r.local_exemplar,
                           "summary": r.summary, "path": paths.display(r.path)}
                          for s, r in hits], indent=2))
        return 0
    if not hits:
        print(f"no recipe for {args.intent!r}.")
        print("The repo has not written down a method for this, so freeform "
              "construction is the honest path -- the improvisation gate binds "
              "only to a canonical recipe. Search for an implementation anyway:")
        print(f'    python scripts/find_asset.py "{args.intent}"')
        return 0
    for score, recipe in hits[:args.limit]:
        print(f"RECIPE:            {recipe.name}   [{BADGE[recipe.status]}]")
        if recipe.summary:
            print(f"                   {recipe.summary}")
        print(f"REUSABLE IMPL:     {recipe.impl}")
        if recipe.local_exemplar:
            print(f"LOCAL EXEMPLAR:    {recipe.local_exemplar}")
        print(f"LAST VERIFIED:     {recipe.last_verified}")
        print(f"READ:              {paths.display(recipe.path)}"
              f"    (score {score})")
        print()
    print(f'Then: python scripts/find_asset.py "{args.intent}"')
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    for recipe in recipes.load_all():
        if recipe.name == args.name or recipe.path.stem == args.name:
            print(recipe.path.read_text(encoding="utf-8"))
            if recipe.content_exemplar and not recipe.exemplar:
                print(f"LOCAL EXEMPLAR:    {recipe.content_exemplar}"
                      f"    (content root {recipes.EXEMPLAR_INDEX})")
            return 0
    print(f"no recipe named {args.name!r}. Try: python scripts/recipe.py list")
    return 1


def cmd_list(args: argparse.Namespace) -> int:
    rows = recipes.load_all()
    if args.kind:
        rows = [r for r in rows if r.kind == args.kind]
    if args.status:
        rows = [r for r in rows if r.status == args.status]
    if args.json:
        print(json.dumps([{"name": r.name, "kind": r.kind, "status": r.status,
                           "intents": list(r.intents), "impl": r.impl,
                           "exemplar": r.local_exemplar,
                           "last_verified": r.last_verified} for r in rows],
                         indent=2))
        return 0
    for kind in recipes.KINDS:
        group = [r for r in rows if r.kind == kind]
        if not group:
            continue
        print(f"{kind} recipes")
        for recipe in group:
            print(f"  {_one_line(recipe)}")
        print()
    canonical = sum(1 for r in rows if r.binds)
    print(f"{len(rows)} recipes, {canonical} canonical (the improvisation gate "
          f"binds to those only)")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    problems = recipes.lint()
    if not problems:
        rows = recipes.load_all()
        print(f"[recipe] {len(rows)} recipes, all well-formed: every one names a "
              f"status, an implementation or 'none', and a verified date")
        return 0
    for problem in problems:
        print(f"[recipe] {problem}")
    print(f"\n[recipe] {len(problems)} problem(s). Each is a way the corpus "
          f"claims more than it has checked.")
    return 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("search", help="find the recipe for an intent")
    ps.add_argument("intent")
    ps.add_argument("--limit", type=int, default=3)
    ps.add_argument("--json", action="store_true")
    ps.set_defaults(func=cmd_search)

    psh = sub.add_parser("show", help="print one recipe")
    psh.add_argument("name")
    psh.set_defaults(func=cmd_show)

    pl = sub.add_parser("list", help="list the corpus")
    pl.add_argument("--kind", choices=list(recipes.KINDS))
    pl.add_argument("--status", choices=list(recipes.STATUSES))
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_list)

    pc = sub.add_parser("check", help="lint the corpus")
    pc.set_defaults(func=cmd_check)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())

"""One lookup: how should this be built, and does it already exist?

    python scripts/find.py "straight stone stairs"
    python scripts/find.py "a hoop round a barrel" --json
    python scripts/find.py --promotion-review
    python scripts/find.py --materials
    python scripts/find.py "mud plaster wall" --project my-mod     # or --build my-build

`BRIEF.md` s2.1 asks for one intent-discovery interface rather than "searching a
recipe corpus and running asset search and reconciling them by hand". This is it.
The two halves are still available on their own -- `scripts/recipe.py search` and
`scripts/find_asset.py` -- but this is the normal route.

The answer is in the brief's own field order:

    RECIPE:            construction/stairs
    PREFERRED METHOD:  <the checked method>
    REUSABLE IMPL:     none
    LOCAL EXEMPLAR:    <the build file the recipe cites>

The `.blend` libraries come first: MODELS lists the content root's library models
(`<content>/_library/` and, with a project, `<content>/<project>/_library/`), read from each
asset's `receipt.json` (`forge.catalog.library_models`), and MATERIALS the project's material
library classes (its generated `_library/materials/receipt.json`, else `materials.classes` in
its `style.json`) ahead of the engine's materials. Then the recipe, and the other starting
points ranked by applicability (`forge.discover`): engine and content-root parts and builds.
When the query names a library material, a part the material library states only for other
materials, or a recipe whose DO NOT APPLY names that material, is listed under EXCLUDED with
the limit, not ranked. `--build` takes the project whose bundle holds that build.

`REUSABLE IMPL: none` is a real answer, not a failure. So is finding no recipe:
it means the repo has not written a method down, and freeform construction is
the honest path.

`--promotion-review` lists what has reached a genuine second use. It reports;
it never promotes. Two uses prove reuse exists, not that the right abstraction
has been found.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from forge import discover, entities, paths, recipes  # noqa: E402


def _print_answer(answer: discover.Answer, limit: int, *, details: bool = False) -> None:
    if answer.has_recipe:
        recipe = answer.recipe
        gate = ("the improvisation gate BINDS" if answer.binds
                else "candidate match; check applicability" if recipe.binds
                else "informs; never blocks an alternative")
        print(f"RECIPE:            {recipe.name}   [{recipe.status} -- {gate}]")
        print(f"APPLIES WHEN:      {answer.applies_when}")
        print(f"DO NOT APPLY:      {answer.do_not_apply}")
        print(f"PREFERRED METHOD:  {answer.preferred_method}")
        print(f"REUSABLE IMPL:     {answer.reusable_impl}")
        if answer.local_exemplar:
            print(f"LOCAL EXEMPLAR:    {answer.local_exemplar}")
        print(f"LAST VERIFIED:     {recipe.last_verified}")
        print(f"READ:              {paths.display(recipe.path)}")
        if answer.also:
            print(f"ALSO CONSIDER:     "
                  f"{', '.join(r.name for r in answer.also)}")
    else:
        print(f"RECIPE:            none for {answer.query!r}")
        print("                   The repo has not written down a method for "
              "this. Freeform construction is the honest path; the gate binds "
              "only to a canonical recipe.")

    print()
    if not answer.assets:
        print("EXISTING CODE:     nothing matched. If you build it, and a "
              "second build wants it, that is a promotion review.")
        return
    print("EXISTING CODE:")
    for score, asset in answer.assets[:limit]:
        used = ", ".join(asset.usage[:2]) or "no current consumer"
        print(f"  {score:>3}  {asset.module}.{asset.signature}")
        if details:
            contract = discover.catalog.documentation(asset).splitlines()
            print('\n'.join('       ' + line for line in contract[:30]))
            if len(contract) > 30:
                print('       [Contract continues in the indicated source range.]')
        else:
            print(f"       {asset.summary or '(no docstring)'}")
        print(f"       {asset.source}:{asset.line}-{asset.end_line or asset.line}; used: {used}")
        if asset.materials:
            print(f"       stated for: {', '.join(asset.materials)} ({', '.join(asset.forms)})")


def _print_library(answer: discover.Answer, models, limit: int) -> None:
    """The `.blend` library models, then the material classes and materials, before the rest."""
    shown = min(limit, 3)
    if models:
        print("MODELS:")
        for score, model in models[:shown]:
            print(f"  {score:>3}  {model.id}  [{model.project or '_library'}: "
                  f"{model.catalog or model.category}]")
            print(f"       {model.summary or '(no summary)'}")
            print(f"       {model.append}")
    if answer.materials or answer.project_materials:
        print("MATERIALS:")
        for score, entry, variant in answer.project_materials[:shown]:
            variants = ", ".join(f"{v} (default)" if v == entry.default else v
                                 for v, _ in entry.variants) or "none"
            print(f"  {score:>3}  {entry.name}  [{entry.project} library]  variants: {variants}")
            print(f"       {entry.call(variant) or 'no library call in the shared code'}")
        for score, material in answer.materials[:shown]:
            parts = ", ".join(material.part_refs) or "no part named"
            print(f"  {score:>3}  {material.id}  [{material.family}, {material.status}]  "
                  f"forms: {', '.join(material.forms) or 'none'}; parts: {parts}")
    if models or answer.materials or answer.project_materials:
        print()


def _print_starts(answer: discover.Answer, limit: int) -> None:
    shown = min(limit, 3)
    if answer.builds:
        print("\nBUILDS:")
        for score, build in answer.builds[:shown]:
            uses = f"; uses {', '.join(build.materials)}" if build.materials else ""
            print(f"  {score:>3}  {build.id}  {build.location}")
            print(f"       {build.summary or '(no summary)'}{uses}")
    if answer.excluded:
        print("\nEXCLUDED BY STATED LIMITS:")
        for item in answer.excluded:
            print(f"  {item.kind} {item.name}: {item.reason}")


def _print_materials(rows: list[discover.catalog.Material]) -> None:
    for material in rows:
        band = ("-".join(f"{v:g}" for v in material.tone_band) if material.tone_band
                else "no accepted swatch")
        print(f"{material.id:<18} {material.family:<8} {material.status:<9} swatch band: {band}")
        print(f"{'':<18} forms: {', '.join(material.forms) or 'none'}; parts: "
              f"{', '.join(material.part_refs) or 'none'}")


def _print_promotions(rows: list[discover.Promotion]) -> None:
    if not rows:
        print("[promotion] nothing has reached a second use yet")
        return
    for kind, heading in (
            ("duplicated-helper",
             "The same body written out twice -- the strongest signal there is"),
            ("second-implementation",
             "Two builds implemented this and neither is an API -- review "
             "whether to extract one"),
    ):
        group = [r for r in rows if r.kind == kind]
        if not group:
            continue
        print(f"\n{heading}")
        for row in group:
            print(f"  {row.name}")
            print(f"    {row.where}")
            print(f"    consumers: {', '.join(row.consumers)}")
    print(f"\n[promotion] {len(rows)} candidate(s). A second use triggers a "
          f"REVIEW, never an automatic promotion -- two uses prove reuse "
          f"exists, not that the right abstraction has been found.")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("query", nargs="?", help="plain-language intent")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--recipe", help="select an exact recipe after checking its applicability")
    p.add_argument("--json", action="store_true")
    p.add_argument("--details", action="store_true", help="show bounded helper docstrings, without implementation bodies")
    p.add_argument("--promotion-review", action="store_true",
                   help="list what has reached a genuine second use")
    p.add_argument("--materials", action="store_true",
                   help="list the material library: family, status, swatch band, forms, parts")
    known = p.add_mutually_exclusive_group()
    known.add_argument("--project", help="also list this project's .blend library models under "
                       "MODELS and its material library classes under MATERIALS, ahead of the "
                       "engine's")
    known.add_argument("--build", help="as --project, for the project whose bundle holds "
                       "this build")
    args = p.parse_args()
    project = args.project
    if args.build:
        try:
            project = entities.find(args.build).project
        except entities.UnknownBuild as exc:
            p.error(str(exc))
        # A build whose project has no style profile has no material library to list.
        project = project if project in paths.style_consumers() else None

    if args.materials:
        rows = discover.catalog.library()
        if args.json:
            print(json.dumps([row.to_dict() for row in rows], indent=2))
        else:
            _print_materials(rows)
        return 0

    if args.promotion_review:
        rows = discover.promotion_candidates()
        if args.json:
            print(json.dumps([r.__dict__ | {"consumers": list(r.consumers)}
                              for r in rows], indent=2))
        else:
            _print_promotions(rows)
        return 0

    if not args.query:
        p.error("provide an intent, or --promotion-review")

    if args.limit < 1:
        p.error("--limit must be positive")
    try:
        answer = discover.find(args.query, limit=args.limit, recipe_name=args.recipe,
                               project=project)
    except ValueError as exc:
        p.error(str(exc))
    except KeyError as exc:
        p.error(exc.args[0])
    models = discover.catalog.search_library(args.query, project=project, limit=args.limit)
    model_skill = (recipes.RECIPES.parent / "SKILL.md").relative_to(ROOT).as_posix()
    references = {"source": model_skill,
                  "reuse": model_skill,
                  "live_session": "skills/forge/references/model-mcp.md"}
    if args.json:
        print(json.dumps({
            "query": answer.query,
            "library_models": [{"score": s, **m.to_dict()} for s, m in models],
            "recipe": (None if not answer.has_recipe else {
                "name": answer.recipe.name,
                "status": answer.recipe.status,
                "binds": answer.binds,
                "canonical": answer.recipe.binds,
                "applicability_confirmed": answer.applicability_confirmed,
                "applies_when": answer.applies_when,
                "do_not_apply": answer.do_not_apply,
                "preferred_method": answer.preferred_method,
                "reusable_impl": answer.reusable_impl,
                "local_exemplar": answer.local_exemplar,
                "last_verified": answer.recipe.last_verified,
                "path": paths.display(answer.recipe.path),
            }),
            "also_consider": [r.name for r in answer.also],
            "existing_code": [{"score": s, **a.to_dict(),
                               **({'documentation': '\n'.join(discover.catalog.documentation(a).splitlines()[:30])}
                                  if args.details else {})}
                              for s, a in answer.assets[:args.limit]],
            "materials_named": list(answer.named),
            "project_materials": [{"score": s, **m.to_dict(), "call": m.call(v)}
                                  for s, m, v in answer.project_materials],
            "materials": [{"score": s, **m.to_dict()} for s, m in answer.materials],
            "builds": [{"score": s, **b.to_dict()} for s, b in answer.builds],
            "excluded": [e.__dict__ for e in answer.excluded],
            "references": references,
        }, indent=2))
        return 0

    _print_library(answer, models, args.limit)
    _print_answer(answer, args.limit, details=args.details)
    _print_starts(answer, args.limit)
    print("\nREFERENCES (read when needed):")
    for kind, path in references.items():
        print(f"  {kind}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

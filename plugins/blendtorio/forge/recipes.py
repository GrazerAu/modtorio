"""The construction-recipe corpus: parse, search, and lint it.

`BRIEF.md` § 2 makes construction guidance a primary goal, not incidental
disclosure work: *"Splitting skills alone does not stop an agent inventing 14
cubes for a staircase. Some form of `intent -> preferred construction method` is
required."* § 11 adds the constraint that matters here: *"The recipe
supporting-file set and any lookup contract must be a real route/search, not
agents grepping Markdown by luck."*

So a recipe is a Markdown file with a machine-readable header, and this module is
the route. It is deliberately not a registry, a service or a shape detector --
§ 2 rules all three out for this phase. It is a parser plus a ranked substring
search over fields the recipes themselves declare.

## What the header is for

`intents` is the search surface: the words someone would actually use for the
job ("straight stairs", "flight of steps", "hole through a wall"). A recipe that
cannot be found by the phrase a person would type is not routed, however good
its body is.

`status` is the load-bearing field. The improvisation gate binds only to
`canonical`; a `candidate` informs and never blocks. `impl` names the actual
current implementation or the literal `none`, and `last_verified` records when
someone last opened that implementation and confirmed the recipe still describes
it. A recipe whose implementation has moved on is worse than no recipe: it is a
checked-looking wrong answer.

Stdlib only, like `forge.gates` and `forge.style`.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from forge import paths, text

ROOT = Path(__file__).resolve().parents[1]
# The plugin publishes the `forge-model` skill folder as `model` (distribution.toml).
RECIPES = next((folder / "recipes" for folder in (ROOT / "skills" / "forge-model",
                                                  ROOT / "skills" / "model")
                if (folder / "recipes").is_dir()), ROOT / "skills" / "forge-model" / "recipes")

STATUSES = ("candidate", "canonical", "deprecated")
KINDS = ("technique", "construction", "finish")

REQUIRED = ("name", "kind", "status", "intents", "impl", "last_verified")

LOCAL_RECIPES = "_recipes"
"""A content root's own recipes, `<content>/_recipes/*.md`, in the same format as the engine's.
The leading underscore keeps the folder from reading as a project (`forge.paths`, and the
publish check's private names). A local recipe adds to the corpus and never replaces a shipped
one, so `check` gives a shipped recipe the same verdict in every installation."""

EXEMPLAR_INDEX = "recipe-exemplars.toml"
"""A content root's own exemplars: a TOML table at its top level, keyed by recipe name, each
value in the `exemplar` header grammar. A shipped recipe names no content of its author's, so
this is how a content root points a recipe at its own builds. It fills `Recipe.content_exemplar`
and never the header, so lint's status rules read the same in every installation."""

MISMATCH = "RECIPE_MISMATCH"
"""The improvisation gate's response when a canonical recipe cannot be used.

`BRIEF.md` § 2.4. A short machine line suffices; there is no tooling to build:

    RECIPE_MISMATCH stairs: canonical straight-stair recipe cannot satisfy
    spiral topology; freeform method permitted for this component.
"""


@dataclass(frozen=True)
class Recipe:
    name: str
    kind: str
    status: str
    intents: tuple[str, ...]
    impl: str
    last_verified: str
    path: Path
    exemplar: str = ""
    content_exemplar: str = ""
    """The configured content root's exemplar for this recipe (`EXEMPLAR_INDEX`), not shipped."""
    replaced_by: str = ""
    summary: str = ""
    body: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def binds(self) -> bool:
        """Does the improvisation gate bind to this recipe?

        Only `canonical` binds. A `candidate` recipe is what the repo currently
        believes with a checked source behind it, and an alternative needs no
        justification against one.
        """
        return self.status == "canonical"

    @property
    def has_implementation(self) -> bool:
        return self.impl != "none"

    @property
    def local_exemplar(self) -> str:
        """The exemplar to show: the recipe's own header, else the content root's index."""
        return self.exemplar or self.content_exemplar


def _split_frontmatter(text: str, path: Path) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        raise ValueError(f"{path.name}: no frontmatter")
    _, header, body = text.split("---\n", 2)
    data: dict[str, str] = {}
    key = None
    for line in header.splitlines():
        if not line.strip():
            continue
        if line.startswith((" ", "\t")) and key:
            data[key] += " " + line.strip()
            continue
        if ":" not in line:
            raise ValueError(f"{path.name}: cannot parse header line {line!r}")
        key, _, value = line.partition(":")
        key = key.strip()
        data[key] = value.strip()
    return data, body


def parse(path: Path) -> Recipe:
    data, body = _split_frontmatter(path.read_text(encoding="utf-8"), path)
    missing = [k for k in REQUIRED if k not in data]
    if missing:
        raise ValueError(f"{path.name}: header is missing {', '.join(missing)}")
    if data["status"] not in STATUSES:
        raise ValueError(f"{path.name}: status {data['status']!r} is not one of "
                         f"{STATUSES}")
    if data["kind"] not in KINDS:
        raise ValueError(f"{path.name}: kind {data['kind']!r} is not one of "
                         f"{KINDS}")
    intents = tuple(i.strip() for i in data["intents"].split(",") if i.strip())
    if not intents:
        raise ValueError(f"{path.name}: no intents, so nothing can find it")
    known = set(REQUIRED) | {"exemplar", "replaced_by", "summary"}
    return Recipe(
        name=data["name"],
        kind=data["kind"],
        status=data["status"],
        intents=intents,
        impl=data["impl"],
        last_verified=data["last_verified"],
        exemplar=data.get("exemplar", ""),
        replaced_by=data.get("replaced_by", ""),
        summary=data.get("summary", ""),
        path=path,
        body=body.strip(),
        extra={k: v for k, v in data.items() if k not in known},
    )


def content_exemplars() -> tuple[dict[str, str], list[str]]:
    """The configured content root's `EXEMPLAR_INDEX` and the problems reading it. No content
    root, or no index in it, is an empty index and no problem."""
    content = paths.content_root()
    index_path = content / EXEMPLAR_INDEX if content else None
    if index_path is None or not index_path.is_file():
        return {}, []
    where = paths.display(index_path)
    try:
        data = tomllib.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return {}, [f"{where}: not read: {exc}"]
    index: dict[str, str] = {}
    problems: list[str] = []
    for name, value in data.items():
        if isinstance(value, str) and value.strip():
            index[name] = value.strip()
        else:
            problems.append(f"{where}: {name!r} must be an exemplar path string")
    return index, problems


def _read(directory: Path, index: dict[str, str]) -> list[Recipe]:
    out = []
    for path in sorted(directory.glob("*.md")):
        if path.name.isupper() or path.name.startswith("RECIPE-"):
            continue  # RECIPE-FORMAT.md is the spec, not a recipe
        recipe = parse(path)
        if recipe.name in index:
            recipe = dataclasses.replace(recipe, content_exemplar=index[recipe.name])
        out.append(recipe)
    return out


def local_dir() -> Path | None:
    """The configured content root's `LOCAL_RECIPES` folder; None when there is none."""
    content = paths.content_root()
    folder = content / LOCAL_RECIPES if content else None
    return folder if folder is not None and folder.is_dir() else None


def load_all(directory: Path | None = None) -> list[Recipe]:
    """The recipes in `directory`; by default the engine's, then the content root's own.

    Fails on a local recipe whose name or file stem an engine recipe already has."""
    index, _ = content_exemplars()
    if directory is not None:
        return _read(directory, index)
    engine = _read(RECIPES, index)
    local = local_dir()
    if local is None:
        return engine
    names = {recipe.name: recipe for recipe in engine}
    stems = {recipe.path.stem: recipe for recipe in engine}
    added = _read(local, index)
    for recipe in added:
        shipped = names.get(recipe.name) or stems.get(recipe.path.stem)
        if shipped is not None:
            raise ValueError(f"recipe {recipe.name!r} in {paths.display(recipe.path)} collides "
                             f"with the engine's {shipped.name!r} in "
                             f"{paths.display(shipped.path)}: a local recipe needs its own "
                             f"name and file name")
    return engine + added


def _words(phrase: str) -> set[str]:
    """Delegates to `forge.text`, the repo's single tokeniser.

    This module had its own stopword list and its own singulariser. So did the
    routing hook, the asset catalogue and the failure-class matcher -- four
    lists, and the same bug class shipped in every one. One tokeniser is the
    fix that does not need repeating.
    """
    return text.words(phrase)


def _score(recipe: Recipe, query: str) -> tuple[int, int]:
    """`(declared, total)` -- how well a recipe answers this intent.

    **Whole words, never substrings.** The first version matched substrings, and
    "configure the CI pipeline" hit every recipe because "pipe" is inside
    "pipeline", while "round the edges of this block" went to the pipe recipe
    because "round" is inside its "round section" intent. A search that always
    returns something turns the improvisation gate into noise.

    `declared` counts only what the recipe *claims to answer* -- its intents,
    its name, its summary. `total` adds a weak signal from the body. They are
    returned separately because a body-only match is not an answer: every recipe
    names the neighbouring techniques it warns you off, so the stair recipe
    mentions Booleans and the bevel recipe mentions thin members.

    **A partial match counts each query word once.** Summing partial intents
    let a recipe that repeats one generic word across its intents outrank the
    one that names the job: "coating patch on a wall" went to the fired-brick
    recipe on six "... wall" intents, and "heat tint on a hot pipe" to the heat
    pipe recipe on its "heat pipe ..." family. So a word earns its strongest
    partial evidence once, and none when a whole intent in the query already
    explains it.
    """
    q = query.lower().strip()
    if not q:
        return 0, 0
    words = _words(q)
    declared = 0
    explained: set[str] = set()
    partial: dict[str, float] = {}
    for intent in recipe.intents:
        low = intent.lower()
        intent_words = _words(low)
        if q == low:
            declared += 100
            explained |= intent_words
        elif intent_words and intent_words <= words:
            # Every word of the intent is in the query: "straight stairs" for
            # "build a straight staircase" -- modulo stemming, handled below.
            declared += 40
            explained |= intent_words
        else:
            # Scaled by the FRACTION of the intent matched, not the count. One
            # generic word shared with a two-word intent ("surface" against
            # "periodic surface") is weak evidence and used to score the same
            # as a whole single-word intent.
            hit = intent_words & words
            for word in hit:
                partial[word] = max(partial.get(word, 0.0),
                                    20 * len(hit) / len(intent_words))
    declared += int(round(sum(weight for word, weight in partial.items()
                              if word not in explained)))
    declared += 8 * len(_words(recipe.name) & words)
    if recipe.summary:
        declared += 3 * len(_words(recipe.summary) & words)
    total = declared + min(6, len(_words(recipe.body) & words))
    return declared, total


def search(query: str, directory: Path | None = None) -> list[tuple[int, Recipe]]:
    """Recipes that answer this intent, best first. Empty when none does.

    An empty result is a real answer -- it means the repo has not written down a
    method for this, so freeform construction is the honest path rather than a
    gate violation. A recipe is only returned when the query hits something it
    *declares*; a mention buried in its body is not a claim to answer.
    """
    return rank(query, load_all(directory))


def rank(query: str, corpus: list[Recipe]) -> list[tuple[int, Recipe]]:
    """`search` over recipes already loaded, such as a fixture corpus."""
    out = []
    for recipe in corpus:
        declared, total = _score(recipe, query)
        if declared > 0:
            out.append((total, recipe))
    return sorted(out, key=lambda pair: (-pair[0], pair[1].name))


def resolves(reference: str) -> bool:
    """Whether a recipe's `impl` or `exemplar` (`path`, `path::name` or `path note`) names a file
    in the engine or the configured content root. An installed plugin has the author's content
    builds named as exemplars only when that content is configured."""
    return paths.find_reference(reference.split("::")[0].split(" ")[0]) is not None


def lint(directory: Path | None = None) -> list[str]:
    """Every way a recipe can be dishonest, as a list of problems.

    Not style. Each of these is a way the corpus could claim more than it has
    checked -- an implementation path that does not exist, a deprecation with no
    replacement, a `canonical` status on something with nothing behind it.
    """
    problems: list[str] = []
    recipes = load_all(directory)
    seen: dict[str, Path] = {}
    for recipe in recipes:
        where = recipe.path.name
        if recipe.name in seen:
            problems.append(f"{where}: duplicate name {recipe.name!r}, also in "
                            f"{seen[recipe.name].name}")
        seen[recipe.name] = recipe.path

        if recipe.has_implementation:
            # Engine code, or project shared code in the content root.
            if not resolves(recipe.impl):
                problems.append(f"{where}: impl {recipe.impl!r} does not exist")
        if recipe.exemplar:
            # An exemplar is a build: in the engine, or in the content root once moved there.
            if not resolves(recipe.exemplar):
                problems.append(f"{where}: exemplar {recipe.exemplar!r} "
                                f"does not exist")
        if recipe.status == "deprecated" and not recipe.replaced_by:
            problems.append(f"{where}: deprecated with no replaced_by")
        # The shipped header only: a content root's index must not change this verdict.
        if recipe.status == "canonical" and not recipe.has_implementation \
                and not recipe.exemplar:
            problems.append(
                f"{where}: canonical with impl 'none' and no exemplar -- the "
                f"improvisation gate would bind to nothing checkable")
        if not re.match(r"^\d{4}-\d{2}-\d{2}", recipe.last_verified):
            problems.append(f"{where}: last_verified {recipe.last_verified!r} "
                            f"does not start with a YYYY-MM-DD date")
        for field_name in ("APPLIES WHEN", "DO NOT APPLY", "VERIFY"):
            if field_name not in recipe.body:
                problems.append(f"{where}: body has no {field_name} section")

    index, index_problems = content_exemplars()
    problems.extend(index_problems)
    if index:
        where = paths.display(paths.content_root() / EXEMPLAR_INDEX)
        for name, value in index.items():
            if name not in seen:
                problems.append(f"{where}: {name!r} names no recipe")
            elif not resolves(value):
                problems.append(f"{where}: {name} exemplar {value!r} does not exist")
    return problems


# ------------------------------------------------------------------------------- CLI

CLI_USAGE = """Find the repo's preferred way to build something.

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

BADGE = {"canonical": "CANONICAL (the gate binds)",
         "candidate": "candidate (informs, never blocks)",
         "deprecated": "DEPRECATED"}


def _one_line(recipe: Recipe) -> str:
    return (f"{recipe.name:<34} {recipe.status:<11} "
            f"{'impl: ' + recipe.impl if recipe.has_implementation else 'impl: none'}")


def cmd_search(args: argparse.Namespace) -> int:
    hits = search(args.intent)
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
    for recipe in load_all():
        if recipe.name == args.name or recipe.path.stem == args.name:
            print(recipe.path.read_text(encoding="utf-8"))
            if recipe.content_exemplar and not recipe.exemplar:
                print(f"LOCAL EXEMPLAR:    {recipe.content_exemplar}"
                      f"    (content root {EXEMPLAR_INDEX})")
            return 0
    print(f"no recipe named {args.name!r}. Try: python scripts/recipe.py list")
    return 1


def cmd_list(args: argparse.Namespace) -> int:
    rows = load_all()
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
    for kind in KINDS:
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
    problems = lint()
    if not problems:
        rows = load_all()
        print(f"[recipe] {len(rows)} recipes, all well-formed: every one names a "
              f"status, an implementation or 'none', and a verified date")
        return 0
    for problem in problems:
        print(f"[recipe] {problem}")
    print(f"\n[recipe] {len(problems)} problem(s). Each is a way the corpus "
          f"claims more than it has checked.")
    return 1


def cli(argv: list[str] | None = None) -> int:
    """`scripts/recipe.py`: search, show, list and check the recipe corpus."""
    p = argparse.ArgumentParser(description=CLI_USAGE,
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
    pl.add_argument("--kind", choices=list(KINDS))
    pl.add_argument("--status", choices=list(STATUSES))
    pl.add_argument("--json", action="store_true")
    pl.set_defaults(func=cmd_list)

    pc = sub.add_parser("check", help="lint the corpus")
    pc.set_defaults(func=cmd_check)

    args = p.parse_args(argv)
    return args.func(args)

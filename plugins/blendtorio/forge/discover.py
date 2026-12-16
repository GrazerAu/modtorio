"""One intent lookup: how should this be built, and does it already exist?

`BRIEF.md` § 2.1 sets the target explicitly:

    "Recipes and reusable implementations are separate sources today but should
    ultimately share **one intent-discovery interface**, so the agent performs
    one lookup rather than searching a recipe corpus and running asset search
    and reconciling them by hand:

        forge find "straight stone stairs"
        RECIPE:                construction/stairs
        PREFERRED METHOD:      <the checked method>
        REUSABLE IMPL:         none
        LOCAL EXEMPLAR:        <the build file the recipe cites>"

This module is that interface. It asks `forge.recipes` what the method is and
`forge.catalog` what already exists, and reconciles them, which is the work the
brief did not want a modeller doing by hand every time.

## Why it reconciles rather than concatenating

A recipe already names its own `REUSABLE IMPL`, and that answer outranks a
search hit: the recipe was written by someone who opened the implementation,
and the catalog is a ranked guess. So when a recipe names one, that is the
answer, and asset search becomes the *supporting* result rather than a competing
one. When the recipe says `none`, the search stands on its own — and `none` is a
real answer too, which is why it is printed rather than hidden.

## Ranked by applicability

`BRIEF.md` C10: a query for a task returns the applicable part first and filters out parts whose
stated limits exclude it. The limits are the ones the corpus already states, not a second index:

* the **material library** names the parts each construction table uses (`part =` in
  `forge/materials/<id>.toml`), so a part is stated for those materials (`catalog._scope`);
* a recipe's **DO NOT APPLY** names what it is not for, and its name, intents, summary and
  APPLIES WHEN what it is.

When the query names a material, an item stated for it ranks up, and a part stated only for
other materials, or a recipe whose DO NOT APPLY names the query's material and nothing it
declares does, leaves the ranking for `Answer.excluded` with the reason. Materials compare by
the word a query uses (`iron` for `iron-pale`): a variant is not a different material. A
primitive (`forge.bl.bm`) serves any material, so the library raises it but never excludes it.
A query that names no material ranks as it did before.

## Promotion review is a lookup, not a daemon

`BRIEF.md` § 2.6 and § 3: a genuine second use is a **default trigger for
review**, not an automatic API rule — "two uses prove reuse exists, not that the
right abstraction has been found". So `promotion_candidates()` reports what has
reached a second consumer and leaves the decision to a human. Nothing here
promotes anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from forge import catalog, entities, paths, recipes, text

ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Answer:
    """What one intent lookup found, in the brief's own field order."""

    query: str
    recipe: recipes.Recipe | None = None
    preferred_method: str = ""
    reusable_impl: str = "none"
    local_exemplar: str = ""
    assets: list[tuple[int, catalog.Asset]] = field(default_factory=list)
    also: list[recipes.Recipe] = field(default_factory=list)
    applies_when: str = ""
    do_not_apply: str = ""
    applicability_confirmed: bool = False
    materials: list[tuple[int, catalog.Material]] = field(default_factory=list)
    builds: list[tuple[int, catalog.BuildEntry]] = field(default_factory=list)
    excluded: list["Exclusion"] = field(default_factory=list)
    named: tuple[str, ...] = ()
    """The library material ids the query names."""
    project_materials: list[tuple[int, catalog.ProjectMaterial, str | None]] = field(
        default_factory=list)
    """The project's material library classes the query matches, each with the variant its call
    names; listed ahead of `materials` when a project is known."""

    @property
    def has_recipe(self) -> bool:
        return self.recipe is not None

    @property
    def binds(self) -> bool:
        """Would the improvisation gate bind here?"""
        return bool(self.recipe and self.recipe.binds and self.applicability_confirmed)


def _condition(recipe: recipes.Recipe, heading: str) -> str:
    """Read the existing conditions instead of maintaining another rule index."""
    match = re.search(r"^(?:#+\s*)?" + re.escape(heading) + r"[^\n]*\n"
                      r"(.*?)(?=^(?:#+\s|[A-Z][A-Z ]{2,}\s*$)|\Z)",
                      recipe.body, re.MULTILINE | re.DOTALL)
    return " ".join(match.group(1).strip().lstrip(":").split()) if match else "not declared"


def _preferred_method(recipe: recipes.Recipe) -> str:
    """The one line under PREFERRED METHOD, or the summary if it has none.

    The body is Markdown written for a human; this pulls the first sentence of
    substance so the one-lookup answer is readable without opening the file.
    """
    match = re.search(r"^##\s*PREFERRED METHOD[^\n]*\n+(.+?)(?=\n\s*\n)",
                      recipe.body, re.MULTILINE | re.DOTALL)
    if not match:
        match = re.search(r"^PREFERRED METHOD\s*\n:?\s*(.+?)(?=\n\s*\n)",
                          recipe.body, re.MULTILINE | re.DOTALL)
    if match:
        raw = match.group(1)
        # A section that opens with a fenced block would otherwise surface its
        # language marker as the first word of the answer ("python bm.revolve").
        raw = re.sub(r"^\s*```[a-z]*\s*", "", raw)
        text = " ".join(raw.split())
        text = re.sub(r"\*\*|`", "", text).strip()
        return text[:400] or recipe.summary
    return recipe.summary


@dataclass(frozen=True)
class Exclusion:
    """An item whose stated limits exclude the query, with the limit that does."""

    kind: str            # "part" or "recipe"
    name: str
    reason: str


@dataclass
class Corpus:
    """What one lookup searches; `load()` reads the engine and the configured content root."""

    recipes: list[recipes.Recipe]
    assets: list[catalog.Asset]
    materials: list[catalog.Material]
    builds: list[catalog.BuildEntry]

    @classmethod
    def load(cls) -> "Corpus":
        materials = catalog.library()
        return cls(recipes.load_all(), catalog.assets(materials=materials), materials,
                   catalog.builds(materials))


APPLIES = 20
"""Rank added for an item stated for a material the query names exactly."""
APPLIES_KIN = 10
"""Rank added for an item stated for another variant of it (`iron-rusted` for `iron-pale`)."""


def _heads(ids) -> set[str]:
    return {material.split("-")[0] for material in ids}


def _bonus(stated, named: tuple[str, ...]) -> int:
    if set(stated) & set(named):
        return APPLIES
    return APPLIES_KIN if _heads(stated) & _heads(named) else 0


def _rank_recipes(query: str, hits, named):
    """Recipes with the library's materials applied. One whose DO NOT APPLY names the query's
    material, and nothing it declares does, is excluded; one that declares the material ranks up
    when it also answers the rest of the query, so a material alone does not pick the method."""
    heads = _heads(named)
    task = " ".join(sorted(text.words(query) - heads))
    kept, excluded = [], []
    for score, recipe in hits:
        declared = text.words(" ".join((recipe.name, *recipe.intents, recipe.summary,
                                        _condition(recipe, "APPLIES WHEN"))))
        refused = text.words(_condition(recipe, "DO NOT APPLY")) - declared
        if heads and heads <= refused:
            excluded.append((score, Exclusion(
                "recipe", recipe.name, f"its DO NOT APPLY names {', '.join(sorted(heads))}")))
            continue
        answers_task = bool(task) and recipes._score(recipe, task)[0] > 0
        kept.append((score + (APPLIES if heads & declared and answers_task else 0), recipe))
    kept.sort(key=lambda pair: (-pair[0], pair[1].name))
    return kept, excluded


def rank_recipes(query: str, corpus: list[recipes.Recipe],
                 materials: list[catalog.Material]):
    """The recipe half of `find`: `(kept, excluded)`, each a best-first list of `(score, item)`.

    The C6 recall fixture (`tests/test_find_recall.py`) holds this to the answers a modeller
    expects without loading the asset catalogue the rest of `find` ranks."""
    return _rank_recipes(query, recipes.rank(query, corpus),
                         catalog.named_materials(query, materials))


def _rank_assets(hits, named):
    """Assets with the library's materials applied: a part stated only for other materials is
    excluded; a primitive is only raised."""
    heads = _heads(named)
    kept, excluded = [], []
    for score, asset in hits:
        if heads and asset.is_part and asset.materials and not _heads(asset.materials) & heads:
            excluded.append((score, Exclusion(
                "part", f"{asset.module}.{asset.name}",
                f"the material library states it for {', '.join(asset.materials)} "
                f"({', '.join(asset.forms)}); the query names {', '.join(named)}")))
            continue
        kept.append((score + (_bonus(asset.materials, named) if heads else 0), asset))
    kept.sort(key=lambda pair: (-pair[0], pair[1].name))
    return kept, excluded


DISPLACING = 7
"""The least rank an exclusion needs to be reported: one tag word. A usage-path or docstring
word alone would have ranked nothing a reader acts on."""


def _displaced(excluded, kept, shown: int) -> list[Exclusion]:
    """The exclusions that would have ranked among the `shown` results, best first."""
    floor = max(DISPLACING, kept[shown - 1][0] if len(kept) >= shown else 0)
    return [item for score, item in sorted(excluded, key=lambda pair: -pair[0])
            if score >= floor]


def _rank_materials(query: str, materials, named):
    wanted = text.words(query)
    ranked = []
    for material in materials:
        score = 12 * len(wanted & text.words(material.id))
        score += 7 * len(wanted & text.words(" ".join((material.family, *material.forms))))
        score += 3 * len(wanted & text.words(" ".join(t for _, t in material.tables)))
        score += APPLIES if material.id in named else 0
        if score:
            ranked.append((score, material))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].id))
    return ranked


def _rank_project_materials(query: str, classes):
    """A project's library classes by the materials ranking's weights: the class name, then its
    variants and the palette colours they name, then those colours' prose. Each comes with the
    variant its call names: the one the query names most, else the class's default."""
    wanted = text.words(query)
    ranked = []
    for entry in classes:
        variants = [(len(wanted & text.words(f"{v} {p}")), v) for v, p in entry.variants]
        score = 12 * len(wanted & text.words(entry.name))
        score += 7 * len(wanted & text.words(" ".join(f"{v} {p}" for v, p in entry.variants)))
        score += 3 * len(wanted & text.words(entry.text))
        if score:
            best = max(variants, key=lambda pair: pair[0], default=(0, None))
            ranked.append((score, entry, best[1] if best[0] else entry.default))
    ranked.sort(key=lambda row: (-row[0], row[1].name))
    return ranked


def _rank_builds(query: str, entries, named):
    """Builds by id and summary; a build using a named material gains as a tag match does."""
    wanted = text.words(query)
    ranked = []
    for entry in entries:
        score = 12 * len(wanted & text.words(entry.id))
        score += 3 * len(wanted & text.words(entry.summary))
        if named:
            score += 7 if set(entry.materials) & set(named) else (
                3 if _heads(entry.materials) & _heads(named) else 0)
        if score:
            ranked.append((score, entry))
    ranked.sort(key=lambda pair: (-pair[0], pair[1].id))
    return ranked


def find(query: str, *, limit: int = 5, recipe_name: str | None = None,
         corpus: Corpus | None = None, project: str | None = None) -> Answer:
    """One lookup. Recipe first, then what already implements it, ranked by applicability. With
    a `project`, its material library's classes (`catalog.project_library`) rank as well."""
    corpus = corpus or Corpus.load()
    named = catalog.named_materials(query, corpus.materials)
    answer = Answer(query=query, named=named)
    hits, excluded = rank_recipes(query, corpus.recipes, corpus.materials)
    if recipe_name:
        selected = next((recipe for recipe in corpus.recipes if recipe.name == recipe_name), None)
        if selected is None:
            raise ValueError(f"unknown recipe: {recipe_name}")
        hits = [(0, selected), *[(score, recipe) for score, recipe in hits if recipe.name != recipe_name]]
        excluded = [(score, item) for score, item in excluded if item.name != recipe_name]
        answer.applicability_confirmed = True
    if hits:
        answer.recipe = hits[0][1]
        answer.also = [r for _, r in hits[1:3]]
        answer.preferred_method = _preferred_method(answer.recipe)
        answer.reusable_impl = answer.recipe.impl
        # The recipe's exemplar, else the content root's index entry for it; one this
        # installation lacks is not shown.
        exemplar = answer.recipe.local_exemplar
        answer.local_exemplar = exemplar if exemplar and recipes.resolves(exemplar) else ""
        answer.applies_when = _condition(answer.recipe, "APPLIES WHEN")
        answer.do_not_apply = _condition(answer.recipe, "DO NOT APPLY")
    assets, refused = _rank_assets(
        catalog.search(query, corpus.assets, limit=len(corpus.assets)), named)
    answer.assets = assets[:limit]
    answer.excluded = _displaced(excluded, hits, 3) + _displaced(refused, assets, limit)
    answer.materials = _rank_materials(query, corpus.materials, named)[:limit]
    if project:
        answer.project_materials = _rank_project_materials(
            query, catalog.project_library(project))[:limit]
    answer.builds = _rank_builds(query, corpus.builds, named)[:limit]
    return answer


def _build_of(path: str | Path) -> str | None:
    """The id of the build whose source holds `path`, by the build index.

    `path` is a file, or a usage string with a trailing `:line`, named engine-relative, as
    `<content>/...` (`paths.display`) or absolute."""
    name = re.sub(r":\d+$", "", str(path).replace("\\", "/"))
    if name.startswith("<content>/"):
        content = paths.content_root()
        if content is None:
            return None
        full = content / name[len("<content>/"):]
    else:
        full = Path(name) if Path(name).is_absolute() else paths.REPO / name
    full = full.resolve()
    for build in entities.index().values():
        source = build.path.resolve()
        if full == source or (build.path.is_dir() and full.is_relative_to(source)):
            return build.id
    return None


@dataclass
class Promotion:
    """A reusable asset, or a recipe's exemplar, that a second build now uses."""

    name: str
    kind: str            # "duplicated-helper" or "second-implementation"
    where: str
    consumers: tuple[str, ...]
    note: str = ""


def promotion_candidates(inventory=None) -> list[Promotion]:
    """What has reached a genuine second use and therefore a promotion REVIEW.

    `BRIEF.md` § 2.6: *"Second genuine use is a default trigger for review, not
    an automatic API rule: two uses prove reuse exists, not that the right
    abstraction has been found (build A and build B both needing an ugly local
    helper does not make it a public API)."*

    Two sources, and they mean different things:

    * a **duplicated build-local helper** — the same executable body in two
      builds. This is the strongest signal there is, because the second author
      wrote it out again rather than reaching for anything;
    * a **second implementation** — two builds that solved the same problem the
      same way and wrote different code, so no AST match exists. The stairs
      recipe is exactly this, and an earlier version of this function could not
      see it.

    Deliberately NOT included: something already in `forge/bl/` used by several
    builds. `bm.box` has five consumers and needs no promotion review — it is
    already public, and listing it would bury the two signals that mean
    something under a list of primitives.
    """
    out: list[Promotion] = []
    from forge.build_audit import all_build_paths, duplicate_helpers

    for finding in duplicate_helpers(all_build_paths()):
        # `duplicate_helpers` lists "<path>:<line>, ..." after this phrase; a content build's
        # path is absolute and may hold spaces, so split the list rather than match a pattern.
        listed = finding.message.partition("multiple builds: ")[2].rstrip(".")
        locations = [loc for loc in listed.split(", ") if loc]
        consumers = sorted({b for b in (_build_of(loc) for loc in locations) if b})
        out.append(Promotion(
            name=f"duplicated helper at {finding.path}:{finding.line}",
            kind="duplicated-helper",
            where=", ".join(locations) or f"{finding.path}:{finding.line}",
            consumers=tuple(consumers),
            note="the same executable body in two builds -- the second author "
                 "wrote it out again rather than reaching for anything"))

    out.extend(_second_implementations())
    return sorted(out, key=lambda p: (p.kind, p.name))


def _distinctive_words() -> dict[str, set[str]]:
    """Words from each recipe's intents that identify **only** that recipe.

    A shared word identifies nothing. The stairs recipe's intents include "ramp
    up a wall", so a naive walk matched every wall-building function in the repo
    as a second stair implementation. Dropping every word that two recipes both
    claim fixes that without a hand-maintained blocklist: if two recipes want a
    word, it cannot tell them apart, and that is exactly when it must not fire.
    """
    per: dict[str, set[str]] = {}
    seen: dict[str, int] = {}
    for recipe in recipes.load_all():
        words = {w for intent in recipe.intents
                 for w in re.split(r"\W+", intent.lower()) if len(w) > 3}
        words |= {w for w in re.split(r"\W+", recipe.name.lower()) if len(w) > 3}
        per[recipe.name] = words
        for word in words:
            seen[word] = seen.get(word, 0) + 1
    return {name: {w for w in words if seen[w] == 1}
            for name, words in per.items()}


def _method_calls(recipe: recipes.Recipe) -> set[str]:
    """The generator calls a recipe's PREFERRED METHOD section actually names.

    Read out of the recipe rather than hardcoded, so a recipe that changes its
    method changes what counts as implementing it. The stairs recipe names
    `bm.loft_rings`; a function called `_stair` that does not call it is not an
    implementation of that recipe, whatever it is named.
    """
    section = recipe.body.split("PREFERRED METHOD", 1)
    if len(section) < 2:
        return set()
    text = section[1].split("\nAVOID", 1)[0].split("\nREUSABLE", 1)[0]
    return set(re.findall(r"\bbm\.(\w+)\s*\(", text))


def _second_implementations() -> list[Promotion]:
    """Recipes with no API that **two or more builds have now implemented**.

    This is the case AST duplicate-matching cannot see: two builds that solved
    the same problem the same way and wrote different code. The stairs recipe is
    exactly it — two builds that each sweep a closed profile with `bm.loft_rings`,
    from different parameterisations, so no two function bodies match.

    An earlier version of this listed any `impl: none` recipe with an exemplar,
    which is true the day a recipe is written and has nothing to do with reuse.
    It has to count *builds*, and it does.
    """
    import ast

    from forge.build_audit import all_build_paths

    out: list[Promotion] = []
    distinctive = _distinctive_words()
    for recipe in recipes.load_all():
        words = distinctive[recipe.name]
        if recipe.has_implementation or not words:
            continue
        # The name alone is far too loose -- "ramp" found a courtyard ramp and a
        # countershaft. The function must ALSO call the method the recipe
        # prefers, which is what makes this "two builds implemented THIS recipe"
        # rather than "two builds have similarly-named functions".
        calls = _method_calls(recipe)
        if not calls:
            continue
        found: dict[str, str] = {}
        for path in all_build_paths():
            build = _build_of(paths.display(path))
            if not build or build in found:
                continue
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError:
                continue
            # The module's own stem counts as a name: a module such as
            # `stair.py` that calls its entry point `build()`: the file is what says what it
            # builds. Missing that hid the very case this exists to find.
            stem_words = set(re.split(r"[^a-z0-9]+", path.stem.lower()))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                name_words = set(re.split(r"[^a-z0-9]+", node.name.lower()))
                if not ((name_words | stem_words) & words):
                    continue
                used = {n.func.attr for n in ast.walk(node)
                        if isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute)}
                if used & calls:
                    rel = paths.display(path)
                    found[build] = f"{rel}:{node.lineno}"
                    break
        if len(found) >= 2:
            out.append(Promotion(
                name=recipe.name, kind="second-implementation",
                where="; ".join(f"{b} -> {w}" for b, w in sorted(found.items())),
                consumers=tuple(sorted(found)),
                note="two builds have implemented this and neither is a "
                     "reusable API. Read the recipe's PROMOTE section: two uses "
                     "prove reuse exists, not that the right abstraction has "
                     "been found."))
    return out

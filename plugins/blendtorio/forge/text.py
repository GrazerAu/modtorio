"""One tokeniser for every intent search in this repo.

Three separate scorers were written in this refactor — the routing hook, the
recipe search, the asset catalogue — and **all three shipped the same bug**:
matching on substrings or on raw words, so "configure the CI pipeline" hit the
pipe recipe, "an arch over a doorway" returned an iron hoop because an alias
contributed the token "a", and "round the edges of this block" scored on every
recipe containing the word "the".

Each was fixed in place, separately, with a slightly different stopword list.
Then the failure-class matcher was written and reproduced it a fourth time:
"the crusher does not loop cleanly" matched three classes because `does` and
`not` counted as signal, while "the roller pokes through the frame" missed
`PHYSICAL_COLLISION` entirely because `pokes` is not the string `poking`.

So this module exists to be the only answer to "what are the words in this
phrase". A bug fixed here is fixed everywhere, and a new search cannot
reintroduce it by having its own idea.

## What it does

* **Whole words**, never substrings.
* **Stopwords dropped** — including the three-letter ones a length cut lets
  through (`the`, `did`, `not`, `way`), which is what made the previous lists
  insufficient.
* **Crudely singularised and de-inflected** so `edges`/`edge`,
  `pokes`/`poking`, `build`/`built` and `intersects`/`intersecting` match. This
  is not a stemmer and does not try to be: it handles the endings that actually
  appeared in real failing queries and leaves the rest alone.
"""

from __future__ import annotations

import re

STOPWORDS = frozenset("""
the this that these those and but for with from into out over under about
are was were been being its it they them their there here when where which
who whom how why while then than very just also only more most some any
all each both other another such same own too can could should would will
shall may might must have has had does did done get got put set make made
use used using need needs want wants please
two three four five between not within our your her his him she
""".split())
"""Words that carry no intent.

`the` and `this` are three letters, so a bare length cut lets them through --
which is how "round the edges of this block" scored on every recipe that
happens to contain the word "the". `does`/`not` are the pair that made "does
not loop cleanly" match three unrelated failure classes.

`look` and `seem` are deliberately NOT here. They were, and it collapsed the
two-word symptom "looks wrong" to the single word "wrong" -- so a belt-flow
report ("flowing the wrong direction") matched every class that mentions
something looking wrong. A phrase has to stay a phrase to discriminate.
"""

_SPLIT = re.compile(r"[^A-Za-z0-9]+")


def _stem(word: str) -> str:
    """Crude de-inflection for the endings that actually broke a real query.

    `pokes` -> `poke` and `poking` -> `poke` so a report matches a symptom
    phrase; `built` -> `build`; `edges` -> `edge`. Deliberately small: a real
    stemmer would collapse words this repo needs kept apart (`arc`/`arch`,
    `bevel`/`bevelled` is fine but `plane`/`planing` is not).
    """
    for suffix, replacement in (("ies", "y"), ("sses", "ss"), ("ches", "ch"),
                                ("shes", "sh"), ("xes", "x")):
        if word.endswith(suffix) and len(word) > len(suffix) + 1:
            return word[: -len(suffix)] + replacement
    if word.endswith("ing") and len(word) > 5:
        base = word[:-3]
        return base + "e" if len(base) > 2 and base[-1] not in "aeiou" and \
            base[-2] in "aeiou" else base
    if word.endswith("ed") and len(word) > 4:
        base = word[:-2]
        return base + "e" if base.endswith(("at", "iz", "us", "ov")) else base
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


IRREGULAR = {
    "built": "build",
    "cut": "cut",
    "hidden": "hide",
    "broken": "break",
    "shown": "show",
    "seen": "see",
    "drawn": "draw",
    "gone": "go",
}
"""The handful of irregulars that appeared in real reports. Not a lexicon."""


def words(text: str, *, minimum: int = 3) -> set[str]:
    """The meaningful, de-inflected words of a phrase.

    `minimum` is the shortest word kept. Three by default, which keeps `cut`
    and `gap` and drops `a`/`in`/`of` -- stopwords handle the three-letter
    noise a length cut cannot.
    """
    out: set[str] = set()
    for raw in _SPLIT.split(text.lower()):
        if not raw or raw in STOPWORDS:
            continue
        stem = IRREGULAR.get(raw) or _stem(raw)
        if len(stem) >= minimum and stem not in STOPWORDS:
            out.add(stem)
    return out


def overlap(query: str, phrase: str) -> float:
    """How much of `phrase` the query covers, 0.0 to 1.0.

    Fraction of the PHRASE matched, not the count -- one generic word shared
    with a two-word phrase is weak evidence and must not score like a whole
    single-word match.
    """
    target = words(phrase)
    if not target:
        return 0.0
    return len(target & words(query)) / len(target)

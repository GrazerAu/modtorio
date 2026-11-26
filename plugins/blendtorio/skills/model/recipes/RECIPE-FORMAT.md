# What a recipe is, and what its fields promise

A recipe answers **the repo's preferred way to build a class of thing**, or
**how to perform one operation correctly**. It is a supporting file: it loads
when a task needs it and never otherwise. `model/SKILL.md` carries no
recipe content, only the instruction to look here.

The recipes themselves arrive in Phase 3 of the Forge workflow plan. This file
is the format they must honour, defined first so none of them invents its own.

## Three kinds

**Technique recipes** — one operation, done right: boolean-cut, bevel, array or
instancing, mirror, solidify, curve-deform, geometry-nodes, subdivision,
normals, mesh-repair, procedural damage.

**Construction recipes** — a class of thing: stairs, wall-opening, masonry wall
or course, arch, roof, wooden-wheel, gear, bearing, hopper, chimney, grate,
pipe, flange, spring. They may use technique recipes internally, but each
carries enough of the normal path that the agent need not load every dependency
to follow it.

**Finish recipes** — one wear effect on a library material: edge wear,
tarnish, grime and dust, rust, water, verdigris, soot, heat tint. Each names
the cause that places it, the material keys and source empties that control
it, and the mask that proves it landed. `finish/library-material` holds the
setup they share.

## A recipe is findable, or it is not a recipe

`BRIEF.md` § 11: *"The recipe supporting-file set and any lookup contract must be
a real route/search, not agents grepping Markdown by luck."* So every recipe
carries a machine-readable header that `forge/recipes.py` parses and
`forge find --recipes search` searches:

```yaml
---
name: construction/stairs
kind: construction            # or: technique, finish
status: candidate             # candidate | canonical | deprecated
intents: straight stairs, flight of steps, stone stair, staircase, ramp up a wall
impl: none                    # a real path, or the literal word: none
exemplar: my-project/_shared/temple.py
last_verified: 2026-11-08 (against the cited exemplar)
summary: One lofted swept prism from a closed (y,z) profile, not a stack of treads.
---
```

`intents` is the search surface, and it is the field that decides whether the
recipe is ever read: put in the words someone would actually type, not the
taxonomy. A recipe nobody can find by the phrase they would use is not routed,
however good its body is.

`replaced_by:` is required when `status: deprecated`.

A shipped recipe's `exemplar:` names only files that ship with the engine. A content root names
its own exemplars in `recipe-exemplars.toml` at its top level, one `"<recipe name>" = "<value>"`
line per recipe in the `exemplar:` grammar (`path`, `path::name` or `path note`). `forge find`
shows the recipe's own `exemplar:`, else that entry, and only when the file exists. The entry does
not satisfy the `canonical` rule below, so `check` reaches the same verdict in every installation.
`check` flags an entry whose file does not exist or whose key names no recipe.

A content root keeps its own recipes in `_recipes/` at its top level, one `<kind>-<name>.md` per
recipe in this format. `forge find` and `check` read them after the engine's and show each as
`<content>/_recipes/<file>`. Their `impl:` and `exemplar:` may name content files, and `check`
applies every rule here to them. A local recipe adds to the corpus and never replaces a shipped
one: a local recipe whose name or file name an engine recipe already has stops every recipe
command with an error, so a shipped recipe gets the same verdict in every installation.

## The body fields

```text
APPLIES WHEN      the situation this is the right answer to
DO NOT APPLY      the situations it is the wrong answer to
WHAT              one sentence
PREFERRED METHOD  the checked construction, or "not yet canonised"
REUSABLE IMPL     forge/bl/parts/<path> - or the literal word: none
LOCAL EXEMPLAR    <project>/<bundle>/<file>.py, relative to the content root - and
                  say whether it is a reusable API or only prior art
AVOID BY DEFAULT  the representations this recipe exists to displace
EXCEPTIONS        where an alternative is legitimate rather than a shortcut
VERIFY            what to measure once it is built
PROMOTE           what triggers a promotion review
```

`forge find --recipes check` lints all of it, and every problem it reports is
a way the corpus would be claiming more than it has checked: an `impl` path that
does not exist, a `deprecated` with no replacement, a `canonical` with nothing
checkable behind it, a missing `APPLIES WHEN` / `DO NOT APPLY` / `VERIFY`.

`AVOID BY DEFAULT` and `EXCEPTIONS` are separate on purpose: the first is a
default, the second says the default has known legitimate exits. A recipe with
no `EXCEPTIONS` line is claiming there are none, which is usually false.

## STATUS is the load-bearing field

- **`canonical`** — the improvisation gate binds. Use this recipe's
  implementation or state why it cannot satisfy the requirement:

  ```text
  RECIPE_MISMATCH stairs: canonical straight-stair recipe cannot satisfy spiral
  topology; freeform method permitted for this component.
  ```

- **`candidate`** — informs, never blocks. It is what the repo currently
  believes with a checked source behind it, and an alternative needs no
  justification.
- **`deprecated`** — must name its replacement, in the recipe, on the
  `PREFERRED METHOD` line.

A recipe with no `STATUS` is not a recipe. Default new recipes to `candidate`;
promoting one to `canonical` is a deliberate decision with the user's
agreement, not a side effect of writing it down.

## Do not overstate what an exemplar proves

**A build-local example is not automatically proof of the canonical recipe.**
Before a recipe declares a preferred method, open the cited implementation and
establish what it *actually does*, whether the construction is good, and whether
it demonstrates the method or is merely prior art. Do not assert a method the
source has not been checked to use.

Worked example of the distinction, and the reason this paragraph exists:
a project's shared temple module (`stair`) builds its flight as one lofted swept prism
from a closed `(y,z)` profile (`stair_profile`) via `bm.loft_rings`. It is also
coupled to the temple's `Plan`, not a general stair. So the stairs recipe
ships `STATUS: candidate` with `REUSABLE IMPL: none` — the gate does not bind,
and the exemplar is labelled prior art.

## `LAST VERIFIED` means what it says

It records the date or commit at which someone opened the cited implementation
and confirmed the recipe still describes it. A recipe whose implementation has
moved on is worse than no recipe: it is a checked-looking wrong answer. When a
`PREFERRED METHOD` and its source disagree, mark the conflict — do not silently
pick one.

## One home for each kind of knowledge

```text
source/docstring : the API contract - what the function does
recipe           : the construction decision - when and why to use a method
evidence         : the historical justification - why we came to believe it
```

A construction decision lives in exactly one of those. Do not let the same
"Array is right/wrong when…" paragraph survive simultaneously in the asset
library, the stair recipe, the masonry recipe and the modelling core — that
duplication is how the contradictions this refactor is unwinding began.

## Ask, do not grep by luck

A recipe corpus that is only findable by guessing filenames is not a route. The
target is one intent lookup that answers recipe, reusable implementation and
local exemplar together:

```text
RECIPE:            construction/stairs
PREFERRED METHOD:  <the checked method>
REUSABLE IMPL:     none
LOCAL EXEMPLAR:    my-project/_shared/temple.py
```

Until that exists, `forge find --assets "<need>"` answers the
implementation half and this directory answers the method half.

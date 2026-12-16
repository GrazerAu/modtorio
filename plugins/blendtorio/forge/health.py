"""Doc-health checks: the invariants six phases of refactor established.

`IMPLEMENTATION_PLAN.md` Phase 7 asks for checks on: *"broken routes; routes
force-loading unrelated siblings; normal routes loading evidence; duplicate
policy ownership; superseded-as-active; style values outside the data owner;
oversized bootstrap/job cores."*

Each is an invariant something earlier in this refactor created, and each is a
way the architecture rots quietly rather than loudly. A route that points at a
moved file still *reads* as checked. A number copied out of the style owner
still *renders*. A superseded entry presented as current is worse than no entry.

## Severity

`ERROR` is something simply wrong: a route to a file that is not there, an anchor naming no
heading, a skill file over the size lock. `WARN` is reserved for a reference restating what an
owner holds (gate lists, the style band in prose). `scripts/health.py` exits non-zero on ERROR
only, and `scripts/publish_plugin.py` refuses on any ERROR.

## Growth controls (forge-guidance-architecture § 6)

C1 (`size_lock`) refuses any skill file over `SIZE_LOCK` characters. C3 (`one_hop`) refuses a
reference that links another reference, or that neither a job core links nor engine code names.
Neither grandfathers anything: the 50 -> 15 reference consolidation cleared every recorded
violation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from forge import paths

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
CORPUS = SKILLS / "forge"
JOBS = ("forge-model", "forge-render", "forge-verify")

ERROR = "ERROR"
WARN = "WARN"


@dataclass(frozen=True)
class Finding:
    severity: str
    check: str
    where: str
    message: str


CONTENT = paths.CONTENT_PREFIX
"""A route into the configured content root, such as a project's `STYLE.md`."""

_LINK = re.compile(r"`((?:<content>/|\.\./|references/|recipes/|learnings/|docs/history/|forge/|"
                   r"scripts/|builds/|designs/|tests/)[\w./-]+\.(?:md|py|ps1|json))(?:::[\w\[\]-]+)?`")
"""A backticked route. A `path::test_name` citation routes to its path; `test_citations` checks
the name."""

_TEST_CITATION = re.compile(r"(?<![\w/])((?:tests/)?test_\w+\.py)(?:::(\w+))?")
"""A test file cited by path, optionally with `::test_name`, with or without the `tests/` prefix."""


def _content_root() -> Path | None:
    try:
        return paths.content_root()
    except paths.ContentRootError:
        return None


def _unchecked(raw: str) -> bool:
    """A content-root route with no content root configured: nothing to check it against."""
    return raw.startswith(CONTENT) and _content_root() is None


def _markdown_files() -> list[Path]:
    return sorted(list(SKILLS.rglob("*.md")))


def _resolve(path: Path, raw: str) -> Path | None:
    """Where a link in `path` actually points.

    A route is written relative to whatever the author had in their head, and in
    this corpus that is three different things: `../forge/references/x.md` from a
    job skill, `references/x.md` from `CORPUS.md` (relative to the corpus root),
    and the same string from a sibling reference (relative to its *parent*). A
    resolver that only tried repo-root reported 60-odd routes broken that were
    all fine, which would have buried the handful that are not. A `<content>/` route
    resolves in the configured content root only.
    """
    if raw.startswith(CONTENT):
        root = _content_root()
        candidate = root / raw[len(CONTENT):] if root is not None else None
        return candidate if candidate is not None and candidate.exists() else None
    for candidate in (path.parent / raw, path.parent.parent / raw,
                      CORPUS / raw, ROOT / raw):
        if candidate.exists():
            return candidate
    return None


NEGATIONS = ("there is no", "does not exist", "no such", "not exist",
             "no forge/bl/parts", "removed in")
"""A sentence that says a file is ABSENT makes no route promise.

The stairs recipe's whole point is `there is no forge/bl/parts/stair.py`, and
flagging that as a broken route would be the checker misreading a correct
statement -- the same class of error as every scorer bug in this refactor.
"""

FOREIGN_SCRIPTS = {"render-output.md"}
"""Files that name ANOTHER repository's scripts.

`render-output.md` documents the consumer mod's own tooling. Those paths are real
where they live, and resolving them here would require this repo to contain the
consumer, which the workspace boundary forbids.

**Only the script paths are exempt, not the file.** Skipping the whole file
would hide a genuinely broken `references/*.md` route inside it -- an exemption
that swallows the check it is meant to narrow.
"""

def broken_routes() -> list[Finding]:
    """A link to a file that is not there. It still reads as checked."""
    out = []
    for path in _markdown_files():
        lines = path.read_text(encoding="utf-8").splitlines()
        seen: set[str] = set()
        for line in lines:
            for raw in _LINK.findall(line):
                if raw in seen or _unchecked(raw):
                    continue
                seen.add(raw)
                if _resolve(path, raw) is not None:
                    continue
                if any(word in line.lower() for word in NEGATIONS):
                    continue
                if (path.name in FOREIGN_SCRIPTS
                        and raw.startswith("scripts/")
                        and not raw.endswith(".md")):
                    continue
                out.append(Finding(ERROR, "broken-route",
                                   f"{path.relative_to(ROOT).as_posix()}",
                                   f"routes to {raw}, which does not exist"))
    return out


def _code_files() -> list[Path]:
    """Engine Python that can cite a test in a docstring or comment."""
    out = [ROOT / "run.py"] if (ROOT / "run.py").exists() else []
    for folder in ("forge", "scripts", "library"):
        out += [p for p in (ROOT / folder).rglob("*.py") if "__pycache__" not in p.parts]
    return sorted(out)


def test_citations() -> list[Finding]:
    """A cited test file or test function that is not there.

    The admission audit found ten such lines: two module docstrings named `tests/test_stages.py`
    and `tests/test_walls.py` as the reason their tables were authoritative, and skill pages named
    crusher and kettle train tests, by `path::name`, that an earlier cull had removed. Neither kind
    was checked: the route pattern stopped at a backtick right after `.py`, and docstrings were
    never read. A missing `tests/` file in a skill page is `broken_routes`'s finding; this check
    owns the rest -- a missing test function, an unprefixed citation and every citation in code.
    """
    tests = ROOT / "tests"
    out = []
    for path in _markdown_files() + _code_files():
        markdown = path.suffix == ".md"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(word in line.lower() for word in NEGATIONS):
                continue
            for raw, name in _TEST_CITATION.findall(line):
                target = tests / Path(raw).name
                where = f"{path.relative_to(ROOT).as_posix()}:{number}"
                if not target.is_file():
                    if markdown and raw.startswith("tests/") and f"`{raw}" in line:
                        continue  # broken_routes reports it
                    out.append(Finding(ERROR, "dangling-test-citation", where,
                                       f"cites {raw}, which does not exist"))
                elif name and not re.search(rf"^\s*def {re.escape(name)}\(",
                                            target.read_text(encoding="utf-8"), re.M):
                    out.append(Finding(ERROR, "dangling-test-citation", where,
                                       f"cites {raw}::{name}, which {raw} does not define"))
    return out


def dangling_anchors() -> list[Finding]:
    """A `§ Section` that names no heading in the file it points at.

    The route resolves, so nothing else catches it, and a reader lands in a
    20k file with no way to find the part they were sent for.
    """
    out = []
    pattern = re.compile(r"`((?:<content>/)?[\w./-]+\.md)\s*§\s*([^`]+)`", re.DOTALL)
    for path in _markdown_files():
        text = path.read_text(encoding="utf-8")
        for target, anchor in pattern.findall(text):
            resolved = None if _unchecked(target) else _resolve(path, target)
            if resolved is None:
                continue  # broken_routes owns that
            headings = [ln.lstrip("# ").strip()
                        for ln in resolved.read_text(encoding="utf-8").splitlines()
                        if ln.startswith("#")]
            # Collapse the wrap: an anchor split over two lines is one
            # anchor, and comparing it raw invented four dangling routes.
            anchor = " ".join(anchor.split()).rstrip(".")
            if not any(h.startswith(anchor) or anchor in h for h in headings):
                out.append(Finding(
                    ERROR, "dangling-anchor",
                    f"{path.relative_to(ROOT).as_posix()}",
                    f"{target} has no heading matching '{anchor}'"))
    return out


HISTORY = ("docs/history/", "learnings/")
"""Archived incident evidence, and the corpus folder it left in forge-product 3.3."""


def normal_routes_loading_evidence() -> list[Finding]:
    """A job core routing straight into the history archive.

    `BRIEF.md` § 5.5: evidence is search-only historical material, never read on
    a normal task. A core that links an archive file has made it a normal route.
    """
    out = []
    for name in JOBS:
        path = SKILLS / name / "SKILL.md"
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for raw in sorted(set(_LINK.findall(text))):
            if any(part in raw for part in HISTORY):
                out.append(Finding(ERROR, "evidence-on-a-normal-route", name,
                                   f"routes directly to {raw}; history is "
                                   f"grep-only, never a normal route"))
    return out


def _closed(row) -> bool:
    """A band row with both ends measured; an open end (a ceiling) has no range to restate."""
    return isinstance(row, (list, tuple)) and len(row) == 2 and None not in row


def duplicated_style_numbers() -> list[Finding]:
    """A style value living somewhere other than its owner.

    `tone.py` carried its own copy of the band and `STYLE.md` carried the prose
    copy, and the two had already disagreed. Any tool holding the band's
    four-number signature again is the same bug returning.
    """
    from forge import style

    # Every consumer's every band: each is owned by its profile, and a tool restating any of
    # them is the same duplication.
    bands = [band for profile in style.consumers().values()
             for band in profile.get("bands", {}).values()
             if isinstance(band, dict) and _closed(band.get("p95")) and _closed(band.get("saturation"))]

    def number(value: float) -> str:
        """A trailing `.0` or trailing zeros are the same number.

        Requiring the exact Python repr let the band written the way anyone
        would write it in prose -- integers, no trailing zeros -- through
        untouched. This docstring deliberately does not spell the numbers out;
        doing so made this very file trip the check it implements.
        """
        text = f"{value:g}"
        tail = r"0*" if "." in text else r"(?:\.0+)?"
        return r"(?<![\d.])" + re.escape(text) + tail + r"(?![\d.])"

    def bounds(band: dict, key: str) -> re.Pattern:
        """A band restated is a range, `lo-hi` or `[lo, hi]`; the bare numbers
        are too common to mean anything on their own."""
        lo, hi = band[key]
        return re.compile(number(lo) + r"\s*(?:\.\.|-|–|—|,|to)\s*" + number(hi))

    signatures = [[bounds(band, "p95"), bounds(band, "saturation")] for band in bands]

    out = []
    # Markdown too. `references/model-materials.md` restates the band in prose, and a
    # .py-only scan could not see the one real duplication in the corpus.
    candidates = (list((ROOT / "scripts").glob("*.py"))
                  + list((ROOT / "forge").rglob("*.py"))
                  + list(SKILLS.rglob("*.md")))
    for path in sorted(set(candidates)):
        if path.name in ("style.py", "health.py"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(all(pattern.search(text) for pattern in groups) for groups in signatures):
            severity = ERROR if path.suffix == ".py" else WARN
            out.append(Finding(severity, "style-number-outside-its-owner",
                               path.relative_to(ROOT).as_posix(),
                               "carries the full tonal-band signature; "
                               "the consumer's <content>/<project>/style.json owns it"))
    return out


def _owned_build() -> str:
    """The first registered build a consumer profile claims, or an unclaimed name when the
    content root claims none."""
    from forge import entities, style

    for build in sorted(entities.index().values(), key=lambda b: b.id):
        try:
            style.consumer_of_build(build.id)
        except KeyError:  # NotAnAsset is one
            continue
        return build.id
    return "unclaimed"


def _gate_commands() -> tuple[str, ...]:
    """The script names the gate owner actually invokes, read from the registry.

    A hardcoded list missed some of them, including `pytest`, `recipe.py`,
    `style.py` and `render_class.py`, so a core naming those commands restated a
    gate list and scored zero findings. Deriving it means a gate added later is
    covered without anyone remembering to widen a tuple.
    """
    from forge import gates

    # Gates whose command is ALSO the route to an owner. A core is supposed to
    # name `scripts/recipe.py` and `scripts/style.py` -- that is the routing
    # this refactor built. Counting them made forge-model look like it was
    # restating a battery when it was doing exactly the right thing.
    owner_routes = {"recipe-lint", "style-packet", "render-class", "doc-health", "layout"}
    # Command enumeration includes consumer-aware gates; use an existing build
    # with a declared consumer rather than an unowned placeholder.
    ctx = gates.Context(build=_owned_build())
    out = set()
    for gate in gates.GATES:
        if gate.key in owner_routes:
            continue
        try:
            argv = gate.argv(ctx)
        except (gates.Inapplicable, gates.Unresolved):
            continue  # no content root claims a build, so a consumer-aware gate has no command
        for token in argv:
            name = Path(token).name
            if name.endswith(".py") and name not in ("run.py", "gate.py"):
                out.add(name)
    # A bare `--stage` would match every workflow mention of `--stage
    # clearance`, which is a step, not a battery. Only the named ones count.
    out.update({"--stage efficiency", "--stage occlusion", "pytest tests"})
    return tuple(sorted(out))


def _named(commands, text: str) -> list[str]:
    """The gate commands `text` names. A command counts only where no word character precedes it,
    so `tests/test_loop_seam.py` does not name `loop_seam.py`."""
    return [c for c in commands if re.search(r"(?<!\w)" + re.escape(c), text)]


def gate_lists_in_prose() -> list[Finding]:
    """A skill restating what `forge/gates.py` owns.

    `BRIEF.md` § 1.4: "Gate lists are never restated in skill prose, so
    forge-model and forge-verify cannot drift on what 'verified' means."
    """
    commands = _gate_commands()
    out = []
    for name in JOBS:
        path = SKILLS / name / "SKILL.md"
        if not path.exists():
            continue
        named = _named(commands, path.read_text(encoding="utf-8"))
        if len(named) > 2:
            out.append(Finding(ERROR, "gate-list-in-prose", name,
                               f"names {named} -- ask `scripts/gate.py list`"))

    # References are skill prose too. A reference that restates the gate table
    # duplicates what `forge/gates.py` owns -- WARN rather than ERROR, because a
    # reference migration in progress should not fail every run.
    for path in sorted((CORPUS / "references").glob("*.md")):
        named = _named(commands, path.read_text(encoding="utf-8"))
        if len(named) > 2:
            out.append(Finding(
                WARN, "gate-list-in-a-reference",
                path.relative_to(ROOT).as_posix(),
                f"names {len(named)} gate commands ({', '.join(named[:4])}...); "
                f"forge/gates.py owns the list"))
    return out


SIZE_LOCK = 12_000
"""Characters. A skill file over this is refused (C1); a job core or reference is paid for the
rest of the session once it loads."""


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def size_lock() -> list[Finding]:
    """C1. A skill file over `SIZE_LOCK` characters is an error. Split it or cut it."""
    out = []
    for path in _markdown_files():
        size = len(path.read_text(encoding="utf-8"))
        if size > SIZE_LOCK:
            out.append(Finding(ERROR, "size-lock", _rel(path),
                               f"{size:,} chars against the {SIZE_LOCK:,} lock; split it or "
                               f"move {size - SIZE_LOCK:,} chars out"))
    return out


_MD_LINK = re.compile(r"\]\(([^)\s#]+\.md)(?:#[^)]*)?\)")
"""A Markdown link to a page, anchor dropped."""


def _job_cores() -> list[Path]:
    return sorted(SKILLS.glob("forge-*/SKILL.md"))


def _references() -> list[Path]:
    return sorted((CORPUS / "references").glob("*.md"))


def _links(path: Path) -> set[Path]:
    """The existing skill pages `path` links, by Markdown link or backticked route."""
    text = path.read_text(encoding="utf-8")
    out = set()
    for raw in _MD_LINK.findall(text) + _LINK.findall(text):
        if raw.startswith(CONTENT):
            continue
        target = path.parent / raw
        target = target if target.is_file() else _resolve(path, raw)
        if target is not None and target.is_file() and target.suffix == ".md":
            out.add(target.resolve())
    return out


def reference_links() -> list[str]:
    """Each `a.md -> b.md` link from one reference to another."""
    refs = {p.resolve(): p.name for p in _references()}
    return sorted(f"{p.name} -> {refs[t]}" for p in _references()
                  for t in _links(p) if t in refs and t != p.resolve())


def unlinked_references() -> list[str]:
    """References no job core links and no engine code names (`references/<name>`)."""
    linked = set().union(*(_links(core) for core in _job_cores()))
    code = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in _code_files())
    return [p.name for p in _references()
            if p.resolve() not in linked and f"references/{p.name}" not in code]


def one_hop() -> list[Finding]:
    """C3. A reference is one hop from a job core or a check message, and links no reference."""
    return ([Finding(ERROR, "reference-link", entry,
                     "a reference may not link another reference; link both from the job "
                     "core's table") for entry in reference_links()]
            + [Finding(ERROR, "unlinked-reference", entry,
                       "no job core links it and no check message names it")
               for entry in unlinked_references()])


CHECKS = (
    ("broken routes", broken_routes),
    ("dangling anchors", dangling_anchors),
    ("test citations", test_citations),
    ("evidence on a normal route", normal_routes_loading_evidence),
    ("gate lists in prose", gate_lists_in_prose),
    ("style numbers outside their owner", duplicated_style_numbers),
    ("size lock (C1)", size_lock),
    ("one hop (C3)", one_hop),
)


def run() -> list[Finding]:
    out: list[Finding] = []
    for _label, check in CHECKS:
        out.extend(check())
    return out


def errors(findings: list[Finding] | None = None) -> list[Finding]:
    return [f for f in (findings if findings is not None else run())
            if f.severity == ERROR]

"""Check Forge skill docs for broken links, stale citations, and ownership rules.

Run via `python scripts/health.py`. Exits non-zero on ERROR findings.
`scripts/publish_plugin.py` blocks publishing on ERROR findings and ignores WARN.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from forge import paths

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
CORPUS = SKILLS / "forge"

ERROR = "ERROR"
WARN = "WARN"


@dataclass(frozen=True)
class Finding:
    severity: str
    check: str
    where: str
    message: str


CONTENT = paths.CONTENT_PREFIX
SIZE_LOCK = 12_000

_LINK = re.compile(
    r"`((?:<content>/|\.\./|references/|recipes/|learnings/|docs/history/|forge/|"
    r"scripts/|builds/|designs/|tests/)[\w./-]+\.(?:md|py|ps1|json))(?:::[\w\[\]-]+)?`"
)
_MD_LINK_FULL = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s#]*)(?:#([^)\s]+))?\)")
_MD_LINK = re.compile(r"\]\(([^)\s#]+\.md)(?:#[^)]*)?\)")
_TEST_CITATION = re.compile(r"(?<![\w/])((?:tests/)?test_\w+\.py)(?:::(\w+))?")
_SECTION_ANCHOR = re.compile(r"`((?:<content>/)?[\w./-]+\.md)\s*§\s*([^`]+)`", re.DOTALL)

NEGATIONS = ("there is no", "does not exist", "no such", "not exist",
             "no forge/bl/parts", "removed in")
FOREIGN_SCRIPTS = {"render-output.md"}
HISTORY = ("docs/history/", "learnings/")


def _content_root() -> Path | None:
    try:
        return paths.content_root()
    except paths.ContentRootError:
        return None


def _unchecked(raw: str) -> bool:
    return raw.startswith(CONTENT) and _content_root() is None


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _markdown_files() -> list[Path]:
    return sorted(SKILLS.rglob("*.md"))


def _job_cores() -> list[Path]:
    return sorted(SKILLS.glob("forge-*/SKILL.md"))


def _references() -> list[Path]:
    return sorted((CORPUS / "references").glob("*.md"))


def _code_files() -> list[Path]:
    out = [ROOT / "run.py"] if (ROOT / "run.py").exists() else []
    for folder in ("forge", "scripts", "library"):
        out += [p for p in (ROOT / folder).rglob("*.py") if "__pycache__" not in p.parts]
    return sorted(out)


def _resolve(path: Path, raw: str) -> Path | None:
    """Resolve a backticked route from the file's folder, corpus root, or repo root."""
    if raw.startswith(CONTENT):
        root = _content_root()
        candidate = root / raw[len(CONTENT):] if root is not None else None
        return candidate if candidate is not None and candidate.exists() else None
    for candidate in (path.parent / raw, path.parent.parent / raw,
                      CORPUS / raw, ROOT / raw):
        if candidate.exists():
            return candidate
    return None


def _resolve_markdown(path: Path, raw: str) -> Path | None:
    """Resolve a local Markdown link strictly from the linking file's folder."""
    if raw.startswith(CONTENT):
        root = _content_root()
        candidate = root / raw[len(CONTENT):] if root is not None else None
        return candidate if candidate is not None and candidate.exists() else None
    candidate = path.parent / raw
    return candidate if candidate.exists() else None


def _slugify(heading: str) -> str:
    """Turn a Markdown heading into its GitHub-style `#anchor` slug."""
    text = heading.strip().lower().replace("`", "")
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s", "-", text)


def _heading_slugs(path: Path) -> set[str]:
    slugs: set[str] = set()
    counts: dict[str, int] = {}
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence or not line.startswith("#"):
            continue
        base = _slugify(line.lstrip("# ").strip())
        seen = counts.get(base, 0)
        counts[base] = seen + 1
        slugs.add(base if seen == 0 else f"{base}-{seen}")
    return slugs


def _is_external(raw: str) -> bool:
    return "://" in raw or raw.startswith("mailto:")


def broken_routes() -> list[Finding]:
    """Check backticked routes and local Markdown links for missing targets."""
    out = []
    for path in _markdown_files():
        lines = path.read_text(encoding="utf-8").splitlines()
        seen_routes: set[str] = set()
        seen_md: set[str] = set()
        for line in lines:
            lower = line.lower()
            negated = any(word in lower for word in NEGATIONS)
            for raw in _LINK.findall(line):
                if negated or _unchecked(raw) or raw in seen_routes:
                    continue
                if _resolve(path, raw) is not None:
                    seen_routes.add(raw)
                    continue
                if (path.name in FOREIGN_SCRIPTS
                        and raw.startswith("scripts/")
                        and not raw.endswith(".md")):
                    seen_routes.add(raw)
                    continue
                seen_routes.add(raw)
                out.append(Finding(ERROR, "broken-route", _rel(path),
                                   f"routes to {raw}, which does not exist"))
            for raw, _anchor in _MD_LINK_FULL.findall(line):
                if not raw or negated or _is_external(raw) or _unchecked(raw) or raw in seen_md:
                    continue
                if _resolve_markdown(path, raw) is not None:
                    seen_md.add(raw)
                    continue
                seen_md.add(raw)
                out.append(Finding(ERROR, "broken-route", _rel(path),
                                   f"links to {raw}, which does not exist"))
    return out


def test_citations() -> list[Finding]:
    """Check that cited `test_*.py` files and `::test_name` functions exist."""
    tests = ROOT / "tests"
    out = []
    for path in _markdown_files() + _code_files():
        markdown = path.suffix == ".md"
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if any(word in line.lower() for word in NEGATIONS):
                continue
            for raw, name in _TEST_CITATION.findall(line):
                target = tests / Path(raw).name
                where = f"{_rel(path)}:{number}"
                if not target.is_file():
                    if markdown and raw.startswith("tests/") and f"`{raw}" in line:
                        continue
                    out.append(Finding(ERROR, "dangling-test-citation", where,
                                       f"cites {raw}, which does not exist"))
                elif name and not re.search(rf"^\s*def {re.escape(name)}\(",
                                            target.read_text(encoding="utf-8"), re.M):
                    out.append(Finding(ERROR, "dangling-test-citation", where,
                                       f"cites {raw}::{name}, which {raw} does not define"))
    return out


def dangling_anchors() -> list[Finding]:
    """Check both `` `file.md § Heading` `` pointers and Markdown `[text](file.md#anchor)` links."""
    out = []
    slug_cache: dict[Path, set[str]] = {}
    for path in _markdown_files():
        text = path.read_text(encoding="utf-8")
        for target, anchor in _SECTION_ANCHOR.findall(text):
            resolved = None if _unchecked(target) else _resolve(path, target)
            if resolved is None:
                continue
            headings = [ln.lstrip("# ").strip()
                        for ln in resolved.read_text(encoding="utf-8").splitlines()
                        if ln.startswith("#")]
            anchor = " ".join(anchor.split()).rstrip(".")
            if not any(h.startswith(anchor) or anchor in h for h in headings):
                out.append(Finding(ERROR, "dangling-anchor", _rel(path),
                                   f"{target} has no heading matching '{anchor}'"))
        for raw, anchor in _MD_LINK_FULL.findall(text):
            if not anchor or _is_external(raw) or _unchecked(raw):
                continue
            resolved = path if not raw else _resolve_markdown(path, raw)
            if resolved is None or resolved.suffix != ".md":
                continue
            key = resolved.resolve()
            if key not in slug_cache:
                slug_cache[key] = _heading_slugs(resolved)
            if anchor.lower() not in slug_cache[key]:
                label = raw or _rel(path)
                out.append(Finding(ERROR, "dangling-anchor", _rel(path),
                                   f"{label} has no heading matching '#{anchor}'"))
    return out


def normal_routes_loading_evidence() -> list[Finding]:
    """Flag job skills that link straight into archived history."""
    out = []
    for path in _job_cores():
        name = path.parent.name
        text = path.read_text(encoding="utf-8")
        for raw in sorted(set(_LINK.findall(text))):
            if any(part in raw for part in HISTORY):
                out.append(Finding(ERROR, "evidence-on-a-normal-route", name,
                                   f"routes directly to {raw}; history is "
                                   f"grep-only, never a normal route"))
    return out


def _closed(row) -> bool:
    return isinstance(row, (list, tuple)) and len(row) == 2 and None not in row


def duplicated_style_numbers() -> list[Finding]:
    """Flag Python tools (ERROR) or skill docs (WARN) that restate a project's tonal band."""
    from forge import style

    bands = [band for profile in style.consumers().values()
             for band in profile.get("bands", {}).values()
             if isinstance(band, dict) and _closed(band.get("p95")) and _closed(band.get("saturation"))]

    def number(value: float) -> str:
        text = f"{value:g}"
        tail = r"0*" if "." in text else r"(?:\.0+)?"
        return r"(?<![\d.])" + re.escape(text) + tail + r"(?![\d.])"

    def bounds(band: dict, key: str) -> re.Pattern:
        lo, hi = band[key]
        return re.compile(number(lo) + r"\s*(?:\.\.|-|–|—|,|to)\s*" + number(hi))

    signatures = [[bounds(band, "p95"), bounds(band, "saturation")] for band in bands]

    out = []
    candidates = (list((ROOT / "scripts").glob("*.py"))
                  + list((ROOT / "forge").rglob("*.py"))
                  + list(SKILLS.rglob("*.md")))
    for path in sorted(set(candidates)):
        if path.name in ("style.py", "health.py"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(all(pattern.search(text) for pattern in groups) for groups in signatures):
            severity = ERROR if path.suffix == ".py" else WARN
            out.append(Finding(severity, "style-number-outside-its-owner", _rel(path),
                               "carries the full tonal-band signature; "
                               "the consumer's <content>/<project>/style.json owns it"))
    return out


def _owned_build() -> str:
    from forge import entities, style

    for build in sorted(entities.index().values(), key=lambda b: b.id):
        try:
            style.consumer_of_build(build.id)
        except KeyError:
            continue
        return build.id
    return "unclaimed"


def _gate_commands() -> tuple[str, ...]:
    """Return gate script names from `forge/gates.py`, excluding routing commands."""
    from forge import gates

    owner_routes = {"recipe-lint", "style-packet", "render-class", "doc-health", "layout"}
    ctx = gates.Context(build=_owned_build())
    out = set()
    for gate in gates.GATES:
        if gate.key in owner_routes:
            continue
        try:
            argv = gate.argv(ctx)
        except (gates.Inapplicable, gates.Unresolved):
            continue
        for token in argv:
            name = Path(token).name
            if name.endswith(".py") and name not in ("run.py", "gate.py"):
                out.add(name)
    out.update({"--stage efficiency", "--stage occlusion", "pytest tests"})
    return tuple(sorted(out))


def _named(commands, text: str) -> list[str]:
    return [c for c in commands if re.search(r"(?<!\w)" + re.escape(c), text)]


def gate_lists_in_prose() -> list[Finding]:
    """Flag skills (ERROR) or references (WARN) that list more than two gate commands."""
    commands = _gate_commands()
    out = []
    for path in _job_cores():
        name = path.parent.name
        named = _named(commands, path.read_text(encoding="utf-8"))
        if len(named) > 2:
            out.append(Finding(ERROR, "gate-list-in-prose", name,
                               f"names {named} -- ask `scripts/gate.py list`"))

    for path in _references():
        named = _named(commands, path.read_text(encoding="utf-8"))
        if len(named) > 2:
            out.append(Finding(
                WARN, "gate-list-in-a-reference", _rel(path),
                f"names {len(named)} gate commands ({', '.join(named[:4])}...); "
                f"forge/gates.py owns the list"))
    return out


def size_lock() -> list[Finding]:
    """Warn when a skill or reference file exceeds `SIZE_LOCK` characters."""
    out = []
    for path in _markdown_files():
        size = len(path.read_text(encoding="utf-8"))
        if size > SIZE_LOCK:
            out.append(Finding(WARN, "size-lock", _rel(path),
                               f"{size:,} chars against the {SIZE_LOCK:,} advisory limit; "
                               f"consider splitting or moving {size - SIZE_LOCK:,} chars out"))
    return out


def _links(path: Path) -> set[Path]:
    """Return existing `.md` skill pages linked by `path`."""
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
    refs = {p.resolve(): p.name for p in _references()}
    return sorted(f"{p.name} -> {refs[t]}" for p in _references()
                  for t in _links(p) if t in refs and t != p.resolve())


def unlinked_references() -> list[str]:
    linked = set().union(*(_links(core) for core in _job_cores())) if _job_cores() else set()
    code = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in _code_files())
    return [p.name for p in _references()
            if p.resolve() not in linked and f"references/{p.name}" not in code]


def one_hop() -> list[Finding]:
    """Enforce that every reference is linked by a job skill (or code) and links no sibling."""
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

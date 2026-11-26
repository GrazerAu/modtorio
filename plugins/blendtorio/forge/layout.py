"""The layout check: every engine file sits in an owned location and a capability reaches it.

BRIEF section 3: "Files are derived, not listed: a file belongs to a capability through imports,
entry points or an explicit resource declaration. A layout check fails on a file in an unowned
location or a file no capability reaches. That controls ownership, not necessity."

The register is `forge/capabilities.toml`. This module reads it and the repository's files:

- `[[location]]` rows own the top-level paths. A `capability` location needs every file reached
  by a capability; a `whole` location (tests, design records, repository files) is owned as a
  whole by the capability or policy it names. A file under no location fails.
- Each capability's `entries` are Python modules and commands; their engine imports, followed
  transitively, are reached too. Its `resources` are non-Python files it reads or routes to.
  A pattern that matches nothing fails, and so does a file two capabilities both declare, so the
  register cannot go stale or hold two owners for one file.
- `[[pending]]` rows name the files and roots that are leaving the engine (content moves, cuts
  and history). A pending file is reported, never failed; a pending row whose files are gone is
  reported as cleared so the row can be deleted and the check tightens.

It also reports C8's builder import counts over the engine's build files and the configured
content root (BRIEF C8: "the layout check reports each builder's import count; a builder below
two users without a recorded failure is flagged for removal"). A flag is a report: removal is a
decision under the necessity rule, not something this check makes.

System Python, stdlib only.
"""

from __future__ import annotations

import ast
import fnmatch
import re
import subprocess
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTER = ROOT / "forge" / "capabilities.toml"

ERROR = "ERROR"
PENDING = "PENDING"
NOTE = "NOTE"

FIELDS = ("name", "user_task", "inputs", "outputs", "owner", "defect", "acceptance",
          "removal", "consumers", "alternatives")
"""What every capability states (BRIEF section 3, plan task 3.1)."""

_TEST_FILE = re.compile(r"tests/[\w/.-]+\.py")

CAPABILITY = "capability"
WHOLE = "whole"


@dataclass(frozen=True)
class Finding:
    severity: str
    check: str
    where: str
    message: str


@dataclass
class Builder:
    module: str
    name: str
    line: int
    builds: list[str] = field(default_factory=list)
    engine: list[str] = field(default_factory=list)
    internal: list[str] = field(default_factory=list)
    """Other builders in the same module that call it: a helper, which needs no users of its own."""
    recorded_failure: str = ""

    @property
    def users(self) -> int:
        return len(self.builds) + len(self.engine)

    @property
    def flagged(self) -> bool:
        return self.users < 2 and not self.recorded_failure and not self.internal


@dataclass
class Report:
    findings: list[Finding]
    reached: dict[str, set[str]]
    """File -> capabilities that reach it."""
    declared: dict[str, str]
    """File -> the capability that declares it in `entries` or `resources`."""
    location_of: dict[str, str]
    pending: dict[str, dict]
    """File -> its pending row."""
    module_users: dict[str, dict[str, list[str]]]
    """Builder module -> {"builds": [...], "engine": [...]} importing files."""
    builders: list[Builder]
    content: Path | None

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == ERROR]


# ------------------------------------------------------------------ inputs


def load(path: Path = REGISTER) -> dict:
    return tomllib.loads(Path(path).read_text(encoding="utf-8"))


def repository_files(root: Path = ROOT) -> list[str]:
    """Tracked and untracked, not ignored, files that exist: what a commit could carry."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
             "--exclude-standard"],
            capture_output=True, check=True).stdout.decode("utf-8")
        names = sorted({n for n in out.split("\0") if n})
    except (OSError, subprocess.CalledProcessError):
        names = sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                       if p.is_file() and "__pycache__" not in p.parts
                       and ".git" not in p.parts)
    return [n for n in names if (root / n).is_file()]


def _matches(path: str, pattern: str) -> bool:
    """A directory pattern ends with `/`; anything else is an fnmatch glob over the posix path."""
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return fnmatch.fnmatchcase(path, pattern)


def _expand(files: list[str], pattern: str) -> list[str]:
    return [f for f in files if _matches(f, pattern)]


# ------------------------------------------------------------------ imports


def _parse(path: Path) -> ast.Module | None:
    try:
        return ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return None


def _module_file(root: Path, base: Path, dotted: str) -> list[Path]:
    """The engine files a dotted module name names from `base`: its packages' `__init__`s and
    the module itself."""
    parts = [p for p in dotted.split(".") if p]
    out: list[Path] = []
    here = base
    for i, part in enumerate(parts):
        here = here / part
        last = i == len(parts) - 1
        if (here / "__init__.py").is_file():
            out.append(here / "__init__.py")
        elif last and here.with_suffix(".py").is_file():
            out.append(here.with_suffix(".py"))
        elif not here.is_dir():
            return []
    return out


def imports_of(root: Path, rel: str) -> set[str]:
    """Engine files `rel` imports, at any depth in its body (lazy imports count).

    An absolute name resolves from the engine root or, for a script run with its own folder on
    `sys.path`, from the importer's folder. A relative name resolves from its package.
    """
    path = root / rel
    tree = _parse(path)
    if tree is None:
        return set()
    found: set[Path] = set()

    def absolute(dotted: str) -> list[Path]:
        return _module_file(root, root, dotted) or _module_file(root, path.parent, dotted)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.update(absolute(alias.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = path.parent
                for _ in range(node.level - 1):
                    base = base.parent
                modules = _module_file(root, base, node.module) if node.module else []
            else:
                base = None
                modules = absolute(node.module or "")
            found.update(modules)
            if modules:
                package = modules[-1].parent if modules[-1].name == "__init__.py" else None
            else:
                package = base
            if package is not None:
                for alias in node.names:
                    sub = package / f"{alias.name}.py"
                    if sub.is_file():
                        found.add(sub)
                    elif (package / alias.name / "__init__.py").is_file():
                        found.add(package / alias.name / "__init__.py")
    out = set()
    for f in found:
        try:
            out.add(f.resolve().relative_to(root.resolve()).as_posix())
        except ValueError:
            continue
    out.discard(rel)
    return out


def closure(root: Path, starts: list[str]) -> set[str]:
    seen: set[str] = set()
    todo = [s for s in starts if s.endswith(".py")]
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        todo.extend(imports_of(root, rel) - seen)
    return seen | set(starts)


# ------------------------------------------------------------------ builders (C8)


def build_files(root: Path, content: Path | None) -> list[tuple[str, Path]]:
    """(label, path) for every build and shared-helper file in the engine and the content root."""
    found: list[tuple[str, Path]] = []
    base = root / "library" / "calibration" / "builds"
    if base.is_dir():
        found += [(p.relative_to(root).as_posix(), p) for p in sorted(base.rglob("*.py"))
                  if "__pycache__" not in p.parts]
    if content is not None and content.is_dir():
        for project in sorted(p for p in content.iterdir() if p.is_dir()
                              and not p.name.startswith(".")):
            for p in sorted(list(project.glob("_shared/**/*.py"))
                            + list(project.glob("*/builds/**/*.py"))):
                if "__pycache__" not in p.parts:
                    found.append(("<content>/" + p.relative_to(content).as_posix(), p))
    return found


def _uses(tree: ast.Module, dotted: str, path: Path, root: Path) -> tuple[bool, set[str]]:
    """Whether a file imports module `dotted`, and which of its names it reads."""
    parent, _, leaf = dotted.rpartition(".")
    aliases: set[str] = set()
    names: set[str] = set()
    imported = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == dotted:
                    imported = True
                    if alias.asname:
                        aliases.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                base = path.parent
                for _ in range(node.level - 1):
                    base = base.parent
                try:
                    module = ".".join(base.resolve().relative_to(root.resolve()).parts
                                      + tuple(p for p in module.split(".") if p))
                except ValueError:
                    continue
            if module == dotted:
                imported = True
                names.update(a.name for a in node.names)
            elif module == parent:
                for alias in node.names:
                    if alias.name == leaf:
                        imported = True
                        aliases.add(alias.asname or alias.name)
    if not imported:
        return False, set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in aliases):
            names.add(node.attr)
        elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
              and ast.unparse(node.value) == dotted):
            names.add(node.attr)
    return True, names


def builder_report(root: Path, content: Path | None, modules: list[str],
                   recorded: dict[str, str]) -> tuple[dict, list[Builder]]:
    users: dict[str, dict[str, list[str]]] = {}
    builders: list[Builder] = []
    files = build_files(root, content)
    parsed = [(label, path, _parse(path)) for label, path in files]
    engine = [(rel, root / rel, _parse(root / rel))
              for rel in sorted(p.relative_to(root).as_posix() for p in (root / "forge").rglob("*.py")
                                if "__pycache__" not in p.parts)] if (root / "forge").is_dir() else []
    for module in modules:
        target = root / module
        tree = _parse(target)
        if tree is None:
            continue
        dotted = module[:-3].replace("/", ".")
        rows = {node.name: Builder(module, node.name, node.lineno,
                                   recorded_failure=recorded.get(f"{module}:{node.name}", ""))
                for node in tree.body
                if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")}
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            called = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            for name in called & set(rows) - {node.name}:
                rows[name].internal.append(node.name)
        users[module] = {"builds": [], "engine": []}
        for kind, group in (("builds", parsed), ("engine", engine)):
            for label, path, other in group:
                if other is None or label == module:
                    continue
                imported, names = _uses(other, dotted, path, root)
                if not imported:
                    continue
                users[module][kind].append(label)
                for name in names:
                    if name in rows:
                        getattr(rows[name], kind).append(label)
        builders += sorted(rows.values(), key=lambda b: b.line)
    return users, builders


# ------------------------------------------------------------------ the check


def _content_root() -> Path | None:
    from forge import paths
    try:
        return paths.content_root()
    except paths.ContentRootError:
        return None


def check(root: Path = ROOT, register: dict | None = None, files: list[str] | None = None,
          content: Path | None | str = "configured") -> Report:
    root = Path(root)
    register = load(root / "forge" / "capabilities.toml") if register is None else register
    files = repository_files(root) if files is None else sorted(files)
    if content == "configured":
        content = _content_root()
    findings: list[Finding] = []
    capabilities: dict = register.get("capability", {})

    for cid, cap in capabilities.items():
        missing = [name for name in FIELDS if not str(cap.get(name, "")).strip()]
        if missing:
            findings.append(Finding(ERROR, "incomplete-capability", cid,
                                    f"states no {', '.join(missing)}"))
        for cited in sorted(set(_TEST_FILE.findall(str(cap.get("acceptance", ""))))):
            if cited not in files:
                findings.append(Finding(ERROR, "stale-declaration", cid,
                                        f"acceptance names {cited}, which does not exist"))
        for name in cap.get("derived", []):
            if name not in FIELDS:
                findings.append(Finding(ERROR, "incomplete-capability", cid,
                                        f"marks unknown field {name!r} as derived"))

    pending: dict[str, dict] = {}
    for row in register.get("pending", []):
        matched = _expand(files, row["path"])
        if not matched:
            findings.append(Finding(NOTE, "pending-cleared", row["path"],
                                    f"no file is left ({row.get('reason', '')}); delete the row"))
        for f in matched:
            pending.setdefault(f, row)

    declared: dict[str, str] = {}
    reached: dict[str, set[str]] = defaultdict(set)
    for cid, cap in capabilities.items():
        starts: list[str] = []
        for kind in ("entries", "resources"):
            for pattern in cap.get(kind, []):
                matched = [f for f in _expand(files, pattern) if f not in pending]
                if not matched:
                    findings.append(Finding(ERROR, "stale-declaration", cid,
                                            f"{kind} pattern {pattern!r} matches no file"))
                for f in matched:
                    if f in declared and declared[f] != cid:
                        findings.append(Finding(ERROR, "declared-twice", f,
                                                f"declared by {declared[f]} and {cid}"))
                    declared.setdefault(f, cid)
                    starts.append(f)
        entry_files = [f for f in starts if f.endswith(".py")]
        for f in closure(root, entry_files) | set(starts):
            reached[f].add(cid)

    locations = register.get("location", [])
    location_of: dict[str, str] = {}
    for f in files:
        row = next((r for r in locations if _matches(f, r["path"])), None)
        if f in pending:
            continue
        if row is None:
            findings.append(Finding(ERROR, "unowned-location", f,
                                    "no [[location]] row owns this path"))
            continue
        location_of[f] = row["path"]
        if row.get("reach", CAPABILITY) == CAPABILITY and not reached.get(f):
            findings.append(Finding(ERROR, "unreached", f,
                                    "no capability declares or imports it"))

    for row in locations:
        owner = row.get("owner", "")
        if owner.startswith("C") and owner not in capabilities:
            findings.append(Finding(ERROR, "unknown-owner", row["path"],
                                    f"names {owner}, which the register does not define"))

    c8 = capabilities.get("C8", {})
    recorded = {key: why for key, why in c8.get("recorded_failures", {}).items()}
    module_users, builders = builder_report(root, content, list(c8.get("builders", [])),
                                            recorded)
    for key in recorded:
        module, _, name = key.partition(":")
        if not any(b.module == module and b.name == name for b in builders):
            findings.append(Finding(ERROR, "stale-declaration", "C8",
                                    f"recorded failure names {key}, which is not a builder"))

    for f in sorted(pending):
        row = pending[f]
        findings.append(Finding(PENDING, row.get("kind", "pending"), f,
                                f"{row.get('reason', '')} (until {row.get('until', '?')})"))
    return Report(findings, dict(reached), declared, location_of, pending, module_users,
                  builders, content if isinstance(content, Path) else None)

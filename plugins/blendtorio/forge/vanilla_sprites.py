"""Where the game draws a vanilla sprite: its `shift`, read from the game's own data.

A context board sets each vanilla peer on the tile grid at its entity position, which is the
frame's centre minus its `shift`. Vanilla states that shift in one of two places: the `.lua`
beside a sheet `util.sprite_load` reads (`assembling-machine-1-base.lua`), or the prototype
table that names the sheet's `filename` (`stone-furnace.png` in `entities.lua`). Nothing here runs
Lua: it reads the table's one `shift` line and evaluates only that line's arithmetic.
"""

from __future__ import annotations

import ast
from functools import lru_cache
from pathlib import Path
import re

TILE_PX = 32
"""`util.by_pixel` divides by this: screen pixels a tile at zoom 1."""

_SHIFT = re.compile(
    r"shift\s*=\s*(?:util\.by_pixel\s*\((?P<px>[^,()]+),(?P<py>[^,()]+)\)"
    r"|\{(?P<tx>[^,{}]+),(?P<ty>[^,{}]+)\})")
_TABLE_END = re.compile(r"^\s*\}\s*,?\s*$")
_LOOKAHEAD = 16


def _number(text: str) -> float:
    """A Lua arithmetic literal such as `7.5-1` or `-0.5*32`: numbers, + - * / and brackets."""
    def value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -value(node.operand) if isinstance(node.op, ast.USub) else value(node.operand)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = value(node.left), value(node.right)
            return {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b,
                    ast.Div: a / b if b else float("nan")}[type(node.op)]
        raise ValueError(text)
    return value(ast.parse(text.strip(), mode="eval").body)


def _parse(line: str) -> tuple[float, float] | None:
    m = _SHIFT.search(line)
    if not m:
        return None
    try:
        if m["px"] is not None:
            return _number(m["px"]) / TILE_PX, _number(m["py"]) / TILE_PX
        return _number(m["tx"]), _number(m["ty"])
    except (ValueError, SyntaxError):
        return None


@lru_cache(maxsize=None)
def _prototype_lines(data: str) -> tuple[tuple[str, int, str], ...]:
    rows = []
    for path in sorted(Path(data).glob("*/prototypes/**/*.lua")):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rows += [(str(path), n, line) for n, line in enumerate(text.splitlines(), 1)]
    return tuple(rows)


def sprite_shift(data: Path, relative: str | Path) -> tuple[tuple[float, float], str]:
    """`(shift in tiles, where it was read)` for the sheet at `relative` under the game's `data`.

    The `.lua` beside the sheet wins. Otherwise the first prototype table naming the sheet as its
    `filename` supplies the `shift` it states before the table closes or names another file. A
    sheet neither states draws at shift zero, and the source says so."""
    relative = Path(relative)
    beside = (data / relative).with_suffix(".lua")
    if beside.is_file():
        for line in beside.read_text(encoding="utf-8", errors="replace").splitlines():
            found = _parse(line)
            if found:
                return found, beside.relative_to(data).as_posix()
    mod, *rest = relative.parts
    target = f'"__{mod}__/{"/".join(rest)}"'
    rows = _prototype_lines(str(data))
    for i, (path, number, line) in enumerate(rows):
        if target not in line or "filename" not in line:
            continue
        for later_path, later_number, later in rows[i + 1:i + 1 + _LOOKAHEAD]:
            if later_path != path or "filename" in later or _TABLE_END.match(later):
                break
            found = _parse(later)
            if found:
                return found, f"{Path(path).relative_to(data).as_posix()}:{later_number}"
        break
    return (0.0, 0.0), "none stated; drawn at shift 0"

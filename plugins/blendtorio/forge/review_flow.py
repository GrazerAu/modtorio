"""Render, independently review, and promote a saved Forge candidate.

The flow lives in three modules: `forge.review_packet` prepares review packets and previews,
`forge.review_critique` binds independent critiques to them, and `forge.promote` accepts,
captures the in-game preview and promotes. This module is their single namespace for existing
callers: reading a name returns it from the module that holds it, and setting one, as a test's
`monkeypatch.setattr(review_flow, ...)` does, sets it in every module that holds the name, so the
flow's own calls see the replacement.
"""

from __future__ import annotations

import sys as _sys
import types as _types

from . import promote as _promote, review_critique as _critique, review_packet as _packet

if False:  # static AST re-export for content import checks without shadowing _Facade.__getattr__
    from .review_packet import _render_frames  # noqa: F401
    from .promote import (  # noqa: F401
        accept_owner, capture_preview, capture_review, cmd_capture, preview_current, promote,
        status,
    )

_PARTS = (_packet, _critique, _promote)


def _holders(name: str) -> list[_types.ModuleType]:
    return [part for part in _PARTS if name in vars(part)]


class _Facade(_types.ModuleType):
    """A module whose public and private names are the three flow modules' names."""

    def __getattr__(self, name: str):
        for part in _PARTS:
            if name in vars(part):
                return vars(part)[name]
        raise AttributeError(f"module {self.__name__!r} has no attribute {name!r}")

    def __setattr__(self, name: str, value) -> None:
        holders = [] if name.startswith("__") else _holders(name)
        for part in holders:
            setattr(part, name, value)
        if not holders:
            super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        if name in vars(self):
            super().__delattr__(name)
        else:
            raise AttributeError(name)

    def __dir__(self) -> list[str]:
        return sorted({*vars(self), *(name for part in _PARTS for name in vars(part))})


def _this() -> _types.ModuleType:
    """This module. A module executed from its file without being registered, as a test loading
    it by path does, is found among the referrers of its namespace."""
    module = _sys.modules.get(__name__)
    if module is not None and vars(module) is globals():
        return module
    import gc
    return next(ref for ref in gc.get_referrers(globals())
                if isinstance(ref, _types.ModuleType) and vars(ref) is globals())


_this().__class__ = _Facade

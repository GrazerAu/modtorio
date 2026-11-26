"""A build's scene as the gate stages load it, one resolved view at a time.

For checks that run as their own Blender scripts (`scripts/loop_seam.py`,
`scripts/holdout_ties.py`). They load through `run.py`'s own `_prepared_view`, so a check
measures the scene the clearance and digest stages measure, and a saved candidate other than
the pinned one can stand in for it as `forge.py review --source` does.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from ..sources import BlendSource, sha256
from ..views import output_names, resolve as resolve_views


def load(build: str, source: str | None = None):
    """(module, spec, view rows) as `run.main` resolves them before dispatch."""
    import run

    mod = run.load_build(build)
    spec = mod.SPEC
    if source:
        if not isinstance(spec.source, BlendSource):
            raise SystemExit(f"[forge] --source needs a build pinned to one BlendSource: {build}")
        path = Path(source).resolve()
        if path.suffix.lower() != ".blend" or not path.is_file():
            raise SystemExit(f"[forge] --source is not a saved .blend: {path}")
        spec = replace(spec, source=replace(spec.source, path=str(path),
                                            expected_sha256=sha256(path)))
    rows = resolve_views(spec.views, spec.directions)
    if spec.views is not None:
        spec = replace(spec, directions=output_names(spec.views), views=None)
    return mod, spec, rows


def label(view) -> str:
    return getattr(view, "factorio_key", None) or getattr(view, "name", None) or "-"


@contextmanager
def prepared(mod, spec, view):
    """Load one disposable view of the source and turn it to its yaw; yields the view's spec."""
    import run

    with run._prepared_view(mod, spec, view) as view_spec:
        yield view_spec

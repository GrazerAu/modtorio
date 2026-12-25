"""Tree shape: whether a tree's crown has front-to-back depth and its trunk a vanilla width.

A tree modelled only across the screen draws a full crown and still reads flat, and a trunk can
suit its model and still look thin beside vanilla's trees. The owner caught both by eye on
candidates that had passed every gate, and approved this check on 2026-12-23.

Both measures read the frame that holds every leaf (output frame 0), each layer at the density it
was rendered at:

- `depth`: the ground shadow's north-south spread over the crown's width. The sun stands due
  west, so a shadow is thrown east and keeps each leaf's north-south place: its spread is the
  crown's depth, which the crown's own picture hides. Both spreads run from 5 to 95% of the
  layer's alpha mass, so a stray twig sets neither.
- `trunk_tiles`: the solid wood across the trunk layer `TRUNK_HEIGHT` tiles above the foot, every
  stem added together, so a many-stemmed tree is judged on all its wood. A low limb or a fork
  crossing those rows counts too and can hide a thin trunk, so `stem_tiles`, the widest single
  stem, prints beside it for a person to look at and judges nothing.

Figures are rounded to two places and judged as rounded, so what prints is what was judged.

Vanilla's trees draw the same three layers, so `scripts/vanilla_band.py --class tree` measures
them with `layers` and `derive` turns its rows into `VANILLA` and the limits. A limit is a 10th
percentile rounded down, so some vanilla trees fall below it: a miss says the tree is flatter or
thinner than most of vanilla's, not that vanilla has none like it.

A tree that is thin or flat by kind (a sapling, an umbrella crown) needs the owner's acceptance in
`review.json` `DECLARATION`, for that build and with its own floor. The figures print either way.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from numbers import Real
from pathlib import Path

import numpy as np

from . import owner_tag

WOOD, LEAVES, SHADOW = "base", "mechanism", "shadow"
"""The passes a tree ships its trunk, leaf and shadow layers in."""

ASSET_CLASS = "flora"
"""The tonal asset class (`gates.declared_asset_class`) the measure applies to."""

SPREAD = (0.05, 0.95)
"""The shares of a layer's alpha mass its spread runs between."""

TRUNK_HEIGHT = 1.1
"""Tiles above the foot the trunk is measured at, clear of the root flare."""

WOOD_ALPHA = 0.6
"""Alpha, of 1, above which a pixel counts as solid wood in a run."""

FOOT_ALPHA = 0.9
"""Alpha, of 1, a row's pixels must pass to count toward the foot: the soil and contact shade
under a trunk fade out and stay below it."""

FOOT_TILES = 1 / 16
"""Tiles of `FOOT_ALPHA` pixels the foot's row holds: a loose pixel is not the foot. Wood that
never holds as many stands on its lowest solid row."""

BAND_TILES = 1 / 16
"""Tiles above and below `TRUNK_HEIGHT` whose rows the median run is taken over."""

STEP = 0.05
"""A limit is vanilla's 10th percentile rounded down to this step (`derive`)."""

VANILLA = {"trees": 90, "game": "2.1.28", "depth": (0.57, 0.69, 0.83),
           "trunk_tiles": (0.41, 0.50, 0.87)}
"""The 10th percentile, median and 90th percentile of each measure over the base game's standing
trees of every height, as `python scripts/vanilla_band.py --class tree` prints them. The limits
judge short trees too, so none is left out for its height. The fallen ones are left out: no trunk
stands at `TRUNK_HEIGHT` on a tree that lies on the ground."""

DECLARATION = "tree_shape"
"""The `review.json` key holding the owner's acceptance of a flat crown or a thin trunk:
`{"<build id>": {"reason": "<owner's words> [owner YYYY-MM-DD]", "min_depth": <floor>,
"min_trunk_tiles": <floor>}}`, with one floor or both. A bundle's builds share one `review.json`,
so each accepted build has its own entry. `min_trunk_tiles` 0 accepts wood that does not reach
`TRUNK_HEIGHT`."""

RECORD_MARKER = "TREE_RECORD "
"""The gate prints its record on one line after this marker, for the review to read."""

NO_CROWN = "the tree has no crown yet; add its leaves, then measure again"

NO_REACH = f"the wood does not reach {TRUNK_HEIGHT:g} tiles above the foot"


@dataclass(frozen=True)
class Check:
    """One measure: its key in a row, its limit, the declaration key that lowers the limit, how
    its figure reads and what a miss means."""
    key: str
    limit: float
    floor: str
    says: str
    fault: str


CHECKS = (
    Check("depth", 0.55, "min_depth", "crown depth {:.2f} of its width",
          "the crown reads flat; set limbs and leaf tufts toward and away from the viewer as "
          "well as to the sides"),
    Check("trunk_tiles", 0.40, "min_trunk_tiles",
          f"trunk {{:.2f}} tile of solid wood {TRUNK_HEIGHT:g} tiles above the foot",
          "the trunk reads thin beside vanilla's trees; thicken the wood"),
)
"""The limits are `derive`'s. The gum trees the owner called flat measured 0.29 to 0.49 deep, and
0.60 to 0.79 as approved (2026-12-23)."""


def spread(alpha: np.ndarray, axis: int) -> int:
    """How many pixels the `SPREAD` share of `alpha`'s mass covers along `axis`: 0 down the rows,
    1 across the columns."""
    mass = np.asarray(alpha, dtype=np.float64).sum(axis=1 - axis).cumsum()
    if not mass.size or mass[-1] <= 0:
        raise ValueError("nothing drawn")
    low, high = np.searchsorted(mass / mass[-1], SPREAD)
    return int(high - low)


def _longest_run(solid: np.ndarray) -> int:
    steps = np.diff(np.concatenate(([0], solid.astype(np.int8), [0])))
    starts, stops = np.flatnonzero(steps == 1), np.flatnonzero(steps == -1)
    return int((stops - starts).max()) if starts.size else 0


def trunk_width(alpha: np.ndarray, ppt: float) -> tuple[float, float] | None:
    """The solid wood across the trunk layer `alpha` (uint8), in tiles, `TRUNK_HEIGHT` above its
    foot: every stem added together, then the widest one, each the median over the rows within
    `BAND_TILES`. None when no wood, however thin, stands as high as those rows; zeros when some
    does and nothing solid crosses them."""
    wood = alpha > WOOD_ALPHA * 255
    drawn = np.flatnonzero(wood.any(axis=1))
    if not drawn.size:
        raise ValueError("trunk layer: no solid wood")
    foot = np.flatnonzero((alpha > FOOT_ALPHA * 255).sum(axis=1) >= FOOT_TILES * ppt)
    row = int((foot if foot.size else drawn)[-1]) - int(TRUNK_HEIGHT * ppt)
    half = int(BAND_TILES * ppt)
    if row - half < drawn[0]:
        return None
    rows = wood[row - half:row + half + 1]
    return (float(np.median(rows.sum(axis=1))) / ppt,
            float(np.median([_longest_run(line) for line in rows])) / ppt)


def layers(wood: np.ndarray, leaves: np.ndarray, shadow: np.ndarray, ppt: float) -> dict:
    """The measures of one tree, to two places, from the alpha (uint8) of its three layers."""
    crown = spread(leaves, 1) if leaves.any() else 0
    if not crown:
        raise ValueError(NO_CROWN)
    if not shadow.any():
        raise ValueError("the shadow layer is empty, so the crown's depth cannot be read")
    trunk, stem = trunk_width(wood, ppt) or (None, None)
    return {"crown_tiles": round(crown / ppt, 2),
            "depth": round(spread(shadow, 0) / crown, 2),
            "trunk_tiles": None if trunk is None else round(trunk, 2),
            "stem_tiles": None if stem is None else round(stem, 2)}


def measure(spec, raw: Path, index: int = 0) -> list[dict]:
    """One row per shipping view: its label (`fixed` for a one-view build) and its `layers`, read
    from output frame `index` under the raw root `raw` (the folder holding `<spec.id>/`)."""
    from .composite import _cell, _layout
    from .views import output_names

    rows = []
    for direction in output_names(spec.views, spec.directions) or (None,):
        alpha = {}
        for name in (WOOD, LEAVES, SHADOW):
            if _layout(spec, Path(raw), name, direction).get("absent", False):
                raise ValueError(f"{spec.id}: " + (NO_CROWN if name == LEAVES else
                                 f"the {name} pass drew nothing, so the tree cannot be measured"))
            alpha[name] = np.asarray(_cell(spec, Path(raw), name, index, direction)
                                     .convert("RGBA").getchannel("A"))
        try:
            found = layers(alpha[WOOD], alpha[LEAVES], alpha[SHADOW], spec.projection.ppt)
        except ValueError as exc:
            raise ValueError(f"{spec.id}: {exc}") from exc
        rows.append({"view": direction or "fixed", **found})
    return rows


def derive(rows: list[dict]) -> dict:
    """Each measure's 10th percentile, median and 90th percentile over vanilla `rows`, and the
    limit they give: the 10th percentile rounded down to `STEP`. The rule is fixed so that a limit
    is never fitted to the tree in hand."""
    out = {}
    for check in CHECKS:
        values = [row[check.key] for row in rows if row[check.key] is not None]
        found = [float(v) for v in np.percentile(values, (10, 50, 90))]
        out[check.key] = {"range": tuple(round(v, 2) for v in found),
                          "limit": round(math.floor(found[0] / STEP + 1e-9) * STEP, 2)}
    return out


def applies(spec, asset_class: str | None = None) -> str | None:
    """Why the measure does not apply to `spec` of tonal class `asset_class`, or None."""
    if asset_class != ASSET_CLASS:
        return (f"asset class {asset_class!r} is not {ASSET_CLASS!r}" if asset_class
                else f"the build declares no asset class and only {ASSET_CLASS!r} is measured")
    for name, layer in ((LEAVES, "separate leaf layer"), (SHADOW, "shadow"),
                        (WOOD, "trunk layer")):
        if name not in spec.passes:
            return f"the build has no {layer} ({name} pass)"
    return None


def declaration(config: dict, build: str, builds: Iterable[str]) -> dict | None:
    """The acceptance `review.json` `config` declares for `build`, or None when it has no entry.
    `builds` are the ids of the bundle's builds, the only ones an entry may name.

    `owner` says whether the reason is the owner's (`owner_tag`), with the `problem` when it is not;
    only the owner's excuses a measure (`judge`). One malformed entry raises for every build of the
    bundle, so neither it nor a misspelt id reads as an undeclared build."""
    value = config.get(DECLARATION)
    if value is None:
        return None
    if not isinstance(value, dict) or not value:
        raise ValueError(f"review.json {DECLARATION} {_SHAPE}")
    if unknown := sorted(set(value) - set(builds)):
        raise ValueError(f"review.json {DECLARATION} names {', '.join(map(repr, unknown))}, not a "
                         f"build of this bundle; it {_SHAPE}")
    return {name: _entry(name, entry) for name, entry in value.items()}.get(build)


_SHAPE = ('must be {"<build id>": {"reason": "<reason> [owner YYYY-MM-DD]", "min_depth": <floor>, '
          '"min_trunk_tiles": <floor>}}, with one floor or both')


def _entry(name: str, value) -> dict:
    floors = [check.floor for check in CHECKS]
    if (not isinstance(value, dict) or not set(value) <= {"reason", *floors}
            or not set(floors) & set(value)
            or not isinstance(value.get("reason"), str) or not value["reason"].strip()
            or not all(_floor(value[key], key) for key in floors if key in value)):
        raise ValueError(f"review.json {DECLARATION} {name!r} is malformed: it {_SHAPE}")
    reason = value["reason"].strip()
    problem = owner_tag.problem(reason)
    return {"reason": reason, "owner": problem is None, **({"problem": problem} if problem else {}),
            **{key: float(value[key]) for key in floors if key in value}}


def _floor(value, key: str) -> bool:
    """Whether `value` is a floor: a finite number above zero, or zero for the trunk alone."""
    return (isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
            and (value > 0 or value == 0 and key == "min_trunk_tiles"))


def judge(rows: list[dict], declared: dict | None) -> dict:
    """The record: each view's figures with a verdict per measure, and the build's. A figure under
    its limit is `declared` when the owner's declaration gives that measure a floor it meets, and
    `fail` otherwise, with a `why`. A trunk that does not reach the measured height counts as no
    wood at all."""
    views = []
    for row in rows:
        checks = {}
        for check in CHECKS:
            value = row[check.key]
            floor = declared.get(check.floor) if declared else None
            if value is not None and value >= check.limit:
                out = {"verdict": "ok"}
            elif floor is None:
                out = {"verdict": "fail", "why": f"no declared {check.floor}"}
            elif not declared["owner"]:
                out = {"verdict": "fail", "why": declared["problem"]}
            elif floor == 0 and value is not None:
                out = {"verdict": "fail",
                       "why": f"the declared {check.floor} 0 covers only wood that stops short"}
            elif (value or 0.0) < floor:
                out = {"verdict": "fail", "why": f"under the declared {check.floor} {floor:.2f}"}
            else:
                out = {"verdict": "declared"}
            checks[check.key] = out
        views.append({**row, "checks": checks})
    verdicts = {out["verdict"] for view in views for out in view["checks"].values()}
    return {"limits": {check.key: check.limit for check in CHECKS},
            "vanilla": {check.key: list(VANILLA[check.key]) for check in CHECKS},
            "declaration": declared, "views": views,
            "verdict": "fail" if "fail" in verdicts else "declared" if "declared" in verdicts
            else "ok"}


def line(record: dict, view: dict, check: Check) -> str:
    """One measure of one view with its limit and vanilla's range, as the gate, the review and
    the preview print it."""
    low, middle, high = record["vanilla"][check.key]
    value = view[check.key]
    says = f"trunk: {NO_REACH}" if value is None else check.says.format(value)
    if check.key == "trunk_tiles" and value is not None:
        says += f", widest stem {view['stem_tiles']:.2f}"
    return (f"{view['view']}: {says} (limit: at least {record['limits'][check.key]:.2f}; most "
            f"vanilla trees {low:.2f} to {high:.2f}, median {middle:.2f})")


def _judged(record: dict):
    return ((view, check, view["checks"][check.key])
            for view in record.get("views", ()) for check in CHECKS)


def findings(record: dict) -> list[str]:
    """The review findings of a judged record: one per failing measure, and the declaration error
    the gate reported, if any."""
    out = [f"tree shape: review.json {DECLARATION} is invalid: {record['declaration_error']}"
           ] if record.get("declaration_error") else []
    return out + [
        f"tree shape {line(record, view, check)}, {result['why']}: {check.fault}, or record the "
        f"owner's acceptance in review.json {DECLARATION} {check.floor}"
        for view, check, result in _judged(record) if result["verdict"] == "fail"]


def parse(stdout: str) -> dict | None:
    """The record the gate printed after `RECORD_MARKER`, or None when it printed none."""
    for text in stdout.splitlines():
        if text.startswith(RECORD_MARKER):
            return json.loads(text[len(RECORD_MARKER):])
    return None


def table(record: dict | None) -> str:
    """The figures as the gate, a review and a preview print them."""
    if not record:
        return "Tree shape: not measured"
    if record.get("not_applicable"):
        return f"Tree shape: not applicable ({record['not_applicable']})"
    if record.get("not_measured"):
        return f"Tree shape: not measured ({record['not_measured']})"
    out = [f"Tree shape ({record['verdict']}):"]
    out += [f"  {line(record, view, check)}  {result['verdict']}"
            + (f" ({result['why']})" if result.get("why") else "")
            for view, check, result in _judged(record)]
    if declared := record.get("declaration"):
        floors = ", ".join(f"{check.floor} {declared[check.floor]:.2f}" for check in CHECKS
                           if check.floor in declared)
        out.append(f"  declared, {floors}: {declared['reason']}")
    if record.get("declaration_error"):
        out.append(f"  invalid declaration, judged as none: {record['declaration_error']}")
    return "\n".join(out)

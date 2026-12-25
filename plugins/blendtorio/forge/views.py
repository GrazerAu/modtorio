"""Source-independent view declarations. Pure Python; no bpy."""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, isfinite, radians, sin
from typing import Mapping, TypeAlias

from .lights import is_tint

CARDINAL = ("north", "east", "south", "west")
CARDINAL_YAW = {"north": 0.0, "east": -90.0, "south": 180.0, "west": 90.0}


@dataclass(frozen=True)
class View:
    name: str
    yaw_deg: float = 0.0
    # None rotates canonical source by yaw_deg. Override only when a selected
    # source variant is already authored in the requested facing.
    source_yaw_deg: float | None = None
    source_variant: str | None = None
    factorio_key: str | None = None
    absent_passes: tuple[str, ...] = ()
    # Disposable render-space registration of a preserved source's ground
    # plane. Applied in source-local XY before source_yaw_deg; source bytes and
    # Z proportions remain untouched.
    source_plane_scale: tuple[float, float] = (1.0, 1.0)
    source_plane_offset: tuple[float, float] = (0.0, 0.0)


@dataclass(frozen=True)
class FixedView:
    view: View = View("fixed")


@dataclass(frozen=True)
class CardinalViews:
    views: tuple[View, ...] = tuple(
        View(name, CARDINAL_YAW[name], factorio_key=name) for name in CARDINAL
    )


@dataclass(frozen=True)
class RotatedViews:
    count: int
    counterclockwise: bool = False
    source_variant: str | None = None


@dataclass(frozen=True)
class CustomViews:
    views: tuple[View, ...]


def AxisCardinalViews(
    ns_variant: str = "ns",
    ew_variant: str = "ew",
    *,
    absent_passes: Mapping[str, tuple[str, ...]] | None = None,
    source_plane_alignments: Mapping[
        str, tuple[tuple[float, float], tuple[float, float]]
    ] | None = None,
) -> CustomViews:
    """Four cardinals from separately authored north/south and east/west axes.

    Each axis source is assumed to be authored facing its positive shipping
    view: north for ``ns_variant`` and east for ``ew_variant``.  The companion
    directions turn those preserved scenes exactly 180 degrees.
    """
    absent = absent_passes or {}
    alignments = source_plane_alignments or {}

    def alignment(name: str):
        return alignments.get(name, ((1.0, 1.0), (0.0, 0.0)))

    north_scale, north_offset = alignment("north")
    east_scale, east_offset = alignment("east")
    south_scale, south_offset = alignment("south")
    west_scale, west_offset = alignment("west")
    return CustomViews((
        View("north", yaw_deg=0, source_yaw_deg=0,
             source_variant=ns_variant, factorio_key="north",
             absent_passes=absent.get("north", ()),
             source_plane_scale=north_scale,
             source_plane_offset=north_offset),
        View("east", yaw_deg=-90, source_yaw_deg=0,
             source_variant=ew_variant, factorio_key="east",
             absent_passes=absent.get("east", ()),
             source_plane_scale=east_scale,
             source_plane_offset=east_offset),
        View("south", yaw_deg=180, source_yaw_deg=180,
             source_variant=ns_variant, factorio_key="south",
             absent_passes=absent.get("south", ()),
             source_plane_scale=south_scale,
             source_plane_offset=south_offset),
        View("west", yaw_deg=90, source_yaw_deg=180,
             source_variant=ew_variant, factorio_key="west",
             absent_passes=absent.get("west", ()),
             source_plane_scale=west_scale,
             source_plane_offset=west_offset),
    ))


ViewSet: TypeAlias = FixedView | CardinalViews | RotatedViews | CustomViews


def resolve(view_set: ViewSet | None, legacy_directions: tuple[str, ...] = ()) -> tuple[View, ...]:
    if view_set is None:
        if legacy_directions:
            return tuple(
                View(name, CARDINAL_YAW[name], factorio_key=name)
                for name in legacy_directions
            )
        return (View("fixed"),)
    if isinstance(view_set, FixedView):
        return (view_set.view,)
    if isinstance(view_set, CardinalViews):
        return view_set.views
    if isinstance(view_set, CustomViews):
        return view_set.views
    if view_set.count < 1:
        return ()
    sign = 1.0 if view_set.counterclockwise else -1.0
    return tuple(
        View(
            f"rotation-{index:03d}", sign * 360.0 * index / view_set.count,
            source_variant=view_set.source_variant,
        )
        for index in range(view_set.count)
    )


def output_names(view_set: ViewSet | None, legacy_directions: tuple[str, ...] = ()) -> tuple[str, ...]:
    views = resolve(view_set, legacy_directions)
    if len(views) == 1 and views[0].name == "fixed":
        return ()
    return tuple(view.factorio_key or view.name for view in views)


def validate(view_set: ViewSet | None, passes: tuple[str, ...]) -> list[str]:
    if view_set is None:
        return []
    rows = resolve(view_set)
    problems: list[str] = []
    names = [row.name for row in rows]
    if not rows:
        problems.append("view set must contain at least one view")
    if any(not name.strip() for name in names):
        problems.append("view names must not be empty")
    if len(names) != len(set(names)):
        problems.append("view names must be unique")
    keys = [row.factorio_key for row in rows if row.factorio_key]
    if len(keys) != len(set(keys)):
        problems.append("Factorio view keys must be unique")
    unknown = {name for row in rows for name in row.absent_passes} - set(passes)
    if unknown:
        problems.append(f"views declare absent unknown passes: {sorted(unknown)}")
    required = {name for row in rows for name in row.absent_passes
                if name not in ("mechanism", "glow", "smoke") and not is_tint(name)}
    if required:
        problems.append(
            f"views may omit only optional effect passes, not {sorted(required)}"
        )
    for row in rows:
        if (len(row.source_plane_scale) != 2
                or not all(isfinite(value) and value > 0
                           for value in row.source_plane_scale)):
            problems.append(
                f"view {row.name!r} source_plane_scale must contain two "
                "finite positive values"
            )
        if (len(row.source_plane_offset) != 2
                or not all(isfinite(value) for value in row.source_plane_offset)):
            problems.append(
                f"view {row.name!r} source_plane_offset must contain two "
                "finite values"
            )
    return problems


def effective_footprint(tiles: tuple[int, int], yaw_deg: float) -> tuple[float, float]:
    """Axis-aligned footprint envelope after an arbitrary world yaw."""
    width, depth = tiles
    angle = radians(yaw_deg)
    return (
        abs(width * cos(angle)) + abs(depth * sin(angle)),
        abs(width * sin(angle)) + abs(depth * cos(angle)),
    )


def source_yaw(view: View) -> float:
    """World yaw applied to scene objects for this view."""
    return view.yaw_deg if view.source_yaw_deg is None else view.source_yaw_deg


def same_source(views) -> list[tuple[View, ...]]:
    """`views` grouped where the prepared source scene is one and the same: variant, yaw and plane
    alignment all equal. Each keeps its own `yaw_deg`, which turns the footprint, not the source."""
    groups: dict[tuple, list[View]] = {}
    for view in views:
        key = (view.source_variant, source_yaw(view), tuple(view.source_plane_scale),
               tuple(view.source_plane_offset))
        groups.setdefault(key, []).append(view)
    return [tuple(group) for group in groups.values()]


def source_plane_affine(view: View) -> tuple[tuple[float, float, float], ...]:
    """Homogeneous source-XY affine, before the view's source yaw."""
    sx, sy = view.source_plane_scale
    ox, oy = view.source_plane_offset
    return ((sx, 0.0, ox), (0.0, sy, oy), (0.0, 0.0, 1.0))


def oriented_source_plane_affine(
    view: View,
) -> tuple[tuple[float, float, float], ...]:
    """Final XY affine, proving the contract order is yaw @ offset @ scale."""
    sx, sy = view.source_plane_scale
    ox, oy = view.source_plane_offset
    angle = radians(source_yaw(view))
    c, s = cos(angle), sin(angle)
    return (
        (c * sx, -s * sy, c * ox - s * oy),
        (s * sx, c * sy, s * ox + c * oy),
        (0.0, 0.0, 1.0),
    )

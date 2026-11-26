"""Ironwork: grates, straps, bands, rivets, hinges.

Sooted iron is the dark value that makes warm stone read. Use it sparingly and *purposefully* -- a band that wraps a building
while holding nothing reads as a strap around nothing and was a real mistake on
a stone igniter. Every piece of iron should be doing a job you can name.

Each helper takes `tag=(material, form)` and tags what it builds (`tags`). The
construction check holds every strap and band to two non-fastener solids it touches.
"""

from __future__ import annotations

from math import cos, sin, tau

from .. import bm
from . import tags


def grate(x0: float, x1: float, y: float, z: float, h: float, *, bars: int = 5,
          bar_w: float = 0.024, depth: float = 0.04, round: float = 0.007,
          name="GrateBar", collection=None, tag=None):
    """Vertical bars across an opening."""
    out = []
    span = x1 - x0
    for i in range(bars):
        bx = x0 + span * (i + 0.5) / bars
        out.append(bm.brick(bar_w, depth, h, centre=(bx, y, z), round=round,
                            name=f"{name}{i}", collection=collection))
    return tags.write(out, tag, role="bar", dims={"bar_w": bar_w})


def strap(length: float, *, centre, yaw: float = 0.0, w: float | None = None,
          t: float | None = None, round: float = 0.008, name="Strap",
          collection=None, tag=None):
    """A flat iron strap. Give it something to hold: two solids, or the check fails it."""
    w = tags.size(tag, "strap_w", w, 0.055)
    t = tags.size(tag, "strap_t", t, 0.028)
    ob = bm.box(length, w, t, centre=centre, name=name, collection=collection,
                bevel=round, bevel_segments=2, bevel_profile=0.7, yaw=yaw)
    return tags.write([ob], tag, role="strap", dims={"strap_w": w, "strap_t": t})[0]


def band(radius: float, z: float, *, h: float | None = None, t: float | None = None,
         segments: int = 40, name="Band", collection=None, tag=None):
    """A hoop round a round thing -- a flue, a barrel, a vessel."""
    h = tags.size(tag, "band_h", h, 0.055)
    t = tags.size(tag, "band_t", t, 0.03)
    ob = bm.tube(radius + t, radius, h, z=z, segments=segments, name=name,
                 collection=collection)
    return tags.write([ob], tag, role="band",
                      dims={"band_h": h, "band_t": t, "host_r": radius})[0]


def bolt_ring(radius: float, z: float, *, count: int | None = None, r: float | None = None,
              h: float = 0.014, name="Bolt", collection=None, tag=None,
              host_r: float | None = None):
    """Bolt heads round a flange or band, one group named `name`.

    `host_r` is the radius of the pipe or vessel the flange belongs to; the cast-iron
    rules size the ring from it (8 bolts under r 0.12, else 12)."""
    dims = {"host_r": host_r}
    count = int(tags.size(tag, "bolt_count", count, 8, dims=dims))
    r = tags.size(tag, "bolt_r", r, 0.022)
    tags.enforce_group(name, tag, "bolt", count, dims=dims)
    out = []
    for i in range(count):
        a = tau * i / count
        out.append(bm.rivet(r, h, at=(radius * cos(a), radius * sin(a), z),
                            name=f"{name}{i}", collection=collection))
    return tags.write(out, tag, role="fastener", kind="bolt", group=name,
                      dims={"bolt_r": r, "bolt_h": h, "host_r": host_r})


def hinge(at, *, length: float = 0.22, w: float = 0.05, t: float = 0.025,
          yaw: float = 0.0, name="Hinge", collection=None, tag=None):
    """A strap hinge -- reads as "this opens" at very small sizes."""
    x, y, z = at
    plate = bm.box(length, w, t, centre=(x, y, z), name=name,
                   collection=collection, bevel=0.008, bevel_segments=2,
                   bevel_profile=0.7, yaw=yaw)
    return tags.write([plate], tag, role="hinge", dims={"hinge_w": w, "hinge_t": t})[0]

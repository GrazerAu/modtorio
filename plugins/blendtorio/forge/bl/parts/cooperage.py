"""Coopered vessels: bulged barrels, staves, hoops.

Written after a barrel built out of `masonry.brick_ring` was rejected on sight.
Ring masonry and cooperage look superficially alike -- wedge units laid round a
circle -- and are opposite in every detail that reads:

| | dry-laid masonry | a barrel |
|---|---|---|
| unit height | varies, that is the charm | **identical**, they are sawn together |
| radial reach | varies, blocks sit proud | **flush**, or it leaks |
| profile | straight wall | **bulged** at the bilge |
| joint | a mortar V-groove | a hairline, driven tight by the hoops |

Using the masonry generator gave staves of five different heights sitting proud
of each other by random amounts on a perfectly straight cylinder, which reads
as a Jenga tower rather than a barrel.

The bilge is the load-bearing detail. A barrel bulges so it can be rolled and
so the hoops can be driven down the taper to tighten it; a straight-sided tub
is a *tub*, and reads as one.
"""

from __future__ import annotations

from math import cos, pi, sin, tau

import bmesh

from .. import bm as _bm
from . import tags
from ...gear import meshing_phase, meshing_phase_from  # noqa: F401  builds call cooperage.meshing_phase

STAVE = ("timber", "stave")
"""The construction an iron hoop serves: its sizes are the coopered vessel's rules."""


def bilge(t: float, bulge: float = 0.15) -> float:
    """Radius multiplier at height fraction `t`, 1.0 at the bilge.

    Parabolic: widest at mid-height, narrowing to `1 - bulge` at both heads.
    Real barrels run a head diameter around 0.85 of the bilge, so the default
    is not stylisation.
    """
    return 1.0 - bulge * (2.0 * t - 1.0) ** 2


def stave(*, angle: float, r_bilge: float, z0: float, height: float,
          thickness: float, count: int, bulge: float = 0.15,
          joint: float | None = None, levels: int = 9, seed: int = 0,
          reach: float = 0.0035, name="Stave", collection=None, tag=None):
    """One stave: a wedge in section, curved along its length.

    Sides are **radial**, so neighbours meet face to face at every height --
    that is what a wedge is for, and it is why the joint can be a hairline
    rather than a gap. Width is not a per-stave variable; only a hair of
    radial reach is, so the barrel is not machine-perfect without being loose.
    """
    joint = tags.size(tag, "stave_joint", joint, 0.0035)
    step = tau / count
    half = step / 2.0 - joint / max(r_bilge, 1e-6) / 2.0
    off = (_bm._hash(seed, 5.0) - 0.5) * 2.0 * reach

    mesh = bmesh.new()
    rings = []
    for i in range(levels):
        t = i / (levels - 1)
        r_mid = r_bilge * bilge(t, bulge) + off
        z = z0 + height * t
        # Ease the thickness off at the heads so the ends are chamfered rather
        # than cut square -- a square-ended stave catches the key as a hard
        # bright line all the way round the rim.
        th = thickness * (0.72 + 0.28 * min(1.0, 3.2 * min(t, 1.0 - t)))
        ri, ro = r_mid - th / 2.0, r_mid + th / 2.0
        quad = []
        for r, a in ((ri, -half), (ri, half), (ro, half), (ro, -half)):
            aa = angle + a
            quad.append(mesh.verts.new((r * cos(aa), r * sin(aa), z)))
        rings.append(quad)

    for lo, hi in zip(rings, rings[1:]):
        for k in range(4):
            j = (k + 1) % 4
            mesh.faces.new((lo[k], lo[j], hi[j], hi[k]))
    mesh.faces.new(list(reversed(rings[0])))
    mesh.faces.new(rings[-1])
    mesh.normal_update()
    bmesh.ops.recalc_face_normals(mesh, faces=mesh.faces)
    ob = _bm.emit(mesh, name, collection)
    return tags.write([ob], tag, role="stave", dims={"stave_joint": joint})[0]


def jacket(*, r_bilge: float, z0: float, height: float, thickness: float,
           count: int = 30, bulge: float = 0.15, joint: float | None = None,
           seed0: int = 0, reach: float = 0.0035, name="Stave",
           collection=None, tag=None):
    """A full ring of staves, every one the same height."""
    return [
        stave(angle=tau * i / count, r_bilge=r_bilge, z0=z0, height=height,
              thickness=thickness, count=count, bulge=bulge, joint=joint,
              seed=seed0 + i * 13, reach=reach, name=f"{name}{i}",
              collection=collection, tag=tag)
        for i in range(count)
    ]


def hoop(*, r_bilge: float, z0: float, height: float, at: float,
         width: float | None = None, thickness: float | None = None, bulge: float = 0.15,
         over: float = 0.010, segments: int = 72, name="Hoop",
         collection=None, tag=None):
    """A hoop sitting on the bilge curve at height fraction `at`.

    Follows the barrel rather than being a cylinder around it -- a straight
    hoop on a bulged barrel either floats off the heads or cuts into the
    bilge, and both read as a mistake even at game size.

    `tag` is the hoop's own iron, `("iron-pale", "plate")` say; its sizes are the
    coopered vessel's rules (`STAVE`).
    """
    width = tags.size(tag, "hoop_w", width, 0.075, host=STAVE)
    thickness = tags.size(tag, "hoop_t", thickness, 0.028, host=STAVE)
    z = z0 + height * at
    r = r_bilge * bilge(at, bulge) + over
    mesh = bmesh.new()
    rings = []
    for zz, rr in ((z - width / 2, r), (z + width / 2, r),
                   (z + width / 2, r + thickness), (z - width / 2, r + thickness)):
        rings.append([
            mesh.verts.new((rr * cos(tau * i / segments),
                            rr * sin(tau * i / segments), zz))
            for i in range(segments)
        ])
    for lo, hi in zip(rings, rings[1:] + rings[:1]):
        for i in range(segments):
            j = (i + 1) % segments
            mesh.faces.new((lo[i], lo[j], hi[j], hi[i]))
    mesh.normal_update()
    bmesh.ops.recalc_face_normals(mesh, faces=mesh.faces)
    ob = _bm.emit(mesh, name, collection)
    return tags.write([ob], tag, role="hoop", host=STAVE,
                      dims={"hoop_w": width, "hoop_t": thickness, "host_r": r_bilge})[0]


def shell(*, r_bilge: float, z0: float, height: float, bulge: float = 0.15,
          inset: float = 0.0, levels: int = 11, segments: int = 64,
          close_bottom: bool = True, name="Shell", collection=None, tag=None):
    """A smooth surface on the same bilge curve -- the iron shell or lining."""
    profile = []
    if close_bottom:
        profile.append((0.0, z0))
    for i in range(levels):
        t = i / (levels - 1)
        profile.append((r_bilge * bilge(t, bulge) - inset, z0 + height * t))
    ob = _bm.revolve(profile, segments=segments, name=name,
                     collection=collection, close_bottom=close_bottom,
                     close_top=False)
    return tags.write([ob], tag, role="vessel", dims={"host_r": r_bilge})[0]


def local_angle(dx: float, dz: float) -> float:
    """World XZ direction -> local angle for a gear stood on `rotation_euler.x = -pi/2`."""
    from math import atan2

    return atan2(-dz, dx)

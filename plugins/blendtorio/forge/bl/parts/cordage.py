"""Cordage: lashings, frapping turns, and coils of rope.

Rope is a **detachable object** in the sense `skills/forge-model/SKILL.md` uses the word --
a lashing round a joint reads no datum of the building it binds, and a coil on a
floor reads nothing at all but where it was put down. It therefore lives here
rather than inline, and it lives here from the first use rather than the second.
That rule was written *because of* this module: the coil had been authored four
independent times, in three builds and one baked source .blend, before anyone noticed, and the fourth author shipped a single smooth torus loop.

**The one thing that makes rope read: repeated turns.** Not the lay -- a cord in
this corpus is 2-4 shipped px across and its twist is sub-pixel, which is why
`mat.reed_rope` deliberately does not model a helical lay. What survives
downsampling is the *ridge between one turn and the next*, because that is a
value step at the object's own outline. The noria sprite is the evidence: every
rope on that wheel reads at ship size, and every one of them carries stacked
turns. A single loop of the same radius, same material and same lighting reads
as a hoop -- a ring of *something*, with no information that it is rope.

**But the resolvable feature is the BAND, not the single ridge**, and getting
that backwards produces an assert nothing can pass. Measured 2026-08-15 against
a timber post whose lashings demonstrably read in its turntable: at
`rope_r = 0.015` and `PITCH_RATIO = 1.8` one turn-to-turn pitch is **0.86
shipped px** -- well under the frequency ceiling. What clears it is the lashing
as a whole, `turns * pitch` = 2.5 x 0.027 = **2.16 px** of cord-coloured band
across the timber. So:

* `band_ok(turns, rope_r)` is the gate a build asserts, and it is about the
  whole binding.
* The individual ridges are *expected* to be sub-pixel (0.6-1.7 px across the
  corpus) and are still worth having. They are not counted, they are what stops
  the band having one flat specular top -- a smooth sleeve of identical width
  catches the key as a single highlight, and stacked turns break it into a
  chewed edge. That is a texture argument, not a silhouette one, and it is the
  honest reason the noria's ropes look like rope.

Two turns remains the minimum, because one loop has no band at all.
"""

from __future__ import annotations

from math import cos, sin, tau

# `bm` is imported INSIDE the geometry functions, not here, so `pitch_ok` stays
# reachable from system Python -- the same split `masonry` keeps, and for the
# same reason: the arithmetic is what a build asserts against, and a test of it
# must not need a GPU.

# The shipped ruler. A feature a read depends on must clear 2 of these.
_TILE_PX = 32.0
_PX = 1.0 / _TILE_PX

# The pitch that made the overseer's post's lashings read, as a multiple of the
# rope radius. Turns touch at 2.0; 1.8 beds them into each other slightly, which
# is what a hauled-tight lashing does and what puts a ridge on the outline.
PITCH_RATIO = 1.8

# How far `coil_path` breathes its spiral radius, so a flaked coil is not a
# machined spiral. Named because `coil_envelope` has to know it -- an unnamed
# 0.035 inside the path function is a number a caller cannot ask about, and a
# clearance test that guesses `r_outer` understates the coil by this plus a
# whole rope section.
COIL_WOBBLE = 0.035


def built_turns(turns: float, per: int = 16) -> float:
    """The turns `lash_rings` actually BUILDS, which is not what it was asked.

    The helix is sampled at `per` rings per turn and the loop runs
    `int(turns * per) + 1` rings, so a fractional request is truncated to the
    ring grid: 2.32 turns at per = 16 builds 2.3125. The gate has to measure
    what the mesh has, or a band can pass at a width the geometry never reaches
    -- `band_px(2.32, 0.015)` reports 2.004 px for a band that lands at 1.998.
    Every current call site is a whole or half turn, where this is the identity,
    which is exactly why the discrepancy was invisible.
    """
    return int(turns * per) / float(per)


def lash_envelope(wrap_r, rope_r: float = 0.015, *, turns: float = 2.5,
                  cross: bool = True, jitter: float = 0.05,
                  per: int = 16) -> tuple[float, float]:
    """`(plan_radius, half_axial)` a lashing actually occupies, worst case.

    **The library owns this, not the caller.** A build that needs to know how
    much room its cord takes -- for a clearance test, a frame envelope, a
    neighbouring part -- otherwise re-derives it from constants that live in
    here, and `jitter`, `PITCH_RATIO` and the frapping turn's own 2.2 and 0.4
    offsets are exactly the kind of internal that drifts silently once two files
    know it. An independent review found a clearance test using the bare
    `wrap_r` and missing the rope section, the 5% jitter and the frapping turn.

    Measured from the lashing's centre: `plan_radius` perpendicular to the
    member, `half_axial` along it.
    """
    ra, rb = _radii(wrap_r)
    pitch = rope_r * PITCH_RATIO
    plan = max(ra, rb) * (1.0 + jitter) + rope_r
    axial = built_turns(turns, per) / 2.0 * pitch + rope_r
    if cross:
        # The frapping loop stands in the axis/radial plane, so it reaches
        # FURTHER along the member than the wraps do and less far around.
        plan = max(plan, rb + 0.4 * rope_r + 0.9 * rope_r)
        axial = max(axial, turns / 2.0 * pitch + 2.2 * rope_r + 0.9 * rope_r)
    return plan, axial


def coil_envelope(r_outer: float, rope_r: float = 0.014,
                  rise: float = 0.35) -> tuple[float, float]:
    """`(plan_radius, height_above_centre)` a flaked coil actually occupies.

    Here for the reason `lash_envelope` is: `coil_path`'s 3.5% wobble and its
    `rise` are internals, and a caller that guesses `r_outer` understates the
    plan radius by a whole rope section plus the wobble.
    """
    return r_outer * (1.0 + COIL_WOBBLE) + rope_r, rise * 2.0 * rope_r + rope_r


def foreshorten(axis, projection=None) -> float:
    """How much of an axial length survives the camera, as a fraction.

    A lashing's band lies ALONG the member it binds, so its shipped width is
    the axial span *as projected*, and the projection is not isotropic:
    `contract.Projection.project` is `u = x`, `v = y*cos(tilt) + z*sin(tilt)`.
    At the corpus's 45 degrees a band round a horizontal x-axis member keeps its
    full length, while one round a vertical post keeps **0.707 of it** -- so a
    vertical lashing measured by span alone is over-reported by 41%.

    `None` means "do not foreshorten", and that is the OPTIMISTIC reading: it
    measures the band as if it faced the camera square.

    **Pass the build's own `projection` if it is not at the corpus tilt.** The
    default is `Projection()`'s 45 degrees, where the z factor is 0.707; at a
    30-degree tilt it would be 0.5, and defaulting silently would over-report a
    vertical band by 41% on exactly the build that had changed the rig.
    """
    if axis is None:
        return 1.0
    from ...contract import Projection

    x, y, z = (float(v) for v in axis)
    n = (x * x + y * y + z * z) ** 0.5
    if n < 1e-9:
        return 1.0
    p = projection if projection is not None else Projection()
    du, dv = p.project(x / n, y / n, z / n)
    return (du * du + dv * dv) ** 0.5


def band_px(turns: float, rope_r: float, ratio: float = PITCH_RATIO,
            *, per: int = 16, axis=None, projection=None) -> float:
    """How wide the whole lashing lands, in shipped pixels.

    `built_turns(turns) * rope_r * ratio`, at 32 px/tile, times `foreshorten`.
    This is the number that has to clear the frequency ceiling -- see the module
    docstring for why it is this and not the turn-to-turn pitch.

    **Pass `axis` when the member is not horizontal-x.** Omitting it measures
    the band square to the camera, which is the best case rather than the
    shipped one.
    """
    return (built_turns(turns, per) * rope_r * ratio * _TILE_PX
            * foreshorten(axis, projection))


def band_ok(turns: float, rope_r: float, ratio: float = PITCH_RATIO,
            *, per: int = 16, axis=None, projection=None) -> bool:
    """Does the binding as a whole survive the downsample? Assert this.

    A build states it at its own rope constants rather than discovering a
    smeared grey smudge in a contact sheet. A lashing shipped at 2.16 px
    reads; below ~2 px a lashing is a dirty mark on a beam.

    **This is a per-call-site gate, not a per-build one.** Asserting it once
    against a build's default turn count proves nothing about the call that
    passes fewer -- a build that asserts 2.5 turns and then ships
    `LashGate` at 2.0, which is 1.73 px. Assert it where the numbers are, or
    assert it in a loop over them.
    """
    return band_px(turns, rope_r, ratio, per=per, axis=axis,
                   projection=projection) >= 2.0


def ellipse_normal(ra: float, rb: float, ang: float) -> tuple[float, float]:
    """The OUTWARD normal of `(ra*cos, rb*sin)` at `ang`, unit length.

    Pure arithmetic and public so it can be tested without Blender, because the
    bug it fixes was invisible in every render the corpus has: for
    `p(t) = (ra*cos t, rb*sin t)` the tangent is `(-ra*sin t, rb*cos t)` and the
    normal therefore goes as `(rb*cos t, ra*sin t)` -- **not** as the radius
    vector `p(t)` itself. On a circle the two are identical, and every caller in
    the corpus passes a circle, so using the radius shipped correct geometry
    while being wrong. On a 4:1 ellipse they are **61.9 degrees** apart at the
    diagonal, which skews the rope's section into its own path.
    """
    nb, nc = rb * cos(ang), ra * sin(ang)
    n = (nb * nb + nc * nc) ** 0.5
    if n < 1e-12:
        return 1.0, 0.0
    return nb / n, nc / n


def _frame(axis):
    """An orthonormal `(a, b, c)` with `a` along `axis`, stable near vertical."""
    import mathutils

    a = mathutils.Vector(axis).normalized()
    up = mathutils.Vector((0.0, 0.0, 1.0))
    if abs(a.dot(up)) > 0.9:
        up = mathutils.Vector((1.0, 0.0, 0.0))
    b = a.cross(up).normalized()
    return a, b, a.cross(b).normalized()


def _radii(wrap_r):
    """`wrap_r` is a circle radius or an `(a, b)` ellipse."""
    if isinstance(wrap_r, (tuple, list)):
        return float(wrap_r[0]), float(wrap_r[1])
    return float(wrap_r), float(wrap_r)


def lash(centre, axis, wrap_r, *, turns: float = 2.5, rope_r: float | None = None,
         seed: int = 0, cross: bool = True, per: int = 16, sides: int = 8,
         jitter: float = 0.05, name="Lash", collection=None, tag=None):
    """A rope lashing: stacked helical turns, plus one crossing turn over them.

    The t1 tier's substitute for a metal fastening, and the thing that says a
    joint is *bound* rather than glued. Promoted out of a timber post build,
    where it binds every post head, brace foot and rail corner, unchanged in
    its proven numbers.

    Three details, each load-bearing rather than decorative:

    * **`wrap_r` is set slightly UNDER the bound member's surface radius**, so
      the rope beds into it. That is the whole bedding mechanism -- no boolean,
      no shrinkwrap. A lashing sitting exactly on the surface reads as a decal
      and one sitting proud reads as a bracelet.
    * **The crossing turn** (`cross`) is the frapping: a loop at right angles to
      the wraps, drawn over them. Real lashings have one because it is what
      tightens the wraps, and it is the detail that stops a binding reading as a
      machined collar. It is a separate object, returned second.
    * **`jitter`** breathes the wrap radius by 5% along the helix. Sixteen
      identical lashings on one building read as manufactured hardware.

    `wrap_r` may be an `(a, b)` ellipse, for binding something that is not round
    -- a bound bundle, a squared-off roll. Returns `[wraps]` or
    `[wraps, frapping]`; neither object is materialled or placed in a collection
    beyond `collection`.

    **A caller that needs ONE object, or its own UVs, wants `lash_rings`**: an
    object per lashing is right for a building with twelve of them on twelve
    joints, and wrong for a boat that has to hand every cord on it to one
    `loft_shells` with a `uv_scale`. Only `loft_shells` writes sweep UVs, so a
    material built with `mat.pbr_uv` cannot be worn by what this function
    emits.

    `tag` is `("rope-cord", "lashing")` or `("reed", "lashing")`. Under active
    construction rules a binding whose band lands under 2 shipped px (`band_ok`) is
    refused before anything is built (K8); with none active it is tagged, and the
    construction check reports it.
    """
    from .. import bm
    from . import tags

    rope_r = tags.size(tag, "lashing_rope_r", rope_r, 0.015)
    record = tags.record(name, tag, role="lashing", dims={
        "lashing_turns": built_turns(turns, per), "lashing_rope_r": rope_r,
        "lashing_pitch_ratio": PITCH_RATIO,
        "lashing_band_px": band_px(turns, rope_r, per=per)})
    tags.enforce(record)
    out = []
    groups = lash_rings(centre, axis, wrap_r, turns=turns, rope_r=rope_r,
                        seed=seed, cross=cross, per=per, sides=sides,
                        jitter=jitter)
    for suffix, rings in zip(("", "X"), groups):
        ob = bm.loft_rings(rings, closed=True, caps=True,
                           name=f"{name}{suffix}", collection=collection)
        bm.shade_auto(ob, 60.0)
        out.append(ob)
    return tags.write(out, tag, role="lashing", dims=record["dims"])


def lash_rings(centre, axis, wrap_r, *, turns: float = 2.5,
               rope_r: float = 0.015, seed: int = 0, cross: bool = True,
               per: int = 16, sides: int = 8, jitter: float = 0.05):
    """`lash`'s geometry as ring groups, for `bm.loft_shells`.

    Returns `[wraps]` or `[wraps, frapping]`, each a list of rings. Extracted
    from `lash` rather than copied, for the reason `bm.transport_frames` gives:
    a build that must land its cord in one mesh cannot call the object-emitting
    form at all, and a build-local reimplementation is the copy that drifts.
    """
    import mathutils

    a, b, c = _frame(axis)
    ctr = mathutils.Vector(centre)
    ra, rb = _radii(wrap_r)
    pitch = rope_r * PITCH_RATIO
    out = []

    rings = []
    for i in range(int(turns * per) + 1):
        t = i / per
        ang = tau * t
        jr = 1.0 + jitter * sin(3.1 * t + seed * 1.7)
        radial = b * (ra * cos(ang)) + c * (rb * sin(ang))
        # The section stands in the plane of the axis and the OUTWARD normal, so
        # the rope keeps a round section however eccentric the wrap path is.
        #
        # **The outward normal of an ellipse is NOT its radius vector** --
        # `ellipse_normal` owns that arithmetic and says why.
        nb, nc = ellipse_normal(ra, rb, ang)
        outward = b * nb + c * nc
        cpt = ctr + a * ((t - turns / 2.0) * pitch) + radial * jr
        rings.append([tuple(cpt + a * (rope_r * cos(u))
                            + outward * (rope_r * sin(u)))
                      for u in (tau * k / sides for k in range(sides))])
    out.append(rings)

    if cross:
        # One crossing turn: an elliptical loop over the wraps, standing in the
        # plane of the member axis and ONE radial direction.
        along = turns / 2.0 * pitch + 2.2 * rope_r
        rc = rb + 0.4 * rope_r
        rings2 = []
        for i in range(per + 1):
            ang = tau * i / per
            cpt = ctr + a * (along * cos(ang)) + c * (rc * sin(ang))
            rings2.append([tuple(cpt + a * (rope_r * 0.9 * cos(u))
                                 + b * (rope_r * 0.9 * sin(u)))
                           for u in (tau * k / sides for k in range(sides))])
        out.append(rings2)

    return out


# -- close turns round a squared section ---------------------------------------------------------
#
# `lash` winds a circle or an ellipse, and an ellipse round a flat timber stands off its faces:
# the turns read as a bracelet, not a binding (a quarry lever's doubled beam). A close-turn lashing
# winds a superellipse instead, a rounded rectangle hugging the member's four faces with only its
# corners rounded. Promoted from a windmill-blown smelting furnace's tower frame (its `wrap`,
# `ring` and `sweep_bm`) on its second consumer, the quarry lever's beam lashings (`wrap_path`):
# p 8 at 28 points a turn, the path 0.7 of a rope radius off each face, six sides to the rope and
# its `Grain` UV are theirs. The pitch defaults to `lash`'s ratio, `PITCH_RATIO` rope radii (0.0252
# at the furnace's 0.014 rope, where it passed 0.025); pass `pitch` for the furnace's own.

CLOSE_P = 8.0
"""The superellipse exponent: 2 is an ellipse, 8 a rectangle with its corners rounded over about a
sixth of each side."""
CLOSE_BED = 0.7
"""How far the path's centre line stands off each face, as a multiple of the rope radius: the rope
beds 0.3 of its radius into the timber, as a hauled-tight lashing does."""


def _unit(v):
    x, y, z = (float(c) for c in v)
    n = (x * x + y * y + z * z) ** 0.5
    if n < 1e-12:
        raise ValueError(f"a close-turn lashing needs a direction, not {v!r}")
    return (x / n, y / n, z / n)


def _close_frame(axis, across):
    """`(a, e1, e2)`: `a` along the member, `e1` the `across` direction made square to it, and
    `e2 = a x e1`."""
    a = _unit(axis)
    c = tuple(float(x) for x in across)
    d = sum(p * q for p, q in zip(c, a))
    e1 = _unit(tuple(p - d * q for p, q in zip(c, a)))
    e2 = (a[1] * e1[2] - a[2] * e1[1], a[2] * e1[0] - a[0] * e1[2], a[0] * e1[1] - a[1] * e1[0])
    return a, e1, e2


def _superellipse(th: float, h1: float, h2: float, p: float) -> tuple[float, float]:
    """The section's point at angle `th`: `(u, v)` along `e1` and `e2`."""
    ct, st = cos(th), sin(th)
    u = h1 * abs(ct) ** (2.0 / p) * (1.0 if ct >= 0.0 else -1.0)
    v = h2 * abs(st) ** (2.0 / p) * (1.0 if st >= 0.0 else -1.0)
    return u, v


def close_wrap_path(centre, axis, across, half, *, turns: float = 5.0, rope_r: float = 0.014,
                    pitch: float | None = None, per: int = 28, p: float = CLOSE_P,
                    shift: float = 0.0) -> list[tuple[float, float, float]]:
    """A close-turn lashing's centre line: `turns` turns round a squared member, as points.

    The member runs along `axis` through `centre`; `half` is `(h1, h2)`, its half sizes along
    `across` (made square to `axis`) and the other way. The path is a superellipse of exponent `p`
    standing `CLOSE_BED * rope_r` off each face, advancing `pitch` along the axis a turn (default
    `rope_r * PITCH_RATIO`, `lash`'s) and centred on `centre` along it; `shift` moves the section's
    centre along `across`, for a wrap round two members side by side (a leg and the tie against
    its face). `per` points a turn; the path runs `int(turns * per) + 1` points.

    Pure arithmetic: a clearance test or a layout reads the path in system Python."""
    a, e1, e2 = _close_frame(axis, across)
    h1, h2 = half
    pitch = rope_r * PITCH_RATIO if pitch is None else pitch
    bed = rope_r * CLOSE_BED
    c = tuple(float(x) for x in centre)
    start = tuple(c[k] + e1[k] * shift - a[k] * (pitch * turns / 2.0) for k in range(3))
    out = []
    for i in range(int(turns * per) + 1):
        th = tau * i / per
        u, v = _superellipse(th, h1 + bed, h2 + bed, p)
        t = pitch * th / tau
        out.append(tuple(start[k] + a[k] * t + e1[k] * u + e2[k] * v for k in range(3)))
    return out


def close_ring_path(centre, axis, across, half, *, rope_r: float = 0.014, per: int = 28,
                    p: float = CLOSE_P) -> list[tuple[float, float, float]]:
    """One closed turn round a squared member, as `per` points (the first not repeated): a collar,
    a turn round a split bearing block, a rope eye round a beam. Arguments as `close_wrap_path`."""
    a, e1, e2 = _close_frame(axis, across)
    h1, h2 = half
    bed = rope_r * CLOSE_BED
    c = tuple(float(x) for x in centre)
    out = []
    for i in range(per):
        u, v = _superellipse(tau * i / per, h1 + bed, h2 + bed, p)
        out.append(tuple(c[k] + e1[k] * u + e2[k] * v for k in range(3)))
    return out


def close_lash_envelope(half, rope_r: float = 0.014, *, turns: float = 5.0,
                        pitch: float | None = None, per: int = 28) -> tuple[float, float, float]:
    """`(half_across, half_other, half_axial)` a close-turn wrap occupies, measured from its
    centre: the rope's outer surface, for a clearance test, as `lash_envelope` gives a round one.
    A `shift` moves the first of these along `across`."""
    pitch = rope_r * PITCH_RATIO if pitch is None else pitch
    out = rope_r * (CLOSE_BED + 1.0)
    return half[0] + out, half[1] + out, built_turns(turns, per) * pitch / 2.0 + rope_r


def _close_turns(closed: bool, turns, pitch, shift) -> float:
    """The wrap's turn count, refusing the wrap's arguments on a closed turn, which ignores them."""
    if closed:
        given = [k for k, v in (("turns", turns), ("pitch", pitch), ("shift", shift)) if v]
        if given:
            raise ValueError(f"a closed turn is one turn square to the member, centred on it: "
                             f"it takes no {', '.join(given)}")
        return 1.0
    return 5.0 if turns is None else turns


def close_lash_rings(centre, axis, across, half, *, turns: float | None = None, rope_r: float = 0.014,
                     pitch: float | None = None, per: int = 28, p: float = CLOSE_P,
                     shift: float = 0.0, sides: int = 6, closed: bool = False):
    """A close-turn lashing's rope as one ring group for `bm.loft_shells`: a section of `sides`
    points round each point of `close_wrap_path` (or of `close_ring_path` when `closed`), swept on
    `bm.transport_frames` as the furnace's rope was. `turns` defaults to 5; a closed turn takes no
    `turns`, `pitch` or `shift` (`ValueError`). A closed turn repeats its first ring at the end, so
    its loft meets itself; loft it without caps. Needs mathutils."""
    from .. import bm

    turns = _close_turns(closed, turns, pitch, shift)
    if closed:
        pts = close_ring_path(centre, axis, across, half, rope_r=rope_r, per=per, p=p)
        pts = pts + pts[:1]
    else:
        pts = close_wrap_path(centre, axis, across, half, turns=turns, rope_r=rope_r,
                              pitch=pitch, per=per, p=p, shift=shift)
    frames = bm.transport_frames(pts)
    if closed:
        # the loop's own frame at the seam: the first ring is laid again where it closes
        frames[-1] = frames[0]
    rings = []
    for q, (fu, fv) in zip(pts, frames):
        rings.append([tuple(q[k] + (fu[k] * cos(tau * j / sides) + fv[k] * sin(tau * j / sides)) * rope_r
                            for k in range(3)) for j in range(sides)])
    return rings


def close_lash_record(name, tag=None, *, turns: float | None = None, rope_r: float = 0.014,
                      pitch: float | None = None, per: int = 28, shift: float = 0.0,
                      closed: bool = False) -> dict:
    """`close_lash`'s part record, no bpy. Wrapped turns are a `lashing`, as `lash`'s, with the
    turns built and the band they lay down (`lashing_band_px` at this pitch), so active
    construction rules refuse a band under 2 shipped px. A closed turn is a `collar`, a single
    turn round the member (a collar, an eye, a turn round a split block) with only its rope's
    radius (`collar_rope_r`): the lashing's least turns and band do not apply to it."""
    from . import tags

    n_turns = _close_turns(closed, turns, pitch, shift)
    if closed:
        return tags.record(name, tag, role="collar", dims={"collar_rope_r": rope_r})
    pitch = rope_r * PITCH_RATIO if pitch is None else pitch
    n_turns = built_turns(n_turns, per)
    ratio = pitch / rope_r
    return tags.record(name, tag, role="lashing", dims={
        "lashing_turns": n_turns, "lashing_rope_r": rope_r, "lashing_pitch_ratio": ratio,
        "lashing_band_px": n_turns * rope_r * ratio * _TILE_PX})


def close_lash(centre, axis, across, half, *, turns: float | None = None, rope_r: float | None = None,
               pitch: float | None = None, per: int = 28, p: float = CLOSE_P, shift: float = 0.0,
               sides: int = 6, closed: bool = False, uv=(0.2, 2.0), name="Lash",
               collection=None, tag=None):
    """A close-turn lashing round a squared timber: `turns` turns (default 5) hugging its four
    faces, or one closed turn (`closed`, which takes no `turns`, `pitch` or `shift`), as one
    object.

    For a round post, a pole or a bundle, `lash`; for a flat or squared member, this. `lash`'s
    ellipse stands off a flat face by most of the rope's diameter at the face's middle, so its
    turns read as a ring hung round the timber. A superellipse at `p` 8 lies on all four faces.

    The rope is swept as the furnace swept it: `sides` points round each point of the path, a
    quad per side and step, the faces in path order. Its `Grain` UV runs `uv[0]` round the rope
    (u from 0 to `uv[0]` across the sides, unfolded) and `uv[1]` per unit of path length along
    it. A wrap's two ends are capped, the caps left at UV (0, 0); a closed turn's last step joins
    its first ring, its UV running on to the loop's length. A caller that lands every cord in one
    mesh takes `close_lash_rings` for each and hands them to one `bm.loft_shells`.

    Tagged by `close_lash_record`: wrapped turns as a `lashing` (under active construction rules a
    band under 2 shipped px is refused, as `lash`'s is), a closed turn as a `collar`."""
    import bmesh

    from .. import bm
    from . import tags

    rope_r = tags.size(tag, "lashing_rope_r", rope_r, 0.014)
    rec = close_lash_record(name, tag, turns=turns, rope_r=rope_r, pitch=pitch, per=per,
                            shift=shift, closed=closed)
    tags.enforce(rec)
    rings = close_lash_rings(centre, axis, across, half, turns=turns, rope_r=rope_r,
                             pitch=pitch, per=per, p=p, shift=shift,
                             sides=sides, closed=closed)
    if closed:
        rings = rings[:-1]                      # the seam's repeated ring: the last step joins the first
    centres = [tuple(sum(c[k] for c in ring) / sides for k in range(3)) for ring in rings]
    along = [0.0]
    steps = list(zip(centres, centres[1:] + (centres[:1] if closed else [])))
    for a, b in steps:
        along.append(along[-1] + sum((b[k] - a[k]) ** 2 for k in range(3)) ** 0.5)
    msh = bmesh.new()
    grain = msh.loops.layers.uv.new("Grain")
    verts = [[msh.verts.new(q) for q in ring] for ring in rings]
    n = len(verts)
    for k in range(len(steps)):
        ra, rb = verts[k], verts[(k + 1) % n]
        for j in range(sides):
            f = msh.faces.new((ra[j], ra[(j + 1) % sides], rb[(j + 1) % sides], rb[j]))
            for lp, (jj, kk) in zip(f.loops, ((j, k), (j + 1, k), (j + 1, k + 1), (j, k + 1))):
                lp[grain].uv = (jj / sides * uv[0], along[kk] * uv[1])
    if not closed:
        for ring in (verts[0], verts[-1][::-1]):
            msh.faces.new(ring)
    ob = bm.emit(msh, name, collection)
    bm.shade_auto(ob, 60.0)
    return tags.write([ob], tag, role=rec["role"], dims=rec["dims"])[0]


def coil(centre, *, turns: float = 3.0, r_outer: float = 0.10,
         rope_r: float = 0.014, axis="Z", rise: float = 0.35,
         seed: int = 0, per: int = 24, sides: int = 8, name="Coil",
         collection=None, tag=None):
    """A coil of rope laid down flat -- on a deck, a floor, a quay.

    **A spiral, not a torus.** The turns run inward from `r_outer`, one rope
    diameter apart, so the object carries `turns` concentric ridges across its
    own face. That is the entire read: a torus of the same size is a smooth
    doughnut, and at 6 px across a smooth doughnut is a washer. A torus yard
    coil is and is the weaker of the two -- it survives only
    because it hangs on a peg, where the silhouette does the work instead.

    `rise` lifts the far end of the spiral by that fraction of a rope diameter,
    so the coil is *flaked down* rather than machined flat, and the inner turns
    sit a little proud. Set it to 0 for a coil pressed under something.

    For a coil **hung over a peg or a rail**, use `lash` instead with the peg as
    the axis: a hank hanging in a bight is stacked turns, not a spiral.

    As with `lash`, a caller needing one object or its own UVs wants
    `coil_rings`.
    """
    from .. import bm
    from . import tags

    rings = coil_rings(centre, turns=turns, r_outer=r_outer, rope_r=rope_r,
                       axis=axis, rise=rise, seed=seed, per=per, sides=sides)
    ob = bm.loft_shells([rings], closed=True, caps=True, name=name,
                        collection=collection)
    bm.shade_auto(ob, 60.0)
    return tags.write([ob], tag, role="coil", dims={"coil_rope_r": rope_r})[0]


def coil_path(centre, *, turns: float = 3.0, r_outer: float = 0.10,
              rope_r: float = 0.014, axis="Z", rise: float = 0.35,
              seed: int = 0, per: int = 24):
    """The spiral itself: `(points, radii)`, ready for `bm.loft`.

    Split out so `coil_rings` and any caller wanting the bare path share one
    spiral. The path stops at the **eye** -- the turn whose radius has come in
    under half a rope diameter -- rather than running to zero, because a sweep
    collapsing onto its own axis is the degenerate ring the integrity gate
    reports as zero-area faces.
    """
    import mathutils

    a, b, c = _frame((0.0, 0.0, 1.0) if axis == "Z" else axis)
    ctr = mathutils.Vector(centre)
    step = 2.05 * rope_r                      # one diameter, barely clear
    steps = max(8, int(turns * per))
    pts, radii = [], []
    for i in range(steps + 1):
        t = i / per                            # turns completed
        ang = tau * t
        r = r_outer - step * t
        if r < step * 0.5:                     # the eye of the coil
            break
        wobble = 1.0 + COIL_WOBBLE * sin(5.3 * t + seed * 2.1)
        p = (ctr + b * (r * wobble * cos(ang)) + c * (r * wobble * sin(ang))
             + a * (rise * 2.0 * rope_r * (t / max(turns, 1e-6))))
        pts.append(tuple(p))
        radii.append(rope_r)
    return pts, radii


def coil_rings(centre, *, turns: float = 3.0, r_outer: float = 0.10,
               rope_r: float = 0.014, axis="Z", rise: float = 0.35,
               seed: int = 0, per: int = 24, sides: int = 8):
    """`coil`'s geometry as ONE ring group, for `bm.loft_shells`.

    Frames come from `bm.transport_frames` -- the primitive's own, not a copy --
    so the section does not twist as the spiral tightens.
    """
    from .. import bm

    pts, radii = coil_path(centre, turns=turns, r_outer=r_outer, rope_r=rope_r,
                           axis=axis, rise=rise, seed=seed, per=per)
    frames = bm.transport_frames(pts)
    rings = []
    for p, r, (u, v) in zip(pts, radii, frames):
        rings.append([(p[0] + r * (u[0] * cos(t) + v[0] * sin(t)),
                       p[1] + r * (u[1] * cos(t) + v[1] * sin(t)),
                       p[2] + r * (u[2] * cos(t) + v[2] * sin(t)))
                      for t in (tau * k / sides for k in range(sides))])
    return rings

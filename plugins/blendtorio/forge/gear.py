"""Involute spur-gear geometry. Pure Python -- no bpy, no numpy, no Pillow.

Lives beside `contract.py` and `lua.py` as a third dependency-free module so the
tooth form can be *tested* in system Python instead of being eyeballed in a
render. `forge.bl.bm.spur_gear` is a thin mesh wrapper over `outline()`.

Why this file exists
--------------------

The previous generator built an *analytic trapezoid*: a tooth whose angular
half-width was `tooth/2` of a pitch at the tip and `(tooth+0.08)/2` at the root.
That is wrong in two separate ways and both were visible.

**The teeth came out wider at the tip than at the base.** Angular width is not
width. A tooth of angular half-width `h` has a real chordal thickness of
`2*r*sin(h)`, so holding the angle roughly constant while the radius *grows*
from root to tip makes the tooth flare outward. Measured on the crusher's rolls
-- 10 teeth, module 0.0714, `tooth=0.46`:

    tip  thickness  2 * 0.500 * sin(8.28 deg) = 0.1440 tiles
    root thickness  2 * 0.339 * sin(8.82 deg) = 0.1040 tiles

38% *wider at the tip*, i.e. a dovetail. A real gear tooth is thickest at the
root, where the bending moment is, and thinnest at the tip. The fixed 8% angular
flare was nowhere near enough to cancel a 1.47x radius ratio, and no value of it
could be: the correction has to be a function of radius.

**And the pair was not conjugate**, so it could not be made to mesh by
calculation. Straight flanks do not roll on each other; they bind away from the
pitch point. That is what forced `tooth=0.26` to be found by sweeping a BVH
overlap test, and it is why the shipped clearance had to be three times what the
root-clearance formula said. An involute *is* conjugate -- that is the entire
reason the involute won in the 19th century -- so with this profile the mesh is
correct by construction and the sweep becomes a regression test rather than a
search.

The profile
-----------

Standard external involute, full-depth:

    pitch      r_p = m*N/2
    base       r_b = r_p*cos(alpha)
    tip        r_a = r_p + addendum*m          (addendum = 1.0)
    root       r_d = r_p - dedendum*m          (dedendum = 1.25, so 0.25*m
                                                of tip clearance in mesh)

Tooth half-angle at radius r, measured from the tooth centreline:

    psi(r) = psi_p + inv(alpha) - inv(alpha_r)      inv(x) = tan(x) - x
    psi_p  = pi/(2N) - backlash/(2*r_p)             alpha_r = acos(r_b/r)

`inv` grows faster than linearly, so `psi` *falls* as r rises: the tooth narrows
toward the tip, which is the whole point. At `r = r_p` it is exactly half the
circular pitch minus half the backlash, which is what makes two gears of the
same module mesh at a centre distance of `r_p1 + r_p2`.

Below the base circle the involute does not exist. The flank continues as a
radial line at the constant angle `psi(r_b)` into a **circular root fillet**
tangent to both that line and the root circle -- a real gear has a trochoid
there, cut by the hob, but at 64 px/tile a tangent arc is indistinguishable and
it is what stops the root reading as a stress-raising notch.

Undercut
--------

Below `2*addendum/sin^2(alpha)` teeth the mating tip sweeps *inside* the
involute and a real hob would undercut the flank. At 20 degrees that limit is
17.1 teeth, so a 12-tooth crusher roll cannot use 20 degrees. Two honest ways
out and both are here: raise the pressure angle (26 degrees puts the limit at
10.4) or shorten the addendum. `check_undercut` refuses the combination rather
than silently shipping teeth whose flanks interfere -- the failure it prevents
is exactly the one that was found by BVH sweep last time.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import acos, atan2, cos, hypot, pi, radians, sin, tan, tau

__all__ = ["Gear", "outline", "undercut_limit", "check_undercut", "inv"]


def inv(a: float) -> float:
    """The involute function, `tan(a) - a`. Radians."""
    return tan(a) - a


def undercut_limit(pressure_deg: float, addendum: float = 1.0) -> float:
    """Fewest teeth that can carry a full-depth flank without undercut.

    `2*addendum / sin^2(alpha)`. The interference is geometric: the mating tooth
    tip reaches inside the base circle of a gear with too few teeth, so there is
    no involute left to roll on.
    """
    s = sin(radians(pressure_deg))
    return 2.0 * addendum / (s * s)


def check_undercut(teeth: int, pressure_deg: float, addendum: float = 1.0) -> None:
    lim = undercut_limit(pressure_deg, addendum)
    if teeth < lim:
        raise ValueError(
            f"{teeth} teeth at {pressure_deg:g} deg pressure angle undercuts "
            f"(needs {lim:.1f}). Raise pressure_deg -- {_needed_alpha(teeth, addendum):.1f} "
            f"deg clears it -- or shorten the addendum."
        )


def _needed_alpha(teeth: int, addendum: float) -> float:
    from math import asin, degrees

    return degrees(asin(min(1.0, (2.0 * addendum / teeth) ** 0.5)))


# --- the two bounds that belong to the PAIR, not to either wheel -------------
# `undercut_limit` above is the rack-generation bound: it asks whether a hob can
# cut this tooth at all. It is not the bound that decides whether two particular
# wheels mesh, and mistaking one for the other is how a pair that passes every
# per-gear check still fails a face-overlap gate. Both functions below take the
# pair, and both are why: a clockwork crusher's rev. 19 sized a 5-tooth pinion
# against a 24-tooth wheel on the per-gear check alone, and the clearance gate
# reported 83 overlapping faces on the first build.


def tip_interference_limit(teeth_mate: int, teeth: int, module: float,
                           pressure_deg: float) -> float:
    """Largest tip radius the MATE may carry before its tip digs into `teeth`.

    Contact can only happen on the involute, which exists outside the base
    circle; the path of contact is the common tangent to the two base circles
    and it is `C * sin(alpha)` long each side of the pitch point. A tip circle
    reaching past the far end of it -- the interference point -- meets the other
    tooth below its base circle, where there is no involute to be conjugate
    with, and the two solids simply overlap.

        r_a(mate) <= sqrt(r_b(mate)^2 + (C * sin(alpha))^2)

    **This tightens as the OTHER wheel gets smaller**, which is the trap: a
    24-tooth wheel with a full addendum is fine against 16 teeth and interferes
    against anything under 8, without changing at all.
    """
    a = radians(pressure_deg)
    r, r_mate = module * teeth / 2.0, module * teeth_mate / 2.0
    rb_mate = r_mate * cos(a)
    return ((rb_mate ** 2 + ((r + r_mate) * sin(a)) ** 2) ** 0.5)


def contact_ratio(teeth_a: int, teeth_b: int, module: float,
                  pressure_deg: float, addendum_a: float = 1.0,
                  addendum_b: float = 1.0) -> float:
    """Tooth pairs in contact on average -- the path of contact over the base
    pitch. **Under 1.0 there are moments with no pair touching at all**, so the
    drive lets go and picks up again; that is not a gear, however good either
    tooth outline is. Shortening an addendum to clear `tip_interference_limit`
    spends this, so the two are checked together or not at all.
    """
    a = radians(pressure_deg)
    ra, rb_ = module * teeth_a / 2.0, module * teeth_b / 2.0
    ba, bb = ra * cos(a), rb_ * cos(a)
    ta, tb = ra + addendum_a * module, rb_ + addendum_b * module
    path = ((ta ** 2 - ba ** 2) ** 0.5 + (tb ** 2 - bb ** 2) ** 0.5
            - (ra + rb_) * sin(a))
    return path / (pi * module * cos(a))


# **AND A THIRD BOUND, WHICH IS THE ONE THAT ACTUALLY STOPS YOU.** Both bounds
# above are answered by raising the pressure angle -- a blunter flank clears
# interference and lets the wheel keep more addendum. What stops that is the
# ROOT: a blunt enough tooth is so wide at the root that adjacent root fillets
# overlap, and `outline` refuses to build it. The ceiling depends on the tooth
# count and on `Gear.fillet`, and it is low. At the default 0.30-module fillet a
# full-depth 24-tooth wheel stops cutting above **32 degrees** and a 16-tooth
# above 33; shortening the fillet to 0.15 buys about three degrees.
#
# So the smallest pinion a given wheel can drive is decided by all three at
# once, and the ceiling is whichever binds first. On a clockwork crusher that
# is the fillet: a 5-tooth step-up pinion reaches 1.130 base pitches at 39
# degrees and the 24-tooth wheel driving it cannot be cut past 32, so the floor
# is 6 teeth and the flywheel does not get faster. Raise `fillet` before
# concluding a tooth count is impossible -- and say which bound you hit.


def check_pair(teeth_a: int, teeth_b: int, module: float, pressure_deg: float,
               addendum_a: float = 1.0, addendum_b: float = 1.0) -> None:
    """Both pair bounds at once. Raises with the number that failed."""
    for t, tm, add in ((teeth_a, teeth_b, addendum_b),
                       (teeth_b, teeth_a, addendum_a)):
        lim = tip_interference_limit(tm, t, module, pressure_deg)
        r_tip = module * tm / 2.0 + add * module
        if r_tip > lim:
            raise ValueError(
                f"the {tm}-tooth wheel's tip at r={r_tip:.4f} reaches past the "
                f"interference point at {lim:.4f} for a {t}-tooth partner at "
                f"{pressure_deg:g} deg -- its tip digs into the other flank. "
                f"Shorten that addendum to {(lim - module * tm / 2.0) / module:.3f} "
                f"or raise the pressure angle.")
    cr = contact_ratio(teeth_a, teeth_b, module, pressure_deg,
                       addendum_a, addendum_b)
    if cr <= 1.0:
        raise ValueError(
            f"{teeth_a} into {teeth_b} at {pressure_deg:g} deg has {cr:.3f} base "
            f"pitches of contact -- under 1.0 the mesh lets go between teeth")


@dataclass(frozen=True)
class Gear:
    """Resolved dimensions of one involute spur gear.

    Everything downstream -- the mesh, the centre distance, the animation ratio
    -- reads these rather than recomputing them, so a gear cannot disagree with
    itself.
    """

    teeth: int
    module: float
    pressure_deg: float = 20.0
    addendum: float = 1.0
    dedendum: float = 1.25
    backlash: float = 0.0
    tip_land: float = 0.15          # minimum flat at the tip, in modules
    fillet: float = 0.30            # root fillet radius, in modules

    @property
    def alpha(self) -> float:
        return radians(self.pressure_deg)

    @property
    def r_pitch(self) -> float:
        return self.module * self.teeth / 2.0

    @property
    def r_base(self) -> float:
        return self.r_pitch * cos(self.alpha)

    @property
    def r_tip(self) -> float:
        """Nominal tip radius. `outline` may pull this in to keep a tip land."""
        return self.r_pitch + self.addendum * self.module

    @property
    def r_root(self) -> float:
        return self.r_pitch - self.dedendum * self.module

    @property
    def step(self) -> float:
        return tau / self.teeth

    def half_angle(self, r: float) -> float:
        """Tooth half-angle at radius `r`, from the tooth centreline.

        Below the base circle there is no involute, so the flank is radial and
        the angle holds at its base-circle value.
        """
        rr = max(r, self.r_base)
        ar = acos(min(1.0, self.r_base / rr))
        psi_p = pi / (2.0 * self.teeth) - self.backlash / (2.0 * self.r_pitch)
        return psi_p + inv(self.alpha) - inv(ar)

    def thickness(self, r: float) -> float:
        """Chordal tooth thickness at radius `r`. Falls monotonically with r."""
        return 2.0 * r * sin(self.half_angle(r))

    def check(self) -> None:
        check_undercut(self.teeth, self.pressure_deg, self.addendum)


# --------------------------------------------------------------------- profile

def _bisect(f, lo: float, hi: float, iters: int = 60) -> float:
    """Sign-change bisection. Deliberately dumb: no derivatives to get wrong."""
    flo = f(lo)
    for _ in range(iters):
        mid = (lo + hi) / 2.0
        if (f(mid) < 0.0) == (flo < 0.0):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _clamped_tip(g: Gear) -> float:
    """Tip radius, pulled in if the nominal one leaves no tip land.

    A tooth run out to a point is both a shading artifact -- two flanks meeting
    at a knife edge, so the bevel has nothing to work with -- and mechanically
    wrong, because the mating root fillet has to clear something with width.
    """
    want = g.tip_land * g.module
    if g.thickness(g.r_tip) >= want:
        return g.r_tip
    return _bisect(lambda r: g.thickness(r) - want, g.r_pitch, g.r_tip)


def _flank_point(g: Gear, r: float, side: int) -> tuple[float, float]:
    a = side * g.half_angle(r)
    return (r * cos(a), r * sin(a))


def _fillet(g: Gear, r_tip: float) -> tuple[float, float, list[tuple[float, float]]]:
    """Root fillet on the +angle flank.

    Returns `(r_tangent, arc_end_angle, arc_points)`: the radius at which the
    flank hands over to the arc, the polar angle where the arc lands on the root
    circle, and the arc itself from flank to root.

    The construction is one equation. The fillet centre must sit `rf` from the
    flank (so the arc is tangent to it) and at `r_root + rf` from the gear axis
    (so it is tangent to the root circle). Sweep the flank until both hold.
    """
    rf = g.fillet * g.module

    def tangent(r: float) -> tuple[float, float]:
        h = 1e-6
        x0, y0 = _flank_point(g, r - h, +1)
        x1, y1 = _flank_point(g, r + h, +1)
        dx, dy = x1 - x0, y1 - y0
        n = hypot(dx, dy)
        return (dx / n, dy / n)

    def centre(r: float) -> tuple[float, float]:
        px, py = _flank_point(g, r, +1)
        tx, ty = tangent(r)
        # Normal rotated +90 from the outward tangent points into the tooth
        # space, which is where the material has been removed.
        return (px - ty * rf, py + tx * rf)

    def f(r: float) -> float:
        cx, cy = centre(r)
        return hypot(cx, cy) - (g.r_root + rf)

    # Shrink the fillet until the tangency has a solution at all. A fillet
    # larger than the flank is short is not a modelling choice, it is a bug.
    while rf > 1e-4 and not (f(g.r_root) < 0.0 < f(r_tip)):
        rf *= 0.6
    if rf <= 1e-4:
        # Degenerate: no room for a fillet. Square root, no arc.
        return (g.r_root, g.half_angle(g.r_base), [])

    r_tan = _bisect(f, g.r_root, r_tip)
    cx, cy = centre(r_tan)
    px, py = _flank_point(g, r_tan, +1)
    # Where the arc touches the root circle: straight in toward the axis.
    cn = hypot(cx, cy)
    qx, qy = cx * g.r_root / cn, cy * g.r_root / cn

    a1 = atan2(py - cy, px - cx)
    a2 = atan2(qy - cy, qx - cx)
    while a2 - a1 > pi:
        a2 -= tau
    while a2 - a1 < -pi:
        a2 += tau
    steps = 4
    arc = [
        (cx + rf * cos(a1 + (a2 - a1) * i / steps),
         cy + rf * sin(a1 + (a2 - a1) * i / steps))
        for i in range(1, steps + 1)
    ]
    return (r_tan, atan2(qy, qx), arc)


def outline(g: Gear, *, phase: float = 0.0, flank_steps: int = 7) -> list[tuple[float, float]]:
    """The gear's closed outline in the XY plane, counter-clockwise.

    Tooth *centres* land on `phase + i*step`, which is the convention
    `cooperage.meshing_phase` assumes.

    Vertex order is monotonic in polar angle, which is what lets the mesh cap be
    a one-to-one quad strip onto an inner ring instead of the integer-division
    bridge the old generator used -- that bridge dropped and doubled vertices
    wherever `int(i*seg/n)` repeated, and those degenerate faces were the
    "artifacts" on every gear in the project.
    """
    g.check()
    r_tip = _clamped_tip(g)
    r_tan, a_root, arc = _fillet(g, r_tip)

    # Radii sampled up the flank. The base circle is included explicitly: it is
    # a tangent discontinuity (radial line -> involute) and must be a vertex, or
    # the bevel and the smooth-shading threshold both land in the wrong place.
    radii = [r_tan]
    if r_tan < g.r_base < r_tip:
        radii.append(g.r_base)
    lo = max(r_tan, g.r_base)
    for i in range(1, flank_steps + 1):
        radii.append(lo + (r_tip - lo) * i / flank_steps)
    radii = sorted({round(r, 9) for r in radii})

    # One tooth, centred on angle 0, in **increasing polar angle**. That order is
    # load-bearing, not cosmetic: the mesh cap bridges this list one-to-one onto
    # an inner ring, so a non-monotonic list makes a self-crossing polygon. It is
    # also easy to get backwards -- `psi` *falls* as r rises, so walking the
    # radii outward walks the angle **down**, and the leading flank has to be
    # emitted from the tip inward.
    lead: list[tuple[float, float]] = [_flank_point(g, r, +1)
                                       for r in reversed(radii)]
    lead += arc
    trail = [(x, -y) for x, y in reversed(lead)]
    half_space = g.step / 2.0
    tooth = (
        [(g.r_root * cos(-half_space), g.r_root * sin(-half_space))]
        + trail
        + lead
    )
    assert a_root < half_space, "root fillets of adjacent teeth overlap"

    pts: list[tuple[float, float]] = []
    for i in range(g.teeth):
        a = phase + i * g.step
        ca, sa = cos(a), sin(a)
        pts += [(x * ca - y * sa, x * sa + y * ca) for x, y in tooth]
    return pts


def angles(pts) -> list[float]:
    """Unwrapped polar angles of an outline, for the monotonicity check.

    `outline` must be **non-decreasing** in angle or the mesh cap self-crosses.
    Not strictly increasing: the flank foot and the base circle sit at the same
    angle, because the flank between them is a radial line.

    The bug this exists to catch produced vertex *positions* that were all
    correct -- the 2D clearance sweep passed, because it measures point-to-segment
    distance and never looks at edges -- with an outline that crossed itself
    twice per tooth. `psi` *falls* as r rises, so walking the radii outward walks
    the angle down; emitting the leading flank in radius order reverses it.
    """
    out, prev = [], None
    for x, y in pts:
        a = atan2(y, x)
        if prev is not None:
            # Nearest representative to the previous angle -- *not* forced
            # upward, or the check would pass by construction.
            while a - prev > pi:
                a -= tau
            while a - prev < -pi:
                a += tau
        out.append(a)
        prev = a
    return out


def meshing_phase(angle_to_partner: float, teeth: int, *, driver: bool) -> float:
    """Tooth phase so a pair actually interleaves instead of colliding.

    `spur_gear` places tooth *centres* at `phase + i*step`. Two gears both left
    at the default phase of 0 each put a tooth centre at angle 0, so along the
    line of centres tooth meets tooth and the pair visibly jams -- which is
    exactly what shipped in the first kettle, with correct centre distances and
    no phases set anywhere.

    Point a tooth of the driver at its partner, and a *gap* of the driven back
    at the driver. **Each gear takes its own bearing to its partner**, so on one
    pair the driven gear's `b` is the driver's `a` turned by `pi`:

        driver:  phase = a
        driven:  phase = b + pi - pi/teeth     an even tooth count
                 phase = b + pi                an odd tooth count

    An even wheel looks the same turned by `pi`, so half a step off `b + pi` is
    half a step off `b`. An odd wheel has a gap opposite each tooth, so a tooth
    at `b + pi` already puts the gap at `b`.

    `angle_to_partner` is measured in the gear's own local frame. For a gear
    stood vertical by `rotation_euler.x = -pi/2`, local +Y maps to world -Z, so
    a world direction (dx, dz) is local `atan2(-dz, dx)`.
    """
    if driver:
        return angle_to_partner
    phase = angle_to_partner + pi - pi / teeth
    return phase + pi / teeth if teeth % 2 else phase


def meshing_phase_from(driver_phase: float, angle_driver_to_partner: float,
                       teeth_driver: int, angle_partner_to_driver: float,
                       teeth_partner: int) -> float:
    """Phase for a gear meshing a driver whose phase is ALREADY FIXED.

    **A gear in two meshes only gets to choose its phase once.** `meshing_phase`
    above assumes the driver has a tooth pointing exactly down the line of
    centres, which is true of the pair it was phased for and false of every
    other pair it is in. Phasing the second partner with `meshing_phase` puts a
    gap where the nearest tooth is not, and the two solids overlap -- on
    a clockwork crusher's rev. 19 that was 89 faces of `DriveWheel` inside
    `FlyPinion`, on a pair whose centre distance, module and pressure angle were
    all correct.

    So measure where the driver's nearest tooth actually is:

        e   = wrap(driver_phase - angle_driver_to_partner, 2*pi/teeth_driver)
        phase = angle_partner_to_driver + pi - pi/teeth_partner
                - e * teeth_driver / teeth_partner

    with `pi/teeth_partner` more when `teeth_partner` is odd, as in
    `meshing_phase`. Each angle is that gear's own bearing to the other, so the
    two differ by `pi` when both gears turn about the same axis.

    `e` is how far the driver is from nominal, and the partner has to be turned
    back by the ratio of that -- external gears counter-rotate, which is where
    the minus sign comes from.
    """
    step = tau / teeth_driver
    e = (driver_phase - angle_driver_to_partner + step / 2.0) % step - step / 2.0
    phase = (angle_partner_to_driver + pi - pi / teeth_partner
             - e * teeth_driver / teeth_partner)
    return phase + pi / teeth_partner if teeth_partner % 2 else phase

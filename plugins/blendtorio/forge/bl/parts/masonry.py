"""Masonry: courses, corbels, domes, openings.

These optional helpers lay geometric blocks. They do not mandate individual
brick geometry; solid masonry with mapped textures is the default in
skills/forge/references/building-doctrine.md section Form.

All placement is baked into mesh vertices rather than object transforms, so
Object-coordinate procedural materials stay world-aligned and the stone pattern
runs continuously across the building.

The module has two halves and the split is load-bearing:

* the **coursing arithmetic** -- `stable_seed`, `course_beds`, `course_widths`,
  `run_end`, `quoin_face` -- is pure Python and imports nothing. It is the half
  that had the bug that put a hole in a shipped sprite, and it is the half
  `tests/test_masonry.py` can check in system Python without Blender.
* the **geometry** imports `bmesh` and `..bm` *inside* the function bodies, the
  way a build module does. A single `from .. import bm` at module scope pulls in
  bpy and the arithmetic stops being testable at all. `tags` is pure Python too.

Each geometry helper takes `tag=(material, form)`, usually `("stone-sandstone", "wall")`,
and tags what it builds (`tags`).
"""

from __future__ import annotations

from math import cos, floor, pi, sin
from zlib import crc32

from . import tags as _tags


def seeded(salt: float = 0.0):
    """Deterministic jitter source. Never `random` -- a re-render has to
    reproduce the same wall, or the stones crawl between animation frames."""

    def f(i: int) -> float:
        x = sin(i * 12.9898 + salt * 78.233) * 43758.5453
        return x - floor(x)

    return f


def place(ob, angle: float, dx: float, dy: float) -> None:
    """Rotate a run about Z in mesh space, then translate it explicitly.

    Give the translation outright. Inferring it from the angle ("if the angle is
    zero shift in y, else shift in x") is right for two of four sides and flings
    the other two off the building.
    """
    ca, sa = cos(angle), sin(angle)
    me = ob.data
    for v in me.vertices:
        x, y = v.co.x, v.co.y
        v.co.x = x * ca - y * sa + dx
        v.co.y = x * sa + y * ca + dy
    me.update()


def course_square(hw: float, z: float, h: float, *, depth: float,
                  gap: float | None = None, per_side: int = 8,
                  jitter=None, round: float = 0.022, name="Course",
                  collection=None, tag=None):
    """One square course of blocks. `gap` is the half-width of a front opening.

    The front splits into a left and a right pier around the opening; stacking
    courses with a shrinking `gap` is how a corbel is built -- stepped shoulders
    leaning in until they meet. No true arch: a culture that can only stack
    cannot span.
    """
    from .. import bm
    jitter = jitter or seeded(3.0)
    out = []

    out += bm.brick_run(-hw, hw, hw - depth / 2, depth, z, h, count=per_side,
                        jitter=jitter, round=round, name=f"{name}Back",
                        collection=collection)

    for sx in (-1, 1):
        run = bm.brick_run(-hw + depth, hw - depth, 0.0, depth, z, h,
                           count=max(2, per_side - 2), jitter=jitter,
                           round=round, name=f"{name}Side{sx}",
                           collection=collection)
        for ob in run:
            place(ob, pi / 2.0, sx * (hw - depth / 2), 0.0)
        out += run

    if gap is None:
        out += bm.brick_run(-hw, hw, -hw + depth / 2, depth, z, h,
                            count=per_side, jitter=jitter, round=round,
                            name=f"{name}Front", collection=collection)
    else:
        for sx, hand in ((-1, "L"), (1, "R")):
            x0, x1 = (-hw, -gap) if sx < 0 else (gap, hw)
            if x1 - x0 <= 0.02:
                continue
            out += bm.brick_run(x0, x1, -hw + depth / 2, depth, z, h,
                                count=max(2, int((x1 - x0) / 0.24)),
                                jitter=jitter, round=round,
                                name=f"{name}Front{hand}", collection=collection)
    return _tags.write(out, tag, role="block")


def corbel_dome(rings, z: float, *, depth: float, tilt: float = 0.30,
                overlap: float = 0.84, phase_step: float = 0.21, jitter=None,
                round: float = 0.026, rough: float = 0.008, chips: int = 1,
                name="Dome", collection=None, tag=None):
    """A corbelled beehive from ring-laid blocks. `rings` is [(radius, h, count)].

    Two things this gets right that a naive stack does not:

    * **Courses overlap** (`overlap` < 1). Corbelling beds each course onto the
      one below. Stacking edge to edge lets the radius outrun the blocks and you
      see daylight through the roof.
    * **Blocks lean inward** (`tilt`), so they sit on the slope rather than
      stepping as flat plates.

    Returns (blocks, top_z).
    """
    from .. import bm
    jitter = jitter or seeded(4.0)
    out = []
    for ri, (radius, h, count) in enumerate(rings):
        # Thin the blocks as the ring closes. A crown ring of radius 0.25 built
        # from full-depth blocks becomes an absurd wedge -- inner face a
        # fraction of the outer -- and the blocks bunch and interpenetrate.
        d = min(depth, radius * 0.85)
        out += bm.brick_ring(
            radius, z, h, count=count, depth=d, phase=ri * phase_step,
            jitter=lambda i, r=ri: jitter(i * 23 + r * 11), tilt=tilt,
            round=round, rough=rough, chips=chips, seed0=ri * 211,
            reach=0.018, name=f"{name}{ri}_", collection=collection,
        )
        z += h * overlap
    return _tags.write(out, tag, role="block"), z


def footing(hw: float, h: float, *, depth: float = 0.20, per_side: int = 9,
            jitter=None, round: float = 0.018, name="Footing",
            collection=None, tag=None):
    """A visible plinth course, so the building reads as built on something
    rather than dropped on the grass."""
    from .. import bm
    jitter = jitter or seeded(2.0)
    out = []
    for side in range(4):
        a = side * pi / 2.0
        nx, ny = -sin(a), cos(a)
        run = bm.brick_run(-hw - 0.05, hw + 0.05, 0.0, depth, 0.0, h,
                           count=per_side,
                           jitter=lambda i, s=side: jitter(i * 13 + s),
                           round=round, name=f"{name}{side}",
                           collection=collection)
        for ob in run:
            place(ob, a, nx * (hw - depth / 2), ny * (hw - depth / 2))
        out += run
    return _tags.write(out, tag, role="block")


def pinning(x0: float, x1: float, y: float, z: float, *, count: int = 6,
            size: float = 0.055, depth: float = 0.06, spread: float = 0.05,
            jitter=None, name="Pin", collection=None, tag=None):
    """Small chips packed into the joints between blocks.

    This is what a dry-stone waller actually does -- pinning stones wedge the
    big blocks tight and take up the irregularity. Visually it does two jobs:
    it fills the residual joint so the wall stops reading as loose blocks
    stacked with air between them, and it adds the fine-grain irregularity that
    makes stonework look laid by hand rather than assembled.

    Cheap, too: a handful per course carries a lot of character.
    """
    from .. import bm
    jitter = jitter or seeded(9.0)
    out = []
    span = x1 - x0
    for i in range(count):
        j = jitter(i)
        k = jitter(i + 97)
        s = size * (0.55 + 0.9 * j)
        out.append(bm.brick(
            s, depth * (0.7 + 0.6 * k), s * (0.5 + 0.7 * k),
            centre=(x0 + span * (i + 0.5) / count + (j - 0.5) * spread,
                    y, z + (k - 0.5) * spread),
            yaw=(j - 0.5) * 1.2, round=0.010, seed=1500 + i * 31,
            rough=0.008, chips=2, chip_depth=0.24,
            name=f"{name}{i}", collection=collection,
        ))
    return _tags.write(out, tag, role="pinning")


def pinning_ring(radius: float, z: float, *, count: int = 14,
                 size: float = 0.05, depth: float = 0.055, jitter=None,
                 name="RingPin", collection=None, tag=None):
    """Pinning stones packed round a circular course."""
    from .. import bm
    jitter = jitter or seeded(10.0)
    out = []
    for i in range(count):
        a = 6.28318530718 * i / count
        j = jitter(i)
        s = size * (0.6 + 0.8 * j)
        out.append(bm.brick(
            s, depth, s * 0.7,
            centre=(radius * cos(a), radius * sin(a), z + (j - 0.5) * 0.04),
            yaw=a + 1.5708 + (j - 0.5) * 0.9, round=0.009,
            seed=2300 + i * 29, rough=0.007, chips=2, chip_depth=0.24,
            name=f"{name}{i}", collection=collection,
        ))
    return _tags.write(out, tag, role="pinning")


def quoins(hw: float, z: float, h: float, *, size: float = 0.20, count: int = 3,
           round: float = 0.024, name="Quoin", collection=None, tag=None):
    """Dressed corner stones, alternating long and short like real quoining.

    Cheap way to give a square mass a built edge instead of a cut one.
    """
    from .. import bm
    out = []
    for ci, (sx, sy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        for k in range(count):
            long_x = k % 2 == 0
            w = size * (1.55 if long_x else 1.0)
            d = size * (1.0 if long_x else 1.55)
            out.append(bm.brick(
                w, d, h / count,
                centre=(sx * (hw - w / 2 + 0.01), sy * (hw - d / 2 + 0.01),
                        z + k * h / count),
                round=round, name=f"{name}{ci}_{k}", collection=collection,
            ))
    return _tags.write(out, tag, role="block")


# ==========================================================================
# Coursed rubble: one bmesh per course run, laid to close exactly.
#
# `course_square` above emits one object per block when that detail is wanted. This
# section lays a whole run as a single bmesh instead, so a 7-course wall is ~30
# objects and every block still gets its own width, bed, height and weathering.
#
# Two failures it is built to prevent, both of which shipped:
#
# **A run's blocks must sum to the run's length by construction.** The version
# this replaces appended widths until the run was full, then merged a trailing
# sliver with an augmented assignment through a negative index across a pop.
# Python evaluates the right-hand side and *then* re-resolves the index on the
# left, on the already-shortened list, so the merge landed one slot early and
# the run's total silently changed: mean 0.121 tiles (15 px), worst 0.32
# (41 px), on 43% of runs. Short is a void at the corner. With exactly two
# blocks it raises IndexError and the build dies. So widths here are **drawn,
# then normalised to the length**, never accumulated to it.
#
# **Seeds must survive a new interpreter.** hash() on a str is salted per
# process, so a wall keyed off it was a different wall on every render and a
# defect could not be reproduced or bisected. `stable_seed` is a CRC.
#
# Cut as invisible at the shipped 32 px/tile, so nobody re-derives them: tooled
# face striations (sub-pixel, and the material's multi-scale noise already owns
# that band); a modelled mortar recess (the bevel groove *is* the joint, and a
# recess is a quarter to half a shipped px for double the faces); more than one
# chip per block (two read as one); bed-joint squeeze-out (a quarter of a
# shipped px, and it
# fights the arris highlight); subsurf on blocks (4x the polys, no new pixel).
# ==========================================================================

# The bevel that rounds every arris. It is also the joint: bmesh.ops.bevel
# insets the solid, so blocks sized to their full slot meet face to face with a
# V-groove between them. Anything smaller than about 3x this is eaten by it --
# which is why 0.032 gallets standing 0.010 proud rendered as brass studs.
#
# **This is the STONE-SCALE default, not a universal constant**, and saying so
# is what `construction/wall-tier-fired-brick` was held at `candidate` for. It
# is tuned to round a quarried block into weathered rubble; at fired-brick scale
# the same 0.011 rounds a 0.09-tall brick's whole arris away and the tier's one
# geometric signature -- "fired is darker, redder and has an ARRIS on it" -- is
# eaten by its own bevel. `coursed_run` takes `arris=` and `arris_profile=` for
# exactly that, defaulting to these two so every existing caller and every
# existing digest is unchanged.
ARRIS = 0.011
# The bevel's shoulder. 0.6 is a soft weathered round; toward 1.0 the profile
# goes convex-sharp and the groove between two blocks becomes a line rather
# than a valley, which is what a crisp kiln-fired arris is.
ARRIS_PROFILE = 0.6


def stable_seed(tag: str, base: int = 0, *, span: int = 9973) -> int:
    """A seed that survives a new interpreter, and is small enough to use.

    hash() on a str is salted per process: the wall was a different wall every
    render, so a defect could not be reproduced and a re-render "fixed" it by
    luck. CRC32 is fixed for all time.

    The reduction is not cosmetic. `_rnd` is a sin hash and a double carries
    about 15 significant digits, so a raw CRC32 makes `i * 12.9898` order 1e11,
    leaves four digits of fraction, and the numbers come back in visible bands.
    `span` is prime; with a dozen tags the collision risk is nil.
    """
    return base + (crc32(tag.encode("utf-8")) % span)


def _rnd(i: int, salt: float = 0.0) -> float:
    """Deterministic [0,1). Never `random` -- a re-render has to reproduce the
    same stone, or the wear crawls across the animation frames."""
    x = sin(i * 12.9898 + salt * 78.233) * 43758.5453
    return x - floor(x)


# ------------------------------------------------------- coursing arithmetic

def course_beds(count: int, total: float, *, seed: int = 0,
                vary: float = 0.34) -> list[tuple[float, float]]:
    """`count` (bed_z, course_height) pairs filling `total`, of unequal depth.

    Real coursed rubble is squared to whatever the quarry gave that week, so
    course *depths* differ. Equal courses put the bed joints on an exact 20 px
    grid up the sprite and the eye finds the grid before it finds the stone --
    and with every block 1-3x wider than tall on all seven of them, the wall
    reads as clapboard siding rather than as masonry. `vary` is deliberately
    wide for that reason.

    Heights are normalised, so the top course still lands exactly on `total` and
    the sill cap and the port head can read their bed level straight out of this
    list instead of assuming `total / count`.
    """
    raw = [1.0 - vary + 2.0 * vary * _rnd(seed * 31 + i * 7, 6.1)
           for i in range(count)]
    k = total / sum(raw)
    out, z = [], 0.0
    for r in raw:
        h = r * k
        out.append((z, h))
        z += h
    return out


def course_widths(u0: float, u1: float, *, block: float = 0.30,
                  seed: int = 0, below=(), min_lap: float = 0.0,
                  spread: tuple[float, float] = (0.58, 1.70),
                  skew: float = 1.45, header_rate: float = 0.0,
                  header_w: float = 0.0,
                  ) -> tuple[list[float], list[float]]:
    """Block widths for one run, and the absolute positions of its perpends.

    Returns ``(widths, joints)``. ``sum(widths) == u1 - u0`` exactly, and every
    interior joint clears every joint in `below` by `min_lap` unless clearing it
    is geometrically impossible -- see the stagger note below.

    Pure arithmetic: no bmesh, no bpy. It is the half of this module that can be
    tested in system Python, and it is the half that had the bug.

    `spread` and `skew` shape the draw: ``block * (lo + (hi-lo) * r**skew)``.
    A skew above 1 biases short, which is what a rubble wall is -- mostly modest
    stones with the occasional long stretcher. `skew = 1` is a uniform draw, and
    a uniform draw puts so much mass in the middle that the run reads as one
    width with wobble.

    `header_rate` forces that fraction of blocks to `header_w`. On a wall this
    thin a bonded header *is* a block whose width equals the wall thickness, so
    it costs one branch; headers are exempt from the normalisation so they stay
    the true thickness and the bond reads.
    """
    length = u1 - u0
    if length <= 0.0:
        return [], []
    lo, hi = spread

    # The skew moves the mean of the draw off the midpoint, so target the count
    # against the skewed mean. Against the midpoint the normalisation quietly
    # inflates every block by the difference and the whole wall grows a size.
    mean = lo + (hi - lo) / (skew + 1.0)
    n = max(1, int(round(length / (block * mean))))
    w_min = block * lo * 0.5

    raw, fixed = [], []
    for i in range(n):
        s = seed * 3 + i * 17
        if header_w and _rnd(s, 4.1) < header_rate and length > 3.0 * header_w:
            raw.append(header_w)
            fixed.append(True)
        else:
            raw.append(block * (lo + (hi - lo) * _rnd(s, 1.7) ** skew))
            fixed.append(False)

    # Normalise the free blocks so the run closes on `length`. Headers keep
    # their exact width; everything else takes up the slack proportionally, so
    # the *relative* variety of the draw survives intact.
    held = sum(w for w, f in zip(raw, fixed) if f)
    free = sum(w for w, f in zip(raw, fixed) if not f)
    if free <= 0.0 or held >= length - w_min:
        fixed = [False] * n
        held, free = 0.0, sum(raw)
    k = (length - held) / free
    ws = [w if f else w * k for w, f in zip(raw, fixed)]

    # Absorb any block the normalisation drove under the minimum -- a 40 mm
    # stone on the end of a course is the one thing that reads as a mistake
    # rather than as masonry. Explicit indices only: an augmented assignment
    # through a negative index re-resolves that index after the pop, which is
    # the bug this replaced.
    i = 0
    while len(ws) > 1 and i < len(ws):
        if ws[i] >= w_min:
            i += 1
            continue
        j = i - 1 if i else 1
        ws[j] = ws[j] + ws[i]
        del ws[i]
        i = max(0, j - 1)

    # Exact closure, whatever the float arithmetic did on the way here. The
    # correction is at the 1e-16 level because every step above preserves the
    # sum, so it cannot drive the last block under `w_min`.
    ws[-1] = length - sum(ws[:-1])

    joints = []
    u = u0
    for w in ws[:-1]:
        u += w
        joints.append(u)

    # ---- stagger. A running joint is the one masonry fault the eye names
    # instantly even at 64 screen px, and randomness alone lines two perpends up
    # every few courses. This is a *constraint*, not more noise, and it is what
    # separates coursed work from confetti.
    #
    # Move a joint, never a width: shifting joint k by d is `ws[k] += d` and
    # `ws[k+1] -= d`, so the run still closes and no other joint moves. The
    # candidates are the two positions that just clear an offending joint below;
    # take whichever clears most within what the two neighbours can give up, so
    # a joint that cannot clear fully still moves as far as it can -- half a lap
    # is still not a running joint.
    if min_lap > 0.0 and below:
        for kj in range(len(joints)):
            j = joints[kj]
            clear0 = min(abs(b - j) for b in below)
            if clear0 >= min_lap:
                continue
            lim_lo = -(ws[kj] - w_min)
            lim_hi = ws[kj + 1] - w_min
            best_d, best_clear = 0.0, clear0
            for b in below:
                for target in (b - min_lap, b + min_lap):
                    d = max(lim_lo, min(target - j, lim_hi))
                    clear = min(abs(bb - (j + d)) for bb in below)
                    if clear > best_clear + 1e-12:
                        best_d, best_clear = d, clear
            ws[kj] += best_d
            ws[kj + 1] -= best_d
            joints[kj] = j + best_d
        ws[-1] = length - sum(ws[:-1])

    return ws, joints


def quoin_face(course: int) -> str:
    """Which wall this course's corner stones show their long face on.

    Named by that wall's **normal**: "x" is a flank, "y" the front or back.
    Alternating long-and-short is what a dressed quoin is, and it is also the
    cheapest possible mitre -- on every course the corner is one solid belonging
    to both walls, so neither run's end is ever a bare coordinate in space.
    """
    return "x" if course % 2 else "y"


def run_end(out_cross: float, thickness: float, *, axis: str, course: int,
            leg: float) -> float:
    """How far a run may lay before it meets this course's corner stone.

    `out_cross` is the outer face of the wall this one runs *into* -- the flank,
    for a front run -- so the run stops on that wall's inner face, and on the
    courses where the corner stone returns down this wall, `leg` short of it.
    """
    return out_cross - thickness - (leg if axis == quoin_face(course) else 0.0)


# --------------------------------------------------------- coursed geometry

def _quad_prism(me, pts, za, zb, *, top_dz=(0.0, 0.0, 0.0, 0.0), top=None):
    """A box from four (x, y) footprint corners, with per-corner top heights."""
    lo = [me.verts.new((x, y, za)) for x, y in pts]
    hi = [me.verts.new((x, y, zb + dz))
          for (x, y), dz in zip(top or pts, top_dz)]
    me.faces.new((lo[0], lo[3], lo[2], lo[1]))
    me.faces.new((hi[0], hi[1], hi[2], hi[3]))
    for i in range(4):
        j = (i + 1) % 4
        me.faces.new((lo[i], lo[j], hi[j], hi[i]))


def stone(me, axis: str, sign: int, ua: float, ub: float, r_in: float,
          r_out: float, za: float, zb: float, *, taper: float = 0.0,
          rake: float = 0.0) -> None:
    """One block into an existing bmesh, in run coordinates.

    `r` runs along the wall's normal so the caller never has to know which of x
    and y it is; `axis` and `sign` resolve that here. The outer top edge comes in
    by `taper` -- that is the weathering, and it is on the outer arris only
    because the rest of the top is buried by the course above.

    `rake` tilts the top face across the wall. It changes how the block catches
    the key without moving the silhouette by a pixel, which is exactly the trade
    a flank wants.
    """
    def pt(u, r):
        return (u, sign * r) if axis == "y" else (sign * r, u)

    _quad_prism(
        me,
        (pt(ua, r_in), pt(ub, r_in), pt(ub, r_out - taper), pt(ua, r_out - taper)),
        za, zb,
        top_dz=(-rake * 0.35, -rake * 0.35, rake, rake),
    )


def top_edges(me) -> list:
    """A laid block's crown edges: each edge where a top face (normal z over 0.9) meets a side
    (normal z under 0.5 either way). Reads the face normals as they stand."""
    return [e for e in me.edges if len(e.link_faces) == 2
            and max(f.normal.z for f in e.link_faces) > 0.9
            and min(abs(f.normal.z) for f in e.link_faces) < 0.5]


def crown_and_arris(me, *, crown: float, arris: float, crown_edges=top_edges,
                    crown_segments: int = 2, crown_profile: float = 0.6,
                    arris_angle: float = 0.6, smooth: bool = True) -> None:
    """Finish dressed blocks in a bmesh in two bevels: a wide `crown` on the crown edges, which
    holds a lit line at game size and opens the joints between the tops of blocks, then a fine
    `arris` on every other edge sharper than `arris_angle` radians that the crown's faces do
    not touch. `crown_edges(me)` picks the first set, by default `top_edges`; a pyramidion
    rounds its raked corners instead. Normals are recalculated first, and `smooth`
    smooth-shades every face, for a Weighted Normal modifier to finish."""
    import bmesh

    bmesh.ops.recalc_face_normals(me, faces=me.faces)
    me.normal_update()
    made = bmesh.ops.bevel(me, geom=crown_edges(me), offset=crown, segments=crown_segments,
                           profile=crown_profile, affect="EDGES", clamp_overlap=True)
    new = set(made["faces"])
    me.normal_update()
    rest = [e for e in me.edges if len(e.link_faces) == 2
            and not new.intersection(e.link_faces) and e.calc_face_angle(0.0) > arris_angle]
    bmesh.ops.bevel(me, geom=rest, offset=arris, segments=2, profile=0.6,
                    affect="EDGES", clamp_overlap=True)
    if smooth:
        for f in me.faces:
            f.smooth = True


def corner_block(me, *, sx: int, sy: int, out_x: float, out_y: float,
                 thickness: float, za: float, zb: float, leg: float,
                 face: str = "x", proud: float = 0.010,
                 taper: float = 0.018) -> None:
    """The corner stone: the whole corner square plus a return down one wall.

    This is what retires the arrayed quoin, and the array had to go for two
    reasons. An array can only repeat the block it is handed, so seven identical
    stones went up each of the four most visible edges of the sprite -- the
    exact lattice the runs were rewritten to escape. And it stood *beside* the
    runs rather than in them, so a run that fell short opened a void behind it
    instead of butting a real stone.

    `out_x` and `out_y` are separate because the flanks and the front can carry
    different batters; at a corner the two faces then genuinely arrive at
    different coordinates, and one shared `out` puts a step in the mitre.
    """
    t = thickness
    x0 = out_x - t - (leg if face == "y" else 0.0)
    y0 = out_y - t - (leg if face == "x" else 0.0)
    pts = ((sx * x0, sy * y0), (sx * (out_x + proud), sy * y0),
           (sx * (out_x + proud), sy * (out_y + proud)),
           (sx * x0, sy * (out_y + proud)))
    # A battered stone, not a cuboid: pull each top corner `taper` toward the
    # block's own centre, so both exposed arrises weather.
    cx = sum(p[0] for p in pts) / 4.0
    cy = sum(p[1] for p in pts) / 4.0
    top = tuple((x + (taper if x < cx else -taper),
                 y + (taper if y < cy else -taper)) for x, y in pts)
    _quad_prism(me, pts, za, zb, top=top)


def coursed_run(u0: float, u1: float, *, axis: str = "y", sign: int = -1,
                out: float, thickness: float, z_bed: float, height: float,
                block: float = 0.30, seed: int = 0, below=(),
                header_rate: float = 0.14, through_rate: float = 0.0,
                through_h: float = 0.0, z_top: float | None = None,
                spread: tuple[float, float] | None = None,
                gallets: bool = True, joint: float = 0.0035,
                arris: float = ARRIS, arris_profile: float = ARRIS_PROFILE,
                weather: float = 1.0,
                name: str = "Course", collection: str | None = None, tag=None):
    """One course of one wall as a single bmesh. Returns ``(object, joints)``.

    Feed the returned `joints` back in as `below` on the next course up and the
    perpends can never form a running joint.

    Front and flank runs are shaped differently, and deliberately. On a flank the
    wall normal is **x** and ``u = x``, so the outer face stands in YZ and
    projects to zero width: it contributes no pixels at all. What is actually
    seen of a flank block is its **top** face -- a parallelogram `thickness` wide
    in u and ``0.707 * w`` tall in v.

    | | front / back (`axis="y"`) | flank (`axis="x"`) |
    |---|---|---|
    | seen | the outer face | the top face only |
    | setback | +/-0.015, breaks the silhouette | +/-0.005, or it saws the outer sixth of the sprite for nothing |
    | top wander | +/-0.12 of the course, mostly buried | +/-0.35 -- this is the variety, and it lands in v where there is room |
    | widths | 0.58-1.70 of `block` | 0.75-2.40: length costs nothing in v, and long stretchers are what break the comb of identical parallelograms |
    | headers | yes, ~1 in 7 | no -- a header cannot be told from a short block when the face is invisible |
    | gallets | yes | no: 1.3 px wide in u is silhouette noise on the one edge that must stay clean |

    `z_top` levels the course off, and the top course needs it. A flank block
    wanders +/-0.35 of the course, so on the last course roughly half of them
    stood up to 0.095 *through* the iron sill capping the wall -- the one dark
    line that stops the pale stone bleeding into the pale ironwork above. A
    mason levels the top course up under a wall plate for the same reason. Only
    the blocks that would breach it are cut; the rest keep their wander.

    `spread` overrides the axis rule, for a run that is not the same stone as
    the rest of the wall -- a later repair, laid in coarser and more regular
    blocks. Scaling `block` alone does not express that: it stretches the whole
    range, so the long tail of a flank draw becomes a 1.19 tile slab.

    ## `arris`, `arris_profile` and `weather` -- the brick-scale parameters

    `ARRIS` is a **stone-scale default and not a universal constant**, and this
    is where saying so has to be executable. The bevel is the joint AND the
    weathering at once: at 0.011 on a 0.30-tile block it is a groove, and at
    0.011 on a 0.09-tile brick course it is most of the course's height and the
    brick's arris is rounded away entirely. `construction/wall-tier-fired-brick`
    was held at `candidate` for exactly that gap -- the fired-clay tier's read is
    "edges get crisp", which the fixed constant cannot produce.

    So all three default to the values this generator has always used, and
    nothing that does not pass them changes by a vertex:

    * `arris` -- the bevel offset, and with it the joint width, the gallet floor
      and the minimum block the run will lay.
    * `arris_profile` -- the bevel shoulder. 0.6 is the weathered round; toward
      1.0 the groove closes to a line, which is a kiln arris rather than a
      quarry one.
    * `weather` -- a single scalar over the two displace fields and the per-block
      top taper. At 1.0 it is coursed rubble; at ~0.25 the blocks stay square and
      the run reads as laid brick rather than as weathered stone.

    **A run whose blocks cannot survive their own bevel is refused here** rather
    than left to render as a comb of collapsed faces: the recipe's second
    documented gap was that nothing validated a caller-supplied small `block`
    against the `3 x arris` floor the bevel imposes.
    """
    import bmesh

    from .. import bm as _bm
    from .. import mod as _mod

    flank = axis == "x"
    # A course levelled off under a capping it is already almost touching is not
    # a course of stone, it is a sliver, and the arris bevel collapses faces on
    # it -- 12 duplicate-vertex faces on the back run's last course, whose bed
    # sat 0.006 under the sill. Refuse it here rather than leaving every caller
    # to test `z_bed >= cap` and get the epsilon wrong.
    if z_top is not None and z_top - z_bed < 4.0 * arris:
        return None, list(below)
    spread = spread or ((0.75, 2.40) if flank else (0.58, 1.70))
    setback = 0.005 if flank else 0.015
    wander = 0.35 if flank else 0.12
    # The floor the bevel imposes, checked rather than assumed. `course_widths`
    # will not lay a block under `block * spread[0] * 0.5`, and a block under
    # 3x the arris is consumed by its own bevel -- which at stone scale is a
    # gallet reading as a brass stud and at brick scale is the whole course.
    if block * spread[0] * 0.5 < 3.0 * arris:
        raise ValueError(
            f"coursed_run {name!r}: block {block:g} at spread {spread[0]:g} can "
            f"draw a {block * spread[0] * 0.5:.4f} unit block, which is under "
            f"the {3.0 * arris:.4f} the {arris:g} arris bevel needs to survive. "
            f"Pass a smaller `arris=` for a brick-scale course -- the module "
            f"constant is a STONE-scale default, not a universal one.")
    ws, joints = course_widths(
        u0, u1, block=block, seed=seed, below=below,
        min_lap=max(0.4 * height, 2.5 * arris), spread=spread,
        header_rate=0.0 if flank else header_rate, header_w=thickness,
    )
    if not ws:
        return None, []

    me = bmesh.new()
    u = u0
    for i, w in enumerate(ws):
        s = seed * 5 + i * 23
        # The bed only ever moves DOWN. Down is buried by the course below; up
        # is daylight along the bed joint, and the 1.10 course overlap exists to
        # close exactly that.
        za = z_bed - 0.10 * height * _rnd(s, 5.1)
        zb = z_bed + height * (1.0 + wander * (_rnd(s, 2.3) - 0.5) * 2.0)
        so = (_rnd(s, 8.9) - 0.5) * 2.0 * setback
        # A through-stone: one block in six spans two courses, which is what
        # stops a wall of one-course blocks reading as siding. It also stands a
        # little proud, because the course above otherwise buries all but the
        # batter step of it and crossing the bed joint is the whole point.
        if through_h > 0.0 and _rnd(s, 15.3) < through_rate:
            zb += through_h
            so += 0.010
        if z_top is not None:
            zb = min(zb, z_top)
        # The inner face is never seen, so it is free variety: a wall whose back
        # is ragged sits differently in the bounce light.
        din = 0.04 * thickness * _rnd(s, 12.7)
        stone(me, axis, sign, u + joint, u + w - joint,
              out - thickness - din + so, out + so, za, zb,
              taper=weather * (0.014 + 0.030 * _rnd(s, 11.3)),
              rake=(0.010 * (_rnd(s, 13.9) - 0.5) * 2.0) if flank else 0.0)

        # A gallet driven into this block's leading joint. Sized at 3x the arris
        # in every direction and set flush to slightly recessed: at 0.032 across
        # and standing 0.010 out, gallets were smaller than the bevel rounding
        # them and rendered as brass studs down the wall. Never at i == 0, so
        # nothing is wedged into the open end of a run -- which is where the
        # port jambs are.
        if gallets and i and _rnd(s, 6.3) > 0.42:
            pw = max(3.0 * arris, 0.020 + 0.014 * _rnd(s, 9.1))
            ph = max(3.0 * arris, 0.024)
            gz = za + (zb - za) * (0.30 + 0.44 * _rnd(s, 3.7))
            stone(me, axis, sign, u - pw, u + pw,
                  out - thickness * 0.45 + so, out + so - 0.004,
                  gz - ph, gz + ph)
        u += w

    me.normal_update()
    bmesh.ops.recalc_face_normals(me, faces=me.faces)
    # One bevel over the whole run, as `bm.box` does it, so the arrises are
    # still rounded solids. `clamp_overlap` is what stops the gallets and the
    # thinnest blocks being consumed by their own bevel.
    bmesh.ops.bevel(me, geom=list(me.verts) + list(me.edges), offset=arris,
                    segments=2, profile=arris_profile, affect="EDGES",
                    clamp_overlap=True)
    ob = _bm.emit(me, name, collection)
    # Displacement stays a modifier so it re-runs after the bevel instead of
    # being flattened by it. The coarse field is wider than a block and drifts
    # whole stones relative to their neighbours; the fine one breaks their faces.
    # `weather` scales both: a brick course drifting 0.013 has stopped being
    # laid, and the drift is what the mud tier owns rather than this one.
    if weather > 0.0:
        _mod.displace(ob, strength=0.013 * weather, size=0.80, seed=seed % 977)
        _mod.displace(ob, strength=0.010 * weather, size=0.15,
                      seed=(seed * 7) % 991)
    _tags.write([ob], tag, role="course", dims={"block_w": block, "course_h": height})
    return ob, joints


def corners_course(*, out_x: float, out_y: float, thickness: float,
                   z_bed: float, height: float, course: int, leg: float,
                   seed: int = 0, name: str = "Quoins",
                   collection: str | None = None, tag=None):
    """All four corner stones of one course, as a single bmesh."""
    import bmesh

    from .. import bm as _bm
    from .. import mod as _mod

    me = bmesh.new()
    face = quoin_face(course)
    for c, (sx, sy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        s = seed * 11 + c * 41
        corner_block(me, sx=sx, sy=sy, out_x=out_x, out_y=out_y,
                     thickness=thickness,
                     za=z_bed - 0.06 * height * _rnd(s, 5.1),
                     zb=z_bed + height * (1.0 + 0.10 * (_rnd(s, 2.3) - 0.5)),
                     leg=leg, face=face,
                     proud=0.008 + 0.008 * _rnd(s, 7.7))
    me.normal_update()
    bmesh.ops.recalc_face_normals(me, faces=me.faces)
    bmesh.ops.bevel(me, geom=list(me.verts) + list(me.edges), offset=ARRIS,
                    segments=2, profile=0.6, affect="EDGES",
                    clamp_overlap=True)
    ob = _bm.emit(me, name, collection)
    _mod.displace(ob, strength=0.011, size=0.30, seed=(seed * 3) % 983)
    return _tags.write([ob], tag, role="block")[0]

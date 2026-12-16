---
name: technique/mirror-and-symmetry
kind: technique
status: candidate
intents: mirror, symmetry, symmetrical, both sides, mirror modifier, left and right, mirrored pair, reflect geometry
impl: none
exemplar: forge/bl/bm.py
last_verified: 2026-10-17 (grep for MIRROR across forge/, library/ and the content root: zero hits)
summary: In code, generators author both halves. In a live session, a Mirror modifier with Clip and Merge Vertices. A mirrored pair is two surfaces for materials, not one.
---

# Mirror and symmetry

WHAT
: Building something the same on both sides.

APPLIES WHEN
: A part is genuinely symmetric about a plane.

DO NOT APPLY
: To the *materials* on a symmetric pair. See the second half of this recipe —
  that is the part that actually costs revisions.

## PREFERRED METHOD in code: author both halves in the generator

**Verified 2026-08-13: no Mirror modifier exists anywhere in this repo's code.** No
`MIRROR` modifier type, no build using one. Symmetry is produced by generators
that emit the whole shape: `bm.box`'s corner list, `bm.revolve`'s ring of
segments, `bm.spur_gear`'s per-tooth outline. There is no code path that builds
a half and mirrors it.

## PREFERRED METHOD in a live session: the Mirror modifier

1. Model one half with its seam vertices exactly on the mirror plane, or turn
   on Bisect Axis when the half crosses it.
2. Add a Mirror modifier on that axis with Clip on, so edits cannot push seam
   vertices across, and Merge Vertices on.
3. Run the live check in `technique-normals-and-mesh-repair.md`. A half cube
   mirrored with Merge Vertices read 0 open edges and volume 8.0 in 5.2.2.
   With Merge Vertices off it read 8 open edges down the seam.
4. Keep the modifier live while the form changes. Apply it before one side
   must differ from the other.

## A MIRRORED PAIR IS TWO SURFACES, NOT ONE — for materials

This is the part with a measured cost behind it, and it is about lighting, not
geometry.

**The key is fixed, so a symmetric pair presents two different angles to it.**
The crusher's two funnel cheeks are the same boarding at the same rake and
measure **166.8 against 59.0** — 2.8× — on the sunlit and shaded members. A
material authored on the shaded cheek to look right there blows out the moment
it is mirrored onto the sunlit one, and those blown pixels land in p95.

**Author the pair against the sunlit member** and accept that the shaded one
goes dark. That is the direction the eye reads as lighting rather than as a
material error.

The general form: **one albedo per surface *orientation*.** Take the dot of each
inner normal with the key and a four-sided hopper spreads over an order of
magnitude — 0.93 / 0.57 / 0.15 / 0.02 on the crusher. At one albedo the back
wall is a black slab facing the camera square on. Give the wall that never sees
the key its own, brighter albedo. That is not the confetti the style doctrine
bans, which is several materials scattered across *one* surface.

The general rule: `references/model-buildings.md § What the band teaches`.

AVOID BY DEFAULT
: One material across a mirrored pair of raked surfaces.
: A Mirror modifier at a plane that already has geometry on it, without checking
  the seam.

EXCEPTIONS
: A pair whose two members genuinely present the same angle to the key — which,
  at this fixed rig, means a pair mirrored about the axis the key runs along.

VERIFY
: `forge diag integrity <build>` — coincident faces and
  non-manifold edges at the mirror plane.
: `forge verify <build> --set render`, its tone check on frame 0 at rest — a blown mirrored
  member shows up as p95, and the fix is the albedo, not the geometry.
: `forge render <build> --stage occlusion`, read per object —
  which member of the pair is actually drawing pixels.

PROMOTE
: If a build ships a Mirror modifier with a checked seam, this moves to
  `canonical` and names it.

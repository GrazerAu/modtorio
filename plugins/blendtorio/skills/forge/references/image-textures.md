# Image (photo PBR) textures — when and how

Established 2026-08-13 on a timber post build, revs 3.4–3.5, after three
procedural-only attempts were rejected ("MS paint"). Its user-approved result
is where `pbr`, `pbr_uv` and `uv_member` came from.

## When

Search online first. For each surface, search the CC0 and CC BY libraries
(Poly Haven, ambientCG, then others) for a photographed set before reusing a set
already in `<content>/textures/` or writing a procedural treatment in
`forge/bl/mat.py` (owner, 2026-11-07). A photographic set carries roughness and
height variation that no tuned noise field has matched here. Use a procedural
treatment for emissives, for effects no photograph carries (soot gradients, wear
and exposure masks) layered over the photo set, and for a surface no online set
fits after the search. A family's shared material, such as
`firebrick`, stays that family's route.

## The assets

- The owner has approved every online asset in advance, within the licence rule
  below, so download without asking (2026-11-07). Judge each set's look, scale and
  hue on a render (§ The green trap) before a build depends on it, and delete a
  rejected set's files, keeping its row. Forge ships none: the engine supplies the
  helpers below and `paths.textures_dir()`, which is `<content>/textures/`. A set
  lives in `<content>/textures/<set>/` as `<set>_diff_1k.jpg`, `<set>_rough_1k.jpg`
  and `<set>_disp_1k.jpg`, and a build composes its paths from
  `paths.textures_dir() / <set>`. Committed with the content, because a build that
  reads them makes them source, not "ignored reference downloads"; the render
  fingerprint hashes each set a build names.
- **CC0 or CC BY**, 1K JPG.
  * **CC0** (Poly Haven, ambientCG — both are wholly CC0) carries no obligation
    at all. Attribution is still recorded, for the provenance reason below.
  * **CC BY** is fine and the obligation is real but small: the rendered sprite
    is a **derivative work** of the texture, so the credit has to travel with
    the *distributed mod*, not sit in this tooling repo the player never sees.
    Taking a CC BY set therefore also means adding the credit to the consumer
    mod's shipped attribution, under the consumer policy — not here.
  * **Refuse CC BY-SA** (share-alike would reach into the mod's own licensing),
    **CC BY-NC** (non-commercial is ambiguous for a mod that may be bundled or
    donated-for), and anything whose licence cannot be established. "Free to
    download" is not a licence.
- Every set gets a row in `<content>/textures/ATTRIBUTION.md`: source, URL **and
  licence**. **This is provenance, not compliance** — CC0 imposes no attribution
  duty, and the row is not pretending otherwise. A JPG in a folder is anonymous:
  without the row, a later session cannot tell CC0 from scraped, cannot verify
  the terms, and cannot re-download the set. That is what the file is for, and
  it is why a CC0 set gets a row like everything else.
- Three maps wired per material: **colour**, **roughness**, and
  **displacement/height driving a Bump node** (strength ~0.3–0.5, distance
  0.02). Normal-map files are not used — without real UVs everywhere their
  tangent basis is unreliable; bump-from-height is orientation-free.

## Palette discipline — the tone bands still govern

A raw photo ignores `style.json`. Retarget it: measure the diffuse map's
**linear-space mean** offline (Pillow, 64×64 resize, per-channel mean,
`srgb**2.2`), record the mean beside the file paths in the build, and
multiply the sampled colour by `target_albedo / mean` per channel (a Mix
node, MULTIPLY, factor 1). The target is the same palette-derived albedo the
procedural material would have been authored at, so orientation authoring
(`walls.wall_albedos`, big-plane sinking) composes unchanged.

### The green trap — check the set's HUE before you take it

Measured on a reed-boat build's rev 3, 2026-08-15. **The retarget moves a map's
mean and drags every other pixel's hue along with it.** Compare the map's own
mean ratio `1 : G/R : B/R` against the target's before choosing a set:

| set | mean ratio | G/R gain onto the reed family |
|---|---|---|
| `clay001` | 1 : 0.311 : 0.128 | **2.23** |
| `wicker002` | 1 : 0.453 : 0.213 | **1.53** |
| `wicker001` | 1 : 0.505 : 0.261 | **1.37** |
| `rope001` | 1 : 0.740 : 0.376 | 0.94 |
| `rough_wood` | 1 : 0.832 : 0.646 | 0.83 |
| `thatch_roof_angled` | 1 : 0.887 : 0.731 | 0.78 |
| reed target | 1 : 0.694 : 0.305 | — |

A set **redder than its target** needs G and B lifted to land the mean, and
that lift falls hardest on the map's bright pixels — so a wicker mat retargeted
to reed came out with **sage-green plait strips and orange cells**, on an
object whose brief bans green outright. The mean was correct and the surface
was still wrong.

So: **use `G/R gain ≤ 1` to shortlist, then LOOK at the retargeted render.**
Prefer a set at or below the target's saturation and let the retarget impose the
hue, rather than a saturated set of a different hue and three multipliers hoped
to fix it — which is why a near-neutral photo is often the better one even when
a warmer candidate "looks more like" the subject in the thumbnail. Same failure
the desaturation note names from the other side.

**The gain is a filter and not a gate, and the difference matters.** `G/R gain
≤ 1` proves only that the retarget does not *increase* each pixel's G/R ratio.
It says nothing about bright local green outliers already in the map, it ignores
B/R entirely, and it is **not** equivalent to "less saturated than the target" —
a map can satisfy it and still carry a green patch that the mean never saw. A
green ban is discharged by looking at the retargeted surface, and the gain
merely saves you from auditioning the sets that cannot work.

### Roughness does not survive the swap the way albedo does

Albedo is retargeted by construction. Roughness is whatever the set
photographed, and **on a matte tier the sheen is the midtone** (`mat.matte`),
so a set that photographs glossier than the procedural it replaces brightens
the surface without a single colour changing. Measure the roughness map's mean
and set `rough_mul` to land it on what the build authored: on the skiff,
`thatch` at 0.892 needed ×1.05, but `rough_wood` at 0.510 needed **×1.80** to
reach the 0.92 the palm spars had, and at ×1.0 the one dark solid on the boat
had a sheen on it.

## Application — three mechanisms, chosen by directionality

**Box projection (no UVs)** — for surfaces with no grain direction, or whose
pattern direction happens to match the world axes: bark on a near-vertical
log, a flat woven mat, ground. `TexCoord.Object → Mapping → Image Texture`
with `projection="BOX"`, `projection_blend=0.3`.

**The box-projection trap, measured on rev 3.4's deck:** box projection
picks its projection plane from the **face normal before the Mapping node
runs**. Rotating coordinates to lay image grain along a member therefore
makes every face normal to the rotated axis sample the image edge-on — a
streaked, stretched smear. **The only safe Mapping rotation under box
projection is about Z**, and even that only when no large face is normal to
a rotated horizontal axis. Grain cannot be made to follow an arbitrary
member this way; do not try harder, switch mechanism.

**Per-member UVs** — for every direction-critical surface: squared timber,
planking, anything with grain. Build the member's own frame and write UVs
from it (`uv_member` in the exemplar):

- `a` = the member's long axis, **measured per member**, never assumed
  (the noria spoke lesson, now in image space);
- side faces: `v = p·a` (grain along the member), `u = p·perp`, where
  `perp` is whichever of the two cross-axes lies in the face plane;
- end caps (|n·a| > 0.7): `u, v = p·b, p·c` — honest end grain;
- scale baked into the UVs; the material then reads `TexCoord.UV` with
  flat projection, so **one shared material serves every member** — the
  orientation lives in the mesh, not the shader.

UVs are written on the base mesh; bevel/displace modifiers interpolate them.

**Sweep UVs, off the ring stack** — for a lofted tube on a **curving** path: a
reed bundle, a cord run round a girth, a spar lying along a sheer. Neither
mechanism above reaches it. Box projection cannot make grain follow a curve at
all (the trap above), and `uv_member` assumes ONE straight member axis, so on a
curved member it lays the grain along a chord and smears both ends.

```python
bm.loft_shells(groups, uv_scale=(u, v))     # repeats per tile of arclength
```

`v` runs **along the sweep** and `u` **around the circumference**, both in world
arclength, so the number is repeats per tile. The ring stack already holds the
right parameterisation — `transport_frames` gave it a twist-free frame at every
station — so the UVs are *read off* the sweep rather than fitted to it. Taper is
free and correct: `u` is that ring's own perimeter, so the image converges with
the member instead of stretching. End caps get the ring's own plane.

**Two honest limits, both measured, both deliberate.** This is the canonical
statement of them: `forge/texturing.py:sweep_uvs` carries the arithmetic and the
numbers, and nothing else — recipe, docstring or build — restates them.

- **Density along the sweep is uniform on a straight member and only
  approximately uniform on a bend**, because there the outer longitudinal edges
  are longer than the centreline and the inner ones shorter. Measured on the
  skiff hull: 0.580–0.876 repeats per tile against an authored 0.700. Giving
  each edge chain its own arclength *was built and measured* and is worse — it
  makes every edge exactly 0.700 but stops the rings being iso-v lines, and the
  UV **area** ratio then runs 0.013–1.229 against a nominal 0.490, a 97× spread
  against 1.53×. Smearing a face to a fiftieth of its texture area beats 1.25×
  density nowhere.
- **`u` is folded, not cumulative**: it climbs to the far side of the ring and
  returns to zero, so the two faces meeting at the closing edge sample the same
  image column. Plain cumulative arclength leaves `perimeter × scale` against
  `0` — a visible seam unless the scaled perimeter happens to be a whole number
  of repeats, measured at 0.493 on a skiff waist bundle, half an image out. The
  fold mirrors the image across two lines, which is invisible on a stalk, grain
  or lay map whose subject runs along `v`. Snapping the perimeter to a whole
  number of repeats instead would keep it unmirrored and take the density with
  it: 0.70 → 1.42 repeats per tile at the waist and **7.3 at the horn tips**, a
  10× breach of the frequency ceiling below.

A set whose subject runs along **image-u** (rope lay, a plank's length) is laid
onto these UVs with `pbr_uv(rot_z=…)`, which turns the *image*, not the UVs —
one UV layer then serves every set applied to that mesh.

## What stays true from the rest of the corpus

- The **frequency ceiling** still applies: pick the Mapping/UV scale so the
  features you rely on are ≥ 2 shipped px, and check at ship size.
- **Registered pitch** still applies where a pattern must land on geometry
  (a plank seam on a deck edge): align the UV origin/scale, assert it.
- Tone is judged by measurement (`tone.py`, `context.py`), never in
  isolation; the retarget multiplier is the lever.

## Where these live

Promoted out of the timber post build on 2026-08-15, when
a reed-boat build became the second consumer:

| | |
|---|---|
| `mat.pbr` | box projection |
| `mat.pbr_uv` | flat, reads the mesh's UVs; `rot_z` turns the image |
| `bm.uv_member` | per-member UVs on a **straight** member |
| `bm.loft_shells(uv_scale=…)` | sweep UVs on a **curving** one |

The two node builders were 90% identical and promoted as one private body
(`mat._image_pbr`) behind the same two public names, rather than as two copies
moved sideways. `weather=` was added there in the same change: an optional
second target albedo mixed in where the height map is low, which is how a brief
asking for the worn end of a family gets it as variation inside ONE material
instead of a second material.

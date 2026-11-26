# Verification gates — read gates and tonal diagnosis

## Writing a read gate: shipped pixels, and the projection's cut

Two mistakes are easy to make in the same line, and the crusher's band gate made
both for four revisions.

**A legibility gate counts SHIPPED pixels, never render pixels.** The sheet is
scaled down by the prototype's `scale`, and `forge.contract.TILE_PX` (32) is what a
tile ships as, half the 64 it renders at
([spec-render-contract.md](spec-render-contract.md#projection)). `tiles * ppt` is a
number nobody ever sees. Import `TILE_PX`; it is pure Python and costs a `layout.py`
no dependency.

**And a model extent is not a screen extent.** `u = x` but `v = cos45*(y + z)`,
so anything measured along **y or z** projects to 0.707 of itself on screen and
only an extent in x survives whole. A gate that compares a y-extent straight
against a pixel count is out by `cos45` on top of the density error — together
5.66x, which is how the crusher's band gate read "36 px" for a break that
shipped at 6.4.

**Then check the gate is still asking the right question.** A number carried
across a redesign keeps its arithmetic and loses its meaning: the crusher's gate
was sized for one central groove that had to read as a *hole*, so it measured
how much groove floor the camera saw. When the rolls became staggered bands the
holes went away — the opposite roll's teeth stand behind every break — and what
had to survive was the bright/dark **rhythm** along the roll. Same arithmetic,
different question, wrong gate. **Replace such a gate, never delete it**, and
say in the comment what the new one measures and why the old question lapsed.

Judge the replacement by **looking**, in the GUI, at shipped size, over several
frames — a downsampled viewport grab costs a second. Back the look with the
axial luminance profile of the patterned part: its swing says whether the
alternation survives, and its frame-to-frame difference says whether the part
twinkles as it turns. On the crusher 7 sections held 86% of 5's modulation at
the same crawl, and 9 fell to 72% with crawl up 51% — which is what "the bands
mush into one striped cylinder" looks like as a number.

## What `tone.py` does NOT measure, and the trap in comparing its shares

**`tone.py` measures lightness and saturation. It says nothing about hue, and a
building can pass every row of its band while reading as one colour.** The crusher did,
for six revisions, and the review that finally caught it — "it reads as a single
gold hue beside vanilla" — is invisible to every number the gate prints.

**But do not reach for a hue-variety gate, because vanilla would fail it.**
Measured over opaque lit pixels, chroma-weighted circular concentration `w20`
(the share of chroma within 20° of the dominant hue):

| | neutral, sat<0.20 | mean chroma | dominant hue | w20 |
|---|---|---|---|---|
| `stone-furnace` | 0.019 | 0.205 | 42.8° | **0.989** |
| `storage-tank` | 0.055 | 0.129 | 34.3° | **0.997** |
| `boiler` | 0.109 | 0.096 | 42.6° | 0.876 |
| `assembling-machine-1` | **0.246** | 0.114 | 32.4° | 0.883 |
| crusher rev. 22 | 0.061 | 0.167 | 37.7° | 0.957 |

`stone-furnace` and `storage-tank` are **more** hue-concentrated than the
building that was reported as monochrome. There is no honest band to draw here,
so none is drawn and none should be.

**The measurable difference is near-neutral AREA, not hue.**
`assembling-machine-1` reads as several materials because a quarter of it is
essentially grey — 0.246 of its lit pixels under saturation 0.20 against the
crusher's 0.061 — and because 47.7% of it sits below luminance 0.20 against the
crusher's 27.6%. Grey plate is what throws warm parts into relief. A building
that reads as one material usually has no dark neutral mass, and the fix is to
find the thing that is honestly not the hero material and let it be grey.

Watch the coupling: the sprite's `saturation` is a mean over lit pixels, so
turning warm area neutral spends it directly. On the crusher, 5.7% of the sprite
going from warm iron to grey iron took saturation 0.433 → 0.382 on a 0.380
floor. **Buy it back on the warm side, the way vanilla does** — `a-m-1` holds
both a 0.246 neutral share and 0.405 saturation because its warm parts are more
saturated than ours, not because its greys are less grey.

**And `--stage occlusion` shares are shares OF THE FRAME.** Change `margins` or
`model_height` and every percentage moves without a pixel of geometry changing.
Convert to sprite pixels — `share × res_x × res_y` — before comparing two
revisions, and say which frame size each came from. The sample count is not
like-for-like either when the frame resizes, because the samples spread over a
bigger area.

## The edge line is reported, never banded

`tone.py` prints `edge`, the mean absolute four-neighbour Laplacian of Rec. 709 luminance, in 0
to 255 levels, over interior pixels with alpha above 200. It measures the frame at its own density
and again resampled to the shipped density, game size. Compare it between renders of one building,
never against vanilla. Nine vanilla machines from `forge diag vanilla-band`, measured on the 2.0.77
install at 64 px per tile (not re-measured on 2.1.23, where the assembling machine 2 is redrawn and the foundry is cut
into different layers), spread from 19.2 to 37.3 at sprite size and 28.7 to 53.5 at game size, with the oil
refinery, chemical plant and foundry at the low end
(`_workspace/evidence/codification-2026-10-11/grade/vanilla-edge.txt` in the store). A band round
that spread would pass the contact chamber without its grade, at 19.2 and 32.1, the oil
refinery's level (`docs/evidence/contact-chamber-composite-2026-10-09` in the control workspace).
The line also follows sharpening more than the grade's shading. Graded, the chamber measured 19.5
and 32.1 at sharpen 0, 27.4 and 37.5 at the default 0.05, and 41.5 and 46.0 at 0.15, which rang
on flange rims. The pixel filter of 1.0 took the default to 35.2 and 39.7.

## Diagnosing a tonal miss

**The tone bands and the height ratio are advisory.** A miss goes in the review package with its
cause. It is never by itself a reason to change an albedo, the sun, the grade or a proportion:
change a material only when the game-size image shows the fault the band points at, such as a
blown or muddy surface, or when the owner asks.

**`--preview` composites the SHADOW pass, so never read `p5` off it.** The
shadow lands as a near-black wing off the sprite's edge and `tone.py` counts it
as building — on a mud-brick house that read **p5 1.0** where the shipped
`base/0000.png` of the identical build read **p5 34**, i.e. the two images
disagreed about which direction the miss was in. Median, p95 and saturation
survive the composite well enough to iterate on; `p5` does not, because the
shadow *is* the darkest thing in the frame. Preview freely for shape and for
the bright end, then confirm every dark-end number on the base frame.

**`--preview` also composites the SHADOW-CATCHER PLANE, which sits at z = 0 and
hides every surface authored below it.** Anything a build sinks under the
ground line — a trodden hollow, a sump, a wheel rut, a cut channel — is
occluded by that plane in the preview and comes back as a hard-edged
**near-white hole** in the middle of the sprite, because the catcher's own
pixels are ~0 alpha over a white composite. It reads exactly like a blown
highlight and it is not one: the base pass hides the ground, so the same region
on `base/0000.png` is ordinary lit surface. A mud-brick house spent a
diagnosis on this — its swept yard path is authored to −0.070 so it reaches the
wet end of a stain ramp, and the preview showed a white tongue running from the
gate to the door that the shipped frame does not have. **Before treating a
bright region in a preview as a tonal miss, check its alpha**: near zero means
the catcher, not the material.

The same asymmetry sets which lever to reach for: a p5 that is too **high**
is almost never fixed by darkening an albedo that is already near black — it
wants more dark **area** (deeper reveals, bigger openings, real recesses), and
that is composition, not material.

**Locate the pixels before touching an albedo.** Raycast the projection onto
the shipped frame and read the object out of the hit — `y + z` is constant
along the view direction, so every pixel of `base/0000.png` has a closed-form
world ray and `scene.ray_cast` names the part that drew it: share, median and
p95 *per object*, plus the exact owners of everything above the sprite's p95.
Recipe and the two traps (sample every 2nd pixel; `bpy.data.images.load` is
display-referred — do not re-encode to sRGB): `docs/history/learnings/tone-and-light.md`.
Once a building's hot face is known, go there first instead of re-deriving it.

**Price an occluder deletion in bright RATE, not in area — the ratio picks the
fix.** For the collection that owns the growth, compute both: how much its area
grew, and how much its share of pixels above the band grew *per unit of its own
area*. Rate ≫ area means the surface was being **shaded** and the loss is
lighting, so the specular lobe pays; area ≫ rate is a share change and
composition can pay. The crusher's rev. 25 rolls grew **1.375×** in area while
their bright rate went **3.2×** (6.1% → 19.7%), which is why no amount of
re-composition was the answer — and re-adding the occluder would have re-buried
the read the deletion existed to buy. **Spread the resulting cut across every
material whose exposure changed**, not only the hottest: loading it all on one
drove that material's roughness under the base metal's and inverted the finish
hierarchy, where splitting it held the hierarchy *and* widened the crest-vs-core
value gap the build's own legibility gate measures.

**A tonal sweep does not cost a render.** `render()` and `preview()` share one
`rig.apply(spec, samples=128)` and one `_pass("base")`, so `--stage preview` at
default samples *is* the shipped `base/0000.png` — verified to the tenth on all
five tone numbers. Iterate on preview, then re-render frame 0 once at the end.

**Adding area moves p95 on its own.** A percentile counts pixels, so budget a
bright-material change in the same pass as any growth in dark area — and check
first whether a pending composition change already moves the share the right
way; that direction is free. Prefer a *roughness* opening on a wear metal to an
albedo lift. p95 over the band and saturation under it are usually the *same*
fault — a clipped pixel is desaturated by definition.

**A `hot_saturated` miss is a different fault from p95 and saturation.** A
building band caps the share of lit pixels with HSV value over
0.75 and HSV saturation over 0.6. A miss means a large area is bright, strongly
coloured and low in roughness, which is clean copper catching the key and
reading as glossy orange paint. Spread tarnish over more of the metal, raise
its roughness, and keep bright metal to rubbed edges and contact points.
Locate the owning surface first, as above. Do not retune the lights or the
grade to hide the share: that moves the median and p95 with it and leaves the
material as it was.

**Judge every building in context, never alone.** Value, saturation and size
errors are invisible against a flat backdrop and obvious next to a neighbour —
the igniter sat at twice vanilla's midtone luminance through four rounds of
review because it was only ever looked at on its own.

Run calibrate whenever you touch `forge/contract.py` or `forge/bl/rig.py`, and
paste its numbers into the reply.

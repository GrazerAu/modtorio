# Modelling — materials: tone, albedo and edges

## On a matte tier, the SHEEN is the midtone — not the albedo

Principled's default `Specular IOR Level` 0.5 is a 4% white reflection sitting on
top of whatever base colour is set. On a metal that is the point. On a big
**dielectric plane facing the key** — a mud roof, a plaster deck, a rendered
wall — it is most of what the histogram sees, and no amount of darkening the
albedo will move it. Measured on a covered canal: with the whole palette
scaled to 0.03 (albedo ≈ 0.012, effectively black) the sprite still rendered
**median 73.5**, inside the building band, on sheen alone.

So on any matte tier, **matte the dielectrics before you touch a colour** — set
the specular level to 0.05–0.2 on plaster, mud, unglazed ceramic, dry timber —
and only then sweep the albedo, which is now a lever instead of an addition. The
exceptions keep their sheen because the sheen *is* the material: glaze, faience,
wet clay, varnish, metal. `forge.bl.mat.matte` is the helper.

The corollary is a composition rule. A convex mass lit by this rig has **no
contrast the lighting can give it**: the key reaches a +Z face at sin 51° and a
−Y face at nothing, and the fill closes most of that gap, so two large planes of
one material render within a few points of each other. Vanilla's deep p5 and
bright p95 come from self-occlusion and from metal specular respectively;
a matte, convex, metal-free building has neither. Author the range **into the
material** — a bleached surface for the face that is meant to be the highlight,
a wet-silt cavity well below the body — and judge the result in context rather
than against a band that was measured on a different kind of object.

The same geometry works against whitewash. A coping, pier top or kerb faces the
key, so at its wall's own wash it renders as the sprite's brightest line and
loses its detail. Unless that top is meant to be the highlight, author its wash
at 0.6 to 0.7 of the wall face's; one temple build took three critique findings
before its copings, pier tops and kerbs were carried down.

Metal specular needs something bright to reflect. The contact chamber's metal
read as plastic until two large soft fills gave its curved surfaces a bright
reflection; its material node trees were not changed
(`docs/evidence/contact-chamber-composite-2026-10-09`). Light it with the chamber look
([body-grade.md](body-grade.md)) before changing a metal's roughness or colour.

## Solve an albedo against a measurement, and take the ratio in LINEAR light

Authoring "the deck must render the same as the wall" is a solve, not a
judgement: measure the region, decide the value it should render at, and scale
the albedo by the ratio. The render **is** linear in the albedo, so one step
lands it — but only if the ratio is taken in linear light.

`tone.py`, `PIL` and every screenshot report **sRGB-encoded** values, and sRGB
is a ~1/2.4 power curve, so a ratio read straight off those numbers
under-corrects by about a third. Decode first:

```python
lin = ((srgb / 255 + 0.055) / 1.055) ** 2.4
new = old * (lin_target / lin_measured)
```

Measured on a mud-brick house's rev 3.2: scaling the deck's authored albedo by
0.79 moved the region from 107.5 to 97.2 — an apparent 0.90 — while in linear
light it moved 0.1485 → 0.1201, i.e. 0.809 against the 0.79 asked for. Treating
the apparent ratio as real reads as a diminishing return that is not there and
costs a preview per attempt.

## An edge effect is a RATIO, and a thin member is all edge

`palm_boards(weather=)`, `timber(silver_color=)`, `rubble_stone(wear=)` and
every other pointiness-driven term lands on convex arrises — which is what
makes a 7 px beam *end* catch the key. On a member only a few shipped pixels
thick there is no flat left, so **the edge colour is the member's colour**.
Three parts of one building shipped wrong on this before it was written down: a
0.22-wide stele lit to near-white by the `wear` that serves the log ends beside
it; a 1.1 px thatch patch rendered as a pale card by a `weather` grey sitting
2.5× over its own base; and the same grey haloing a deliberately ragged eave,
which is almost entirely arris by construction. Author `weather` as a ratio to
the base — ~1.35× lifts an edge, 2.5× invents one — and drop `wear` toward zero
on anything under ~4 shipped px.

**And texture separates before value does.** Those two thatch patches measured
within 5% of the field's rendered luminance and still read as plastic sheets,
because they carried a gentler displace and a lower `variation` than the deck
they were cut into. A smooth rectangle on a fibrous field is a different
material at any albedo. When one region has to read as a variant of another,
match the relief and the mask strengths and step *only* the tone.

## Hue costs nothing in a cavity

A cavity colour is AO-driven, so it lands only on pixels that are already dark.
That makes it **the cheapest place on a building to put a second hue**: no area
share moves, no crest is touched, no silhouette changes, and p95 cannot see it.
`mat.metal(cavity_color=)` and `mat.timber(silver_color=)` exist for this.

Before them, `metal` derived its cavity as the base multiplied down, so every
material in a building came out the same hue *by construction* — the shadows
could only ever be the base. `building-doctrine.md § Lighting` has asked for ambient with colour in
it the whole time, and the material system could not deliver it. Verdigris
in wet bronze, blue-black scale in wet iron, cool silvering on weathered timber:
all real material behaviour, all free.

## Palette and material shares

A consumer project's palette and any recipe-driven surface shares live in its `STYLE.md` in the
content root. A standalone asset takes both from its brief.

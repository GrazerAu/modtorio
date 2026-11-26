# Asset library — parts: egypt, walls, metal and structural (`forge/bl/parts/`)

The `masonry`, `timber` and `cordage` families are `asset-library-parts-masonry.md`.

## `egypt`

Promoted out of the two canal gatehouses when the user's review of 2026-08-06
asked both of them to batter their walls and carry pylons. Pure-arithmetic half
(`BATTER_DEG`, `batter_inset`, `batter_top`) imports nothing, so a build can
state its massing in system Python.

| Function | Makes |
|---|---|
| `BATTER_DEG` | **the one batter angle for the mud tier**, 1:10 = 5.71°. Two buildings leaning at different angles read as a modelling accident, not as one architecture. 2.9 shipped px of lean on a 0.9-tile face — over the ~2 px an inclined edge needs, under where a wide building turns into a ziggurat |
| `batter_inset(height)` / `batter_top(x0,x1,y0,y1,height, faces=, lean_x=, lean_y=)` | how far the lean has got, as arithmetic — so a cap, a roll or a patch's re-cut plan lands **on** the leaning face instead of guessing where it went |
| `battered(x0,x1,y0,y1,z0,z1, faces=, lean_x=, lean_y=)` | a battered wall. **`lean_*` is not a convenience.** The batter is an angle, so its cost in width grows with height while the plan does not: a 0.27-wide pylon 1.06 tall loses 0.106 a side and tops out at 0.058 (an obelisk), and a 0.155-wide bridge pier goes negative. A member leans on the side that is a *face*; the side that is a *jamb* to an opening or a channel stays plumb |
| `pylon(cx,cy,half_x,half_y,z0,z1, faces=, lean_x=, roll_signs=)` | the Egyptian temple pylon: battered tower, torus roll down the named x arrises, flat cavetto-suggested cap. Returns `(tower, rolls, cap)`, unmaterialled. `roll_signs` exists because a pylon beside a channel rolls its **outer** arris only — the inner one is the jamb, and a roll there stands in the water |
| `canal_stub(section, lane=, along=, axis=)` | the frozen belt cross-section swept from a tile edge into a structure — the fix for a jarring canal-to-structure joint. Returns the two **bank** solids and never the trough: a structure draws above the belt sheet, so a stub carrying the bed lays dry clay over the water. Rules and the assert that replaces the aperture gate: `references/structures-geometry.md` |
| `corner_pylon(cx, cy, z_start=)` + `CORNER_*` constants | a slender (0.200-wide) corner tower, capped, **contained**: the caller insets `(cx, cy)` by `CORNER_HALF` so the outer faces sit exactly on its own footprint edges (2026-08-08 — the earlier corner-straddling scheme trespassed on plain canal neighbours and is dead). Batters on the outer faces only (all-face batter tapers a thin tower to a spike); based at `CORNER_Z0` = 0.105, above `aperture_top`, so the inboard plan hangs over the bank with no foot in the water. **Never slumped** — slump would carry the face across the edge. `z_start` cuts it at the item band for a splitter patch. Returns `(parts, top_z)` |

## `walls`

Wall **albedo authoring**, not geometry: a palette family colour taken to the
value and saturation a given surface ORIENTATION ships at. Promoted out of
two mud-brick builds on 2026-08-13 — both carried an
identical private `_authored`, and both derived the same deck / face_sun / wall
/ shade / reveal split. Serves `building-doctrine.md § What the band teaches`: a convex matte mass has no
contrast this rig can give it, so the range lives in the material and the split
is by which way a surface faces rather than by what it is called.

**The measured numbers are not in the module.** They are each tier's `wall`
block in its consumer's `<content>/<project>/style.json`, which `forge.style.compile_packet(build,
tier=...)` emits under `"wall"` — a sink value hardcoded in a parts module is a
second owner of a number style.json already owns. Pure Python, no bpy at module
scope, so derived albedos remain testable in system Python.

| Function | Makes |
|---|---|
| `authored(rgb, sink=0.84, warm=1.0)` | one authored albedo. Channels pushed away from their own mean by `warm`, then scaled by `sink`, clamped at zero. `sink` takes luminance out; `warm` puts the saturation back at the new luminance, because the darks carry the saturation number and a dark authored *neutral* drags the whole sprite's down — the pair of misses (a mud-brick house's rev 1: median 102.5 against 60-85, saturation 0.296 against 0.38-0.62) is what the two terms exist to fix together |
| `wall_albedos(wall_block, palette, overrides=None)` | a whole tier's `wall` block resolved to `orientation -> linear RGB`. A `{family, sink, warm}` entry goes through `authored`; a `{color: [r,g,b]}` entry is verbatim, because some surfaces are their own colour rather than a derivation — the mud tier's deck is a limewash *coat*, not a shade of the mud under it. `reveal` passes through. `overrides` is a shallow per-orientation patch merged before resolution (`{"shade": {"sink": 0.38}}` is one build's documented departure from the tier's measured 0.36), so a build's difference from its tier is visible at the call site instead of being averaged into the tier |
| `ORIENTATIONS` | `("deck", "face_sun", "wall", "shade")` — the derived four. `reveal` is deliberately not one of them: it is an absolute near-black beside the orientations, never a derivation of the family |

## `metal`
| Function | Makes |
|---|---|
| `grate(x0, x1, y, z, h, bars=)` | vertical bars across an opening |
| `strap(length, centre=, yaw=)` | flat iron strap |
| `band(radius, z)` | hoop round a round thing |
| `bolt_ring(radius, z, count=)` | bolt heads round a flange |
| `hinge(at, length=)` | strap hinge — reads as "this opens" even tiny |

**Every piece of iron must be doing a job you can name.** A band wrapping a
building while holding nothing reads as a strap around nothing.

## `structural`

Promoted from a crusher build's inline helpers. Materials and
collections are parameters (`None` = unassigned), so nothing in it knows about
any one building.

| Function | Makes |
|---|---|
| `collection(name)` | get-or-create a named scene collection, returns the name — set the semantic collections up front and pass the name to every `collection=` |
| `turned(w, d, h, at=, rot=, ...)` | box placed by **object transform**, so `rotation_euler` swings it about itself — `bm.box` alone bakes `centre` into vertices and swings about the world origin |
| `raked_x(w, t, p0, p1, ...)` / `raked_y(d, t, p0, p1, ...)` | plate spanning two points in YZ / XZ, rotation derived from the points — a raked member cannot land in the wrong plane the way a hand-typed euler can |
| `col_i(h, at=, tf=, tw=, ...)` | vertical I-column, flanges normal to X so the channel reads; give the web the darker iron (`web_material`) |
| `rail_i(length, at=, along=, ...)` | horizontal I-rail, `along="X"` or `"Y"`, flanges normal to Z — the top flange is a +Z face, one of the two that pay at this tilt |
| `bolt(at, axis=, ...)` | one domed bolt head driven into a member — the iron counterpart of `timber.peg`: says *fastened*, not *placed* |
| `bolt_arc(cx, cz, y, radius, count, ...)` | bolt heads round a circle standing in XZ (bearing cap, flange front) — `metal.bolt_ring` is the XY-about-Z form; this is the front-face counterpart |
| `spiral_ribbon(centre=, r0=, r1=, turns=, ...)` | flat spring ribbon spiralling in XZ — a mainspring is a flat strip; `bm.loft` sweeps a circle and reads as wire |
| `rake_in_mesh(ob, pivot, angle)` / `rake_in_mesh_x` | rotate a mesh about world Y / X through a pivot, **in vertex space** — for baked-centre parts; keeps Object coordinates world-aligned so grain doesn't swim |

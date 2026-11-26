# Asset library — parts: masonry, timber and cordage (`forge/bl/parts/`)

The `egypt`, `walls`, `metal` and `structural` families are `asset-library-parts-structural.md`.

## `masonry`

Two layers, and they do not mix. `course_square` and friends lay a course as
individual `bm.brick` **objects**. `coursed_run` lays a whole run as a **single
bmesh**. Both are optional geometric-detail helpers, not a requirement to
model every brick; solid masonry with mapped textures is the default.

| Function | Makes |
|---|---|
| `course_square(hw, z, h, depth=, gap=, per_side=)` | one square course; `gap` opens a front opening |
| `corbel_dome(rings, z, depth=, tilt=, overlap=)` | beehive from ring-laid blocks; returns `(blocks, top_z)` |
| `footing(hw, h, depth=)` | visible plinth course |
| `quoins(hw, z, h, size=, count=)` | dressed alternating corner stones; the object-per-block form, for a small building |
| `pinning(x0, x1, y, z, count=)` / `pinning_ring(radius, z, count=)` | chips wedged into the joints |
| `place(ob, angle, dx, dy)` | rotate a run and translate it **explicitly** |
| `seeded(salt)` | deterministic jitter source |

**Coursed rubble — a whole run as one mesh.** Promoted from a crusher build.

| Function | Makes |
|---|---|
| `coursed_run(u0, u1, axis=, sign=, out=, thickness=, z_bed=, height=, block=, seed=, below=, header_rate=, through_rate=, through_h=, z_top=, spread=, gallets=)` | one course of one wall, returns `(object, joints)`. Feed `joints` back as `below` on the course above and the perpends cannot form a running joint. Branches on `axis`: a flank's outer face stands in YZ and projects to zero width, so setback is cut to ±0.005 and the variety moves into top height (±0.35 of the course) and length (0.75–2.40 of `block`), which land in v. Headers and gallets are front/back only. `z_top` levels the course under its capping — half the top course otherwise stands *through* the iron sill |
| `corners_course(out_x=, out_y=, thickness=, z_bed=, height=, course=, leg=)` | all four corner stones of one course as one mesh, covering the corner square and returning down one wall, alternating per course. **This is what retires the arrayed quoin on a big wall** — an array is seven identical stones on the four most visible edges of the sprite, and it stands *beside* the runs rather than in them, so a short run opens a void behind it. `out_x` and `out_y` are separate because the flanks and the front can carry different batters |
| `course_widths(u0, u1, block=, seed=, below=, min_lap=, spread=, skew=, header_rate=, header_w=)` | **pure Python.** Widths that sum to the run length *by construction* — drawn, then normalised, never accumulated — plus the perpend positions. `min_lap` shifts a joint (`w[k]+=d, w[k+1]-=d`) so closure survives. `skew > 1` biases short, which is what rubble is; a uniform draw reads as one width with wobble |
| `course_beds(count, total, seed=, vary=)` | **pure Python.** `(bed_z, height)` pairs of unequal depth normalised to `total`, so the sill cap and the port head read their level out of the list instead of assuming `total / count` |
| `run_end(out_cross, thickness, axis=, course=, leg=)`, `quoin_face(course)` | **pure Python.** Where a run stops, and which wall this course's corner stone returns down |
| `stable_seed(tag, base=, span=)` | **pure Python.** CRC32, reduced. `hash()` on a str is salted per process, so a wall keyed off it is a different wall every render and a defect cannot be bisected. The reduction matters too: the sin-hash loses its distribution above ~1e6 |

`ARRIS = 0.011` is the bevel *and* the joint, and it sets the floor on every
other size in the module: anything under ~3× it is eaten by its own rounding,
which is why 0.032 gallets standing 0.010 proud rendered as brass studs.

**The arithmetic half imports nothing.** `stable_seed`, `course_beds`,
`course_widths`, `run_end` and `quoin_face` have no bpy and no bmesh at module
scope; the geometry functions import inside their bodies, the way build modules
do. `forge/bl/parts/__init__.py` imports no submodule eagerly for the same
reason. That is what lets `tests/test_masonry.py` check closure, stagger and
seed stability in system Python — and closure is where the bug was.

## `timber`
| Function | Makes |
|---|---|
| `beam(length, w, h, centre=, yaw=)` | squared timber, chamfered |
| `post(h, section, at=)` | upright |
| `brace(start, end, section=)` | raking brace between two points in XZ |
| `lintel(span, y=, z=, overhang=)` | heavy head over an opening, bearing onto the piers |
| `plank_run(x0, x1, y, z, count=)` | side-by-side planking |
| `shingle_ring(radius, z, count=, tilt=)` | overlapping shingle course round a dome |

## `cordage`

Rope, and the first module written under the detachable-object rule above
rather than after a second consumer asked. `lash` is a timber post build's
proven implementation moved wholesale, numbers unchanged; `coil` is new and
replaces three build-local coils that disagreed.

**Repeated turns are the read — but the resolvable feature is the BAND, not the
single ridge.** Measured 2026-08-15 against a timber post whose lashings
demonstrably read: one turn-to-turn pitch there is **0.86 shipped px**, far
under the frequency ceiling, while the binding as a whole is `turns × pitch` =
**2.16 px** of cord-coloured band across the timber. Gate the band. The
individual ridges are *expected* to be sub-pixel (0.6–1.7 px across the corpus)
and still earn their place: a smooth sleeve of the same width catches the key as
one flat highlight, and stacked turns break it into a chewed edge. That is a
texture argument, not a silhouette one, and it is the honest reason the noria's
ropes look like rope while the skiff's first deck coil — a single smooth loop at
1.50 px of band — read as a hoop.

| Function | Makes |
|---|---|
| `band_px(turns, rope_r, ratio=PITCH_RATIO)` / `band_ok(...)` | **pure arithmetic**, so a build asserts its rope constants in system Python. `turns × rope_r × ratio × 32`. The post ships at 2.16 px and reads; one loop is 1.50 and does not. Do **not** gate the turn-to-turn pitch — nothing in the corpus passes that and the things that fail it read fine |
| `lash(centre, axis, wrap_r, turns=2.5, rope_r=, seed=, cross=True, jitter=0.05)` | a binding: stacked helical turns plus one **crossing (frapping) turn** at right angles over them. `wrap_r` is set slightly UNDER the bound member's surface radius, and that is the whole bedding mechanism — no boolean, no shrinkwrap. Accepts an `(a, b)` ellipse for binding something that is not round. `jitter` breathes the wrap radius 5% so sixteen lashings are not one lashing sixteen times. Returns `[wraps]` or `[wraps, frapping]` |
| `coil(centre, turns=3.0, r_outer=, rope_r=, rise=0.35)` | rope flaked down flat on a deck or floor — a **spiral**, running inward one diameter a turn, so the face carries `turns` concentric ridges. A torus of the same size is a doughnut, and at 6 px a doughnut is a washer. `rise` lifts the inner turns slightly so it reads as flaked rather than machined. For rope **hung over a peg**, call `lash` with the peg as the axis instead: a hank in a bight is stacked turns, not a spiral |

`PITCH_RATIO = 1.8` — turns touch at 2.0, and 1.8 beds them into each other the
way a hauled-tight lashing does, which is what puts the ridge on the outline.

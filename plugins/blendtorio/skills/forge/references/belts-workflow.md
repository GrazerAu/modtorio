# Belts — rendering and judging the set

A transport belt is not a small building. `forge/contract.py` derives a frame
from footprint plus margins and absorbs the remainder into `shift`; a belt has
no margins to spend and no shift to hide in, because its sprite is one tile of
an unbounded run. Use **`forge/belt.py`**. The maths, the derivations and the
vanilla measurements live in that module's docstring — do not restate them here
or anywhere else.

The other belt references: **`belts-rows.md`** (what the sheet means to the
engine — row order, the twenty rows, patch anchors, the shadow),
**`belts-geometry.md`** (seams, the square ground, curves),
**`belts-ends.md`** (end blocks, the toe, the process),
**`belts-surface.md`** (the moving water — periodicity, phase, UVs, tone).

## Rendering the set

```powershell
forge render <b> --stage belt-geometry   # ALL 20 rows, no GPU
forge render <b> --stage belt                  # 20 rows x N frames
forge render <b> --stage belt --belt-rows east # prove it cheaply
forge render <b> --stage belt --belt-passes shadow
forge render <b> --stage belt --pack        # render, then pack -> out/<id>/<id>.png
forge diag belt-run <b> east --tiles 6       # one row down a run
forge diag belt-layout <b> --all             # rows against EACH OTHER
forge diag belt-layout <b> mockup --gif --zoom 2   # the set, animated, for a human
forge diag belt-vs-vanilla <b>               # 20 rows beside vanilla's
forge verify <b> --set render              # its flow check: every row flows downstream, or FAIL
forge scene reload <b> --belt north      # one row in the live GUI
python <content>/<project>/<variant-runner>.py -- <any of the above>    # once per material variant, when the project has one
```

**Run `--stage belt-geometry` before every belt render.** It builds all twenty
rows and asserts each presents the frozen cross-section at every boundary it
joins, in seconds and with no GPU spent. That handoff is the thing the design
calls load-bearing, and a curve that closes its own seam but not the straight's
looks perfect in isolation.

The build supplies `BELT` (a `BeltSpec`) and `build_belt(bspec, direction)`,
which clears and rebuilds the art for one row. Rebuilding per row rather than
rotating one object is what lets curves, starts and ends — genuinely different
geometry, not the straight at another angle — drop in without touching
`forge/bl/belt_render.py`.

**The model turns and the rig stays put.** This is the opposite of
`forge diag turntable`, and both are right: a turntable swings the *rig* because
building materials read Object coordinates and turning the model would
re-texture it, while a belt *wants* that — the sun and camera are fixed in the
game world, so a north-flowing belt must be the same casting seen from the same
side and lit by the same key. Object coordinates come round with the object, so
the material and the flow (down local +x) follow the yaw for free.

Everything except the camera and the resolution comes from `forge/bl/rig.py`
unchanged. A belt that lit itself differently would not be the asset that was
approved: check it by measuring the belt frame against the archived revision —
one canal belt reproduced rev. 1 at median 74.3 against 74.6 and p95 118.3
against 118.4.

## Judge the run, and judge it by measurement

`forge diag belt-run <build> <direction> --tiles 6` composites the
shipped cell down a run the way the engine does — one draw per tile, offset one
tile along flow, alpha-composited — at 1:1 and at shipped scale side by side.
A single cell cannot show what a belt is most at risk of.

But that only ever compares a cell with **copies of itself**. The thing a curve
or an end gets wrong is the handoff to a *different* row, so
`forge diag belt-layout <build> --all` lays rows out on the tile grid.
Its two canned layouts are **closed rings**, clockwise and anticlockwise: a loop
has no free ends, uses four curves each, and between them they cover all eight.
It also carries the four **tees** — a side line arriving from each direction, and
they are not the same picture, because the joining tile is nearer than the main
line arriving from the south and farther arriving from the north. Layout entries
take an optional 4th element, the render layer: `1` is the endings layer, drawn
over everything on the belt layer whatever its position, which is where a
`starting_*`/`ending_*` patch has to go.

**A dark artefact that survives a geometry change is the shadow until proven
otherwise.** `belt_layout.py --no-shadow` takes a second; three geometry fixes
were once spent on two black quarter-rounds that the shadow pass explained
(`belts-rows.md § The shadow is baked in`).

## Showing the set to a human

`forge diag belt-layout <b> mockup --gif --zoom 2` is the presentation
form and it is **not** a gate: the `mockup` layout packs every configuration —
both rings, a capped run each way, a tee, a tee on a curve — into one tile field
by their own extents, and `--gif` animates the whole cycle at **shipped size**,
then upscales by an integer factor with nearest neighbour so it is legible
without inventing a pixel the sprite does not have.

Two things it must keep doing, and both were mistakes first:

- **One palette for the whole loop.** Quantising each frame independently picks
  a different 256 colours per frame and the water — which is most of what moves
  — shimmers between palettes instead of flowing.
- **The mock-up uses `tee_full`, not `tee`.** The gate layout deliberately omits
  the side line's `starting_*` patch to show the pessimistic case, which leaves
  an uncapped straight showing its own unlit interior. In game a line's first
  tile always draws its start patch, so a mock-up without it shows a
  configuration that never occurs.

GIF delays are stored in hundredths of a second, so a 16-frame cycle that should
run 16.7 ms per frame runs at 20 and the loop is **20% slow**. Nothing to fix —
it is the container — but never read a speed off the GIF.

**`forge diag belt-vs-vanilla <b>` puts frame 0 of every row beside vanilla's row
of the same index**, each cell out of the packed sheet and labelled with its row
number, direction and role. The twenty rows are positional — nothing in the sheet
names them — so the index *is* the identity: this is the only way to see that a
set is complete, correctly ordered and the right *shape*, and the picture to open
when a row looks like it is drawing another row's art. It is what showed the end
rows were full tiles where vanilla's are thin bands.
Place at one tile east = `ppt` px right and one tile north = `ppt · cos(tilt)`
px **up**, and draw far-to-near.

Two traps in reading any composite:

- **Place at sub-pixel offsets.** A north–south run steps `cos 45` of a tile,
  which is 45.25 source px at 64 px/tile — not an integer. Rounding to whole
  pixels puts a quarter pixel of mismatch at every boundary and *draws a seam that
  is not in the sheet*. The east–west run, whose step is exactly 64 px, stays
  clean and is what gives the artefact away.
- **A seam you can see in a downscaled preview may not exist.** Take the
  luminance profile along the run and read the Fourier amplitude at the tile
  frequency. On one canal belt that is **1.4 levels on north and 1.0 on east**,
  out of 255, against ticks that looked obvious by eye. Measure before changing
  geometry. (It was 0.44/0.15 before the ground was squared; the squaring
  stretches the north row's texture 1.41x along flow, which is the correction,
  not a regression.)

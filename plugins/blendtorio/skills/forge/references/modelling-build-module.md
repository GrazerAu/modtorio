# Modelling — anatomy of a build module

## Anatomy of a build module

### Single file — up to ~2x2, a few hundred lines

`<bundle>/builds/<build-id>.py`, in this order:

1. **Docstring, ~10 lines.** What the building is, its footprint, the drive in
   one line, and a pointer to the bundle's `brief.md`. Someone opening the file
   cold should know what they are looking at before the first constant.
2. **SPEC.**
3. **Constants, grouped per assembly.** Pure Python. Every derived number is
   computed, not pasted, and each `assert` sits immediately after the numbers
   it guards — an assert three screens from its inputs is an assert nobody
   updates.
4. **Module-level helpers.** Never nested inside `build()` — a nested helper
   cannot be imported by a test, so it never gets one.
5. **`build()` as orchestration** — one call per assembly, each landing its
   objects in its own semantic collection. If `build()` is placing individual
   vertices, an assembly function is missing.
6. **`CLEARANCE_ALLOW` and animation constants** at the end.

```python
from forge.contract import EntitySpec, Margins, Projection

SPEC = EntitySpec(
    id="my-thing",          # the Factorio entity id, with hyphens
    mod="__my-mod__",       # the mod whose graphics/entity/ ships the sheets
    tiles=(2, 2),           # footprint, from the prototype
    model_height=1.8,       # tiles, approximate is fine
    frames=1,
    passes=("base", "shadow", "glow"),
)

def build(spec):
    from forge.bl import bm, mat
    ...
```

`build()` creates geometry only. The rig — camera, sun, ground, render settings —
is applied separately by the renderer, so a build cannot accidentally change its
own sprite dimensions.

Import `forge.bl.*` **inside** `build()`, not at module top level. The module is
also imported by the packer in system Python, which has no `bpy`.

### Package form — hero buildings

A 4x4-class building with a drive train does not fit in one file. It becomes a
package, `<bundle>/builds/<build-id>/`:

- **`__init__.py`** — SPEC, `build()` as pure orchestration, `CLEARANCE_ALLOW`,
  animation constants, and a manifest comment listing one line per module so
  the package's shape is readable from its front door.
- **`layout.py`** — **pure numbers only.** Shared datums, both-sided windows,
  asserts. No bpy at module scope, so system Python can import it and
  `tests/` can check the arithmetic without Blender.
- **One module per assembly** — `drive.py`, `masonry.py`, `hopper.py`, ...
  each ~300 lines max.

The rule that makes the split work: **assemblies communicate only through
`layout.py` datums. An assembly module may import `layout`, never a sibling.**
The moment `drive.py` imports `hopper.py` for a coordinate, the two are one
module again with a file boundary drawn through it, and neither can be rebuilt
alone.

When an assembly file outgrows ~300 lines, the overflow is vocabulary wanting
promotion to `forge/bl/parts/` — not a sub-sub-module. Deeper nesting hides the
generator a second build would have reused.

`bpy` imports stay inside functions, in every module of the package, for the
same reason as the single-file form.

**A `layout.py` past a few hundred lines is a flat namespace and a redefinition
in it is silent.** A temple build gained a thatch `BUNDLE_H = 0.22` eight
hundred lines above a court `BUNDLE_H = 1.02` that had been there since rev 1;
Python kept the second, the roof built five times its intended height, and
nothing said so until an assert on the evaluated mesh caught it. Prefix a new
datum with the assembly that owns it (`COURSE_H`, not `BUNDLE_H`) and grep the
stem before adding one.

### Comments state constraints, not history

A comment states a constraint the code cannot show — a bound and its
consequence. The both-sided window is the house pattern: state the `>` bound
and the failure it prevents, the `<` bound and the failure *it* prevents, the
chosen value between them, then assert.

Banned in build modules:

- **Revision history** — "rev. N", "used to", "was", "up from", "gone with".
  That narrative belongs in the bundle's `log.md`; at most a one-line pointer
  stays in the module.
- **Review anecdotes** — those belong in the build's own log, not here.
- **Restated doctrine** — tone targets, percentile mechanics, projection math.
  Link the owning reference; a paraphrased copy drifts.

Target comment density is 15–25% of lines — the kettle's ratio.
A crusher's pre-package monolith hit 60% and became
unnavigable: the constraints were in there, but buried under history and
doctrine, which is the failure this section exists to prevent.

Assert messages describe the failure in render terms, not math terms: "the
pair reads as two smooth drums", not "delta below epsilon".

### Getting the footprint right

Read the prototype in the mod. Use `tile_width`/`tile_height` when set; otherwise
`ceil(selection_box)`. Do not infer it from the existing sprite's dimensions —
existing art overhangs its footprint by design.

### Frames, glow and emissive materials

Moved to `references/glow-and-emissive.md` — frame/glow pass structure,
`mat.ember` vs `mat.emissive`, pulse/phase animation, and measured brightness.

## Generators — `forge/bl/bm.py`

| Function | Makes |
|---|---|
| `box(w, d, h, centre=, bevel=)` | axis-aligned box, sits on `centre.z` |
| `revolve(profile, segments=)` | lathes an `(r, z)` profile around Z |
| `cylinder(r, h, z=)` | shorthand revolve |
| `tube(r_outer, r_inner, h, z=)` | open annulus — chimney, pipe stub, rim, collar |
| `arc_band(r_in, r_out, depth, start_deg=, end_deg=)` | annular sector standing in XZ — a brick arch over an opening |
| `perimeter_wall(outline, spans, openings, thickness=, batter=, outset=, closed=)` | **a building's walls as ONE mesh** — battered shell round a plan outline with mitred corners, parapet steps and openings in run length `s`; coping is a second call with `outset`. See `walls.md` |
| `revolved_opening_wall(profile, openings, thickness=, u0=, u1=, segments=)` | **a revolved wall with ARBITRARY holes, as ONE mesh** — an arch through a cone or a drum. `openings` are closed `(u, z)` outlines with `u` in radians (`geom.arch_outline` authors the usual one); the surface is partitioned on the outline's own edges, the cells inside are never emitted, and the region is extruded **radially**, so jambs, soffit and sill arrive with it. No boolean, no `bpy.ops` |
| `spur_gear(teeth=, module=, width=, phase=, bore=, spokes=, twist_deg=)` | **true involute** spur or helical gear; profile math in `forge/gear.py`, full parameter list in `references/asset-library-primitives.md` |
| `loft(points, radii, segments=)` | circle swept along a path, parallel-transport framed |
| `rivet(r, h, at=, axis=)` | domed rivet head |
| `rivet_line(count, start, end, ...)` | evenly spaced rivets |
| `shade_auto(ob, angle_deg)` | sharp edges by face angle |
| `set_material(ob, mat)` | replace an object's material |
| `spin_driver(ob, turns=, frames=, axis=)` | seamless looping rotation |
| `gear_turns(teeth, teeth_per_cycle=1)` | revolutions that advance a whole tooth |

`revolve` is the workhorse. Anything turned on a lathe comes from it: domes,
bezels, gauge rims, knobs, flanges, chimney courses, hub caps, feet.

The generator rules (bmesh not `bpy.ops`, no booleans, origins on the axis,
gears mesh by module) are in `modelling-house-rules.md § In a build module or generator`. Pitch radius is
`module * teeth / 2`.

### Adding a generator

Put it in `bm.py`, keep it free of `bpy.ops`, give it a docstring saying what it
is *for* in Factorio-building terms, and add a row to the table above. If it
produces something that can rotate, make the origin land on the axis.

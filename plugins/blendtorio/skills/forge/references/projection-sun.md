# Projection — sun and calibration

## Sun

The sun shines from due west, so every cast shadow runs due east: 0 deg on
screen, with no north or south component. This is the user's standard.
Changing the azimuth needs the user's ruling; a calibration result does not
override it.

`forge/sun.py` holds the only copy of each value. The sun's strength and colour, the fill, the
world and the rest of the scene are in [spec-scene.md](spec-scene.md).


| Value | Degrees | Sets |
|---|---|---|
| `SUN_AZIMUTH` | 0 | the light's travel along +x, from the west |
| `SUN_ELEVATION` | 51 | the body key, in every pass except the shadow |
| `SHADOW_ELEVATION` | 51 | the cast shadow, whose reach is then 1.15 times the caster's screen height, vanilla's reach. An asset's `shadow_sun_elevation_deg` replaces it for that asset. |
| `SUN_ANGLE` | 1 | the key's angular diameter on the body |
| `SHADOW_SUN_ANGLE` | 1 | the key's angular diameter in the shadow pass, which sets the cast shadow's soft edge and the penumbra a shadow frame holds |

The body takes the shadow pass's sun: 51 degrees with a 1-degree disc. The user ruled on
2026-11-07, after comparing the Plantation under both: "use 1° sun at 51° and update the skill to
ensure this is used for all future models too". The former 35-degree, 6-degree body key blurred
self-shadowing beside vanilla and lit the roofs flat. A source that preserves its own lighting
carries the same `FORGE_Sun`; `rig.validate_preserved_sun` refuses any other.

Vanilla shadow sheets fall off from 90 to 10% alpha within a few pixels: at 64 px per tile, 3 px on
the storage tank and 4 to 11 px under the oil refinery's stacks. A 1-degree disc gives the 5x5
kettle 4 px, where 6 degrees gave 24 and read blurred beside vanilla in game. The measurement is in
the control workspace's `docs/evidence/mixer-liquor-sim-2026-10-18`.

### The vanilla reference

Vanilla's electric poles declare each wire end and its shadow as screen points
(`connection_points`). The engine draws wire shadows between those points, so
they state the vanilla sun as numbers. `calibrate.py` reads them from the
game's `entities.lua`. The median over the small, medium and big poles' 36 ends
runs at -0.3 deg on screen (+ is down the screen) and reaches 1.15 times the
end's screen height. The standard's 0 deg is 0.3 deg from that median.

Forge measures `calib_pole`, a tile-wide column 4 tiles tall. The long axis of
its shadow gives the angle, and the half-alpha tip over its screen height gives
the reach. A pole-thin caster does not work, because the sun disc
leaves it no umbra far out and its shadow fades before the tip.

Current match, rendered under contract v4 with the 1-degree shadow disc: angle +0.02 deg against
the standard's 0, reach 1.14 against vanilla's 1.15. The renders and the command are in
[spec-render-contract.md](spec-render-contract.md#calibration).

`--sun-az`, `--sun-el` and `--shadow-el` override the sun for one run, so
calibration is a sweep rather than an edit-and-rerun loop. Give a sweep render
its own `--out` and measure it with `calibrate.py --out <dir>`, so it does not
replace the standard calibration render. `calibrate.py` derives the pole's
shadow frame under the sun the render recorded.

### Superseded references

- The declared `shift` of `storage-tank-shadow.png` is the offset between two
  differently sized frames, not a light direction. It gives azimuth -46.6.
- The second-moment axis and elongation of the storage-tank shadow blob gave
  azimuth -12.6 and elevation 35. The blob's shape is the tank's, not the
  light's. On `calib_pole` that sun measures +8.6 deg and reach 2.10: about
  10 deg down the screen and 1.8 times vanilla's length.

### One caster only

Only `FORGE_Sun` may cast shadows. The shadow pass hides every other light,
keyed visibility included: the fills and any other `FORGE_` light a build adds,
such as the canal's bank sun. A light left on there puts an offset silhouette
into the shadow, or changes the catcher's penumbra alpha where only it reaches. The fill
also has shadow casting disabled, so it casts none on the body in the base pass.
`calibrate.py` counts shadow blobs and fails on more than one.

### What the source casts

The rig casts every shadow under the calibrated sun, and the engine sets its strength. The
`shadow-source` model gate enforces the first two rules. `shadow-reach` fails a shadow its frame
would cut and notes a caster above `model_height`.

- **The source carries no shadow of its own.** No ground plane, shadow catcher or painted shadow,
  and no shadow opacity setting. A flat sheet on the ground beyond the footprint darkens the
  catcher under it. Tag a working-state light `forge_glow_only`; the render refuses any other
  light the rig does not own.
- **Helpers cast nothing.** A stirrer, collider or proxy hidden in the viewport is still a
  shadow caster until it is disabled for render.
- **`model_height` is the tallest point**, flues, chimneys and masts included. The shadow frame's
  reach is derived from it.
- **Declare overhang.** The brief states how far the mesh passes the footprint on each side
  ([briefs.md](briefs.md)). The shadow frame carries one tile of pad; past that, set
  `shadow_margins` on that side.
- **One shadow frame** unless the silhouette visibly changes outside the body. Parts that move
  inside the body's own shadow do not animate it.
- **Judge the shadow in game beside a vanilla storage tank.** Its edge and darkness match the
  tank's. The probe is `shadow_probe_all.py` in the evidence directory above. Shadow numbers in
  runtime Lua come from the pack's wiring, never from hand edits.

## Sun stamp

Every building render records the sun that lit each view and pass. `run.py`
writes `render-setup.json` beside the frames, and each pass record holds `sun`:
`azimuth_deg`, `elevation_deg` and `angle_deg`, read from the evaluated
`FORGE_Sun` after the pass's first frame (`rig.observed_sun`). The shadow pass
records the shadow elevation and every other pass the body elevation, so one
render records the azimuth, both elevations and the angle. A rotated sweep
records the same three values, from `sun.pass_sun`, in each pass's
`frame.json`.

The packer refuses a pass that shows no sun, or whose sun differs from
`forge/sun.py` by more than 0.001 deg in any value. `sheet.pack` reads
`render-setup.json` and `sheet.pack_rotated` compares `frame.json`. A change to
any value in `forge/sun.py` therefore stops every sheet rendered before it from
packing until its build is re-rendered. `sheet.sun_problems(spec, out)` lists
the stale passes without packing.

A `render-setup.json` written before the stamp (2026-10-05 to 2026-10-11) has
no `sun`, but holds the lamp's `matrix_world` and `angle` under
`lights.FORGE_Sun`. `sun.recorded_sun` recovers the stamp from them, so such a
render packs if its lamp held the current sun and is refused with its old
values if not. A render with neither record, including every render made
before 2026-10-05, is refused. All of those predate the sun change of
2026-10-10.

A bundle's own render script writes the same record when it renders a variation itself.
A belt or structure render writes `sun.json` in each pass directory, holding
the same `sun` record read after the pass's first frame. It is written after
the pass's last frame, so a pass that stops part-way has none.
`sheet.pack_belt` and `sheet.pack_structure` refuse a pass whose stamp is
missing or differs, the shadow pass included, against the asset's
`shadow_sun_elevation_deg`. `sheet.belt_sun_problems` and
`sheet.structure_sun_problems` list the stale passes without packing.

## What calibrate.py checks

The frame, density, registration and tilt checks are in
[spec-render-contract.md](spec-render-contract.md#calibration). The sun checks:

| Check | Method | Tolerance |
|---|---|---|
| pole frame | `calib_pole` shadow frame against the contract's, derived under the recorded sun | exact |
| shadow angle | `calib_pole` shadow long axis against the standard's 0 deg; vanilla's median is printed for reference | ±0.25 deg |
| shadow reach | `calib_pole` tip / screen height against the pole wire shadows | ±0.08 |
| shadow count | `calib_tank` connected components | exactly 1 |

The angle tolerance comes from the measurement's repeatability. At azimuth 0 and
128 px per tile, six `calib_pole` renders (32, 64, 128, 256 and 512 samples on the
GPU, 128 on the CPU) measure +0.02 to +0.04 deg, and at most 0.05 deg at alpha thresholds
64 to 191. 0.25 deg is five times that. The measured angle moves 0.63 deg per
degree of azimuth, so the check fails an azimuth of ±0.5 deg (measured +0.34
and -0.29) and passes ±0.25 deg (+0.19 and -0.12). Vanilla's -0.3 median
falls outside the tolerance, because the target is the standard, not vanilla.
The recorded set at the standard 64 px per tile reads +0.00 deg; the sample and
azimuth sweep has not been repeated at 64.

Run it and paste the numbers whenever you change `contract.py`, `rig.py` or `sun.py`.

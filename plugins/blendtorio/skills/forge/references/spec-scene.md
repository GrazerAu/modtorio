# Scene standard

Every pass renders from the standard scene, and an authoring session should work in it. The
scene has three tiers. Invariants are fixed by the build's contract or by the engine, and any
difference fails. Defaults are applied by the rig, and a project may set different ones.
Pinned overrides are an approved build's saved lighting or compositor, declared on its spec.

`forge/scene.py` holds every value on this page and the comparison, with no `bpy`.
`forge/bl/rig.py` builds the scene from those values, and `forge/bl/standard.py` reads the
evaluated scene back and checks it.

## Setting up and checking the scene

`forge.bl.standard.setup(spec, defaults=None, samples=128)` applies the rig (`rig.apply`) with
the effective defaults, checks the result and raises `ValueError` naming every problem. Use it
wherever a scene is set up for rendering or review outside the render stages.

`forge.bl.standard.check(spec, defaults=None, reason=None)` compares the current scene with the
standard and returns `ok`, `problems`, `contract_problems`, `notes` and the `pinned` parts. It reads the evaluated
scene, so a parent, constraint or driver that moves the camera or sun counts. `defaults` are the
effective defaults; `None` means the engine's. A pinned build without a `reason` gets the note
`pinned override declares no reason`.

`forge scene check <build>` (`scripts/scene_check.py`) runs the check on each declared view of a
build after `rig.apply`, as the render stages load it, and exits 1 on any problem:

```powershell
forge scene check calib_tank
```

`--source <candidate.blend>` checks a saved candidate in place of the pinned source.
`--defaults <file.json>` applies a project's defaults. The result goes to
`<store>/work/<id>/scene-check/scene-check.json`. A build states the reason for a pinned
override in its module attribute `SCENE_PIN_REASON`.

`--contract-only` exits 1 for camera, frame, output, holdout, colour-management and lighting
contract failures. These include a missing or incorrectly directed sun, a wrong sun disc, a
shadow-casting fill and invalid preserved lighting. It still reports differences in look
defaults without failing on them. The production scene gate uses this mode. The full check
without the flag fails on every problem. Project defaults and valid pinned overrides remain
available for differences in look. Direction follows [projection-sun.md](projection-sun.md).

`rig.apply` sets the camera's local pose, so a parent saved on `FORGE_Camera` survives it and
moves the evaluated camera. The check reports that as `invariant camera.pose`.

## Invariants

Any difference from these fails the check, and no project or build setting changes them.

| Part | Standard |
|---|---|
| Camera | object `FORGE_Camera`, `ORTHO`, sensor fit `HORIZONTAL`, no lens shift, clip 1 to 400 tiles |
| Camera pose | tilted `projection.tilt_deg` about X, 100 tiles back along the view axis, centred on the frame (`scene.camera_pose`) |
| Scale | `ortho_scale` is the frame width in tiles, so one pixel is `1/ppt` of a tile |
| Frame | the contract's resolution (`contract.geometry`), 100 percent, square pixels, no render border |
| Output | 8-bit RGBA PNG on a transparent film |
| Passes | `base`, `shadow`, `mechanism`, `glow`, `tint`, `smoke`; a declared pass outside the set fails |
| Holdouts | no `FORGE_` object is a holdout; a holdout casts no shadow; a pass tag (`forge_passes`, `forge_holdout_for`, `forge_caster_for`) names only passes in the set |
| Colour | view transform `Standard`, look `Medium High Contrast` (Blender's name for it varies by version), exposure 0.30, gamma 1.0, no curve mapping, display `sRGB` |

The camera, scale and frame follow from the declaration through the render contract. Pixels per
tile, tilt and margins are spec fields, and the contract derives the rest. The look is Standard
because Factorio art is graded flat and contrasty to read at 32 pixels per tile.
[projection-interiors.md](projection-interiors.md) explains why a holdout must not cast and must
not carry the `FORGE_` prefix.

## Defaults

`rig.apply` applies these. `forge.scene.engine_defaults()` returns them, and `forge/scene.py`
records how each was measured against vanilla.

| Part | Default |
|---|---|
| Sun | `FORGE_Sun`, a SUN lamp, strength 8.6, colour (1.0, 0.930, 0.822) |
| Sun direction and disc | from `forge/sun.py`, see [projection-sun.md](projection-sun.md) |
| Fill | `FORGE_Fill`, an AREA lamp that casts no shadow, strength 78, colour (0.72, 0.80, 0.96), size 3.5 and position (1.6, -1.2, 1.0) times the footprint's longer side |
| World | a ground, horizon and sky gradient over view height -0.55 to 0.55, stops at 0, 0.46 and 1: (0.300, 0.212, 0.140), (0.540, 0.480, 0.408), (0.400, 0.470, 0.620), strength 0.78 |
| Ground | `FORGE_Ground` at the origin, a shadow catcher unseen by diffuse and glossy rays, sized to the sun's reach and soft edge plus 2 tiles on each side |
| Grade | the body grade inputs of `forge.scene.GRADE_PARAMETERS`, compared when the scene has a forge grade node ([compositing.md § Group inputs](compositing.md#group-inputs)) |

### Project defaults

A project may set these keys, which `forge.scene.PROJECT_KEYS` lists: `sun_strength`,
`fill_strength` and `ambient_strength` (a number from 0), `sun_color`, `fill_color`,
`ambient_sky`, `ambient_horizon` and `ambient_ground` (three values from 0 to 1), and `grade`
(grade input names to numbers, merged over the default grade).

`forge.scene.defaults(project)` returns the effective defaults. It raises on an invariant key,
an unknown key or a malformed value. `rig.apply(spec, defaults=...)` and `standard.setup` apply
them, and `check` compares the scene with them.

The sun's direction and disc stay with `forge/sun.py`. The contract sizes every shadow frame from
them and the packer checks each pass's sun stamp against them, so a project value would clip its
shadows and fail its packs.

## Pinned overrides

A digest-pinned open-scene `BlendSource` may keep parts of its saved scene. Each replaces its
defaults for that build, and the invariants still apply.

`source_lighting="preserve"` keeps the saved light energies, colours, poses and world nodes. The
saved scene must contain visible `FORGE_Sun` (SUN) and `FORGE_Fill` (AREA) lights, a non-casting
fill and a Background connected to the active World Output. Further fills are lights named
`FORGE_Fill...`; none may cast ([compositing.md § Passes](compositing.md#passes) gives the passes
a fill lights). The sun direction and disc angle must match `forge.sun`, and a mismatch
fails without repairing the source. The renderer checks the evaluated sun after each frame,
including parent poses and constraints, and a declared shadow-only elevation is checked against
that pass's sun. World Background Strength inputs must be unlinked and have no assigned action,
NLA or driver controls on their exact RNA paths. Unrelated animation remains valid.
`source_lighting="forge"` refreshes the standard lights and world.

`source_compositor_passes=None` keeps the saved compositor on every pass. A tuple of unique
declared pass names restricts it to those passes; `("base",)` keeps a body grade off every other
pass ([compositing.md § Constraints](compositing.md#constraints)). An empty tuple bypasses it on
all passes. Pass contexts restore the original compositor group and enable flag on success and
failure. A pass that keeps the saved compositor
raises before rendering when any group node in it, at any depth, has no node tree, because
Cycles would write every frame opaque black and the review would record it as passing.
`grade.build` replaces the grade group of its default name, so grading a second scene in one file
empties the first scene's group (`e8596df`).

The check skips the pinned defaults and instead reports each preserved-lighting check that fails,
as `pinned lighting: <reason>`. It still requires the Forge sun direction and disc, a
non-casting AREA fill and the standard ground.

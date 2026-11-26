# Glow and emissive

Authoring the `glow` and `tint` passes: frame structure, materials, animating a pulse, and
measuring the shipped brightness. [compositing.md § Passes](compositing.md#passes) gives the
lights, world and holdouts each pass keeps.

## Build a working-state glow (e.g. a firebox)

Flame geometry without a cold physical counterpart sets
`object["forge_glow_only"] = True` ([compositing.md § Passes](compositing.md#passes)).
Do not set this on ember beds or lamps whose unlit solid must remain visible.
Muting emission alone leaves black flame silhouettes and false cast shadows.

Working-only volume domains and local fire lights use the same flag. A
Principled Volume is not an EMISSION node: muting surface-emission nodes alone
cannot extinguish it; hide its domain.

Every pass refuses to start while a renderable LIGHT is neither `FORGE_*` nor
tagged (`forge/lights.py`): an untagged light would put a second key and a
second shadow into the sprite. The usual offender is Blender's factory-startup
point light surviving into a hand-built `.blend` (cone kiln r3, 2026-09-11).

1. `frames=1` on `base`, N frames on `glow`, wired through
   `working_visualisations`. Use `pass_frames`:

```python
frames=1,
passes=("base", "shadow", "glow"),
pass_frames=(("glow", 16),),
glow_role="working",            # fire goes out when idle
glow_filename="fire.png",
glow_light=GlowLight(intensity=0.55, size=5.0, color=(1.0, 0.55, 0.22)),
```

   `glow_role="layer"` instead for something permanently lit (a radium port).
   `glow_filename` feeds both the Lua and the packer, so they cannot drift.
2. Use `mat.ember()`, not `mat.emissive()`, for anything that should be cold
   when off. The `base` pass mutes all emission, so an `emissive()` part has
   no surface in the idle sprite, while `ember()` keeps a lit coal surface
   under its fire. `mat.emissive()` is only right for a source the base
   sprite never shows bare. The one exception is an Emission node labelled
   `render.SURFACE_EMISSION`, a surface's colour rather than a light: the
   base pass keeps it and the glow and tint passes mute it. Its
   material must carry `render.SURFACE_VIEW` for the scene's view, as
   `forge.bl.heat_pipe` does: the base, glow and tint passes raise on a
   missing or stale record, a node inside a group counting for every
   material that nests the group.
3. Place the source where its own body is visible to the camera directly. A
   hidden source draws only its light on the surfaces round it (see below).
4. Animate with `mat.pulse`, phase-stagger multiple materials, never one
   material shared by several lamps.
5. Author brightness by rendering and measuring, never by computing
   `color * strength`.

## Recipe-tinted emission: the `tint` pass

A sight glass or viewport showing whatever fluid the running recipe carries is
a `tint` pass, not a glow. Tag its emitters `ob["forge_passes"] = "tint"`; that
removes them from every other pass. The pass renders their emission alone, so
lamps and radium dials stay out of it, and packs as a recipe-tinted working
visualisation ([compositing.md § Combining the layers](compositing.md#combining-the-layers)).
`tint_channel` (default `"primary"`) names the tint channel, and the colour comes
from the running recipe's `crafting_machine_tint`. A layer drawn only by tint
draws nothing in game under a recipe that sets none, so the consumer's prototype
gives its graphics set a `default_recipe_tint` for those recipes. Set `tint_preview` to
that default, or to a typical recipe colour when every recipe sets one, so
review composites show what the game draws.

Glass in front of a tinted emitter is opaque at zero bounces. Keep it out of
the pass by membership, for example `"base,shadow"`.

End a tint member 5 mm inside any holdout face it meets. A member face in the
plane of a holdout face is a ray tie: Cycles breaks it the same way for one
scene, but the outcome depends on the BVH, so it changes as other parts move.
The chamber's pump fluid ended in the faces of its end bosses, and the west
cap dropped out of the tint on frames 23, 32 and 37; seed and denoise did not
change it (`docs/evidence/contact-chamber-composite-2026-10-09`, "Pump
flicker").

## Recipe-tinted surfaces: `tint_mode="lit"`

Product heaped in a bin, coloured by whatever the running recipe makes, is a
lit tint. The pass renders its members lit, every other solid a holdout that
still casts on them, and ships their luma as a normal-blend working
visualisation that the engine multiplies by the `tint_channel` colour, as
vanilla's chemical-plant liquid is. Tag the members
`ob["forge_passes"] = "base,shadow,tint"`, so the idle machine shows them
untinted in the base and the working layer fades in over them. Give them a
neutral material whose value is the one the recipe colour should have: the
layer is the render's luma times that colour, so a dark heap stays dark under
any tint.

## Several tint passes: `tints`

The `tint_*` fields declare the `tint` pass. Each further tint pass is a
`TintPass` in `tints`, with its own members, channel, mode, preview and file. Its
name is `tint-<label>`: list it in `passes` and tag its members with it.

```python
from forge.contract import EntitySpec, TintPass

passes=("base", "shadow", "glow", "tint", "tint-ore", "tint-flame"),
tint_mode="lit", tint_channel="primary", tint_preview=(0.90, 0.55, 0.30),
tints=(
    TintPass("tint-ore", channel="secondary", mode="lit", preview=(0.62, 0.45, 0.32)),
    TintPass("tint-flame", channel="tertiary", mode="glow", preview=(1.0, 0.85, 0.6)),
),
```

```python
ingot_heap["forge_passes"] = "base,shadow,tint"
ore_lumps["forge_passes"] = "base,shadow,tint-ore"
flame_tongue["forge_passes"] = "tint-flame"
```

- `filename` defaults to `<name>.png`. `check_sheet` refuses two passes with one
  name or one output file, a split pass's tiles included, and a `tint-*` pass
  without a `TintPass`. Rendering refuses an object tagged into two tint passes.
- The scene check blocks a tag naming an undeclared tint pass, a tint pass in
  `passes` that no object's `forge_passes` names, and, in a build that renders
  `base`, a member of a tint pass missing from `passes`. A variant without `base`
  may leave tint passes out.
- Each pass draws its own members. Another tint pass's member is a holdout in it
  when it is a surface: a lit tint's member, or one the base draws. A glow tint's
  member the base does not draw, a flame, is hidden, as the glow's flames are
  ([compositing.md § Passes](compositing.md#passes)).
- Each pass ships as its own working visualisation with its channel's
  `apply_recipe_tint`. Lit tints come before the glow, glow tints after it, each
  group in `passes` order.
- The consumer's `default_recipe_tint` gives a colour for every channel a tint pass uses.

## The rules

### What the glow pass draws

The glow pass renders at the spec's `glow_bounces`, 4 by default, the contact
chamber's setting. The layer draws every emissive surface the camera sees and the
emitters' light on the surfaces round them. The base pass renders with emission
off, so that light is counted once.

- On the chamber, 4 bounces held all but 8 of the pixels that 16 or 100 light.
  Over 0 bounces they added 9 % lit pixels and 0.3 % light, because its lamps
  and dials are small (`docs/evidence/contact-chamber-composite-2026-10-09`).
  A fire spills far more, and the layer adds it to the body whenever the
  machine runs: judge it on `sheet.working_composite()` at game size.
- `glow_bounces=0` keeps only the emitters' own surfaces. Every build rendered
  before 2026-10-11 used 0; its next render gains the spill, so compare that
  glow with the shipped one before installing it.
- A whole surface glowing in the layer means a material that should not emit
  has a nonzero `Emission Strength` on its Principled BSDF. The base pass zeroes
  that input, so only the glow layer shows it. Set it to 0.

Placement rules:

- A source tucked behind a pier, a log end or a wall draws no body, only its
  light on the surfaces the camera sees, and the base pass is byte-identical
  either way. Nothing catches it but a visibility assert or a glow frame you
  actually look at.
- Place the source where its own body reads. Its spill onto a nearby face
  follows at 4 bounces; a cast shadow shows only as a gap in that spill.
- Occlusion is the ordinary `y + z` arithmetic (`projection-interiors.md` § Seeing inside
  a building). Assert the source against the feature that would hide it.
- An object hidden from the glow pass does not occlude it, so the glow draws
  through it. An object whose `forge_passes` omits `glow` stays in the pass as
  an unlit occluder only when its `forge_holdout_for` names `glow`
  (`forge/lights.py`).
- A source seen through a slot or a tunnel is clipped by the tunnel's depth: a
  45° ray drops exactly the depth it crosses, so the visible strip is the
  opening shifted **down** by that depth. Deeper light, less of it seen.

An N-frame glow can also run the sheet past `contract.SHEET_MAX_PX` on its own
while the one-frame base sits comfortably inside it. **Derive `line_length`
from the frame size and the glow's count** (`check_sheet` rejects the spec, but
only if someone reads the message). The order of fixes is in
[sprite-memory.md](sprite-memory.md#sheet-size-limit).

### Animating an emissive

`mat.pulse(m, frames, base=, amp=, harmonics=, phase=)` keyframes emission
strength into a seamless loop: every harmonic's period divides the frame count,
so frame 0 and frame N are identical by construction. Deterministic, no random,
so a re-render reproduces the same fire.

Give several materials different `phase` values and the bed flickers instead of
the whole firebox breathing in unison. Three things about that:

- **`phase` is in RADIANS.** It is applied as `sin(2*pi*h*t + phase*h)`, so a
  shift of a fraction `f` of the loop is `2*pi*f`; a raw `0.37` moves a source
  by 5.9% of a loop, not by a third of one.
- **It keyframes the MATERIAL, not the object.** Two lamps sharing a material
  share one pulse and flicker in lockstep, which is the "one object breathing"
  that counter-phase exists to prevent. N counter-phased sources need N
  materials, even when they are identical.
- **Don't space phases by `1/n` of the loop** if the harmonics share a factor
  with `n`, since thirds put every 3rd harmonic back in phase, and equal spacing
  reads as one wave travelling across the building anyway.

### Authoring an emitter's brightness: measure, never compute

**`mat.ember` does not render at `color * strength`.** Measured on two
buildings at four different scalars, the pixel comes back **~1.54×** the
arithmetic. So the loop is: author, render one glow frame, read the peak
channel, scale the COLOUR, re-read. Two traps in that loop:

- **Read the pulse's peak, not frame 0.** `mat.pulse` re-keys strength to
  `base * (1 + amp * wave/norm)`, which is only ×1.000 at frame 0 for a source
  at phase 0 and reaches ×1.12 or more elsewhere in the loop.
- **Leave headroom for the composite.** `draw_as_glow` is ADDITIVE over the
  base sprite, so a glow that merely stays under 255 on its own still clips
  once the base under it is added. Target the glow's own peak at ~200/255.

Scale the **colour**, never the strength: `animation.py` re-keys strength every
frame, so a strength lowered in the material file is silently undone.

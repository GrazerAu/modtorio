# Glow and emissive

Read when: authoring a `glow` or `tint` pass, an emissive or recipe-tinted material, a pulse, or
an emitter's shipped brightness. The lights, world and holdouts each pass keeps are in
`render-compositing.md`.

## Build a working-state glow

Flame geometry without a cold physical counterpart sets `object["forge_glow_only"] = True`. Do
not set it on ember beds or lamps whose unlit solid must stay visible. Working-only volume domains
and local fire lights use the same flag; a Principled Volume is not an Emission node, so hide its
domain.

Every pass refuses to start while a renderable light is neither `FORGE_*` nor tagged
(`forge/lights.py`). The usual offender is Blender's startup point light left in a hand-built
`.blend`.

1. Declare one frame on `base` and N on `glow`:

   ```python
   frames=1,
   passes=("base", "shadow", "glow"),
   pass_frames=(("glow", 16),),
   glow_role="working",            # fire goes out when idle
   glow_filename="fire.png",
   glow_light=GlowLight(intensity=0.55, size=5.0, color=(1.0, 0.55, 0.22)),
   ```

   `glow_role="layer"` is for something permanently lit. `glow_filename` feeds both Lua and packer.
2. Use `mat.ember()` for anything cold when off: the base pass mutes emission, so an `emissive()`
   part has no surface in the idle sprite. The one exception is an Emission node labelled
   `render.SURFACE_EMISSION` (a surface colour, not a light); its material carries
   `render.SURFACE_VIEW` for the scene's view.
3. Place the source where its own body is visible to the camera.
4. Animate with `mat.pulse`, one material per lamp, phases staggered. Hot metal that moves carries
   its own heat instead
   ([finish-cooling-metal.md](../../model/recipes/finish-cooling-metal.md)).
5. Author brightness by rendering and measuring, never by computing `color * strength`.

A lit opening is warmer than the material round it, not only brighter: author the emitter hue
deeper than its light, because sRGB pales a bright linear colour.

## Recipe-tinted emission: the `tint` pass

A sight glass showing the running recipe's fluid is a `tint` pass. Tag its emitters
`ob["forge_passes"] = "tint"`, which removes them from every other pass. `tint_channel` (default
`"primary"`) picks the `crafting_machine_tint` colour. The consumer's prototype sets a
`default_recipe_tint` for recipes with none; set `tint_preview` to that default so review
composites match the game.

- Glass in front of a tinted emitter is opaque at zero bounces; keep it out by membership
  (`"base,shadow"`).
- End a tint member 5 mm inside any holdout face it meets. A coplanar face is a ray tie whose
  result changes as other parts move.

## Recipe-tinted surfaces: `tint_mode="lit"`

Product in a bin coloured by the running recipe is a lit tint. Its members render lit, every
other solid is a holdout that still casts on them, and the luma ships as a normal-blend working
visualisation the engine multiplies by the channel colour. Tag members
`ob["forge_passes"] = "base,shadow,tint"` and give them a neutral material at the value the recipe
colour should have.

### Masking a lit tint

To tint only patches of a surface the base draws, add a Value node labelled `forge_tint_switch`
(`render.TINT_SWITCH`). The renderer sets it to 1 in every tint pass and 0 elsewhere and restores
the saved value after.

- Mix Shader: the authored BSDF first, a Holdout second, factor switch x mask x Light Path
  `Is Camera Ray`. Keep the camera-ray term so bounce light is unchanged.
- Make a shared material single-user first. Never key or drive the switch.
- Run the `holdout-ties` gate after adding a mask.

## Several tint passes: `tints`

Each further tint pass is a `TintPass` in `tints`, named `tint-<label>`, listed in `passes`, with
its members tagged by that name.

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

- `filename` defaults to `<name>.png`. `check_sheet` refuses duplicate names or files and a
  `tint-*` pass without a `TintPass`; rendering refuses an object in two tint passes.
- The scene check blocks a tag naming an undeclared tint pass, a declared tint pass with no
  members, and a member missing from `passes` in a build that renders `base`.
- Another tint pass's surface member is a holdout; a flame member is hidden.
- Lit tints pack before the glow and glow tints after it, each with its channel's
  `apply_recipe_tint`. The consumer's `default_recipe_tint` covers every channel used.

## What the glow pass draws

The glow pass renders at `glow_bounces` (4 by default): every emissive surface the camera sees and
the emitters' light on surfaces round them. The base pass has emission off, so that light counts
once. A fire spills far more than a lamp; judge it on `sheet.working_composite()` at game size.

- A whole surface glowing in the layer means a non-emissive material has a nonzero
  `Emission Strength`; set it to 0.
- A source tucked behind a pier or wall draws only its spill, and the base pass is identical
  either way. Assert the source's visibility against the feature that would hide it.
- An object hidden from the glow pass does not occlude it; one whose `forge_passes` omits `glow`
  stays as an unlit occluder only when `forge_holdout_for` names `glow`.
- A source seen through a slot is clipped by the slot's depth: the visible strip shifts down by
  the depth it crosses.
- An N-frame glow can push the sheet past `contract.SHEET_MAX_PX`; derive `line_length` from the
  frame size and count (`render-output.md`).

## Animating an emissive

`mat.pulse(m, frames, base=, amp=, harmonics=, phase=)` keys emission strength into a seamless,
deterministic loop.

- `phase` is in radians: a shift of fraction `f` of the loop is `2*pi*f`.
- It keys the material, so N counter-phased sources need N materials.
- Do not space phases by `1/n` of the loop when harmonics share a factor with `n`.

## Measure an emitter's brightness

`mat.ember` renders about 1.54 times `color * strength`. Render one glow frame, read the peak
channel at the pulse's peak frame (not frame 0), scale the colour, and re-read. Target the glow's
own peak near 200/255, because `draw_as_glow` adds over the base. Scale the colour, never the
strength: the animation re-keys strength every frame.

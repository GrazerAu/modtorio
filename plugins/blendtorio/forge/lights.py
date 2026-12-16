"""Which lights may reach a rendered pass. Pure Python, no bpy.

A scene light is legitimate only if the rig owns it (`FORGE_*`) or the build
declared it a working-state effect (`forge_glow_only`, which `render._pass`
hides from every shipped pass). Anything else -- Blender's factory-startup
point light is the usual culprit -- adds a second key and a second cast shadow
to a sprite Factorio draws with exactly one.
"""

from __future__ import annotations

GLOW_ONLY = "forge_glow_only"

# The same idea one step further out. A smoke volume is not a light and not a
# solid: it belongs in neither the base nor the glow, because it occludes
# rather than emits. `render._pass` hides it from every other pass and renders
# it alone, with the body switched to holdout so the stack still cuts into it.
SMOKE_ONLY = "forge_smoke_only"


def effect_only(ob) -> bool:
    """Whether `ob`, a Blender object or any mapping of its ID properties, is a working-state
    effect (`GLOW_ONLY` or `SMOKE_ONLY`): drawn in its own pass and never a solid, so the
    construction, mounting and clearance checks skip it."""
    return bool(ob.get(GLOW_ONLY, False) or ob.get(SMOKE_ONLY, False))

# Generic pass isolation. Values are comma-separated pass names so Blender ID
# properties remain easy to inspect and edit in the UI. Legacy glow/smoke tags
# are still understood by the renderer.
#
# A declared object is hidden from every pass outside `forge_passes`, with two
# exceptions it names itself. In `forge_holdout_for` passes it stays as an
# occluder: a holdout in mechanism and smoke, an unlit solid in glow. In
# `forge_caster_for` passes it stays unseen by the camera but still shadows and
# lights the rest, so moving parts split out of a static base keep their
# shadows on it.
PASS_MEMBERSHIP = "forge_passes"
HOLDOUT_FOR = "forge_holdout_for"
CASTER_FOR = "forge_caster_for"

# The raw pass of a build with `EntitySpec.carried_shadow`: the body, as `base` draws it, on every
# mechanism frame with the mechanism's members unseen but casting. It ships in the mechanism layer
# (`forge.carried_shadow`), so it is never in `EntitySpec.passes`.
RECEIVED = "received"


# A build's recipe-tinted passes: the default `tint`, and each further one named `tint-<label>`
# (`forge.contract.TintPass`). The name is also the members' `forge_passes` tag.
TINT = "tint"
TINT_PREFIX = TINT + "-"


def is_tint(pass_name: str) -> bool:
    """Whether `pass_name` names a recipe-tinted pass."""
    return pass_name == TINT or pass_name.startswith(TINT_PREFIX)


def tint_memberships(value) -> frozenset[str]:
    """The tint passes a `forge_passes` value names."""
    return frozenset(name for name in pass_names(value) if is_tint(name))


def pass_names(value) -> frozenset[str]:
    """Normalize a Blender ID-property value without importing bpy."""
    if value is None:
        return frozenset()
    if isinstance(value, str):
        values = value.split(",")
    else:
        values = value
    return frozenset(str(v).strip() for v in values if str(v).strip())


def stray_lights(objects, prefix: str) -> list[str]:
    """Names of renderable LIGHT objects that are neither rig-owned nor tagged."""
    return sorted(
        ob.name for ob in objects
        if ob.type == "LIGHT"
        and not ob.hide_render
        and not ob.name.startswith(prefix)
        and not ob.get(GLOW_ONLY, False)
    )


def require_no_stray_lights(objects, prefix: str) -> None:
    stray = stray_lights(objects, prefix)
    if stray:
        raise RuntimeError(
            f"stray light(s) {stray} would render into the sprite: the rig owns "
            f"lighting. Delete them, or tag an intentional working-state light "
            f'ob["{GLOW_ONLY}"] = True.'
        )

"""Finish roles in Blender: assign them by name and judge the rendered parts (`forge.materials.roles`).

`assign(objects, roles)` writes each matched object's role to `forge_finish`, clears a stale one
from an object no pattern matches, and records the role table on the scene. A build's own finish
step reads `ob["forge_finish"]` to set its per-part properties. `check()` judges every rendered
part of the current scene by name, so a part added after the table was written fails by name,
and one added after the finish step ran fails as stale.

A rendered part is geometry a camera pass shows: not hidden from render or only in hidden
collections, not the rig (`FORGE_`), not a glow-only or smoke-only effect, and not an object
whose pass membership is the shadow alone.
"""

from __future__ import annotations

import bpy

from forge.lights import GLOW_ONLY, PASS_MEMBERSHIP, SMOKE_ONLY, pass_names
from forge.materials import roles as table

GEOMETRY = ("MESH", "CURVE", "SURFACE", "META", "FONT")


def rendered(ob) -> bool:
    """Whether `ob` is a part a camera pass shows."""
    if (ob.type not in GEOMETRY or ob.hide_render or ob.name.startswith("FORGE_")
            or ob.get(GLOW_ONLY, False) or ob.get(SMOKE_ONLY, False)):
        return False
    if ob.users_collection and all(c.hide_render for c in ob.users_collection):
        return False
    passes = pass_names(ob.get(PASS_MEMBERSHIP))
    return not passes or bool(passes - {"shadow"})


def assign(objects, roles, scene=None) -> dict:
    """Write each object's finish role from `roles`, `(role, name patterns)` rows, first match
    wins; return `{"counts": {role: n}, "unmatched": [names]}`."""
    rows = table.validate(roles)
    scene = scene or bpy.context.scene
    counts, unmatched = {}, []
    for ob in objects:
        role = table.match(ob.name, rows)
        if role is None:
            if table.PART in ob:
                del ob[table.PART]
            unmatched.append(ob.name)
            continue
        ob[table.PART] = role
        counts[role] = counts.get(role, 0) + 1
    scene[table.DECLARED] = table.dumps(rows)
    return {"counts": counts, "unmatched": sorted(unmatched)}


def parts(scene=None) -> dict:
    """`{name: role or None}` for every rendered part of `scene`."""
    scene = scene or bpy.context.scene
    return {ob.name: ob.get(table.PART) or None for ob in scene.objects if rendered(ob)}


def check(scene=None) -> dict:
    """`forge.materials.roles.check` over the scene's rendered parts and declared roles."""
    scene = scene or bpy.context.scene
    return table.check(parts(scene), table.loads(scene.get(table.DECLARED)))

---
name: technique/origins-transforms-parenting
kind: technique
status: canonical
intents: origin, set origin, pivot, parenting, parent an object, transforms, rotation, place a part, matrix_world, spins about the wrong point
impl: forge/bl/bm.py
last_verified: 2026-08-13 (against bm.attach, bm.box/revolve construction, scripts/integrity.py, and every plain-reparent site)
summary: In code, origins are constructed, not set, and parents use bm.attach. In a live session, Apply Scale, Set Origin and Make Parent are allowed. matrix_world is stale until the view layer updates.
---

# Origins, transforms and parenting

WHAT
: Where a part's pivot is, how it gets placed, and how it hangs off another
  part.

APPLIES WHEN
: Anything that spins, anything parented, anything placed away from the world
  origin.

DO NOT APPLY
: To a static part built where it stands. Not everything needs a transform.

## PREFERRED METHOD — construct the origin, do not set it

**In a build module or generator, `bpy.ops.object.origin_set` is used nowhere.**
Instead, a generator that can spin is written so its local mesh coordinates are already
centred on the rotation axis: `revolve`, `cylinder` and `tube` build their rings
around Z; `spur_gear` puts the origin on the rotation axis so animating is one
driver.

Placement is then a **translation of the emitted object**:

```python
ob.location = (x, y, z)          # as a clockwork crusher's drive module places its parts
```

Never bake a rotation offset into the vertices of something that will spin —
that is what keeps `bm.spin_driver` a single-axis rotation.

**Two traps that follow from this:**

- **A generator that grows from `z = 0` is originated on its axis, not centred
  on it.** `revolve` extends upward from the origin. If you need the midpoint at
  the origin, offset the geometry, not the object.
- **`bm.box` bakes `centre` and `yaw` into its vertices** — deliberately, so
  object space stays aligned with world space for the procedural materials. A
  later `rotation_euler` on such a part therefore swings it around the *world*
  origin. Build at the origin and place by transform when a part needs a free
  rotation.

## In a live session

On a visible `.blend` the operators are allowed, run with a
`bpy.context.temp_override` that names the object and its selection:

- Object > Apply > Scale (`bpy.ops.object.transform_apply(scale=True)`). It
  refuses mesh data shared by linked duplicates ("Cannot apply to a multi
  user", measured on 5.2.2). Its Isolate Multi User Data option
  (`isolate_users`) gives each object its own copy and ends the sharing.
- Object > Set Origin > Origin to 3D Cursor
  (`bpy.ops.object.origin_set(type="ORIGIN_CURSOR")`), with the cursor first
  snapped onto the rotation axis.
- Object > Parent > Object (Ctrl P, `bpy.ops.object.parent_set(type="OBJECT",
  keep_transform=True)`). The child kept its world position in the 5.2.2 test.

Afterwards check that scale reads (1, 1, 1), that the part turns in place
about its origin through a full turn, and that children keep their world
positions. Within one script, `matrix_world` is stale after a move in a live
session too, so call `bpy.context.view_layer.update()` before reading it.

## Parent with `bm.attach` in code, never plain assignment

```python
bm.attach(child, parent)
```

It sets `child.parent` and then
`child.matrix_parent_inverse = parent.matrix_basis.inverted()`, which reproduces
"Keep Transform" without needing a depsgraph update — a headless build has no
cheap way to force one. **`child.parent = p` on its own applies the parent's
location a second time.** Dozens of call sites, such as a clockwork crusher's rolls and countershaft modules.

**Three plain-reparent sites exist, and only one of them is argued for.** An
earlier draft of this recipe said there was one; there are more, and two are in
the file this recipe cites as its own implementation:

| Site | Status |
|---|---|
| A water wheel build's `assemble` module | **Justified in a comment.** The children's transforms are in model space and the root is meant to *reinterpret* them — `world = root_matrix @ child_basis` with an identity parent inverse. |
| `forge/bl/bm.py:1038` (gear hub), `:1049` (spoke strap) | **Uncommented**, inside `spur_gear`, and therefore in every gear build. Both children are built at the origin, so the parent inverse is identity either way and the result is the same — but nothing says so, and a future edit that moves the parent would break them silently. |
| `forge/bl/belt_render.py:123` | Commented as deliberate. |

A consciously justified departure is not evidence against the rule. Two
uncommented ones inside the shared generator are a latent bug waiting for the
first `spur_gear` call whose parent is not at the origin.

## `matrix_world` IS STALE INSIDE `build()`

Blender evaluates object matrices lazily, so an object whose `.location` was set
earlier in the same `build()` call still reports a stale `matrix_world` until
`bpy.context.view_layer.update()` runs. **A containment or bbox walk that trusts
it silently checks every placed part at the origin** — it does not error, it
passes. `forge diag integrity` sidesteps this correctly by taking
`evaluated_get(dg).matrix_world` after `dg.update()`.

AVOID BY DEFAULT
: In a build module or generator, `bpy.ops.object.origin_set`,
  `bpy.ops.object.transform_apply` and every other operator route.
: Reading `matrix_world` inside `build()`.

EXCEPTIONS
: The water wheel reparent above, and only with the same reasoning written
  down beside it.

VERIFY
: `forge render <build> --stage clearance` — the placement
  gate, ~2 s, no rig, no GPU. It is the stage that actually **builds** the
  scene; `--stage geometry` does not.
: `forge diag integrity <build>` — loop closure is
  where a mis-parented or off-origin spinning part surfaces, as frame-0-vs-frame-N
  vertex drift. There is no direct gate on transforms or parent inverses.

PROMOTE
: Already `canonical`. `bm.attach` is a reusable API with many call sites.

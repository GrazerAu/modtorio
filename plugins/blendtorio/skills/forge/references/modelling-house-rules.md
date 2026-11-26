# Modelling — the house rules

## In a live session

A candidate authored in a visible `.blend` ([blend-workflow.md](blend-workflow.md)) uses whichever
Blender tool gives the best result at game size. The [technique plan](briefs.md#technique-plan)
names that tool for each element before modelling starts.

- **Every Blender modelling tool is allowed.** Edit-mode operators, the Bevel, Boolean,
  Subdivision, Solidify and Weighted Normal modifiers, curves with a bevel profile, Geometry
  Nodes, sculpting and UV unwrapping are all legitimate. `forge find "<technique>"` returns the
  recipe for each. The bans under [In a build module or generator](#in-a-build-module-or-generator)
  do not apply here.
- **Run an operator with its context stated.** Over MCP, set the mode, the active object and the
  selection in the same snippet, or wrap the call in `bpy.context.temp_override(...)`. An operator
  run in the wrong mode does nothing and reports success.
- **Check the evaluated result after a modifier or operator.** The evaluated mesh is closed with
  normals out, the object's scale is applied, and a Boolean cutter is hidden from render and
  declared to the clearance sweep (`technique-boolean-cut.md`).
- **No visible part ships as an untouched primitive.** A cube, a plain cylinder or a flat plane
  reads as a blockout at any size. Give each part the taper, thickness, lip, seam or break its
  manufacture would leave. Delete blockout shapes once the form is agreed. Do not dress them or
  build round them.
- **Every hard edge that survives at game size carries a bevel or chamfer wide enough to catch
  the key.** Size the bevel by the material. Machined and sawn parts take a narrow, crisp one.
  Cast, beaten and worn parts take a wider, uneven one. One soft radius on every edge reads as
  modelling clay, and no bevel reads as a box.
- **Build the hardest element first, to finished quality.** Prove the one element the building
  is recognised by in a close-up and at game size before modelling the rest
  ([form checkpoint](blend-workflow.md#form-checkpoint)).
- **Add each part finished.** Before writing a part, read its technique plan row's `Finish` and
  build its section, material, wear and game-size detail in the same edit. Reach for a finished
  part builder from the project's shared parts before a raw box or cylinder; keep raw primitives
  for parts hidden at game size. After adding it, look at its close-up: a seam, a gap where it
  meets the body or a flat colour shows there first.
- **`forge review` fails plain parts.** Each object covering at least 16 game-size pixels that is an
  untouched primitive, has only untextured materials, or is box-like with its hard edges
  unbevelled is a blocking finding unless
  `review.json` `plain_parts` waives it with the owner's words
  ([build-contract.md](build-contract.md#review-declaration)). The packet's `parts/` close-ups
  show each flagged part and each plan row's part. The aggregate richness rows stay advisory: a
  row far from the vanilla peers needs a reason in the brief.

## The house rules

These apply to every route. Each prevents a recorded failure (evidence in
`docs/history/learnings/`), not a matter of taste:

- **Use modifiers; without them every form is a faceted box or a straight lathe.**
  SUBSURF, BEVEL, SIMPLE_DEFORM, DISPLACE, SOLIDIFY, ARRAY, CAST and SMOOTH evaluate the same
  headless and in the GUI (verified on 5.1.2 under `-b`). In code, add them through the data API
  with `forge.bl.mod`. `mod.worn()` is the standard used-metal stack.
- **Damage belongs in the mesh.** A bump map leaves the outline dead straight,
  which is the clearest CG tell at this density. `mod.displace` dents the
  silhouette itself — and it can only move vertices that exist, so check the
  subdivision level against the noise scale, and judge the silhouette.
- **A displace cannot author a SPECIFIC feature, only a field.** Masking one
  with a vertex group to place "a chip", "a knock", "a break" gives a
  displacement of `strength × weight × (texture − mid)`, and Blender's CLOUDS
  texture does not reach either end of 0–1 — sampled along one short arris on
  a mud-brick house it ran 0.85–0.95, so the field handed over **a seventh of
  the amplitude it was given**, whatever that amplitude was. Two consequences.
  A `*_AMP` datum for a masked field is a **ceiling, not a depth**, and an assert
  that bounds it against a shipped-pixel floor is measuring the wrong quantity:
  that one cleared 2 px while delivering 0.4. And a mask that is *flat* across
  the whole feature (there, a front-face fade rather than a lobe) produces a
  uniform inset of the outline, which is invisible by construction because
  nothing is left un-dented to see it against. A named feature that has to read
  goes in the profile, as mesh.
  - Corollary, and it kills the obvious fix first: **a weight field is painted on
    the BASE mesh and only interpolated by the subsurf**, so it exists only where
    the base mesh has rows. An extrusion's end face has none — `bm.opening_wall`
    spans the extrusion axis in one step — so a lobe centred anywhere along that
    axis paints **zero weight on every vertex** and the feature silently vanishes.
    Dump the group's non-zero weights before believing any placement.
- **A surface is ONE mesh — extrude it, do not stack solids to fake it.** "No
  booleans" is not a licence to build every wall as a pile of boxes, and rev 1
  of a mud-brick house read the two rules as the same rule: its facade was
  twelve overlapping slabs plus a dark plug per opening. Three things break
  when you do that, and only the first is cosmetic — a displace opens every
  internal joint into a visible crack, because neighbouring solids wander
  independently; a procedural material reads **per object**, so an N-piece
  facade is N slightly different walls; and each piece costs its own modifier
  stack. Build the panel and extrude it: `bm.opening_wall` partitions the
  rectangle on the openings' own edges, drops the cells inside a hole and
  extrudes the face region, so the reveals arrive from the same operation and
  the result is one manifold solid. Exact, and no boolean anywhere near it. A
  **curved** wall, or an opening that is not a rectangle — an arch through a
  cone — is `bm.revolved_opening_wall`: the same partition, on a lathe profile.
  A building's whole perimeter, battered corners and parapet steps included, is
  `bm.perimeter_wall`: one partition of the developed wall.
  Openings that look into the same space share ONE dark solid behind them — a
  plug per opening sits at a different depth on a battered wall and reads as
  holes punched at random depths.
- **A roofline has one parapet height and section** unless the brief names a step. A range whose
  parapet stands higher or lower than the rest reads as another building joined on (owner,
  on a port building, 2026-11-20: "the buiding on the rights parapettes are not consistent around the
  hwole building"). Build it as one span of the perimeter (`bm.perimeter_wall`).
- **An organic figure starts from a base mesh.** A person or an animal lofted or stacked from
  primitives reads as circles and mounds at game size, and its head has no topology to sculpt a
  face into. Start from a licensed base mesh with anatomy and edge flow, such as MakeHuman's CC0
  hm08, shaped by its own targets and fitted to the rig. A primitive body only blocks out the pose.
  The owner rejected a running figure's primitive bodies ("That body model is extremely low poly and low
  quality. It reads as circles and mounds", "Ok this is shit. Use the free model as base").
- **Generate repeating or structural elements from a parametric definition.**
  Rivet rows, pipe runs, gear trains and plating come from an Array or Mirror modifier, a
  Geometry Nodes graph or a scripted single-mesh generator driven by a few inputs such as
  count, pitch and jitter seed. Never hand-place or loop-place individual scene objects.
  Masonry courses follow `references/walls.md`, which forbids arrayed masonry because an
  array cannot vary block width.
- **A roof, thatch or any bundled/coursed surface that reads as CLOTH, and
  every periodic surface** (boarding, tiles, render over lath) — is
  `references/roofs-and-periodic-surfaces.md`, not here.
- **A wall — coursing, battering, raking, the `taper_ends` mass flag** — is
  `references/walls.md`, not here.
- **Choose each material's source under `image-textures.md` § When,** which
  searches online photo sets before library sets or procedural treatments.
  Procedural treatments combine multi-scale variation, cavity darkening and
  directional streaking where those features belong to the surface. Judge their
  scale and intensity at shipped size; noise alone does not make a material.
- **Depth costs screen height at the same rate as height.** `v = 0.707*(y+z)`,
  so a part at the back of the footprint climbs the sprite for free. Measure a
  per-collection screen bbox before deciding a composition is wrong.
- **Sizes are in tiles, chosen by how they read.** One Blender unit is one
  tile. There is no real-world scale: size a part by how it reads at game size
  and beside vanilla art, not by converting a sourced dimension. Owner rule
  2026-10-14; it replaces the 1:2 metre rule of 2026-08-13. Builds made under
  that rule are not resized.
- **Anything that spins, is geared, linked or sprung** — origin-on-axis, tooth
  and fold aliasing bounds, loop closure, involute meshing, linkages, coil
  springs — is `references/gearing-drive.md`, `gearing-meshes.md` and
  `gearing-teeth.md`, not here.
- **Of two parts in one column, the higher-z one is drawn in front.** A member
  running the building's length covers the whole `y + z` band of anything
  behind it. Put the frame head **under** the panel; an oversailing panel
  needs a bearer, narrow in x (`w/2·tan θ < T/cos θ`).
- **A cross member's occlusion band is its depth in y PLUS its depth in z.**
  Any occlusion figure not periodically re-measured by raycast is a figure for
  a different building.
- **A detail too small to be itself becomes an artifact.** A stain wants to be
  a material on a surface that already exists; if there is no such surface it
  does not get modelled.
- **A datum derived from a partner is a datum that MOVES when the partner
  does.** A centre distance written as a pitch-radius sum is correct only
  while those two gears mesh; the crusher's barrel was positioned off the
  great wheel's pitch, so inserting a countershaft and changing the wheel's
  tooth count slid the barrel 0.12 — and with it the hopper's whole reach
  and `v_max`. When a part stops meshing its old partner, **pin its place**
  and name what descends from it. The clearance gate found this, 0.7 tiles
  from anything edited.
- **Name objects; group into semantic collections.** Never name build geometry
  `FORGE_*`: the rig owns that prefix, `rig.apply` creates and updates objects by
  it, and the review leaves it out of the asset bounds.

## In a build module or generator

These rules bind code that must run headless and reproduce: a bundle's authoring pass, a
build module ([modelling-build-module.md](modelling-build-module.md)) and a reusable generator in
`forge/bl/`. Operator context is what breaks there.

- **bmesh, never `bpy.ops`.** Operators depend on context/selection/mode,
  which is exactly what breaks headless and over MCP.
- **No booleans in code.** Overlap solids, or construct the opening directly
  (`technique-boolean-cut.md`). A skeleton plate is a union of straps.
- **No auto-smooth operator.** `bm.shade_auto(ob, angle)`.
- **Assert placement in the build module, beside the geometry** — an `assert`
  fails at `--stage geometry`, before a render. Write it against the **edge**
  of the feature being cleared, never its centre.
- **Parent with `bm.attach`, never `ob.parent = p`** — plain assignment
  applies the parent's location a second time.
- **`bm.box` bakes `centre` into vertices** — a later `rotation_euler` swings
  the part around the *world* origin. Build at the origin and place by
  transform when a part needs a free rotation.
- **AND A GENERATOR THAT GROWS FROM `z = 0` IS NOT CENTRED ON ITS ORIGIN.**
  `cylinder`, `tube` and `revolve` all run *upward* from their own origin, so
  tipping one onto X with `rotation_euler` leaves it extending from its
  location rather than about it — the part reaches its full length further out
  than any radius you wrote down. Subtract half the length when you place it.
  A firewood log did exactly this and walked 0.12 tiles onto the neighbour's
  tile past a containment bound that was arithmetically correct.
- **`matrix_world` IS STALE INSIDE `build()`, AND A CONTAINMENT WALK THAT
  TRUSTS IT CHECKS EVERY PLACED PART AT THE ORIGIN.** Blender evaluates object
  matrices lazily, so an object whose `.location` was assigned earlier in the
  same build still reports the identity. The walk does not error — it reports a
  part two tiles away as sitting at `(0, 0)`, which reads as a wild failure of
  geometry that is in fact correct. Call `bpy.context.view_layer.update()`
  before any bbox walk, and use `evaluated_get(depsgraph)` as well when
  modifiers move the silhouette. **And make the assert name the object**: one
  that says only "something crossed the boundary" sends the next session
  through four hundred lines to find out which pot did it.

## Composing for the tilt

Source art drawn near elevation does not convert by a camera change alone. Judge each of these
at game size:

- **The roof is the biggest surface.** Budget the roof furniture the source never drew, such as
  banding, tie rings, hatches and vents, or the largest surface ships as a bare slab.
- **Keep a dome inside the footprint.** Set a vault back in y so the front keeps a visible ledge.
  Sized to the full footprint, it reads as a ball on a skirt.
- **Frame an opening.** An arch flush with the wall disappears into the spandrel. Give it jambs,
  a hood kept near the wall plane (`building-doctrine.md § What the 45 degree camera forbids`) and
  a darker lintel and sill. Model the surround as its own mesh with its own UV, standing slightly
  proud of the wall: one mesh shared with a curved wall stretches the surround's texture.
- **Vary repeated units.** Identical parts in a row read as one stamp. Size each to its room,
  offset them and run moving ones at different speeds. Copy a vanilla peer's construction, not
  only its outline.
- **Keep surface detail an order below the feature it sits on.** Rubble that protrudes as far as
  a corbel fills the steps, and the silhouette returns as a textured cube. Model a step that
  survives at game size, or drop it.

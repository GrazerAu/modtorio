---
name: technique/boolean-cut
kind: technique
status: candidate
intents: boolean, boolean cut, cut a hole, subtract a volume, drill through, difference, carve an opening, punch a hole, gap between masses, notch, socket
impl: none
exemplar: forge/bl/bm.py
last_verified: 2026-08-13 (no Boolean in Python source; ONE ships inside a hand-modelled water wheel .blend, whose build declares its cutter)
summary: In code, construct the hole directly. In a live session a Boolean modifier is allowed, checked on the evaluated mesh, with its cutter hidden from render.
---

# Boolean cut

WHAT
: Removing a volume from a solid.

APPLIES WHEN
: A volume genuinely needs to be subtracted and no generator already produces
  the required topology directly.

DO NOT APPLY
: In a build module or generator: an opening in a wall, an arch, a bore through a
  round part or a notch. Each has a direct-construction route below that is
  exact rather than approximate.

## PREFERRED METHOD — direct construction, for anything built in code

**Verified 2026-08-13, and stated precisely, because an earlier draft of this
recipe got it wrong.** No Boolean modifier was created by any Python in `forge/`
or in a build module — `BOOLEAN`, `modifier_add` and `mod.boolean` return zero hits. But
**one Boolean does ship**, inside a hand-modelled water wheel `.blend`
that its build appends. The noria's rim has 32 sockets cut by a
DIFFERENCE modifier, and the build declares its cutter to the clearance gate:

> `("Wheel rim HOLE", "*", "NOT GEOMETRY: this is the DIFFERENCE cutter for the
> rim's 32 sockets, carried by the rim's boolean modifier. It is
> hide_render=True and never draws a pixel, but the clearance sweep tests it
> anyway, so it has to be declared rather than fixed")`
> — the water wheel build's clearance declaration

So a Boolean is not forbidden and is not unprecedented. It is unprecedented **in
code**, and every hole this repo has *scripted* was constructed rather than cut.

| The hole you want | The checked way to make it |
|---|---|
| An opening in a wall — door, window, port | `bm.opening_wall(...)` — `recipes/construction-wall-opening.md` |
| An arch | `bm.arc_band(...)` — builds the arch as an overlapping band, never a hole cut in a wall |
| An arch, or any non-rectangular opening, THROUGH a curved wall — a tap-hole or firing port in a cone or drum | `bm.revolved_opening_wall(...)` — partitions the revolved surface on the opening's own outline, omits the cells inside it and extrudes radially, so the reveals arrive with it. This is the case that used to have no direct route and drew a cutter prism plus an applied `DIFFERENCE` |
| A bore through a round part | the generator's own `bore=` parameter (e.g. `bm.spur_gear`) |
| A gap between two masses | overlap the solids and leave the gap; a skeleton plate is a union of straps |

`bm.opening_wall` partitions the panel on the openings' own edges, omits the
cells inside a hole, and extrudes the surviving face region through `thickness`,
so every reveal — jambs, head, sill — arrives from the same operation and the
result is one manifold solid. That is **exact**; a Boolean is approximate.

## A Boolean in a live session

On a visible `.blend` a Boolean modifier is a normal tool for a subtraction:

1. Check `forge find --recipes search "<the shape>"` and
   `forge find --assets "<the shape>"` first. A generator that makes the
   topology directly beats a cut.
2. Apply the cutter's scale. Make it a closed volume with normals out that
   passes fully through the target.
3. Add a Boolean modifier: Operation Difference, Solver Exact. Manifold is
   faster and needs closed manifold inputs. On a 0.4-radius bore through a
   2-tile cube, Float, Exact and Manifold gave the same closed result in 5.2.2.
   Keep the modifier live until the form is approved. Apply it (Apply
   Modifier, `bpy.ops.object.modifier_apply` with a `temp_override`) only when
   later edits need the cut geometry.
4. Run the live check in `technique-normals-and-mesh-repair.md` on the target:
   `open_edges` 0, `non_manifold` 0, and a positive `volume` smaller than
   before the cut (8.0 to 7.006 in that test).
5. Hide the cutter: Disable in Renders (`hide_render`) and Display As Wire.
   The clearance sweep skips render-hidden objects only for a build that
   declares `source_frame_range`. Otherwise **declare the cutter** in the
   build's `CLEARANCE_ALLOW`, as the noria does, or the gate fails on a part
   that never draws a pixel.
6. Record in the candidate's work state why direct construction could not do
   it.

## A Boolean in a build module

You would be the first to script one, so treat it as new ground. Steps 1, 2, 4,
5 and 6 above still hold. Create it with `ob.modifiers.new(name, "BOOLEAN")`,
never `bpy.ops`, so the construction reproduces from source.

AVOID BY DEFAULT
: Stacks of Booleans over many cutters — fragile, and the failure is silent.
  A cut whose only evidence it worked is that the viewport looks right.

EXCEPTIONS
: A genuine subtraction with no direct-construction route — the noria's 32 rim
  sockets are one, and they were cut in a GUI session rather than scripted.
: Record the first scripted one as evidence when it lands, and this recipe gets
  rewritten around it.

VERIFY
: `forge diag integrity <build>` — mesh integrity is the
  only gate that sees a generator bug, and a bad Boolean shows up there as
  non-manifold edges or zero-area faces. Then `--stage occlusion`: a cut that did
  not happen looks identical to one that did until you ask which object drew the
  pixels behind it.

PROMOTE
: If a checked Boolean lands, this recipe moves to `canonical` and names it.

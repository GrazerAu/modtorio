# Projection — the contract

Owner: `forge/contract.py`. [spec-render-contract.md](spec-render-contract.md) states the
contract; this file records how its projection was measured and how to re-derive it.

## What Factorio actually does

**Orthographic camera, tilted 45 degrees from vertical, with no vertical stretch
afterwards.** The ground plane really is foreshortened: a building D tiles deep
occupies `0.707 * D` tiles of screen height.

The camera sits at -Y looking toward +Y and down. The screen mapping is in
[spec-render-contract.md](spec-render-contract.md#projection).

Forge renders only this 45-degree projection. A build that passes another `tilt_deg` to its
spec's constructor gets a frame, shift and scale for that tilt, but occlusion refuses it, the
canonical live inspection raises, and the peer boards and shadow length are still the vanilla
45-degree ones. A project drawn with another camera, such as 30 degrees, is outside the contract.
Record that in its brief and judge its sprites in that project's own rig.

## The game's tile grid is square

The engine draws its tiles square, 64 px a side at zoom 2, and a footprint is a square block of
them centred on the entity position. The sprite's ground is the camera's, foreshortened, so a
model's D-deep ground plan covers `0.707 D` of the footprint's D tiles of screen. Registration
puts its front edge on the south edge; the back `0.293 D` of the footprint shows whatever stands
on the plan's back edge or above it.

Measured 2026-11-08 (control workspace `docs/evidence/forge-tile-grid-2026-11-08`): the flat
3 x 3 `calib-ground` slab, loaded with `forge diag mod-load --build calib-ground --grid`,
spans 191.9 px of the footprint's 192 px width and 136.3 px of its 192 px depth (0.710, the slab's
0.02-tile top included), its front edge 0.5 px from the south edge.

So every review image that draws a footprint or tile grid draws the game's: square tiles at the
image's own pixels per tile, the footprint centred on the entity position, which is the frame
centre minus the derived `shift`. `grid.png`, `context.png`, `placement.png`,
`shipping-review.png` and the live inspection's `placement.png` all do (`forge/composite.py`,
and `game_ground` in `forge/review.py`). A grid drawn at `cos(tilt)` of a tile deep is the
camera's ground, not the game's, and misplaces every building on it.

A flying robot is not drawn at its shifts. The engine draws its body `ROBOT_FLIGHT_TILES` (33.25 px
at 32 px a tile) higher and its shadow as far east, a flight height no shift or prototype field
holds. Measured on 2.1.24 by aligning the vanilla logistic and construction robots' frames with
their in-game captures: 33.0 to 33.5 px for both. Every composite of a spec with `flying=True`
draws it there (`flight_offset` in `forge/composite.py`, which `scripts/context.py` also applies);
its footprint and grid stay on the entity position.

## How the tilt was measured

There is **no official Wube number**. The [camera angle
thread](https://forums.factorio.com/viewtopic.php?t=80136) establishes vanilla is
internally inconsistent ("some entities near 45 degrees, some 53") and that large
buildings are hand-cheated. So it was measured instead:

Vanilla's storage tank has a **circular lid lying flat on the ground**. In
`__base__/graphics/entity/storage-tank/storage-tank.png` that circle projects to
an ellipse. Its minor:major ratio is **~0.73**, and that ratio *is* `cos(tilt)`
directly. `cos(45) = 0.707`, inside the measurement error.

Re-derive it on any vanilla entity with a circular horizontal feature. Do not
use a building with a domed or tilted top — the ellipse must lie flat.

## The stretch trap

> One mod's art-direction reference says, under
> § Perspective & 3D compensation: *"The 'tallness' rule: to make a building look
> square on the ground (e.g. 3×3), stretch the 3D model vertically in the render
> to compensate for the isometric-parallel squash."*
>
> **This is wrong and following it makes every sprite 1.41x too tall.** Vanilla
> does not stretch; the measurement above proves it. `render.pixel_aspect_y`
> stays 1.0.

`tests/test_contract.py::test_ground_depth_is_foreshortened_not_stretched` fails
if anyone reinstates it.

## Density

The contract renders vanilla's 64 px per tile at `scale = 0.5`.
[spec-render-contract.md § Projection](spec-render-contract.md#projection) states the standard
and its evidence. Vanilla `assembling-machine-1` measures 214 source px over 3.34 tiles at
`scale = 0.5`.

# Factorio graphics output

Forge accepts arbitrary declared views; the selected prototype field determines what can be emitted.

- Plain `Animation` uses one view.
- `Animation4Way` uses one reusable view or the complete north/east/south/west key set.
- Rotated animation or sprite fields use ordered yaw samples and their required page layout.
- Rotated-N and custom view names require an emitter that explicitly maps them to a legal prototype
  shape; the existing `RotatedSpec` path owns `RotatedAnimation` and `RotatedSprite` output,
  including directions x time frames for `unit.run_animation` and `car.animation`
  ([spec-render-contract.md](spec-render-contract.md#structure-and-rotated-frames)).

The emitter rejects incomplete or unrepresentable mappings. It does not silently repeat, omit or
reorder views.

Frame size and shift are derived per view/pass. Optional passes may be absent only where declared;
Lua omits those branches. Static body and shadow frames remain independent from animated mechanism,
glow, tint and smoke frames. Each tint pass is its own `working_visualisations` entry carrying
its `apply_recipe_tint` channel ([glow-and-emissive.md](glow-and-emissive.md)). A split pass emits a held
static layer and its tiles ([sprite-memory.md](sprite-memory.md)). Native Factorio pipe pictures
and covers are consumer-side graphics unless a design explicitly authorizes rendered replacements.

---
name: finish/cooling-metal
kind: finish
status: candidate
intents: cooling metal, molten metal, cast metal, casting, hot ingot, glowing bar, red hot, bloom, slag cake, metal cooling on a wheel or belt, glow that follows a moving part, swimming glow, glow slides over the part
impl: none
last_verified: 2026-12-25 (against the reverberatory furnace's cast bars, in game at 0.634.115)
summary: Each moving piece carries its own heat and its own pattern, so the glow rides with the metal and fades as it is carried away.
---

# Cooling metal

WHAT
: Metal that leaves a tap or a fire glowing and goes dark while a machine carries it away.

APPLIES WHEN
: Cast bars, ingots, blooms, hot plates or slag cakes that travel on a wheel, belt or chain, or cool
  where they lie.

DO NOT APPLY
: Fixed metal near a fire: [finish-heat-tint.md](finish-heat-tint.md). Embers and lamps:
  [model-glow.md](../../forge/references/model-glow.md). The pour itself:
  [technique-baked-simulation.md](technique-baked-simulation.md).

## PREFERRED METHOD

1. Give each piece one heat, 1 at the pour and 0 when cold. On a wheel, store on every point how far
   round it lies ahead of its piece's middle. In the material take that from the point's angle round
   the shaft. What is left is the piece's own angle, the same all over it, and one long cooling curve
   turns it into heat. Nothing needs a key.
2. Store each point's place in its piece as a second point attribute and lay the skin's pattern by
   it.
3. When a piece takes the next one's place at the end of the loop, end it at the heat and the
   pattern the next one starts with.
4. Colour the emission by heat: linear (0.22, 0.006, 0.001) when nearly cold, (0.95, 0.085, 0.006)
   at 0.45, (1.0, 0.235, 0.022) at 0.72 and (1.0, 0.52, 0.115) at 1, with strength from 0 to 2.1.
   Let edges and patches of skin go dark first, and darken the base colour under the glow.
5. Set the cooling by what the player sees, not by the wheel. Measure where a housing takes the metal
   out of view, and let it fall through orange to red by then and go dark only behind the housing. The
   furnace's bars leave view about 75° past the top and cool from 23° to 125°. Metal that goes dark in
   the open looks as if it vanished, most of all in a dark iron mould.
6. Where metal must lie cold in view, make it clearly lighter or brighter than what it lies in.

REUSABLE IMPL
: none

LOCAL EXEMPLAR
: A reverberatory furnace's cast bars, material `Product | cast bar` in its master, with the point
  attributes `pan_ahead` and `pan_place`.

AVOID BY DEFAULT
: Heat read from each point's own place in the world or round a fixed empty. The glow then stands
  still while the metal slides under it, which reads as metal that swims.

EXCEPTIONS
: A long bar drawn out of a fire is hot at one end: store the heat per point, still on the bar.
: A piece that rides no wheel can carry its heat as a keyed custom property on its object, read by an
  Attribute node set to Object. This worked in a test render and no building has shipped with it.
  Name it `melt_heat`: Cycles reads the name `heat` as smoke.

VERIFY
: Follow the middle of the glow in the piece's own frame over the whole loop: it moves less than a
  tenth of the piece's length (the furnace's went from 0.35 to 0.08 in its front view). The largest
  change between two frames, the loop's end included, stays under twice the usual one. Once a
  housing covers a quarter of a piece, it still shows at least half the glow of a fresh one.

PROMOTE
: To `canonical`, with a material helper, when a second building ships cooling metal.

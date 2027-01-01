# Startup and shutdown

Use this when an animated building needs to accelerate, coast or settle.

Choose a resting pose and show what happens after the last input. A piston can
slow before the last water lands. Keep the impact and settling water in the stop.

## Plan the motion

Keep a single loop when the machine can stop anywhere. For a machine with
visible inertia, author a parked pose, a start, a working loop and a coast
from each chosen exit. Keep the working loop in `SPEC` for ordinary previews.

Use `forge.state_export.phases` for native Factorio visual states. For example,
`phases([12], 4, [6])` uses a 12-frame loop, four startup frames and six
shutdown frames. For several exits, pass one working length and one stop
length per section. Pack the transition frames in this order.

1. Put the parked pose first, then startup. Startup joins the end of the
   first working section.
2. Follow with the stops in the order the drive reaches each boundary.
   The last stop starts where the working loop wraps. Every stop ends at rest.

Each returned row gives the state, active successor, inactive successor, sheet
group, zero-based offset, frame count and duration in ticks. In Lua use
`next_active`, `next_inactive` and `draw_in_states` with one-based frame sequences.
Losing work finishes the current section. Work returning during a coast
finishes that coast before the drive starts. This timing controls the artwork.

## Export the sheets

For a saved building with extra sheets, declare `STATE_EXPORT` in its adapter.
Give `script` as a bundle-relative Python file, `inputs` as its helper files
within the project, and `sheets` as the complete list of delivery PNG names.
`forge run` calls the script with `--out <new folder>` after packing the loop,
then with `--check` on that folder. Render checks verify the delivery before
handoff. The script writes the sheets, `wiring.lua`,
`placements.json` keyed by sheet stem and `export.json`. Each placement gives
`width`, `height`, `line_length` and `frames`. The export records the source
SHA256 as `master` and the SHA256 of each other file by name under `files`.

Use `forge status <build>` to find the delivery under `handoff.state_export`.
The ordinary sheets at the output root show the working loop. Use the state
folder for installation. Its budget includes the extra poses and its manifest
and inputs belong to the build receipt. An unchanged run reuses the delivery.


## Check in game

Start with no recipe, assign one at rest, then supply one batch through the
machine's real power and fluid connections. Keep power available while the
ingredients run out. Check each exit at game speed, including a restart during
the coast. Test power loss separately. Check that the parked and moving bodies
never draw together and that wheels, liquid, falling material and discharge
settle at the intended times.

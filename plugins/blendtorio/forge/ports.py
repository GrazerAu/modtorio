"""Fluid ports: the vanilla sizes a fitting takes and how its picture draws (BRIEF C5,
STANDARD-construction part 2, K3, K4, K6). Pure Python, no dependencies.

A fluid fitting is the tube the game draws where a pipe meets the building: the vanilla pipe's
bore, ending in the vanilla end flange with its nuts on the back. A thicker plate reads heavy
beside the vanilla pipe (K3: 0.047, vanilla's 3 px plate at 64 px per tile). `forge.connections`
declares, builds, renders and verifies it; this module holds the numbers the fluid half shares.

How the engine draws it, proven in game (probe 10.1 on Factorio 2.0.77, 2026-10-16, and again on
2.1.23, 2026-10-25, `store:evidence/engine-rules-2-1-reprobe-2026-10-25`): a fluid box's
`pipe_picture` draws centred on the connection's target tile, keyed by the connection's facing
after the entity's rotation, and with `draw_only_when_connected = true` only while a pipe is
connected; with `pipe_covers` unset an unconnected box draws nothing. A `draw_as_shadow` layer in
a picture's `layers` falls on the ground and never over the neighbouring pipe.
`secondary_draw_orders = { north = -1 }` draws a north picture under the body art, which holds it
where the body stands and lets its upper half show above it.

This replaces the Sprite4Way port sheet (`PortKitSpec`, `scripts/pack_ports.py`): it drew
bespoke `pipe_covers`, which K6 retires, and it could place only an on-axis port per role.
"""

from __future__ import annotations

TUBE_R = 0.305                  # the vanilla pipe's bore radius
FLANGE_R = 0.398                # the vanilla end flange's radius
FLANGE_T = 0.047                # K3
NUTS = 12                       # on the flange's back, as the vanilla flange shows them
NUT_R, NUT_H = 0.026, 0.045
PORT_Z = 0.25                   # a north or south fitting's axis height: its face lies 0.25 past
                                # the edge and draws on the tile seam at the forge's 45 degrees
UP_PX = 2.0                     # K4: a side fitting's axis draws 2 px above its row's centre
SECONDARY_DRAW_ORDERS = {"north": -1}

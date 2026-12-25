# Procedural helpers

`forge.bl.mat` keeps the legacy procedural treatments for existing builds: `rubble_stone` (cells
per tile; call `matte(m, 0.07)` after it, `variation` near 0.20), `stone_brick`, `firebrick`,
`timber` and `palm_boards` (check grain against shipped px), `wood_grain` (grain from the
cross-section; pass the measured axis vector; derive `rings` from the section), `waterline`
(world-space wet band; `band` stays 0 on moving parts; `moss_level` above the game's water
tile), `metal`, `ember` (dark when cold), `emissive` (always lit) and `pulse` (looping emission).
Read a helper's docstring with `forge find "<name>" --details --limit 1` before using it.

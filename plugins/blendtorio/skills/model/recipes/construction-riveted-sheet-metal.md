---
name: construction/riveted-sheet-metal
kind: construction
status: candidate
intents: riveted sheet metal, salvaged sheet metal, patched tank, riveted drum, reused metal panels, reactor casing
impl: none
last_verified: 2026-10-04 (source, renders and clearance checks at eb55d84, accepted by the user)
summary: Unequal fitted metal sheets, staggered riveted joints and local oxidation retain the vessel's broad form.
---

# Riveted sheet metal

APPLIES WHEN
: The brief calls for salvaged or repaired sheet-metal vessels, housings or casing.

DO NOT APPLY
: Clean welded vessels, cast housings, continuous structural bands, or lead: lead joins by wiped joints and burned beads, never rivets (K7); use `construction/lead-joints`.

WHAT
: A reused-sheet construction treatment informed by the vanilla boiler and assembler.

## PREFERRED METHOD

Fit unequal sheet panels to the underlying form. Stagger and slightly skew joints,
clip occasional corners, and add few smaller repairs. Keep broad plate faces,
narrow dark seams and low domed rivets along real joints.

- Preserve the main silhouette, structural bands, supports and access openings.
  Cut plate seats around ports and manways. Check actual geometry for overlap.
- Give each sheet restrained value and roughness variation within its metal
  family. Place oxidation at edges and fasteners. Fine roughness can be procedural.
- Keep curvature continuous through each sheet. Bevel visible sheet edges.
  Rivet head height starts near 0.3 times its diameter. Retune detail at game size.

AVOID BY DEFAULT
: Equal rectangular quilting, inflated panel centres, protruding rivet stalks,
  arbitrary fastener grids and uniform noise used as grime.

EXCEPTIONS
: Regular seams suit standardized fabrication. A later brief can choose another
  treatment. The example's plate count, dimensions and copper bands are asset-specific. Its rivets through lead predate K7; take its panel layout, not its lead fastening.

REUSABLE IMPL
: none for sheet panels; the example is a complete retort. Pipe runs: `forge/bl/parts/pipework.py::riveted_run`, which refuses lead pipe under active rules.

LOCAL EXEMPLAR
: An accepted riveted drum on a pyrolytic retort. Its source and scripts
  remain tied to that retort's coordinates.

VERIFY
: Inspect close-ups and the full entity at game size. Check sheet solids, joints,
  port clearance and retained silhouette. The example passes 17,732 plate and scene
  pair checks in its receipt.

PROMOTE
: A second asset, such as a clockwork reactor, triggers component extraction
  review under [model-workflow.md](../../forge/references/model-workflow.md).

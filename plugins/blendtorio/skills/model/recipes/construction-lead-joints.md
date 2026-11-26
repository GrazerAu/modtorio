---
name: construction/lead-joints
kind: construction
status: candidate
intents: lead joint, lead pipe joint, wiped joint, plumber's joint, lead burning, burned seam, burned lead, lead lined vessel, lead seam, lead pipe to vessel, lead seat, plumber's soil, weathered lead, lead finish, lead looks clean, lead looks like iron
impl: forge/bl/parts/leadwork.py
last_verified: 2026-10-14 (against refine_aged_finish.py stage 11 at 84709f4 and LEAD_WORN in forge/bl/mat.py)
summary: Lead is joined by fusing, not fastening - wiped joints on pipe, burned beads on seams and seats - and told from iron by a matte, chalky, dented finish.
---

# Lead joints and finish

APPLIES WHEN
: A lead pipe, lead-lined vessel or lead seat meets another lead part, or a lead
  part needs its finish.

DO NOT APPLY
: Copper, iron or brass joints. Lead hung on a timber or iron backing, where the
  backing carries the load and its own fixings show.

WHAT
: How lead parts join one another, and how weathered lead reads at game size.

## PREFERRED METHOD

Joints:

- Pipe to pipe, or pipe to a cast tail: a wiped joint, a smooth lathed swelling
  about 0.15 m long standing about 35 mm proud of the pipe.
- Beside a wiped joint, where the neighbouring part is open lead pipe, a band of
  plumber's soil about 35 mm wide: near-black and matte. None on a cast tail or
  where the pipe runs into a casting.
- Sheet to sheet and seat to shell: a burned bead along the seam, radius 9 to
  10 mm, half sunk into its host and broken where another part crosses it. No
  rivets through lead.
- Joints and beads take a fused finish: the lead finish with less oxide, lower
  roughness, more edge polish and no dents.

Finish:

- Tell lead from iron by its finish, not its colour: a matte grey oxide mottled
  finer than copper's, chalky carbonate where water stands, soft dents, and bare
  metal only on scraped edges. `LEAD_WORN` in `forge/bl/mat.py` carries the
  base values, including `Dents`.
- A blue cast is legitimate. A clean, even, pale top is not.

AVOID BY DEFAULT
: Rivets or bolts through lead sheet or lead seats, bolted flanges between lead
  pipes, an even smooth lead finish, and telling lead from iron by hue alone.

EXCEPTIONS
: A bolted flange where lead pipe meets a cast valve or pump body. Copper nails
  or straps holding lead to a backing. `construction/riveted-sheet-metal` no
  longer lists lead; K7 settles it: no rivets through lead.

REUSABLE IMPL
: `forge/bl/parts/leadwork.py` (`wiped_joint`, `beads`), promoted from
  `kettle_parts`, which keeps its copy. The soil collar stays in the exemplar.

LOCAL EXEMPLAR
: Stage 11 (the aged-finish pass) of a lead-lined kettle: five seat beads, three receiver seam beads, seven
  wiped joints with soil collars on open lead pipe, and the tuned lead, fused
  and soil materials. Prior art, not an API.

VERIFY
: Each seat bead starts within 8 mm of its host and overlaps only its host and
  seat. Soil collars overlap only lead. No lead seat or seam keeps a rivet. At
  game size, joints read as smooth swellings and dark bands, not fastener dots,
  and the preview keeps `hot_saturated` under the style ceiling.

PROMOTE
: A second lead asset built to it triggers a canonical review of the bead and
  wiped-joint helpers under [reuse-workflow.md](../../forge/references/reuse-workflow.md).

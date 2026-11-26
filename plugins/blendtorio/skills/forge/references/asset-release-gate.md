# Independent asset review

Production output requires no native review, but the [critique loop](#critique-loop) runs before
a new model, or a revised model at the end of a batch, reaches the user for approval. Previews
during [owner-directed iteration](blend-workflow.md#owner-directed-iteration) skip it. The rubric
applies to every critique. Native capture applies only to requested full native reviews. Other critiques grant
no acceptance or promotion and do not count toward the native failure limit. The owner can
instead accept a prepared packet after looking at its board, with
`forge review <build> --accept-owner`, which records no gate verdict and permits promotion.

## Review rubric

The independent reviewer specializes in Factorio art direction and visual design. Judge design
fidelity (G1) and Factorio fit (G9) separately at actual game size. Compare fabrication and
construction with equivalent vanilla building types and approved mod buildings. Use `context.png`
at game size, `peers.png` at 64 px a tile, and `family.png` for accepted family builds. Full native acceptance
requires every applicable visual gate to PASS and the modeller's applicable measured checks to
pass. The modeller runs construction, topology, connectivity, clearance, source integrity,
camera, lighting, packing and reproducibility checks. The task owner reconciles those results
with the visual verdict. A technical PASS cannot clear a visual FAIL.

References and the regression baseline must match the revisions named in the brief. Missing or
mismatched visual evidence is an input failure (G8). State the role of each peer in the brief or
peer declaration, such as vessel overlap, brick scale or pipe joins, and what the candidate shares
with its accepted `family` builds. Use an approved project exemplar where the comparison calls
for a technique outside that family. See the [review declaration](build-contract.md#review-declaration).

The authoritative brief wins when it explicitly changes a feature pictured in a reference.
Neither a brief, a family nor a reference excuses a failure of the doctrine's four game-size
criteria (moving parts, detail density, liquids, grime); only an `owner` item can.
Only items the packet's `brief_decisions` lists under `owner` carry owner authority. Judge an
`agent` or `unknown` item on its merits as part of the candidate. It cannot justify a departure
from an owner decision or reference.

For a revision with an accepted predecessor, finish any pending promotion, then add a versioned
copy of the last user-approved frame (otherwise the last native-accepted frame) to `review.json`'s
`design_references`. Name the baseline and its source revision in the brief. The packet delivers
and hashes these references. Keep them unchanged from packet generation through promotion.
`forge review` fails a candidate that drops an object of the accepted source, or of the pinned
master before any acceptance, unless `review.json` `removed_objects` lists that object's name.
The manifest's `inventory` records the removed and added names.

| Gate | Required judgment |
|---|---|
| G1 | Check each brief feature and built detail against the concept, approved references and baseline. Judge theme and period fit, proportions, fabrication and materials. Compare shared parts with accepted family renders and flag lost detail, weaker forms or material regressions. |
| G2 | Silhouette, depth, overlaps and dominant features are legible in every shipping view. |
| G3 | Each element looks convincingly built: edges and bevels, parapet and coping thickness, opening depth, supports under every span and overhang, wall-to-roof transitions, curves, cavities, interiors and joints. Flag visible faceting, floating parts and unexplained details. Judge detail density and moving-part size against the [doctrine](building-doctrine.md#at-64-pixels). Close-ups and wireframes aid visual diagnosis but do not prove mechanical validity. |
| G4 | Parts and connections have visible purposes, plausible endpoints and credible openings and spacing. Follow the material and process flow from input through operation to output where the brief calls for a process. A pipe, spout, collar or flange baked into the body at a fluid connection fails: the fitting is a kit sprite drawn only while a pipe is joined ([connections.md](connections.md#what-the-body-sheet-carries)). The modeller measures connectivity and clearance. |
| G5 | Materials, seams and joints read at game size and match the references and the family. Judge grime and liquid colour against the [doctrine](building-doctrine.md#materials): wear has a visible cause, placement and scale, and cracks or noise spread evenly over every surface are a defect, never wear. |
| G6 | Motion communicates the intended action with convincing pivots, timing, loads and intermediate poses. Check the doctrine's [game-size minimums](building-doctrine.md#at-64-pixels) and compare the supplied equivalent vanilla poses or loop. When the peer declaration explains the absence of an equivalent, compare against the named closest analogue for the aspects it can show. The modeller tests axes and clearance. |
| G7 | Perspective, occupied mass, ground contact and light and shadow fit Factorio in every shipping view. Compare visible shadow direction against peers. Scene metadata cannot establish visual correctness. |
| G8 | The supplied images cover the brief's visual requirements, all shipping views and states, and the equivalents needed for comparison. Missing comparisons or unreadable required details fail as review inputs. |
| G9 | Compare mass and internal gaps, part sizes and fabrication, materials, palette and wear placement, and light and shadow. For each comparison, name the candidate region and vanilla peer feature, explain the match or mismatch, and justify differences in mass, materials and palette by the brief, scale or technology tier, never less surface detail than the peer shows on `peers.png`. A peer comparison that finds the candidate cleaner, sparser or with plainer liquid fails the [doctrine](building-doctrine.md#materials) criteria. |

Judge visible mesh and assembly faults from renders and construction evidence. Keep hidden
topology, measured engine behavior and clearance with the technical gates. Require credible
access routes, readable gauges and a visible function for fittings where the brief calls for them.

## Review input

Every critique and native review receives only the packet's `native-review-request.json`, the
files it names and this rubric. Those files are the brief with its source tags and open owner
objections, the design references, which include the concept and any baseline, and the packet
images, including `family.png` for a declared family and any project exemplars. For the finished
candidate, inspect the actual game-size composite in every relevant shipping state and view,
including declared runtime layers such as plants, god rays and overlays. Use the base render
and close-ups to diagnose construction and finish, and inspect the candidate and peer motion
evidence when applicable. The author names the
version and the objects it changed. Measured results, technical pass summaries, tone and
luminance figures, scratch renders, the author's reasoning or claims about fixes, earlier
verdicts and reasoning, and instructions on how harsh to be stay out. A critique re-check also
receives the previous critique's findings as written. The reviewer opens no other packet file.

## Critique loop

A critique applies the rubric without native capture and grants no acceptance. Each critique
judges the whole candidate. A re-check also judges the previous findings but never narrows to
them.

- When: a form-only critique at the [form checkpoint](blend-workflow.md#form-checkpoint), a full
  critique of the finished candidate, and a re-check after each revision that answers findings.
  Owner-directed changes get one re-check, when the owner approves the batch.
- Who: an agent that did not model the candidate, started with a fresh context and only the
  review input, on the strongest model the host offers. The modeller never writes or edits the
  critique. Before each critic pass it self-checks the candidate against the brief, the
  references and the previous critique's findings, from the game camera and close-ups, and fixes
  what it finds; a candidate that fails its self-check does not go to the critic.
  Start a subagent with no forked context, give it the `blendtorio:critic` skill and the packet
  folder, and wait for its record before you deliver. Where the host cannot start one, tell the
  owner the critique was not independent.
- Form: compare mass, footprint, silhouette, central read, proportions, relative scale and
  visible assembly beside the brief's vanilla and approved mod peers. Judge whether openings,
  supports and other forms can carry their intended construction and finish. Check the proof
  element against its technique target. Report every form issue observed now, including any
  that would require a design decision. Judge finish and motion across the whole build at the
  full critique.
- Full: check each concept element, built detail, fabrication technique and material against
  its references, the relevant peers, and the shared details of accepted family builds.
  Judge how the parts work together, including connections, material or process flow, motion
  and how external layers integrate with the model. Apply every applicable gate. Use each row
  of the brief's [technique plan](briefs.md#technique-plan) to check its target.
- Findings: give the complete list of recommendations currently needed to perfect the model.
  The stage limits what can be judged from supplied evidence and never defers a visible required
  fix. Mark a requirement that cannot yet be judged as an input failure and name the evidence
  needed. A brief must justify any deliberately inapplicable aspect. Required work absent from
  the candidate is a finding.
  Each finding names its image and region, what the user would see at game size and a specific
  model fix such as a dimension in tiles, a bevel, a support or an opening. Rank by severity.
  1. A breached `owner` item or open objection, a regression against the baseline, a concept
     element missing, simplified or substituted, or a surface visibly plainer than the vanilla
     peer the brief names for it on `peers.png`: a mass without the seams, joints, edge breaks or
     part gaps the peer shows, a pipe without joints or surface, or a flat liquid. Only an
     `owner` item excuses that gap.
  2. A modelling-quality or family defect, or another gate failure visible at game size.
  3. Tone, colour balance and polish. A tone or luminance finding is always tier 3.

  Report every applicable finding. Merge repeats of one defect and name each region. Within
  each tier order by estimated fix effort, largest first. Record effort as `large` for a rebuild
  or linked changes across parts, `moderate` for a part rework or `small` for a local fix.
  Record whether the proposed change needs owner approval and why. Base approval on a change to
  an owner decision or intended design. Severity, effort and approval each have their own field.
- Output: report findings, input failures (G8) and, for a re-check, each previous finding marked
  fixed, partly fixed or open. Give `present`, `approve with fixes` or `revise` as advice. An
  open tier 1 finding requires `revise`. If evidence is missing, retain the findings the evidence
  supports and give `input failure` until the packet can be judged.
- Record: save JSON with `stage` (`form` or `full`), `verdict`, `reviewer`, `input_failures`
  (a list of strings) and `findings`. Each finding has `tier`, `image`, `region`, `text`,
  `effort`, `owner_approval_required` (a boolean) and `owner_approval_reason`.
  Run `forge review <build> --critique <file.json>` to bind `critique-<stage>.json` to the
  packet's manifest and candidate bytes. Review and status report whether a critique is recorded.
- Stop: `present` or `approve with fixes` ends the loop. Fix the listed items that need no
  judgment, then bring the user the package with the remaining findings listed. A finding that
  would change an `owner` item goes to the user as a question ([briefs](briefs.md)).

## Native capture

Confirm all required references are present before dispatch.
The active Codex agent dispatches the prepared packet using `collaboration.spawn_agent`
with the prepared request's `model`, `reasoning_effort` and `fork_turns`. Defaults and allowed
overrides are enforced by `forge/review_flow.py`'s `_reviewer_selection`. Asset overrides use
`review.json`'s `native_reviewer` object with all three launch fields.
Supply the [review input](#review-input), including all sampled shipping states. The request's
full-manifest digest binds the owner's integrity records without sending them to the reviewer.

Full native reviews return exactly `review_key`, `verdict`, `gates`, `blockers`. `gates` contains
G1-G9, each with `status` (PASS, FAIL or N/A), `evidence` (a concise visual summary) and
`observations` (a list). Each PASS or FAIL needs at least one observation with exactly:

- `image`: packet-relative image path supplied in the prepared request.
- `region`: integer pixel rectangle `[left, top, right, bottom]` inside that image.
- `observed`: the visible feature that supports the judgment.
- `comparison`: the named brief requirement or reference feature and why it matches or differs.

Forge checks that the image is supplied, current and bound to the packet, and that the region
exists. It cannot determine whether the observation is perceptually correct. Bare PASS text
does not satisfy the contract. Compare G9 with named vanilla peer features at game size and on
`peers.png`.

Only G4 and G6 may be N/A, with an empty observations list and an evidence
reason tied to the brief. Missing proof is a G8 failure. PASS requires no FAIL gates and no
blockers. FAIL lists every applicable blocker ranked by severity, each with `gate`, `evidence`,
`observed` and `required`.

Capture the actual terminal reviewer JSON and returned canonical task name.
Forge validates durable binding. The operational agent is responsible for authentic
native dispatch and capture. A builder-authored verdict cannot approve a candidate.

Save an internal capture JSON containing `packet` (absolute directory), `spawn_request`
(the three launch fields), `task_name`, `review_key`, and `result` (complete reviewer JSON).
Run `forge review <build> --capture <capture.json>` only for that real
terminal result. Six FAIL results before acceptance stop review. Unchanged failed bytes cannot reroll.
Acceptance clears the failed-attempt count for the next revision.
A new brief after failures requires a manual user-approved reset. Missing launch or
unavailable reviewer leaves the packet pending and grants no approval.

Promotion preserves accepted source bytes and updates one guarded literal adapter pin.

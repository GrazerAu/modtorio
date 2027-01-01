# Independent asset review

Read when: preparing a candidate for the owner's approval, or running or recording a critique.

Use live screenshots and previews to guide edits. Run independent critique at entity form
and before final approval of a finished entity or item. Apply the rubric each time.
A critique is advice and grants no acceptance or promotion. Only the owner's approval of the
bound preview does. To run the review commands follow
[Review and hand off](../../model/SKILL.md#4-review-and-hand-off).

## Approval preview

The preview comes from the packet's Blender pictures and is written to
`out/<id>/ingame/<review key[:20]>/`, outside the packet so its manifest stays hash-stable:
`preview-day.webp`, a small copy of the packet's loop (`.gif` for a GIF loop, `.png` for a still
building or an item), and `ingame.json`, which ties it to the review key, manifest and candidate.
Owner acceptance makes a missing preview. Promotion moves it beside the master.

Inspect grids, board and lights before showing it. Make it again after the candidate changes.
After promotion and installation `blendtorio:render` films the building working in the live mod.

## Review rubric

Use the requested gates. Item packets request G2 through G5 on their board, orbit and icons.
For entity packets judge design fidelity (G1) and Factorio fit
(G9) separately at actual game size, using `context.png` at game size, `peers.png` at 64 px a tile
and `family.png` for accepted family builds. A passing measured check cannot clear a visual fault.

References and the regression baseline must match the revisions the brief names; missing or
mismatched evidence is an input failure (G8). The brief states each peer's role and what the
candidate shares with its `family` (`render-contract.md` § Review declaration). An explicit brief
change wins over a reference, but nothing except an `owner` item excuses a failure of the four
game-size criteria (moving parts, detail density, liquids, grime). Only items `brief_decisions`
lists under `owner` carry owner authority.

For a revision with an accepted predecessor, finish any pending promotion, then add a versioned
copy of the last user-approved frame to `design_references` and name it in the brief. `forge
review` fails a candidate that drops an object of the accepted source unless `removed_objects`
lists it.

| Gate | Required judgment |
|---|---|
| G1 | Each brief feature and built detail against the concept, references and baseline: theme, period, proportions, fabrication, materials. Flag lost detail or weaker forms against the family. |
| G2 | Silhouette, depth, overlaps and dominant features legible in every shipping view. A footprint-filling box fails. |
| G3 | Each element convincingly built: bevels, coping, opening depth, supports under every span, transitions, joints. Flag faceting, floating parts and unexplained details. Judge density and moving-part size against `model-buildings.md` § At 64 pixels. |
| G4 | Parts and connections have visible purposes and credible endpoints. When the brief calls for a visible load, follow one at game size from its source through pickup, contact, transfer and release. A visible moving liquid fails when the brief names no fluid simulation for it, or when it looks like a sliding pattern or a fixed shape (`blendtorio:model` § Rules). Water drawn on a belt or a belt structure is exempt. A pipe stub or flange baked into the body at a fluid connection fails (`model-connections.md`). |
| G5 | Materials, seams and joints read at game size and match references and family. Wear has a visible cause; cracks or noise spread evenly are a defect. |
| G6 | Motion communicates its action with convincing pivots, timing and loads, against the supplied vanilla poses or the named closest analogue. Flag unexplained changes in load size or arm reach and visible resets. |
| G7 | Perspective, occupied mass, ground contact, light and shadow fit Factorio in every view. Scene metadata cannot establish it. On each grid the art reaches near the footprint's north and south edges; a form packet's and a preview's base grids draw the building at rest that the `footprint-fill` gate measures. The review has already failed a median bare strip at the north, a gap at the south and a stretched view past the gate's limits unless the owner accepted it, so judge what it cannot: a bare corner or courtyard that reads squat, or a south edge met only by a plate, a shaft stub or one narrow part. |
| G8 | The images cover the brief's visual requirements, every shipping view and state, and the comparisons needed. |
| G9 | Mass, gaps, part sizes, materials, palette, wear and light against named vanilla peer features. Justify differences by brief, scale or tier, never less surface detail than `peers.png` shows. |

Keep hidden topology, measured engine behaviour and clearance with the technical gates.

## Review input

Every critique receives only the packet's `native-review-request.json`, the
files it names and this rubric: the brief with source tags and open owner objections, the design
references, and the packet images, including `family.png`, `references.png` and exemplars when supplied.
`references.png`, in every packet whose `design_references` holds an image, draws the
candidate beside each reference image cropped to its visible pixels: an entity at game size over
render size, an item's icons at 64 over 32 px. A reference without a declared scale
(`render-contract.md`) is fitted to the candidate's height and labelled so; an entity packet
advises of it. The author names the version and the objects it changed.
Measured results, tone figures, scratch renders, the author's reasoning, earlier verdicts,
instructions on harshness and any word on what to skip or what is settled stay out. The critic
ignores them if sent. Only an `owner` item in the brief settles anything. A re-check also receives
the previous findings as written.

## Critique loop

The independent critic follows `blendtorio:critic`.

- Recheck a revised packet that answers findings. Group owner-directed changes into one
  recheck when the batch is ready for approval. Wait for a verdict before reporting a critique.
  Keep viewport images and diagnostic foreground markers out of the packet.
- Who: an agent that did not model the candidate, with a fresh context and only the review input.
  The modeller first self-checks against the brief, references and previous findings and fixes
  what it finds.
  Start a subagent with no forked context, give it the `blendtorio:critic` skill and the packet
  folder, and wait for its record. Where the host cannot start one, tell the owner the critique
  was not independent.
- Binding: collect the critic's unchanged JSON or record path. For a read-only critic save the
  returned object verbatim, without re-check commentary. The caller binds it to the packet.
  Never edit a bound record.
- Stop: `present` or `approve with fixes` ends the loop. Fix items needing no judgment, then bring
  the owner the package with the remaining findings. Every message that
  asks the owner to approve, at massing, form or full review, lists each open tier 1 and tier 2
  finding and each finding Forge printed, in plain words. If the owner delegated approval, put the
  same list in the message that reports it. A finding that
  would change an `owner` item goes to the owner as a question. Each stage caps at 3 non-passing
  rounds; at the cap, compare against the last good capture and escalate.

## Critique record

- Verdict: `present`, `approve with fixes`, `revise` or `input failure`. Nonempty `input_failures`
  require `input failure` and vice versa. A tier 1 finding prevents a passing verdict.
- References: per design reference image, sort each concept element the brief names, in its
  words, into `kept_elements`, `weakened_elements` or `lost_elements`, and judge: `faithful`
  (kept, none weakened or lost), `drifted` (still reads as it; some kept, some weakened or lost)
  or `departed` (no longer reads as it). Name each lost element, as whole words, in a tier 1
  finding and each weakened one in a tier 1 or 2 finding, or end it with the owner tag of an
  `owner` item whose text names it.
- Finding fields: `tier` is 1, 2 or 3. `effort` is `large`, `moderate` or `small`.
  `region` is text or a pixel box [left, top, right, bottom]. Approval requires a boolean
  and a nonempty reason even when the boolean is false.
- Record: JSON with `stage` (`form` or `full`), `verdict`, `reviewer`, `input_failures`,
  `findings`, each with `tier`, `image`, `region`, `text`, `effort`, `owner_approval_required` and
  `owner_approval_reason`, and `references`, one `{image, verdict, kept_elements,
  weakened_elements, lost_elements}` per design reference image of the request (`[]` for none;
  an `input failure` may omit some). Use only these fields. The binder checks reference verdicts.
  For `covers_by_eye`, return that field mapping each listed place to what you saw
  in `pipe-covers.png`. Give bad joints tier 1.

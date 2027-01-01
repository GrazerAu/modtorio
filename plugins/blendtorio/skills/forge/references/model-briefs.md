# Writing a build brief

Read when: writing or updating a bundle's `brief.md`, its technique plan, its working cycle, its
owner tags, or a part-reuse decision.

Keep one current `brief.md` per bundle. Settle routine modelling choices yourself; ask the owner
only when a choice changes the intended result, source authority, or external behaviour. Do not
add an extra approval step to an already authorized brief.

## Required design decisions

Research real-world references for the building's era and job before pitching design options.
Start from the owner's references. Search images for any missing structural details using two or
three targeted queries, and inspect two to five clear photographs or drawings. Record each URL or
attachment path in the brief, and note three to seven structural anchors from them: silhouette,
proportions, openings, supports, joints, and the key feature that identifies the object. Treat
references as evidence — do not trace them or copy logos and marks into the asset.

Cover each of these decisions in the brief:

- **Two-sentence machine summary (machines only):** State what enters, what acts on it, what
  leaves, and which single main body takes the force of that work (`model-form.md`).
- **Role and gameplay purpose:** Take this from the real prototype and locale when working in a
  consumer mod. For a standalone asset, follow the supplied brief without inventing a recipe.
- **Top three reads and vanilla peers:** Rank the three things a player should notice first. Pick
  two to five vanilla peers, naming what each peer checks (massing, main surface, liquid, or pipe
  surface). `peers.png` places them beside your model at `64 px/tile`.
- **Massing before details:** State the tile footprint, the main shape and why it is not a box,
  the single tall off-centre feature, and any curves or angled walls in plan (`model-buildings.md`).
  Size the footprint for what the building holds and its family — not just the prototype it replaces.
- **Connections and views:** State which parts turn or flip and whether the body uses one view or
  multiple views. Run `forge.connections.declare` so every facing shows on the massing board, and
  mark the wall, kit vessel, or ground route at each fluid port. Fix unsupported joints before
  massing approval; the kit draws the fluid fittings (`model-connections.md`).
- **Worker routes (houses, yards and compounds only):** Every door, stair, ramp, ladder, gate and
  pier must connect two real places. On a machine, leave out walkways, ladders and railings unless
  the owner asks, and let its equipment form the outer edge, not a wall.
- **Massing approval:** Show a plain-mass blockout under the shipping camera beside the nearest
  family member's silhouette. Check every allow-list item in the game-camera image against
  `review-gate.md` before showing the owner, listing each item's job, where it sits in the
  blockout, and how each prototype state appears (or `"not shown"`). Get massing approved before
  writing the technique plan. For a new machine, show the three clay bodies from `model-form.md`.
  A draft being refined needs no blockout — show it beside your refined version.
- **Building family:** List accepted builds of similar structure in `review.json` `family`, naming
  the parts and materials shared (or state that the building has no family).
- **Design references:** List every reference by exact file path and what it controls (shape,
  palette, or finish). An owner-supplied image stays authoritative for what they named unless they
  override it:

  ```markdown
  - `references/owner-tank.png`: finish and palette of copper and lead [owner 2026-10-18: "match this image"]
  ```

- **Exact colour swatches:** If a colour or material name has multiple swatches (like ochre or
  bronze), settle it with the owner before texturing and record the sRGB value beside their words.
- **Materials and camera:** State material roles and target finishes (apply recipe-driven surface
  shares only when project rules require them). Confirm whether the project uses vanilla's 45°
  camera; record any other camera and its scene, noting it sits outside `render-projection.md`.
- **Bounds and overhang:** State ground footprint, collision box, selection box, projected frame,
  and allowed overhang per side in tiles (overhang past `1` tile requires `shadow_margins`), and
  note whether each limit applies to ground geometry or rendered pixels.
- **Detail allow-list:** List each major visible part with its purpose, what supports or joins it,
  and how it reads at game size. Name the reused library part or sprite for every prop and plant.
  Add rows to justify planned parts, not to excuse geometry after the fact.
- **Machine motion and game-size checks:** For every machine with an animated or working layer,
  name the loop or stroke cycle, each mechanism's job, opening, and travel, and which passes draw
  the working state (`model-mechanisms.md`), plus a `## Working cycle` section. Record game-size
  targets for every moving part, liquid, and surface (size in pixels, load colour, and the
  features and grime that break up each surface along with their physical cause).

## Technique plan

Write `## Technique plan` after the form references are settled and before modelling. `forge review`
fails any brief missing this section or its `Finish` column, and flags visible objects with no row.

Add one row per visible part group (using object names — `Door lintel` covers `Door lintel 0` to
`2`) and one per material role. Parts hidden at game size need no row. Every visible part needs a
`Finish` entry. A part without one is not designed yet.

| Column | What to write |
|---|---|
| Element | The allow-list part this row builds |
| Target | Exact reference file and region (concept, vanilla peer, or project exemplar) and what makes it read at game size (lit bevel, dark seam, bolt heads, cast shadow) |
| Candidates | Two build approaches (from `forge find`, library, recipes, or Blender tools) for a proof element, a moving mechanism, or a part no `canonical` recipe covers. Any other part needs only the one you will use |
| Choice | Which candidate looks closest to the target at game size and, when there are two, what the other loses (effort alone is never a reason) |
| Finish | Cross-section or profile (never a plain box or cylinder), shared material, cause-driven wear, and game-size details. Any intentionally plain part needs a `plain_parts` waiver with the owner's words |
| Proof | Close-up and game-size crop proving the choice works |

Before listing candidates, zoom in on the target peer and measure how many pixels its bevel, seam,
shadow, and highlight take. Check `<content>/<project>/style.json` `exemplars` for project bars
(otherwise use vanilla peers), and propose accepted frames as future exemplars.

Once the body is agreed, build the hardest element first to final quality (the form checkpoint in
`blendtorio:model`). If its proof looks weak, change techniques right away instead of polishing a weak
one later.

## Working cycle

Add `## Working cycle` to the brief of every machine with an animated or working layer before
modelling (following `model-mechanisms.md`). Static buildings with no animated or working layer
skip it.

- **Flow:** Where material enters, what happens to it, where it leaves, and which layer shows the
  middle step (workpiece, liquid, dust, glow, smoke, or mechanism).
- **Strategy:** Which "where the work shows" strategy the machine uses and the moving area's share.
- **Cycle:** Continuous loop, stroke cycle, or state chain; frame count, `animation_speed`, and
  cycle length at base speed. Any sub-loop using `repeat_count` must divide the cycle's frame count.
- **Mechanisms:** How many times each mechanism repeats per loop (pick counts that divide the frame
  count cleanly, like `4` buckets in `64` frames rather than `5`) and how many frames it needs.
- **Beats:** One row per motion span:

  | Frames | Part | What happens | Sound accent | Restart hidden by |
  |---|---|---|---|---|

  Fill the last column for every moving part with its exact seam technique: pattern pitch, start
  pose, held pose, occluder (an allow-list part), or light peak.
- **States:** Idle, stopping (`fadeout` or instant), night, frozen, and status signal, plus whether
  the shadow animates and which part leaves the resting silhouette.
- **Tint:** One row per recipe or resource channel, what part it colours, its sprite share, and
  `default_recipe_tint`.

## Current state and acceptance

Keep `brief.md` under `150` lines (`forge review` warns past that). Move old bounds, calculations,
and per-revision numbers into `log.md` so the brief shows only the current design and open choices.

End every decision bullet (`-` or numbered line) with its source tag:

- `[owner YYYY-MM-DD: "<short quote>"]` — decided or approved by the owner;
- `[project: <guidance file>]` — required by project rules;
- `[agent proposal]` or `[agent proposal: <note>]` — proposed by an agent or subagent.

Before adding an `owner` tag, copy the owner's exact words (typos included) into a `>` quote block
in `log.md`, putting each message in its own block directly under a dated heading with only blank
lines between and nothing else inside the `>` block:

```markdown
## Owner (2026-12-19)

> Rebuild as gp-f
```

- The tag's first quote must appear verbatim as whole words inside one `log.md` block, with at
  least two words or eight characters on each side of any `...` omission (a shorter quote must
  match an entire block under a dated heading). Capitalisation, line wraps, and trailing
  punctuation are ignored.
- Add the question the owner answered after the quote when helpful:
  `[owner YYYY-MM-DD: "Approve all", answering "..."]`.
- `forge review` flags any owner tag that fails this check (except items unchanged since the last
  accepted review, which stay a single advisory until edited). This verifies that the tag matches
  `log.md`, not that the owner spoke the words.
- Switch a tag to `owner` only after actual owner approval. `forge review` groups decisions by
  source, treating untagged lines as unknown. Log every owner-raised defect as an open objection
  until fixed or resolved by the owner.
- When the owner approves an element's look, tag it `owner` with their words and add that frame to
  `review.json` `design_references` as the regression baseline. A critique finding that would change
  an `owner` item goes to the owner as a question; do not apply it.

## Reuse decision

In the brief, name the shared asset, function, or collection you are reusing, which parameter it
lacks if it needs extension, or why nothing fits. Get approval before extending shared parts; keep
new parts local until adopted.

Save an owner-adopted part under `<content>/[<project>/]_library/models/<cat>/<id>/` with
`<id>.blend`, `preview.png`, and `receipt.json` (`sha256`, `donor`, `catalog`, origin at plan
centre `Z = 0`, `bounds_tiles`, `ground_contact`, `moving_safe`, required UVs and attributes).
Strip host positions, cameras, lights, and stray data, and verify placement, scale, materials, and
topology in a fresh scene.

## Save a rule or finding

Put every lesson in its single right home: an automated check for measurable defects, a docstring
for one function, project style for that project's look, and `brief.md` or `log.md` for one build.
Quote owner approval in the commit message for any class-wide judgement rule. Search recipes
before writing a new one, follow `RECIPE-FORMAT.md` (aim for ~300 words), start at `candidate`
status, and run `forge find --recipes check`.

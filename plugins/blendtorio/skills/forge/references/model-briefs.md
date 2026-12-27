# Briefs

Read when: writing or revising a bundle's `brief.md`, its technique plan, its working cycle or
its source tags.

Keep one current `brief.md` in the bundle. Resolve routine choices yourself; ask only when a
choice changes the intended result, source authority or external effects. Do not add an approval
step to an already authorized brief.

## Required design decisions

Research real references for the building's period and function before writing design options.
Start from the owner's references. Search images for the structural details still missing, with
two or three targeted queries, and inspect two to five clear photographs or drawings. Record each
URL or attachment path in the brief, and take three to seven structural anchors from them:
silhouette, proportions, openings, supports, joints and the feature that identifies the object.
References are evidence; do not trace them or carry their marks into the asset.

- For a machine, two sentences first: what enters, what acts and what leaves, and which one body
  takes the force (`model-form.md`).
- Purpose and how it works, from the real prototype and locale when a consumer project exists.
  A standalone asset uses the supplied brief without inventing a recipe.
- The three dominant visual reads, ranked. Two to five vanilla peers, each for a named comparison:
  massing, dominant surface, and each liquid or pipe surface. `peers.png` sets them beside the
  candidate at 64 px a tile.
- Massing before parts: footprint in tiles, the primary form and why it is not a box, the one tall
  element and its off-centre side, and the plan outline with its curved or oblique runs
  (`model-buildings.md`). Size the footprint from what the building holds and from its family,
  not from the prototype it replaces.
- Connections: whether it rotates, whether the body is one view or per facing, and the body face
  behind each connection's place in every facing, drawn from `forge.connections.declare` on the
  massing board. A place with no face moves before the owner approves the massing. The body
  carries no fitting there; the kit draws it (`model-connections.md`).
- Routes: walk the building as its workers do. Every door, stair, ramp, ladder, gate and pier
  names what it joins at both ends. A route ending in a wall, water or a drop is a fault.
- A concept blockout of plain masses in the shipping projection, its silhouette beside the
  nearest family member's. Check each allow-list row in the game-camera image against the rubric
  (`review-gate.md`) before the owner sees it. The request lists each row's job, where the
  blockout shows it, and each state the prototype shows the player with its part or "not shown".
  Get the massing approved before the technique plan. For a new machine the request is the
  three clay bodies in `model-form.md`. A draft being refined needs no blockout: show it beside
  its refined version.
- Family: the project's accepted builds of similar structure, in `review.json` `family`, with the
  parts and materials shared. A building without one says so.
- References by exact file and what each establishes: form, palette or finish. An owner-supplied
  image stays the reference for what they named unless they say otherwise.

  ```markdown
  - `references/owner-tank.png`: finish and palette of copper and lead [owner 2026-10-18: "match this image"]
  ```

- Resolve a colour or material word with more than one swatch (ochre, bronze) with the owner
  before material work, and record the sRGB value beside their words.
- Material roles and intended finish. Recipe-driven surface shares apply only when project
  guidance requires them.
- Ask whether the project uses vanilla's 45-degree camera. Record another camera and its source
  scene; it puts the build outside the projection contract (`render-projection.md`).
- Ground footprint, collision bounds, selection bounds, projected envelope and permitted overhang
  per side, in tiles. Overhang past one tile sets `shadow_margins`. Say whether each restriction
  applies to ground geometry or rendered pixels.
- A detail allow-list: each major visible component with its function, what it connects or
  supports, and its game-size read. For each accessory and plant, name the part or sprite it
  reuses. Add a row when design justifies a component rather than explaining geometry afterwards.
- For a machine: loop or stroke cycle, each mechanism with its job and opening, travel or strokes,
  and the passes carrying its working state (`model-mechanisms.md`), plus a working cycle section.
- Plan the game-size criteria per moving member, liquid and surface: size in pixels, load colour,
  and the features and grime that break each surface, with their cause.

## Technique plan

Write `## Technique plan` before modelling, after the form references are chosen. `forge review`
fails a brief without it or without its `Finish` column, and lists visible parts no row names.

One row per visible part, named as its objects are (`Door lintel` covers `Door lintel 0` to `2`),
and one per material role. Parts hidden at game size need no row. A row that cannot fill `Finish`
is a part not yet designed.

| Column | Content |
|---|---|
| Element | The allow-list row it builds. |
| Target | The feature to match, by file and region (concept, vanilla peer or project exemplar), and what it is made of at game size: a lit bevel, a dark seam, bolt heads, a cast shadow. |
| Candidates | At least two ways to build it, from `forge find`, the library, the recipes and the Blender manual. One only when a `canonical` recipe binds. |
| Choice | The candidate that reads closest to the target at game size, and what the cheaper one loses. Effort is not a reason. |
| Finish | Section or profile (never a bare box or cylinder), shared material, wear by cause, and the detail that must read at game size. A plain part needs a `plain_parts` waiver with the owner's words. |
| Proof | A close-up and the game-size crop showing the choice working. |

Study the target before listing candidates: enlarge the peer's crop and record how many pixels its
bevel, seam, shadow and highlight take. Exemplars are listed in `<content>/<project>/style.json`
`exemplars`; without them the vanilla peers are the bar. Propose an accepted build's frame as an
exemplar.

Once the body is agreed, build the hardest element first to finished quality (form checkpoint, the
`blendtorio:model` skill). When its proof falls short, change the technique rather than polishing a weak one later.

## Working cycle

A machine's brief has `## Working cycle`, written before modelling from `model-mechanisms.md`. A
building with no animated or working layer needs none.

- Flow: where material enters, what happens, where it leaves, and which layer shows the middle
  stage (workpiece, fluid, dust, glow, smoke or a mechanism).
- Strategy: the "where the work shows" row the machine follows and the moving region's share.
- Cycle: loop, stroke cycle or state chain; frames, `animation_speed`, loop length at base speed.
  Each sub-loop played with `repeat_count` divides the cycle's frame count.
- Mechanisms: how many times each repeats in the loop, a number that divides the frame count where
  it can, such as 4 buckets in 64 frames and not 5, and the pictures it needs.
- Beats: one row per span.

  | Frames | Part | What happens | Sound accent | Restart hidden by |
  |---|---|---|---|---|

  Every moving part's last column names its technique: pattern pitch, start pose, held pose,
  occluder (an allow-list part) or light peak.
- States: idle, stopping (`fadeout` or not), night, frozen and status signal; whether the shadow
  animates and which part leaves the silhouette.
- Tint: one row per recipe or resource channel, the part it colours, its share of the sprite, and
  `default_recipe_tint`.

## Current state and acceptance

Keep the brief under 150 lines (`forge review` advises past that). Put superseded bounds,
derivations and per-revision metrics in the bundle log. The brief states the current design and
open decisions.

End each decision item (a `-` or numbered list line) with its source tag:

- `[owner YYYY-MM-DD: "<short quote>"]` for a decision the owner made or approved;
- `[project: <guidance file>]` for project guidance;
- `[agent proposal]` or `[agent proposal: <note>]` for an agent's choice, including a subagent's.

Record the owner's words verbatim, typing errors included, as a `>` quote block in the bundle's
`log.md` before you tag them, and put nothing but the owner's own words in a `>` block. Put each
message in its own block directly under a dated heading, with only blank lines between:

```markdown
## Owner (2026-12-19)

> Rebuild as gp-f
```

The tag's first quote must appear in one block as whole words, at least two words or eight
characters around each `...` that stands for words left out; a shorter quote must be the whole
of a block directly under a dated heading. Case, line wrapping and end punctuation do not
matter. A quoted question the
owner answered goes after the quote: `[owner YYYY-MM-DD: "Approve all", answering "..."]`.
`forge review` makes a finding of each owner item that fails this, except an item unchanged
since the last accepted review, which is one advisory until it changes. The check
shows that a tag agrees with the log, not that the owner said the words.

Change a tag to `owner` only when the owner approves that item. `forge review` lists every
decision by source; an untagged item counts as unknown. Record each defect the owner raises as an
open objection until the design is revised or the owner resolves it.

When the owner says an element looks right, tag it `owner` with their words and add that frame to
`review.json` `design_references` as the regression baseline. A critique finding that would change
an `owner` item goes to the owner as a question; do not apply it.

## Reuse decision

Name in the brief the reused asset, function or collection, the missing parameter for
extension, or why nothing fits. Get approval before extending shared parts. Keep new parts
local. Save a part the owner adopts in
`<content>/[<project>/]_library/models/<cat>/<id>/` as `<id>.blend`,
`preview.png` and `receipt.json` (sha256, donor, catalog, origin at plan centre Z=0, bounds_tiles,
ground_contact, moving_safe, required UVs and attributes). Remove host coordinates, cameras,
lights and unrelated data. Test placement, scale, materials and topology in a fresh scene.

## Save a rule or finding

Use a check for measurable defects, a docstring for one function, project style for its look
and the brief or log for one build. For a class judgement quote owner approval in the commit.
Search recipes before adding one for a component. Follow `RECIPE-FORMAT.md`, aim for 300 words,
keep candidate status until adoption and run `forge find --recipes check`.

# Briefs

Keep one current `brief.md` in the asset bundle. Establish the intended result before modeling.
Use the user's decisions and applicable project guidance. Resolve routine choices autonomously.
Ask only when an unresolved choice changes the intended result, source authority or external effects.
Do not create an additional approval ceremony for an already authorized brief.

## Required design decisions

For a new building, research real-world references for its period and function before writing
design options.
Start from the owner's references. Search images for the structural details still missing, with
two or three targeted queries, and inspect two to five clear photographs or drawings. Record each
URL or attachment path in the brief, and take three to seven structural anchors from them:
silhouette, proportions, openings, supports, joints and the feature that identifies the object.
References are evidence; do not trace them or carry their marks into the asset.

- State the building's purpose and how it works. Use the real prototype and locale when a
  consumer project exists. For a standalone asset, use the supplied brief without inventing a recipe.
- Rank the three dominant visual reads. Name relevant neighbors and how the building differs
  from them at game size. Choose two to five vanilla peers, each for a named comparison: one
  for massing, one for the dominant surface, and one for each liquid or pipe surface the
  building shows. `peers.png` sets each beside the candidate at 64 px a tile.
- State the massing before any part: the footprint in tiles, the primary form and why it is not
  a box, the one tall element and the side it stands off-centre on, and the plan outline with its
  curved or oblique runs ([doctrine](building-doctrine.md#form)). Size the footprint from what the
  building holds, such as its court, rooms and working points, and from its family members'
  footprints, not from the prototype it copies or replaces. Name the vanilla peer whose massing
  it follows.
- For a building with connections, say whether it rotates and whether its body is drawn from one
  view or per facing. Name the body face behind each connection's place, in every facing for a
  one-view body, and draw the places `forge.connections.declare` returns on the massing board.
  A place with no face moves the connection or a feature before the owner approves the massing
  ([connections](connections.md#what-the-body-sheet-carries)). The body carries no pipe, spout,
  collar or flange there, rotatable or not: a baked stub shows where no pipe is joined. The
  fitting is a kit sprite the engine draws only while a pipe is joined
  ([construction/fluid-connection](../../model/recipes/construction-fluid-connection.md)).
- Walk the building as its workers do. List each route from the approach to every working point.
  Every door, stair, ramp, ladder, gate and pier names what it joins at both ends. A route that
  ends in a wall, in water or at a drop is a design fault.
- Draw a concept blockout of plain masses in the shipping projection
  ([projection contract](projection-contract.md)), with its silhouette beside the nearest family
  member's. Write the allow-list rows for its masses first. Before the owner sees it, check each
  row in the game-camera image against G3, G4 and the fittings rule
  ([rubric](asset-release-gate.md#review-rubric)). Fix agent and project-sourced choices; a fault
  in an `owner` item goes in the request as a question. The request lists each row's job and
  where the blockout shows it, and each state the prototype shows the player, such as a tank's
  fluid or a working light, with its part or "not shown". Get the owner's approval of the massing
  before writing the technique plan.
- Name the family: the project's accepted builds of similar structure, listed in `review.json`
  `family` ([build contract](build-contract.md#review-declaration)), and the parts, proportions
  and materials the building shares with each. A building without one says so.
- Name each reference by its exact file and what it establishes: form, palette or finish.
  Separate structural references from palette and style references. A house asset the owner
  points at is a reference for what they named; its later master or renders do not replace the
  image the owner supplied unless the owner says so. Follow an explicit user change to a
  pictured feature. Do not reject supplied art merely because other assets in a project were
  generated.

  ```markdown
  - `references/owner-tank.png`: finish and palette of copper and lead [owner 2026-10-18: "match this image"]
  ```
- Resolve a colour or material word that names more than one swatch, such as ochre (yellow or
  red) or bronze (bright or patinated), with the owner before material work, and record the
  chosen swatch as an sRGB value beside their words.
- State material roles and intended finish. Recipe-driven surface shares apply only when the
  target project's guidance requires them. A standalone asset has no inherited ingredient percentage.
- Ask whether the project draws its entities with vanilla's 45-degree camera. Record another
  camera and its source scene, which puts the build outside the
  [projection contract](projection-contract.md#what-factorio-actually-does).
- Distinguish ground footprint, collision bounds, selection bounds, projected body envelope and
  permitted visual overhang per side in tiles, which sets `shadow_margins` past one tile
  (`projection-sun.md § What the source casts`). Label units and directions. State whether a
  restriction applies to ground geometry or rendered pixels. Resolve incompatible constraints
  before detailing.
- Keep a detail allow-list. For each major visible component, name its function, connection or
  supported part, and intended game-size read. A row may cover repeated hardware. Explain an
  instrument's readable area and a tube's endpoints. For each accessory and plant, name the
  existing part, component or sprite it reuses ([doctrine](building-doctrine.md#form)).
  Decorative surface
  texture need not read as an individual component. Add or revise a row when design work justifies
  a component, rather than explaining unexplained geometry after the final render.
- For a machine, state whether it animates as a continuous loop or a stroke cycle, each
  mechanism with its job and the opening it works in, the loop's surface travel or strokes, and
  the passes that carry its working state ([machine-anatomy.md](machine-anatomy.md)). Write its
  [working cycle](#working-cycle) section.
- Plan for the doctrine's game-size criteria ([moving parts, detail density, liquids, grime](building-doctrine.md#at-64-pixels)):
  per moving member and load its size in pixels, per liquid its load colour, and per surface the
  features and grime that break it up, each with its cause.

## Technique plan

Write a `## Technique plan` section in the brief before modelling, after the form references are
chosen. It decides how each element is built, so the choice is the best-looking one and not the
first that works. `forge review` fails a brief without the section or without its `Finish`
column, and lists visible parts that no row names.

One row for every visible part, named as its objects are named (a row `Door lintel` covers
`Door lintel 0` to `Door lintel 2`), and one for each material role. Parts hidden at game size,
such as a buried footing, need no row. A row that cannot fill `Finish` is a part not yet designed:
design it before modelling it.

| Column | Content |
|---|---|
| Element | The allow-list row it builds. |
| Target | The feature it must match: a region of the concept, of a vanilla peer or of a project exemplar, named by file. State what that feature is made of at game size, such as a lit bevel, a dark seam, a row of bolt heads or a cast shadow. |
| Candidates | At least two ways to build it. Take them from `forge find "<element and intent>"`, the technique recipes and the Blender manual. A single candidate is allowed only when a `canonical` recipe binds. |
| Choice | The candidate that reads closest to the target at game size, with the reason. State what the cheaper candidate would lose. Effort is not a reason. |
| Finish | What the part carries from its first build: its section or profile (never a bare box or cylinder), its shared material or look, its wear by cause, and the detail that must read at game size, such as bark rings, plank joints or a bevel's highlight. A plain part needs a `plain_parts` waiver with the owner's words in `review.json`. |
| Proof | The image that shows the choice working: a close-up and the game-size crop. |

Study the target before listing candidates. Enlarge the vanilla peer's or the exemplar's crop of
that feature and record how many pixels its bevel, seam, shadow and highlight take. The element
is built to produce those pixels.

A project lists its exemplars, the accepted renders that set its quality bar, in
`<content>/<project>/style.json` `exemplars` ([build contract](build-contract.md#review-declaration)).
A project without exemplars uses the brief's vanilla peers as the bar. When the owner accepts a
build, propose its frame as an exemplar.

Build the plan's hardest element first and bring it to finished quality
([form checkpoint](blend-workflow.md#form-checkpoint)). When its proof falls short of the target,
change the technique. Do not carry a weak technique across the building and polish it afterwards.

## Working cycle

A machine's brief has a `## Working cycle` section, written before modelling from
[working-cycle.md](working-cycle.md). A building with no animated or working layer needs none.

- Flow: one line for where the material enters, what happens to it and where it leaves, and
  which layer shows the middle stage: fluid, dust, glow, smoke or a mechanism.
- Strategy: the row of [where the work shows](working-cycle.md#where-the-work-shows) the
  machine follows, and the region that moves, as a share of the body.
- Cycle: continuous loop, stroke cycle or state chain; frames, `animation_speed`, and the loop
  length at base speed. Each sub-loop played with `repeat_count` divides the cycle's frame
  count.
- Beats: a table with one row per span.

  | Frames | Part | What happens | Sound accent | Restart hidden by |
  |---|---|---|---|---|

  Every part that moves has a row whose last column names its
  [technique](working-cycle.md#hide-the-restart): a pattern pitch, the start pose, a held pose,
  the occluder it resets behind, or a light peak. An occluder is a part in the detail allow-list.
- States: what the machine shows when idle, when it stops (`fadeout` or not), at night, when
  frozen, and its status signal. Whether the shadow animates, and which part leaves the
  silhouette.
- Tint: one row per recipe or resource channel, the part it colours and its share of the sprite,
  and the `default_recipe_tint`.

## Current state and acceptance

Keep the brief within 400 lines. Put superseded bounds, derivations and per-revision metrics in
the bundle's existing log. The brief states the current design and open decisions.

End each decision item (a `-` or numbered list line) with its source tag:

- `[owner YYYY-MM-DD: "<short quote>"]` for a decision the owner made or approved;
- `[project: <guidance file>]` for applicable project guidance;
- `[agent proposal]` or `[agent proposal: <note>]` for an autonomous or delegated agent's
  choice, including one a subagent added before review.

Change a tag to `owner` only when the owner approves that item. `forge review` lists every
decision by source in the packet; an untagged item counts as unknown, not as owner authority.
Record each defect the owner raises in the brief as an open objection, and keep it until the
affected design is revised or the owner resolves it, so it survives a handoff or compaction.

When the owner says an element looks right, tag it `owner` with their words and add that frame to
`review.json` `design_references` as the regression baseline
([rubric](asset-release-gate.md#review-rubric)). A critique finding that would change an `owner`
item goes to the owner as a question; do not apply it.

The [form checkpoint](blend-workflow.md#form-checkpoint) owns the visual evidence before detail.
The [review rubric](asset-release-gate.md) owns independent visual acceptance. A prior accepted
frame protects against later regressions but does not prove the initial design was satisfactory.

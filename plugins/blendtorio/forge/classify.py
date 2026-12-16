"""Run the tool first; let its output name the failure class and the next context.

`BRIEF.md` § 6, "Classify first where tooling can decide":

    "For machine-decidable questions, run the tool before reading explanatory
    prose... Turn large troubleshooting prose into command + PASS meaning +
    typed FAIL class + conditional escalation."

and § Phase 6's worked shape:

    FAIL_CLASS: SCREEN_OCCLUSION   TARGET: DriveWheel   OCCLUDER: RollerL
    PHYSICAL_COLLISION: false      NEXT_JOB: forge-model / placement

This module is the taxonomy behind that. Each entry says: the symptom a person
reports, the **cheapest discriminating** tool for it, and — only for a FAIL —
the one context to open next.

## The two rules that make it worth having

**A passing gate loads no interpretation prose.** `next_context` is reached only
on a FAIL. That is the whole economy: a build that passes costs the tool run and
nothing else, where the old route opened a reference to find out what passing
meant.

**Measurement before modification.** A report is not a diagnosis. "The wheel is
invisible" must not become "make the wheel bigger" — the classes below separate
`SCREEN_OCCLUSION` from `PHYSICAL_COLLISION` precisely because they look
identical in a render and need opposite fixes. On the crusher those two bounds
were 0.71 tiles apart, and conflating them cost a revision.

## Why `next_job` matters as much as `next_context`

`forge-verify` diagnoses; it does not repair. Every class names which job owns
the fix, so the hand-back is a specific problem rather than a symptom passed on.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from forge import text

ROOT = Path(__file__).resolve().parents[1]

MODEL = "forge-model"
RENDER = "forge-render"
NOBODY = "none"


@dataclass(frozen=True)
class FailureClass:
    key: str
    symptoms: tuple[str, ...]
    """What a person actually reports, in their words."""

    tool: str
    """The cheapest discriminating check. Run this BEFORE any prose."""

    pass_means: str
    """What a clean result rules out -- so a pass can end the investigation.

    For the advisory checks this has to describe the NUMBERS, not the exit code:
    `integrity.py` exits 0 whatever it finds, so "it passed" is a reading, not a
    return value. Writing these as exit codes would have been the same
    overstatement `forge/gates.py` refuses to make about the same scripts.
    """

    next_context: str
    """The ONE thing to open on a FAIL. Never opened on a pass."""

    next_job: str
    fields: tuple[str, ...] = ()
    """What the classification must carry back, beyond the class name."""

    note: str = ""


CLASSES: tuple[FailureClass, ...] = (
    FailureClass(
        key="SCREEN_OCCLUSION",
        symptoms=("invisible", "cannot see", "can't see", "does not show up",
                  "not showing", "hidden", "does the part read", "disappeared",
                  "part exists but cannot be seen", "looks wrong"),
        tool="blender -b -P run.py -- --build <build> --stage occlusion",
        pass_means="the part owns pixels in the shipped sprite, so it is not an "
                   "occlusion problem at all -- look at value or size next.",
        next_context="references/render-projection.md § Seeing inside a building",
        next_job=MODEL,
        fields=("TARGET", "OCCLUDER", "PHYSICAL_COLLISION"),
        note="**Read it per object, not per collection.** The crusher's hopper "
             "reached its physical limit with every collection number improving "
             "while GEAR_TRAIN went 2.39% -> 0.21% -- the drive wheel deleted "
             "and the mainspring meshing into timber.",
    ),
    FailureClass(
        key="PHYSICAL_COLLISION",
        symptoms=("intersect", "intersecting", "passes through", "overlap",
                  "overlapping", "driven through", "poking through",
                  "pokes through", "two objects intersect"),
        tool="blender -b -P run.py -- --build <build> --stage clearance",
        pass_means="no pair of evaluated meshes overlaps over the full "
                   "relative-engagement cycle.",
        next_context="recipes/technique-origins-transforms-parenting.md",
        next_job=MODEL,
        fields=("PAIR", "WORST_OVERLAP"),
        note="Distinct from SCREEN_OCCLUSION and the distinction is the whole "
             "point: `y + z` is DRAW ORDER, not contact. On the crusher the two "
             "bounds were 0.71 tiles apart and conflating them cost a revision.",
    ),
    FailureClass(
        key="MESH_CORRUPTION",
        symptoms=("normals", "bad normals", "inverted normals", "black faces",
                  "non-manifold", "generator bug", "mesh is broken",
                  "mesh corrupted"),
        tool="blender -b -P scripts/integrity.py -- --build <build>",
        pass_means="the SUMMARY line reports zero defects -- zero-area faces, "
               "duplicate-vertex faces, interior non-manifold edges, loose "
               "vertices. Read the number: the script exits 0 whatever it "
               "finds, so the exit code is not the verdict.",
        next_context="recipes/technique-normals-and-mesh-repair.md",
        next_job=MODEL,
        fields=("OBJECT", "DEFECT", "COUNT"),
        note="The only gate that sees a GENERATOR bug. It exits 0 whatever it "
             "finds, so the numbers are the verdict.",
    ),
    FailureClass(
        key="BOOLEAN_NO_CUT",
        symptoms=("boolean", "no visible cut", "the cut did not happen",
                  "hole is missing", "hole is not there", "nothing changed",
                  "subtraction did nothing", "boolean produces no visible cut"),
        tool="blender -b -P run.py -- --build <build> --stage occlusion",
        pass_means="the object behind those pixels is the one you expected, so "
                   "the cut is present and the problem is elsewhere.",
        next_context="recipes/technique-boolean-cut.md",
        next_job=MODEL,
        fields=("TARGET", "CUTTER", "CUT_PRESENT"),
        note="**A cut that did not happen looks identical to one that did** "
             "until you ask which object drew the pixels behind it. Note what "
             "the recipe says first: no Python in this repo creates a Boolean. "
             "One ships inside a water wheel's source .blend, so if you are "
             "looking at a Boolean here it is either that one or something new, "
             "and direct construction is the checked route for a wall.",
    ),
    FailureClass(
        key="LOOP_NOT_CLOSED",
        symptoms=("loop", "animation jumps", "stutters", "jerks",
                  "seam in the animation", "does not loop", "loop does not close"),
        tool="blender -b -P scripts/integrity.py -- --build <build>",
        pass_means="the whole-scene loop-closure residual is at render-noise "
               "level. Read the number, not the exit code -- the script exits 0 "
               "whatever it finds, and 0.67 px reads as noise and is not.",
        next_context="references/model-mechanisms.md -- the whole-number fold and aliasing rules; the gearing leaves have no sub-headings, so grep for `fold` or `turns`",
        next_job=MODEL,
        fields=("RESIDUAL_PX", "COLLECTION"),
        note="KD-tree nearest-vertex, never a per-index diff -- a part on a "
             "fractional turn lands the same SHAPE on different indices. Whole "
             "scene is the verdict, per collection the diagnostic; per object "
             "is noise, because a bolt ring lands each bolt where a sibling was.",
    ),
    FailureClass(
        key="FRAME_CLIP",
        symptoms=("clipped", "clipping", "cut off", "cropped",
                  "outside the frame", "at the frame edge",
                  "frame clips geometry"),
        tool="blender -b -P scripts/framing_probe.py -- --build <build>",
        pass_means="every frame's u/v extremes sit inside the frame with dead "
                   "band to spare. Read the printed dead band, not the exit "
                   "code -- like integrity.py, this one exits 0 whatever it "
                   "finds; it is a solver, not a verdict.",
        next_context="references/render-projection.md § Measure the framing",
        next_job=RENDER,
        fields=("AXIS", "OVERRUN_TILES", "SOLVED_MODEL_HEIGHT"),
        note="**The prompt names the class, so this does not need forge-verify "
             "at all** -- it is forge-render's own. The probe SOLVES the "
             "model_height the content needs; it does not just complain.",
    ),
    FailureClass(
        key="BELT_FLOW_REVERSED",
        symptoms=("flows backwards", "belt runs the wrong way",
                  "inlet runs backwards", "reversed flow", "wrong direction",
                  "flowing the wrong way"),
        tool="python scripts/measure_flow.py <build>",
        pass_means="every row's measured displacement is confidently downstream.",
        next_context="references/class-belts-structures.md § The two constraints buildings never have",
        next_job=RENDER,
        fields=("ROW", "DIRECTION", "PX_PER_FRAME"),
        note="**Run this BEFORE briefing anyone.** An agent briefed on an "
             "unmeasured flow report chased a phantom for 43 minutes.",
    ),
    FailureClass(
        key="STALE_OUTPUT",
        symptoms=("in game", "in-game", "deployed", "the fix did not take",
                  "still wrong after", "shipped art", "looks wrong"),
        tool="git log -1 -- <the build's source file>   vs the sheet's mtime",
        pass_means="the shipped sheet is newer than the source that makes it.",
        next_context="nothing -- a stale deployment explains it and there is no "
                     "defect to diagnose",
        next_job=NOBODY,
        fields=("SOURCE_COMMIT", "SHEET_MTIME"),
        note="Check this FIRST on any in-game report. The fix may already be in "
             "HEAD, undeployed, and every minute spent diagnosing is wasted.",
    ),
    FailureClass(
        key="TONE_MISS",
        symptoms=("too bright", "too dark", "washed out", "looks flat",
                  "tone", "tonal", "reads wrong beside vanilla", "looks wrong",
                  "colour is off", "color is off",
                  "too saturated", "looks like paint", "too glossy",
                  "glossy orange paint"),
        tool="python scripts/tone.py out/<id>/resting/0000.png <tiles>, the frame "
             "at rest `forge verify <id> --set render` writes for a build with a "
             "mechanism pass; out/<id>/base/0000.png for a build without one",
        pass_means="every row the consumer's band carries for that asset "
                   "class sits inside it: median, p5, p95 and saturation, "
                   "hot_saturated where the band caps it (a "
                   "building band), and brightness, contrast, richness, edge "
                   "and each part's rows on its own pass where the band has "
                   "them. A row the band does not carry is reported, "
                   "not judged.",
        next_context="references/render-compositing.md § Diagnosing a tonal miss",
        next_job=MODEL,
        fields=("STATISTIC", "MEASURED", "BAND"),
        note="Locate the pixels before touching an albedo, and judge beside "
             "vanilla, never alone. Which band depends on the consumer AND the "
             "asset class -- `scripts/style.py band <consumer> --class <c>`.",
    ),
    FailureClass(
        key="RECIPE_MISMATCH",
        symptoms=("improvised", "by hand", "built by hand",
                  "should there be a helper", "is this the right way",
                  "instead of the recipe"),
        tool='python scripts/recipe.py search "<component and intent>"',
        pass_means="no recipe covers the construction, so freeform is the "
                   "honest path, or the build follows the recipe it names.",
        next_context="the named recipe -- `python scripts/recipe.py show <name>`",
        next_job=MODEL,
        fields=("RECIPE", "REUSABLE IMPL"),
        note="The improvisation gate binds only to a canonical recipe. A build "
             "that cannot use one states RECIPE_MISMATCH with the reason.",
    ),
    FailureClass(
        key="STYLE_PACKET_STALE",
        symptoms=("style changed", "palette moved", "is this packet current"),
        tool="python scripts/style.py check <build>",
        pass_means="the packet's profile version, profile hash and "
                   "render-contract version all still match.",
        next_context="recompile the packet, then re-judge the asset against the "
                     "moved profile",
        next_job=MODEL,
        fields=("WHAT_MOVED",),
        note="Do not just stamp the new hash on. Something about how the asset "
             "should look has changed.",
    ),
    FailureClass(
        key="CLEAN_SOURCE_BROKEN",
        symptoms=("does not rebuild", "only works in the GUI",
                  "different every run", "different geometry", "cannot reproduce",
                  "gives different"),
        tool="python scripts/gate.py run <build> --set model   "
             "(and read the clean-source row)",
        pass_means="the clean-source row PASSes -- two independent fresh "
                   "headless builds produced the same evaluated-geometry "
                   "digest. There is no CLI for one gate, so this command runs "
                   "the whole model set; a failure in any OTHER row is a "
                   "different problem and must not be read as this one.",
        next_context="recipes/technique-origins-transforms-parenting.md, and "
                     "references/model-mcp.md if it only works live",
        next_job=MODEL,
        fields=("DIGEST_A", "DIGEST_B"),
        note="Two different digests mean construction is not deterministic; no "
             "digest at all means it does not build headlessly, which is "
             "live-session contamination.",
    ),
)

BY_KEY = {c.key: c for c in CLASSES}

assert len(BY_KEY) == len(CLASSES), "duplicate failure-class key"


def classify(symptom: str) -> list[FailureClass]:
    """Which checks discriminate this report, cheapest-first. Empty if none.

    Deliberately returns a LIST. "The building looks wrong" is genuinely
    ambiguous, and the honest answer is the two or three checks that would tell
    them apart -- not a guess dressed as a diagnosis.
    """
    wanted = text.words(symptom)
    if not wanted:
        return []
    scored = []
    for cls in CLASSES:
        best = 0.0
        for phrase in cls.symptoms:
            words = text.words(phrase)
            if not words:
                continue
            covered = len(words & wanted) / len(words)
            if covered == 1.0:
                # The whole phrase is present. A one-word symptom like
                # "invisible" counts here, and it should: it IS the report.
                best = max(best, 100.0 if len(words) > 1 else 80.0)
            else:
                best = max(best, 70.0 * covered)
        if best >= 45:
            scored.append((best, cls))
    return [cls for _score, cls in sorted(scored, key=lambda p: (-p[0], p[1].key))]


def report(cls: FailureClass, **values: str) -> str:
    """The classification, in the brief's own shape.

    A hand-back is a specific problem plus who owns it, never a symptom passed
    along.
    """
    lines = [f"FAIL_CLASS: {cls.key}"]
    for field in cls.fields:
        lines.append(f"{field}: {values.get(field, '?')}")
    lines.append(f"NEXT_JOB: {cls.next_job}")
    lines.append(f"NEXT_CONTEXT: {cls.next_context}")
    return "\n".join(lines)

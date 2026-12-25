"""Forge's acceptance gates, defined once.

`BRIEF.md` § 1.4:

    "Gate lists have one owner. The model-gate set and render-gate set are
    defined once in a structured/executable owner ... and every skill -- model,
    render, verify -- invokes that owner. Gate lists are never restated in skill
    prose, so forge-model and forge-verify cannot drift on what 'verified'
    means."

This module is that owner. Before it existed the same battery was written out by
hand in at least eight places -- `forge/SKILL.md` twice, four of the references
since merged into the prefixed set, and the retired `scripts/build.ps1`'s
comment block -- which is how two files come to disagree about what a finished
build has been checked for. Anything that wants to know the gates asks here:

    python scripts/gate.py list
    python scripts/gate.py run <build> --profile production

Each gate belongs to one verification profile (BRIEF C6): production, expert or maintainer.
Its sets are the stage it runs at: `model` checks a source before rendering, `render` checks
rendered output, and `tools` are measurements that cannot fail.

Two facts about this repo shape the design.

**Two interpreters, permanently.** Half these gates need Blender's Python (they
want evaluated meshes); half need system Python (they want Pillow). Neither can
import the other's. So a gate is a *subprocess description*, never a function
call, and this module stays stdlib-only so either interpreter can import it to
ask what the gates are. It is not in the `contract`/`gear`/`lua` dependency-free
trio, but it obeys the same rule for the same reason.

**Not every gate currently has a verdict, and pretending otherwise would be
worse than the duplication this replaces.** `scripts/integrity.py`,
`--stage efficiency`, `--stage occlusion`, `scripts/framing_probe.py` and
`scripts/turntable.py` print numbers and exit 0 whatever they find; `--stage
clearance` only enforces on a build that has declared `CLEARANCE_ALLOW`. So
every gate declares its own `enforcement` and the CLI prints it. Promoting an
advisory gate to blocking means giving it a threshold inside its own script --
a deliberate change, never a side effect of being listed here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Sequence

from . import entities, paths

ROOT = Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------- interpreters

BLENDER_DEFAULT = str(paths.installed_blender() or "blender.exe")
"""The newest standard install, used when no Blender is configured (`forge.paths`)."""


def blender() -> str:
    """Blender's executable: the configured one (`forge.paths.setting`), else `BLENDER_DEFAULT`."""
    value, _ = paths.setting("blender")
    return value or BLENDER_DEFAULT


def system_python() -> str:
    """System Python 3.12 -- the one with Pillow.

    `sys.executable` is blender.exe when this module is imported inside Blender,
    which is exactly the interpreter these gates must NOT run in, so fall back
    to whatever `python` is on PATH there. `FORGE_PYTHON` overrides.
    """
    override = os.environ.get("FORGE_PYTHON")
    if override:
        return override
    exe = Path(sys.executable).name.lower()
    return "python" if exe.startswith("blender") else sys.executable


# --------------------------------------------------------------- vocabulary

BLOCKING = "blocking"
"""Non-zero exit means the work is not accepted. Full stop."""

CONDITIONAL = "conditional"
"""Enforces only when the build has opted in; advisory on a build that has not."""

ADVISORY = "advisory"
"""Prints a measurement and exits 0 whatever it finds. A reader decides.

An advisory gate is not a weak gate -- `integrity.py` is the only check that
sees a generator bug -- it is a gate whose threshold lives in a human's head
today. Moving one to BLOCKING means writing that threshold into its script.
"""

MODEL = "model"
RENDER = "render"

TOOLS = "tools"
"""Not an acceptance set: the measurements that cannot fail.

A gate whose enforcement is ADVISORY exits 0 whatever it finds, so putting it
in `model` or `render` spent a reader's attention on a row that can only ever
say MEASURED. These four are real and worth running -- `integrity` is still the
only thing that sees a generator bug -- they are just not verdicts, so they
live in their own set and `gate.py list` does not print them by default.
Promoting one back means writing its threshold into its own script, which is
the same bar as before.
"""

PRODUCTION = "production"
"""Every build, on every run (BRIEF C6). Every applicable gate runs, a missing required input
fails, and a gate that does not apply states why."""

EXPERT = "expert"
"""On request or on a flagged build: production plus the slow comparisons and the diagnostics."""

MAINTAINER = "maintainer"
"""Repository changes: tests, corpus health, layout and capability checks. Not build checks."""

PROFILES = (PRODUCTION, EXPERT, MAINTAINER)

BUILDING = "building"
BELT = "belt"
STRUCTURE = "structure"
ROTATED = "rotated"
ITEM = "item"
RESOURCE = "resource"
ALL_CLASSES = (BUILDING, BELT, STRUCTURE, ROTATED, ITEM, RESOURCE)
"""Every render class (`forge.render_classes.CLASSES`), in the order `classes_of` reports them."""
ENTITY_CLASSES = (BUILDING, BELT, STRUCTURE)
"""The classes a gate applies to unless it names its own. A rotated build runs only the gates
that name it, as before it was classified; an item build runs the item gates and those that name
it (`ITEM_GATES`)."""
WITH_ITEM = ENTITY_CLASSES + (ITEM,)


def declared_asset_class(build: str) -> str | None:
    """The tonal asset class the build declares: its bundle's `review.json`
    `asset_class`, else the class its compiled style packet records.

    **Not the same axis as `ALL_CLASSES`.** Those say which kind of build a
    gate applies to; this says which BAND the build is measured against.
    `tone.py` defaults to the building band, which is right for most
    of the corpus and wrong for anything that is not a building: a
    reed boat measured against a band sampled from `stone-furnace`
    fails p95 on all 64 yaws for sitting at the value its own fleet sits at.
    A review requires `review.json` `asset_class`; a bundle not reviewed since
    may carry the class only in `packet.json`, or nowhere. When both files name
    one, they must agree: otherwise the band would depend on which was read.

    Read as JSON here, importing `forge.style` only inside the call for the
    path, so this module keeps the no-dependency rule that lets either
    interpreter ask what the gates are.
    Returns None when neither file names a class, which leaves tone.py's default.

    A malformed file RAISES rather than reporting None. Those are different
    facts -- "this build declares no class" against "this build's file is
    broken" -- and collapsing them would silently measure a vessel against the
    building band because a comma was missing.
    """
    from .style import packet_path

    packet = packet_path(build)
    if packet is None:
        return None
    declared = {}
    for path in (packet.with_name("review.json"), packet):
        if path.exists():
            name = json.loads(path.read_text(encoding="utf-8")).get("asset_class")
            if name:
                declared[path.name] = name
    if len(set(declared.values())) > 1:
        raise Unresolved(f"{build}: review.json asset_class {declared['review.json']!r} and "
                         f"packet.json asset_class {declared['packet.json']!r} disagree; "
                         f"recompile the packet with `scripts/style.py packet {build} --write`")
    return next(iter(declared.values()), None)


def _class_flag(build: str) -> list[str]:
    """`--class <cls>` for tone.py, or nothing."""
    cls = declared_asset_class(build)
    return ["--class", cls] if cls else []


class Inapplicable(Exception):
    """Raised while building a gate's command when the gate does not apply to the build."""


class Unresolved(Exception):
    """Raised while building a gate's command when a required input cannot be resolved."""


def _consumer_flag(build: str) -> list[str]:
    """Resolve consumer from the build authority, never its output filename. A build that is not
    mod art has no band to judge (N/A); one no profile claims fails with the reason."""
    from .style import NotAnAsset, consumer_of_build

    try:
        return ["--consumer", consumer_of_build(build)]
    except NotAnAsset as exc:
        raise Inapplicable(exc.args[0]) from exc
    except KeyError as exc:
        raise Unresolved(exc.args[0]) from exc


HEIGHT_CRITERION_HELPERS = (
    "scripts/tone.py", "forge/gates.py", "forge/style.py", "library/style/style.json",
)
"""The readers and shared style data a height criterion binds; the build's consumer profile,
`<content>/<project>/style.json`, is bound beside them."""


def declared_height_criterion(build: str) -> Path | None:
    """An asset's explicit height contract, bound into its review target.

    Assets without this declaration keep their consumer's height band. A
    broken declaration raises instead of silently reverting to that band.
    """
    if not build.isidentifier():
        raise ValueError(f"invalid height-criterion build identity: {build!r}")
    try:
        asset_root = paths.bundle_dir(build.replace("_", "-"))
    except entities.UnknownBuild:
        return None
    if asset_root is None:
        return None
    review = asset_root / "review.json"
    if not review.is_file():
        return None
    data = json.loads(review.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{review}: expected a review object")
    if "tone_height_criterion" not in data:
        return None
    name = data["tone_height_criterion"]
    if not isinstance(name, str) or not name:
        raise ValueError(f"{review}: tone_height_criterion must name a file")
    base = paths.record_base(build.replace("_", "-"))
    path = paths.resolve(base, name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(asset_root.resolve()):
        raise ValueError(f"{review}: height criterion must belong to this asset")
    from .style import consumer_file, consumer_of_build

    helpers = data.get("review_helpers", ())
    profile = consumer_file(consumer_of_build(build))
    required = {*HEIGHT_CRITERION_HELPERS, paths.record(base, profile), paths.record(base, path)}
    if not isinstance(helpers, list) or not all(isinstance(h, str) for h in helpers):
        raise ValueError(f"{review}: height criterion requires review_helpers")
    missing = required.difference(helpers)
    if missing:
        raise ValueError(f"{review}: unbound height criterion dependencies: {sorted(missing)}")
    return path


def _height_flag(build: str) -> list[str]:
    path = declared_height_criterion(build)
    return ["--build", build] + (["--height-criterion", str(path)] if path else [])


@dataclass(frozen=True)
class Context:
    """What a gate needs to know beyond the build's name.

    `tiles` and `frame` have no repo-wide default on purpose. `tone.py`'s second
    argument is the footprint **in tiles** and passing the wrong one is silently
    wrong by exactly that factor; a build's footprint lives in its `EntitySpec`,
    which system Python cannot import (it pulls in `bpy`). So the caller states
    it or the gate is skipped, rather than a plausible guess being measured.
    """

    build: str
    tiles: int | None = None
    frame: str | None = None
    stride: int | None = None
    raw: str | None = None
    """The folder holding `<asset id>/` with the frames a gate that reads every view measures: a
    review packet's `raw`; None reads the output root `forge run` writes."""

    def __post_init__(self):
        # Gates take the module id (`calib_tank`); `forge` verbs take the bundle id
        # (`calib-tank`). Both name one build, so a gate never sees the bundle form.
        object.__setattr__(self, "build", self.build.replace("-", "_"))


@dataclass(frozen=True)
class Gate:
    key: str
    title: str
    sets: tuple[str, ...]
    interpreter: str  # "blender" | "system"
    enforcement: str
    measures: str
    argv: Callable[[Context], list[str]]
    profile: str = PRODUCTION
    classes: tuple[str, ...] = ENTITY_CLASSES
    needs: tuple[str, ...] = ()
    note: str = ""
    unenforced_marker: str = ""
    """Output that proves a CONDITIONAL gate ran without enforcing anything.

    Without this, a build that has not opted in exits 0 and scores an
    indistinguishable PASS -- "checked" and "not checked" printing the same word
    is worse than not listing the gate.
    """
    workspace_only: bool = False
    """The gate checks the Factorio workspace around the engine, so an installed engine has
    nothing for it to check."""
    accepted_marker: str = ""
    """Output that proves a gate passed only through a recorded owner decision, which the
    verdict reports as ACCEPTED-EXPERT, never as PASS (BRIEF C6)."""
    concurrent: bool = False
    """The gate may run beside other gates (`run_profile`): it builds or opens its scene in its
    own process, uses no GPU, and writes only outputs no other gate reads. A gate that renders
    or bakes leaves this False and runs one at a time, in registry order."""

    def missing(self, ctx: Context) -> list[str]:
        return [name for name in self.needs if getattr(ctx, name, None) is None]

    def inapplicable(self, build_classes: Sequence[str] | None) -> str | None:
        """Why the gate does not apply to a build of `build_classes` here, or None."""
        if self.workspace_only and paths.workspace_root() is None:
            return "runs only inside the Factorio workspace"
        if build_classes is not None and not set(self.classes) & set(build_classes):
            return (f"applies to {'/'.join(self.classes)} builds; this build is "
                    f"{'+'.join(build_classes) or 'unclassified'}")
        return None


LIVE_OUTPUT = ("--python-expr", "import sys; (sys.stdout.reconfigure)(line_buffering=True)")
"""Blender holds its Python's printed lines back until it exits when a pipe reads them, which would
make a healthy gate look stalled (`forge.review.STALL_SECONDS`). It ignores PYTHONUNBUFFERED. The brackets keep the call out of the queue's job name, which
takes any `module.function(` here for a stage (`forge.bl.gpu_queue.job_args`)."""


def _blender_stage(stage: str, *extra: str) -> Callable[[Context], list[str]]:
    def argv(ctx: Context) -> list[str]:
        out = [blender(), "-b", *LIVE_OUTPUT, "--python-exit-code", "1",
               "-P", str(ROOT / "run.py"), "--",
               "--build", ctx.build, "--stage", stage]
        if stage == "clearance" and ctx.stride:
            out += ["--stride", str(ctx.stride)]
        return out + list(extra)
    return argv


def _blender_script(name: str) -> Callable[[Context], list[str]]:
    def argv(ctx: Context) -> list[str]:
        return [blender(), "-b", *LIVE_OUTPUT, "--python-exit-code", "1",
                "-P", str(ROOT / "scripts" / name), "--",
                "--build", ctx.build]
    return argv


def _script(name: str, *args: str) -> Callable[[Context], list[str]]:
    def argv(ctx: Context) -> list[str]:
        return [system_python(), str(ROOT / "scripts" / name), ctx.build, *args]
    return argv


def _fill_argv(ctx: Context) -> list[str]:
    """`scripts/footprint_fill.py` on a ground building. A build that is also a belt, structure,
    rotated sprite, item or resource has no single ground footprint edge to fill, so the gate does
    not apply to it."""
    others = sorted(set(classes_of(ctx.build)) - {BUILDING})
    if others:
        raise Inapplicable(f"footprint fill measures ground buildings; this build is also "
                           f"{'+'.join(others)}")
    return ([system_python(), str(ROOT / "scripts" / "footprint_fill.py"), ctx.build]
            + (["--raw", ctx.raw] if ctx.raw else []))


def _tree_argv(ctx: Context) -> list[str]:
    """`scripts/tree_shape.py`, which says itself which builds are not trees. A build that is also
    a belt, structure, rotated sprite, item or resource draws no standing tree."""
    others = sorted(set(classes_of(ctx.build)) - {BUILDING})
    if others:
        raise Inapplicable(f"tree shape measures standing trees; this build is also "
                           f"{'+'.join(others)}")
    return ([system_python(), str(ROOT / "scripts" / "tree_shape.py"), ctx.build]
            + (["--raw", ctx.raw] if ctx.raw else []))


# ------------------------------------------------------------------ the gates
#
# One entry per gate. `measures` is the single sentence a skill is allowed to
# quote; anything longer, including the traps, belongs in the gate's own docstring
# or its `note`.

MODEL_GATES: tuple[Gate, ...] = (
    Gate(
        key="tests",
        title="Contract tests",
        sets=(MODEL, RENDER),
        profile=MAINTAINER,
        interpreter="system",
        enforcement=BLOCKING,
        measures="The pure-Python contract: projection, belt and structure "
                 "geometry, gear profile shape, sheet layout.",
        argv=lambda ctx: [system_python(), "-m", "pytest", str(ROOT / "tests"), "-q"],
    ),
    Gate(
        key="source-audit",
        title="Build adapter efficiency audit",
        sets=(MODEL,),
        interpreter="system",
        enforcement=BLOCKING,
        measures="AST of the build's Python, not .blend contents: bpy.ops use and per-frame geometry are "
                 "errors; repeated literal calls, big object loops and a material "
                 "factory in a loop are warnings.",
        argv=_script("audit_build.py"),
        classes=WITH_ITEM,
        note="Errors fail. Warnings fail only under --strict, which this "
             "owner does not pass, so a warning never blocks through here.",
    ),
    Gate(
        key="clearance",
        title="Whole-scene interpenetration",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Every pair of evaluated meshes, AABB-prefiltered then BVH "
                 "face overlap, swept over the full relative-engagement cycle.",
        argv=_blender_stage("clearance"),
        concurrent=True,
        unenforced_marker="ADVISORY",
        note="Enforces only on a build that declares CLEARANCE_ALLOW; on one "
             "that does not, forge/bl/clearance.py returns 0 whatever it finds "
             "and prints ADVISORY -- which this owner reports as NOT-ENFORCED, "
             "never as PASS. Declaring the list is how a build opts in.",
    ),
    Gate(
        key="holdout-ties",
        title="Drawn faces tied with held-out faces",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="In every pass that holds solids out, at every frame it ships, "
                 "a drawn face within 1e-4 tile of a held-out face along its "
                 "normal, with normals within 1 degree of parallel, fails.",
        argv=_blender_script("holdout_ties.py"),
        concurrent=True,
        classes=(BUILDING,),
        unenforced_marker="NO_HOLDOUT_PASS",
        note="Geometry only, no GPU. A tied pair renders in BVH order, so the "
             "pixel can flip whenever the scene changes. Stop the drawn member "
             "5 mm inside the held-out solid. For a saved candidate run "
             "scripts/holdout_ties.py --source directly.",
    ),
    Gate(
        key="shadow-source",
        title="Only the rig casts the shadow",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=BLOCKING,
        measures="In every view, no source shadow catcher, no light the rig does not own, "
                 "no render-visible caster hidden or wire-drawn in the viewport or unseen by "
                 "the camera, and no flat object on the ground with over 0.05 square tiles "
                 "beyond the footprint.",
        argv=lambda ctx: [*_blender_script("shadow_check.py")(ctx), "--check", "source"],
        concurrent=True,
        classes=(BUILDING,),
        unenforced_marker="NO_SHADOW_PASS",
        note="Geometry only, no GPU. The casters are those the shadow pass keeps "
             "(render.pass_exclusions). Rules: render-projection.md § What the source casts.",
    ),
    Gate(
        key="shadow-reach",
        title="Cast shadow fits its derived frame",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=BLOCKING,
        measures="In every view and shadow frame, every caster vertex's cast point widened "
                 "by its penumbra lies inside the shadow frame geometry(spec, 'shadow') "
                 "derives. A caster over 0.02 tile above model_height prints a NOTE.",
        argv=lambda ctx: [*_blender_script("shadow_check.py")(ctx), "--check", "reach"],
        concurrent=True,
        classes=(BUILDING,),
        unenforced_marker="NO_SHADOW_PASS",
        note="Geometry only, so an overhang past the frame's one-tile pad fails before the "
             "first render rather than at the packer. Fix it with model_height or "
             "shadow_margins on the reported side; --json prints each side's clearance. "
             "Height above model_height is a note because approved masters carry it "
             "inside the pad, and correcting it moves their base frame.",
    ),
    Gate(
        key="scene",
        title="Normalized scene against the scene standard",
        sets=(RENDER,),
        interpreter="blender",
        enforcement=BLOCKING,
        measures="After rig.apply on each declared view, the evaluated camera, frame, output, "
                 "holdouts and colour management equal the scene invariants. Sun direction and "
                 "disc, fill shadow suppression and preserved lighting checks pass. Look "
                 "departures are reported without blocking.",
        argv=lambda ctx: [*_blender_script("scene_check.py")(ctx), "--contract-only"],
        concurrent=True,
        classes=(BUILDING, STRUCTURE),
        note="Reads the scene, no render and no GPU. A pinned look does not override projection "
             "or light geometry. Run forge scene check for the full diagnostic. A pinned "
             "override without SCENE_PIN_REASON prints a note. "
             "Tiers: skills/forge/references/render-contract.md.",
    ),
    Gate(
        key="finish-certified",
        title="Textures stay pinned to moving parts",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Each moving or deforming part that reads a Worn finish group or the "
                 "world, on the saved source. A part passes when every read its colour, "
                 "roughness and metal take holds still on the part, or when a fresh rest "
                 "bake (by provenance hash) replaces every world read. A rest bake passes "
                 "only when the motion is rigid, the evaluated mesh, baked UVs and atlas "
                 "selector hold still over the scan frames, every finish face reads the "
                 "atlas, every bilinear filter footprint reads finished texels only, no "
                 "texel deeper than 0.01 inside a face is unbaked or shared with another "
                 "island's point over a texel away, and no shader path the bake does not "
                 "replace reads the world.",
        argv=lambda ctx: [*_blender_script("finish_check.py")(ctx), "--check", "certify"],
        concurrent=True,
        classes=(BUILDING,),
        unenforced_marker="NO_MOVING_FINISH",
        accepted_marker="ACCEPTED_EXPERT",
        note="Bakes nothing. A refused part prints its reasons (forge.finish.REASONS). "
             "Fix it by pinning the part's look (moving=True or wear.localize), joining "
             "the pieces that move together, or baking at rest with "
             "forge.bl.finish.bake_world_reads when a part bends or needs a shadow from "
             "something that moves differently (technique-machine-grime.md, Moving "
             "parts). Run --profile expert (finish-swim, finish-wear) only to settle a "
             "doubt or for an owner decision.",
    ),
    Gate(
        key="finish-swim",
        title="Texture swim on moving parts",
        sets=(MODEL,),
        profile=EXPERT,
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Each moving part that reads a Worn finish group, or whose "
                 "material reads the world directly (forge.finish.WORLD_READS), its "
                 "shaded albedo baked to its own UVs at every sixteenth of the loop that "
                 "shows it and compared with the rest frame, or the first frame that "
                 "shows it, over the texels both cover, fails "
                 "when the largest channel change passes 0.4 levels mean or 8 at "
                 "the 99th percentile on any frame.",
        argv=lambda ctx: [*_blender_script("finish_check.py")(ctx), "--check", "swim"],
        classes=(BUILDING,),
        unenforced_marker="NO_MOVING_FINISH",
        note="One GPU bake per part per frame, about 1.3 s each. Run it only to settle "
             "a doubt or to support an owner decision with forge review "
             "--accept-expert. Fix a failure as the finish-certified note says "
             "(technique-machine-grime.md, Moving parts). A direct read that "
             "reaches only the normal or emission is not measured. For a saved "
             "candidate run scripts/finish_check.py --source directly.",
    ),
    Gate(
        key="finish-wear",
        title="Wear hold on moving parts",
        sets=(MODEL,),
        profile=EXPERT,
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Each moving part that reads a Worn finish group, or whose "
                 "material reads the world directly, its colour "
                 "value, roughness and metal baked at rest and at every sixteenth of "
                 "the loop that shows it, fails when the change passes 1.5 levels "
                 "mean or 24 at the 99th percentile on any frame.",
        argv=lambda ctx: [*_blender_script("finish_check.py")(ctx), "--check", "wear"],
        classes=(BUILDING,),
        unenforced_marker="NO_MOVING_FINISH",
        note="Three bakes per part per frame. At two frames it took about 12 minutes on "
             "the contact chamber; at every scan frame expect about six times that "
             "(not measured). It reads roughness and metal, which finish-swim does "
             "not. Its evidence, with finish-swim's, is what forge review "
             "--accept-expert clears a finish-certified refusal on; "
             "scripts/finish_check.py --wear-picked bakes only the two frames that "
             "carry the motion furthest and cannot support an acceptance.",
    ),
    Gate(
        key="integrity",
        title="Mesh integrity, loop closure, floating probe",
        sets=(TOOLS,),
        profile=EXPERT,
        interpreter="blender",
        enforcement=ADVISORY,
        measures="Per object: zero-area faces, duplicate-vertex faces, "
                 "non-manifold edges, loose vertices; KD-tree loop closure "
                 "frame 0 vs frame N; support under each object's genuinely "
                 "lowest vertices.",
        argv=_blender_script("integrity.py"),
        note="Prints a SUMMARY line and exits 0 whatever it finds. It is the "
             "only gate that sees a generator bug, so read the numbers.",
    ),
    Gate(
        key="clean-source",
        title="Clean-source reproduction",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=BLOCKING,
        measures="Two independent fresh headless builds of the same source must "
                 "produce the same evaluated-geometry digest.",
        argv=_blender_stage("digest"),
        concurrent=True,
        classes=WITH_ITEM,
        note="BRIEF s7's acceptance gate. Catches a build that only works "
             "because of live-session state, and construction that is not "
             "deterministic. Run through run_clean_source(), not directly.",
    ),
    Gate(
        key="construction",
        title="Construction against the effective rules",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Each rendered part's construction tag against the effective rules for its "
                 "material and form: fastener kind, including a fastener through a body whose "
                 "form forbids it; fastener-group count and spacing; declared sizes; strap, "
                 "band and bolt contacts. A failed dependency or construction-topology result "
                 "blocks it whatever the overrides say.",
        argv=lambda ctx: [*_blender_script("construction_check.py")(ctx), "--check",
                          "construction"],
        concurrent=True,
        unenforced_marker="UNSUPPORTED_COVERAGE",
        note="Untagged or unruled parts print UNSUPPORTED_COVERAGE; today every approved "
             "build. override: lines name each override in force with origin and reason.",
    ),
    Gate(
        key="mounting",
        title="No bedplate under the footprint or several units",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=ADVISORY,
        measures="A low solid on the ground covering most of the footprint or more than one "
                 "tagged unit, unless the effective mounting.bedplate rule allows it; a low "
                 "solid under at most one unit prints a review: line.",
        argv=lambda ctx: [*_blender_script("construction_check.py")(ctx), "--check",
                          "mounting", "--report-mounting"],
        concurrent=True,
        classes=(BUILDING,),
        note="Advisory by the owner's decision (2026-10-17) until the six approved buildings "
             "it flags are rebuilt or declare an exception (store forge-product/9.5/). "
             "Read the fail: lines.",
    ),
    Gate(
        key="finish-roles",
        title="Every rendered part has a finish role",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Each rendered part's name against the finish-role table the scene declares, "
                 "and its recorded forge_finish against the role its name matches.",
        argv=_blender_script("finish_roles.py"),
        concurrent=True,
        unenforced_marker="FINISH_ROLES_UNDECLARED",
        note="N/A on a build that declares no table (forge.bl.materials.roles.assign); at "
             "4e00bbf no approved build declares one.",
    ),
    Gate(
        key="reserved-attributes",
        title="Mesh attributes read under Cycles standard names",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=ADVISORY,
        measures="Each shader node on a render-visible mesh that reads by name a mesh attribute "
                 "its object carries under a Cycles standard attribute name "
                 "(forge.finish.CYCLES_STANDARD_ATTRIBUTES), where Cycles renders its own "
                 "attribute in place of the mesh's.",
        argv=_blender_script("attribute_check.py"),
        concurrent=True,
        note="Advisory (2026-11-25): the accepted smelting furnace master keeps the heat its "
             "R2_TuyereClay reads, since renaming it changed 6 pixels by at most 5 levels at "
             "game size. Read the advisory: lines. forge review reports the same rows as "
             "advisories through richness.",
    ),
    Gate(
        key="doc-health",
        title="Corpus health",
        sets=(MODEL, RENDER),
        profile=MAINTAINER,
        interpreter="system",
        enforcement=BLOCKING,
        measures="Every route resolves, every section anchor names a real "
                 "heading, every cited test exists, no job core routes into the "
                 "history archive or restates a gate list, and no style number "
                 "lives outside its owner.",
        argv=lambda ctx: [system_python(), str(ROOT / "scripts" / "health.py")],
        note="Corpus-wide, so it runs the same whatever the build. It fails on "
             "ERROR only: the ~12k reference ceiling is reported as a WARNING "
             "every run, because six files exceed it and failing on that would "
             "block work Phase 7 has not finished.",
    ),
    Gate(
        key="layout",
        title="Capability layout",
        sets=(MODEL, RENDER),
        profile=MAINTAINER,
        interpreter="system",
        enforcement=BLOCKING,
        measures="Every engine file sits in a location forge/capabilities.toml owns and is "
                 "declared or imported by a capability; every register pattern matches a file "
                 "and every capability states its fields.",
        argv=lambda ctx: [system_python(), str(ROOT / "scripts" / "layout.py")],
        note="Corpus-wide, so it runs the same whatever the build. Files the register lists as "
             "pending are reported, not failed, and a pending row whose files are gone is "
             "reported for deletion. It also reports C8 builder import counts.",
    ),
    Gate(
        key="skill-discovery",
        title="Skill discovery",
        sets=(MODEL, RENDER),
        profile=MAINTAINER,
        workspace_only=True,
        interpreter="system",
        enforcement=BLOCKING,
        measures="Canonical skills and their provider discovery routes are valid.",
        argv=lambda ctx: ["pwsh", "-NoProfile", "-File",
                          str((paths.workspace_root() or ROOT) / "scripts"
                              / "sync-project-skills.ps1"),
                          "-Check"],
        note="Corpus-wide, so it runs the same whatever the build. Validate "
             "discovery with workspace scripts/sync-project-skills.ps1.",
    ),
    Gate(
        key="recipe-lint",
        title="Recipe corpus honesty",
        sets=(MODEL,),
        profile=MAINTAINER,
        interpreter="system",
        enforcement=BLOCKING,
        measures="Every construction recipe names a status, an implementation "
                 "that exists or the literal 'none', a verified date, and its "
                 "applicability both ways.",
        argv=lambda ctx: [system_python(),
                          str(ROOT / "scripts" / "recipe.py"), "check"],
        note="Corpus-wide rather than per-build, so it runs the same whatever "
             "the build. Each thing it rejects is a way a recipe would claim "
             "more than has been checked -- a cited implementation that does "
             "not exist, a deprecation with no replacement, a canonical status "
             "with nothing behind it. BRIEF s2.3: a build-local example is not "
             "automatically proof of the canonical recipe.",
    ),
    Gate(
        key="style-packet",
        title="Style packet freshness",
        sets=(MODEL, RENDER),
        interpreter="system",
        enforcement=CONDITIONAL,
        measures="The build's compiled style packet still matches its consumer "
                 "profile's version and hash and the render-contract version.",
        argv=lambda ctx: [system_python(),
                          str(ROOT / "scripts" / "style.py"), "check", ctx.build],
        unenforced_marker="NO_PACKET",
        classes=WITH_ITEM,
        note="Reports STYLE_PACKET_STALE when the profile moved underneath the "
             "packet -- a compiled packet can go stale exactly as STYLE.md did "
             "(BRIEF s4.1). A packet is conditional context, so a build with "
             "none is NOT-ENFORCED rather than a failure: a technical repair is "
             "supposed to have no packet at all.",
    ),
)

RENDER_GATES: tuple[Gate, ...] = (
    Gate(
        key="framing",
        title="Framing probe",
        sets=(TOOLS,),
        profile=EXPERT,
        interpreter="blender",
        enforcement=ADVISORY,
        measures="u/v extremes over every frame on evaluated vertices, then "
                 "solves the model_height the content needs and prints each "
                 "candidate's dead band.",
        argv=_blender_script("framing_probe.py"),
        note="A solver, not a verdict: it hands back a number to put in the "
             "spec. Never exits non-zero.",
    ),
    Gate(
        key="render-class",
        title="Render-class declaration",
        sets=(MODEL, RENDER),
        interpreter="system",
        enforcement=BLOCKING,
        measures="The build declares a render class with its builder, and "
                 "assigns nothing forge-render derives.",
        argv=lambda ctx: [system_python(),
                          str(ROOT / "scripts" / "render_class.py"),
                          "check", ctx.build],
        classes=WITH_ITEM,
        note="BRIEF s1.3: a build declares what it IS -- footprint, frames, "
             "passes, directions -- and forge-render interprets it. `scale` and "
             "`shift` are derived in closed form from a camera pinned to the "
             "tile grid, so a build that assigns one has broken every other "
             "sprite. Source scan, because a type cannot express 'you may set "
             "model_height but not scale' when both are floats on one spec.",
    ),
    Gate(
        key="icon-handoff",
        title="Icon handoff declared",
        sets=(RENDER,),
        interpreter="system",
        enforcement=BLOCKING,
        measures="The build receipt carries a fresh icon_handoff entry: the "
                 "entity_art_hash a consumer's icon-freshness audit compares "
                 "against, and which consumer icon and tech-companion paths "
                 "this build's sheets can make stale.",
        argv=lambda ctx: [system_python(),
                          str(ROOT / "scripts" / "icon_handoff.py"),
                          "check", ctx.build],
        note="Every build's packed sheets can be a consumer's item-icon or "
             "tech-icon source; a receipt with no icon_handoff entry, or one "
             "stale against the sheets on disk, blocks here instead of "
             "shipping a handoff that is silent about the icon consequence "
             "-- a real build once shipped replaced sheets with a handoff "
             "claiming its icons were unchanged.",
    ),
    Gate(
        key="tone",
        title="Tonal band",
        sets=(RENDER,),
        interpreter="system",
        enforcement=BLOCKING,
        measures="Opaque-pixel luma median/p5/p95, and over lit pixels (luma "
                 "over 12) mean saturation and the hot_saturated share, "
                 "against the consumer's band, plus the band's height row: "
                 "sprite height over footprint, or the art above the north "
                 "edge by area. hot_saturated is judged only where the band "
                 "caps it. The edge line is printed and never judged. The "
                 "median, p5, p95, saturation and height_over_footprint rows "
                 f"print labelled {ADVISORY} and never fail the gate: a miss "
                 "goes in the review package, not into retuned materials or "
                 "lighting. The overhang ceiling and a declared height "
                 "criterion still judge.",
        argv=lambda ctx: [system_python(), str(ROOT / "scripts" / "tone.py"),
                          ctx.frame or "", str(ctx.tiles or "")]
                         + _class_flag(ctx.build) + _consumer_flag(ctx.build)
                         + _height_flag(ctx.build),
        needs=("frame", "tiles"),
        note="Pass a frame PATH, never a build name -- a name resolves to the "
             "first of preview/base that exists and will measure a stale "
             "composite. tiles is the footprint IN TILES. The band comes from "
             "the build's own style packet, not from tone.py's default: a "
             "vessel measured against the building band fails for having done "
             "the right thing. An asset-specific height criterion must be "
             "declared and bound in review.json; it replaces only the height band.",
    ),
    Gate(
        key="footprint-fill",
        title="Footprint filled north and south, no view stretched",
        sets=(RENDER,),
        interpreter="system",
        enforcement=ADVISORY,
        measures="In each shipping view, the body at rest (base with any mechanism, no shadow) "
                 "on the registered grid: per pixel column across the footprint, the depth in "
                 "tiles from the north edge down to the first opaque pixel; the gap from the "
                 "lowest art to the south edge; and whether the view stretches the plan. Prints "
                 "each figure's verdict against the limits in forge.footprint_fill and the "
                 "build's declarations.",
        argv=_fill_argv,
        concurrent=True,
        classes=(BUILDING,),
        note="Advisory here by the owner's request (2026-12-19): it judges before a candidate "
             "reaches the owner, in forge review, --form and --preview, which run it on their "
             "own frames (Context.raw) and report a failing view as a finding. forge run reads "
             "the output root and only prints. The owner's acceptance is a review.json "
             "footprint_fill or footprint_south declaration with its own ceiling, or "
             "stretched_views; rolling stock with a rotated sprite, flora, robots, "
             "vessels, walls and one-tile builds print not applicable.",
    ),
    Gate(
        key="tree-shape",
        title="Tree crown depth and trunk width",
        sets=(RENDER,),
        interpreter="system",
        enforcement=ADVISORY,
        measures="In each shipping view of a flora build with a leaf layer, the north-south "
                 "spread of the ground shadow over the crown's width, and the solid wood across "
                 "the trunk, every stem added, 1.1 tiles above the foot. Prints both with "
                 "vanilla's range and each "
                 "one's verdict against the limits in forge.tree_shape.CHECKS and the build's "
                 "declaration.",
        argv=_tree_argv,
        concurrent=True,
        classes=(BUILDING,),
        note="Advisory here and judged in forge review, --form and --preview, as footprint-fill "
             "is. The owner's acceptance of a flat crown or a thin trunk is a review.json "
             "tree_shape entry for that build with its own floor; any other class, and flora "
             "without a leaf layer or a shadow, prints not applicable.",
    ),
    Gate(
        key="loop-seam",
        title="Loop seam, frame N against frame 0",
        sets=(RENDER,),
        interpreter="blender",
        enforcement=CONDITIONAL,
        measures="Every animated pass rendered at 128 samples at frame 0 and at "
                 "the frame the game draws after its last, each compared as its "
                 "layer ships, failing on more than 4 premultiplied pixels changed "
                 "by more than 12 levels.",
        argv=_blender_script("loop_seam.py"),
        classes=(BUILDING,),
        unenforced_marker="STATIC",
        note="Two GPU renders per animated pass and view. It catches finish, "
             "atlas and geometry seams. A smooth-shading mismatch alone stays "
             "under the limit, so review_chamber.shading_closure remains the "
             "diagnostic that names the part. For a saved candidate run "
             "scripts/loop_seam.py --source directly.",
    ),
    Gate(
        key="turntable",
        title="Four-direction review sheet",
        sets=(TOOLS,),
        profile=EXPERT,
        interpreter="system",
        enforcement=ADVISORY,
        measures="The rig swung 0/90/180/270 about Z into one contact sheet.",
        argv=_script("turntable.py"),
        note="The only review output that is not the one pinned camera, so the "
             "only one that catches floating geometry or an unmodelled back. "
             "Judge 90/180/270 for solidity and support only. Fails on a "
             "process error, never on what it shows.",
    ),
    Gate(
        key="occlusion",
        title="Who drew which pixel",
        sets=(TOOLS,),
        profile=EXPERT,
        interpreter="blender",
        enforcement=ADVISORY,
        measures="Casts the whole sprite and names the object behind every "
                 "pixel; share per object and per collection.",
        argv=_blender_stage("occlusion"),
        note="Diagnostic, never a pass/fail -- run.py says so in as many words.",
    ),
    Gate(
        key="flow",
        title="Belt flow direction",
        sets=(RENDER,),
        interpreter="system",
        enforcement=BLOCKING,
        measures="Masked circular cross-correlation of the moving pixels, "
                 "sign-calibrated against a synthetic self-test.",
        argv=_script("measure_flow.py"),
        classes=(BELT,),
        note="Run this BEFORE briefing anyone on a reversed-flow report. An "
             "agent briefed on an unmeasured report chased a phantom for 43 "
             "minutes.",
    ),
    Gate(
        key="belt-joins",
        title="Belt tile joins",
        sets=(RENDER,),
        interpreter="system",
        enforcement=CONDITIONAL,
        measures="The 36 run joins and the 24 start and end rows beside their run "
                 "tiles, composed from the packed sheet: fails on a patch of ground "
                 "more than an eighth of a tile across showing through a join, and on "
                 "a run join step above the build's BeltSpec.join_step_max. Tees and "
                 "the structures a belt meets are judged in game.",
        argv=_script("belt_joins.py"),
        classes=(BELT,),
        unenforced_marker="NO_JOIN_CEILING",
        concurrent=True,
        note="Ground showing through a join fails with or without a ceiling. Reads the sheet "
             "`forge render --pack` writes. It shares no code with the packer: a "
             "step behind every canal curve and a strip of ground at every "
             "north-flowing canal end each passed every other gate.",
    ),
)

ITEM_GATES: tuple[Gate, ...] = (
    Gate(
        key="source-pin",
        title="Item source and its pin",
        sets=(MODEL,),
        interpreter="blender",
        enforcement=BLOCKING,
        measures="The item's source resolves: a BlendSource's master matches its "
                 "expected_sha256, and every pose loads with its linked files and "
                 "images present.",
        argv=_blender_stage("source"),
        concurrent=True,
        classes=(ITEM,),
        note="`run.py --stage source` through the item path, as a building's source "
             "is checked by its own source stage. Promotion needs the pin too "
             "(forge promote).",
    ),
    Gate(
        key="item-strip",
        title="Item icons",
        sets=(RENDER,),
        interpreter="system",
        enforcement=BLOCKING,
        measures="Every icon and picture is one 64x64 image with no baked mipmaps and some "
                 "pixel above alpha 2 of 255, the 64x64 material mask is present, and no "
                 "subject pixel, by that alpha, touches the frame edge; the icon's subject is "
                 "the mask's alpha, which holds no contact shadow. A legacy 120x64 strip is "
                 "judged by its first 64x64.",
        argv=_script("pack_item.py", "--check", "strip"),
        classes=(ITEM,),
        note="Reads the icons and the mask on disk, not the receipt; run `forge render "
             "<build> --stage item` first. A contact shadow never reaches a frame edge, so "
             "a picture's own alpha serves the edge rule. The key keeps its strip-era name "
             "because accepted review manifests and receipts record it.",
    ),
    Gate(
        key="item-fit",
        title="Item icon fit",
        sets=(RENDER,),
        interpreter="system",
        enforcement=CONDITIONAL,
        measures="The icon's long axis on the 64x64 icon, by alpha above 2 of 255 in the "
                 "material mask, the subject without its contact shadow, is 62 px within 1.",
        argv=_script("pack_item.py", "--check", "fit"),
        classes=(ITEM,),
        unenforced_marker="SCALE_AS",
        note="An item with scale_as takes its pixels per metre from the named "
             "build and is capped at the fit, so its long axis is the family's and "
             "this gate reports NOT-ENFORCED.",
    ),
)
"""The item class's own gates (`forge.item`)."""

GATES: tuple[Gate, ...] = MODEL_GATES + RENDER_GATES + ITEM_GATES
BY_KEY = {gate.key: gate for gate in GATES}

assert len(BY_KEY) == len(GATES), "duplicate gate key"


# ------------------------------------------------------------- build classes

SPEC_CLASSES = {"EntitySpec": BUILDING, "BeltSpec": BELT, "StructureSpec": STRUCTURE,
                "RotatedSpec": ROTATED, "ItemSpec": ITEM, "ResourceSpec": RESOURCE}
"""The declaration types, by constructor name, and the render class each gives a build."""


def classes_of(build: str) -> tuple[str, ...]:
    """Which render classes a build belongs to, from its source and what it imports.

    Parsed rather than imported: a build module pulls in `forge.bl`, so system
    Python cannot import one. A build declares `SPEC = EntitySpec(...)` and may
    also declare `BELT = BeltSpec(...)` or `STRUCTURE = StructureSpec(...)`;
    a canal can be both a building and a belt, so this returns a tuple and
    not one label. A declaration counts where the build's own files call the
    constructor, or where they import a name -- directly, under an alias, or as
    a module attribute -- that the defining module binds to such a call, as
    when a build imports `BELT` from its project's `_shared` package. A
    declaration derived by `replace(...)` or read from a loaded build is not
    followed, and prose naming a constructor is not a declaration.
    """
    import ast

    shared = entities._shared_dirs()
    trees: dict[Path, ast.Module | None] = {}
    found: set[str] = set()
    for path in entities.source_files(build):
        tree = _parsed(path, trees)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _callee(node.func) in SPEC_CLASSES:
                found.add(SPEC_CLASSES[_callee(node.func)])
        found |= _imported_classes(path, tree, shared, trees)
    return tuple(c for c in ALL_CLASSES if c in found)


def _parsed(path: Path, trees: dict):
    import ast

    if path not in trees:
        try:
            trees[path] = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError):
            trees[path] = None
    return trees[path]


def _callee(func) -> str | None:
    import ast

    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _from_target(path: Path, node, shared) -> tuple[Path | None, str]:
    """The file an `ImportFrom` reads from, and its dotted module name for submodules."""
    if not node.level:
        return entities.module_file(node.module, shared), node.module
    base = path.parent
    for _ in range(node.level - 1):
        base = base.parent
    target = base.joinpath(*node.module.split(".")) if node.module else base
    for candidate in (target / "__init__.py", target.with_suffix(".py")):
        if candidate.is_file():
            return candidate, ""
    return None, ""


def _submodule(path: Path, node, alias: str, shared) -> Path | None:
    """The module file `from <node.module> import <alias>` binds, when `alias` is a module."""
    if not node.level:
        return entities.module_file(f"{node.module}.{alias}", shared)
    package, _ = _from_target(path, node, shared)
    if package is None or package.name != "__init__.py":
        return None
    stem = package.parent / alias
    for candidate in (stem / "__init__.py", stem.with_suffix(".py")):
        if candidate.is_file():
            return candidate
    return None


def _bindings(path: Path, tree, shared):
    """Top-level names bound by import in `tree`: name -> ("module", file) or ("name", file, name)."""
    import ast

    out = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    file = entities.module_file(alias.name, shared)
                    if file is not None:
                        out[alias.asname] = ("module", file)
        elif isinstance(node, ast.ImportFrom):
            source, _ = _from_target(path, node, shared)
            for alias in node.names:
                bound = alias.asname or alias.name
                sub = _submodule(path, node, alias.name, shared)
                if sub is not None:
                    out[bound] = ("module", sub)
                elif source is not None:
                    out[bound] = ("name", source, alias.name)
    return out


def _value_classes(path: Path, value, bindings, shared, trees, seen) -> set[str]:
    """The classes of an assigned value: a spec call, or a name or module attribute it reads."""
    import ast

    if isinstance(value, ast.Call):
        name = _callee(value.func)
        return {SPEC_CLASSES[name]} if name in SPEC_CLASSES else set()
    if isinstance(value, ast.Name):
        return _name_classes(path, value.id, shared, trees, seen)
    if (isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name)
            and bindings.get(value.value.id, ("",))[0] == "module"):
        return _name_classes(bindings[value.value.id][1], value.attr, shared, trees, seen)
    return set()


def _name_classes(path: Path, name: str, shared, trees, seen) -> set[str]:
    """The classes of the declaration that module `path` binds to `name`, following imports."""
    import ast

    key = (path.resolve(), name)
    if key in seen:
        return set()
    seen.add(key)
    tree = _parsed(path, trees)
    if tree is None:
        return set()
    bindings = _bindings(path, tree, shared)
    found: set[str] = set()
    for node in tree.body:
        targets = (node.targets if isinstance(node, ast.Assign)
                   else [node.target] if isinstance(node, ast.AnnAssign) and node.value else [])
        if any(isinstance(t, ast.Name) and t.id == name for t in targets):
            found |= _value_classes(path, node.value, bindings, shared, trees, seen)
    binding = bindings.get(name)
    if binding and binding[0] == "name":
        found |= _name_classes(binding[1], binding[2], shared, trees, seen)
    return found


def _imported_classes(path: Path, tree, shared, trees) -> set[str]:
    """The classes of every declaration a build file imports by name or module attribute."""
    import ast

    bindings = _bindings(path, tree, shared)
    seen: set = set()
    found: set[str] = set()
    for bound, binding in bindings.items():
        if binding[0] == "name":
            found |= _name_classes(binding[1], binding[2], shared, trees, seen)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            if isinstance(node.value, ast.Attribute):
                found |= _value_classes(path, node.value, bindings, shared, trees, seen)
    return found


def gates_for(set_name: str, build_classes: Sequence[str] | None = None) -> list[Gate]:
    """The gates in one set that apply to a build of these classes.

    Gate sets run headlessly. Legacy live inspection is an optional command,
    not an acceptance gate.
    """
    if set_name not in (MODEL, RENDER, TOOLS):
        raise ValueError(f"unknown gate set {set_name!r}; expected one of "
                         f"{MODEL}, {RENDER}, {TOOLS}")
    out = [g for g in GATES if set_name in g.sets]
    if build_classes is not None:
        out = [g for g in out if set(g.classes) & set(build_classes)]
    return out


def in_profile(gate: Gate, profile: str) -> bool:
    """Whether `profile` runs `gate`: expert runs production's gates as well as its own."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; expected one of {', '.join(PROFILES)}")
    return gate.profile in ((PRODUCTION, EXPERT) if profile == EXPERT else (profile,))


def select(profile: str, set_name: str | None = None,
           build_classes: Sequence[str] | None = None) -> list[tuple[Gate, str | None]]:
    """Every gate `profile` runs, in stage `set_name` when given, each paired with why it does
    not apply to a build of `build_classes` (`Gate.inapplicable`), or None when it does."""
    if set_name is not None and set_name not in (MODEL, RENDER, TOOLS):
        raise ValueError(f"unknown gate set {set_name!r}; expected one of "
                         f"{MODEL}, {RENDER}, {TOOLS}")
    return [(g, g.inapplicable(build_classes)) for g in GATES
            if in_profile(g, profile) and (set_name is None or set_name in g.sets)]


# ------------------------------------------------------------------- running

PASS = "PASS"
FAIL = "FAIL"
NOT_ENFORCED = "NOT-ENFORCED"
MEASURED = "MEASURED"
SKIPPED = "SKIPPED"
BROKEN = "BROKEN"
INAPPLICABLE = "N/A"
"""The gate does not apply to this build; `Result.detail` says why."""
ACCEPTED_EXPERT = "ACCEPTED-EXPERT"
"""The gate's finding is cleared by a fresh owner decision on expert evidence (BRIEF C6). It does
not block, and it is not a PASS."""


@dataclass
class Result:
    gate: Gate
    verdict: str
    returncode: int | None = None
    argv: list[str] = field(default_factory=list)
    stdout: str = ""
    detail: str = ""
    duration: float = 0.0
    log_path: str = ""
    status: str = ""

    @property
    def blocks(self) -> bool:
        """Does this result stop the work being accepted?

        A BROKEN advisory gate blocks: the measurement did not happen, which is
        not the same as it having passed.
        """
        return self.verdict in (FAIL, BROKEN)

    @property
    def needs_reading(self) -> bool:
        """It ran, it did not block, and its output is the actual verdict."""
        return self.verdict in (MEASURED, NOT_ENFORCED)


def _verdict(gate: Gate, returncode: int, output: str = "") -> str:
    if gate.enforcement == ADVISORY:
        return MEASURED if returncode == 0 else BROKEN
    if (gate.enforcement == CONDITIONAL and returncode == 0
            and gate.unenforced_marker and gate.unenforced_marker in output):
        # It ran, it enforced nothing, and saying PASS here would be a lie.
        return NOT_ENFORCED
    if returncode == 0 and gate.accepted_marker and gate.accepted_marker in output:
        return ACCEPTED_EXPERT
    return PASS if returncode == 0 else FAIL


def run_gate(gate: Gate, ctx: Context, *, capture: bool = True,
             profile: str | None = None) -> Result:
    """Run one gate. `clean-source` routes to its own two-process runner.

    A missing required input fails under the production and expert profiles, and is SKIPPED
    when the gate is run outside a profile."""
    missing = gate.missing(ctx)
    if missing:
        if profile in (PRODUCTION, EXPERT):
            return Result(gate, FAIL, detail=f"missing required input: {', '.join(missing)}"
                                             " -- see the gate's note")
        return Result(gate, SKIPPED,
                      detail=f"needs {', '.join(missing)} -- see the gate's note")
    if gate.key == "clean-source":
        return run_clean_source(gate, ctx, capture=capture)
    try:
        argv = gate.argv(ctx)
    except Inapplicable as exc:
        return Result(gate, INAPPLICABLE, detail=str(exc))
    except Unresolved as exc:
        return Result(gate, FAIL, detail=str(exc))
    result = _command(argv)
    out = Path(result.log_path).read_text(encoding="utf-8")
    if not capture:
        print(out, end="")
    verdict = (_verdict(gate, result.returncode, out)
               if result.returncode is not None else BROKEN)
    return Result(gate, verdict, result.returncode, argv, out,
                  result.status, result.duration, result.log_path, result.status)



def _digest_of(output: str) -> str | None:
    for line in output.splitlines():
        if line.startswith("[digest] DIGEST "):
            return line.split()[-1]
    return None


def run_clean_source(gate: Gate, ctx: Context, *, capture: bool = True) -> Result:
    """Build twice in two fresh processes and require the same digest.

    Two runs, not one against a stored baseline, because there is nothing
    trustworthy to store: a baseline recorded from a session that had a GUI open
    would bake in exactly the contamination this gate exists to catch. Agreement
    between two independent clean builds needs no prior state and still fails on
    both faults -- a build that cannot reproduce headlessly does not get a digest
    at all, and one that is nondeterministic gets two different ones.

    Inside a concurrent `run_profile` the two processes run at the same time. They share
    nothing but the saved source, so they stay independent. Either way the runs are judged in
    order, so the verdict and its detail are those of the sequential gate.
    """
    argv = gate.argv(ctx)
    digests: list[str] = []
    outputs: list[str] = []
    started = time.monotonic()
    launched = []
    if _slots is not None:
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = [pool.submit(_command, argv) for _ in (1, 2)]
        launched = [f.result() for f in pending]

    def result(verdict, rc, output, detail, status):
        import uuid
        log = paths.logs_dir() / ("clean-source-" + uuid.uuid4().hex + ".log")
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("\n".join(outputs), encoding="utf-8")
        if not capture:
            print(output, end="")
        return Result(gate, verdict, rc, argv, output, detail,
                      round(time.monotonic() - started, 3), str(log), status)
    for attempt in (1, 2):
        command = launched[attempt - 1] if launched else _command(argv)
        out = Path(command.log_path).read_text(encoding="utf-8")
        outputs.append(out)
        if command.returncode is None:
            return result(BROKEN, None, out, command.status, command.status)
        proc = command
        if proc.returncode != 0:
            return result(FAIL, proc.returncode, out,
                          f"run {attempt} of 2 did not build from clean source", "nonzero_exit")
        value = _digest_of(out)
        if value is None:
            return result(BROKEN, proc.returncode, out,
                          "the digest stage printed no DIGEST line", "missing_result")
        digests.append(value)
    joined = "\n".join(outputs)
    if digests[0] != digests[1]:
        return result(FAIL, 0, joined,
                      f"two clean builds disagree: {digests[0][:16]} vs "
                      f"{digests[1][:16]} -- construction is not deterministic", "mismatch")
    return result(PASS, 0, joined, f"digest {digests[0][:16]}", "success")


def run_set(set_name: str, ctx: Context, *, capture: bool = True,
            build_classes: Sequence[str] | None = None, jobs: int | None = None) -> list[Result]:
    """Run a whole gate set and return its results in registry order (`run_profile` says
    which gates overlap).

    Registry order is roughly ascending cost so a cheap failure lands first, but
    it is not a measured ordering and nothing depends on it. `forge run` (forge/pipeline.py)
    runs the profile's model set before the render and its render set after the receipt.
    """
    if build_classes is None:
        build_classes = classes_of(ctx.build)
    return _run_rows([(gate, None) for gate in gates_for(set_name, build_classes)], ctx,
                     capture=capture, profile=None, jobs=jobs)


def run_profile(profile: str, ctx: Context, *, set_name: str | None = None,
                capture: bool = True, build_classes: Sequence[str] | None = None,
                jobs: int | None = None) -> list[Result]:
    """Run every gate of `profile` (`select`) and return the results in registry order. A gate
    that does not apply is reported as N/A with its reason and not run.

    At most `jobs` gate processes run at once (`default_jobs`). `Gate.concurrent` gates run
    beside each other and beside the rest, which run one at a time in registry order. With
    `jobs` 1 every gate runs in turn. Concurrency changes when a gate runs, never what it
    measures: each gate is still its own fresh process."""
    if build_classes is None and profile != MAINTAINER:
        build_classes = classes_of(ctx.build)
    return _run_rows(select(profile, set_name, build_classes), ctx, capture=capture,
                     profile=profile, jobs=jobs)


# ---------------------------------------------------------------- scheduling

JOBS_ENV = "FORGE_GATE_JOBS"

MAX_DEFAULT_JOBS = 4
"""The default bounds memory as well as processors: on a large building a geometry gate's
process peaks at about 1.1 GB and loop-seam's at 1.8 GB, and a production run peaked at 3.9 GB."""


def default_jobs() -> int:
    """Gate processes at once: `FORGE_GATE_JOBS`, else a quarter of the logical processors,
    from 1 to `MAX_DEFAULT_JOBS`."""
    value = os.environ.get(JOBS_ENV)
    if value:
        return _checked_jobs(int(value))
    return max(1, min(MAX_DEFAULT_JOBS, (os.cpu_count() or 1) // 4))


def _checked_jobs(jobs: int) -> int:
    if jobs < 1:
        raise ValueError(f"gate jobs must be at least 1, not {jobs}")
    return jobs


_slots: threading.BoundedSemaphore | None = None
"""The process slots of the concurrent `_run_rows` in progress, or None outside one."""


def _command(argv: list[str]):
    """Run one gate process (`forge.review.run_command`), holding a slot during a concurrent
    run."""
    from forge.review import run_command

    slots = _slots
    if slots is None:
        return run_command(argv)
    with slots:
        return run_command(argv)


def _run_rows(rows, ctx: Context, *, capture: bool, profile: str | None,
              jobs: int | None) -> list[Result]:
    """Run each `(gate, inapplicable reason)` row and return the results in row order."""
    global _slots

    jobs = default_jobs() if jobs is None else _checked_jobs(jobs)
    runnable = [(i, gate) for i, (gate, reason) in enumerate(rows) if not reason]
    if jobs == 1 or not any(gate.concurrent for _, gate in runnable):
        return [Result(gate, INAPPLICABLE, detail=reason) if reason else
                run_gate(gate, ctx, capture=capture, profile=profile)
                for gate, reason in rows]
    if _slots is not None:
        raise RuntimeError("concurrent gate runs do not nest")

    def one(gate: Gate) -> Result:
        return run_gate(gate, ctx, capture=True, profile=profile)

    results = [Result(gate, INAPPLICABLE, detail=reason) if reason else None
               for gate, reason in rows]
    concurrent = sum(1 for _, gate in runnable if gate.concurrent)
    _slots = threading.BoundedSemaphore(jobs)
    try:
        with ThreadPoolExecutor(max_workers=1) as lane, \
                ThreadPoolExecutor(max_workers=concurrent) as pool:
            futures = {i: (pool if gate.concurrent else lane).submit(one, gate)
                       for i, gate in runnable}
            for i in sorted(futures):
                results[i] = futures[i].result()
                if not capture:
                    print(results[i].stdout, end="", flush=True)
    finally:
        _slots = None
    return results

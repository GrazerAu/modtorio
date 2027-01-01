"""`forge run`: one building from its declaration to sheets, Lua, a receipt and the production profile.

    python scripts/forge.py run <build> [<build> ...] [--samples N] [--directions]
        [--shadow-opacity X] [--force] [--turntable] [--full-review] [--archive]

The order, and why:

1. Plan (`forge.workflow.plan`) before Blender starts: a sheet the contract refuses, a smoke pass
   under 64 samples, a directional body without `--directions` or an animated pass whose split is
   undecided (`undecided_split`) stops here in seconds. The budget here is a forecast without
   crops or splits; the packed-budget audit judges cost.
2. The production profile's model gates (`gate.py run --profile production --set model`). They
   include the source audit and the clearance sweep, so a geometry fault stops before the render.
3. Render, pack, packed-budget audit and placement, each skipped when the plan's fingerprints show
   its outputs are current and `--force` is not given. The first run after a promotion takes the
   frames its accepted review drew (`forge.frame_reuse`) and draws only when it cannot.
4. The receipt (`forge.workflow.write_receipt`), then the profile's render gates, which read the
   receipt and the frames it lists.
5. Optional turntable, game-size context and archive.
6. Past the hard memory limit, the checklist to answer (`forge.budget.notice`), last on every run
   and on cache hits too. It blocks nothing.

Several builds run one after another, so each has its own Blender processes and logs. The first
failure stops the run. It replaced `scripts/build.ps1` and `scripts/workflow.py` (forge-product
6.2); `build.ps1 -Preview` is `forge render <build> --stage preview` and `-RepositoryChecks` is
`forge verify --profile maintainer`; `-Clearance` is gone because the model gates always sweep
clearance.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from . import worker_admission as workers
import subprocess
from typing import Callable, Sequence

from . import cameras, entities, frame_reuse, gates, paths, workflow
from .budget import notice

ROOT = Path(__file__).resolve().parents[1]
SMOKE_SAMPLES = 64
SPLIT_MIB = 1.0
"""Forecast size from which an animated build must say whether it splits."""


class PipelineError(RuntimeError):
    """A step refused or failed; the message names the step and what to do."""


@dataclass
class Options:
    samples: int = 128
    directions: bool = False
    shadow_opacity: float = 1.0
    force: bool = False
    turntable: bool = False
    full_review: bool = False
    archive: bool = False


Runner = Callable[[list[str]], int]


def _subprocess(argv: list[str]) -> int:
    return workers.run(argv, cwd=ROOT, check=False).returncode


def _say(message: str) -> None:
    print(f"[run] {message}", flush=True)


def _python(script: str, *args: str) -> list[str]:
    return [gates.system_python(), str(ROOT / "scripts" / script), *args]


def _blender_stage(build: str, stage: str, *args: str) -> list[str]:
    return [gates.blender(), "-b", "--python-exit-code", "1", "-P", str(ROOT / "run.py"), "--",
            "--build", build, "--stage", stage, *args]


def verify_inputs(build: str, spec, out: Path | None = None) -> tuple[int, str | None]:
    """The tone gate's footprint and frame for a build: its width in tiles and frame 0 of the
    first view at rest (`sheet.resting_frame`, the base with the mechanism over it when the spec
    has a mechanism pass), or None when the base frame has not been rendered."""
    from .sheet import resting_frame

    out = out or paths.out_dir()
    roots = workflow.output_names(spec.views, spec.directions) or (None,)
    first = roots[0]
    base = out / spec.id / first if first else out / spec.id
    frame = resting_frame(base, 0, "mechanism" in spec.passes)
    return int(spec.tiles[0]), (str(frame) if frame.is_file() else None)


def gate_argv(build: str, set_name: str, tiles: int | None, frame: str | None,
              profile: str = gates.PRODUCTION) -> list[str]:
    argv = _python("gate.py", "run", build, "--profile", profile, "--set", set_name, "--summary")
    if tiles is not None:
        argv += ["--tiles", str(tiles)]
    if frame is not None:
        argv += ["--frame", frame]
    return argv


def undecided_split(build: str, spec, passes: Sequence[dict]) -> list[str]:
    """The animated passes of a build that never states `split_passes`, when together they forecast
    `SPLIT_MIB` or more; empty once the build's own source names the field, `()` included. A
    warning about size alone did not stop a building shipping six times the memory it needed.
    `passes` is the plan's budget rows. A cropped overlay is left out, since its full-canvas
    forecast says nothing about its size, and so is a shadow, which `pass_frames` holds."""
    rows = [row for row in passes if row["frames"] > 1 and row["name"] != "shadow"
            and row["name"] not in spec.crop_passes]
    if spec.split_passes or sum(row["estimated_bytes"] for row in rows) < SPLIT_MIB * 2 ** 20:
        return []
    for source in entities.source_files(build):
        if any(isinstance(node, ast.keyword) and node.arg == "split_passes"
               for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))):
            return []
    return [row["name"] for row in rows]


def preflight(build: str, spec, out: Path, options: Options) -> dict:
    """The plan, or PipelineError for anything that would waste a render."""
    plan = workflow.plan(build, spec, out, options.shadow_opacity, options.samples)
    if plan["errors"]:
        raise PipelineError("plan refused: " + "; ".join(plan["errors"]))
    if "smoke" in plan["passes"] and options.samples < SMOKE_SAMPLES:
        raise PipelineError(f"smoke placement evidence needs at least {SMOKE_SAMPLES} samples; "
                            "for a low-sample look use `forge render <build> --stage preview`")
    if plan["body_mode"] == "directional" and not options.directions:
        raise PipelineError("a multi-facing body needs --directions")
    if options.force or not plan["reuse_raw"]:
        if undecided := undecided_split(build, spec, plan["budget"]["passes"]):
            raise PipelineError(
                f"animated pass(es) {', '.join(undecided)} would load every pixel on every frame. "
                f"Declare split_passes={tuple(undecided)!r} in the build to store still parts once, "
                "or split_passes=() to ship full sheets: for frames that are stages or variations "
                "and not a loop, a pass that moves almost everywhere, or shipped art keeping its "
                "layers")
    return plan


def run_build(build: str, options: Options, *, out: Path | None = None,
              runner: Runner = _subprocess) -> dict:
    """Run one building's pipeline. Returns the receipt; raises PipelineError on a failed step."""
    classes = gates.classes_of(build)
    if "building" not in classes:
        raise PipelineError(f"{build} is {'+'.join(classes) or 'unclassified'}; `forge run` "
                            "exports buildings. Render a belt, structure, rotated sprite, item or resource with "
                            "`forge render <build> --stage belt|structure|rotated|item|resource`")
    out = out or paths.out_dir()
    adapter = entities.load(build)
    spec = adapter.SPEC
    export = getattr(adapter, "STATE_EXPORT", None)
    try:
        cameras.require_renderable(spec)
    except cameras.ProfileError as error:
        raise PipelineError(str(error)) from None
    plan = preflight(build, spec, out, options)
    if options.directions and plan["body_mode"] != "directional":
        _say("--directions ignored: this is a fixed-body build")
    # The forecast ignores crops and splits, so it only informs. The packed sheets are judged last.
    _say(f"{plan['id']}: {plan['body_mode']}, {plan['budget']['renders']} images to render, "
         f"{plan['budget']['estimated_mib']:.2f} MiB before cropping and splitting")
    for warning in plan["input_warnings"]:
        _say(f"WARN {warning}")

    def step(name: str, argv: list[str]) -> None:
        _say(name)
        code = runner(argv)
        if code:
            raise PipelineError(f"{name} failed with exit code {code}")

    previous = workflow.read_receipt(spec, out)
    if export is not None:
        if previous:
            workflow.save_receipt(spec, out, dict(previous, state_export=None))
    reuse_raw = plan["reuse_raw"] and not options.force
    reuse_pack = plan["reuse_pack"] and not options.force
    reuse_placement = plan["reuse_placement"] and not options.force
    tiles, _ = verify_inputs(build, spec, out)
    step("production profile, model gates", gate_argv(build, "model", tiles, None))
    draw, frames_from = options.force, None
    if reuse_raw:
        _say("render cache hit")
        frames_from = (previous or {}).get("frames_from")
    elif not options.force:
        try:
            frames_from = frame_reuse.reviewed(build, spec, plan, out)
            _say(f"using the accepted review's frames from {frames_from['packet']}")
        except frame_reuse.NotReusable as exc:
            _say(f"drawing the frames: {exc}")
            draw = True
    if draw:
        step("render", _blender_stage(build, "render", "--samples", str(options.samples),
                                      *(["--directions"] if options.directions else [])))
    if reuse_pack:
        _say("pack cache hit")
    else:
        step("pack", _python("pack.py", build, "--shadow-opacity", str(options.shadow_opacity)))
    if plan["reuse_budget"] and reuse_pack:
        _say("budget cache hit")
    else:
        step("packed budget and alpha audit", _python("sprite_budget.py", build, "--post"))
    if reuse_placement:
        _say("placement cache hit")
    else:
        animated = any(int(frames) > 1 for frames in plan["passes"].values())
        step("placement", _python("placement.py", build, *(["--loop"] if animated else [])))
    _say("receipt")
    receipt = workflow.write_receipt(build, spec, out, options.shadow_opacity, options.samples,
                                     forced=options.force, states_pending=export is not None)
    if frames_from:
        receipt["frames_from"] = frames_from
        workflow.save_receipt(spec, out, receipt)
    if export is not None:
        from . import state_export
        try:
            prior = (previous or {}).get("state_export") if reuse_pack else None
            state = state_export.publish(build, spec, export, out / spec.id, prior, step, options.force)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise PipelineError(f"state export failed: {exc}") from exc
        receipt["state_export"] = state
        receipt["state_checks_pending"] = True
        receipt["icon_handoff"] = workflow.icon_handoff_entry(
            spec, workflow.delivery_paths(spec, out, receipt))
        workflow.save_receipt(spec, out, receipt)
        _say(f"animation states: {state['folder']}")
        for warning in state["budget"]["warnings"]:
            _say(f"WARN {warning}")
    _, frame = verify_inputs(build, spec, out)
    step("production profile, render gates", gate_argv(build, "render", tiles, frame))
    if export is not None:
        del receipt["state_checks_pending"]
        workflow.save_receipt(spec, out, receipt)
    if options.turntable or options.full_review:
        step("turntable", _python("turntable.py", build))
    if options.full_review:
        step("game-size context", _python("context.py", build))
    if options.archive:
        step("archive", _python("archive.py", build))
    _say(f"done: {plan['id']}; receipt {out / spec.id / 'build-receipt.json'}")
    if text := notice(build, receipt["budget"]["shipped"]):
        print(text, flush=True)
    return receipt


def run(builds: Sequence[str], options: Options, *, runner: Runner = _subprocess) -> int:
    for build in builds:
        try:
            run_build(build, options, runner=runner)
        except PipelineError as exc:
            print(f"[run] {build}: {exc}", flush=True)
            return 1
    return 0

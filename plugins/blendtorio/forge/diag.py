"""`forge diag <tool>`: measurement tools that cannot fail.

A diagnostic measures and reports; it is never a verdict, so no profile runs one and a finding
does not stop work. `forge verify` holds the checks that can fail. `TOOLS` below is the one table:
a later phase adds a tool by adding a row (plan 8.4 adds `swatches`).

Each row runs one of three ways:

- `gate`: a gate of the `tools` set in `forge.gates`, with the build as its context.
- `python`: a script under `scripts/` in system Python, given the arguments after the tool name.
- `blender`: a script that opens a saved source in headless Blender. The source is `--source
  <file.blend>`, else the first `BlendSource` of the build named as the first argument. Nothing
  is saved to it.

Exit codes: 0 when the tool ran, including when it reported a finding (a code in the row's
`findings`); 2 when it could not measure, such as a missing input or a crash. A measurement that
did not happen is not a clean result.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from . import worker_admission as workers
import subprocess
from typing import Callable, Sequence

from . import gates

ROOT = Path(__file__).resolve().parents[1]

GATE = "gate"
PYTHON = "python"
BLENDER = "blender"


@dataclass(frozen=True)
class Tool:
    name: str
    runs: str
    """`gate`, `python` or `blender`."""
    target: str
    """The gate key, or the script under `scripts/`."""
    usage: str
    what: str
    findings: tuple[int, ...] = ()
    """Exit codes that report a finding rather than a failure to measure."""
    build_first: bool = True
    """For `blender` tools: the first argument names the build whose master opens."""
    takes_source: bool = False
    """For `python` tools: `--source <file.blend>` passes through to the script."""


TOOLS: tuple[Tool, ...] = (
    Tool("integrity", GATE, "integrity", "<build>",
         "Mesh integrity, loop closure by nearest vertex, and the floating-part probe."),
    Tool("framing", GATE, "framing", "<build>",
         "Screen extents over the whole loop and the model_height and margins they give."),
    Tool("turntable", GATE, "turntable", "<build>",
         "One cheap frame from each of four directions, as one contact sheet."),
    Tool("occlusion", GATE, "occlusion", "<build>",
         "Which object draws each pixel of the sprite."),
    Tool("classify", PYTHON, "classify.py", '"<symptom>" [--build <build>] | list',
         "Which check tells a reported symptom apart, and what its failure would mean."),
    Tool("context", PYTHON, "context.py", "<build> [--zoom N]",
         "The rendered building beside vanilla neighbours at game size."),
    Tool("tint-options", PYTHON, "tint_options.py",
         "(--build <build> | --scale S) --cells <yaw:frame,...> --out <png> [--zoom N] "
         "[--ground r,g,b] \"<label>|<base dir>[|<mask dir>[|<tint>]]\" ...",
         "Options for a player-coloured part, one row each, at game size with the runtime tint "
         "applied."),
    Tool("vanilla-band", PYTHON, "vanilla_band.py",
         "[--class building|item|tree] [--data <Factorio data dir>]",
         "The building or item tone band, or the tree-shape limits, re-sampled from vanilla."),
    Tool("grade-compare", PYTHON, "grade_compare.py",
         "match <replay.png> <frame.png> | regions <replay-dir> <ids-dir> <name=glob> ...",
         "A grade replay against a rendered frame, or region luminance through the grade stages.",
         findings=(1,)),
    Tool("belt-layout", PYTHON, "belt_layout.py", "<build> <row> | <build> --all",
         "Shipped belt cells laid out on the tile grid as the engine draws them."),
    Tool("belt-run", PYTHON, "belt_run.py", "<build> <direction> [--tiles N]",
         "One belt row composited down a multi-tile run."),
    Tool("belt-vs-vanilla", PYTHON, "belt_vs_vanilla.py", "<build> [--out <png>]",
         "Each belt row beside the vanilla transport-belt row with the same index."),
    Tool("structure-situ", PYTHON, "structure_situ.py", "<build> --cells | --belt <belt> --facing <dir>",
         "A structure's cells side by side, and over its companion belt."),
    Tool("audit", PYTHON, "audit_build.py", "<build> | --all [--duplicate-helpers] [--json]",
         "The static source audit's findings: hand-rolled helpers, duplicates and reuse.",
         findings=(1,)),
    Tool("swatches", PYTHON, "swatches.py",
         "[<material> ...] [--out <dir>] [--samples N] | --accept <board-dir> <material> ...",
         "Every library material rendered under the standard scene as one board, judged against "
         "its accepted tone band.", findings=(1,)),
    Tool("calibrate", PYTHON, "calibrate.py", "[--out <render-root>] [--json <file>]",
         "The calibration renders' frame, density, registration, tilt and shadow against the "
         "render contract.", findings=(1,)),
    Tool("mod-load", PYTHON, "ingame/mod_load.py", "--build <build> [--frames <out-root>] [--out <dir>] [--grid]",
         "A build's packed wiring as a test mod in the running game, with its error and warning lines.",
         findings=(1,)),
    Tool("loop-shot", PYTHON, "ingame/loop_shot.py",
         "run --project <id> --entity <name> --recipe <name> ... | compose <out-dir>",
         "A day and night loop in the running game, saved as lossless WebP with GIF fallback."),
    Tool("heat-pipe-shot", PYTHON, "ingame/heat_pipe_shot.py",
         "run --project <id> --entity <name> ... | measure <out-dir>",
         "A building's heat pipes in the running game beside vanilla heat pipes."),
    Tool("connection-shot", PYTHON, "ingame/connection_shot.py",
         "run --project <id> --entity <name> [--recipe <name>] [--fuel <item>] ... | compose <out-dir> "
         "[--before <out-dir>]",
         "A building's fluid connections in the running game, each facing plain and mirrored, piped, "
         "by day and night, with each junction cut out."),
    Tool("candidate-payload", PYTHON, "ingame/candidate_payload.py",
         "<build> [--packet <dir> | --source <candidate.blend>] [--out <dir>] [--force]",
         "A review packet's candidate packed as the runtime's sheets, from its own frames or a "
         "render: a payload the in-game tools lay over their snapshot with --payload."),
    Tool("split-sheet", PYTHON, "split_sheet.py",
         "<sheet.png> ... --frame W H --frames N --scale S --speed A --shift X Y --mod <mod> "
         "--entity <id> --out <new dir> [--additive] [--draw-as <field>] [--repeat N] "
         "[--group NAME LEFT TOP RIGHT BOTTOM CYCLE ... --rest hold|cut]",
         "An animated sheet made outside Forge as one held frame, animated tiles and their Lua "
         "layers, with the sprite memory each version loads."),
    Tool("richness", PYTHON, "richness.py",
         "<build> [--source <candidate.blend>] [--frame <base.png>] [--out <file>]",
         "Model richness: unbevelled hard edges, untouched primitives, straight outline, detail "
         "inside the outline and untextured materials, beside the vanilla peers.",
         takes_source=True),
    Tool("motion", BLENDER, "motion.py", "<build> [--json <file>]",
         "What moves in a build, how soon each motion repeats and which could repeat sooner. It "
         "renders nothing."),
    Tool("grade-taps", BLENDER, "grade_taps.py",
         "<build> <out-dir> [--frame N] [--samples N] [--variant V]",
         "The base pass's grade inputs at one frame, as a multilayer EXR."),
    Tool("grade-replay", BLENDER, "grade_replay.py",
         "--source <file.blend> <passes.exr> <out-dir> [\"Input=value\" ...]",
         "The body grade replayed on grade-taps passes, every stage written.",
         build_first=False),
    Tool("object-ids", BLENDER, "object_ids.py", "<build> <out-dir> [--frame N] [--variant V]",
         "Which object each base-pass pixel shows, as an index image."),
    Tool("heat-pipe-match", BLENDER, "heat_pipe_match.py", "<build> <out-dir> [--samples N]",
         "The heat-pipe material against vanilla's heat pipe at sprite size."),
)

BY_NAME = {tool.name: tool for tool in TOOLS}


class DiagError(RuntimeError):
    """The tool cannot run as asked; the message says what is missing."""


def _master(build: str) -> Path:
    from . import entities
    from .sources import blend_sources
    spec = entities.load(build).SPEC
    sources = blend_sources(spec.source)
    if not sources:
        raise DiagError(f"{build} has no saved source; pass --source <file.blend>")
    return (entities.source_root(build) / sources[0].path).resolve()


def argv(tool: Tool, args: Sequence[str], source: str | None = None) -> list[str]:
    """The command a tool runs with these arguments."""
    args = list(args)
    if tool.runs == GATE:
        if len(args) != 1:
            raise DiagError(f"{tool.name} takes one build: forge diag {tool.name} {tool.usage}")
        return gates.BY_KEY[tool.target].argv(gates.Context(build=args[0]))
    script = str(ROOT / "scripts" / tool.target)
    if not installed(tool):
        raise DiagError(f"{tool.name} is not part of this installation (scripts/{tool.target})")
    if tool.runs == PYTHON:
        if source is not None and tool.takes_source:
            args += ["--source", source]
        return [gates.system_python(), script, *args]
    if source is None:
        if not tool.build_first or not args:
            raise DiagError(f"{tool.name} needs a source: forge diag {tool.name} {tool.usage}")
        source = str(_master(args[0]))
    if not Path(source).is_file():
        raise DiagError(f"no saved source at {source}")
    return [gates.blender(), "-b", source, "--python-exit-code", "1", "-P", script, "--", *args]


def run(name: str, args: Sequence[str], source: str | None = None, *,
        runner: Callable[[list[str]], int] | None = None) -> int:
    tool = BY_NAME.get(name)
    if tool is None:
        print(f"forge diag: no tool {name!r}; `forge diag --list` names them")
        return 2
    try:
        command = argv(tool, args, source)
    except (DiagError, LookupError) as exc:
        print(f"forge diag {name}: {exc}")
        return 2
    code = (runner or (lambda a: workers.run(a, cwd=ROOT, check=False).returncode))(command)
    if code == workers.AdmissionTimeout.exit_code:
        return code
    if code in tool.findings:
        print(f"[diag] {name} reported a finding (exit {code}); a diagnostic is not a verdict")
        return 0
    if code:
        print(f"[diag] {name} did not complete (exit {code}); nothing was measured")
        return 2
    return 0


def installed(tool: Tool) -> bool:
    """Whether this installation has the tool: a gate, or a script under `scripts/` that ships.
    The in-game tools run a workspace project's runtime and do not ship in the plugin."""
    return tool.runs == GATE or (ROOT / "scripts" / tool.target).is_file()


def listing() -> str:
    """The tools this installation can run, each with its usage."""
    tools = [tool for tool in TOOLS if installed(tool)]
    width = max(len(tool.name) for tool in tools)
    return "\n".join(f"{tool.name:<{width}}  {tool.what}\n{'':<{width}}  forge diag {tool.name} "
                     f"{tool.usage}" for tool in tools)

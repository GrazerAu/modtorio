"""Render and check a saved Forge candidate into a review packet (`forge review`).

One of the three modules `forge.review_flow` re-exports: this one prepares packets and
previews, `forge.review_critique` binds independent critiques to them, and `forge.promote`
accepts, captures the in-game preview and promotes."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
from io import BytesIO
import json
from math import acos, ceil, cos, degrees, radians, sin
import os
from pathlib import Path
import re
import shutil
from . import worker_admission as workers
import subprocess
import sys
import tempfile
import threading
import time

from PIL import Image, ImageDraw

from .bl import gpu_queue
from .composite import frame
from .contract import DIRECTION_YAW
from .lights import is_tint
from . import entities, loop_gif, paths, richness, style
from .gates import blender
from .review_gate import (ROOT, compositor_inputs, compositor_script, config_path, digest,
                          evidence_input, family_review_source, read_state, supplied_geometry,
                          target_identity, upgrade_state, vanilla_animation_input)
from .sheet import resting_frame
from .sources import master as source_master, sha256
from .views import output_names, resolve
from .construction import validate_declaration
from . import connections

BLENDER: Path | None = None
"""The Blender the review's runs launch, when set; None resolves `forge.gates.blender()` at each
launch (`_blender`), so a `--blender` flag or `FORGE_BLENDER` set after import applies."""


def _blender() -> Path:
    """The Blender executable a review run launches: `BLENDER`, else the configured one."""
    return Path(BLENDER) if BLENDER is not None else Path(blender())


def _critiques(packet: Path) -> dict:
    """`forge.review_critique.critiques`, imported at the call because that module imports this."""
    from .review_critique import critiques
    return critiques(packet)


def _config(build: str, *, form: bool = False) -> dict:
    path = config_path(build)
    data = json.loads(path.read_text(encoding="utf-8"))
    peers = data.get("vanilla_peers")
    if (not data.get("brief") or not isinstance(peers, list) or not (2 <= len(peers) <= 5)
            or not all(isinstance(row, dict) for row in peers)):
        raise ValueError("review.json needs a brief and two to five vanilla peers")
    if not _text(data.get("asset_class")):
        raise ReviewFindings([], input_failures=[
            "review.json asset_class must name the tone band this build is measured against, "
            "such as building, flora or vessel (render-contract.md, Review declaration)"])
    if "shadow_opacity" in data:
        raise ValueError("review.json shadow_opacity is retired: shadows pack opaque and the engine "
                         "sets their strength (skills/forge/references/render-compositing.md)")
    base = paths.record_base(build)
    for name in (data["brief"], *data.get("design_references", [])):
        evidence_input(base, name)
    _reviewer_selection(data)
    _blockout_collections(data)
    _reference_scales(data)
    if form:
        proof_reference = data.get("form_proof_reference")
        if not _text(proof_reference) or proof_reference not in data.get("design_references", []):
            raise ReviewFindings([], input_failures=[
                "form_proof_reference must name a design_references image for the game-size proof board"])
        region = data.get("form_proof_reference_region")
        scale = data.get("form_proof_reference_scale")
        if (not _text(data.get("form_proof_view")) or not isinstance(region, list)
                or len(region) != 4 or not all(type(value) is int for value in region)
                or not (0 <= region[0] < region[2] and 0 <= region[1] < region[3])
                or type(scale) not in (int, float) or scale <= 0):
            raise ReviewFindings([], input_failures=[
                "form proof requires a view, reference pixel region [left, top, right, bottom], "
                "and the reference's pixels per tile"])
        for key in ("form_body_parts", "form_proof_parts"):
            names = data.get(key)
            if not isinstance(names, list) or not names or not all(map(_text, names)):
                raise ReviewFindings([], input_failures=[f"{key} must list Blender object names"])
        return data
    try:
        _runtime_declaration(data, base)
        _peer_animation(data, base)
    except (ValueError, OSError) as exc:
        raise ReviewFindings([], input_failures=[str(exc)]) from exc
    validate_declaration(data.get('construction_parts'))
    evidence=data.get('construction_evidence')
    if not isinstance(evidence,list) or len(evidence)<2 or not all(isinstance(n,str) and Path(n).name==n and n.endswith('.png') for n in evidence) or not any('wireframe' in n for n in evidence):
        raise ValueError('construction_evidence needs close-up PNGs and a wireframe PNG')
    removed = data.get("removed_objects", [])
    if not isinstance(removed, list) or not all(isinstance(n, str) and n.strip() for n in removed):
        raise ValueError("removed_objects must list the object names the brief removes")
    supplied_geometry(base, data)
    for field, names in (("plain_parts", "an object name"), ("local_materials", "a material name")):
        waivers = data.get(field, {})
        if not isinstance(waivers, dict) or not all(
                isinstance(k, str) and k.strip() and isinstance(v, str) for k, v in waivers.items()):
            raise ValueError(f'{field} maps {names} or glob to "<reason> [owner YYYY-MM-DD]"')
    _part_focus(data)
    _review_variants(data)
    return data


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


BLOCKOUT_ENV = "FORGE_BLOCKOUT_COLLECTIONS"
"""The environment variable that carries `review.json` `blockout_collections` to the form render
(`forge.bl.evidence.BLOCKOUT_ENV`)."""


def _blockout_collections(data: dict) -> list[str]:
    """`review.json` `blockout_collections`: the two or three static blockout collections of one
    `.blend` that `forge review --form` draws side by side in clay before the winner is rigged.
    Without the key the form render looks for `BLOCKOUT_` collections itself."""
    names = data.get("blockout_collections")
    if names is None:
        return []
    if (not isinstance(names, list) or not 2 <= len(names) <= 3
            or not all(map(_text, names)) or len(set(names)) != len(names)):
        raise ReviewFindings([], input_failures=[
            "blockout_collections must list two or three distinct Blender collection names"])
    return list(names)


BRIEF_MAX_LINES = 150
"""A brief longer than this carries history or critique rounds that belong in `log.md` (C12)."""
_CRITIQUE_WORD = re.compile(r"\b(critique|round)s?\b", re.I)
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}")


def _brief_advisories(brief: Path) -> list[str]:
    """Advisories, never findings, for a `brief.md` grown past `BRIEF_MAX_LINES` or holding a
    critique-round ledger, a heading or a table column about critiques or rounds, which belongs in
    the bundle's `log.md` (C12)."""
    lines = brief.read_text(encoding="utf-8").splitlines()
    advisories = []
    if len(lines) > BRIEF_MAX_LINES:
        advisories.append(f"brief {brief.name} is {len(lines)} lines, over {BRIEF_MAX_LINES}: keep "
                          "current decisions in the brief and move history and critique rounds "
                          "to log.md (C12)")
    ledger = [line.lstrip("#").strip() for line in lines
              if re.match(r"#{1,6}\s", line) and _CRITIQUE_WORD.search(line)]
    ledger += [" | ".join(_cells(line)) for line, rule in zip(lines, lines[1:])
               if line.lstrip().startswith("|") and _TABLE_RULE.match(rule)
               and any(_CRITIQUE_WORD.search(cell) for cell in _cells(line))]
    if ledger:
        advisories.append(f"brief {brief.name} carries a critique-round ledger ({ledger[0]}): "
                          "critique rounds belong in log.md (C12)")
    return advisories


def _brief_length_finding(build: str, brief: Path, state: dict) -> str | None:
    """C12 blocks a build that has no accepted review yet, new or never accepted and so never
    promoted, while its brief is over `BRIEF_MAX_LINES` lines: the finding. A build with an
    accepted review, which a legacy or promoted build has, keeps the length as an advisory
    (`_brief_advisories`) so an old brief does not stop its re-review."""
    count = len(brief.read_text(encoding="utf-8").splitlines())
    if count <= BRIEF_MAX_LINES or state.get("accepted"):
        return None
    try:
        if (paths.accepted_dir(build) / "manifest.json").is_file():
            return None
    except (paths.NoBundle, entities.UnknownBuild):
        pass
    return (f"brief {brief.name} is {count} lines, over {BRIEF_MAX_LINES}, and the build has no "
            "accepted review: keep current decisions in the brief and move history and critique "
            "rounds to log.md before review (C12)")


def _sample_indices(count: int) -> list[int]:
    """The five sampled cycle frames of a `count`-frame loop: 0, a quarter, half, three quarters
    and the last (`forge.bl.evidence.motion_indices` renders the same in clay)."""
    return sorted({0, count // 4, count // 2, 3 * count // 4, count - 1})


def _runtime_declaration(config: dict, base: Path) -> dict:
    composite = config.get("runtime_composite")
    states = _shipping_states(evidence_input(base, config["brief"]))
    if composite == "none" and not states:
        return {}
    if composite == "none" and states:
        raise ValueError('runtime_composite cannot be "none" while the brief names shipping runtime layers')
    if composite is None:
        if states:
            raise ValueError("the brief names shipping runtime layers, but review.json has no "
                             "runtime_composite compositor declaration")
        raise ValueError('review.json must explicitly declare runtime_composite as "none" or '
                         "provide a compositor for external shipping layers")
    if (not isinstance(composite, dict) or set(composite) != {"script", "inputs"}
            or not _text(composite["script"]) or not isinstance(composite["inputs"], list)
            or not all(map(_text, composite["inputs"]))):
        raise ValueError('runtime_composite requires "none" or an owning bundle script and inputs')
    if not states:
        raise ValueError("the brief needs a Shipping composites table naming every shipping state")
    if "working" in states and "idle" not in states:
        raise ValueError("Shipping composites needs the idle state beside the working state")
    compositor_script(base, composite["script"])
    compositor_inputs(base, composite["inputs"])
    return {**composite, "states": states}


def _shipping_states(brief: Path) -> dict:
    """Read the brief's authoritative states. Every row is composed for every shipping view."""
    text = brief.read_text(encoding="utf-8")
    sections = re.split(r"^## ", text, flags=re.M)[1:]
    body = next((body for section in sections
                 for heading, _, body in [section.partition("\n")]
                 if heading.strip() == "Shipping composites"), None)
    if body is None:
        return {}
    rows = [_cells(line) for line in body.splitlines() if line.lstrip().startswith("|")]
    if len(rows) < 3 or [s.lower() for s in rows[0]] != ["state", "runtime layers", "motion"]:
        raise ValueError("Shipping composites needs a State, Runtime layers and Motion table")
    states = {}
    for row in rows[2:]:
        if len(row) != 3:
            raise ValueError("each Shipping composites row needs a state, layers and motion")
        name, layers, motion = row
        if (not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) or name in states
                or motion not in ("still", "loop")):
            raise ValueError(f"invalid Shipping composites row for {name!r}")
        states[name] = {"layers": [] if layers == "none" else [part.strip()
                        for part in layers.split(",")], "animated": motion == "loop"}
    if (not any(state["layers"] for state in states.values())
            or not all(_text(layer) for state in states.values() for layer in state["layers"])):
        raise ValueError("Shipping composites must name the external layers or use none per state")
    return states


def _peer_animation(config: dict, base: Path) -> list[tuple[dict, dict]]:
    rows = []
    for peer in config["vanilla_peers"]:
        if "animation" not in peer:
            continue
        animation = peer["animation"]
        if not isinstance(animation, dict) or not _text(animation.get("shows")):
            raise ValueError("vanilla peer animation must explain what the comparison shows")
        if set(animation) == {"shows", "no_equivalent"} and _text(animation["no_equivalent"]):
            rows.append((peer, animation))
            continue
        images = animation.get("images")
        if (set(animation) != {"shows", "images"} or not isinstance(images, list) or not images
                or not all(_text(name) and Path(name).suffix.lower() in (".png", ".gif", ".webp")
                           for name in images)):
            raise ValueError("vanilla peer animation needs PNG poses, a WebP or GIF loop, or a reason "
                             "the closest equivalent has no suitable animation")
        for name in images:
            vanilla_animation_input(base, name)
        rows.append((peer, animation))
    return rows


def _review_variants(data: dict) -> dict[str, dict[str, str]]:
    """`review.json` `review_variants`: per variant name, the environment under which the build
    renders that variant, for `working.png`'s game-size rows (`_render_variant`)."""
    variants = data.get("review_variants", {})
    if not (isinstance(variants, dict) and all(
            isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", name)
            and isinstance(env, dict) and env
            and all(isinstance(k, str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", k)
                    and isinstance(v, str) for k, v in env.items())
            for name, env in variants.items())):
        raise ValueError('review_variants maps a variant name to the environment its build reads, '
                         '{"NAME": "value"}')
    return variants


def _part_focus(data: dict) -> dict[str, dict]:
    """`review.json` `part_focus`: per part close-up slug, the materials whose faces fill its
    frame and the facing it is seen from (`forge.bl.evidence.part_closeups`)."""
    focus = data.get("part_focus", {})
    rule = ('part_focus maps a part close-up slug to {"materials": [names], '
            '"direction": "north|east|south|west"}, either or both')
    if not isinstance(focus, dict):
        raise ValueError(rule)
    for slug, aim in focus.items():
        materials = aim.get("materials", ["-"]) if isinstance(aim, dict) else None
        if not (isinstance(slug, str) and slug == _slug(slug) and isinstance(aim, dict) and aim
                and set(aim) <= {"materials", "direction"}
                and isinstance(materials, list) and materials
                and all(isinstance(m, str) and m.strip() for m in materials)
                and aim.get("direction", "north") in DIRECTION_YAW):
            raise ValueError(f"{rule}: {slug!r}")
    return focus


INVENTORY_SCRIPT = """
import bpy, json, sys
request = json.loads(open(sys.argv[sys.argv.index('--') + 1], encoding='utf-8').read())
rows = []
for name in request['names']:
    with bpy.data.libraries.load(name) as (found, _):
        rows.append(sorted(found.objects))
objects = None
if request['fingerprint']:
    sys.path.insert(0, request['root'])
    from forge.bl import supplied
    objects = supplied.fingerprints(request['fingerprint'])
lineage = lineage_error = None
if len(request['names']) == 2:
    try:
        sys.path.insert(0, request['root'])
        from forge.bl import supplied
        lineage = supplied.fingerprints(request['names'])
    except Exception as exc:
        lineage_error = f'{type(exc).__name__}: {exc}'
open(request['out'], 'w', encoding='utf-8').write(json.dumps(
    {'names': rows, 'objects': objects, 'lineage': lineage, 'lineage_error': lineage_error}))
"""


def _object_inventory(files: list[Path], fingerprint: tuple[Path, Path] | None = None) -> dict:
    """One Blender run. `names` lists the object names saved in each of `files`, read as library
    data without opening the file, so no scene state or script in it runs. `objects` holds, for
    each `.blend` of `fingerprint`, every object's fingerprint by name (`forge.bl.supplied`),
    read by opening it with its scripts left off; None without `fingerprint`. When `files` is a
    predecessor and a candidate, the result's `lineage` attribute holds the same fingerprints of
    both for the passive lineage report (`forge.stages.lineage`), or None with `lineage_error`
    saying why (`_Inventory`)."""
    executable = _blender()
    if not executable.is_file():
        raise RuntimeError(f"Blender not found: {executable}")
    with tempfile.TemporaryDirectory() as scratch:
        out, request = Path(scratch) / "inventory.json", Path(scratch) / "request.json"
        request.write_text(json.dumps({
            "out": str(out), "root": str(ROOT), "names": [str(f) for f in files],
            "fingerprint": [str(f) for f in fingerprint] if fingerprint else None}),
            encoding="utf-8")
        argv = [str(executable), "-b", "--factory-startup", "--python-exit-code", "1",
                "--python-expr", INVENTORY_SCRIPT, "--", str(request)]
        result = workers.run(argv, stage="inventory", capture_output=True, text=True, encoding="utf-8",
                                errors="replace", check=False)
        if result.returncode or not out.is_file():
            raise RuntimeError("object inventory failed: " + (result.stderr or result.stdout)[-1200:])
        data = json.loads(out.read_text(encoding="utf-8"))
        found = _Inventory(names=data["names"], objects=data["objects"])
        found.lineage, found.lineage_error = data.get("lineage"), data.get("lineage_error")
        return found


class _Inventory(dict):
    """An inventory run's `names` and `objects`, carrying the lineage fingerprints and any error
    as attributes (`lineage`, `lineage_error`), so the result's keys stay the two it always had."""

    lineage: list | None = None
    lineage_error: str | None = None


def _predecessor(build: str, spec, state: dict, root: Path) -> Path | None:
    """The accepted predecessor a candidate is compared with: the accepted review's source,
    else the master while it matches its pin. None before any accepted source exists."""
    if state.get("accepted") and state.get("accepted_source"):
        accepted = paths.resolve(paths.record_base(build), state["accepted_source"])
        if accepted.is_file():
            return accepted
    pinned = source_master(spec.source)
    if pinned is None:
        return None
    master = (root / pinned.path).resolve()
    if master.is_file() and sha256(master) == pinned.expected_sha256.upper():
        return master
    return None


class ReviewFindings(ValueError):
    """Every mechanical failure one review found, reported together rather than one per run.
    `advisories` are the review's advisory findings, which never stop it, `packet` is the
    folder it wrote, `timings` the seconds its stages took (`_Stages.record`) and
    `supplied_geometry` its kept, changed and replaced record (`_supplied_check`)."""

    def __init__(self, findings: list[str], advisories: list[str] = (),
                 packet: Path | None = None, timings: dict | None = None,
                 input_failures: list[str] = (), supplied_geometry: dict | None = None):
        super().__init__(f"{len(findings)} mechanical review finding(s), "
                         f"{len(input_failures)} input failure(s):\n"
                         + "\n".join(f"- {line}" for line in (*findings, *input_failures)))
        self.findings = findings
        self.advisories = list(advisories)
        self.input_failures = list(input_failures)
        self.packet = packet
        self.timings = timings
        self.supplied_geometry = supplied_geometry


def _inventory_diff(build: str, spec, state: dict, config: dict, candidate: Path,
                    root: Path, findings: list[str]) -> tuple[dict | None, dict | None]:
    """Record a finding when a candidate drops an object of its accepted predecessor that
    `review.json` `removed_objects` does not name (BRIEF C7, plan 11.2), and check the owner's
    `supplied_geometry` (`_supplied_check`), in one Blender run. Returns the inventory, None
    before any accepted source exists, and the supplied geometry record, None without the
    block."""
    predecessor = _predecessor(build, spec, state, root)
    declared = supplied_geometry(paths.record_base(build), config)
    if predecessor is None and declared is None:
        return None, None
    seen = _object_inventory([predecessor, candidate] if predecessor is not None else [],
                             (declared["file"], candidate) if declared is not None else None)
    inventory = record = None
    if predecessor is not None:
        before, after = seen["names"]
        removed = sorted(set(before) - set(after))
        unnamed = [name for name in removed if name not in config.get("removed_objects", [])]
        if unnamed:
            findings.append("candidate removes objects the brief does not name: "
                            + ", ".join(unnamed)
                            + "; restore them or list them in review.json removed_objects")
        inventory = {"predecessor_sha256": sha256(predecessor), "removed": removed,
                     "added": sorted(set(after) - set(before))}
        lineage = _lineage(seen)
        if lineage is not None:
            inventory["lineage"] = lineage
    if declared is not None:
        record = _supplied_check(declared, *seen["objects"])
        findings += record["findings"]
    return inventory, record


def _lineage(seen: dict) -> dict | None:
    """The passive lineage report of the candidate against its predecessor (`forge.stages.lineage`,
    forge-v3 SPEC 2.1) from an inventory run, for the critic to read in the manifest's
    `inventory`. It never blocks a review: a run that could not fingerprint both files reports
    why instead, and an inventory without lineage, as a stand-in returns, reports nothing."""
    fingerprints, error = getattr(seen, "lineage", None), getattr(seen, "lineage_error", None)
    if fingerprints and len(fingerprints) == 2:
        from .stages import lineage
        try:
            return lineage(*fingerprints)
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            error = f"{type(exc).__name__}: {exc}"
    return {"summary": f"lineage unavailable: {error}"} if error else None


SUPPLIED_TOLERANCE = 1e-5
"""Blender units for a location, and the unitless terms of a matrix, rotation or scale: an
object's world matrix or modifier setting that moves no more than this is float noise. It is the
clean-source digest's quantum (`forge.bl.digest.QUANTUM`), 0.0003 shipped pixels."""


def _gap(a, b) -> float:
    """The largest absolute difference between two equal-length number lists."""
    return max((abs(x - y) for x, y in zip(a, b)), default=0.0)


def _xyz(values) -> str:
    return "(" + ", ".join(f"{value:.4f}" for value in values) + ")"


def _shown(value) -> str:
    """A modifier setting for a finding: a number to six significant digits."""
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, list):
        return "(" + ", ".join(map(_shown, value)) + ")"
    return str(value)


def _same(a, b) -> bool:
    """Two modifier settings agree: numbers within `SUPPLIED_TOLERANCE`, lists item by item."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= SUPPLIED_TOLERANCE
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _object_differences(before: dict, after: dict | None) -> list[str]:
    """What differs between a supplied object's fingerprint and its same-named candidate object
    (`forge.bl.supplied.objects`), in words; empty when they agree."""
    if after is None:
        return ["missing from the candidate"]
    if before["type"] != after["type"]:
        return [f"type {before['type']} -> {after['type']}"]
    out = []
    if before["data"] != after["data"]:
        counts = [f"{key} {before[key]} -> {after.get(key)}"
                  for key in ("vertices", "faces", "splines")
                  if key in before and before[key] != after.get(key)]
        kind = "mesh" if before["type"] == "MESH" else "curve"
        out.append(f"{kind} data edited" + (f" ({', '.join(counts)})" if counts else ""))
    if _gap(before["matrix"], after["matrix"]) > SUPPLIED_TOLERANCE:
        placed = []
        if _gap(before["location"], after["location"]) > SUPPLIED_TOLERANCE:
            placed.append(f"moved from {_xyz(before['location'])} to {_xyz(after['location'])}")
        if min(_gap(before["rotation"], after["rotation"]),
               _gap(before["rotation"], [-v for v in after["rotation"]])) > SUPPLIED_TOLERANCE:
            dot = min(1.0, abs(sum(x * y for x, y in zip(before["rotation"], after["rotation"]))))
            placed.append(f"rotated by {2 * degrees(acos(dot)):.2f} degrees")
        if _gap(before["scale"], after["scale"]) > SUPPLIED_TOLERANCE:
            placed.append(f"rescaled from {_xyz(before['scale'])} to {_xyz(after['scale'])}")
        out += placed or ["world matrix differs by up to "
                          f"{_gap(before['matrix'], after['matrix']):.6f}"]

    def stack(mods):
        return [(mod["name"], mod["type"]) for mod in mods]

    if stack(before["modifiers"]) != stack(after["modifiers"]):
        def listed(mods):
            return "[" + ", ".join(f"{name} {kind}" for name, kind in stack(mods)) + "]"
        out.append(f"modifiers {listed(before['modifiers'])} -> {listed(after['modifiers'])}")
    else:
        for old, new in zip(before["modifiers"], after["modifiers"]):
            keys = sorted(set(old["settings"]) | set(new["settings"]))
            changed = [f"{key} {_shown(old['settings'].get(key))} -> "
                       f"{_shown(new['settings'].get(key))}"
                       for key in keys
                       if not _same(old["settings"].get(key), new["settings"].get(key))]
            if changed:
                out.append(f"modifier {old['name']} {', '.join(changed)}")
    return out


def _supplied_check(declared: dict, baseline: dict, candidate: dict) -> dict:
    """Judge a candidate against the owner's supplied file (`review_gate.supplied_geometry`).
    Every object the file holds is kept unless `changed` or `replaced` lists it. A kept object
    that is missing from the candidate, or whose data, world matrix or modifiers differ, is a
    finding, as is a listed name the file does not hold. A rename or a join leaves the supplied
    name missing. Returns the kept, changed and replaced rows, the same table as Markdown text,
    and the findings."""
    name = declared["name"]
    findings = [f"supplied_geometry {key} names {obj}, which {name} does not hold; "
                f"use the supplied object's name or remove the entry"
                for key in ("changed", "replaced") for obj in sorted(declared[key])
                if obj not in baseline]
    rows = []
    for obj in sorted(baseline):
        status = next((key for key in ("changed", "replaced") if obj in declared[key]), "kept")
        differences = _object_differences(baseline[obj], candidate.get(obj))
        if status == "kept" and differences:
            findings.append(f"kept object {obj} from {name}: {'; '.join(differences)}; restore "
                            f"it, or list it in review.json supplied_geometry changed or replaced "
                            f"with the reason")
        rows.append({"object": obj, "status": status,
                     "reason": declared[status][obj] if status != "kept" else "",
                     "measured": "; ".join(differences) or "unchanged"})
    return {"file": name, "sha256": sha256(declared["file"]), "objects": rows,
            "table": supplied_table(rows), "findings": findings}


def supplied_table(rows: list[dict]) -> str:
    """The kept, changed and replaced rows of `_supplied_check` as a Markdown table."""
    lines = ["| Object | Status | Reason | Measured |", "|---|---|---|---|"]
    lines += ["| " + " | ".join(str(row[key]).replace("|", "\\|")
                                for key in ("object", "status", "reason", "measured")) + " |"
              for row in rows]
    return "\n".join(lines)


def _candidate(source: Path, root: Path) -> tuple[Path, str]:
    """A candidate `.blend` inside the build's source root: its bundle, or the engine."""
    source = source.resolve()
    if not paths.within(source, root):
        raise ValueError(f"candidate must be inside the build's source root {root}")
    if source.suffix.lower() != ".blend" or not source.is_file():
        raise ValueError("candidate must be a saved .blend file in Forge")
    return source, sha256(source)


SNAPSHOT_TRIES = 3


def _hide(path: Path) -> None:
    """Set the Windows hidden attribute, so a snapshot stays out of the modeller's file dialogs.
    Elsewhere the leading dot hides it."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)


def _snapshot(candidate: Path) -> tuple[Path, str]:
    """A copy of the candidate that the review's Blender runs read, and its sha256, so the
    modeller can keep saving the candidate while it renders. The copy is a hidden sibling named
    by the hash and this process, so the candidate's relative library and texture paths still
    resolve, it stays inside the build's source root that the review render requires, and a
    preview and a review of the same bytes do not share it. A copy that differs from the bytes
    hashed just before it, because a save landed between the two, is taken again. The caller
    removes it."""
    for _ in range(SNAPSHOT_TRIES):
        source_hash = sha256(candidate)
        snapshot = candidate.with_name(
            f".{candidate.stem}.review-{source_hash[:16].lower()}-{os.getpid()}.blend")
        shutil.copyfile(candidate, snapshot)
        if sha256(snapshot) == source_hash:
            _hide(snapshot)
            return snapshot, source_hash
        snapshot.unlink(missing_ok=True)
    raise ValueError("the candidate changed while it was copied for review; save it and run again")


class _Stages:
    """Wall seconds per stage of a review or preview, and the seconds its Blender runs waited in
    the GPU queue (`forge.bl.gpu_queue`). While open it names a wait log in the environment that
    every Blender run it launches inherits."""

    def __init__(self):
        self.seconds: dict[str, float] = {}
        self.gpu_wait: dict[str, float] = {}
        self.worker_wait: dict[str, float] = {}
        self.started = time.monotonic()
        self.log: Path | None = None
        self._previous: str | None = None

    def __enter__(self) -> "_Stages":
        handle, name = tempfile.mkstemp(prefix="forge-gpu-wait-", suffix=".log")
        os.close(handle)
        self.log = Path(name)
        self._previous = os.environ.get(gpu_queue.ENV_WAIT_LOG)
        os.environ[gpu_queue.ENV_WAIT_LOG] = name
        return self

    def __exit__(self, *_) -> None:
        if self._previous is None:
            os.environ.pop(gpu_queue.ENV_WAIT_LOG, None)
        else:
            os.environ[gpu_queue.ENV_WAIT_LOG] = self._previous
        try:
            Path(str(self.log) + ".workers").unlink(missing_ok=True)
        except OSError as exc:
            print(f"[forge] worker timing cleanup failed: {exc}", file=sys.stderr)
        self.log.unlink(missing_ok=True)

    def _worker_seconds(self):
        try:
            return gpu_queue.waited(Path(str(self.log) + ".workers"))
        except (OSError, ValueError) as exc:
            print(f"[forge] worker timing unavailable: {exc}", file=sys.stderr)
            return 0.0

    def _waited(self) -> float:
        return gpu_queue.waited(self.log) if self.log is not None else 0.0

    @contextmanager
    def stage(self, name: str):
        started, waited = time.monotonic(), self._waited()
        before = self._worker_seconds()
        try:
            yield
        finally:
            self.seconds[name] = round(self.seconds.get(name, 0.0)
                                       + time.monotonic() - started, 2)
            admission = self._worker_seconds() - before
            if admission > 0:
                self.worker_wait[name] = round(self.worker_wait.get(name, 0.0) + admission, 3)
            wait = self._waited() - waited
            if wait > 0:
                self.gpu_wait[name] = round(self.gpu_wait.get(name, 0.0) + wait, 2)

    def record(self) -> dict:
        """`{"total", "stages", "gpu_wait": {"total", "stages"}}`, in seconds."""
        return {"total": round(time.monotonic() - self.started, 2), "stages": dict(self.seconds),
                "worker_wait": {"total": round(sum(self.worker_wait.values()), 3),
                                "stages": dict(self.worker_wait)},
                "gpu_wait": {"total": round(sum(self.gpu_wait.values()), 2),
                             "stages": dict(self.gpu_wait)}}


def _brief_identity(config: dict, base: Path | None = None) -> str:
    base = base or paths.REPO
    inputs = {name: digest(paths.resolve(base, name)) for name in
              (config["brief"], *config.get("design_references", []))}
    inputs["vanilla_peers"] = config["vanilla_peers"]
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


_ITEM = re.compile(r"^\s*(?:[-*]|\d+\.)\s+(.*)$")
# The source is the tag's first word, so a note after `agent proposal`, however it reads, stays
# the agent's.
_DECISION_TAG = re.compile(
    r"\[(owner \d{4}-\d{2}-\d{2}[^\]]*|project:[^\]]*|agent proposal(?:[:\s][^\]]*)?)\]\s*$")


def _brief_items(path: Path) -> list[tuple[int, str]]:
    """Each list item of the brief outside code fences, its continuation lines joined, with the
    line it starts on."""
    items: list[tuple[int, str]] = []
    fenced = continued = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced, continued = not fenced, False
            continue
        if fenced:
            continue
        item = _ITEM.match(line)
        if item:
            items.append((number, item.group(1).strip()))
            continued = True
        elif continued and line.strip() and line[:1].isspace():
            items[-1] = (items[-1][0], items[-1][1] + " " + line.strip())
        else:
            continued = False
    return items


def _brief_decisions(path: Path) -> dict[str, list[str]]:
    """Each list item of the brief under the source its tag names (`model-briefs.md`). An untagged item
    is unknown, never owner authority."""
    decisions: dict[str, list[str]] = {"owner": [], "project": [], "agent": [], "unknown": []}
    for _, item in _brief_items(path):
        tag = _DECISION_TAG.search(item)
        source = tag.group(1).split()[0].rstrip(":") if tag else "unknown"
        decisions[source].append(item)
    return decisions


OWNER_LOG = "log.md"
"""The bundle file whose `>` quote blocks hold the owner's words verbatim (`model-briefs.md`)."""
_OWNER_TAG = re.compile(r"\[owner\s+(\d{4}-\d{2}-\d{2})([^\]]*)\]")
_QUOTED = re.compile(r'"([^"]*)"|“([^”]*)”')
_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                       "–": "-", "—": "-"})
_END = " .,;:!?'\""
QUOTE_MIN_WORDS, QUOTE_MIN_CHARS = 2, 8
"""A quote, and each part of it around a `...`, holds at least this many words or characters,
unless it is the whole of one recorded block (`_quote_problem`)."""


def _words(text: str) -> str:
    """`text` for a quote match: curly quotes and dashes folded, case folded, and every run of
    whitespace, a line break included, one space."""
    return " ".join(text.translate(_FOLD).casefold().split())


def names(text: str, phrase: str) -> bool:
    """Whether `text` holds `phrase` as whole words, ignoring case, quote style, line wrapping
    and the phrase's end punctuation (`_words`). An empty phrase is named nowhere."""
    phrase = _words(phrase).strip(_END)
    return bool(phrase) and re.search(
        r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", _words(text)) is not None


_DATED_HEADING = re.compile(r"^\s{0,3}#{1,6}\s.*\b\d{4}-\d{2}-\d{2}\b")


def _quote_blocks(path: Path) -> list[tuple[str, bool]]:
    """Each `>` quote block of a Markdown file as one matchable text, its lines joined, so a quote
    wrapped across lines still matches, and whether it sits directly under a dated heading: the
    nearest line above it that is not blank is a heading holding a YYYY-MM-DD date. A missing
    file holds none."""
    if not path.is_file():
        return []
    blocks, block, previous, dated = [], [], "", False
    for line in [*path.read_text(encoding="utf-8").splitlines(), ""]:
        stripped = line.lstrip()
        if stripped.startswith(">"):
            if not block:
                dated = bool(_DATED_HEADING.match(previous))
            block.append(stripped.lstrip("> ").strip())
            previous = line
            continue
        if block:
            blocks.append((_words(" ".join(block)), dated))
            block = []
        if line.strip():
            previous = line
    return blocks


def _quote_problem(quote: str, blocks: list[tuple[str, bool]]) -> str | None:
    """Why `quote` is not in `blocks`, or None when one block holds it. An ellipsis stands for
    left-out words: each part must appear in that block, in order, as whole words. A part
    shorter than `QUOTE_MIN_WORDS` words and `QUOTE_MIN_CHARS` characters matches too easily, so
    it counts only as the whole of one block directly under a dated heading, a short reply
    recorded on its own. Case, line wrapping and end punctuation are not compared."""
    whole = _words(quote).strip(_END)
    parts = [part for part in (_words(p).strip(_END) for p in re.split(r"\.\.\.|…", quote))
             if part]
    if not parts:
        return "quotes none of the owner's words"
    if any(dated and text.strip(_END) == whole for text, dated in blocks):
        return None
    if any(len(part.split()) < QUOTE_MIN_WORDS and len(part) < QUOTE_MIN_CHARS
           for part in parts):
        return (f"is too short to match: quote at least {QUOTE_MIN_WORDS} words or "
                f"{QUOTE_MIN_CHARS} characters around each ..., or record a short reply as its "
                f"own > block directly under a dated heading")
    patterns = [re.compile(r"(?<!\w)" + re.escape(part) + r"(?!\w)") for part in parts]
    for text, _ in blocks:
        at = 0
        for pattern in patterns:
            found = pattern.search(text, at)
            if found is None:
                break
            at = found.end()
        else:
            return None
    return "is in no > quote block"


def _accepted_owner_items(build: str, brief: Path, identity: str) -> set[str] | None:
    """The owner items, as `_words`, of the brief the last accepted review saw, or None when the
    build has never been accepted or that brief cannot be recovered. An accepted manifest from
    before `brief_decisions` lists none; its brief is recovered only when `identity`, the current
    brief identity (`_brief_identity`), still equals its `brief_sha256`, so the current owner
    items are the accepted ones."""
    try:
        manifest = paths.accepted_dir(build) / "manifest.json"
        if not manifest.is_file():
            return None
        accepted = json.loads(manifest.read_text(encoding="utf-8"))
    except (LookupError, OSError, ValueError):  # no bundle slot, or an unreadable manifest
        return None
    decisions = accepted.get("brief_decisions")
    if not isinstance(decisions, dict):
        if accepted.get("brief_sha256") != identity:
            return None
        decisions = _brief_decisions(brief)
    return {_words(item) for item in decisions.get("owner", []) if isinstance(item, str)}


def _owner_quote_check(brief: Path, log: Path, accepted: set[str] | None
                       ) -> tuple[list[str], list[str]]:
    """The findings and advisories for the brief's owner items (`_brief_decisions`) whose tag
    carries no quote, or whose first quote no `>` quote block of the bundle's `log.md` holds
    (`_quote_problem`). An item unchanged since the last accepted review (`accepted`, from
    `_accepted_owner_items`) is legacy: its failures make one advisory, not findings. The check
    shows a tag agrees with the log, not that the owner said it (`model-briefs.md` § Current
    state and acceptance). `forge run` never reads this; review, form review and item review
    do."""
    blocks = _quote_blocks(log)
    findings, legacy = [], []
    for line, item in _brief_items(brief):
        tag = _DECISION_TAG.search(item)
        owner = _OWNER_TAG.search(tag.group(0)) if tag else None
        if owner is None:
            continue
        quotes = [a or b for a, b in _QUOTED.findall(owner.group(2))]
        problem = (_quote_problem(quotes[0], blocks) if quotes
                   else "quotes none of the owner's words")
        if problem is None:
            continue
        if accepted is not None and _words(item) in accepted:
            legacy.append(str(line))
            continue
        shown = " ".join(owner.group(0).split())
        findings.append(
            f"owner tag {brief.name}:{line} {shown} {problem}: record the owner's words "
            f'verbatim as a > block in {log.name} and tag [owner YYYY-MM-DD: "<their words>"], '
            f"or retag the item [agent proposal] (model-briefs.md)")
    advisories = [f"{len(legacy)} owner item(s) unchanged since the last accepted review quote no "
                  f"> block of {log.name}, at {brief.name} lines {', '.join(legacy)}; they are "
                  f"not checked until changed (model-briefs.md)"] if legacy else []
    return findings, advisories


# A bundle may number its brief's sections: `## 12. Technique plan`.
_TECHNIQUE_PLAN = re.compile(r"^##\s+(?:\d+[.)]\s+)?technique plan\b", re.IGNORECASE)
_HEADING = re.compile(r"^#{1,2}\s")


def _cells(line: str) -> list[str]:
    """A Markdown table row's cells, without the emphasis and code marks around their text."""
    return [cell.strip().strip("*`_ ").strip() for cell in line.strip().strip("|").split("|")]


def _technique_plan(config: dict, base: Path) -> tuple[list[str] | None, list[str]]:
    """The Element names of the brief's `## Technique plan` table, and the blocking findings:
    no such heading outside a fence, or no table under it with a `Finish` column. The elements
    are None when there is no plan table to name parts. A brief that cannot be read is reported
    by the checks that need it, not here."""
    try:
        text = paths.resolve(base, config["brief"]).read_text(encoding="utf-8")
    except (OSError, KeyError, paths.ContentRootError):
        return None, []
    fenced = inside = found = False
    table: list[list[str]] = []
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if fenced:
            continue
        stripped = line.strip()
        if _TECHNIQUE_PLAN.match(stripped):
            inside = found = True
            continue
        if inside and _HEADING.match(stripped):
            break
        if inside and stripped.startswith("|"):
            table.append(_cells(stripped))
        elif inside and table:
            break
    brief = config["brief"]
    if not found:
        return None, [f"{brief} has no '## Technique plan' heading, so the brief does not say how "
                      "each element will be built (skills/forge/references/model-briefs.md)"]
    header = [cell.casefold() for cell in table[0]] if table else []
    if "finish" not in header:
        return None, [f"{brief} technique plan has no table with a Finish column, so no part "
                      "states the profile, material, wear and detail it carries from its first "
                      "build (skills/forge/references/model-briefs.md)"]
    column = header.index("element") if "element" in header else 0
    rows = [row for row in table[1:] if not all(set(cell) <= set("-: ") for cell in row)]
    return [row[column] for row in rows if len(row) > column and row[column]], []


def _named(name: str, elements: list[str]) -> bool:
    """Whether a plan row names the object: its Element is a case-insensitive prefix of it."""
    return any(name.casefold().startswith(e.casefold()) for e in elements)


def _unnamed_parts(elements: list[str] | None, record: dict) -> list[str]:
    """An advisory naming the parts large enough to judge at game size that no technique plan
    row names, grouped by name without trailing numbers."""
    if elements is None:
        return []
    groups: dict[str, int] = {}
    for row in record["plain_parts"]["objects"]:
        if row["judged"] and not _named(row["object"], elements):
            key = richness.stem(row["object"])
            groups[key] = groups.get(key, 0) + 1
    if not groups:
        return []
    names = ", ".join(f"{k} ({n} objects)" if n > 1 else k for k, n in sorted(groups.items()))
    return [f"visible parts that no technique plan row names: {names}"]


def _slug(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", label.casefold()).strip("-") or "part"


def _part_groups(record: dict, elements: list[str] | None) -> dict[str, dict]:
    """The packet's part close-ups, `{slug: {"label", "objects", "why"}}`: one per technique plan
    row naming a part large enough to judge, and one per plain part, grouped by name without
    trailing numbers. Groups whose labels slug alike merge."""
    rows = [r for r in record["plain_parts"]["objects"] if r["judged"]]
    wanted: list[tuple[str, list[str], str]] = []
    for element in elements or []:
        objects = [r["object"] for r in rows if _named(r["object"], [element])]
        if objects:
            wanted.append((element, objects, "technique plan"))
    plain: dict[str, list[str]] = {}
    for row in rows:
        if row["reasons"]:
            plain.setdefault(richness.stem(row["object"]), []).append(row["object"])
    wanted += [(label, objects, "plain part") for label, objects in plain.items()]
    groups: dict[str, dict] = {}
    for label, objects, why in wanted:
        group = groups.setdefault(_slug(label), {"label": label, "objects": [], "why": []})
        group["objects"] += [o for o in objects if o not in group["objects"]]
        if why not in group["why"]:
            group["why"].append(why)
    return groups


PART_MIN_PX = 384
"""The smallest side a part close-up may have and still show a bevel or a seam to a critic."""


def _part_closeups(build: str, candidate: Path, packet: Path, groups: dict[str, dict],
                   findings: list[str], errors: dict[str, str],
                   focus: dict[str, dict] | None = None) -> dict[str, dict]:
    """Render `parts/<slug>.png` for each part group, narrowed by its `focus` row
    (`review.json` `part_focus`), and return the manifest's `parts` rows. A close-up that is not
    written, or is under `PART_MIN_PX`, is a finding naming it."""
    if not groups:
        return {}
    focus = {slug: aim for slug, aim in (focus or {}).items() if slug in groups}
    failure = None
    try:
        receipt = richness.render_parts(build, candidate,
                                        {slug: g["objects"] for slug, g in groups.items()},
                                        packet / "parts", focus=focus or None)
    except workers.AdmissionTimeout:
        raise
    except Exception as exc:  # every close-up of the pass is then missing: one finding names all
        receipt, failure = {}, f"{type(exc).__name__}: {exc}"
        findings.append("review image not written: "
                        + ", ".join(f"parts/{slug}.png" for slug in groups) + f": {failure}")
    rows = {}
    for slug, group in groups.items():
        name = f"parts/{slug}.png"
        done = receipt.get(slug, {})
        row = {"label": group["label"], "why": group["why"],
               "objects": done.get("objects", group["objects"]),
               **({"focus": focus[slug]} if slug in focus else {})}
        reason = done.get("error") or failure
        if reason is None and not (packet / name).is_file():
            reason = "not written"
        if reason is None:
            with Image.open(packet / name) as image:
                size = image.size
            if min(size) < PART_MIN_PX:
                # Too small to read a bevel: it is not evidence, so it leaves the packet.
                (packet / name).unlink()
                reason = f"{size[0]}x{size[1]} px is under {PART_MIN_PX} px"
        if reason is None:
            rows[slug] = {**row, "image": name, "frame_tiles": done.get("frame_tiles")}
            continue
        errors[name] = reason
        if failure is None:
            findings.append(f"review image not written: {name}: {reason}")
        rows[slug] = {**row, "missing": reason}
    return rows


def _exemplars(build: str) -> tuple[list[dict], list[str]]:
    """The project's exemplar images, `exemplars` in `<content>/<project>/style.json`, each
    `{"image", "shows", "path"}` with `image` relative to the folder holding the project, and the
    advisory findings for any it lists that cannot be used. No style file, or no `exemplars` in
    it, is normal and yields nothing."""
    try:
        bundle = paths.bundle_dir(build)
    except (LookupError, ValueError):
        return [], []
    if bundle is None:
        return [], []
    profile = bundle.parent / "style.json"
    if not profile.is_file():
        return [], []
    try:
        listed = json.loads(profile.read_text(encoding="utf-8")).get("exemplars")
    except (OSError, ValueError, AttributeError) as exc:
        return [], [f"exemplars not read from {paths.display(profile)}: {exc}"]
    if listed is None:
        return [], []
    if not isinstance(listed, list):
        return [], [f"{paths.display(profile)} exemplars must be a list of {{image, shows}}"]
    root = bundle.parent.parent.resolve()
    rows, advisories = [], []
    for row in listed:
        image = row.get("image") if isinstance(row, dict) else None
        shows = row.get("shows") if isinstance(row, dict) else None
        if not isinstance(image, str) or not image.strip() or not isinstance(shows, str):
            advisories.append(f"{paths.display(profile)} exemplar {row!r} needs an image path "
                              "and a shows text")
            continue
        path = (root / image).resolve()
        if Path(image).is_absolute() or not paths.within(path, root):
            advisories.append(f"exemplar {image} is outside the content root")
        elif not path.is_file():
            advisories.append(f"exemplar {image} listed in {paths.display(profile)} does not exist")
        else:
            rows.append({"image": image, "shows": shows, "path": path})
    return rows, advisories


def _copy_exemplars(rows: list[dict], packet: Path) -> list[dict]:
    """Copy each exemplar into the packet's `exemplars/`, returning the manifest rows."""
    out = []
    for index, row in enumerate(rows):
        copy = Path("exemplars") / f"{index:02d}-{row['path'].name}"
        (packet / copy).parent.mkdir(exist_ok=True)
        shutil.copyfile(row["path"], packet / copy)
        out.append({"image": row["image"], "shows": row["shows"], "copy": copy.as_posix(),
                    "sha256": digest(packet / copy)})
    return out


def _richness(build: str, spec, config: dict, candidate: Path, packet: Path, index: int,
              findings: list[str], advisories: list[str], recorded: Path | None = None
              ) -> tuple[dict | None, dict | None]:
    """Write the packet's `richness.json` (`forge.richness`) and return its manifest entry and
    the record. Its image rows read the first view's resting frame (`sheet.resting_frame`): the
    base with the mechanism over it when the spec has a mechanism pass. Its rows advise; each
    plain part that `review.json` `plain_parts` does not waive is a finding, and so is a
    measurement that fails, since the plain parts went unmeasured. Each
    material without a library look that `review.json` `local_materials` does not waive is a
    finding when the build's style requires its material library and an advisory otherwise
    (`richness.library_findings`). `recorded` is the source the record names when `candidate`
    is a review snapshot of it."""
    directions = output_names(spec.views, spec.directions)
    raw = packet / "raw" / spec.id
    try:
        frame = resting_frame(raw / directions[0] if directions else raw, index,
                              "mechanism" in spec.passes)
        record = richness.measure(build, candidate, frame, spec.projection.ppt,
                                  config.get("vanilla_peers", []))
        record["frame"] = frame.relative_to(packet).as_posix() if record["frame"] else None
        record["source"] = paths.record(paths.record_base(build), recorded or candidate)
        blocking, notes, _ = richness.apply_waivers(record["plain_parts"]["objects"],
                                                    config.get("plain_parts", {}))
        failed, untagged = richness.library_findings(record, *style.library_requirement(build),
                                                     config.get("local_materials", {}))
        blocking, notes = blocking + failed, notes + untagged
        notes += richness.reserved_attribute_notes(record)
        richness.write(record, packet / richness.NAME)
    except workers.AdmissionTimeout:
        raise
    except Exception as exc:  # the plain-part check did not run, so it cannot pass
        findings.append(f"richness and plain parts not measured: {type(exc).__name__}: {exc}")
        return None, None
    findings += blocking
    advisories += notes
    return ({"file": richness.NAME, "sha256": digest(packet / richness.NAME),
             "rows": richness.manifest_entry(record)}, record)


def _attempt(base: Path, *, reuse=True) -> Path:
    """Leave every prior attempt where it is. Only a manifest enters cached validation."""
    folder = base
    number = 1
    latest = None
    while folder.exists():
        if reuse and ((folder / "manifest.json").exists() or
                      (folder / "native-review-request.json").exists()):
            latest = folder
        number += 1
        folder = base.with_name(f"{base.name}-attempt-{number}")
    return latest or folder


def _verify_layers(spec, raw, frames, scope=None):
    """Require decodable images for each actual layer, folding static passes as the renderer does."""
    setup = json.loads((raw / "render-setup.json").read_text(encoding="utf-8"))["views"]
    verified = {}
    directions = output_names(spec.views, spec.directions) or (None,)
    for view, direction in zip(resolve(spec.views, spec.directions), directions, strict=True):
        name = view.factorio_key or view.name
        if scope and name not in scope["facings"]:
            continue
        for layer in spec.passes:
            if scope and layer not in scope["passes"]:
                continue
            folder = raw / (direction or "") / layer
            optional = (layer in view.absent_passes or layer in ("glow", "smoke", "mechanism")
                        or is_tint(layer))
            if (folder / ".absent").exists():
                if optional and layer not in setup[name] and not any(folder.glob("*.png")):
                    continue
                raise ValueError(f"unexpected absent layer {folder}")
            size = tuple(setup[name][layer]["resolution"])
            indices = sorted({i % spec.frames_for(layer) for i in frames})
            for i in indices:
                path = folder / f"{i:04d}.png"
                with Image.open(path) as image:
                    if image.format != "PNG" or image.size != size:
                        raise ValueError(f"wrong render format or dimensions: {path}")
                    image.verify()
                with Image.open(path) as image:
                    image.load()
            verified[f"{name}/{layer}"] = len(indices)
    if not verified:
        raise ValueError("no rendered layers")
    return verified


def _render_log(folder, result, source_hash):
    streams = getattr(result, "raw_streams", None)
    payload = b"".join(streams) if streams else (result.stdout + result.stderr).encode("utf-8")
    (folder / "blender.log").write_bytes(payload)
    evidence = dict(source_sha256=source_hash, returncode=result.returncode,
                    worker=getattr(result, "worker", {}), findings=getattr(result, "device_findings", []),
                    stdout_bytes=len(streams[0]) if streams else None)
    log = folder / "render-attempt.json"
    log.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    if evidence["findings"]:
        state = "failed" if result.returncode else "unconfirmed device fault despite exit 0"
        raise RuntimeError(f"review render {state}: {evidence['findings'][0]['message']} (see {log})")
    return evidence


def _complete(raw, spec, frames, evidence, scope=None):
    try:
        evidence["decoded_layers"] = _verify_layers(spec, raw / spec.id, frames, scope)
    except (OSError, ValueError, KeyError, SyntaxError, TypeError) as exc:
        raise RuntimeError(f"incomplete review render in {raw}: {exc}") from exc
    (raw.parent / "render-attempt.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")


def _render(build: str, spec, source: Path, source_hash: str, packet: Path, indices: list[int],
            loop: list[int] = (), *, reuse=None) -> bool:
    """Run the review render: the review frames and the `loop` frames the animation plays. False
    when a measured check failed, so Blender wrote its results and skipped evidence capture
    and rendering."""
    executable = _blender()
    if not executable.is_file():
        raise RuntimeError(f"Blender not found: {executable}")
    raw = packet / "raw"
    argv = [str(executable), "-b", "--python-exit-code", "1", "-P", str(ROOT / "run.py"),
            "--", "--build", build, "--stage", "review-render", "--samples", "128",
            "--out", str(raw), "--review-source", str(source),
            "--review-sha256", source_hash, "--review-frames", ",".join(map(str, indices)),
            "--loop-frames", ",".join(map(str, loop))]
    if output_names(spec.views, spec.directions):
        argv.append("--directions")
    if reuse:
        argv.extend(["--review-layers-from", str(reuse)])
    (packet / "render-attempt.json").write_text(
        json.dumps(dict(source_sha256=source_hash, returncode=None)), encoding="utf-8")
    from . import review_layers
    key = None
    if not reuse and os.name == "nt":
        try:
            key = review_layers.identity(build, spec, source_hash, sorted(set(indices).union(loop)),
                                         executable)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
            print(f"[forge] no reusable layer identity: {exc}")
    result = workers.run(argv, stage="review-render", cwd=ROOT, capture_output=True,
                         text=True, errors="replace", check=False)
    evidence = _render_log(packet, result, source_hash)
    if result.returncode:
        checks = raw / spec.id / "review-checks.json"
        if checks.is_file() and json.loads(checks.read_text(encoding="utf-8")).get("render_skipped"):
            return False
        raise RuntimeError("review render failed: " + (result.stderr or result.stdout)[-1200:])
    if key:
        evidence["inputs"] = key
    _complete(raw, spec, [*indices, *loop], evidence)
    return True


def _render_variant(build: str, spec, source: Path, source_hash: str, packet: Path,
                    indices: list[int], name: str, env: dict[str, str]) -> Path:
    """Render the review frames of the build's variant `name`, the build loaded under `env`
    (`review.json` `review_variants`), into `variants/<name>/raw`, and return that folder. The
    candidate's checks and evidence ran in the main review render, so this one renders only."""
    return _render_frames(build, spec, source, source_hash, packet / "variants" / name / "raw",
                          indices, env, "review variant render")


def _render_frames(build: str, spec, source: Path, source_hash: str, raw: Path,
                   indices: list[int], env: dict[str, str] | None = None,
                   what: str = "review render", *, form: bool = False, scope=None) -> Path:
    """Render frames `indices` of every shipping view and direction of `source` into `raw`, with
    no checks, evidence or loop frames (`run.py --review-render-only`), the build loaded under
    `env`, and log Blender's output beside `raw`."""
    executable = _blender()
    if not executable.is_file():
        raise RuntimeError(f"Blender not found: {executable}")
    argv = [str(executable), "-b", "--python-exit-code", "1", "-P", str(ROOT / "run.py"),
            "--", "--build", build, "--stage", "review-render", "--samples", "128",
            "--out", str(raw), "--review-source", str(source),
            "--review-sha256", source_hash, "--review-frames", ",".join(map(str, indices)),
            "--review-render-only"]
    if output_names(spec.views, spec.directions):
        argv.append("--directions")
    if scope:
        argv.extend(["--preview-facings", ",".join(scope["facings"]),
                     "--preview-passes", ",".join(scope["passes"])])
    if form:
        argv.append("--review-form")
    raw.parent.mkdir(parents=True, exist_ok=True)
    (raw.parent / "render-attempt.json").write_text(
        json.dumps(dict(source_sha256=source_hash, returncode=None)), encoding="utf-8")
    result = workers.run(argv, stage="review-frames", cwd=ROOT, capture_output=True,
                            text=True, errors="replace", check=False,
                            env={**os.environ, **(env or {})})
    evidence = _render_log(raw.parent, result, source_hash)
    if result.returncode:
        raise RuntimeError(f"{what} failed: " + (result.stderr or result.stdout)[-1200:])
    _complete(raw, spec, indices, evidence, scope)
    return raw


def _render_variants(build: str, spec, config: dict, source: Path, source_hash: str,
                     packet: Path, indices: list[int], findings: list[str]) -> list[str]:
    """Render each `review.json` `review_variants` row and return the names rendered. One that
    fails is a finding naming it."""
    done = []
    for name, env in _review_variants(config).items():
        try:
            _render_variant(build, spec, source, source_hash, packet, indices, name, env)
        except workers.AdmissionTimeout:
            raise
        except Exception as exc:  # the other variants and the packet images still go ahead
            findings.append(f"review variant not rendered: {name}: {type(exc).__name__}: {exc}")
            continue
        done.append(name)
    return done


def _runtime_render_setup(spec, packet: Path, source_hash: str) -> dict:
    """Read the receipt emitted inside Blender after its successful renders."""
    path = packet / "raw" / spec.id / "render-setup.json"
    if not path.is_file():
        raise ValueError("review render is missing its observed Blender setup receipt")
    setup = json.loads(path.read_text(encoding="utf-8"))
    if setup.get("schema") != 1 or setup.get("source_sha256") != source_hash or not setup.get("views"):
        raise ValueError("review render setup receipt does not match the candidate source")
    return setup


def _images(spec, packet: Path, indices: list[int], shadow_opacity: float = 1.0) -> dict:
    raw = packet / "raw"
    scale = 32 / spec.projection.ppt
    directions = output_names(spec.views, spec.directions) or (None,)
    samples = {}
    sample_dir = packet / "samples"
    sample_dir.mkdir()
    for direction in directions:
        for index in indices:
            image = frame(spec, raw, index, direction, shadow_opacity=shadow_opacity)
            image = image.resize((max(1, round(image.width * scale)),
                                  max(1, round(image.height * scale))),
                                 Image.Resampling.LANCZOS)
            key = f"{direction or 'fixed'}-{index:04d}"
            image.save(sample_dir / f"{key}.png")
            samples[key] = f"samples/{key}.png"
    first = next(iter(samples.values()))
    game = Image.open(packet / first).convert("RGBA")
    game.save(packet / "game.png")
    frame(spec, raw, indices[0], directions[0], shadow_opacity=shadow_opacity).save(packet / "detail.png")
    if len(samples) > 1:
        choices = list(samples.items())
        width = max(Image.open(packet / path).width for _, path in choices)
        height = max(Image.open(packet / path).height for _, path in choices)
        board = Image.new("RGB", (width * len(choices), height + 26), (86, 92, 74))
        draw = ImageDraw.Draw(board)
        for i, (label, path) in enumerate(choices):
            image = Image.open(packet / path).convert("RGBA")
            board.paste(image, (i * width, 26), image)
            draw.text((i * width + 4, 5), label, fill="white")
        board.save(packet / "states.png")
    return samples


def _context(spec, config: dict, packet: Path) -> list[dict]:
    """`context.png`: the packet's fresh frame 0 beside the bundle's vanilla peers at true game
    size, each at its entity position on one square tile grid with its footprint outlined, the
    board `scripts/context.py` draws from a packed sheet.

    Each peer is the whole entity the game draws, captured once per game version
    (`forge.vanilla_peers`); a row no entity can be found for draws its single sprite, labelled
    a partial sprite on the board and `partial` in the returned records."""
    from .composite import _frame_with_origin, board, content_crop, to_screen_at
    from .vanilla_peers import peers as vanilla
    from .views import effective_footprint
    from .contract import TILE_PX, yaw_for

    scale = TILE_PX / spec.projection.ppt
    directions = output_names(spec.views, spec.directions)
    direction = directions[0] if directions else None
    candidate, origin = content_crop(*_frame_with_origin(spec, packet / "raw", 0, direction))
    footprint = effective_footprint(spec.tiles, yaw_for(direction)) if direction else spec.tiles
    image, at = to_screen_at(candidate, origin, scale)
    panels = [(spec.id, image, footprint, at)]
    found = vanilla(config["vanilla_peers"], paths.factorio_data())
    panels += [(peer.board_label, peer.image, peer.footprint, peer.origin) for peer in found]
    board(panels).convert("RGB").save(packet / "context.png")
    return [{**peer.record, **({"role": row["role"]} if _text(row.get("role")) else {})}
            for row, peer in zip(config["vanilla_peers"], found)]


def _peers_board(spec, config: dict, packet: Path) -> None:
    """`peers.png`: the packet's fresh frame 0 beside each vanilla peer at 64 px a tile
    (`vanilla_peers.DENSE_PX`), the density the game draws its high-resolution sprites at one
    to one, on one square tile grid with each footprint outlined. `context.png` shows the peers
    only at game size and no close-up has a vanilla counterpart; here a critic compares surface,
    seams, joints and part gaps at the density they are drawn at (review-gate.md § Review
    rubric, G9).

    It reads the peers `_context` resolved and cached; a peer not cached is drawn from its row's
    sprite as a partial sprite, without starting the game a second time."""
    from .composite import _frame_with_origin, board, content_crop, to_screen_at
    from .vanilla_peers import DENSE_PX, peers as vanilla
    from .views import effective_footprint
    from .contract import yaw_for

    directions = output_names(spec.views, spec.directions)
    direction = directions[0] if directions else None
    candidate, origin = content_crop(*_frame_with_origin(spec, packet / "raw", 0, direction))
    footprint = effective_footprint(spec.tiles, yaw_for(direction)) if direction else spec.tiles
    image, at = to_screen_at(candidate, origin, DENSE_PX / spec.projection.ppt)
    panels = [(spec.id, image, footprint, at)]
    found = vanilla(config["vanilla_peers"], paths.factorio_data(), allow_capture=False)
    panels += [(peer.board_label, peer.dense, peer.footprint, peer.dense_origin) for peer in found]
    board(panels, tile=DENSE_PX).convert("RGB").save(packet / "peers.png")


def _family_sources(config: dict) -> list[dict]:
    """The accepted packet of each `review.json` `family` build, whose renders a critic checks
    the candidate's shared parts and materials against (review-gate.md § Critique loop).
    A build without an intact accepted review, its manifest and the images it records unchanged,
    has no approved render, so it stops the review before the render."""
    family = config.get("family", [])
    if not isinstance(family, list):
        raise ValueError("review.json family must be a list of build ids")
    try:
        return [family_review_source(build) for build in family]
    except (LookupError, paths.NoBundle) as exc:
        raise ValueError(f"review.json family names a build without an accepted review: {exc}") from exc


def _family_fingerprint(sources: list[dict]) -> list[tuple]:
    return [(row["build"], row["review_key"], row["manifest_sha256"],
             tuple(sorted(row["image_sha256"].items()))) for row in sources]


def _slot_widths(labels: list[str], widths: list[int]) -> list[int]:
    """Each board panel's slot width: its image's width, or its label's drawn at 3 px in with
    3 px clear after, whichever is wider, so a label never runs into the next panel."""
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    return [max(width, ceil(draw.textlength(label)) + 6) for label, width in zip(labels, widths)]


def _family(spec, packet: Path, sources: list[dict]) -> list[dict]:
    """`family.png`: the candidate's first review frame beside each family build's accepted
    frame, at game size in the top row and render size in the bottom row. Returns the
    manifest's `family` rows: each build, its accepted review key and the hashes of the images
    drawn."""
    def opaque(data: bytes) -> Image.Image:
        with Image.open(BytesIO(data)) as image:
            image = image.convert("RGBA")
        return image.crop(image.getchannel("A").getbbox() or (0, 0, *image.size))

    columns = [(f"{spec.id} candidate", (packet / "game.png").read_bytes(),
                (packet / "detail.png").read_bytes())]
    columns += [(f"{row['build']} accepted", row["image_bytes"]["game"],
                 row["image_bytes"]["detail"]) for row in sources]
    _two_row_board([(name, [opaque(game), opaque(detail)]) for name, game, detail in columns],
                   packet / "family.png")
    return [{"build": row["build"], "review_key": row["review_key"],
             "game_sha256": row["image_sha256"]["game"],
             "detail_sha256": row["image_sha256"]["detail"]}
            for row in sources]


def _two_row_board(columns: list[tuple[str, list[Image.Image]]], target: Path) -> None:
    """A labelled board of columns, each a game-size image over a render-size one, bottom-aligned
    in each row on the ground colour (`family.png`, `references.png`)."""
    from .composite import GROUND

    pad, label = 10, 20
    widths = _slot_widths([name for name, _ in columns],
                          [max(image.width for image in cells) for _, cells in columns])
    heights = [max(cells[r].height for _, cells in columns) for r in (0, 1)]
    sheet = Image.new("RGB", (sum(widths) + pad * (len(columns) + 1),
                              label + sum(heights) + pad * 2), GROUND)
    draw = ImageDraw.Draw(sheet)
    x = pad
    for (name, cells), width in zip(columns, widths):
        draw.text((x + 3, 4), name, fill="white")
        y = label
        for image, height in zip(cells, heights):
            sheet.paste(image, (x + (width - image.width) // 2, y + height - image.height), image)
            y += height + pad
        x += width + pad
    sheet.save(target)


def _grid(spec, packet: Path, index: int) -> None:
    """Write the registered composite of the first review frame."""
    direction = next(iter(output_names(spec.views, spec.directions)), None)
    view = resolve(spec.views, spec.directions)[0]
    _write_grid(spec, packet, index, direction, view.yaw_deg, "grid.png")


def _write_grid(spec, packet: Path, index: int, direction: str | None,
                yaw: float, name: str, *, base_only: bool = False) -> Path:
    """Draw square tiles behind the sprite at its registered entity origin. A `base_only`
    grid draws the building at rest without its shadow, glow or smoke, at game size: the frame
    the footprint-fill gate measures (`footprint_fill.body_frame`)."""
    from . import footprint_fill
    from .composite import GAME_TILE_PX, _frame_with_origin, on_game_grid, to_screen_at
    from .views import effective_footprint

    if base_only:
        subject, origin = footprint_fill.body_frame(spec, packet / "raw", index, direction)
    else:
        subject, origin = _frame_with_origin(spec, packet / "raw", index, direction)
    ppt = spec.projection.ppt
    if base_only:
        subject, origin = to_screen_at(subject, origin, GAME_TILE_PX / ppt)
        ppt = GAME_TILE_PX
    footprint = effective_footprint(spec.tiles, yaw)
    ground, _ = on_game_grid(subject, origin, footprint, ppt)
    path = packet / name
    ground.convert("RGB").save(path)
    return path


def _form_images(spec, packet: Path, blockouts: list[str] = ()) -> list[str]:
    """Annotate clay and render body-only silhouettes at game scale for each shipping view, with
    an animated build's clay motion strip and loop (`_form_motion`) and the declared or found
    blockouts side by side (`_form_blockouts`)."""
    from .composite import GAME_TILE_PX, _origin_box, on_game_grid, to_screen
    from .review import draw_grid
    from .views import effective_footprint

    raw = packet / "raw"
    ppt = spec.projection.ppt
    paths_out = []
    for view in resolve(spec.views, spec.directions):
        name = view.factorio_key or view.name
        folder = packet / "form" / name
        folder.mkdir(parents=True)
        with Image.open(raw / "form" / name / "clay.png") as image:
            clay = image.convert("RGBA")
        with Image.open(raw / "form" / name / "body.png") as image:
            body = image.convert("RGBA").getchannel("A")
        if not clay.getchannel("A").getbbox() or not body.getbbox():
            raise ValueError(f"clay or body silhouette contains no visible parts for {name}")
        direction = name if output_names(spec.views, spec.directions) else None
        left, top, _, _ = _origin_box(spec, raw, "base", direction)
        footprint = effective_footprint(spec.tiles, view.yaw_deg)
        surface, origin = on_game_grid(clay, (-left, -top), footprint, ppt)
        transform = {"origin_px": origin, "x_tile_px": [ppt, 0.0], "y_tile_px": [0.0, -ppt]}
        surface = draw_grid(surface, transform, footprint)
        draw = ImageDraw.Draw(surface)
        ox, oy = origin
        distance = min(footprint) * ppt * 0.4
        angle = radians(view.yaw_deg)
        front = (ox + distance * sin(angle), oy + distance * cos(angle))
        draw.line((ox, oy, *front), fill=(255, 196, 52, 255), width=3)
        draw.text((ox + 7, oy + 7), "Origin", fill="white", stroke_width=1, stroke_fill="black")
        draw.text(front, "Front", fill="white", stroke_width=1, stroke_fill="black")
        surface.convert("RGB").save(folder / "clay-grid.png")
        silhouette = Image.new("RGBA", body.size, (20, 24, 27, 255))
        silhouette.putalpha(body)
        to_screen(silhouette, GAME_TILE_PX / ppt).save(folder / "silhouette.png")
        paths_out.extend(f"form/{name}/{file}" for file in ("clay-grid.png", "silhouette.png"))
        paths_out += _form_motion(spec, raw / "form" / name, folder, name)
        paths_out += _form_blockouts(spec, raw / "form" / name, folder, name, blockouts)
        if "base" in spec.passes and not spec.flying:
            grid = f"form/{name}/base-grid.png"
            _write_grid(spec, packet, PREVIEW_INDEX, direction, view.yaw_deg, grid, base_only=True)
            paths_out.append(grid)
    return paths_out


CLAY_STRIP = "clay-strip.png"
CLAY_LOOP = "clay-" + loop_gif.NAME
CLAY_LOOP_MS = 250
"""Each clay loop frame's delay: five sampled poses, slow enough to read each one."""
BLOCKOUT_BOARD = "blockouts.png"


def _union_box(images: list[Image.Image]) -> tuple[int, int, int, int] | None:
    """The bounds of every image's visible pixels together, or None when one has none."""
    boxes = [image.getchannel("A").getbbox() for image in images]
    if not all(boxes):
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _form_motion(spec, raw: Path, folder: Path, name: str) -> list[str]:
    """For a build with more than one frame, the view's sampled clay frames
    (`forge.bl.evidence.CLAY_FRAMES`) at game scale on their common bounds: a labelled horizontal
    strip (`clay-strip.png`) and a loop of them (`clay-loop.webp` or GIF). None for a still build."""
    from .composite import GAME_TILE_PX, GROUND, to_screen

    count = loop_gif.frame_count(spec)
    if count <= 1:
        return []
    frames = []
    for index in _sample_indices(count):
        path = raw / "clay-frames" / f"{index:04d}.png"
        if not path.is_file():
            raise ValueError(f"clay motion frame {index:04d} missing for {name}")
        with Image.open(path) as image:
            frames.append((index, image.convert("RGBA")))
    box = _union_box([image for _, image in frames])
    if box is None:
        raise ValueError(f"a clay motion frame contains no visible parts for {name}")
    scale = GAME_TILE_PX / spec.projection.ppt
    cells = [(f"clay {index:04d}", to_screen(image.crop(box), scale)) for index, image in frames]
    # Each cell is padded to its label's width, so labels over a narrow body never run together.
    slot = max(_slot_widths([text for text, _ in cells], [image.width for _, image in cells]))
    padded = []
    for text, image in cells:
        cell = Image.new("RGBA", (slot + 8, image.height), (0, 0, 0, 0))
        cell.paste(image, ((slot + 8 - image.width) // 2, 0))
        padded.append((text, cell))
    _contact([padded],f"{name} clay motion at game size, {GAME_TILE_PX} px a tile").save(
        folder / CLAY_STRIP)
    pictures = []
    for _, image in cells:
        picture = Image.new("RGB", image.size, GROUND)
        picture.paste(image, (0, 0), image)
        pictures.append(picture)
    loop_gif.encode(pictures, folder / CLAY_LOOP, [CLAY_LOOP_MS] * len(pictures))
    return [f"form/{name}/{CLAY_STRIP}", f"form/{name}/{CLAY_LOOP}"]


def _form_blockouts(spec, raw: Path, folder: Path, name: str,
                    declared: list[str] = ()) -> list[str]:
    """`blockouts.png`: each blockout collection the form render drew alone in clay
    (`forge.bl.evidence.BLOCKOUTS`), at game scale on common bounds, side by side under its
    collection name. None when the render drew no blockouts; a declared list the render did not
    draw is an error."""
    from .composite import GAME_TILE_PX, GROUND, to_screen

    record = raw / "blockouts" / "blockouts.json"
    if not record.is_file():
        if declared:
            raise ValueError(f"blockout_collections declared but no blockout stills for {name}")
        return []
    rows = json.loads(record.read_text(encoding="utf-8"))
    if declared and [row["collection"] for row in rows] != list(declared):
        raise ValueError(f"blockout stills for {name} differ from review.json blockout_collections")
    images = []
    for row in rows:
        with Image.open(raw / "blockouts" / row["image"]) as image:
            images.append(image.convert("RGBA"))
    box = _union_box(images)
    if box is None:
        raise ValueError(f"a blockout collection contains no visible parts for {name}")
    scale = GAME_TILE_PX / spec.projection.ppt
    panels = [(row["collection"], to_screen(image.crop(box), scale))
              for row, image in zip(rows, images)]
    gutter, top = 12, 30
    widths = _slot_widths([label for label, _ in panels], [image.width for _, image in panels])
    board = Image.new("RGB", (sum(widths) + gutter * (len(panels) + 1),
                              max(image.height for _, image in panels) + top), GROUND)
    draw = ImageDraw.Draw(board)
    x = gutter
    for (label, image), width in zip(panels, widths):
        draw.text((x + 3, 6), label, fill="white")
        board.paste(image, (x, top), image)
        x += width + gutter
    board.save(folder / BLOCKOUT_BOARD)
    return [f"form/{name}/{BLOCKOUT_BOARD}"]


def _form_proof_reference(config: dict, base: Path, spec, packet: Path) -> list[str]:
    """Show the game-size assembly, isolated proof parts and same-scale reference crop."""
    from .composite import GAME_TILE_PX

    name = config.get("form_proof_reference")
    if name is None:
        return []
    if name not in config.get("design_references", []):
        raise ValueError("form_proof_reference must also appear in design_references")
    reference = evidence_input(base, name)
    view_name = config["form_proof_view"]
    views = {view.factorio_key or view.name: view for view in resolve(spec.views, spec.directions)}
    if view_name not in views:
        raise ValueError(f"form_proof_view {view_name!r} is not a shipping view")
    raw_proof = packet / "raw" / "form" / view_name / "proof.png"
    with Image.open(raw_proof) as image:
        proof = image.convert("RGBA")
    proof_box = proof.getchannel("A").getbbox()
    if not proof_box:
        raise ValueError("form proof parts produce no visible pixels in the declared view")
    proof = _rescaled(proof, GAME_TILE_PX / spec.projection.ppt)
    proof = proof.crop(proof.getchannel("A").getbbox())
    proof_name = f"form/{view_name}/proof-game.png"
    proof.save(packet / proof_name)
    region = config["form_proof_reference_region"]
    with Image.open(reference) as image:
        width, height = image.size
        if region[2] > width or region[3] > height:
            raise ValueError(f"form proof reference region lies outside {name} ({width}x{height})")
        target = image.convert("RGBA").crop(tuple(region))
    target = _rescaled(target, GAME_TILE_PX / config["form_proof_reference_scale"])
    with Image.open(packet / "game.png") as image:
        assembly = image.convert("RGBA")
    panels = [("Assembly at game size", assembly), ("Proof parts at game scale", proof),
              ("Reference crop at game scale", target)]
    gutter = 12
    widths = _slot_widths([label for label, _ in panels], [image.width for _, image in panels])
    board = Image.new("RGB", (sum(widths) + gutter * (len(panels) + 1),
                              max(image.height for _, image in panels) + 30), (86, 92, 74))
    draw = ImageDraw.Draw(board)
    x = gutter
    for (label, image), width in zip(panels, widths):
        draw.text((x + 3, 6), label, fill="white")
        board.paste(image, (x, 30), image)
        x += width + gutter
    board_name = "form-proof-reference.png"
    board.save(packet / board_name)
    return [proof_name, board_name]


def _rescaled(image: Image.Image, factor: float) -> Image.Image:
    return image.resize((max(1, round(image.width * factor)), max(1, round(image.height * factor))),
                        Image.Resampling.LANCZOS)


REFERENCE_BOARD = "references.png"
"""The packet board that draws each design reference image beside the candidate, at game size
and at render size, in every form and full packet (`_reference_board`)."""
REFERENCE_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
"""The `design_references` a board draws and a critique gives a verdict on; a written reference,
such as a Markdown note, is neither."""


def reference_images(names) -> list[str]:
    """The image entries of a `design_references` list, in order."""
    return [name for name in names if Path(name).suffix.lower() in REFERENCE_IMAGE_SUFFIXES]


def _reference_scales(config: dict) -> dict[str, float]:
    """Each design reference's declared pixels per tile: `review.json` `design_reference_scale`,
    else `form_proof_reference_scale` for the form proof reference. A reference without one is
    fitted to the candidate's height on the board."""
    scales = config.get("design_reference_scale", {})
    references = config.get("design_references", [])
    if (not isinstance(scales, dict) or not all(
            name in references and type(value) in (int, float) and value > 0
            for name, value in scales.items())):
        raise ValueError("design_reference_scale maps a design_references image to its pixels "
                         "per tile")
    out = dict(scales)
    proof, scale = config.get("form_proof_reference"), config.get("form_proof_reference_scale")
    if (proof in references and proof not in out and type(scale) in (int, float) and scale > 0):
        out[proof] = scale
    return out


def _opaque(image: Image.Image) -> Image.Image:
    """`image` cropped to its visible pixels; an opaque image is unchanged."""
    image = image.convert("RGBA")
    return image.crop(image.getchannel("A").getbbox() or (0, 0, *image.size))


def _reference_columns(base: Path, names: list[str], scales: dict[str, float],
                       heights: list[int], tile_px: list[float] | None = None,
                       fitted: str = "fitted to candidate height"
                       ) -> tuple[list[tuple[str, list[Image.Image]]], list[dict]]:
    """A board column per design reference image, cropped to its visible pixels: one cell per
    row, at that row's `tile_px` where the reference declares its pixels per tile (`scales`),
    else fitted to the row's height in `heights`. Returns the columns and the manifest's
    `reference_board` rows: each reference, its digest and its pixels per tile, or None."""
    columns, rows = [], []
    for name in names:
        path = evidence_input(base, name)
        with Image.open(path) as image:
            image = _opaque(image)
        scale = scales.get(name) if tile_px else None
        if scale is None:
            cells = [_rescaled(image, height / image.height) for height in heights]
            how = fitted
        else:
            cells = [_rescaled(image, px / scale) for px in tile_px]
            how = f"{scale:g} px a tile"
        columns.append((f"{Path(name).name} ({how})", cells))
        rows.append({"reference": name, "sha256": digest(path), "pixels_per_tile": scale})
    return columns, rows


def _reference_advisories(config: dict) -> list[str]:
    """An advisory for each design reference image without a declared pixels per tile, which
    `references.png` can only fit to the candidate's height."""
    scales = _reference_scales(config)
    return [f"design reference {name} has no design_reference_scale, so references.png fits it to "
            f"the candidate's height instead of drawing it at game scale (render-contract.md)"
            for name in reference_images(config.get("design_references", []))
            if name not in scales]


def _reference_board(spec, config: dict, base: Path, packet: Path) -> list[dict]:
    """`references.png`: the candidate beside each design reference image, each cropped to its
    visible pixels, top row at game size (`game.png`), bottom row at render size
    (`detail.png`). A reference with a declared pixels per tile (`_reference_scales`) is drawn at
    the candidate's scale; any other is fitted to the candidate's height and labelled so. Returns
    the manifest's `reference_board` rows. A critic compares this board on every round
    (review-gate.md § Review input)."""
    from .composite import GAME_TILE_PX

    candidate = []
    for name in ("game.png", "detail.png"):
        with Image.open(packet / name) as image:
            candidate.append(_opaque(image))
    columns, rows = _reference_columns(
        base, reference_images(config.get("design_references", [])), _reference_scales(config),
        [image.height for image in candidate], [GAME_TILE_PX, spec.projection.ppt])
    _two_row_board([(f"{spec.id} candidate", candidate), *columns], packet / REFERENCE_BOARD)
    return rows


def _working_reason(spec) -> str | None:
    """Why the build has no working contact sheet, or None when it has a glow or animated pass."""
    if "glow" in spec.passes or max(spec.frames_for(name) for name in spec.passes) > 1:
        return None
    return "no glow pass and every pass has one frame"


def _working_rows(spec, raw: Path, indices: list[int], scale: float = 1.0) -> list[list]:
    """Per direction, a row of each review frame composited with its working layers, and beneath
    it a row of the glow pass alone on black when there is one, each `scale` times render size."""
    from .composite import _cell, _frame_with_origin, _layout, _origin_box, to_screen

    rows = []
    for direction in output_names(spec.views, spec.directions) or (None,):
        glows = "glow" in spec.passes and not _layout(spec, raw, "glow", direction).get("absent")
        composites, glow_cells = [], []
        for index in indices:
            image, (ox, oy) = _frame_with_origin(spec, raw, index, direction)
            if glows:
                left, top, _, _ = _origin_box(spec, raw, "glow", direction)
                cell = Image.new("RGB", image.size, (0, 0, 0))
                cell.paste(_cell(spec, raw, "glow", index, direction).convert("RGB"),
                           (round(left + ox), round(top + oy)))
                glow_cells.append((f"{direction or 'fixed'} {index:04d} glow",
                                   to_screen(cell.convert("RGBA"), scale)))
            composites.append((f"{direction or 'fixed'} {index:04d}", to_screen(image, scale)))
        rows.append(composites)
        if glow_cells:
            rows.append(glow_cells)
    return rows


def _aligned(*framed: tuple[Image.Image, tuple[float, float]]) -> list[Image.Image]:
    """Each `(image, entity origin)` pasted at its origin on one shared transparent canvas."""
    left = max(round(ox) for _, (ox, _) in framed)
    top = max(round(oy) for _, (_, oy) in framed)
    right = max(image.width - round(ox) for image, (ox, _) in framed)
    bottom = max(image.height - round(oy) for image, (_, oy) in framed)
    out = []
    for image, (ox, oy) in framed:
        canvas = Image.new("RGBA", (left + right, top + bottom), (0, 0, 0, 0))
        canvas.alpha_composite(image, (left - round(ox), top - round(oy)))
        out.append(canvas)
    return out


def _idle_working_rows(spec, raw: Path, indices: list[int]) -> list[list]:
    """Per direction, the first review frame without its working layers (idle) beside the review
    frame that differs most from it with them (working; mid-cycle on a tie), on one canvas at game
    scale, so a critic sees what working changes at the size the game draws it."""
    import numpy as np

    from .composite import GAME_TILE_PX, _frame_with_origin, to_screen

    scale = GAME_TILE_PX / spec.projection.ppt
    middle = min(indices, key=lambda index: abs(index - loop_gif.frame_count(spec) // 2))
    rows = []
    for direction in output_names(spec.views, spec.directions) or (None,):
        idle = _frame_with_origin(spec, raw, indices[0], direction, include_working=False)
        pairs = {index: _aligned(idle, _frame_with_origin(spec, raw, index, direction))
                 for index in indices}
        delta = {index: int(np.abs(np.asarray(a, np.int32) - np.asarray(b, np.int32)).sum())
                 for index, (a, b) in pairs.items()}
        peak = middle if delta[middle] == max(delta.values()) else max(delta, key=delta.get)
        still, working = pairs[peak]
        name = direction or "fixed"
        rows.append([(f"{name} idle {indices[0]:04d}", to_screen(still, scale)),
                     (f"{name} working {peak:04d}", to_screen(working, scale))])
    return rows


def _contact(rows: list[list], heading: str | None = None, label: int = 20) -> Image.Image:
    """`rows` of `(label, image)` cells on the review ground, every cell the largest image's
    size, under a `heading` band when one is given."""
    from .composite import GROUND

    width = max(image.width for row in rows for _, image in row)
    height = max(image.height for row in rows for _, image in row)
    top = label if heading else 0
    sheet = Image.new("RGB", (max(width * max(len(row) for row in rows), 8 * len(heading or "")),
                              top + (height + label) * len(rows)), GROUND)
    draw = ImageDraw.Draw(sheet)
    if heading:
        draw.text((4, 4), heading, fill="white")
    for r, row in enumerate(rows):
        for c, (text, image) in enumerate(row):
            x, y = c * width, top + r * (height + label)
            sheet.paste(image, (x, y + label), image)
            draw.text((x + 4, y + 4), text, fill="white")
    return sheet


def _working(spec, packet: Path, indices: list[int], variants: list[str] = ()) -> None:
    """`working.png`: first idle beside working at game size (`_idle_working_rows`), then every
    rendered review frame of each direction at render size, composited with its working layers,
    and beneath it the glow pass alone on black when there is one. Each rendered
    `review_variants` row follows under its name, the same frames at game size."""
    from .composite import GAME_TILE_PX, GROUND

    sections = [_contact(_idle_working_rows(spec, packet / "raw", indices),
                         f"Idle vs working at game size, {GAME_TILE_PX} px a tile"),
                _contact(_working_rows(spec, packet / "raw", indices))]
    scale = GAME_TILE_PX / spec.projection.ppt
    for name in variants:
        rows = _working_rows(spec, packet / "variants" / name / "raw", indices, scale)
        sections.append(_contact(rows, f"{name} at game size, {GAME_TILE_PX} px a tile"))
    sheet = Image.new("RGB", (max(s.width for s in sections), sum(s.height for s in sections)),
                      GROUND)
    y = 0
    for section in sections:
        sheet.paste(section, (0, y))
        y += section.height
    sheet.save(packet / "working.png")


PACKET_IMAGES = ("game.png", "detail.png", "states.png", "context.png", "peers.png", "grid.png",
                 "working.png", "family.png", REFERENCE_BOARD)
"""The packet's review images, each recorded in its `outputs` with its hash and freshness."""


def _runtime_outputs(spec, declaration: dict) -> list[dict]:
    views = output_names(spec.views, spec.directions) or ("fixed",)
    return [{"state": name, "view": view, "layers": state["layers"],
             "image": f"runtime/{name}/{view}.png",
             **({"loop": f"runtime/{name}/{view}.gif"} if state["animated"] else {})}
            for name, state in sorted(declaration.get("states", {}).items()) for view in views]


def _runtime_composite(build: str, base: Path, packet: Path, snapshot: Path,
                       declaration: dict, rows: list[dict]) -> None:
    """Ask the bundle compositor to draw the fresh candidate's shipping layers."""
    script = compositor_script(base, declaration["script"])
    inputs = compositor_inputs(base, declaration["inputs"])
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), env.get("PYTHONPATH"))))
    env["FORGE_REVIEW_INPUTS"] = json.dumps({name: str(path) for name, path in inputs.items()})
    env[paths.ROOTS["factorio_data"]] = str(paths.factorio_data().resolve())
    if content := paths.content_root():
        env[paths.ROOTS["content"]] = str(content.resolve())
    with tempfile.TemporaryDirectory(prefix="forge-review-runtime-") as scratch:
        out = Path(scratch)
        argv = [sys.executable, str(script), "--build", build, "--source", str(snapshot.resolve()),
                "--raw", str((packet / "raw").resolve()), "--out", str(out)]
        started_ns = time.time_ns()
        result = subprocess.run(argv, cwd=base, env=env, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", check=False)
        (packet / "runtime-composite.log").write_text(result.stdout + result.stderr, encoding="utf-8")
        if result.returncode:
            raise ValueError(f"bundle runtime compositor exited {result.returncode}; "
                             "see runtime-composite.log")
        expected = [row[key] for row in rows for key in ("image", "loop") if key in row]
        for name in expected:
            source = out / Path(name).relative_to("runtime")
            if (not paths.within(source.resolve(), out) or not source.is_file()
                    or source.stat().st_mtime_ns < started_ns):
                raise ValueError(f"runtime composite missing or stale: {name}")
            _verify_review_image(source)
            target = packet / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def _verify_review_image(path: Path) -> None:
    expected = {".png": "PNG", ".gif": "GIF", ".webp": "WEBP"}[path.suffix.lower()]
    with Image.open(path) as image:
        if image.format != expected or (expected != "PNG" and image.n_frames < 2):
            raise ValueError(f"expected a {expected} review image with the declared motion: {path}")
        for index in range(image.n_frames):
            image.seek(index)
            image.load()


def _peer_motion_images(config: dict, base: Path, packet: Path,
                        *, required: bool) -> list[dict]:
    rows = _peer_animation(config, base)
    if required and not rows:
        raise ValueError("animated review requires animation evidence or a closest-analogue "
                         "reason in a vanilla_peers row")
    records = []
    for index, (peer, animation) in enumerate(rows, 1):
        row = {"peer": peer.get("label") or peer.get("entity") or peer["sprite"],
               "shows": animation["shows"]}
        if "no_equivalent" in animation:
            records.append({**row, "no_equivalent": animation["no_equivalent"]})
            continue
        copies = []
        for pose, name in enumerate(animation["images"], 1):
            source = vanilla_animation_input(base, name)
            _verify_review_image(source)
            copy = f"peer-motion/{index:02d}-{pose:02d}{source.suffix.lower()}"
            target = packet / copy
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copies.append(copy)
        records.append({**row, "images": copies})
    return records


def _extra_images(manifest: dict) -> list[str]:
    rows = manifest.get("runtime_composites", [])
    return manifest.get("form_images", []) + [
        row[key] for row in rows for key in ("image", "loop") if key in row] + [
        name for row in manifest.get("peer_motion", []) for name in row.get("images", [])]


def _packet_images(spec, config: dict, packet: Path, indices: list[int], input_failures: list[str],
                   sources: list[dict], variants: list[str] = (), base: Path | None = None
                   ) -> tuple[dict, list[dict], list[dict], dict, list[dict]]:
    """Write every review image from the packet's fresh render, whether or not a finding stops
    the review, so a critic always has the boards and working frames. A required image that
    cannot be written is an input failure. The last value is the reference board's rows."""
    errors: dict[str, str] = {}

    def attempt(names, make):
        try:
            return make()
        except Exception as exc:  # each failure becomes a finding naming the image
            for name in names:
                errors[name] = f"{type(exc).__name__}: {exc}"
            input_failures.append(f"review image not written: {', '.join(names)}: {exc}")
            return None

    samples = attempt(("game.png", "detail.png", "states.png"),
                      lambda: _images(spec, packet, indices)) or {}
    peers = attempt(("context.png",), lambda: _context(spec, config, packet)) or []
    attempt(("peers.png",), lambda: _peers_board(spec, config, packet))
    family = (attempt(("family.png",), lambda: _family(spec, packet, sources)) or []
              if sources else [])
    attempt(("grid.png",), lambda: _grid(spec, packet, indices[0]))
    references = []
    if reference_images(config.get("design_references", [])):
        references = attempt((REFERENCE_BOARD,),
                             lambda: _reference_board(spec, config, base, packet)) or []
    if _working_reason(spec) is None:
        attempt(("working.png",), lambda: _working(spec, packet, indices, variants))
    if loop_gif.loop_frames(spec):
        attempt((loop_gif.NAME,), lambda: loop_gif.write(spec, packet / "raw", packet / loop_gif.NAME))
    return samples, peers, family, errors, references


def _outputs(spec, packet: Path, indices: list[int], started_ns: int,
             errors: dict[str, str], samples: dict, family: bool,
             parts: dict | None = None, extra: list[str] = (), references: bool = False) -> dict:
    """Each packet output a critic reads: its sha256 and whether this run wrote it, or why it is
    missing or skipped."""
    directions = output_names(spec.views, spec.directions) or (None,)
    parts = parts or {}
    skipped = {"working.png": _working_reason(spec),
               "family.png": None if family else "review.json names no family",
               REFERENCE_BOARD: None if references else "review.json names no design reference image",
               loop_gif.NAME: None if loop_gif.loop_frames(spec) else "every pass has one frame",
               "states.png": None if len(directions) * len(indices) > 1 else "one review frame",
               **{f"parts/{slug}.png": row["skipped"] for slug, row in parts.items()
                  if "skipped" in row}}
    record = {}
    unrun = {TONE_REPORT: "the tone gate does not apply or did not run",
             FILL_REPORT: "the footprint-fill gate did not run",
             TREE_REPORT: "the tree-shape gate did not run"}
    for name in (*PACKET_IMAGES, loop_gif.NAME, *samples.values(), TONE_REPORT, FILL_REPORT,
                 TREE_REPORT, *extra, *(f"parts/{slug}.png" for slug in parts)):
        path = packet / name
        if skipped.get(name):
            record[name] = {"skipped": skipped[name]}
        elif path.is_file():
            mtime = path.stat().st_mtime_ns
            record[name] = {"sha256": digest(path), "mtime_ns": mtime, "fresh": mtime >= started_ns}
        else:
            record[name] = {"missing": errors.get(name) or unrun.get(name, "not written")}
    return record


def _reviewer_selection(config: dict) -> dict:
    """Select the default reviewer or an allowed asset-local effort override."""
    default = {"model": "gpt-6.1-sol", "reasoning_effort": "high", "fork_turns": "none"}
    selected = config.get("native_reviewer", default)
    allowed = {("gpt-6.1-sol", effort, "none") for effort in ("medium", "high")}
    if (not isinstance(selected, dict) or set(selected) != set(default)
            or any(not isinstance(selected[key], str) for key in default)
            or tuple(selected[key] for key in default) not in allowed):
        raise ValueError("native_reviewer must select gpt-6.1-sol at medium or high with fork_turns=none")
    return dict(selected)


def _covers_by_eye(checks) -> list[str]:
    """The places whose pipe cover `forge.covers` can't judge, which only the critic then does."""
    views = checks.get("views", {}).values() if isinstance(checks, dict) else ()
    results = (view.get("results", {}).get("connections", {}) for view in views)
    return sorted({key for result in results for key in result.get("measurements", {}).get("covers_by_eye", ())})


def _expected_native_request(packet: Path, config: dict, manifest: dict) -> dict:
    """Reconstruct every operational reviewer field from canonical packet data."""
    selected = _reviewer_selection(config)
    if manifest.get("native_reviewer") != selected:
        raise ValueError("review manifest reviewer selection differs from asset declaration")
    base = paths.record_base(manifest["build"])
    request = {"provider": "collaboration.spawn_agent", **selected,
               "review_key": manifest["key"],
               "manifest_sha256": digest(packet / "manifest.json"),
               "manifest": {key: manifest[key] for key in
                            ("build", "key", "samples", "peers", "conditional")},
               "role": "Factorio art direction and visual design reviewer",
               "brief": str(paths.resolve(base, config["brief"])),
               "design_references": [str(paths.resolve(base, name))
                                     for name in config.get("design_references", [])],
               "images": [str(packet / name) for name in PACKET_IMAGES
                          if (packet / name).is_file()],
               "gate_reference": str(ROOT / "skills/forge/references/review-gate.md")}
    if "family" in manifest:
        request["manifest"]["family"] = manifest["family"]
    for field in ("stage", "runtime_composites", "peer_motion", "form_images", "form_proof",
                  "reference_board"):
        if field in manifest:
            request["manifest"][field] = manifest[field]
    if "brief_decisions" in manifest:
        request["brief_decisions"] = manifest["brief_decisions"]
    if by_eye := _covers_by_eye(manifest.get("checks")):
        request["covers_by_eye"] = by_eye
    if manifest.get("exemplars"):
        request["exemplars"] = [{"image": str(packet / row["copy"]), "shows": row["shows"]}
                                for row in manifest["exemplars"]]
    if manifest.get("stage") != "form":
        request["images"] += [str(packet / "raw" / manifest["asset_id"] / name)
                              for name in config["construction_evidence"]]
    request['images'] += [str(packet / row['image']) for _, row in
                          sorted(manifest.get('parts', {}).items()) if 'image' in row]
    # manifest.json is written with sorted keys, so the request lists the samples in key order to
    # match the manifest it is later checked against.
    request['images'] += [str(packet / manifest['samples'][key]) for key in sorted(manifest['samples'])]
    request["images"] += [str(packet / name) for name in _extra_images(manifest)]
    loops = {"loop.webp", "loop.gif"}.intersection(manifest.get("content_sha256", {}))
    if len(loops) > 1:
        raise ValueError("ambiguous review animation")
    for name in loops:
        request["images"].append(str(packet / name))
    return request


def _content_hashes(packet: Path) -> dict[str, str]:
    return {path.relative_to(packet).as_posix(): digest(path) for pattern in ("*.png", "*.gif", "*.webp")
            for path in packet.rglob(pattern)}


def _validate_packet_images(packet: Path, manifest: dict) -> None:
    content = manifest["content_sha256"]
    for name in _extra_images(manifest):
        output = manifest.get("outputs", {}).get(name, {})
        if name not in content or not output.get("fresh") or output.get("sha256") != content[name]:
            raise ValueError(f"required review evidence missing or stale: {name}")
    for name, expected in content.items():
        path = (packet / name).resolve()
        if not paths.within(path, packet) or not path.is_file() or digest(path) != expected:
            raise ValueError(f"review evidence changed: {name}")


def _native_request(packet: Path, config: dict, manifest: dict) -> dict:
    """The active Codex agent dispatches this exact packet to a fresh reviewer."""
    request = _expected_native_request(packet, config, manifest)
    path = packet / "native-review-request.json"
    path.write_text(json.dumps(request, sort_keys=True, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
    return request


CONNECTIONS_MISSING = (
    'review.json has no "connections": add "connections": [] for a build with no fluid or heat '
    'connection, or {"connections": [<each connection as the prototype gives it on the north-facing '
    'entity: kind, position, direction, and box for fluid>], "rotatable": <true or false>, '
    '"hosts": {"<fluid place key>": "<host vessel object>"}} (render-contract.md)')
CONNECTIONS_RETIRED = (
    'review.json connections_required is retired: replace it with "connections", the prototype\'s '
    'connections with rotatable and hosts, or [] for a build with none (render-contract.md)')


COVER_PICTURE = "pipe-covers.png"
COVER_PICTURE_MISSING = (
    f"review.json construction_evidence needs {COVER_PICTURE} for a build with fluid connections: every "
    "place enlarged with a vanilla pipe joined, on every edge it can turn to (model-connections.md)")


def _connections(config: dict, spec) -> tuple:
    """The connection places `review.json` `connections` declares (`connections.from_review`).
    A review.json without the key, or still carrying `connections_required`, is a finding, as
    is each problem of the declaration."""
    if "connections_required" in config:
        raise ReviewFindings([CONNECTIONS_RETIRED])
    if "connections" not in config:
        raise ReviewFindings([CONNECTIONS_MISSING])
    try:
        return connections.from_review(spec, config["connections"])
    except connections.DeclarationError as exc:
        raise ReviewFindings([f"connections: {problem}" for problem in exc.problems]) from exc


def _cover_result(record, row, eye, declared):
    """A pass needs measurements, a declared arch for the critic or an owner's missing cover decision."""
    if not isinstance(row, dict) or row.get("unchecked") or not isinstance(row.get("fails"), list):
        return False
    allowed = (declared.get("cover_exceptions") or {}).get(record.key, {}).get("checks", [])
    if sorted(row["fails"]) != sorted(allowed) or eye != bool(row.get("by_eye")):
        return False
    if row.get("missing"):
        return not eye and allowed == ["missing"]
    if row.get("starts") is not True and "join" not in allowed:
        return False
    if eye and "lands" not in row:
        return record.masonry
    if not all(k in row for k in ("lands", "thin_pct", "open_pct")):
        return False
    if eye:
        return row.get("narrowest") is None and bool(row.get("eye_reason"))
    return record.masonry or row.get("narrowest") is not None


def _measured_check_findings(spec, config: dict, checks: dict, source_hash: str,
                             indices: list[int]) -> list[str]:
    """The modeller's measured proof stays separate from the visual verdict. A build with a
    declared fluid place needs the body check (`connections`) in the view that draws the
    north-facing entity."""
    if checks.get("source_sha256") != source_hash:
        raise ValueError("measured checks do not match candidate bytes")
    findings = []
    views = resolve(spec.views, spec.directions)
    fluid = {r.key: r for r in connections.from_review(spec, config.get("connections", [])) if r.kind == "fluid"}
    body = connections.body_view(views) if fluid else None
    if fluid and body is None:
        findings.append("connections: no view draws the north-facing entity unturned, so the body "
                        "check cannot measure the declared fluid places")
    for view in views:
        direction = view.factorio_key or view.name
        measured = checks.get("views", {}).get(direction, {})
        for required in ['construction_topology', 'grime', *(['connections'] if view == body else []),
                         *config.get("required_checks", [])]:
            result = measured.get("results", {}).get(required, {})
            if required == "connections" and result.get("status") == "PASS":
                values = result.get("measurements") or {}
                rows = values.get("covers") or {}
                for key, record in fluid.items():
                    row = rows.get(key) if isinstance(rows, dict) else None
                    eye = key in (values.get("covers_by_eye") or ())
                    if not _cover_result(record, row, eye, config["connections"]):
                        findings.append(f"{direction}/connections: missing or incomplete cover result for {key}")
            if measured.get("frames") != indices or result.get("status") != "PASS" or not result.get("measurements"):
                values = result.get("measurements") or {}
                detail = values.get("failures", values) if isinstance(values, dict) else values
                findings.append(f"required measured check missing, failed or inconclusive: "
                                f"{direction}/{required}"
                                + (f": {json.dumps(detail, default=str)[:600]}" if detail else ""))
    return findings


def _evidence_findings(spec, config: dict, packet: Path) -> list[str]:
    findings = []
    for name in config['construction_evidence']:
        image = packet / 'raw' / spec.id / name
        if not image.is_file():
            findings.append('required construction evidence missing: ' + name)
            continue
        try:
            with Image.open(image) as capture:
                if min(capture.size) < 256:
                    findings.append('construction evidence must be a readable close-up: ' + name)
                capture.verify()
        except OSError as exc:
            findings.append(f"unreadable construction evidence {name}: {exc}")
    return findings


def _failed_lines(output: str) -> list[str]:
    return [line.strip() for line in output.splitlines()
            if line.lstrip().startswith("fail:") or line.rstrip().endswith("MISS")]


def _finish_role_findings(build: str, candidate: Path, packet: Path) -> list[str]:
    """The run's finish-role gate on the candidate, so a missing role fails before acceptance."""
    argv = [str(_blender()), "-b", "--python-exit-code", "1", "-P",
            str(ROOT / "scripts" / "finish_roles.py"), "--", "--build", build,
            "--source", str(candidate), "--json", str(packet / "finish-roles.json")]
    result = workers.run(argv, stage="finish-roles", cwd=ROOT, capture_output=True, text=True, check=False)
    if not result.returncode:
        return []
    detail = _failed_lines(result.stdout) or [(result.stderr or result.stdout)[-600:].strip()]
    return [f"finish roles: {line}" for line in detail]


CERTIFIED_REPORT = "finish-certified.json"
"""The packet's record of which moving parts' finishes hold still on them."""


def _certified_findings(build: str, candidate: Path, folder: Path) -> tuple[list[str], list[str]]:
    """The run's finish-certified gate on the candidate, before anything renders: a finding for
    each moving part whose finish would slide, and a line for each part the build's `FINISH_ALLOW`
    allows, so the owner sees it."""
    from . import gates
    if gates.BY_KEY["finish-certified"].inapplicable(gates.classes_of(build)):
        return [], []
    report = folder / CERTIFIED_REPORT
    argv = [str(_blender()), "-b", "--python-exit-code", "1", "-P",
            str(ROOT / "scripts" / "finish_check.py"), "--", "--build", build,
            "--source", str(candidate), "--json", str(report)]
    result = workers.run(argv, stage="finish-certified", cwd=ROOT, capture_output=True, text=True,
                         check=False)
    lines = [line.strip() for line in (result.stdout or "").splitlines()]
    allowed = [f"moving finish {line}" for line in lines if line.startswith("allowed: ")]
    if not result.returncode:
        return [], allowed
    refused = [line for line in lines if line.startswith(("uncertified: ", "stale: "))]
    return [f"moving finish {line}" for line in
            refused or [(result.stderr or result.stdout or "")[-600:].strip()]], allowed


TONE_REPORT = "tone.json"
"""The packet's tone record: each review direction's full report and its advisory misses."""


def _tone_findings(build: str, spec, packet: Path, index: int) -> list[str]:
    """The run's blocking tone gate on each review direction's resting frame
    (`sheet.resting_frame`: the base with the mechanism over it when the spec has a mechanism
    pass, as the game draws them), so a judged tonal miss surfaces before the owner is asked to
    accept rather than after promotion. Every report, advisory misses included, goes in the
    packet's `TONE_REPORT`; an advisory miss is not a finding."""
    from . import gates
    gate = next(g for g in gates.GATES if g.key == "tone")
    if gate.inapplicable(gates.classes_of(build)):
        return []
    findings = []
    record = {}
    for direction in output_names(spec.views, spec.directions) or (None,):
        raw = packet / "raw" / spec.id
        image = resting_frame(raw / direction if direction else raw, index,
                              "mechanism" in spec.passes)
        ctx = gates.Context(build, tiles=spec.tiles[0], frame=str(image))
        result = gates.run_gate(gate, ctx, profile=gates.PRODUCTION)
        label = direction or "fixed"
        lines = [line.rstrip() for line in (result.stdout or "").splitlines() if line.strip()]
        record[label] = {"frame": image.relative_to(packet).as_posix(), "verdict": result.verdict,
                         "advisory_misses": [line.strip() for line in lines
                                             if line.endswith(f"MISS ({gates.ADVISORY})")],
                         "report": lines}
        if result.verdict in (gates.PASS, gates.INAPPLICABLE):
            continue
        detail = _failed_lines(result.stdout) or [result.detail or result.verdict]
        findings += [f"tone {label}: {line}" for line in detail]
    (packet / TONE_REPORT).write_text(json.dumps(record, indent=2) + "\n",
                                      encoding="utf-8", newline="\n")
    return findings


FILL_REPORT = "fill.json"
"""The footprint-fill record of a packet or preview: each shipping view's bare depth below the
north edge, gap at the south edge and plan scale, their verdicts and any declarations
(`forge.footprint_fill`)."""


def _fill_findings(build: str, spec, folder: Path) -> tuple[list[str], dict]:
    """The run's footprint-fill gate on the frames under `folder / "raw"`, and its record, also
    written to `folder / FILL_REPORT`. The gate only prints (`forge run` never fails on it); the
    review enforces it here, so a building that leaves a bare strip at its north or south edge, or
    stretches a view, without the owner's declaration is a finding before the owner sees it. A gate
    that measured nothing is a finding too; a build the gate does not apply to records why and has
    no finding."""
    from . import footprint_fill
    return _measured_findings(build, folder, "footprint-fill", footprint_fill, FILL_REPORT)


TREE_REPORT = "tree.json"
"""The tree-shape record of a packet or preview: each shipping view's crown depth and trunk wood,
their limits and vanilla range, the verdict and any declaration (`forge.tree_shape`)."""


def _tree_findings(build: str, spec, folder: Path) -> tuple[list[str], dict]:
    """The run's tree-shape gate on the frames under `folder / "raw"`, and its record, also written
    to `folder / TREE_REPORT`, enforced here as `_fill_findings` enforces its own: a flat crown or
    a thin trunk without the owner's declaration is a finding before the owner sees it."""
    from . import tree_shape
    return _measured_findings(build, folder, "tree-shape", tree_shape, TREE_REPORT)


def _measured_findings(build: str, folder: Path, key: str, module, report: str
                       ) -> tuple[list[str], dict]:
    """Run gate `key`, which only prints its `module`'s record, on `folder / "raw"`: its findings
    and that record, also written to `folder / report`."""
    from . import gates
    gate = gates.BY_KEY[key]
    label = key.replace("-", " ")
    reason = gate.inapplicable(gates.classes_of(build))
    findings: list[str] = []
    if reason:
        record = {"not_applicable": reason}
    else:
        result = gates.run_gate(gate, gates.Context(build, raw=str(folder / "raw")),
                                profile=gates.PRODUCTION)
        record = module.parse(result.stdout or "")
        if result.verdict == gates.INAPPLICABLE:
            record = {"not_applicable": result.detail}
        elif record is None:
            tail = (result.stdout or result.detail or result.verdict).strip()[-600:]
            record = {"not_measured": tail}
            findings.append(tail if tail.startswith(f"{label} not measured")
                            else f"{label} not measured: {tail}")
        else:
            findings += module.findings(record)
    (folder / report).write_text(json.dumps(record, indent=2) + "\n",
                                 encoding="utf-8", newline="\n")
    return findings, record


def _validate_packet_checks(spec, config: dict, manifest: dict) -> None:
    count = max(spec.frames_for(name) for name in spec.passes)
    indices = sorted({0, count // 4, count // 2, 3 * count // 4, count - 1,
                      *config.get("review_frames", [])})
    findings = _measured_check_findings(spec, config, manifest.get("checks", {}),
                                        manifest["source_sha256"], indices)
    if findings:
        raise ReviewFindings(findings)


def _validate_visual_gate(name: str, gate: dict, packet: Path, manifest: dict,
                          request: dict) -> None:
    """Require observations of current supplied pixels, rather than a bare PASS."""
    if (not isinstance(gate, dict) or set(gate) != {"status", "evidence", "observations"}
            or gate["status"] not in ("PASS", "FAIL", "N/A")
            or not isinstance(gate["evidence"], str) or not gate["evidence"].strip()
            or not isinstance(gate["observations"], list)):
        raise ValueError(f"invalid native gate {name}")
    if gate["status"] == "N/A":
        if name not in ("G4", "G6") or gate["observations"]:
            raise ValueError(f"invalid native gate {name}")
        return
    if not gate["observations"]:
        raise ValueError(f"native gate {name} needs visual observations")
    supplied = {Path(path).resolve() for path in request["images"]}
    for row in gate["observations"]:
        if (not isinstance(row, dict) or set(row) != {"image", "region", "observed", "comparison"}
                or any(not isinstance(row[key], str) or not row[key].strip()
                       for key in ("image", "observed", "comparison"))):
            raise ValueError(f"invalid visual observation for {name}")
        image = (packet / row["image"]).resolve()
        if (Path(row["image"]).is_absolute() or not paths.within(image, packet)
                or image not in supplied or row["image"] not in manifest["content_sha256"]
                or not image.is_file() or digest(image) != manifest["content_sha256"][row["image"]]):
            raise ValueError(f"visual observation for {name} must name a current supplied image")
        region = row["region"]
        with Image.open(image) as pixels:
            width, height = pixels.size
        if (not isinstance(region, list) or len(region) != 4
                or any(type(value) is not int for value in region)
                or not (0 <= region[0] < region[2] <= width
                        and 0 <= region[1] < region[3] <= height)):
            raise ValueError(f"visual observation for {name} has an invalid pixel region")
    if name == "G4" and gate["status"] == "PASS" and request.get("covers_by_eye"):
        picture = f"raw/{manifest['asset_id']}/{COVER_PICTURE}"
        seen = {row["observed"].partition(":")[0].strip() for row in gate["observations"]
                if row["image"] == picture and row["observed"].partition(":")[2].strip()}
        missing = sorted(set(request["covers_by_eye"]) - seen)
        if missing:
            raise ValueError(f"G4 needs a {COVER_PICTURE} observation for each of {', '.join(missing)}. "
                             "Start each observation with the place key and a colon.")


# A queue ticket is process-owned. Keep the wait log environment local to one
# review at a time even when a caller uses several threads in one interpreter.
_review_thread = threading.RLock()


@contextmanager
def _single_review(folder):
    ticket = gpu_queue.GpuQueue(folder, poll=0.25, log=lambda message: None)
    ticket.acquire()
    try:
        yield
    finally:
        ticket.release()


def _request_identity(build, spec, candidate):
    """Never join an unknown render environment. Retain only its digest in the packet."""
    from .workflow import render_fingerprint
    from .review_layers import environment
    try:
        binary = _blender()
        render, problems = render_fingerprint(build, spec, 128)
        if problems or not binary.is_file() or os.getenv("FORGE_CYCLES_DEVICE") == "EITHER":
            return None
        if os.getenv("OCIO"):
            return None
        values = [str(candidate.resolve()), render, digest(binary), environment(build)]
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()
    except (OSError, ValueError, KeyError, RuntimeError):
        return None


def _blocked(packet, findings, advisories, clock, failures, supplied):
    timings = clock.record()
    record = dict(findings=findings, advisories=advisories, input_failures=failures,
                  outputs={}, timings=timings, supplied_geometry=supplied)
    (packet / "findings.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    raise ReviewFindings(findings, advisories, packet, timings, failures, supplied)


def review(build: str, source: Path, *, form: bool = False, fresh=False, reuse_render=None) -> dict:
    """Render and check a saved candidate into a review packet keyed by its bytes and the review
    target. Every Blender run reads a snapshot of the candidate (`_snapshot`), removed when the
    review ends, so the modeller can keep saving the candidate meanwhile; the packet's
    `source.blend` is the snapshot. The result, `findings.json` and the manifest carry the
    seconds each stage took and waited for the GPU (`_Stages.record`). An item build reviews
    through `forge.item_review`."""
    if _item_build(build):
        from . import item_review
        if reuse_render or fresh:
            raise item_review.refuse("entity render options")
        if form:
            raise item_review.refuse("forge review --form")
        return item_review.review(build, source)
    with _review_thread, _Stages() as clock:
        module = entities.load(build)
        spec = module.SPEC
        if source_master(spec.source) is None:
            raise ValueError("review requires one saved .blend: a BlendSource, or variants that "
                             "are scenes of one pinned master")
        config = _config(build, form=True) if form else _config(build)
        root = entities.source_root(module)
        places = _connections(config, spec)
        if not form and any(p.kind == "fluid" for p in places) and COVER_PICTURE not in config["construction_evidence"]:
            raise ReviewFindings([COVER_PICTURE_MISSING])
        candidate, _ = _candidate(source, root)
        with clock.stage("snapshot"):
            snapshot, source_hash = _snapshot(candidate)
        try:
            if form:
                return _review_form(build, spec, config, candidate, snapshot, source_hash, clock)
            # Serialize the packet namespace. A waiter re-enters normal pending-packet
            # validation, never reading a producer's partial files or sharing its errors.
            target = target_identity(build, spec)
            lock = paths.out_dir(spec.id) / "review-locks" / f"{source_hash}-{target}"
            with _single_review(lock):
                if target_identity(build, spec) != target or _config(build) != config:
                    raise ValueError("review inputs changed while waiting")
                return _review(build, spec, config, root, candidate, snapshot, source_hash, clock,
                               fresh=fresh, reuse_render=reuse_render, target=target)
        finally:
            snapshot.unlink(missing_ok=True)


def _review(build: str, spec, config: dict, root: Path, candidate: Path, snapshot: Path,
            source_hash: str, clock: _Stages, *, fresh, reuse_render, target) -> dict:
    family_sources = _family_sources(config)
    state = upgrade_state(read_state(build))
    brief_hash = _brief_identity(config, paths.record_base(build))
    if state.get("failures", 0) and state.get("brief_sha256") != brief_hash:
        raise ValueError("design brief changed after failure; a user-approved reset is required")
    if state.get("failures", 0) >= 6:
        raise ValueError("six failed reviews recorded; stop and revisit the design brief")
    if state.get("last_failed") == {"source": source_hash, "target": target}:
        raise ValueError("unchanged failed source and brief cannot trigger another review")
    packet = paths.out_dir(spec.id) / "review" / hashlib.sha256(
        f"{source_hash}:{target}".encode()).hexdigest()[:20]
    request = _request_identity(build, spec, candidate)
    base_packet = packet
    packet = _attempt(base_packet, reuse=not fresh and request is not None)
    if (packet / "manifest.json").is_file():
        previous = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
        if (previous.get("request_identity") != request or previous.get("target") != target
                or previous.get("source_sha256") != source_hash):
            packet = _attempt(base_packet, reuse=False)
    if packet.exists():
        if (packet / "native-review-request.json").is_file():
            native = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
            if digest(packet / "manifest.json") != native["manifest_sha256"]:
                raise ValueError("pending review packet changed")
            manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
            if native != _expected_native_request(packet, config, manifest):
                raise ValueError("pending native review request differs from canonical packet")
            _validate_packet_images(packet, manifest)
            if target_identity(build, spec) != target:
                raise ValueError("review inputs changed while the cached packet was loading")
            return {"status": "NEEDS_NATIVE_REVIEW", "packet": str(packet),
                    "native_request": native, "failures": state["failures"],
                    "advisories": manifest.get("advisories", []),
                    "critiques": _critiques(packet)}
        if (packet / "manifest.json").is_file():
            raise ValueError("review packet already exists for unchanged source and target")
        raise ValueError("review folder claimed by another attempt")
    count = max(spec.frames_for(name) for name in spec.passes)
    indices = sorted({0, count // 4, count // 2, 3 * count // 4, count - 1,
                      *config.get("review_frames", [])})
    if any(type(i) is not int or not 0 <= i < count for i in indices):
        raise ValueError("review_frames must be valid output frame indices")
    base = paths.record_base(build)
    declaration = _runtime_declaration(config, base)
    runtime_composites = _runtime_outputs(spec, declaration)
    motion = count > 1 or any("loop" in row for row in runtime_composites)
    elements, findings = _technique_plan(config, base)
    # Advisory findings are reported and recorded, and never stop the packet.
    advisories: list[str] = []
    exemplar_rows, missing = _exemplars(build)
    advisories += missing
    brief_path = paths.resolve(base, config["brief"])
    too_long = _brief_length_finding(build, brief_path, state)
    advisories += [line for line in _brief_advisories(brief_path)
                   if not (too_long and line.startswith(f"brief {brief_path.name} is "))]
    if too_long:
        findings.append(too_long)
    quoted, unchecked = _owner_quote_check(
        brief_path, base / OWNER_LOG, _accepted_owner_items(build, brief_path, brief_hash))
    findings += quoted
    advisories += unchecked + _reference_advisories(config)
    if findings:
        packet.mkdir(parents=True)
        _blocked(packet, findings, advisories, clock, [], None)
    with clock.stage("inventory"):
        inventory, supplied = _inventory_diff(build, spec, state, config, snapshot, root,
                                              findings)
    packet.mkdir(parents=True)
    if findings:
        _blocked(packet, findings, advisories, clock, [], supplied)
    with clock.stage("finish-certified"):
        sliding, allowed = _certified_findings(build, snapshot, packet)
    findings += sliding
    advisories += allowed
    if findings:
        _blocked(packet, findings, advisories, clock, [], supplied)
    exemplars = _copy_exemplars(exemplar_rows, packet)
    started_ns = time.time_ns()
    input_failures = []
    try:
        peer_motion = _peer_motion_images(config, base, packet, required=motion)
    except (ValueError, OSError) as exc:
        peer_motion = []
        input_failures.append(str(exc))
    if input_failures:
        _blocked(packet, findings, advisories, clock, input_failures, supplied)
    from . import review_layers
    loop = loop_gif.loop_frames(spec)
    frames = sorted(set(indices).union(loop))
    prior = None
    if reuse_render is not None:
        from .footprint_fill import declaration
        exception = declaration(config, "footprint_south")
        if fresh or not exception or not exception["owner"]:
            raise ValueError("reuse requires a new south-gap declaration and no --fresh")
        prior = review_layers.lookup(reuse_render, packet, build, spec, source_hash, frames, target)
    from . import frame_reuse
    with clock.stage("render"):
        resumed = (None if fresh or prior else
                   frame_reuse.resume(build, spec, source_hash, packet, frames))
        rendered = True if resumed else _render(
            build, spec, snapshot, source_hash, packet, indices, loop=loop,
            **({"reuse": prior["raw"]} if prior else {}))
    origin = None
    if prior and rendered:
        origin = review_layers.confirm(prior, packet, build, spec, source_hash, frames)
    checks = json.loads((packet / "raw" / spec.id / "review-checks.json").read_text(encoding="utf-8"))
    findings += _measured_check_findings(spec, config, checks, source_hash, indices)
    with clock.stage("finish_roles"):
        findings += _finish_role_findings(build, snapshot, packet)
    samples, peers, family, errors, references = {}, [], [], {}, []
    has_references = bool(reference_images(config.get("design_references", [])))
    if rendered:
        input_failures += _evidence_findings(spec, config, packet)
        with clock.stage("tone"):
            findings += _tone_findings(build, spec, packet, indices[0])
        with clock.stage("fill"):
            fill = _fill_findings(build, spec, packet)[0]
            findings += fill
        if fill:
            # Nothing in a variant or runtime board can fix the measured body footprint.
            if (not prior and findings == fill and not input_failures
                    and "footprint_south" not in config and target_identity(build, spec) == target):
                review_layers.publish(packet, build, spec, source_hash, frames, target, fill)
            _blocked(packet, findings, advisories, clock, input_failures, supplied)
        with clock.stage("tree"):
            findings += _tree_findings(build, spec, packet)[0]
        with clock.stage("variants"):
            variants = _render_variants(build, spec, config, snapshot, source_hash, packet,
                                        indices, findings)
        with clock.stage("images"):
            samples, peers, family, errors, references = _packet_images(
                spec, config, packet, indices, input_failures, family_sources, variants, base)
            if _family_fingerprint(_family_sources(config)) != _family_fingerprint(family_sources):
                raise ValueError("accepted family review changed while the packet was rendering")
            if runtime_composites:
                try:
                    _runtime_composite(build, base, packet, snapshot, declaration, runtime_composites)
                    if target_identity(build, spec) != target:
                        raise ValueError("runtime review inputs changed while the composite was prepared")
                except (ValueError, OSError) as exc:
                    input_failures.append(str(exc))
    else:
        findings.append("construction evidence and tone not measured: the review render is "
                        "skipped while a measured check fails")
        errors = dict.fromkeys((*PACKET_IMAGES, loop_gif.NAME), "the review render was skipped")
    with clock.stage("richness"):
        measured, record = _richness(build, spec, config, snapshot, packet, indices[0], findings,
                                     advisories, recorded=candidate)
    parts = {}
    if record is not None:
        advisories += _unnamed_parts(elements, record)
        groups = _part_groups(record, elements)
        focus = _part_focus(config)
        advisories += [f"part_focus {slug} names no part close-up"
                       for slug in sorted(set(focus) - set(groups))]
        if rendered:
            with clock.stage("parts"):
                parts = _part_closeups(build, snapshot, packet, groups, input_failures, errors,
                                       focus)
        else:
            parts = {slug: {**group, "skipped": "the review render was skipped"}
                     for slug, group in groups.items()}
    extra = _extra_images({"runtime_composites": runtime_composites, "peer_motion": peer_motion})
    outputs = _outputs(spec, packet, indices, started_ns, errors, samples, bool(family_sources),
                       parts, extra, has_references)
    input_failures += [f"required review evidence missing or stale: {name}" for name in extra
                       if not outputs[name].get("fresh")]
    if rendered:
        required = ("game.png", "detail.png", *samples.values(),
                    *((REFERENCE_BOARD,) if has_references else ()))
        input_failures += [f"required review evidence missing or stale: {name}" for name in required
                           if name not in errors and not outputs[name].get("fresh")]
    if findings or input_failures:
        timings = clock.record()
        written = {"findings": findings, "input_failures": input_failures,
                   "advisories": advisories, "outputs": outputs, "timings": timings}
        if supplied is not None:
            written["supplied_geometry"] = supplied
        (packet / "findings.json").write_text(
            json.dumps(written, indent=2) + "\n", encoding="utf-8", newline="\n")
        raise ReviewFindings(findings, advisories, packet, timings, input_failures, supplied)
    if (_family_fingerprint(_family_sources(config)) != _family_fingerprint(family_sources)
            or target_identity(build, spec) != target):
        raise ValueError("review inputs changed while the packet was rendering")
    shutil.copyfile(snapshot, packet / "source.blend")
    if sha256(packet / "source.blend") != source_hash:
        raise ValueError("the review snapshot of the candidate changed during rendering")
    runtime_setup = _runtime_render_setup(spec, packet, source_hash)
    shadow_opacity = 1.0
    contents = _content_hashes(packet)
    key = hashlib.sha256(json.dumps({"source": source_hash, "target": target,
                                     "images": contents, "technical": "PASS"},
                                    sort_keys=True).encode()).hexdigest()
    if request is not None and request != _request_identity(build, spec, candidate):
        raise ValueError("render environment changed during review")
    manifest = {"schema": 1, "stage": "full", "build": build, "asset_id": spec.id,
                "request_identity": request,
                "source_sha256": source_hash,
                "candidate": paths.record(paths.record_base(build), candidate),
                "inventory": inventory,
                "target": target, "key": key, "samples": samples, "peers": peers, "family": family,
                "render_setup": {"samples": 128, "shadow_opacity": shadow_opacity,
                                 "runtime": runtime_setup},
                "brief_sha256": brief_hash,
                "brief_decisions": _brief_decisions(
                    paths.resolve(paths.record_base(build), config["brief"])),
                "native_reviewer": _reviewer_selection(config),
                "conditional": {"motion": motion, "connections": bool(_connections(config, spec))},
                "checks": checks,
                "production_pixels": pixel_records(spec, packet / "raw", indices),
                "technical": {"self_contained_source": "PASS", "render": "PASS"},
                "outputs": outputs,
                "advisories": advisories, "richness": measured, "exemplars": exemplars,
                "parts": parts, "content_sha256": contents, "timings": clock.record(),
                "peer_motion": peer_motion, "runtime_composites": runtime_composites}
    if origin:
        manifest["layer_origin"] = origin
    if resumed:
        manifest["resumed_from"] = resumed
    if references:
        manifest["reference_board"] = references
    if supplied is not None:
        manifest["supplied_geometry"] = supplied
    (packet / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8", newline="\n")
    native = _native_request(packet, config, manifest)
    result = {"status": "NEEDS_NATIVE_REVIEW", "packet": str(packet),
              "native_request": native, "failures": state["failures"],
              "advisories": advisories, "critiques": _critiques(packet),
              "timings": clock.record()}
    if supplied is not None:
        result["supplied_geometry"] = supplied
    return result


PREVIEW_INDEX = 0
"""The output frame a preview renders: the base frame the packet's first images show."""


def _review_form(build: str, spec, config: dict, candidate: Path, snapshot: Path,
                 source_hash: str, clock: _Stages) -> dict:
    """Prepare a critique packet before the candidate is ready for finished-model checks."""
    target = target_identity(build, spec, form=True)
    family_sources = _family_sources(config)
    key = hashlib.sha256(f"{source_hash}:{target}".encode()).hexdigest()
    packet = _attempt(paths.out_dir(spec.id) / "review" / key[:20])
    manifest_path = packet / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        request = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
        if request != _expected_native_request(packet, config, manifest):
            raise ValueError("prepared reviewer request differs from canonical review packet")
        _validate_packet_images(packet, manifest)
        if target_identity(build, spec, form=True) != target:
            raise ValueError("form review inputs changed while the cached packet was loading")
    else:
        packet.mkdir(parents=True)
        base = paths.record_base(build)
        started_ns = time.time_ns()
        try:
            with clock.stage("render"):
                blockouts = _blockout_collections(config)
                _render_frames(build, spec, snapshot, source_hash, packet / "raw",
                               [PREVIEW_INDEX],
                               {BLOCKOUT_ENV: json.dumps(blockouts)} if blockouts else None,
                               what="form review render", form=True)
            with clock.stage("images"):
                samples = _images(spec, packet, [PREVIEW_INDEX])
                peers = _context(spec, config, packet)
                _peers_board(spec, config, packet)
                _grid(spec, packet, PREVIEW_INDEX)
                form_images = _form_images(spec, packet, blockouts)
                form_images.extend(_form_proof_reference(config, base, spec, packet))
                has_references = bool(reference_images(config.get("design_references", [])))
                references = (_reference_board(spec, config, base, packet)
                              if has_references else [])
                family = _family(spec, packet, family_sources) if family_sources else []
                exemplar_rows, advisories = _exemplars(build)
                advisories += _brief_advisories(evidence_input(base, config["brief"]))
                exemplars = _copy_exemplars(exemplar_rows, packet)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ReviewFindings([], packet=packet, timings=clock.record(),
                                 input_failures=[str(exc)]) from exc
        from .composite import GAME_TILE_PX
        proof = config["form_proof_parts"]
        failures = []
        with clock.stage("fill"):
            findings, _ = _fill_findings(build, spec, packet)
        with clock.stage("tree"):
            findings += _tree_findings(build, spec, packet)[0]
        brief = evidence_input(base, config["brief"])
        quoted, unchecked = _owner_quote_check(
            brief, base / OWNER_LOG,
            _accepted_owner_items(build, brief, _brief_identity(config, base)))
        findings += quoted
        advisories += unchecked + _reference_advisories(config)
        with clock.stage("parts"):
            parts = _part_closeups(build, snapshot, packet, {
                "form-proof": {"label": "Proof element", "objects": proof, "why": ["form"]},
            }, failures, {})
        if not failures and set(parts["form-proof"]["objects"]) != set(proof):
            failures.append("form proof close-up omitted one or more declared objects")
        outputs = _outputs(spec, packet, [PREVIEW_INDEX], started_ns, {}, samples,
                           bool(family_sources), parts, form_images, has_references)
        required = ["game.png", "detail.png", "context.png", "peers.png", "grid.png",
                    "parts/form-proof.png",
                    *samples.values(), *form_images,
                    *((REFERENCE_BOARD,) if has_references else ())]
        if family_sources:
            required.append("family.png")
        failures += [f"required form evidence missing or stale: {name}" for name in required
                     if not outputs[name].get("fresh")]
        if failures or findings:
            raise ReviewFindings(findings, advisories, packet, clock.record(), failures)
        if _family_fingerprint(_family_sources(config)) != _family_fingerprint(family_sources):
            raise ValueError("accepted family review changed while the form packet was rendering")
        if target_identity(build, spec, form=True) != target:
            raise ValueError("form review inputs changed while the packet was rendering")
        shutil.copyfile(snapshot, packet / "source.blend")
        if sha256(packet / "source.blend") != source_hash:
            raise ValueError("the review snapshot of the candidate changed during rendering")
        manifest = {"schema": 1, "stage": "form", "build": build, "asset_id": spec.id,
                    "source_sha256": source_hash, "candidate": paths.record(base, candidate),
                    "target": target, "key": key, "samples": samples, "peers": peers,
                    "family": family, "brief_decisions": _brief_decisions(
                        evidence_input(base, config["brief"])),
                    "native_reviewer": _reviewer_selection(config),
                    "conditional": {"motion": False, "connections": bool(_connections(config, spec))},
                    "advisories": advisories, "exemplars": exemplars, "parts": parts,
                    "form_images": form_images,
                    "form_proof": {"view": config["form_proof_view"],
                                   "parts": config["form_proof_parts"],
                                   "reference": config["form_proof_reference"],
                                   "reference_region": config["form_proof_reference_region"],
                                   "reference_pixels_per_tile": config["form_proof_reference_scale"],
                                   "comparison_pixels_per_tile": GAME_TILE_PX},
                    "outputs": outputs,
                    "content_sha256": _content_hashes(packet), "timings": clock.record()}
        if references:
            manifest["reference_board"] = references
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8", newline="\n")
        request = _native_request(packet, config, manifest)
    return {"status": "NEEDS_FORM_CRITIQUE", "packet": str(packet), "native_request": request,
            "advisories": manifest["advisories"], "critiques": _critiques(packet),
            "timings": clock.record()}


def _preview_scope(spec, facings, frames, passes):
    if facings is frames is passes is None:
        return None

    def select(value, choices, label):
        if value is None:
            return list(choices)
        values = list(dict.fromkeys(s.strip() for s in value.split(",")))
        if any(not s or s not in choices for s in values):
            raise ValueError(f"invalid preview {label}: {value}. Choose from {choices}")
        return values

    views = [v.factorio_key or v.name for v in resolve(spec.views, spec.directions)]
    indices = [int(i) for i in select(frames, [str(i) for i in range(spec.max_frames)], "frames")] \
        if frames is not None else [PREVIEW_INDEX]
    return dict(facings=select(facings, views, "facings"), frames=indices,
                passes=select(passes, spec.passes, "passes"))


def _preview_layers(spec, folder, scope, source_hash):
    """Separate game-size layers. Never substitute an incomplete board for a checkpoint."""
    from .contract import geometry
    images, absent = {}, []
    directions = output_names(spec.views, spec.directions) or (None,)
    for view, direction in zip(resolve(spec.views, spec.directions), directions, strict=True):
        name = view.factorio_key or view.name
        if name not in scope["facings"]:
            continue
        for layer in scope["passes"]:
            root = folder / "raw" / spec.id / (direction or "") / layer
            if (root / ".absent").is_file():
                absent.append(f"{name}/{layer}")
                continue
            scale = geometry(spec, layer, direction).scale
            for i in sorted({f % spec.frames_for(layer) for f in scope["frames"]}):
                dest = folder / f"{name}-{layer}-{i:04d}.png"
                with Image.open(root / f"{i:04d}.png") as image:
                    size = tuple(max(1, round(d * scale)) for d in image.size)
                    image.resize(size, Image.Resampling.LANCZOS).save(dest)
                images[dest.name] = str(dest)
    record = dict(status="PREVIEW_ONLY", scope=scope, samples=128, source_sha256=source_hash,
                  folder=str(folder), images=images, absent=absent, composite=False)
    (folder / "preview.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    return record


def preview(build: str, source: Path, *, facings=None, frames=None, passes=None) -> dict:
    """A quick look at a saved candidate for a small tweak: one headless render of output frame
    0 of every shipping view and direction, without the review's checks, evidence, loop frames,
    variants, part close-ups, richness scene pass or finish-role, tone and evidence findings.
    A preview of every view also names each moving part whose finish would slide
    (`_certified_findings`) in `findings`, which a review refuses.

    It writes the game-size images and a registered base grid for each ground view to
    `preview/<hash>/` in the build's output folder, keyed by the candidate's bytes. It measures the
    straight-outline share of the resting frame, the base with any mechanism over it, beside the
    vanilla peers' (`richness.outline_row`, image-only), and runs the footprint-fill and tree-shape
    gates on its frames (`_fill_findings`, `_tree_findings`): the result carries their records as
    `footprint_fill` and `tree_shape`, and each failure adds a `findings` line. It is not a packet:
    no manifest or native request, nothing `--critique` or `--accept-owner` can bind, and no review
    state is read or written. Blender reads a snapshot of the candidate, as a review does.

    With `review.json` `supplied_geometry`, it first runs the review's supplied geometry check
    (`_supplied_check`): the result gains its `supplied_geometry` record and `findings`."""
    if _item_build(build):
        from . import item_review
        raise item_review.refuse("forge review --preview")
    with _review_thread, _Stages() as clock:
        module = entities.load(build)
        spec = module.SPEC
        if source_master(spec.source) is None:
            raise ValueError("preview requires one saved .blend source")
        scope = _preview_scope(spec, facings, frames, passes)
        declared = supplied_geometry(paths.record_base(build), _preview_config(build))
        candidate, _ = _candidate(source, entities.source_root(module))
        with clock.stage("snapshot"):
            snapshot, source_hash = _snapshot(candidate)
        folder = paths.out_dir(spec.id) / "preview" / source_hash[:20].lower()
        supplied = None
        try:
            if declared is not None:
                with clock.stage("inventory"):
                    supplied = _supplied_check(declared, *_object_inventory(
                        [], (declared["file"], snapshot))["objects"])
            folder = _attempt(folder, reuse=False)
            folder.mkdir(parents=True)
            sliding = []
            if not scope:
                with clock.stage("finish-certified"):
                    sliding, _ = _certified_findings(build, snapshot, folder)
            with clock.stage("render"):
                _render_frames(build, spec, snapshot, source_hash, folder / "raw",
                               scope["frames"] if scope else [PREVIEW_INDEX], what="preview render",
                               **({"scope": scope} if scope else {}))
            if scope:
                result = _preview_layers(spec, folder, scope, source_hash)
                result["supplied_geometry"] = supplied
                result["timings"] = clock.record()
                if supplied and supplied.get("findings"):
                    result["findings"] = supplied["findings"]
                return result
        finally:
            snapshot.unlink(missing_ok=True)
        with clock.stage("images"):
            samples = _images(spec, folder, [PREVIEW_INDEX])
            images = {name: str(folder / name) for name in ("game.png", "states.png", "detail.png")
                      if (folder / name).is_file()}
            if "base" in spec.passes and not spec.flying:
                directions = output_names(spec.views, spec.directions) or (None,)
                for view, direction in zip(resolve(spec.views, spec.directions), directions, strict=True):
                    name = f"grid-{direction}.png" if direction else "grid.png"
                    images[name] = str(_write_grid(spec, folder, PREVIEW_INDEX, direction,
                                                   view.yaw_deg, name, base_only=True))
        with clock.stage("outline"):
            outline = _outline(spec, _preview_peers(build), folder)
        with clock.stage("fill"):
            fill_findings, fill = _fill_findings(build, spec, folder)
        with clock.stage("tree"):
            tree_findings, tree = _tree_findings(build, spec, folder)
        result = {"status": "PREVIEW", "build": build,
                  "candidate": paths.record(paths.record_base(build), candidate),
                  "source_sha256": source_hash, "folder": str(folder), "images": images,
                  "samples": {key: str(folder / path) for key, path in samples.items()},
                  "outline": outline, "footprint_fill": fill, "tree_shape": tree,
                  "timings": clock.record()}
        if supplied is not None:
            result["supplied_geometry"] = supplied
            result["findings"] = supplied["findings"]
        if sliding or fill_findings or tree_findings:
            result["findings"] = [*result.get("findings", []), *sliding, *fill_findings,
                                  *tree_findings]
        return result


def _preview_config(build: str) -> dict:
    """`review.json`, read without validating it, which only a review needs; empty when the
    build has none or it is not a JSON object."""
    try:
        data = json.loads(config_path(build).read_text(encoding="utf-8"))
    except (OSError, ValueError, LookupError):
        return {}
    return data if isinstance(data, dict) else {}


def _preview_peers(build: str) -> list[dict]:
    """`review.json` `vanilla_peers`, read without validating the rest of the file."""
    peers = _preview_config(build).get("vanilla_peers", [])
    return peers if isinstance(peers, list) else []


def _outline(spec, peers: list[dict], folder: Path) -> dict:
    """The straight-outline share of the first view's resting frame (`sheet.resting_frame`) and
    of each vanilla peer (`richness.outline_row`), with the frame it measured and any peer it
    could not."""
    directions = output_names(spec.views, spec.directions)
    raw = folder / "raw" / spec.id
    image = resting_frame(raw / directions[0] if directions else raw, PREVIEW_INDEX,
                          "mechanism" in spec.passes)
    measured = richness.frame_rows(image, spec.projection.ppt) if image.is_file() else None
    found, gaps, partial = richness.peer_rows(peers, richness.factorio_data_or_none())
    row = richness.outline_row(measured, found,
                               None if measured else "no rendered base frame to measure")
    row["frame"] = image.relative_to(folder).as_posix()
    if gaps:
        row["peers_missing"] = gaps
    if partial:
        row["peers_partial"] = partial
    return row


def _item_build(build: str) -> bool:
    """Whether `build` declares only `ITEM`, so it reviews through `forge.item_review`."""
    from .item import item_only
    return item_only(entities.load(build))


def pixel_records(spec, out: Path, indices) -> dict:
    """Pixel digests of the frames the review render drew: the packet's
    output indices folded onto each pass's own length."""
    records = {}
    directory = out / spec.id
    for direction in output_names(spec.views, spec.directions) or (None,):
        root = directory / direction if direction else directory
        for name in spec.passes:
            branch = root / name
            if (branch / ".absent").is_file():
                if name in ("base", "shadow"):
                    raise ValueError(f"required shipping pass absent: {direction}/{name}")
                records[(branch / ".absent").relative_to(directory).as_posix()] = {"absent": True}
                continue
            count = spec.frames_for(name)
            for index in sorted({i % count for i in indices}):
                path = branch / f"{index:04d}.png"
                with Image.open(path) as image:
                    records[path.relative_to(directory).as_posix()] = {
                        "size": list(image.size), "mode": image.mode,
                        "sha256": hashlib.sha256(image.tobytes()).hexdigest()}
    if not records:
        raise ValueError("no production pixels in review packet")
    return records


def _latest_packet(review_root: Path, build: str, stage: str = "full") -> Path:
    """The newest prepared packet of `build`: a manifest with its native request beside it."""
    prepared = [p for p in review_root.iterdir() if (p / "manifest.json").is_file()
                and (p / "native-review-request.json").is_file()] if review_root.is_dir() else []
    def matches(packet: Path) -> bool:
        manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
        return manifest.get("build") == build and manifest.get("stage", "full") == stage

    prepared = [p for p in prepared if matches(p)]
    if not prepared:
        raise ValueError(f"no prepared review packet for {build}; run forge review {build} "
                         f"--source <candidate.blend>{' --form' if stage == 'form' else ''} first")
    return max(prepared, key=lambda p: (p / "manifest.json").stat().st_mtime_ns)

"""Render, independently review, and promote a saved Forge candidate."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import importlib
from io import BytesIO
import json
from math import acos, ceil, cos, degrees, radians, sin
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw

from .bl import gpu_queue
from .composite import frame
from .contract import DIRECTION_YAW
from . import entities, loop_gif, paths, richness, style
from .gates import blender
from .review_gate import (ROOT, compositor_inputs, compositor_script, config_path, digest,
                          evidence_input, family_review_source, read_state, save_state,
                          supplied_geometry, target_identity, vanilla_animation_input)
from .sources import blend_sources, master as source_master, sha256
from .views import output_names, resolve
from .construction import validate_declaration
from . import connections

BLENDER = Path(blender())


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
            "such as building, flora or vessel (build-contract.md, Review declaration)"])
    if "shadow_opacity" in data:
        raise ValueError("review.json shadow_opacity is retired: shadows pack opaque and the engine "
                         "sets their strength (skills/forge/references/compositing.md)")
    base = paths.record_base(build)
    for name in (data["brief"], *data.get("design_references", [])):
        evidence_input(base, name)
    _reviewer_selection(data)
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
                or not all(_text(name) and Path(name).suffix.lower() in (".png", ".gif")
                           for name in images)):
            raise ValueError("vanilla peer animation needs PNG poses, a GIF loop, or a reason "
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
open(request['out'], 'w', encoding='utf-8').write(json.dumps({'names': rows, 'objects': objects}))
"""


def _object_inventory(files: list[Path], fingerprint: tuple[Path, Path] | None = None) -> dict:
    """One Blender run. `names` lists the object names saved in each of `files`, read as library
    data without opening the file, so no scene state or script in it runs. `objects` holds, for
    each `.blend` of `fingerprint`, every object's fingerprint by name (`forge.bl.supplied`),
    read by opening it with its scripts left off; None without `fingerprint`."""
    if not BLENDER.is_file():
        raise RuntimeError(f"Blender not found: {BLENDER}")
    with tempfile.TemporaryDirectory() as scratch:
        out, request = Path(scratch) / "inventory.json", Path(scratch) / "request.json"
        request.write_text(json.dumps({
            "out": str(out), "root": str(ROOT), "names": [str(f) for f in files],
            "fingerprint": [str(f) for f in fingerprint] if fingerprint else None}),
            encoding="utf-8")
        argv = [str(BLENDER), "-b", "--factory-startup", "--python-exit-code", "1",
                "--python-expr", INVENTORY_SCRIPT, "--", str(request)]
        result = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", check=False)
        if result.returncode or not out.is_file():
            raise RuntimeError("object inventory failed: " + (result.stderr or result.stdout)[-1200:])
        return json.loads(out.read_text(encoding="utf-8"))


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
    if declared is not None:
        record = _supplied_check(declared, *seen["objects"])
        findings += record["findings"]
    return inventory, record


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
        self.log.unlink(missing_ok=True)

    def _waited(self) -> float:
        return gpu_queue.waited(self.log) if self.log is not None else 0.0

    @contextmanager
    def stage(self, name: str):
        started, waited = time.monotonic(), self._waited()
        try:
            yield
        finally:
            self.seconds[name] = round(self.seconds.get(name, 0.0)
                                       + time.monotonic() - started, 2)
            wait = self._waited() - waited
            if wait > 0:
                self.gpu_wait[name] = round(self.gpu_wait.get(name, 0.0) + wait, 2)

    def record(self) -> dict:
        """`{"total", "stages", "gpu_wait": {"total", "stages"}}`, in seconds."""
        return {"total": round(time.monotonic() - self.started, 2), "stages": dict(self.seconds),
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


def _brief_decisions(path: Path) -> dict[str, list[str]]:
    """Each list item of the brief under the source its tag names (`briefs.md`). An untagged item
    is unknown, never owner authority."""
    items: list[str] = []
    fenced = continued = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith("```"):
            fenced, continued = not fenced, False
            continue
        if fenced:
            continue
        item = _ITEM.match(line)
        if item:
            items.append(item.group(1).strip())
            continued = True
        elif continued and line.strip() and line[:1].isspace():
            items[-1] += " " + line.strip()
        else:
            continued = False
    decisions: dict[str, list[str]] = {"owner": [], "project": [], "agent": [], "unknown": []}
    for item in items:
        tag = _DECISION_TAG.search(item)
        source = tag.group(1).split()[0].rstrip(":") if tag else "unknown"
        decisions[source].append(item)
    return decisions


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
                      "each element will be built (skills/forge/references/briefs.md)"]
    header = [cell.casefold() for cell in table[0]] if table else []
    if "finish" not in header:
        return None, [f"{brief} technique plan has no table with a Finish column, so no part "
                      "states the profile, material, wear and detail it carries from its first "
                      "build (skills/forge/references/briefs.md)"]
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
    the record. Its rows advise; each plain part that `review.json` `plain_parts` does not waive
    is a finding, and so is a measurement that fails, since the plain parts went unmeasured. Each
    material without a library look that `review.json` `local_materials` does not waive is a
    finding when the build's style requires its material library and an advisory otherwise
    (`richness.library_findings`). `recorded` is the source the record names when `candidate`
    is a review snapshot of it."""
    directions = output_names(spec.views, spec.directions)
    raw = packet / "raw" / spec.id
    frame = (raw / directions[0] if directions else raw) / "base" / f"{index:04d}.png"
    try:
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
    except Exception as exc:  # the plain-part check did not run, so it cannot pass
        findings.append(f"richness and plain parts not measured: {type(exc).__name__}: {exc}")
        return None, None
    findings += blocking
    advisories += notes
    return ({"file": richness.NAME, "sha256": digest(packet / richness.NAME),
             "rows": richness.manifest_entry(record)}, record)


CRITIQUE_STAGES = ("form", "full")
CRITIQUE_VERDICTS = ("present", "approve with fixes", "revise", "input failure")
CRITIQUE_EFFORT = ("small", "moderate", "large")
NO_CRITIQUE = "no critique recorded"


def _critique_name(stage: str) -> str:
    return f"critique-{stage}.json"


def _validate_critique(data, packet: Path | None = None, prepared: dict | None = None,
                       manifest: dict | None = None) -> dict:
    """An independent critique as `asset-release-gate.md` § Critique loop reports it."""
    keys = {"stage", "verdict", "findings", "input_failures", "reviewer"}
    if not isinstance(data, dict) or set(data) != keys:
        raise ValueError(f"a critique has exactly {sorted(keys)}")
    if data["stage"] not in CRITIQUE_STAGES:
        raise ValueError(f"critique stage must be one of {list(CRITIQUE_STAGES)}")
    if data["verdict"] not in CRITIQUE_VERDICTS:
        raise ValueError(f"critique verdict must be one of {list(CRITIQUE_VERDICTS)}")
    if not _text(data["reviewer"]):
        raise ValueError("critique reviewer must name who critiqued")
    if not isinstance(data["findings"], list):
        raise ValueError("critique findings must be a list")
    if not isinstance(data["input_failures"], list) or not all(map(_text, data["input_failures"])):
        raise ValueError("critique input_failures must list missing evidence as text")
    if bool(data["input_failures"]) != (data["verdict"] == "input failure"):
        raise ValueError("critique input failures require the input failure verdict")
    for row in data["findings"]:
        region = row.get("region") if isinstance(row, dict) else None
        if (not isinstance(row, dict) or set(row) != {"tier", "image", "region", "text",
                                                      "effort", "owner_approval_required",
                                                      "owner_approval_reason"}
                or row["tier"] not in (1, 2, 3) or type(row["tier"]) is not int
                or not all(_text(row[k]) for k in ("image", "text", "owner_approval_reason"))
                or row["effort"] not in CRITIQUE_EFFORT
                or type(row["owner_approval_required"]) is not bool
                or not ((isinstance(region, str) and region.strip())
                        or (isinstance(region, list) and len(region) == 4
                            and all(type(v) is int for v in region)))):
            raise ValueError("each critique finding has tier 1, 2 or 3, an image, a region "
                             "(text or [left, top, right, bottom]), text, effort "
                             "(small, moderate or large), an owner approval boolean and reason")
        if packet is not None and prepared is not None:
            supplied = {Path(name).resolve() for name in prepared.get("images", [])}
            supplied.update(Path(row["image"]).resolve() for row in prepared.get("exemplars", [])
                            if isinstance(row, dict) and isinstance(row.get("image"), str))
            image_path = (packet / row["image"]).resolve()
            if (Path(row["image"]).is_absolute() or not paths.within(image_path, packet)
                    or image_path not in supplied or not image_path.is_file()
                    or manifest is None or row["image"] not in manifest.get("content_sha256", {})
                    or digest(image_path) != manifest["content_sha256"][row["image"]]):
                raise ValueError(f"critique finding names an image outside the prepared request: {row['image']}")
            if isinstance(region, list):
                try:
                    with Image.open(image_path) as image:
                        width, height = image.size
                except OSError as exc:
                    raise ValueError(f"critique region image is unreadable: {row['image']}") from exc
                left, top, right, bottom = region
                if not (0 <= left < right <= width and 0 <= top < bottom <= height):
                    raise ValueError(f"critique region lies outside {row['image']} ({width}x{height})")
    if data["verdict"] in ("present", "approve with fixes") and any(
            row["tier"] == 1 for row in data["findings"]):
        raise ValueError("an open tier 1 finding makes the critique verdict revise")
    return data


def critiques(packet: Path) -> dict:
    """Which critiques are recorded for this packet's current manifest: per stage its verdict,
    finding counts by tier and reviewer, or `NO_CRITIQUE`."""
    manifest_path = packet / "manifest.json"
    current = digest(manifest_path) if manifest_path.is_file() else None
    out = {}
    for stage in CRITIQUE_STAGES:
        path = packet / _critique_name(stage)
        record = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        if not record or record.get("manifest_sha256") != current:
            out[stage] = NO_CRITIQUE
            continue
        tiers = [row["tier"] for row in record["findings"]]
        out[stage] = {"verdict": record["verdict"], "reviewer": record["reviewer"],
                      "findings": {f"tier_{t}": tiers.count(t) for t in (1, 2, 3)},
                      "recorded_at": record["recorded_at"]}
    return out


def critique_review(build: str, critique_path: Path, packet: Path | None = None,
                    when: str | None = None) -> dict:
    """Bind an independent critique to a prepared review packet, the latest by default, and
    store it there as `critique-<stage>.json`. The critique is advice: it grants no acceptance
    and blocks none. It refuses a packet whose manifest, candidate bytes or evidence changed
    after it was prepared, as a native capture does."""
    import datetime
    if _item_build(build):
        from . import item_review
        return item_review.critique_review(build, critique_path, packet, when)
    spec = entities.load(build).SPEC
    review_root = (paths.out_dir(spec.id) / "review").resolve()
    # An explicit folder is refused before the critique is read: a preview or other folder outside
    # the review root never holds a packet a critique can bind to.
    packet = Path(packet).resolve() if packet else None
    if packet is not None and not paths.within(packet, review_root):
        raise ValueError(f"review packet must be inside {review_root}")
    raw_critique = json.loads(Path(critique_path).read_text(encoding="utf-8"))
    if not isinstance(raw_critique, dict) or raw_critique.get("stage") not in CRITIQUE_STAGES:
        raise ValueError(f"critique stage must be one of {list(CRITIQUE_STAGES)}")
    critique = _validate_critique(raw_critique)
    packet = packet or _latest_packet(review_root, build, critique["stage"])
    if not (packet / "manifest.json").is_file() or not (packet / "native-review-request.json").is_file():
        raise ValueError(f"no prepared review packet at {packet}")
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    if manifest.get("build") != build:
        raise ValueError("review packet belongs to another build")
    if manifest.get("stage", "full") != critique["stage"]:
        raise ValueError("critique stage differs from the packet stage")
    form = critique["stage"] == "form"
    config = _config(build, form=True) if form else _config(build)
    target = target_identity(build, spec, form=True) if form else target_identity(build, spec)
    if manifest.get("target") != target:
        raise ValueError("review target changed since the packet was prepared; run forge review again")
    if prepared != _expected_native_request(packet, config, manifest):
        raise ValueError("prepared reviewer request differs from canonical review packet")
    critique = _validate_critique(raw_critique, packet, prepared, manifest)
    if prepared.get("manifest_sha256") != digest(packet / "manifest.json"):
        raise ValueError("prepared review manifest changed")
    if sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review packet source changed")
    _validate_packet_images(packet, manifest)
    when = when or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    record = {"schema": 2, **critique, "build": build, "review_key": manifest["key"],
              "manifest_sha256": digest(packet / "manifest.json"),
              "source_sha256": manifest["source_sha256"],
              "critique_sha256": digest(Path(critique_path)), "recorded_at": when}
    (packet / _critique_name(critique["stage"])).write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
    return {"recorded": critique["stage"], "verdict": critique["verdict"], "packet": str(packet),
            "critiques": critiques(packet)}


def _render(build: str, spec, source: Path, source_hash: str, packet: Path, indices: list[int],
            loop: list[int] = ()) -> bool:
    """Run the review render: the review frames and the `loop` frames `loop.gif` plays. False
    when a measured check failed, so Blender wrote its results and skipped evidence capture
    and rendering."""
    if not BLENDER.is_file():
        raise RuntimeError(f"Blender not found: {BLENDER}")
    raw = packet / "raw"
    argv = [str(BLENDER), "-b", "--python-exit-code", "1", "-P", str(ROOT / "run.py"),
            "--", "--build", build, "--stage", "review-render", "--samples", "128",
            "--out", str(raw), "--review-source", str(source),
            "--review-sha256", source_hash, "--review-frames", ",".join(map(str, indices)),
            "--loop-frames", ",".join(map(str, loop))]
    if output_names(spec.views, spec.directions):
        argv.append("--directions")
    result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
    (packet / "blender.log").write_text(result.stdout + result.stderr,
                                         encoding="utf-8", newline="\n")
    if result.returncode:
        checks = raw / spec.id / "review-checks.json"
        if checks.is_file() and json.loads(checks.read_text(encoding="utf-8")).get("render_skipped"):
            return False
        raise RuntimeError("review render failed: " + (result.stderr or result.stdout)[-1200:])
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
                   what: str = "review render", *, form: bool = False) -> Path:
    """Render frames `indices` of every shipping view and direction of `source` into `raw`, with
    no checks, evidence or loop frames (`run.py --review-render-only`), the build loaded under
    `env`, and log Blender's output beside `raw`."""
    if not BLENDER.is_file():
        raise RuntimeError(f"Blender not found: {BLENDER}")
    argv = [str(BLENDER), "-b", "--python-exit-code", "1", "-P", str(ROOT / "run.py"),
            "--", "--build", build, "--stage", "review-render", "--samples", "128",
            "--out", str(raw), "--review-source", str(source),
            "--review-sha256", source_hash, "--review-frames", ",".join(map(str, indices)),
            "--review-render-only"]
    if output_names(spec.views, spec.directions):
        argv.append("--directions")
    if form:
        argv.append("--review-form")
    result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False,
                            env={**os.environ, **(env or {})})
    raw.parent.mkdir(parents=True, exist_ok=True)
    (raw.parent / "blender.log").write_text(result.stdout + result.stderr,
                                            encoding="utf-8", newline="\n")
    if result.returncode:
        raise RuntimeError(f"{what} failed: " + (result.stderr or result.stdout)[-1200:])
    return raw


def _render_variants(build: str, spec, config: dict, source: Path, source_hash: str,
                     packet: Path, indices: list[int], findings: list[str]) -> list[str]:
    """Render each `review.json` `review_variants` row and return the names rendered. One that
    fails is a finding naming it."""
    done = []
    for name, env in _review_variants(config).items():
        try:
            _render_variant(build, spec, source, source_hash, packet, indices, name, env)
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
    seams, joints and part gaps at the density they are drawn at (asset-release-gate.md § Review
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
    the candidate's shared parts and materials against (asset-release-gate.md § Critique loop).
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
    from .composite import GROUND

    def opaque(data: bytes) -> Image.Image:
        with Image.open(BytesIO(data)) as image:
            image = image.convert("RGBA")
        return image.crop(image.getchannel("A").getbbox() or (0, 0, *image.size))

    columns = [(f"{spec.id} candidate", (packet / "game.png").read_bytes(),
                (packet / "detail.png").read_bytes())]
    columns += [(f"{row['build']} accepted", row["image_bytes"]["game"],
                 row["image_bytes"]["detail"]) for row in sources]
    cells = [[opaque(game), opaque(detail)] for _, game, detail in columns]
    pad, label = 10, 20
    widths = _slot_widths([name for name, _, _ in columns],
                          [max(image.width for image in cell) for cell in cells])
    heights = [max(cell[r].height for cell in cells) for r in (0, 1)]
    sheet = Image.new("RGB", (sum(widths) + pad * (len(cells) + 1),
                              label + sum(heights) + pad * 2), GROUND)
    draw = ImageDraw.Draw(sheet)
    x = pad
    for (name, _, _), cell, width in zip(columns, cells, widths):
        draw.text((x + 3, 4), name, fill="white")
        y = label
        for image, height in zip(cell, heights):
            sheet.paste(image, (x + (width - image.width) // 2, y + height - image.height), image)
            y += height + pad
        x += width + pad
    sheet.save(packet / "family.png")
    return [{"build": row["build"], "review_key": row["review_key"],
             "game_sha256": row["image_sha256"]["game"],
             "detail_sha256": row["image_sha256"]["detail"]}
            for row in sources]


def _grid(spec, packet: Path, index: int) -> None:
    """Write the registered composite of the first review frame."""
    direction = next(iter(output_names(spec.views, spec.directions)), None)
    view = resolve(spec.views, spec.directions)[0]
    _write_grid(spec, packet, index, direction, view.yaw_deg, "grid.png")


def _write_grid(spec, packet: Path, index: int, direction: str | None,
                yaw: float, name: str, *, base_only: bool = False) -> Path:
    """Draw the nominal footprint round the sprite's registered entity origin."""
    from .composite import GAME_TILE_PX, _frame_with_origin, on_game_grid, to_screen_at
    from .review import draw_grid
    from .views import effective_footprint

    subject, origin = _frame_with_origin(spec, packet / "raw", index, direction,
                                         include_shadow=not base_only, include_working=not base_only)
    ppt = spec.projection.ppt
    if base_only:
        subject, origin = to_screen_at(subject, origin, GAME_TILE_PX / ppt)
        ppt = GAME_TILE_PX
    footprint = effective_footprint(spec.tiles, yaw)
    ground, (ox, oy) = on_game_grid(subject, origin, footprint, ppt)
    transform = {"origin_px": [ox, oy], "x_tile_px": [ppt, 0.0], "y_tile_px": [0.0, -ppt]}
    path = packet / name
    draw_grid(ground, transform, footprint).convert("RGB").save(path)
    return path


def _form_images(spec, packet: Path) -> list[str]:
    """Annotate clay and render body-only silhouettes at game scale for each shipping view."""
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
        if "base" in spec.passes and not spec.flying:
            grid = f"form/{name}/base-grid.png"
            _write_grid(spec, packet, PREVIEW_INDEX, direction, view.yaw_deg, grid, base_only=True)
            paths_out.append(grid)
    return paths_out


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
    factor = GAME_TILE_PX / spec.projection.ppt
    proof = proof.resize((max(1, round(proof.width * factor)),
                          max(1, round(proof.height * factor))), Image.Resampling.LANCZOS)
    proof = proof.crop(proof.getchannel("A").getbbox())
    proof_name = f"form/{view_name}/proof-game.png"
    proof.save(packet / proof_name)
    region = config["form_proof_reference_region"]
    with Image.open(reference) as image:
        width, height = image.size
        if region[2] > width or region[3] > height:
            raise ValueError(f"form proof reference region lies outside {name} ({width}x{height})")
        target = image.convert("RGBA").crop(tuple(region))
    factor = GAME_TILE_PX / config["form_proof_reference_scale"]
    target = target.resize((max(1, round(target.width * factor)),
                            max(1, round(target.height * factor))), Image.Resampling.LANCZOS)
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
    """`working.png`: every rendered review frame of each direction at render size, composited
    with its working layers, and beneath it the glow pass alone on black when there is one. Each
    rendered `review_variants` row follows under its name, the same frames at game size."""
    from .composite import GAME_TILE_PX, GROUND

    sections = [_contact(_working_rows(spec, packet / "raw", indices))]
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
                 "working.png", "family.png")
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
    expected = {".png": "PNG", ".gif": "GIF"}[path.suffix.lower()]
    with Image.open(path) as image:
        if image.format != expected or (expected == "GIF" and image.n_frames < 2):
            raise ValueError(f"expected a {expected} review image with the declared motion: {path}")
        image.verify()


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
                   sources: list[dict], variants: list[str] = ()
                   ) -> tuple[dict, list[dict], list[dict], dict]:
    """Write every review image from the packet's fresh render, whether or not a finding stops
    the review, so a critic always has the boards and working frames. A required image that
    cannot be written is an input failure."""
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
    if _working_reason(spec) is None:
        attempt(("working.png",), lambda: _working(spec, packet, indices, variants))
    if loop_gif.loop_frames(spec):
        attempt((loop_gif.NAME,), lambda: loop_gif.write(spec, packet / "raw", packet / loop_gif.NAME))
    return samples, peers, family, errors


def _outputs(spec, packet: Path, indices: list[int], started_ns: int,
             errors: dict[str, str], samples: dict, family: bool,
             parts: dict | None = None, extra: list[str] = ()) -> dict:
    """Each packet output a critic reads: its sha256 and whether this run wrote it, or why it is
    missing or skipped."""
    directions = output_names(spec.views, spec.directions) or (None,)
    parts = parts or {}
    skipped = {"working.png": _working_reason(spec),
               "family.png": None if family else "review.json names no family",
               loop_gif.NAME: None if loop_gif.loop_frames(spec) else "every pass has one frame",
               "states.png": None if len(directions) * len(indices) > 1 else "one review frame",
               **{f"parts/{slug}.png": row["skipped"] for slug, row in parts.items()
                  if "skipped" in row}}
    record = {}
    for name in (*PACKET_IMAGES, loop_gif.NAME, *samples.values(), TONE_REPORT, *extra,
                 *(f"parts/{slug}.png" for slug in parts)):
        path = packet / name
        if skipped.get(name):
            record[name] = {"skipped": skipped[name]}
        elif path.is_file():
            mtime = path.stat().st_mtime_ns
            record[name] = {"sha256": digest(path), "mtime_ns": mtime, "fresh": mtime >= started_ns}
        else:
            record[name] = {"missing": errors.get(name)
                            or ("the tone gate does not apply or did not run" if name == TONE_REPORT
                                else "not written")}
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
               "gate_reference": str(ROOT / "skills/forge/references/asset-release-gate.md")}
    if "family" in manifest:
        request["manifest"]["family"] = manifest["family"]
    for field in ("stage", "runtime_composites", "peer_motion", "form_images", "form_proof"):
        if field in manifest:
            request["manifest"][field] = manifest[field]
    if "brief_decisions" in manifest:
        request["brief_decisions"] = manifest["brief_decisions"]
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
    if loop_gif.NAME in manifest.get("content_sha256", {}):
        request["images"].append(str(packet / loop_gif.NAME))
    return request


def _content_hashes(packet: Path) -> dict[str, str]:
    return {path.relative_to(packet).as_posix(): digest(path) for pattern in ("*.png", "*.gif")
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
    '"hosts": {"<fluid place key>": "<host vessel object>"}} (build-contract.md)')
CONNECTIONS_RETIRED = (
    'review.json connections_required is retired: replace it with "connections", the prototype\'s '
    'connections with rotatable and hosts, or [] for a build with none (build-contract.md)')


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


def _measured_check_findings(spec, config: dict, checks: dict, source_hash: str,
                             indices: list[int]) -> list[str]:
    """The modeller's measured proof stays separate from the visual verdict. A build with a
    declared fluid place needs the body check (`connections`) in the view that draws the
    north-facing entity."""
    if checks.get("source_sha256") != source_hash:
        raise ValueError("measured checks do not match candidate bytes")
    findings = []
    views = resolve(spec.views, spec.directions)
    fluid = any(r.kind == "fluid" for r in connections.from_review(spec, config.get("connections", [])))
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
    argv = [str(BLENDER), "-b", "--python-exit-code", "1", "-P",
            str(ROOT / "scripts" / "finish_roles.py"), "--", "--build", build,
            "--source", str(candidate), "--json", str(packet / "finish-roles.json")]
    result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, check=False)
    if not result.returncode:
        return []
    detail = _failed_lines(result.stdout) or [(result.stderr or result.stdout)[-600:].strip()]
    return [f"finish roles: {line}" for line in detail]


TONE_REPORT = "tone.json"
"""The packet's tone record: each review base frame's full report and its advisory misses."""


def _tone_findings(build: str, spec, packet: Path, index: int) -> list[str]:
    """The run's blocking tone gate on each review base frame, so a judged tonal miss surfaces
    before the owner is asked to accept rather than after promotion. Every report, advisory
    misses included, goes in the packet's `TONE_REPORT`; an advisory miss is not a finding."""
    from . import gates
    gate = next(g for g in gates.GATES if g.key == "tone")
    if gate.inapplicable(gates.classes_of(build)):
        return []
    findings = []
    record = {}
    for direction in output_names(spec.views, spec.directions) or (None,):
        raw = packet / "raw" / spec.id
        image = (raw / direction if direction else raw) / "base" / f"{index:04d}.png"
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


def review(build: str, source: Path, *, form: bool = False) -> dict:
    """Render and check a saved candidate into a review packet keyed by its bytes and the review
    target. Every Blender run reads a snapshot of the candidate (`_snapshot`), removed when the
    review ends, so the modeller can keep saving the candidate meanwhile; the packet's
    `source.blend` is the snapshot. The result, `findings.json` and the manifest carry the
    seconds each stage took and waited for the GPU (`_Stages.record`). An item build reviews
    through `forge.item_review`."""
    if _item_build(build):
        from . import item_review
        if form:
            raise item_review.refuse("forge review --form")
        return item_review.review(build, source)
    with _Stages() as clock:
        module = entities.load(build)
        spec = module.SPEC
        if source_master(spec.source) is None:
            raise ValueError("review requires one saved .blend: a BlendSource, or variants that "
                             "are scenes of one pinned master")
        config = _config(build, form=True) if form else _config(build)
        root = entities.source_root(module)
        _connections(config, spec)
        candidate, _ = _candidate(source, root)
        with clock.stage("snapshot"):
            snapshot, source_hash = _snapshot(candidate)
        try:
            if form:
                return _review_form(build, spec, config, candidate, snapshot, source_hash, clock)
            return _review(build, spec, config, root, candidate, snapshot, source_hash, clock)
        finally:
            snapshot.unlink(missing_ok=True)


def _review(build: str, spec, config: dict, root: Path, candidate: Path, snapshot: Path,
            source_hash: str, clock: _Stages) -> dict:
    target = target_identity(build, spec)
    family_sources = _family_sources(config)
    state = read_state(build) or {"schema": 1, "failures": 0}
    brief_hash = _brief_identity(config, paths.record_base(build))
    if state.get("failures", 0) and state.get("brief_sha256") != brief_hash:
        raise ValueError("design brief changed after failure; a user-approved reset is required")
    if state.get("failures", 0) >= 6:
        raise ValueError("six failed reviews recorded; stop and revisit the design brief")
    if state.get("last_failed") == {"source": source_hash, "target": target}:
        raise ValueError("unchanged failed source and brief cannot trigger another review")
    packet = paths.out_dir(spec.id) / "review" / hashlib.sha256(
        f"{source_hash}:{target}".encode()).hexdigest()[:20]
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
                    "critiques": critiques(packet)}
        if (packet / "manifest.json").is_file():
            raise ValueError("review packet already exists for unchanged source and target")
        # A packet without a manifest stopped at a finding or an error; build it again.
        shutil.rmtree(packet)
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
    with clock.stage("inventory"):
        inventory, supplied = _inventory_diff(build, spec, state, config, snapshot, root,
                                              findings)
    packet.mkdir(parents=True)
    exemplars = _copy_exemplars(exemplar_rows, packet)
    started_ns = time.time_ns()
    input_failures = []
    try:
        peer_motion = _peer_motion_images(config, base, packet, required=motion)
    except (ValueError, OSError) as exc:
        peer_motion = []
        input_failures.append(str(exc))
    with clock.stage("render"):
        rendered = _render(build, spec, snapshot, source_hash, packet, indices,
                           loop=loop_gif.loop_frames(spec))
    checks = json.loads((packet / "raw" / spec.id / "review-checks.json").read_text(encoding="utf-8"))
    findings += _measured_check_findings(spec, config, checks, source_hash, indices)
    with clock.stage("finish_roles"):
        findings += _finish_role_findings(build, snapshot, packet)
    samples, peers, family, errors = {}, [], [], {}
    if rendered:
        input_failures += _evidence_findings(spec, config, packet)
        with clock.stage("tone"):
            findings += _tone_findings(build, spec, packet, indices[0])
        with clock.stage("variants"):
            variants = _render_variants(build, spec, config, snapshot, source_hash, packet,
                                        indices, findings)
        with clock.stage("images"):
            samples, peers, family, errors = _packet_images(spec, config, packet, indices,
                                                            input_failures, family_sources,
                                                            variants)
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
                       parts, extra)
    input_failures += [f"required review evidence missing or stale: {name}" for name in extra
                       if not outputs[name].get("fresh")]
    if rendered:
        required = ("game.png", "detail.png", *samples.values())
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
    manifest = {"schema": 1, "stage": "full", "build": build, "asset_id": spec.id,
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
    if supplied is not None:
        manifest["supplied_geometry"] = supplied
    (packet / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                           encoding="utf-8", newline="\n")
    native = _native_request(packet, config, manifest)
    result = {"status": "NEEDS_NATIVE_REVIEW", "packet": str(packet),
              "native_request": native, "failures": state["failures"],
              "advisories": advisories, "critiques": critiques(packet),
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
    packet = paths.out_dir(spec.id) / "review" / key[:20]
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
        if packet.exists():
            shutil.rmtree(packet)
        packet.mkdir(parents=True)
        base = paths.record_base(build)
        started_ns = time.time_ns()
        try:
            with clock.stage("render"):
                _render_frames(build, spec, snapshot, source_hash, packet / "raw",
                               [PREVIEW_INDEX], what="form review render", form=True)
            with clock.stage("images"):
                samples = _images(spec, packet, [PREVIEW_INDEX])
                peers = _context(spec, config, packet)
                _peers_board(spec, config, packet)
                _grid(spec, packet, PREVIEW_INDEX)
                form_images = _form_images(spec, packet)
                form_images.extend(_form_proof_reference(config, base, spec, packet))
                family = _family(spec, packet, family_sources) if family_sources else []
                exemplar_rows, advisories = _exemplars(build)
                exemplars = _copy_exemplars(exemplar_rows, packet)
        except (OSError, RuntimeError, ValueError) as exc:
            raise ReviewFindings([], packet=packet, timings=clock.record(),
                                 input_failures=[str(exc)]) from exc
        from .composite import GAME_TILE_PX
        proof = config["form_proof_parts"]
        failures = []
        with clock.stage("parts"):
            parts = _part_closeups(build, snapshot, packet, {
                "form-proof": {"label": "Proof element", "objects": proof, "why": ["form"]},
            }, failures, {})
        if not failures and set(parts["form-proof"]["objects"]) != set(proof):
            failures.append("form proof close-up omitted one or more declared objects")
        outputs = _outputs(spec, packet, [PREVIEW_INDEX], started_ns, {}, samples,
                           bool(family_sources), parts, form_images)
        required = ["game.png", "detail.png", "context.png", "peers.png", "grid.png",
                    "parts/form-proof.png",
                    *samples.values(), *form_images]
        if family_sources:
            required.append("family.png")
        failures += [f"required form evidence missing or stale: {name}" for name in required
                     if not outputs[name].get("fresh")]
        if failures:
            raise ReviewFindings([], advisories, packet, clock.record(), failures)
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
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n",
                                 encoding="utf-8", newline="\n")
        request = _native_request(packet, config, manifest)
    return {"status": "NEEDS_FORM_CRITIQUE", "packet": str(packet), "native_request": request,
            "advisories": manifest["advisories"], "critiques": critiques(packet),
            "timings": clock.record()}


def preview(build: str, source: Path) -> dict:
    """A quick look at a saved candidate for a small tweak: one headless render of output frame
    0 of every shipping view and direction, without the review's checks, evidence, loop frames,
    variants, part close-ups, richness scene pass or finish-role, tone and evidence findings.

    It writes the game-size images and a registered base grid for each ground view to
    `preview/<hash>/` in the build's output folder, keyed by the candidate's bytes. It measures the
    straight-outline share of the base frame beside the vanilla peers' (`richness.outline_row`,
    image-only). It is not a
    packet: no manifest or native request, nothing `--critique` or `--accept-owner` can bind,
    and no review state is read or written. Blender reads a snapshot of the candidate, as a
    review does.

    With `review.json` `supplied_geometry`, it first runs the review's supplied geometry check
    (`_supplied_check`): the result gains its `supplied_geometry` record and `findings`."""
    if _item_build(build):
        from . import item_review
        raise item_review.refuse("forge review --preview")
    with _Stages() as clock:
        module = entities.load(build)
        spec = module.SPEC
        if source_master(spec.source) is None:
            raise ValueError("preview requires one saved .blend source")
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
            if folder.exists():
                shutil.rmtree(folder)
            folder.mkdir(parents=True)
            with clock.stage("render"):
                _render_frames(build, spec, snapshot, source_hash, folder / "raw",
                               [PREVIEW_INDEX], what="preview render")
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
        result = {"status": "PREVIEW", "build": build,
                  "candidate": paths.record(paths.record_base(build), candidate),
                  "source_sha256": source_hash, "folder": str(folder), "images": images,
                  "samples": {key: str(folder / path) for key, path in samples.items()},
                  "outline": outline, "timings": clock.record()}
        if supplied is not None:
            result["supplied_geometry"] = supplied
            result["findings"] = supplied["findings"]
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
    """The straight-outline share of the first view's base frame and of each vanilla peer
    (`richness.outline_row`), with the frame it measured and any peer it could not."""
    directions = output_names(spec.views, spec.directions)
    raw = folder / "raw" / spec.id
    image = (raw / directions[0] if directions else raw) / "base" / f"{PREVIEW_INDEX:04d}.png"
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


def promote(build: str) -> dict:
    if _item_build(build):
        from . import item_review
        return item_review.promote(build)
    spec = entities.load(build).SPEC
    state = read_state(build)
    accepted, _ = _accepted_review(build, state)
    if target_identity(build, spec) != accepted["target"]:
        raise ValueError("review target changed before promotion")
    return _promote_pin(build, spec.source, state, accepted)


def _accepted_review(build: str, state: dict) -> tuple[dict, str]:
    """The build's accepted review and who accepted it. Raises ValueError when there is none."""
    accepted = state.get("accepted")
    if not accepted or accepted.get("build") != build:
        raise ValueError("no accepted review for this build")
    accepted_by = accepted.get("by", "native")
    if accepted_by not in ACCEPTED_BY:
        raise ValueError(f"unknown acceptance kind {accepted_by!r}")
    return accepted, accepted_by


def _promote_pin(build: str, source, state: dict, accepted: dict) -> dict:
    """Copy the accepted candidate over the master `source` names and rewrite the adapter's one
    pin to it, restoring both if either write fails. The caller has checked the review target."""
    accepted_by = accepted.get("by", "native")
    candidate = paths.resolve(paths.record_base(build), state["accepted_source"])
    if sha256(candidate) != accepted["source_sha256"]:
        raise ValueError("accepted candidate bytes changed")
    adapter = entities.find(build).path
    source = source_master(source)
    if source is None or not adapter.is_file():
        raise ValueError("promotion requires a file adapter and one saved .blend source")
    old = source.expected_sha256.upper()
    text = adapter.read_text(encoding="utf-8")
    matches = list(re.finditer(r"expected_sha256\s*=\s*(['\"])([0-9a-fA-F]{64})\1", text))
    if len(matches) != 1 or matches[0].group(2).upper() != old:
        raise ValueError("adapter pin is not one exact literal; update manually after review")
    master = (entities.source_root(build) / source.path).resolve()
    if not paths.within(master, entities.source_root(build)):
        raise ValueError("the declared master is outside the build's bundle")
    if sha256(master) != old:
        raise ValueError("canonical master differs from adapter pin")
    if digest(paths.accepted_dir(build) / "manifest.json") != accepted["manifest_sha256"]:
        raise ValueError("accepted packet changed")
    match = matches[0]
    new_text = text[:match.start(2)] + accepted["source_sha256"] + text[match.end(2):]
    temporary = master.with_suffix(".blend.review-tmp")
    shutil.copyfile(candidate, temporary)
    if sha256(temporary) != accepted["source_sha256"]:
        temporary.unlink()
        raise ValueError("source copy verification failed")
    adapter_tmp = adapter.with_suffix(".py.review-tmp")
    adapter_tmp.write_text(new_text, encoding="utf-8", newline="\n")
    master_backup = master.with_suffix(".blend.review-backup")
    adapter_backup = adapter.with_suffix(".py.review-backup")
    backups_ready = False
    try:
        shutil.copyfile(master, master_backup)
        shutil.copyfile(adapter, adapter_backup)
        backups_ready = True
        temporary.replace(master)
        adapter_tmp.replace(adapter)
    except BaseException:
        if backups_ready:
            master_backup.replace(master)
            adapter_backup.replace(adapter)
        raise
    finally:
        temporary.unlink(missing_ok=True)
        adapter_tmp.unlink(missing_ok=True)
        master_backup.unlink(missing_ok=True)
        adapter_backup.unlink(missing_ok=True)
    return {"master": str(master), "sha256": accepted["source_sha256"], "accepted_by": accepted_by}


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


def capture_review(build: str, capture_path: Path) -> dict:
    """Ingest the operational agent's captured native terminal result."""
    if _item_build(build):
        from . import item_review
        raise item_review.refuse("a native G1-G9 capture")
    spec = entities.load(build).SPEC
    capture = json.loads(capture_path.read_text(encoding="utf-8"))
    packet = Path(capture["packet"]).resolve()
    packet.relative_to((paths.out_dir(spec.id) / "review").resolve())
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("stage") == "form":
        raise ValueError("a form packet is only for independent critique")
    request = capture.get("spawn_request", {})
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    config = _config(build)
    selected = _reviewer_selection(config)
    if prepared["manifest_sha256"] != digest(packet / "manifest.json"):
        raise ValueError("prepared review manifest changed")
    if prepared != _expected_native_request(packet, config, manifest):
        raise ValueError("prepared native request differs from canonical review packet")
    if (not isinstance(request, dict) or set(request) != set(selected)
            or any(request.get(key) != value for key, value in selected.items())
            or not isinstance(capture.get("task_name"), str) or not capture["task_name"].strip()):
        raise ValueError("fresh native launch evidence must match the prepared reviewer selection")
    result = capture.get("result", {})
    key = manifest["key"]
    if capture.get("review_key") != key or result.get("review_key") != key:
        raise ValueError("native result belongs to another packet")
    if manifest["build"] != build or manifest["target"] != target_identity(build, spec) or sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review source or target changed")
    _validate_packet_images(packet, manifest)
    _validate_packet_checks(spec, config, manifest)
    gates = result.get("gates", {})
    blockers = result.get("blockers", [])
    if set(result) != {"review_key", "verdict", "gates", "blockers"} or set(gates) != {f"G{i}" for i in range(1, 10)} or not isinstance(blockers, list):
        raise ValueError("native result requires complete G1-G9 and a list of blockers")
    for name, gate in gates.items():
        _validate_visual_gate(name, gate, packet, manifest, prepared)
    if (manifest["conditional"]["motion"] and gates["G6"]["status"] == "N/A") or (manifest["conditional"]["connections"] and gates["G4"]["status"] == "N/A"):
        raise ValueError("required connection or motion gate cannot be N/A")
    passed = all(g["status"] != "FAIL" for g in gates.values())
    if result["verdict"] != ("PASS" if passed else "FAIL") or (passed and blockers) or (not passed and not blockers):
        raise ValueError("native verdict contradicts gates or blockers")
    for blocker in blockers:
        if set(blocker) != {"gate", "evidence", "observed", "required"} or blocker["gate"] not in gates or gates[blocker["gate"]]["status"] != "FAIL" or not all(isinstance(value, str) and value.strip() for value in blocker.values()):
            raise ValueError("invalid native blocker")
    state = read_state(build) or {"schema": 1, "failures": 0}
    if state.get("failures", 0) and state.get("brief_sha256") != manifest["brief_sha256"]:
        raise ValueError("design brief changed after failure")
    if state.get("failures", 0) >= 6 or state.get("last_failed") == {"source": manifest["source_sha256"], "target": manifest["target"]}:
        raise ValueError("review retry is capped or unchanged")
    destination = paths.accepted_dir(build)
    state.update(target=manifest["target"], brief_sha256=manifest["brief_sha256"])
    if passed:
        if state.get("accepted", {}).get("review_key") == key:
            raise ValueError("native result already captured")
        _install_acceptance(build, packet, state, manifest, "native-capture.json", capture)
    else:
        failed = destination.parent / "failed" / f"{key}.json"
        failed.parent.mkdir(parents=True, exist_ok=True)
        if failed.exists():
            raise ValueError("native result already captured")
        failed.write_text(json.dumps(capture, indent=2) + "\n", encoding="utf-8")
        state["failures"] = state.get("failures", 0) + 1
        state["last_failed"] = {"source": manifest["source_sha256"], "target": manifest["target"]}
        save_state(build, state)
    return {"verdict": result["verdict"], "failures": state["failures"]}


ACCEPTED_BY = ("native", "owner")


def _install_acceptance(build: str, packet: Path, state: dict, manifest: dict, record_name: str,
                        record: dict, extra: dict | None = None) -> None:
    """Copy an accepted packet into the build's accepted dir with the record that accepted it,
    and bind the build's review state to it. Both routes write the same binding; an owner
    acceptance adds `by` and `at` (`extra`)."""
    destination = paths.accepted_dir(build)
    temporary = destination.with_name("accepted.next")
    backup = destination.with_name("accepted.old")
    if temporary.exists() or backup.exists():
        raise ValueError("interrupted acceptance files need recovery before capture")
    shutil.copytree(packet, temporary)
    (temporary / record_name).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    state["failures"] = 0
    state.pop("last_failed", None)
    state["accepted"] = {"build": build, "target": manifest["target"], "review_key": manifest["key"], "source_sha256": manifest["source_sha256"], "manifest_sha256": digest(temporary / "manifest.json"), **(extra or {})}
    state["accepted_source"] = paths.record(paths.record_base(build), destination / "source.blend")
    backed_up = promoted = False
    try:
        if destination.exists():
            destination.rename(backup)
            backed_up = True
        temporary.rename(destination)
        promoted = True
        save_state(build, state)
    except BaseException:
        if promoted:
            shutil.rmtree(destination)
        if backed_up:
            backup.rename(destination)
        raise
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    if backup.exists():
        shutil.rmtree(backup)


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


def accept_owner(build: str, packet: Path | None = None, when: str | None = None) -> dict:
    """Record the owner's acceptance of a prepared review packet, the latest by default.

    The owner looks at the packet's board and accepts the candidate. This binds the same state a
    native capture does, with `by: owner` and a timestamp, and records no G1-G9 verdict
    (asset-release-gate.md). It refuses a packet whose candidate bytes or review target changed
    after it was prepared."""
    import datetime
    if _item_build(build):
        from . import item_review
        return item_review.accept_owner(build, packet, when)
    spec = entities.load(build).SPEC
    config = _config(build)
    review_root = (paths.out_dir(spec.id) / "review").resolve()
    packet = Path(packet).resolve() if packet else _latest_packet(review_root, build)
    if not paths.within(packet, review_root):
        raise ValueError(f"review packet must be inside {review_root}")
    if not (packet / "manifest.json").is_file() or not (packet / "native-review-request.json").is_file():
        raise ValueError(f"no prepared review packet at {packet}")
    manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
    prepared = json.loads((packet / "native-review-request.json").read_text(encoding="utf-8"))
    if manifest.get("build") != build:
        raise ValueError("review packet belongs to another build")
    if manifest.get("stage") == "form":
        raise ValueError("a form packet is only for independent critique")
    if manifest.get("target") != target_identity(build, spec):
        raise ValueError("review target changed since the packet was prepared; run forge review again")
    if prepared.get("manifest_sha256") != digest(packet / "manifest.json"):
        raise ValueError("prepared review manifest changed")
    if prepared != _expected_native_request(packet, config, manifest):
        raise ValueError("prepared native request differs from canonical review packet")
    if sha256(packet / "source.blend") != manifest["source_sha256"]:
        raise ValueError("review packet source changed")
    if not manifest.get("candidate"):
        raise ValueError("review packet does not name its candidate; run forge review again")
    candidate = paths.resolve(paths.record_base(build), manifest["candidate"])
    if not candidate.is_file() or sha256(candidate) != manifest["source_sha256"]:
        raise ValueError("candidate bytes changed since the packet was prepared; run forge review again")
    _validate_packet_images(packet, manifest)
    _validate_packet_checks(spec, config, manifest)
    state = read_state(build) or {"schema": 1, "failures": 0}
    if state.get("accepted", {}).get("review_key") == manifest["key"]:
        raise ValueError("review packet already accepted")
    when = when or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    record = {"by": "owner", "at": when, "packet": str(packet), "review_key": manifest["key"]}
    state.update(target=manifest["target"], brief_sha256=manifest["brief_sha256"])
    _install_acceptance(build, packet, state, manifest, "owner-acceptance.json", record,
                        {"by": "owner", "at": when})
    return {"accepted_by": "owner", "at": when, "review_key": manifest["key"],
            "source_sha256": manifest["source_sha256"],
            "accepted": paths.display(paths.accepted_dir(build))}


def _critique_status(build: str, spec) -> dict | None:
    """Report the most recent prepared packet for each stage and its candidate freshness."""
    root = (paths.out_dir(spec.id) / "review").resolve()
    result = {}
    for stage in ("full", "form"):
        try:
            packet = _latest_packet(root, build, stage)
            manifest = json.loads((packet / "manifest.json").read_text(encoding="utf-8"))
            candidate = paths.resolve(paths.record_base(build), manifest["candidate"])
        except (ValueError, KeyError, OSError, LookupError):
            continue
        current = candidate.is_file() and sha256(candidate) == manifest["source_sha256"]
        try:
            target_current = target_identity(build, spec, form=(stage == "form")) == manifest.get("target")
        except (OSError, ValueError, LookupError):
            target_current = False
        if not result:
            result = {"packet": paths.display(packet), "candidate": manifest["candidate"],
                      "candidate_current": current, "target_current": target_current,
                      **dict.fromkeys(CRITIQUE_STAGES, NO_CRITIQUE)}
        summaries = critiques(packet) if current and target_current else dict.fromkeys(
            CRITIQUE_STAGES, NO_CRITIQUE + " for the current candidate and review inputs")
        if stage == "full":
            result.update(summaries)  # Includes form records made before separate form packets.
        else:
            result["form"] = summaries["form"]
            result["form_packet"] = paths.display(packet)
    return result or None


def status(build: str, consumer: Path | None = None) -> dict:
    """Where a build lives, whether its masters match their pins, its accepted review and
    whether its handoff is current.

    `target_current` is false after any change to the build's review inputs or to the
    pipeline files its target hashes, so it is a freshness signal, not a validity one.
    `handoff` compares the build receipt with the declared sources, the receipt-listed output
    bytes and, given `consumer`, the sheets copied into that folder (`forge.workflow.handoff`).
    """
    from .workflow import handoff
    if _item_build(build):
        from . import item_review
        return item_review.status(build)
    found = entities.find(build)
    spec = entities.load(build).SPEC
    root = entities.source_root(build)
    sources = []
    for item in blend_sources(spec.source):
        master = (root / item.path).resolve()
        actual = sha256(master) if master.is_file() else None
        pin = item.expected_sha256.upper()
        sources.append({"path": item.path, "pin": pin, "master_sha256": actual,
                        "pin_matches": actual == pin})
    state = read_state(build)
    review_row = None
    accepted_source = None
    if state:
        accepted = state.get("accepted") or {}
        manifest = paths.accepted_dir(build) / "manifest.json"
        try:
            current = target_identity(build, spec) == accepted.get("target")
        except (OSError, ValueError) as exc:
            current = f"unavailable: {exc}"
        review_row = {
            "state": paths.display(paths.review_state(build)),
            "accepted": bool(accepted),
            "accepted_by": accepted.get("by", "native") if accepted else None,
            "accepted_source": state.get("accepted_source"),
            "source_matches_master": bool(accepted) and (accepted.get("source_sha256") or "").upper()
            in {row["master_sha256"] for row in sources},
            "manifest_intact": bool(accepted) and manifest.is_file()
            and digest(manifest) == accepted.get("manifest_sha256"),
            "target_current": current,
        }
        accepted_source = accepted.get("source_sha256")
    return {"build": found.id, "module": found.module, "spec_id": spec.id,
            "project": found.project, "location": paths.display(found.path),
            "bundle": paths.display(found.bundle) if found.bundle else None,
            "sources": sources, "review": review_row,
            "critiques": _critique_status(build, spec),
            "handoff": handoff(build, spec, paths.out_dir(), accepted_source, consumer)}


EXPERT_EVIDENCE = ("finish-swim.json", "finish-wear.json", "finish-both.json")


def accept_expert(build: str, when: str | None = None) -> dict:
    """Record the owner's acceptance of the parts the last `finish-certified` run refused, where
    the expert evidence in the build's output folder clears every reason (BRIEF C6).

    The evidence each decision rests on is copied into the bundle's `finish-evidence/` by its
    sha256, and the decisions merge into the bundle's `finish-acceptance.json`
    (`forge.finish.decide`). A part the evidence does not clear in full is reported with the
    reasons left and not recorded."""
    import datetime
    from . import finish as ff
    if _item_build(build):
        from . import item_review
        raise item_review.refuse("forge review --accept-expert")
    spec = entities.load(build).SPEC
    out, bundle = paths.out_dir(spec.id), paths.bundle_dir(build)
    if bundle is None:
        raise ValueError(f"{build} has no bundle to record a decision in")
    certified_path = out / "finish-certified.json"
    if not certified_path.is_file():
        raise FileNotFoundError(f"run the finish-certified gate first: no {certified_path}")
    certified = json.loads(certified_path.read_text(encoding="utf-8"))
    evidence, shas, raw = {}, {}, {}
    for name in EXPERT_EVIDENCE:
        path = out / name
        if path.is_file():
            data = path.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            key = f"{sha[:16]}-{name}"
            evidence[key], shas[key], raw[key] = json.loads(data), sha, data
    if not evidence:
        raise FileNotFoundError(f"run forge verify {build} --profile expert first: no "
                                f"{' or '.join(EXPERT_EVIDENCE)} in {out}")
    when = when or datetime.date.today().isoformat()
    decisions, left = ff.decide(certified, evidence, shas, when)
    record_path = bundle / ff.ACCEPTANCE
    record = (json.loads(record_path.read_text(encoding="utf-8")) if record_path.is_file()
              else {"decisions": {}})
    record["decisions"].update(decisions)
    store = bundle / ff.EVIDENCE_DIR
    for key in {f for d in decisions.values() for f in d["evidence"]}:
        store.mkdir(parents=True, exist_ok=True)
        (store / key).write_bytes(raw[key])
    if decisions:
        record_path.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n",
                               encoding="utf-8")
    return {"accepted": sorted(decisions), "not_cleared": left, "record": str(record_path)}

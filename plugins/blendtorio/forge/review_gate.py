"""Review state and target identity for the optional native review.

Production output does not depend on either.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from . import entities, paths, vanilla_peers
from .hashing import file_sha256 as digest

ROOT = Path(__file__).resolve().parents[1]


def state_path(build: str) -> Path:
    return paths.review_state(build)


def config_path(build: str) -> Path:
    return paths.review_config(build)


STATE_SCHEMA = 2
# A build's review stage: form critique, full review, then promoted to its master.
STAGES = ("form", "full", "promoted")
CRITIQUE_ROUND_STAGES = ("form", "full")


def _rounds_valid(rounds) -> bool:
    return (isinstance(rounds, dict) and set(rounds) == set(CRITIQUE_ROUND_STAGES)
            and all(type(v) is int and v >= 0 for v in rounds.values()))


def read_state(build: str) -> dict:
    """The build's review state as stored; empty when it has none, as a build outside any bundle
    has not. Schema 1 still reads; `upgrade_state` gives it the schema 2 fields."""
    try:
        state = json.loads(state_path(build).read_text(encoding="utf-8"))
    except (FileNotFoundError, paths.NoBundle):
        return {}
    if (not isinstance(state, dict) or state.get("schema") not in (1, STATE_SCHEMA)
            or (state["schema"] == STATE_SCHEMA
                and (state.get("stage") not in STAGES
                     or not _rounds_valid(state.get("critique_rounds"))))):
        raise ValueError(f"invalid review state for {build}")
    return state


def upgrade_state(state: dict | None) -> dict:
    """A schema 2 copy of `state`, a stored state or an empty one, keeping every other field.
    Schema 1 had no stage or critique rounds: it starts at `form` with no rounds counted."""
    state = dict(state or {})
    state.setdefault("failures", 0)
    if state.get("schema") != STATE_SCHEMA:
        state["stage"] = "form"
        state["critique_rounds"] = dict.fromkeys(CRITIQUE_ROUND_STAGES, 0)
    else:
        state["critique_rounds"] = dict(state["critique_rounds"])
    state["schema"] = STATE_SCHEMA
    return state


def reset_critique_rounds(state: dict, stage: str) -> None:
    """Clear the critique rounds for the next revision and set the build's `stage`."""
    state["stage"] = stage
    state["critique_rounds"] = dict.fromkeys(CRITIQUE_ROUND_STAGES, 0)


def save_state(build: str, state: dict) -> None:
    path = state_path(build)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, sort_keys=True, indent=2) + "\n",
                         encoding="utf-8", newline="\n")
    temporary.replace(path)


def family_review_source(build: str) -> dict:
    """Load one accepted family review and the exact verified image bytes it names."""
    accepted = read_state(build).get("accepted") or {}
    directory = paths.accepted_dir(build)
    manifest_path = directory / "manifest.json"
    if (not accepted or not manifest_path.is_file()
            or digest(manifest_path) != accepted.get("manifest_sha256")):
        raise ValueError(f"family build {build!r} has no intact accepted review")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("key") != accepted.get("review_key") or manifest.get("build") != build:
        raise ValueError(f"family build {build!r} accepted record does not match its manifest")
    content = manifest.get("content_sha256", {})
    image_bytes = {}
    image_hashes = {}
    for name in ("game", "detail"):
        path = directory / f"{name}.png"
        if not path.is_file():
            raise ValueError(f"family build {build!r} accepted review is missing {name}.png")
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if content.get(f"{name}.png") != actual:
            raise ValueError(f"family build {build!r} accepted {name}.png changed")
        image_bytes[name] = data
        image_hashes[name] = actual
    return {"build": build, "review_key": accepted["review_key"],
            "manifest_sha256": accepted["manifest_sha256"],
            "image_sha256": image_hashes, "image_bytes": image_bytes}


def evidence_input(base: Path, name: str) -> Path:
    path = paths.resolve(base, name).resolve()
    if not paths.within(path, base, *paths.roots()):
        raise ValueError(f"review reference outside the engine and content roots: {path}")
    if not path.is_file():
        raise ValueError(f"missing review reference: {path}")
    return path


def vanilla_animation_input(base: Path, name: str) -> Path:
    """A captured comparison in content, or a pose sheet from the installed game data."""
    prefix = "<factorio-data>/"
    if not name.startswith(prefix):
        return evidence_input(base, name)
    root = paths.factorio_data().resolve()
    path = (root / name[len(prefix):]).resolve()
    if not paths.within(path, root) or not path.is_file():
        raise ValueError(f"missing vanilla animation evidence: {name}")
    return path


def _owned_input(root: Path, name: str) -> Path:
    relative = Path(name)
    path = (root / relative).resolve()
    if relative.anchor or ".." in relative.parts or not paths.within(path, root) or not path.is_file():
        raise ValueError(f"missing review input or path outside {root}: {name}")
    return path


def compositor_script(base: Path, name: str) -> Path:
    path = _owned_input(base, name)
    if path.suffix != ".py":
        raise ValueError("runtime compositor must be a Python script in the owning bundle")
    return path


def compositor_inputs(base: Path, names: list[str]) -> dict[str, Path]:
    """Resolve only files from the owning bundle, its shared folder, game data or its runtime."""
    roots = {"<shared>/": lambda: base.parent / "_shared", "<factorio-data>/": paths.factorio_data,
             "<runtime>/": lambda: paths.runtime_root(base.parent.name)}
    root_cache = {"": base}
    resolved = {}
    for name in names:
        prefix = next((key for key in roots if name.startswith(key)), "")
        if prefix not in root_cache:
            root_cache[prefix] = roots[prefix]()
        resolved[name] = _owned_input(root_cache[prefix], name[len(prefix):])
    return resolved


SUPPLIED_KEYS = ("changed", "replaced")


def supplied_geometry(base: Path, data: dict) -> dict | None:
    """`review.json` `supplied_geometry`: the owner's `.blend`, copied unedited into the bundle,
    with the objects a candidate changes or replaces, each with its reason. None when review.json
    has no such block."""
    block = data.get("supplied_geometry")
    if block is None:
        return None
    if (not isinstance(block, dict) or "file" not in block
            or not set(block) <= {"file", *SUPPLIED_KEYS} or not isinstance(block["file"], str)):
        raise ValueError('supplied_geometry needs "file", the owner\'s .blend copied unedited into '
                         'the bundle, and optional "changed" and "replaced" maps of object name '
                         'to reason')
    try:
        path = _owned_input(base, block["file"])
    except ValueError:
        path = None
    if path is None or path.suffix.lower() != ".blend":
        raise ValueError(f"supplied_geometry file must be a .blend inside the bundle {base}: "
                         f"{block['file']}")
    declared = {"name": block["file"], "file": path}
    for key in SUPPLIED_KEYS:
        names = block.get(key, {})
        if not isinstance(names, dict) or not all(
                isinstance(name, str) and name.strip() and isinstance(reason, str)
                and reason.strip() for name, reason in names.items()):
            raise ValueError(f"supplied_geometry {key} maps an object name to the reason the "
                             f"candidate {key} it, a non-empty string")
        declared[key] = dict(names)
    both = sorted(set(declared["changed"]) & set(declared["replaced"]))
    if both:
        raise ValueError("supplied_geometry lists an object as both changed and replaced: "
                         + ", ".join(both))
    return declared


def target_identity(build: str, spec, *, form: bool = False, render_only=False) -> str:
    """Hash visible build setup and the explicit review target."""
    cfg = config_path(build)
    if not cfg.is_file():
        raise ValueError(f"missing {cfg}; declare brief, references and vanilla peers")
    data = json.loads(cfg.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("brief") or not data.get("vanilla_peers"):
        raise ValueError("review.json requires brief and vanilla_peers")
    found = entities.find(build)
    adapter_path = found.path
    base = paths.record_base(build)
    files = [cfg, adapter_path]
    names = [data["brief"], *data.get("design_references", ())]
    runtime_inputs = {}
    declared = data.get("connections")
    fluid = not form and isinstance(declared, dict) and any(
        row.get("kind") == "fluid" for row in declared.get("connections", ()) if isinstance(row, dict))
    if not form:
        names += data.get("review_helpers", ())
        if fluid and str(declared.get("covers", "")).endswith(".py"):
            names.append(declared["covers"])
        files += [vanilla_animation_input(base, image) for row in data["vanilla_peers"]
                  for image in row.get("animation", {}).get("images", ())]
        if isinstance(composite := data.get("runtime_composite"), dict):
            files.append(compositor_script(base, composite["script"]))
            runtime_inputs = compositor_inputs(base, composite["inputs"])
        if (supplied := supplied_geometry(base, data)) is not None:
            files.append(supplied["file"])
    files += [evidence_input(base, name) for name in names]
    # A peer is the whole entity the game draws: the game's version, the row and the bytes of the
    # sprite it names identify it, and the capture code is hashed below with the pipeline.
    vanilla = vanilla_peers.identity(data["vanilla_peers"], paths.factorio_data())
    for name in ("run.py", "forge/contract.py", "forge/bl/render.py", "forge/bl/grade.py", "forge/bl/gen3.py", "forge/bl/line_shaft.py",
                 "forge/bl/rig.py", "forge/bl/sources.py", "forge/sheet.py", "forge/bl/building_fit.py",
                 "forge/composite.py", "forge/review.py", "forge/review_gate.py", "forge/review_flow.py",
                 "forge/review_packet.py", "forge/review_critique.py", "forge/promote.py",
                 "forge/construction.py", "forge/bl/construction.py", "forge/bl/evidence.py",
                 "forge/views.py", "forge/lights.py", "forge/sun.py", "scripts/context.py",
                 "forge/vanilla_peers.py", "forge/footprint_fill.py", "forge/loop_gif.py",
                 "scripts/footprint_fill.py", "forge/tree_shape.py", "scripts/tree_shape.py",
                 "forge/owner_tag.py"):
        files.append(ROOT / name)
    if fluid:
        files += [ROOT / "forge" / name for name in ("connections.py", "covers.py", "ports.py")]
    # Capturing new peers needs the workspace tools. The standalone plugin supports cached
    # captures and labelled partial sprites.
    capture = ROOT / "scripts/ingame/vanilla_capture.py"
    if capture.is_file():
        files.append(capture)
    files.append(ROOT / "forge/review_layers.py")
    files.append(ROOT / "skills/forge/references/review-gate.md")
    from .review_inputs import shared_input
    payload = {paths.display(p): shared_input(p, digest(p), fluid=fluid) for p in files
               if p != adapter_path}
    if render_only:
        # The measured south-gap tolerance is applied to pixels in the controller.
        # Keep every other review input, even those which might also be safe to omit.
        payload[paths.display(cfg)] = {k: v for k, v in data.items() if k != "footprint_south"}
    adapter = adapter_path.read_text(encoding="utf-8")
    adapter = re.sub(r"(expected_sha256\s*=\s*['\"])[0-9a-fA-F]{64}(['\"])",
                     r"\1<accepted-source>\2", adapter)
    payload["adapter"] = hashlib.sha256(adapter.encode()).hexdigest()
    payload["spec"] = re.sub(r"expected_sha256='[0-9a-fA-F]{64}'",
                              "expected_sha256='<accepted-source>'", repr(spec))
    payload["vanilla"] = vanilla
    payload["runtime_inputs"] = {name: digest(path) for name, path in runtime_inputs.items()}
    family = data.get("family", [])
    if not isinstance(family, list) or not all(isinstance(name, str) for name in family):
        raise ValueError("review.json family must be a list of build ids")
    payload["family"] = [
        {key: row[key] for key in ("build", "image_sha256")}
        for row in (family_review_source(name) for name in family)]
    if form:
        payload["stage"] = "form"
    from . import style
    if (graded := style.building_grade_for_spec(spec, build=build)) is not None:
        payload["building_grade"] = graded
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


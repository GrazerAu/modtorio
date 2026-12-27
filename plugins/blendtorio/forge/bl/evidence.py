"""Default construction evidence for a review: a close-up and a wireframe of the prepared source.

`forge review` asks a build for the close-up PNGs its `review.json` names in
`construction_evidence`, one of them a wireframe, through the build's
`review_evidence(spec, frames)` callback. `construction_stills` is the callback a new build starts
with (`forge new`): it applies the standard rig to the disposable review scene, narrows the shipped
camera onto the footprint centre and renders `close.png` and `wireframe.png`. A build whose
reviewer needs a particular joint, port or seam aims its own shots instead and lists their names.

`part_closeups` renders the packet's `parts/` close-ups that `forge review` asks for itself: one per
plain part and per technique-plan element, through the shipping camera framed on that part, or on
the faces of it a `review.json` `part_focus` names, from the facing it names.

`form_stills` draws the `forge review --form` stills. Beside the clay, body and proof stills it
renders, for an animated build, low-sample clay frames at the five sampled cycle indices
(`clay-frames/`), and, when the scene holds two or three blockout collections, each blockout alone
in clay (`blockouts/`). `forge.review_flow` assembles both at game scale.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import bpy

WIRE = (0.16, 0.23, 0.26, 1.0)
FACE = (0.008, 0.01, 0.012, 1.0)


def _out(spec) -> Path:
    if "--out" not in sys.argv:
        raise ValueError("construction_stills runs inside `forge review`, which passes --out")
    return Path(sys.argv[sys.argv.index("--out") + 1]) / spec.id


def _wire_material() -> bpy.types.Material:
    material = bpy.data.materials.new("FORGE_ReviewWire")
    material.use_nodes = True
    tree = material.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    wire = tree.nodes.new("ShaderNodeWireframe")
    wire.use_pixel_size = True
    wire.inputs["Size"].default_value = 0.7
    mix = tree.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = FACE
    mix.inputs["B"].default_value = WIRE
    tree.links.new(wire.outputs[0], mix.inputs["Factor"])
    tree.links.new(mix.outputs["Result"], shader.inputs["Base Color"])
    return material


def construction_stills(spec, out: Path | None = None, *, zoom: float = 1.0, size: int = 768,
                        samples: int = 48, close: str = "close.png",
                        wireframe: str = "wireframe.png") -> list[Path]:
    """Render `close` and `wireframe` from the shipped camera narrowed by `zoom`, and return
    their paths. At zoom 1.0 a square still frames the whole body at several times sprite
    resolution; a smaller zoom crops to the centre. Both draw what the base pass draws
    (`drawn_as`). The scene's camera, resolution, samples and override are restored; nothing is
    saved."""
    from . import rig
    from .render import drawn_as, evidence_still

    out = Path(out) if out is not None else _out(spec)
    out.mkdir(parents=True, exist_ok=True)
    rig.apply(spec, samples=samples)
    scene = bpy.context.scene
    camera = scene.camera
    layer = scene.view_layers[0]
    keep = (camera.data.ortho_scale, scene.render.resolution_x, scene.render.resolution_y,
            scene.cycles.samples, layer.material_override)
    material = None
    written = []
    try:
        camera.data.ortho_scale = keep[0] * zoom
        scene.render.resolution_x = scene.render.resolution_y = size
        scene.cycles.samples = samples
        with drawn_as("base"):
            written.append(Path(evidence_still(out / close)))
            material = _wire_material()
            layer.material_override = material
            written.append(Path(evidence_still(out / wireframe)))
    finally:
        (camera.data.ortho_scale, scene.render.resolution_x, scene.render.resolution_y,
         scene.cycles.samples, layer.material_override) = keep
        if material is not None:
            bpy.data.materials.remove(material)
    return written


CLAY_FRAMES = "clay-frames"
"""The folder under a view's form stills holding its sampled clay motion frames, `<index>.png`."""
CLAY_FRAME_SAMPLES = 16
"""Cycles samples of a clay motion frame: enough to read the moving silhouette, at a third of a
still's cost."""
BLOCKOUTS = "blockouts"
"""The folder under a view's form stills holding each blockout alone in clay and the record of
which collection each image shows (`blockouts.json`)."""
BLOCKOUT_PREFIX = "BLOCKOUT_"
"""A collection named with this prefix is a blockout, found when `review.json` declares none."""
BLOCKOUT_ENV = "FORGE_BLOCKOUT_COLLECTIONS"
"""The environment variable through which `forge review --form` passes the `review.json`
`blockout_collections` list, as JSON, to the form render."""
CLAY_MATERIAL = "FORGE_FormClay"
CLAY_BASE_COLOR = (0.40, 0.40, 0.40, 1.0)
"""The form clay's albedo. Cycles renders a material's node tree, not its `diffuse_color`, and a
new material's tree is a Principled BSDF at 0.8, which drew the clay near white with clipped
highlights."""
CLAY_ROUGHNESS = 0.85


def clay_material() -> bpy.types.Material:
    """A new `CLAY_MATERIAL`: a Principled BSDF at `CLAY_BASE_COLOR` and `CLAY_ROUGHNESS` feeding
    the material output, with the same grey as its viewport colour."""
    material = bpy.data.materials.new(CLAY_MATERIAL)
    material.diffuse_color = CLAY_BASE_COLOR
    material.use_nodes = True
    tree = material.node_tree
    shader = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if shader is None:
        shader = tree.nodes.new("ShaderNodeBsdfPrincipled")
    output = next((n for n in tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if output is None:
        output = tree.nodes.new("ShaderNodeOutputMaterial")
    shader.inputs["Base Color"].default_value = CLAY_BASE_COLOR
    shader.inputs["Roughness"].default_value = CLAY_ROUGHNESS
    tree.links.new(shader.outputs["BSDF"], output.inputs["Surface"])
    return material


def motion_indices(spec) -> list[int]:
    """The output frames a clay motion strip samples: 0, a quarter, half, three quarters and the
    last frame of the longest pass, or none for a still build. `forge.review_flow._sample_indices`
    names the same frames."""
    count = max((spec.frames_for(name) for name in getattr(spec, "passes", ())), default=1)
    if count <= 1:
        return []
    return sorted({0, count // 4, count // 2, 3 * count // 4, count - 1})


def blockout_collections() -> list[str]:
    """The blockout collections to draw one at a time: the declared list (`BLOCKOUT_ENV`), each of
    which must exist, or else the scene's `BLOCKOUT_` collections when there are two or three.
    Fewer than two is no comparison, so none is drawn."""
    collections = getattr(bpy.data, "collections", None)
    names = [c.name for c in collections] if collections is not None else []
    declared = os.environ.get(BLOCKOUT_ENV)
    if declared:
        wanted = json.loads(declared)
        if missing := [name for name in wanted if name not in names]:
            raise ValueError(f"blockout_collections missing from the scene: {', '.join(missing)}")
        return list(wanted)
    found = sorted(name for name in names if name.startswith(BLOCKOUT_PREFIX))
    if len(found) > 3:
        raise ValueError(f"{len(found)} {BLOCKOUT_PREFIX} collections: a form review compares two "
                         "or three blockouts; name them in review.json blockout_collections")
    return found if len(found) >= 2 else []


def _clay_frames(spec, out: Path, indices: list[int]) -> None:
    """Render each output frame in `indices` under the caller's clay override into
    `out/CLAY_FRAMES/<index>.png`, every solid part shown while glow-only, smoke-only and
    shadow-only caster objects are hidden, at `CLAY_FRAME_SAMPLES`."""
    from ..lights import CASTER_FOR, GLOW_ONLY, SMOKE_ONLY
    from .render import _hidden_from_pass, _restore, evidence_still

    scene = bpy.context.scene
    passes = getattr(spec, "passes", ()) or ("base",)
    longest = max(passes, key=spec.frames_for)
    effects = [ob for ob in scene.objects
               if ob.get(GLOW_ONLY, False) or ob.get(SMOKE_ONLY, False)]
    casters = [ob for ob in scene.objects if ob.get(CASTER_FOR)]
    keep = scene.cycles.samples
    try:
        scene.cycles.samples = CLAY_FRAME_SAMPLES
        with _restore(effects, ["hide_render"]), _hidden_from_pass(effects), \
                _restore(casters, ["visible_camera"]):
            for ob in casters:
                ob.visible_camera = False
            for index in indices:
                scene.frame_set(**spec.source_time(index, longest))
                evidence_still(out / CLAY_FRAMES / f"{index:04d}.png")
    finally:
        scene.cycles.samples = keep


def _blockout_members(names: list[str], keep: list[str] = ()) -> list:
    """The objects of the blockout collections `names`, each once, less any object also in a
    collection of `keep`."""
    kept = {ob.name for name in keep for ob in bpy.data.collections[name].all_objects}
    found = {ob.name: ob for name in names for ob in bpy.data.collections[name].all_objects}
    return [ob for key, ob in found.items() if key not in kept]


def _blockout_stills(out: Path, names: list[str]) -> None:
    """Render each blockout collection in `names` alone under the caller's clay override, its
    sibling blockouts hidden and the rig and shared objects left as they are, into
    `out/BLOCKOUTS/<n>.png`, and record which collection each image shows in `blockouts.json`."""
    from .render import _hidden_from_pass, _restore, evidence_still

    rows = []
    for n, name in enumerate(names):
        siblings = _blockout_members([other for other in names if other != name], keep=[name])
        image = f"{n:02d}.png"
        with _restore(siblings, ["hide_render"]), _hidden_from_pass(siblings):
            evidence_still(out / BLOCKOUTS / image)
        rows.append({"collection": name, "image": image})
    (out / BLOCKOUTS / "blockouts.json").write_text(json.dumps(rows, indent=2) + "\n",
                                                     encoding="utf-8", newline="\n")


def form_stills(spec, out: Path, body: list[str], proof: list[str]) -> None:
    """Draw the assembly in clay (`clay.png`, with only the first of its blockout collections
    when it has two or three) and its body alone in clay (`body.png`), then the
    named proof parts alone as the base pass draws them (`proof.png`): their own materials,
    compositor and ground as the base sheet that `game.png` is composited from, so the review
    compares them with a finished reference crop. An animated build also gets its sampled clay
    motion frames (`_clay_frames`), and a scene with blockout collections each blockout alone in
    clay (`_blockout_stills`). Each still's hidden objects are restored before the next; nothing
    is saved."""
    from . import rig
    from .render import _entity_pass, _hidden_from_pass, _restore, drawn_as, evidence_still

    scene = bpy.context.scene
    subjects = rig.subject_objects()
    by_name = {obj.name for obj in subjects}
    if missing := set(body) - by_name:
        raise ValueError(f"form_body_parts missing from this view: {', '.join(sorted(missing))}")
    if missing := set(proof) - by_name:
        raise ValueError(f"form_proof_parts missing from this view: {', '.join(sorted(missing))}")
    motion = motion_indices(spec)
    blockouts = blockout_collections()
    rig.apply(spec, samples=48)
    scene.frame_set(spec.source_frame(0, "base"))
    layer = bpy.context.view_layer
    ground = bpy.data.objects.get(rig.GROUND)
    others = [obj for obj in subjects if obj.name not in body]
    proof_others = [obj for obj in subjects if obj.name not in proof]
    # clay.png draws the assembly with the first blockout only; overlapping alternatives read as
    # one merged mass. `_blockout_stills` draws each of them alone.
    sibling_blockouts = _blockout_members(blockouts[1:], keep=blockouts[:1])
    material = clay_material()
    old_override = layer.material_override
    old_compositing = scene.render.use_compositing
    old_ground = ground.hide_render if ground else False
    try:
        scene.render.use_compositing = False
        layer.material_override = material
        if ground:
            ground.hide_render = True
        with drawn_as("base", spec):
            with _restore(sibling_blockouts, ["hide_render"]), \
                    _hidden_from_pass(sibling_blockouts):
                evidence_still(out / "clay.png")
            # `_hidden_from_pass` hides and mutes but restores only the curves.
            with _restore(others, ["hide_render"]), _hidden_from_pass(others):
                evidence_still(out / "body.png")
            if blockouts:
                _blockout_stills(out, blockouts)
        if motion:
            _clay_frames(spec, out, motion)
            scene.frame_set(spec.source_frame(0, "base"))
    finally:
        if ground:
            ground.hide_render = old_ground
        layer.material_override = old_override
        scene.render.use_compositing = old_compositing
        bpy.data.materials.remove(material)
    # The base pass itself hides the ground and applies the build's source compositor or project
    # building grade and its emission suppression, as for the base sheet under `game.png`.
    with _entity_pass("base", spec), _restore(proof_others, ["hide_render"]), \
            _hidden_from_pass(proof_others):
        evidence_still(out / "proof.png")


PART_SIZE = 512
"""A part close-up's side in pixels: over the 384 px a critic needs to read a bevel or a seam."""
PART_MARGIN = 0.2
"""The share of the part's projected extent left clear on each side of a close-up."""
PART_MIN_TILES = 0.25
"""The narrowest close-up frame in tiles, so a small part is not magnified past its texture."""


def _part_points(objects, dg, materials) -> list:
    """World points to frame for `objects`: their evaluated bound boxes, or with `materials` the
    vertices of the evaluated faces whose slot holds one of those materials."""
    from mathutils import Vector

    points = []
    for ob in objects:
        ev = ob.evaluated_get(dg)
        if materials is None:
            points += [ev.matrix_world @ Vector(corner) for corner in ev.bound_box]
            continue
        slots = {i for i, slot in enumerate(ev.material_slots)
                 if slot.material is not None and slot.material.name in materials}
        if not slots:
            continue
        mesh = ev.to_mesh()
        try:
            wanted = {v for face in mesh.polygons if face.material_index in slots
                      for v in face.vertices}
            points += [ev.matrix_world @ mesh.vertices[v].co for v in wanted]
        finally:
            ev.to_mesh_clear()
    return points


def part_closeups(spec, groups: dict, out: Path, *, focus: dict | None = None,
                  size: int = PART_SIZE, samples: int = 48) -> dict:
    """Render one close-up per part group, `{slug: [object names]}`, into `out/<slug>.png`.

    Each looks along the shipping camera's direction and tilt, at its depth, framed square on the
    group's projected bounds with `PART_MARGIN`, under the standard rig, so the part reads in
    place with whatever the base pass draws in front of it (`drawn_as`). `focus` maps a slug to
    `{"materials": [names], "direction": facing}`, both optional: the frame then holds only the group's faces in those
    materials, with the model turned to that facing as its view renders it. Returns per slug the
    objects framed, the frame width in tiles and the focus applied, or the error that stopped it.
    The camera, render settings and model are restored; nothing is saved."""
    from math import cos, radians, sin

    from mathutils import Vector

    from ..contract import yaw_for
    from . import rig
    from .render import drawn_as, evidence_still, turned

    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rig.apply(spec, samples=samples)
    scene = bpy.context.scene
    camera = scene.camera
    t = radians(spec.projection.tilt_deg)
    view = Vector((0.0, sin(t), -cos(t)))
    up = Vector((0.0, cos(t), sin(t)))
    right = Vector((1.0, 0.0, 0.0))
    keep = (camera.location.copy(), camera.data.ortho_scale, scene.render.resolution_x,
            scene.render.resolution_y, scene.cycles.samples)
    depth = keep[0].dot(view)
    rows = {}
    try:
        scene.render.resolution_x = scene.render.resolution_y = size
        scene.cycles.samples = samples
        for slug, names in groups.items():
            aim = (focus or {}).get(slug, {})
            materials = aim.get("materials")
            found = [scene.objects[n] for n in names if n in scene.objects]
            if not found:
                rows[slug] = {"objects": names, "error": "none of its objects is in the scene"}
                continue
            with turned(yaw_for(aim.get("direction", "north"))):
                points = _part_points(found, bpy.context.evaluated_depsgraph_get(), materials)
                if not points:
                    rows[slug] = {"objects": [ob.name for ob in found],
                                  "error": f"no face of its objects is in {', '.join(materials)}"}
                    continue
                u = [p.dot(right) for p in points]
                v = [p.dot(up) for p in points]
                width = max(max(u) - min(u), max(v) - min(v)) * (1 + 2 * PART_MARGIN)
                width = max(width, PART_MIN_TILES)
                camera.location = (right * ((max(u) + min(u)) / 2) + up * ((max(v) + min(v)) / 2)
                                   + view * depth)
                camera.data.ortho_scale = width
                try:
                    with drawn_as("base"):
                        evidence_still(out / f"{slug}.png")
                except Exception as exc:  # one part that fails to render is named, not fatal
                    rows[slug] = {"objects": [ob.name for ob in found],
                                  "error": f"{type(exc).__name__}: {exc}"}
                    continue
            rows[slug] = {"objects": [ob.name for ob in found], "frame_tiles": round(width, 3)}
            if aim:
                rows[slug]["focus"] = aim
    finally:
        (camera.location, camera.data.ortho_scale, scene.render.resolution_x,
         scene.render.resolution_y, scene.cycles.samples) = keep
    return rows

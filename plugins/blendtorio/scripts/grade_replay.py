"""Replay the body grade on `grade_taps.py`'s passes, writing every stage, with input overrides.

    blender -b <source.blend> --python-exit-code 1 -P scripts/grade_replay.py -- <passes.exr> <out-dir>
        ["Input Name=value" ...]

Opens the EXR in an empty scene beside the source scene the passes came from, the build, scene and
frame size coming from the `taps.json` beside the EXR. Rebuilds the grade group with
`forge.bl.grade.build_group` from the mask geometry the saved group recorded, at the saved
group's input values with any overrides, such as `"AO Strength=0.8"`. Writes each stage as a
display-referred PNG through the source scene's view transform: `raw`, `ao`, `side_overlay`,
`side_darken`, `grey`, `height`, `edge`, `light_a`, `light_b` and `final`, the rebuilt group's
output. `saved.png` is the saved group's own output on the same passes, so `final` against
`saved` isolates a change in `build_group` and `saved` against the production frame isolates the
render. The light groups are written as `lg_<group>.png` and the AO, diffuse and glossy colour as
`pass_<name>.png`; `replay.json` records the values and geometry. Nothing is saved to the blend.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forge import entities  # noqa: E402
from forge.bl import grade, rig  # noqa: E402

STAGES = ("ao", "side_overlay", "side_darken", "grey", "height", "edge", "light_a", "light_b")
INPUTS = (("Image", "Image"), ("Alpha", "Alpha"), ("AO", "AO"), ("Normal", "Normal"),
          ("Position", "Position"), ("Depth", "Depth"), (grade.UNGRADED, "Ungraded"))
ALIASES = {"Image": "Combined", "AO": "Ambient Occlusion", "DiffCol": "Diffuse Color",
           "GlossCol": "Glossy Color"}


def overrides(pairs: list[str]) -> dict[str, float]:
    """`name=value` pairs naming the grade group's tunable inputs."""
    names = dict(grade.PARAMETERS)
    out = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or name not in names:
            raise SystemExit(f"override {pair!r} must be one of {sorted(names)}=<number>")
        out[name] = float(value)
    return out


def taps_record(exr: Path) -> dict:
    """`grade_taps.py`'s record beside the EXR. Blender reads no size from a multilayer EXR until
    it composites one, so the frame's size comes from here."""
    path = exr.with_name("taps.json")
    if not path.is_file():
        raise SystemExit(f"{path} is missing; render the passes with scripts/grade_taps.py")
    return json.loads(path.read_text(encoding="utf-8"))


def source_scene(record: dict):
    """The scene the passes were rendered from. A `taps.json` from before it named one takes the
    build's declared scene, else the active scene."""
    declared = (record.get("scene")
                or getattr(entities.load(record["build"]).SPEC.source, "scene", None))
    return bpy.data.scenes[declared] if declared else bpy.context.scene


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1:]
    exr, out = Path(argv[0]).resolve(), Path(argv[1])
    changed = overrides(argv[2:])
    out.mkdir(parents=True, exist_ok=True)
    record = taps_record(exr)
    src = source_scene(record)
    node = grade._group_node(src)
    if node is None:
        raise SystemExit(f"scene {src.name!r} has no forge grade to replay")
    saved = node.node_tree
    # build_group replaces any group named GROUP, which may be the saved one.
    saved.name = grade.GROUP + "_saved"
    values = {s.name: s.default_value for s in node.inputs if s.name in dict(grade.PARAMETERS)}
    values.update(changed)
    recorded = saved.get(grade.MARK)
    if recorded is not None:
        shape = json.loads(recorded)
    else:
        subjects = [ob for ob in rig.subject_objects() if ob.type == "MESH"]
        shape = {**grade.AUTHORED, "facing": grade.camera_facing(src),
                 "depth": grade.subject_depth(src, subjects)}

    image = bpy.data.images.load(str(exr))
    sc = bpy.data.scenes.new("replay")
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.render.resolution_x, sc.render.resolution_y = record["resolution"]
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = True
    for attr in ("view_transform", "look", "exposure", "gamma"):
        setattr(sc.view_settings, attr, getattr(src.view_settings, attr))
    sc.display_settings.display_device = src.display_settings.display_device
    settings = sc.render.image_settings
    settings.media_type, settings.file_format = "IMAGE", "PNG"
    settings.color_mode, settings.color_depth = "RGBA", "8"

    taps: dict = {}
    group = grade.build_group(shape, taps)
    tree = bpy.data.node_groups.new("replay", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    sc.compositing_node_group = tree
    sc.render.use_compositing = True
    img = tree.nodes.new("CompositorNodeImage")
    img.image = image
    img.layer = "ViewLayer"
    outs = {o.name: o for o in img.outputs if o.enabled}
    for want, alt in ALIASES.items():
        if want not in outs and alt in outs:
            outs[want] = outs[alt]
    nodes = {}
    for key, tree_ in (("final", group), ("saved", saved)):
        n = tree.nodes.new("CompositorNodeGroup")
        n.node_tree = tree_
        for source, target in INPUTS:
            if source in outs and n.inputs.get(target) is not None:
                tree.links.new(outs[source], n.inputs[target])
        for name, value in values.items():
            if n.inputs.get(name) is not None:
                n.inputs[name].default_value = value
        nodes[key] = n
    inner_out = next(n for n in group.nodes if n.bl_idname == "NodeGroupOutput")
    inner_in = next(n for n in group.nodes if n.bl_idname == "NodeGroupInput")
    final = inner_out.inputs["Image"].links[0].from_socket
    # A stage or a pass takes the render's alpha. The group's own output keeps its alpha, as the
    # production compositor writes it.
    alpha = tree.nodes.new("CompositorNodeSetAlpha")
    alpha.inputs["Type"].default_value = "Replace Alpha"
    tree.links.new(outs["Alpha"], alpha.inputs["Alpha"])
    result = tree.nodes.new("NodeGroupOutput").inputs["Image"]

    def shot(name, socket, node=None, whole=False):
        if node is not None:
            if socket is not None:
                for link in list(inner_out.inputs["Image"].links):
                    group.links.remove(link)
                group.links.new(socket, inner_out.inputs["Image"])
            socket = node.outputs["Image"]
        if whole:
            tree.links.new(socket, result)
        else:
            tree.links.new(socket, alpha.inputs["Image"])
            tree.links.new(alpha.outputs[0], result)
        sc.render.filepath = str(out / (name + ".png"))
        bpy.ops.render.render(write_still=True, scene=sc.name)

    for key, socket in {"raw": inner_in.outputs["Image"], **{k: taps[k] for k in STAGES}}.items():
        shot(key, socket, nodes["final"])
    shot("final", final, nodes["final"], whole=True)
    shot("saved", None, nodes["saved"], whole=True)
    for name, socket in outs.items():
        if name.startswith("Combined_"):
            shot("lg_" + name.split("_", 1)[1], socket)
        elif name in ("AO", "DiffCol", "GlossCol"):
            shot("pass_" + name, socket)
    replay = {"exr": str(exr), "taps": record, "scene": src.name, "values": values,
              "overrides": changed, "geometry": shape, "geometry_recorded": recorded is not None,
              "ungraded": grade.UNGRADED in outs, "files": sorted(os.listdir(out))}
    (out / "replay.json").write_text(json.dumps(replay, indent=2, default=list), encoding="utf-8")
    print("GRADE_REPLAY", json.dumps({k: replay[k] for k in ("values", "ungraded", "geometry_recorded")}))


if __name__ == "__main__":
    main()

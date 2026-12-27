"""Which object each pixel of a build's base pass shows, at one frame.

    blender -b <source.blend> --python-exit-code 1 -P scripts/object_ids.py -- <build> <out-dir>
        [--frame N] [--variant NAME]

Prepares the open source as `grade_taps.py` does, gives every subject its own pass index in name
order from 1, renders the object-index pass through the production base pass at one sample and
writes `ids.png`, the index's low byte in red and high byte in green, 0 where no subject shows,
with `ids.json` naming each index. `grade_compare.py regions` reads both. Nothing is saved to
the blend.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from grade_taps import ROOT, parse, setup  # noqa: E402,F401
from forge.bl import render as R, rig  # noqa: E402


def main() -> None:
    args = parse(sys.argv[sys.argv.index("--") + 1:], outputs=False)
    args.out.mkdir(parents=True, exist_ok=True)
    spec, sc, record = setup(args.build, args.frame, 1, args.variant)
    names = {}
    for i, ob in enumerate(sorted(rig.subject_objects(), key=lambda o: o.name), start=1):
        ob.pass_index = i
        names[i] = ob.name
    sc.view_layers[0].use_pass_object_index = True
    sc.cycles.use_denoising = False
    sc.render.film_transparent = True
    sc.render.dither_intensity = 0.0

    tree = bpy.data.node_groups.new("forge_object_ids", "CompositorNodeTree")
    tree.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    layers = tree.nodes.new("CompositorNodeRLayers")
    layers.scene = sc

    def math(op, a, b):
        n = tree.nodes.new("ShaderNodeMath")
        n.operation = op
        for k, v in enumerate((a, b)):
            if isinstance(v, bpy.types.NodeSocket):
                tree.links.new(v, n.inputs[k])
            else:
                n.inputs[k].default_value = v
        return n.outputs[0]

    index = layers.outputs["Object Index"]
    low = math("DIVIDE", math("FLOORED_MODULO", index, 256.0), 255.0)
    high = math("DIVIDE", math("FLOOR", math("DIVIDE", index, 256.0), 0.0), 255.0)
    combine = tree.nodes.new("CompositorNodeCombineColor")
    tree.links.new(low, combine.inputs["Red"])
    tree.links.new(high, combine.inputs["Green"])
    combine.inputs["Blue"].default_value = 0.0
    combine.inputs["Alpha"].default_value = 1.0
    tree.links.new(combine.outputs[0], tree.nodes.new("NodeGroupOutput").inputs["Image"])
    sc.compositing_node_group = tree
    sc.render.use_compositing = True
    settings = sc.render.image_settings
    settings.media_type, settings.file_format = "IMAGE", "PNG"
    settings.color_mode, settings.color_depth = "RGBA", "8"
    sc.render.filepath = str(args.out / "ids.png")
    with R._pass("base", spec):
        # Raw only once the pass has checked the scene's surfaces against its own view.
        view = sc.view_settings
        view.view_transform, view.look, view.exposure, view.gamma = "Raw", "None", 0.0, 1.0
        sc.frame_set(int(record["source_frame"]), subframe=record["source_frame"] % 1)
        bpy.ops.render.render(write_still=True)
    (args.out / "ids.json").write_text(json.dumps({**record, "ids": names}, indent=0), encoding="utf-8")
    print("OBJECT_IDS", len(names))


if __name__ == "__main__":
    main()

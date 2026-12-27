"""The base pass of a graded build's source at one frame, rendered to a multilayer EXR for
`grade_replay.py`.

    blender -b <source.blend> --python-exit-code 1 -P scripts/grade_taps.py -- <build> <out-dir>
        [--frame N] [--samples N] [--occlusion METRES] [--variant NAME]

Prepares the open source as the production render does (the build's declared scene, extend hook
and render metadata, `rig.apply`, the base camera and frame) and renders the output frame N,
default 0, once through the production base pass (`forge.bl.render._pass`) at 128 samples.
`passes.exr` carries the lit image, the grade's input passes, the `UNGRADED` AOV when the source
has it, the lit image split by light group (the sun, each fill and the world) and the diffuse and
glossy colour. The base PNG the same render composites is `base.png`, and `taps.json` records
the source, scene, frame, occlusion distance and the saved grade's values. `--occlusion` replaces the
world's occlusion distance for this render. Nothing is saved to the blend.

The source is the blend Blender opened, so a candidate renders against the build's contract
without being pinned; `taps.json` says whether its digest is the pinned one.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from forge import entities  # noqa: E402
from forge.bl import grade, render as R, rig  # noqa: E402
from forge.bl.sources import apply_render_metadata  # noqa: E402
from forge.sources import BlendSource, select, sha256  # noqa: E402


def parse(argv: list[str], *, outputs: bool = True) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="grade_taps")
    ap.add_argument("build", help="build id, such as my-building")
    ap.add_argument("out", type=Path, help="output directory")
    ap.add_argument("--frame", type=int, default=0, help="output frame index of the base pass")
    ap.add_argument("--samples", type=int, default=128)
    ap.add_argument("--variant", default=None, help="source variant a VariantSource selects")
    if outputs:
        ap.add_argument("--occlusion", type=float, default=None,
                        help="world occlusion distance in metres for this render")
    return ap.parse_args(argv)


def setup(build: str, frame: int, samples: int, variant: str | None = None):
    """The build's spec on the open source, prepared and framed for its base pass at `frame`."""
    spec = entities.load(build).SPEC
    if spec.directions:
        raise SystemExit(f"{build} declares directions; the grade suits one fixed view")
    source = select(spec.source, variant)
    if not isinstance(source, BlendSource) or source.mode != "open-scene":
        raise SystemExit(f"{build} has no open-scene blend source to replay")
    path = Path(bpy.data.filepath)
    if not path.is_file():
        raise SystemExit("open the source blend: blender -b <source.blend> -P scripts/grade_taps.py")
    sc = bpy.context.scene
    if source.scene:
        sc = bpy.data.scenes.get(source.scene)
        if sc is None:
            raise SystemExit(f"{path.name} has no scene {source.scene!r}, which {build} declares")
        bpy.context.window.scene = sc
    spec = dataclasses.replace(spec, source=source)
    if source.preservation == "extend":
        entities.load(build).extend_source(spec)
    apply_render_metadata(spec)
    rig.apply(spec, samples=samples)
    g = R.geometry(spec, "base")
    rig.camera(spec, pass_name="base")
    sc.render.resolution_x, sc.render.resolution_y = g.res_x, g.res_y
    sc.render.resolution_percentage = 100
    digest = sha256(path).upper()
    identity = {"build": build, "source": str(path), "source_sha256": digest,
                "scene": sc.name,
                "pinned": digest == source.expected_sha256.upper(),
                "frame": frame, "source_frame": spec.source_position(frame, "base"),
                "samples": samples, "resolution": [g.res_x, g.res_y]}
    return spec, sc, identity


def light_groups(sc) -> list[str]:
    """One light group per rig light and one for the world; the Combined pass is unchanged."""
    layer = sc.view_layers[0]
    lights = {"sun": [bpy.data.objects[rig.SUN]], **{ob.name.lower(): [ob] for ob in rig.fills()}}
    for name, obs in {**lights, "world": []}.items():
        if name not in layer.lightgroups:
            layer.lightgroups.add(name=name)
        for ob in obs:
            ob.lightgroup = name
    sc.world.lightgroup = "world"
    return sorted(layer.lightgroups.keys())


def main() -> None:
    args = parse(sys.argv[sys.argv.index("--") + 1:])
    args.out.mkdir(parents=True, exist_ok=True)
    spec, sc, record = setup(args.build, args.frame, args.samples, args.variant)
    if args.occlusion is not None:
        sc.world.light_settings.distance = args.occlusion
    layer = sc.view_layers[0]
    layer.use_pass_diffuse_color = True
    layer.use_pass_glossy_color = True
    record["light_groups"] = light_groups(sc)
    node = grade._group_node(sc)
    record["grade"] = None if node is None else {
        "group": node.node_tree.name,
        "values": {s.name: s.default_value for s in node.inputs if s.name in dict(grade.PARAMETERS)}}
    record["occlusion_m"] = sc.world.light_settings.distance
    settings = sc.render.image_settings
    settings.media_type = "MULTI_LAYER_IMAGE"
    settings.file_format = "OPEN_EXR_MULTILAYER"
    settings.color_depth = "32"
    sc.render.filepath = str(args.out / "passes.exr")
    with R._pass("base", spec):
        sc.frame_set(int(record["source_frame"]), subframe=record["source_frame"] % 1)
        rig.validate_preserved_sun(spec, "base")
        bpy.ops.render.render(write_still=True)
        result = bpy.data.images["Render Result"]
        settings.media_type, settings.file_format = "IMAGE", "PNG"
        settings.color_mode, settings.color_depth = "RGBA", "8"
        result.save_render(str(args.out / "base.png"), scene=sc)
    (args.out / "taps.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print("GRADE_TAPS", json.dumps(record))


if __name__ == "__main__":
    main()

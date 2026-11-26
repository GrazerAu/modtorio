"""Write a build's source in the standard scene to a disposable .blend for authoring.

    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --build calib_tank
        [--source <candidate.blend>] [--out <file.blend>] [--samples N]
    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --empty --build clay-kiln
        --tiles 3 3 [--height 1.5] --out <bundle>/clay-kiln.blend
    blender -b --python-exit-code 1 -P scripts/standard_scene.py -- --empty --item --build jar
        --out <bundle>/jar.blend

Internal; run it through `forge scene standard`, and `--empty` through `forge new`, which writes
a new build's first master: the standard rig for the footprint and no model. Otherwise it loads the build's source, or a saved candidate
inside its bundle, the way the render stages load the first view, applies the standard rig
(`forge.bl.rig.apply`: camera, sun, fill, world, ground and render settings, all `FORGE_*`
objects) and saves the result. Open that file to author against the camera and light the sprite
renders with, then save the work as a candidate in the bundle for `forge review`.

The output never replaces a declared source or the candidate it was made from. The default is
`<store>/work/<id>/standard-scene.blend`, which each run replaces.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import os
from pathlib import Path
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import bpy  # noqa: E402

import run  # noqa: E402
from forge import entities, paths  # noqa: E402
from forge.bl import rig  # noqa: E402
from forge.sources import BlendSource, ProceduralSource, paths as source_paths, sha256  # noqa: E402
from forge.views import resolve as resolve_views  # noqa: E402


def _empty_item(a: argparse.Namespace) -> int:
    """A new item master (`forge new --class item`): the item camera, sun, fill and world framed
    on a 1 m box at the origin, and no model. The render frames every pose on its own subject."""
    from forge import cameras, item as itemmod, scene as standard

    if not a.out:
        raise SystemExit("[scene] --empty --item needs --out")
    out = Path(a.out).resolve()
    if out.exists():
        raise SystemExit(f"[scene] refusing to replace {out}")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    camera = cameras.ITEM.camera
    values = standard.engine_defaults()
    corners = [(x, y, z) for x in (-0.5, 0.5) for y in (-0.5, 0.5) for z in (0.0, 1.0)]
    rig.world(values=values)
    rig.sun(light=camera.sun, values=values)
    rig.item_fill((0.0, 0.0, 0.5), 1.0, values=values)
    rig.render_settings(None, samples=a.samples, res=(itemmod.RESOLUTION, itemmod.RESOLUTION))
    rig.item_camera(corners, 0.0, camera.tilt_deg, itemmod.MARGIN)
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print(f"[scene] {a.build}: empty item scene written to {out}")
    return 0


def _empty(a: argparse.Namespace) -> int:
    from forge.contract import EntitySpec

    if a.item:
        return _empty_item(a)
    if not a.tiles or not a.out:
        raise SystemExit("[scene] --empty needs --tiles W D and --out")
    out = Path(a.out).resolve()
    if out.exists():
        raise SystemExit(f"[scene] refusing to replace {out}")
    spec = EntitySpec(id=a.build, tiles=tuple(a.tiles), model_height=a.height)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig.apply(spec, samples=a.samples)
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print(f"[scene] {a.build}: empty standard scene written to {out}")
    return 0


def main() -> int:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="standard_scene")
    ap.add_argument("--build", required=True)
    ap.add_argument("--source", help="a saved candidate .blend inside the build's bundle")
    ap.add_argument("--out", help="the .blend to write")
    ap.add_argument("--samples", type=int, default=128)
    ap.add_argument("--empty", action="store_true", help="no source: the rig alone, for a new master")
    ap.add_argument("--tiles", type=int, nargs=2, metavar=("W", "D"))
    ap.add_argument("--height", type=float, default=1.0)
    ap.add_argument("--item", action="store_true", help="with --empty: an item master")
    a = ap.parse_args(tail)
    if a.empty:
        return _empty(a)

    mod = run.load_build(a.build)
    spec = mod.SPEC
    root = entities.source_root(mod).resolve()
    protected = {p.resolve() for p in source_paths(spec.source, root)}
    if a.source:
        if not isinstance(spec.source, BlendSource):
            raise SystemExit("[scene] --source needs a build with one BlendSource")
        candidate = Path(a.source).resolve()
        if candidate.suffix.lower() != ".blend" or not candidate.is_file():
            raise SystemExit(f"[scene] not a saved .blend: {candidate}")
        try:
            relative = candidate.relative_to(root).as_posix()
        except ValueError:
            raise SystemExit(f"[scene] the candidate must be inside the bundle {root}")
        spec = replace(spec, source=replace(spec.source, path=relative,
                                            expected_sha256=sha256(candidate)))
        protected.add(candidate)
    out = Path(a.out).resolve() if a.out else paths.work_dir(spec.id) / "standard-scene.blend"
    if out in protected:
        raise SystemExit(f"[scene] refusing to save over a source: {out}")

    # As run.py's save path: a procedural build without authored views builds once; any other
    # build loads its first view's source.
    run.clean_scene()
    if spec.views is None and isinstance(spec.source, ProceduralSource):
        run._prepare(mod, spec)
    else:
        run._prepare(mod, spec, resolve_views(spec.views, spec.directions)[0])
    rig.apply(spec, samples=a.samples)
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(out), copy=True)
    print(f"[scene] {spec.id}: standard scene written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

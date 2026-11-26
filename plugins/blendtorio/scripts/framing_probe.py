"""Measure a built scene's screen extents over the WHOLE loop, and solve the
framing datums from them.

    blender -b -P scripts/framing_probe.py -- --build my_building

`scale` and `shift` are derived, never tuned -- but `model_height` and
`margins` are *measurements*, and this is the thing that takes them. It exists
because the numbers it produces must never be typed from memory:

  * `u = x` and `v = 0.707 * (y + z)`, so a screen bbox is closed form;
  * it walks **every frame**, because a rotating tooth, a sliding bearing and a
    shaking chassis all reach their extreme on a frame that is not frame 0 --
    framing off frame 0 clips something on frame 19 and the still looks fine;
  * it reads **evaluated** vertices, not `bound_box`: a bound box overstates a
    rotated gear by 0.05 tiles, which is 7 px of sheet bought for nothing.

Then it solves `cos45*d/2 + sin45*H = v_max` for the model height the content
actually needs, and reports the dead band each candidate leaves, so the number
that goes into the spec is the one this printed.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from math import cos, radians

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from forge import entities  # noqa: E402
from forge.contract import geometry  # noqa: E402


def main() -> None:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="framing_probe")
    ap.add_argument("--build", required=True)
    a = ap.parse_args(tail)

    mod = entities.load(a.build)
    spec = mod.SPEC

    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    mod.build(spec)

    scene = bpy.context.scene
    dg = bpy.context.evaluated_depsgraph_get()
    k = cos(radians(45.0))

    frames = max(1, spec.frames)
    best = {"v_max": (-1e9, None, None), "v_min": (1e9, None, None),
            "u_max": (-1e9, None, None), "u_min": (1e9, None, None)}
    for f in range(frames + 1):
        scene.frame_set(f)
        dg.update()
        for ob in bpy.data.objects:
            if ob.type != "MESH":
                continue
            ev = ob.evaluated_get(dg)
            me = ev.to_mesh()
            m = ev.matrix_world
            for vt in me.vertices:
                x, y, z = m @ vt.co
                v = k * (y + z)
                if v > best["v_max"][0]:
                    best["v_max"] = (v, ob.name, f)
                if v < best["v_min"][0]:
                    best["v_min"] = (v, ob.name, f)
                if x > best["u_max"][0]:
                    best["u_max"] = (x, ob.name, f)
                if x < best["u_min"][0]:
                    best["u_min"] = (x, ob.name, f)
            ev.to_mesh_clear()

    print(f"[framing] {spec.id}: {frames + 1} frames walked over evaluated "
          f"vertices")
    for key in ("v_max", "v_min", "u_max", "u_min"):
        val, name, f = best[key]
        print(f"[framing]   {key} {val:+.5f}  on {name} at frame {f}")

    d = spec.tiles[1]
    v_max = best["v_max"][0]
    # cos45*d/2 + sin45*H = v_max
    h_needed = (v_max - k * d / 2.0) / k
    print(f"[framing]   model_height NEEDED {h_needed:.5f}, "
          f"spec has {spec.model_height}")
    for cand in (round(h_needed + i * 0.01, 2) for i in range(1, 6)):
        if cand < h_needed:
            continue
        band = k * cand + k * d / 2.0 - v_max
        print(f"[framing]     model_height {cand:.2f} -> dead band "
              f"{band:.5f} tiles = {band * spec.projection.ppt:.2f} px")

    g = geometry(spec)
    # The derived frame, not the padded box: it sits on the pixel grid
    # (`forge.contract.pixel_axis`), so it is a few pixels larger and its centre
    # follows asymmetric margins.
    frame_bottom = g.v_centre - g.frame_h_tiles / 2.0
    frame_top = g.v_centre + g.frame_h_tiles / 2.0
    print(f"[framing]   frame v spans [{frame_bottom:+.5f}, {frame_top:+.5f}]")
    print(f"[framing]   content clears bottom by "
          f"{best['v_min'][0] - frame_bottom:+.5f} tiles "
          f"({(best['v_min'][0] - frame_bottom) * spec.projection.ppt:.1f} px)")
    print(f"[framing]   content clears top by "
          f"{frame_top - v_max:+.5f} tiles "
          f"({(frame_top - v_max) * spec.projection.ppt:.1f} px)")
    left, right = g.u_centre - g.frame_w_tiles / 2.0, g.u_centre + g.frame_w_tiles / 2.0
    print(f"[framing]   frame u spans [{left:+.5f}, {right:+.5f}]")
    print(f"[framing]   content clears left by "
          f"{best['u_min'][0] - left:+.5f} tiles "
          f"({(best['u_min'][0] - left) * spec.projection.ppt:.1f} px)")
    print(f"[framing]   content clears right by "
          f"{right - best['u_max'][0]:+.5f} tiles "
          f"({(right - best['u_max'][0]) * spec.projection.ppt:.1f} px)")


if __name__ == "__main__":
    main()

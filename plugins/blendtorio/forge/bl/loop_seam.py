"""Render a pass's first frame and the frame after its last, through the production pass."""

from __future__ import annotations

import time
from pathlib import Path

import bpy
import numpy as np

from .. import loop_seam
from ..contract import geometry
from . import render, rig


def _read(path: Path) -> np.ndarray:
    """An 8-bit PNG as top-down RGBA uint8."""
    img = bpy.data.images.load(str(path), check_existing=False)
    try:
        w, h = img.size
        px = np.empty(w * h * 4, np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    return np.rint(px.reshape(h, w, 4)[::-1] * 255).astype(np.uint8)


def _write_delta(first: np.ndarray, after_last: np.ndarray, path: Path) -> None:
    """The seam's per-pixel change between the shipped frames, eight times brighter, as a grey
    PNG."""
    grey = np.clip(loop_seam.delta(first, after_last) * 8, 0, 255) / 255
    h, w = grey.shape
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :3] = grey[::-1, :, None]
    img = bpy.data.images.new(path.stem, w, h, alpha=True)
    try:
        img.pixels.foreach_set(rgba.ravel())
        img.filepath_raw = str(path)
        img.file_format = "PNG"
        img.save()
    finally:
        bpy.data.images.remove(img)


def animated_passes(spec, view) -> list[str]:
    """Passes that ship more than one frame and draw something in this view."""
    return [name for name in spec.passes
            if loop_seam.pass_frames(spec, name) and name not in view.absent_passes
            and render._pass_has_subject(name)]


def measure(spec, name: str, outdir: Path) -> dict:
    """Render output frames 0 and `count` of pass `name` and compare them as they ship.

    Mirrors `render._frames` for one pass: the pass's own frame and camera, its production
    settings through `render._pass`, and the rig's samples and seed as `rig.apply` left them.
    """
    scene = bpy.context.scene
    frames = loop_seam.pass_frames(spec, name)
    g = geometry(spec, name)
    rig.camera(spec, pass_name=name)
    scene.render.resolution_x, scene.render.resolution_y = g.res_x, g.res_y
    outdir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    shots = []
    try:
        with render._entity_pass(name, spec):
            for label, frame in zip(("first", "after-last"), frames):
                scene.frame_set(frame)
                rig.validate_preserved_sun(spec, name)
                path = outdir / f"{name}-{label}-f{frame:04d}.png"
                scene.render.filepath = str(path)
                bpy.ops.render.render(write_still=True)
                shots.append(path)
    finally:
        rig.camera(spec)
        base = geometry(spec)
        scene.render.resolution_x, scene.render.resolution_y = base.res_x, base.res_y
    first, after_last = (loop_seam.as_shipped(spec, name, _read(p)) for p in shots)
    _write_delta(first, after_last, outdir / f"{name}-seam-x8.png")
    stats = loop_seam.seam(first, after_last)
    stats.update(frames=list(frames), size=[g.res_x, g.res_y], samples=scene.cycles.samples,
                 seconds=round(time.time() - started, 1), verdict=loop_seam.verdict(stats))
    return stats

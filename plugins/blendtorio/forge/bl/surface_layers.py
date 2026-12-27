"""Optional deposits on a copy of an opaque Core finish.

The caller selects the affected parts, e.g. a lubricated bearing or a cold jacket.
Each mask uses the part's geometry and anchored coordinates. Compose bottom to top
in LAYERS order so a mapping's insertion order never changes a render.
"""

from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
from math import isfinite
from numbers import Real

# Linear colour and roughness. All four deposits cover the metal beneath as dielectrics.
LAYERS = {
    "oil_stain": ((0.047, 0.023, 0.009), 0.31),
    "grease": ((0.026, 0.018, 0.009), 0.16),
    "soot": ((0.012, 0.010, 0.009), 0.95),
    "frost": ((0.205, 0.246, 0.285), 0.84),
}


def _strengths(layers):
    if layers is None:
        return {}
    if not isinstance(layers, Mapping):
        raise ValueError("layers must map layer names to strengths in [0, 1]")
    for key, value in layers.items():
        if key not in LAYERS:
            raise ValueError(f"unknown surface layer {key!r}, choose from {', '.join(LAYERS)}")
        if (isinstance(value, bool) or not isinstance(value, Real)
                or not 0 <= value <= 1 or not isfinite(value)):
            raise ValueError(f"{key} needs a finite strength in [0, 1]")
    return {key: float(layers[key]) for key in LAYERS if layers.get(key)}


def _surface(mat):
    output = mat.node_tree and mat.node_tree.get_output_node("CYCLES")
    if not output or not output.inputs["Surface"].is_linked:
        raise ValueError(f"{mat.name} needs a connected surface shader")
    return output.inputs["Surface"]


def _masks(w, strengths):
    from .materials.wear import anchored

    p = anchored(w)
    normal = w.node("ShaderNodeNewGeometry").outputs["Normal"]
    z = w.axis(normal, "Z")
    if "oil_stain" in strengths or "soot" in strengths:
        up = w.remap(z, 0.05, 0.85, smooth=True)
    keep = w.sub(1.0, w.clamp(w.part_offset("forge_clean")))
    masks = {}
    if "oil_stain" in strengths:
        # Oil pools on horizontal seats and runs in long streaks down the sides.
        side = w.sub(1.0, w.remap(w.math("ABSOLUTE", z), 0.25, 0.92))
        stretched = w.vec("MULTIPLY", p, (1.0, 1.0, 0.18))
        runs = w.remap(w.noise(stretched, 3.2, 2.0), 0.44, 0.64, smooth=True)
        pools = w.remap(w.noise(p, 1.4, 2.0), 0.35, 0.62, smooth=True)
        masks["oil_stain"] = w.math("MAXIMUM", w.mul(up, pools), w.mul(side, runs))
    if "grease" in strengths:
        # Lubricant packs into joints and leaves a thinner film on contact faces.
        seam = w.remap(w.ao(0.16), 0.94, 0.4)
        smear = w.remap(w.noise(p, 2.6, 2.0), 0.35, 0.66, smooth=True)
        masks["grease"] = w.math("MAXIMUM", seam, w.mul(smear, 0.55))
    if "soot" in strengths:
        # Ambient fallout settles on ledges and in pockets. The family's source
        # soot still follows its own firebox empties.
        pocket = w.remap(w.ao(0.26), 0.94, 0.38)
        settled = w.math("MAXIMUM", up, pocket)
        masks["soot"] = w.mul(settled, w.remap(w.noise(p, 1.8), 0.25, 0.6))
    if "frost" in strengths:
        # Condensate freezes on the cold shell. Upward faces retain more rime.
        exposure = w.add(0.36, w.mul(w.remap(z, -0.65, 0.72), 0.64))
        ice = w.remap(w.noise(p, 3.8, 2.0), 0.32, 0.58, smooth=True)
        masks["frost"] = w.mul(exposure, ice)
    return {key: w.mul(w.mul(mask, keep), strengths[key]) for key, mask in masks.items()}


def _compose(mat, strengths, moving):
    from .materials.wear import Wire

    tree = mat.node_tree
    surface = _surface(mat)
    shader = surface.links[0].from_socket
    w = Wire(tree, local=moving)
    for key, mask in _masks(w, strengths).items():
        color, roughness = LAYERS[key]
        deposit = w.node("ShaderNodeBsdfPrincipled", label=key)
        w.feed(deposit.inputs["Base Color"], color)
        if key in ("soot", "frost"):
            w.feed(deposit.inputs["Specular IOR Level"], 0.14)
        w.feed(deposit.inputs["Roughness"], roughness)
        mix = w.node("ShaderNodeMixShader", label=key)
        w.feed(mix.inputs[0], mask)
        w.feed(mix.inputs[1], shader)
        w.feed(mix.inputs[2], deposit.outputs[0])
        shader = mix.outputs[0]
        aov = w.node("ShaderNodeOutputAOV", aov_name=f"wear_fx_{key}")
        w.feed(aov.inputs["Value"], mask)
    w.feed(surface, shader)


def apply_layers(mat, layers=None, *, moving=False):
    """Return the unmodified base for zero coverage, or its shared layered copy."""
    strengths = _strengths(layers)
    if not strengths:
        return mat
    import bpy

    if "forge_layers" in mat:
        raise ValueError("supply all layers together on the base material")
    method = mat.get("forge_method")
    family = mat.get("forge_family_name")
    if method in ("pane", "glowing", "mill_paint") or family in ("glass", "emissive"):
        raise ValueError(f"{mat.name} needs its own transparency, emission or owner paint treatment")
    _surface(mat)
    # Edits in a project's overrides can keep both the name and the version.
    key = repr((mat.name, mat.get("forge_look"), mat.get("forge_spec"), moving, strengths))
    token = sha256(key.encode()).hexdigest()[:12]
    suffix = f"|fx-{token}" + ("|moving" if moving else "")
    stem = mat.name.removesuffix("|moving").encode()[:63 - len(suffix)]
    name = stem.decode(errors="ignore") + suffix
    cached = bpy.data.materials.get(name)
    if cached is not None and cached.get("forge_layers") == key:
        return cached
    copy = mat.copy()
    try:
        copy.name = name
        copy["forge_layers"] = key
        _compose(copy, strengths, moving)
        if moving:
            from .core_materials import _certified

            _certified(copy)
    except Exception:
        bpy.data.materials.remove(copy)
        raise
    return copy

"""The timber family group `FORGE_Timber` and the legacy `FORGE_WornTimber` (BRIEF C3).

One graph, moved from `forge.bl.mat.worn_timber_group`. Timber reads at game size through the
plank, not the grain: each connected island (`wear.island_ids`) gets its own weathering and value,
AO darkens the gaps and edges wear light. The legacy group keeps its rim grime, which the
wear-layer contract assigns to metal only; the family group drops it and adds source soot and the
dust mask. Material values come from `forge/materials/<id>.toml`.
"""

from __future__ import annotations

from .wear import Wire, fresh_group, luminance_range, source_soot, stack, wear_basis, worn_interface

GROUP = "FORGE_Timber"
FAMILY = "timber"
LEGACY_MASKS = ("edge", "rim", "cavity", "tar", "drip", "dirt")
MASKS = ("edge", "cavity", "tar", "drip", "dirt", "dust", "soot")

# Weathering mixes Brown Color (fresh) toward Grey Color (sun-silvered).
WORN_INPUTS = (
    ("Grey Color", (0.055, 0.048, 0.038)),
    ("Brown Color", (0.065, 0.036, 0.018)),
    ("Edge Color", (0.24, 0.20, 0.15)),
    ("Tar Color", (0.022, 0.017, 0.013)),
    ("Cavity Shade", (0.15, 0.13, 0.11)),
    ("Rim Shade", (0.55, 0.50, 0.45)),
    ("Drip Color", (0.030, 0.024, 0.018)),
    ("Dirt Color", (0.045, 0.034, 0.024)),
    ("Dust Color", (0.16, 0.14, 0.11)),
    ("Tone", 1.0),
    ("Weathering", 0.40),
    ("Plank Variation", 0.45),
    ("Centre Lift", 0.10),
    ("Grain", 0.45),
    ("Roughness", 0.85),
    ("Edge Wear", 0.75),
    ("Bevel Radius", 0.012),
    ("Rim", 0.60),
    ("Rim Radius", 0.06),
    ("Cavity", 0.90),
    ("Tar", 0.85),
    ("Tar Height", 0.60),
    ("Drip", 0.50),
    ("Dirt", 0.55),
    ("Dirt Height", 0.90),
    ("Dust", 0.15),
    ("Noise Scale", 1.0),
)

# The family group's inputs: no rim grime and no grain image, and source soot.
INPUTS = tuple(row for row in WORN_INPUTS if row[0] not in ("Rim", "Rim Shade", "Grain")) + (
    ("Soot Color", (0.012, 0.010, 0.009)),
    ("Soot", 1.0),
    ("Soot Field", 0.0),
)


def build(name=GROUP, *, grain_image=None, legacy=False):
    """Build or rebuild group `name` in place and return it.

    `legacy` builds `FORGE_WornTimber`'s graph: rim grime, the Grain input and its six
    masks. Otherwise the family graph: no rim grime, source soot, `MASKS`.

    `grain_image` (a loaded image, mapped by the default UV map) adds grain as
    value detail scaled by Grain, normalised to the image's own luminance
    range; without it the timber is grainless.
    """
    ng = fresh_group(name)
    worn_interface(ng, WORN_INPUTS if legacy else INPUTS, LEGACY_MASKS if legacy else MASKS)
    w = Wire(ng)
    i = w.node("NodeGroupInput").outputs
    out = w.node("NodeGroupOutput")
    out.location = (1400, 0)
    b = wear_basis(w, i, 0.15, "ao" if legacy else "ray")
    p, cells, edge_raw, cavity_raw = b["p"], b["cells"], b["edge_raw"], b["cavity_raw"]

    # One random per plank: per object, and per island inside a multi-plank mesh.
    info = w.node("ShaderNodeObjectInfo")
    island = w.node("ShaderNodeAttribute", attribute_type="GEOMETRY",
                    attribute_name="forge_island")
    plank = w.math("FRACT", w.add(info.outputs["Random"], island.outputs["Fac"]))
    plank2 = w.math("FRACT", w.add(w.mul(plank, 13.17), 0.37))
    weather = w.clamp(w.add(w.add(i["Weathering"], w.part_offset("forge_weather_offset")),
                            w.mul(w.sub(plank2, 0.5), 0.9)))
    wood = w.mix_color(weather, i["Brown Color"], i["Grey Color"])
    value = w.mul(w.mul(i["Tone"], w.add(1.0, w.part_offset("forge_tone_offset"))),
                  w.add(1.0, w.mul(w.sub(plank, 0.5), w.mul(i["Plank Variation"], 2.0))))
    value = w.mul(value, w.add(1.0, w.mul(w.sub(w.noise(p, cells(1.5), 2.0), 0.5), 0.3)))
    value = w.mul(value, w.add(1.0, w.mul(w.sub(1.0, b["rim_raw"]), i["Centre Lift"])))
    if legacy and grain_image is not None:
        img = w.node("ShaderNodeTexImage", image=grain_image)
        lum = w.node("ShaderNodeRGBToBW")
        w.feed(lum.inputs[0], img.outputs["Color"])
        grain = w.sub(w.remap(lum.outputs[0], *luminance_range(grain_image)), 0.5)
        value = w.mul(value, w.add(1.0, w.mul(grain, w.mul(i["Grain"], 2.0))))
    base_color = w.vec("SCALE", wood, scale=value)

    # Tar or creosote on the lowest members, with a ragged top edge.
    soak = w.add(b["z"], w.mul(w.sub(w.noise(p, cells(2.0), 3.0, 0.55), 0.5), 0.3))
    tar = w.mul(w.remap(soak, i["Tar Height"], w.sub(i["Tar Height"], 0.3)), i["Tar"])
    edge = w.mul(w.mul(edge_raw, w.remap(w.noise(p, cells(6.0), 2.0, 0.6), 0.25, 0.55)),
                 i["Edge Wear"])
    if legacy:
        grime = w.mul(w.mul(w.mul(b["rim_raw"], w.remap(w.noise(p, cells(2.0), 3.0, 0.6),
                                                        0.25, 0.65)),
                            w.add(0.55, w.mul(b["rim_low"], 0.45))), i["Rim"])
    cavity = w.mul(cavity_raw, i["Cavity"])
    drip = w.mul(w.mul(w.mul(b["shelter"], b["streak"]), b["side"]), i["Drip"])
    base = w.remap(b["z"], i["Dirt Height"], 0.0)
    dirt = w.mul(w.mul(base, i["Dirt"]),
                 w.remap(w.noise(p, cells(3.0), 3.0, 0.55), 0.3, 0.6))
    dust = w.mul(w.mul(b["up"], i["Dust"]),
                 w.remap(w.noise(p, cells(2.5), 2.0), 0.4, 0.65))

    soot = None if legacy else source_soot(w, i, p, cells)
    color, rough, _ = stack(w, base_color, i["Roughness"], 0.0, (
        (tar, i["Tar Color"], 0.55, None),
        *(((grime, i["Rim Shade"], 0.90, None, "MULTIPLY"),) if legacy else ()),
        (edge, i["Edge Color"], 0.75, None),
        (cavity, i["Cavity Shade"], 0.90, None, "MULTIPLY"),
        (drip, i["Drip Color"], 0.80, None),
        *(((soot, i["Soot Color"], 0.95, None),) if soot is not None else ()),
        (dirt, i["Dirt Color"], 0.90, None),
        (dust, i["Dust Color"], 0.90, None),
    ))
    bsdf = w.node("ShaderNodeBsdfPrincipled")
    bsdf.location = (1150, 0)
    w.feed(bsdf.inputs["Base Color"], color)
    w.feed(bsdf.inputs["Roughness"], rough)
    bsdf.inputs["Specular IOR Level"].default_value = 0.35
    w.feed(bsdf.inputs["Normal"], b["normal"])
    ng.links.new(bsdf.outputs["BSDF"], out.inputs["Shader"])
    if legacy:
        for mask, socket in zip(LEGACY_MASKS, (edge, grime, cavity, tar, drip, dirt)):
            ng.links.new(socket, out.inputs[mask.title()])
        return ng
    for mask, socket in zip(MASKS, (edge, cavity, tar, drip, dirt, dust, soot)):
        ng.links.new(socket, out.inputs[mask.title()])
    ng["forge_family"] = FAMILY
    return ng

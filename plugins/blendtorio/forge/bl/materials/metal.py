"""The metal family group `FORGE_Metal` and the legacy `FORGE_WornMetal` (BRIEF C3).

One graph, moved from `forge.bl.mat.worn_metal_group`: bare metal under a tarnish film, wear placed
by cause, and the vanilla grime layer. `build` makes either group. The legacy group keeps its nine
masks and an optional grime layer; the family group always carries the grime layer and adds the
dust, runs and settled masks the wear-layer contract names (`forge/materials/schema/layers.toml`).
Material values come from `forge/materials/<id>.toml` through `forge.bl.materials.get`.
"""

from __future__ import annotations

import bpy

from .wear import (Wire, fresh_group, grime_deposits, grime_ground, grime_runs, rgba, stack,
                   wear_basis, weather_fields, worn_interface)

GROUP = "FORGE_Metal"
FAMILY = "metal"
LEGACY_MASKS = ("edge", "rim", "cavity", "tarnish", "heat", "patina", "drip", "soot", "dirt")
MASKS = LEGACY_MASKS + ("dust", "runs", "settled", "oil")
"""The family group's masks: the legacy nine, then dust, rust runs, settled soot and oil film."""

# (socket, default). Colours are linear. Tone scales the metal colours.
WORN_INPUTS = (
    ("Bare Color", (0.50, 0.21, 0.075)),
    ("Edge Color", (0.95, 0.58, 0.33)),
    ("Tarnish Color", (0.12, 0.042, 0.018)),
    ("Tarnish Dark Color", (0.045, 0.028, 0.020)),
    ("Heat Color", (0.09, 0.03, 0.04)),
    ("Patina Color", (0.11, 0.26, 0.21)),
    ("Cavity Shade", (0.28, 0.25, 0.23)),
    ("Rim Shade", (0.42, 0.36, 0.31)),
    ("Drip Color", (0.030, 0.022, 0.016)),
    ("Soot Color", (0.012, 0.010, 0.009)),
    ("Dirt Color", (0.075, 0.055, 0.038)),
    ("Dust Color", (0.19, 0.16, 0.12)),
    ("Tone", 1.0),
    ("Variation", 0.08),
    ("Centre Lift", 0.25),
    ("Mottle", 0.25),
    ("Bare Roughness", 0.52),
    ("Tarnish", 0.85),
    ("Tarnish Roughness", 0.70),
    ("Tarnish Metallic", 1.0),
    ("Edge Polish", 0.85),
    ("Bevel Radius", 0.04),
    ("Rim", 0.85),
    ("Rim Radius", 0.10),
    ("Cavity", 0.90),
    ("Patina", 0.35),
    ("Drip", 0.40),
    ("Soot", 1.0),
    ("Heat", 0.80),
    ("Dirt", 0.60),
    ("Dirt Height", 0.90),
    ("Dust", 0.20),
    ("Dents", 0.0),
    ("Sweat", 0.0),
    ("Noise Scale", 1.0),
    ("Soot Field", 0.0),
    ("Heat Field", 0.0),
    ("Patina Field", 0.0),
    ("Leak Field", 0.0),
    ("Sweat Field", 0.0),
)

# The grime layer's inputs, linear. `Weather` scales every amount; `Per Part`
# is 0 on a turning assembly. Runs default to rust: brass and copper take
# verdigris, and lead, which neither rusts nor greens, none (a library metal's
# `runs` choice; `mat.GRIME_VERDIGRIS` and `mat.GRIME_LEAD` for the legacy group).
# `Run Water` 1 makes the run colours need water, as verdigris does: a run is
# green only where the part is wet or sweating, and a dark oxide streak
# elsewhere.
GRIME_INPUTS = (
    ("Weather", 1.0),
    ("Grime", 0.7),
    ("Runs", 0.4),
    ("Per Part", 1.0),
    ("Run Color", (0.25, 0.075, 0.042)),
    ("Run Light Color", (0.45, 0.22, 0.13)),
    ("Run Water", 0.0),
    ("Grime Color", (0.016, 0.012, 0.009)),
)

OIL_INPUTS = (
    ("Oil", 0.0),
    ("Oil Color", (0.22, 0.20, 0.18)),
    ("Oil Roughness", 0.18),
)


def build(name=GROUP, *, grime=True, masks=MASKS, family=FAMILY, shelter="ray"):
    """Build or rebuild group `name` in place and return it.

    `grime` adds the grime layer in front of the BSDF; an asset that composes the layer
    around its own finishes, as the contact chamber does, builds the legacy group
    without it. `masks` are the outputs, in order; `runs` and `settled` need the grime
    layer. `family` tags the group for `wear_sources` and the grime check; the legacy
    group passes None and stays untagged. `shelter` is `wear.wear_basis`'s: the legacy group
    keeps "ao".
    """
    ng = fresh_group(name)
    had = {item.name for item in ng.interface.items_tree if item.item_type == "SOCKET"}
    extra = (GRIME_INPUTS if grime else ()) + (OIL_INPUTS if family is not None else ())
    worn_interface(ng, WORN_INPUTS + extra, masks)
    # A socket new to the group reads 0 on the nodes already using it.
    for m in bpy.data.materials:
        for n in (m.node_tree.nodes if m.node_tree else ()):
            if n.type == "GROUP" and n.node_tree == ng:
                for sname, value in extra:
                    if sname not in had:
                        n.inputs[sname].default_value = rgba(value) if isinstance(value, tuple) else value
    w = Wire(ng)
    i = w.node("NodeGroupInput").outputs
    out = w.node("NodeGroupOutput")
    out.location = (1400, 0)
    b = wear_basis(w, i, 0.25, shelter)
    p, cells, edge_raw, cavity_raw = b["p"], b["cells"], b["edge_raw"], b["cavity_raw"]
    # The border band is uneven: heavy along some stretches, absent on others.
    # Oxide thickens round the whole border, heaviest along lower edges. Dirt
    # settles only against lower edges (STANDARD-materials section 3), so the
    # family group's rim grime keeps to the side faces' lower edges; the legacy
    # group, `family` None, keeps its grime round every border.
    border = w.mul(b["rim_raw"], w.remap(w.noise(p, cells(2.0), 3.0, 0.6), 0.25, 0.65))
    rim = w.mul(border, w.add(0.55, w.mul(b["rim_low"], 0.45)))
    settled_rim = (rim if family is None
                   else w.mul(border, w.mul(b["rim_low"], b["side"])))

    # Broad tone drift, at most 1.3 cells per tile, on top of the part's tone;
    # plate centres lift clear of their borders.
    tone = w.mul(i["Tone"], w.add(1.0, w.part_offset("forge_tone_offset")))
    drift = w.noise(p, cells(1.3), 2.0)
    tone = w.mul(tone, w.add(1.0, w.mul(w.sub(drift, 0.5), w.mul(i["Variation"], 2.0))))
    tone = w.mul(tone, w.add(1.0, w.mul(w.sub(1.0, b["rim_raw"]), i["Centre Lift"])))
    bare = w.vec("SCALE", i["Bare Color"], scale=tone)
    # Two oxides, red-brown and umber, mixed broadly: tarnished copper varies in
    # hue as well as depth.
    oxides = w.remap(w.noise(p, cells(2.5), 3.0, 0.55), 0.35, 0.65, smooth=True)
    tarnish_color = w.vec("SCALE", w.mix_color(oxides, i["Tarnish Color"],
                                               i["Tarnish Dark Color"]), scale=tone)
    heat_color = w.vec("SCALE", i["Heat Color"], scale=tone)
    edge_color = w.vec("SCALE", i["Edge Color"], scale=i["Tone"])
    rough0 = w.add(i["Bare Roughness"],
                   w.mul(w.sub(w.noise(p, cells(4.0), 2.0), 0.5), 0.16))
    # Edge wear is knocked through in stretches: thin nicks along the edge,
    # and here and there a scuff reaching a little way onto the face.
    chips = w.remap(w.noise(p, cells(3.0), 3.0, 0.6), 0.38, 0.62, smooth=True)
    nicks = w.mul(edge_raw, w.remap(w.noise(p, cells(6.0), 2.0, 0.6), 0.25, 0.5))
    scuff = w.mul(w.remap(b["rim_dev"], 0.05, 0.18),
                  w.remap(w.noise(p, cells(5.0), 2.0, 0.6), 0.5, 0.7))
    edge = w.mul(w.math("MAXIMUM", nicks, w.mul(scuff, 0.6)),
                 w.add(0.25, w.mul(chips, 0.75)))

    # Tarnish: a continuous oxide film whose depth drifts slowly, thickens in
    # cavities and toward borders, and thins on rubbed edges. Fine mottle and
    # long vertical runs, after the reviewed kiln bands, keep a face from
    # reading as one flat film. A thresholded field reads as camo.
    depth = w.add(i["Tarnish"], w.part_offset("forge_tarnish_offset"))
    oxide = w.remap(w.noise(p, cells(1.6), 3.0, 0.55), 0.25, 0.75, smooth=True)
    runs = w.mul(w.noise(p, cells(6.0), 6.0, 0.55),
                 w.noise(b["stretched"], cells(1.4), 4.0, 0.55))
    mottle = w.mul(w.sub(w.remap(runs, 0.10, 0.40), 0.5), i["Mottle"])
    film = w.mul(depth, w.add(w.add(0.2, w.mul(oxide, 0.8)), mottle))
    tarnish = w.clamp(w.add(w.add(w.add(film, w.mul(cavity_raw, 0.35)), w.mul(rim, 0.25)),
                            w.mul(edge_raw, -0.7)))

    heat = w.mul(w.mul(i["Heat Field"], i["Heat"]),
                 w.remap(w.noise(p, cells(3.0), 2.0), 0.3, 0.6))

    # Verdigris follows water. It fills joints and the seat of each fitting.
    # Where the part is wet (a source or `forge_patina_offset`), water leaks
    # over a top edge at a few places and stains the face below in tongues
    # that fade downward, and weeps from under rivets and flanges. Ledges and
    # lower edges, where dust and dirt settle, stay clear of it. Water cannot
    # stand on hot metal, so a heat source dries all of it in its reach.
    dry = w.sub(1.0, w.clamp(i["Heat Field"]))
    crevice = w.remap(w.ao(0.16), 0.92, 0.32)
    amount = w.mul(w.add(w.add(i["Patina"], w.mul(w.math("MAXIMUM", i["Patina Field"],
                                                           i["Leak Field"]), 0.8)),
                         w.part_offset("forge_patina_offset")), dry)
    wet = w.clamp(w.mul(w.sub(amount, 0.6), 1.5))
    breakup = w.add(0.55, w.mul(w.remap(w.noise(p, cells(4.0), 3.0, 0.55), 0.3, 0.7), 0.45))
    filled = w.clamp(w.mul(w.mul(w.mul(crevice, amount), breakup), 1.4))
    leak = w.remap(w.noise(p, cells(1.5), 2.0, 0.5), 0.45, 0.58, smooth=True)
    reach = w.add(0.06, w.mul(w.remap(w.noise(b["stretched"], cells(1.0), 3.0, 0.55),
                                      0.3, 0.7), 0.22))
    below = w.mul(w.mul(w.remap(b["drop"], reach, 0.0, smooth=True), b["side"]), wet)
    # A leak source is a known weeping joint, often on a pipe narrower than
    # the leak points are apart: it runs as a few narrow tongues instead.
    tongues = w.remap(w.noise(b["stretched"], cells(2.0), 2.0, 0.5), 0.42, 0.58,
                      smooth=True)
    spill = w.mul(below, w.math("MAXIMUM", leak, w.mul(tongues, i["Leak Field"])))
    weep = w.mul(w.mul(b["streak"], b["side"]),
                 w.math("MAXIMUM", w.mul(w.mul(i["Patina Field"], dry), 0.6),
                        w.mul(w.mul(b["shelter"], wet), 0.7)))
    # A part that sweats, a condenser or a cooled jacket, is wet over every
    # face rather than at its joints: condensate runs down it and leaves the
    # film in long streaks. It runs off a top face, which keeps less of it.
    # `Sweat`, `forge_sweat_offset` and sweat sources set it; 0 is dry.
    sweat = w.mul(w.clamp(w.add(w.add(i["Sweat"], i["Sweat Field"]),
                                w.part_offset("forge_sweat_offset"))), dry)
    sheet = w.mul(w.mul(sweat, w.add(0.4, w.mul(w.remap(w.noise(b["stretched"], cells(1.2), 4.0, 0.55),
                                                        0.3, 0.7), 0.6))),
                  w.sub(1.0, w.mul(b["up"], 0.5)))
    patina = w.math("MAXIMUM", w.math("MAXIMUM", w.math("MAXIMUM", filled, spill), weep), sheet)
    # Where it forms it is opaque: a faint film over dark oxide reads as grey.
    patina = w.mul(w.remap(patina, 0.12, 0.55, smooth=True), w.sub(1.0, edge_raw))

    drip = w.mul(w.mul(w.mul(b["shelter"], b["streak"]), b["side"]), i["Drip"])
    rubbed = w.sub(1.0, w.mul(edge, 0.6))
    soot = w.mul(w.math("MINIMUM", w.mul(w.mul(i["Soot Field"], i["Soot"]), w.add(
        0.75, w.mul(w.remap(w.noise(p, cells(4.0), 3.0, 0.55), 0.3, 0.7), 0.5))), 1.0),
        rubbed)
    base = w.remap(b["z"], i["Dirt Height"], 0.0)
    dirt = w.mul(w.mul(w.mul(base, i["Dirt"]),
                       w.remap(w.noise(p, cells(3.0), 3.0, 0.55), 0.3, 0.6)), rubbed)
    dust = w.mul(w.mul(b["up"], i["Dust"]),
                 w.remap(w.noise(p, cells(2.5), 2.0), 0.4, 0.65))
    cavity = w.mul(cavity_raw, i["Cavity"])
    polish = w.math("MAXIMUM", w.sub(rough0, w.mul(i["Edge Polish"], 0.22)), 0.25)

    rim_grime = w.mul(settled_rim, i["Rim"])
    color, rough, metal = stack(w, bare, rough0, 1.0, (
        (tarnish, tarnish_color, i["Tarnish Roughness"], i["Tarnish Metallic"]),
        (heat, heat_color, 0.55, 1.0),
        (rim_grime, i["Rim Shade"], 0.80, None, "MULTIPLY"),
        (w.mul(edge, i["Edge Polish"]), edge_color, polish, 1.0),
        (patina, i["Patina Color"], 0.82, 0.0),
        (cavity, i["Cavity Shade"], 0.80, None, "MULTIPLY"),
        (drip, i["Drip Color"], 0.45, 0.0),
        (soot, i["Soot Color"], 0.95, 0.0),
        (dirt, i["Dirt Color"], 0.90, 0.0),
        (dust, i["Dust Color"], 0.90, 0.0),
    ))
    if grime:
        f = weather_fields(w, p, i["Per Part"], "forge_clean")
        amt = lambda name: w.mul(i[name], i["Weather"])
        # A run that needs water takes the run colours where the patina's
        # water stands and the dark oxide colours elsewhere.
        damp = w.sub(1.0, w.mul(i["Run Water"], w.sub(1.0, w.clamp(w.math("MAXIMUM", wet, sweat)))))
        color, rough, metal, run_masks = grime_runs(
            w, f, color, rough, metal, runs=amt("Runs"), soot=amt("Grime"),
            run_color=w.mix_color(damp, i["Tarnish Dark Color"], i["Run Color"]),
            run_light=w.mix_color(damp, i["Tarnish Color"], i["Run Light Color"]),
            grime_color=i["Grime Color"], per_part=i["Per Part"])
        color, rough, metal, deposit_masks = grime_deposits(
            w, f, color, rough, metal, grime=amt("Grime"), grime_color=i["Grime Color"])
        color, _ = grime_ground(w, f, color, i["Weather"])
    if family is not None:
        oil_crevice = w.remap(w.ao(0.14), 0.90, 0.35)
        oil_break = w.add(0.45, w.mul(w.remap(w.noise(p, cells(3.5), 3.0, 0.55), 0.25, 0.72), 0.55))
        oil = w.clamp(w.mul(w.mul(oil_crevice, oil_break), i["Oil"]))
        color, rough, metal = stack(w, color, rough, metal, (
            (oil, i["Oil Color"], i["Oil Roughness"], 0.15, "MULTIPLY"),
        ))
    bsdf = w.node("ShaderNodeBsdfPrincipled")
    bsdf.location = (1150, 0)
    w.feed(bsdf.inputs["Base Color"], color)
    w.feed(bsdf.inputs["Roughness"], rough)
    w.feed(bsdf.inputs["Metallic"], metal)
    # Soft dents: broad shallow hollows a soft metal takes from knocks and its
    # own weight, a few to the metre so each spans several pixels at game size.
    # They bend the shading only; the edge and rim masks keep the true form.
    dents = w.node("ShaderNodeBump")
    dents.inputs["Distance"].default_value = 0.04
    w.feed(dents.inputs["Strength"], i["Dents"])
    w.feed(dents.inputs["Height"], w.noise(p, cells(2.4), 1.0))
    w.feed(dents.inputs["Normal"], b["normal"])
    w.feed(bsdf.inputs["Normal"], dents.outputs["Normal"])
    ng.links.new(bsdf.outputs["BSDF"], out.inputs["Shader"])
    sockets = dict(zip(LEGACY_MASKS, (edge, rim_grime, cavity, tarnish, heat, patina,
                                      drip, soot, dirt)), dust=dust)
    if grime:
        sockets.update(runs=run_masks["runs"], settled=deposit_masks["settled"])
    if family is not None:
        sockets["oil"] = oil
    for mask in masks:
        ng.links.new(sockets[mask], out.inputs[mask.title()])
    ng["forge_grime"] = grime
    if family:
        ng["forge_family"] = family
    return ng

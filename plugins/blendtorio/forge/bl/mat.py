"""Procedural materials for Forge builds.

Fully node-based off **Object coordinates** -- no UVs, no image textures. Wear,
grime and grain are all node math. That is what lets the look stay consistent
across dozens of buildings: there is no per-asset texture set to author, version
or keep in sync.

Two effects do most of the work:

  grime      object-space noise darkening recesses and breaking up flat panels
  edge wear  geometry pointiness brightening convex edges, so corners catch the
             light the way a hand-polished machine does

Palette follows the mod's `DESIGN.md` section 4 and the recipe-driven dominance
rule: the primary ingredient sets about 70 percent of the surface, secondary
ingredients show up as functional accents.
"""

from __future__ import annotations

import math

import bpy

# The worn graphs and wear primitives live in forge.bl.materials; the legacy names
# stay importable from here. Names, not the package: the render fingerprint follows
# `from .materials.metal import x` to metal.py alone, so editing a family module
# leaves the legacy builds' fingerprints alone.
from .materials.metal import (  # noqa: F401
    FAMILY as _METAL_FAMILY, LEGACY_MASKS as WEAR_MASKS, WORN_INPUTS as _WORN_INPUTS,
    build as _build_metal)
from .materials.timber import (  # noqa: F401
    LEGACY_MASKS as TIMBER_MASKS, WORN_INPUTS as _TIMBER_INPUTS, build as _build_timber)
from .materials.wear import (  # noqa: F401
    WEAR_SOURCE_KINDS, WEAR_SOURCES_GROUP, WORN_METAL_GROUP, WORN_TIMBER_GROUP,
    Wire as _Wire, anchor_objects, fresh_group as _fresh_group, grime_deposits, grime_ground,
    grime_runs, group_material as _group_material, interface as _interface, island_ids,
    rgba as _rgba, wear_sources, weather_fields)

# Defaults of the functions below and the colours builds still import. A material's values
# belong to its file in forge/materials/ (STANDARD-materials M1); add none here.
COPPER = (0.596, 0.271, 0.098, 1.0)         # #C57842
BRASS_POLISHED = (0.646, 0.502, 0.196, 1.0)
STONE = (0.230, 0.226, 0.216, 1.0)
TIMBER = (0.300, 0.175, 0.095, 1.0)         # main partner to stone
SOOT = (0.035, 0.032, 0.030, 1.0)
EMBER = (1.0, 0.324, 0.055, 1.0)
RADIUM = (1.0, 0.847, 0.271, 1.0)           # warm yellow, never green -- green
                                            # is reserved for spent/inert


def _new(name: str):
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat, None
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    return mat, nt


def _object_coords(nt):
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1200, 0)
    return tc.outputs["Object"]


def _noise(nt, coords, scale, detail, at, rough=0.55):
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.location = at
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    nt.links.new(coords, n.inputs["Vector"])
    return n


def _ramp(nt, src, lo, hi, at, invert=False):
    r = nt.nodes.new("ShaderNodeValToRGB")
    r.location = at
    e = r.color_ramp.elements
    e[0].position, e[1].position = lo, hi
    if invert:
        e[0].color, e[1].color = (1, 1, 1, 1), (0, 0, 0, 1)
    nt.links.new(src, r.inputs["Fac"])
    return r


def _math(nt, op, a, b, at):
    m = nt.nodes.new("ShaderNodeMath")
    m.location = at
    m.operation = op
    if hasattr(a, "default_value") or hasattr(a, "links"):
        nt.links.new(a, m.inputs[0])
    else:
        m.inputs[0].default_value = a
    if hasattr(b, "links") or hasattr(b, "default_value"):
        nt.links.new(b, m.inputs[1])
    else:
        m.inputs[1].default_value = b
    return m


def surface(nt, coords, *, scale=6.0, streak=0.055, cavity=0.55, wear=0.30,
            grime=0.35, ao_distance=0.16):
    """The three masks every material in this repo needs, in one place.

    Procedural-only materials are a real constraint -- no UVs, no image maps --
    and they are survivable only if all three of these are present. A single
    noise plus an edge-brighten is not a material, it is a pattern, and the eye
    names it as one immediately.

    **Multi-scale.** Three octaves at wildly different sizes: a macro drift
    that varies panel to panel, a meso patch size that reads as grime, and a
    micro tooth that only ever touches roughness. One scale gives a surface
    that is uniformly busy, which is the tell.

    **Cavity.** Pointiness below the midpoint is concave, and concave is where
    dirt collects and light does not reach. The old material used pointiness
    only to *brighten* convex edges, so every crevice was as bright as every
    face and parts read as floating beside each other rather than seated.

    **Streak.** Object coordinates squashed hard in Z before sampling, so the
    noise smears vertically and grime runs *downward* the way gravity puts it.
    Isotropic blobs are the second tell after uniform scale.

    Returns (grime_fac, cavity_fac, edge_fac, micro, meso) as output sockets.

    **`meso` is returned because it is the only octave that survives shipping,
    and `micro` is the only one that never can.** The sheet ships at 32
    px/tile, so one shipped pixel is 0.031 tiles and a feature needs about
    two of them to read as itself rather than as grey mush -- i.e. **16 cells
    per tile is the ceiling on anything meant to be seen**. `micro` is
    `scale * 7.5`, which is 60-150 cells per tile on this repo's materials:
    correct for roughness, where the point is that no two square centimetres
    share a highlight, and worthless as a bump, where the point is that the eye
    can name the surface. Drive visible relief off `meso`.
    """
    macro = _noise(nt, coords, scale * 0.26, 4.0, (-1080, 240))
    meso = _noise(nt, coords, scale, 8.0, (-1080, 60))
    micro = _noise(nt, coords, scale * 7.5, 2.0, (-1080, -680), rough=0.4)

    # Vertical smear: squash Z so the sample walks slowly up the object.
    smear = nt.nodes.new("ShaderNodeMapping")
    smear.location = (-1240, -160)
    smear.inputs["Scale"].default_value = (1.0, 1.0, max(0.01, streak))
    nt.links.new(coords, smear.inputs["Vector"])
    run = _noise(nt, smear.outputs["Vector"], scale * 1.7, 6.0, (-1080, -160))

    # Grime is the meso patch gated by the vertical run, so it appears in
    # streaks rather than in even spots, then lifted a little by macro drift.
    gm = _math(nt, "MULTIPLY", meso.outputs["Fac"], run.outputs["Fac"],
               (-880, -60))
    gm2 = _math(nt, "ADD", gm.outputs["Value"], 0.0, (-880, -220))
    nt.links.new(macro.outputs["Fac"], gm2.inputs[1])
    gm3 = _math(nt, "MULTIPLY", gm2.outputs["Value"], 0.5, (-880, -380))
    gramp = _ramp(nt, gm3.outputs["Value"], 0.30, 0.62, (-700, -60))
    grime_fac = _math(nt, "MULTIPLY", gramp.outputs["Color"], grime,
                      (-520, -60))

    # Cavity comes from real ambient occlusion, not from pointiness.
    #
    # Two reasons, and the second is the important one. Pointiness clusters
    # very tightly around 0.5 on ordinary meshes, so a ramp wide enough to look
    # sensible catches almost nothing -- a 0.32-0.495 cavity ramp measurably
    # did nothing at all. And pointiness is per-mesh *curvature*: it cannot see
    # the gap between two separate objects, which is precisely the occlusion
    # that makes an assembly read as bolted together rather than as parts
    # floating beside each other. AO traces the scene, so it does.
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.location = (-1080, -420)
    ao.samples = 8
    ao.only_local = False
    ao.inputs["Distance"].default_value = ao_distance
    cav = _ramp(nt, ao.outputs["AO"], 0.30, 0.94, (-880, -420), invert=True)
    cavity_fac = _math(nt, "MULTIPLY", cav.outputs["Color"], cavity,
                       (-700, -420))

    # Edge wear stays on pointiness: convex arrises are exactly what it is
    # good at, and AO cannot distinguish a sharp edge from a flat face.
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-1080, -560)
    edge = _ramp(nt, geo.outputs["Pointiness"], 0.502, 0.58, (-880, -560))
    edge_fac = _math(nt, "MULTIPLY", edge.outputs["Color"], wear, (-700, -560))

    return (grime_fac.outputs["Value"], cavity_fac.outputs["Value"],
            edge_fac.outputs["Value"], micro.outputs["Fac"],
            meso.outputs["Fac"])


def _mix(nt, a, b, fac, at):
    m = nt.nodes.new("ShaderNodeMixRGB")
    m.location = at
    m.blend_type = "MIX"
    if hasattr(a, "links"):
        nt.links.new(a, m.inputs["Color1"])
    else:
        m.inputs["Color1"].default_value = _rgba(a)
    if hasattr(b, "links"):
        nt.links.new(b, m.inputs["Color2"])
    else:
        m.inputs["Color2"].default_value = _rgba(b)
    nt.links.new(fac, m.inputs["Fac"])
    return m


def _wash_islands(nt, coords, base_color, wash_color, *, scale, amount,
                  lo, hi, warp, head=None, head_fade=0.18):
    """A limewash surviving as a few big irregular islands over a mud body.

    A wash applied as one flat base colour is the flattest thing a plaster
    material can do: it removes the body colour everywhere at once, so the
    whole surface is a single tone and the only variation left is the noise
    riding on it. Real limewash over mud fails in *patches* — it is renewed
    where a hand can reach, it sheets off where the wall wets, and what
    survives a few seasons is two or three large areas with mud between them.

    The mask is a coarse Voronoi thresholded on its **per-cell** value, so a
    contiguous run of cells washes together and the boundary is the cell wall
    rather than a noise contour. `scale` is cells per tile: at ~1 cell/tile a
    4-tile facade carries four or five cells and about half of them survive,
    which is the two-or-three islands the eye can name. The lookup is warped by
    a noise first, or the cell walls read as a straight-edged polygon net.

    `amount` below 1.0 leaves the body showing through the wash, which is what
    a thinned coat does; at 1.0 the islands are opaque paint.

    **`head` is a WALL HEAD, in object Z, and it exists because one extrusion is
    often a wall and a roof at once.** A limewash is renewed where a hand
    reaches, so it stops at the wall head and never crosses onto the deck above
    it -- and the deck is usually the one large +Z plane in the sprite, i.e. the
    surface p95 is made of. Without the gate, brightening the coat enough for it
    to read as a coat on the walls blows the roof at the same time. `None`
    (the default) leaves every existing caller ungated; a number fades the mask
    out over `head_fade` below it, so the coat thins toward the head rather than
    stopping on a ruled line.
    """
    warped = coords
    if warp > 0.0:
        n = _noise(nt, coords, scale * 1.8, 3.0, (-1500, 1300))
        sub = nt.nodes.new("ShaderNodeVectorMath")
        sub.operation = "SUBTRACT"
        sub.location = (-1340, 1300)
        nt.links.new(n.outputs["Color"], sub.inputs[0])
        sub.inputs[1].default_value = (0.5, 0.5, 0.5)
        mul = nt.nodes.new("ShaderNodeVectorMath")
        mul.operation = "MULTIPLY"
        mul.location = (-1180, 1300)
        nt.links.new(sub.outputs["Vector"], mul.inputs[0])
        mul.inputs[1].default_value = (warp, warp, warp)
        acc = nt.nodes.new("ShaderNodeVectorMath")
        acc.operation = "ADD"
        acc.location = (-1020, 1300)
        nt.links.new(coords, acc.inputs[0])
        nt.links.new(mul.outputs["Vector"], acc.inputs[1])
        warped = acc.outputs["Vector"]

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-860, 1300)
    vor.inputs["Scale"].default_value = scale
    vor.inputs["Randomness"].default_value = 1.0
    nt.links.new(warped, vor.inputs["Vector"])
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    bw.location = (-700, 1300)
    nt.links.new(vor.outputs["Color"], bw.inputs["Color"])
    fac = _map_range(nt, bw.outputs["Val"], lo, hi, (-540, 1300),
                     to=(0.0, amount))
    out = fac.outputs["Result"]
    if head is not None:
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        sep.location = (-700, 1520)
        nt.links.new(coords, sep.inputs["Vector"])
        gate = _map_range(nt, sep.outputs["Z"], head, head - head_fade,
                          (-540, 1520))
        out = _math(nt, "MULTIPLY", out, gate.outputs["Result"],
                    (-460, 1420)).outputs["Value"]
    return _mix(nt, base_color, wash_color, out,
                (-380, 1300)).outputs["Color"]


def metal(
    name: str,
    base_color,
    *,
    roughness: float = 0.42,
    metallic: float = 1.0,
    grime: float = 0.35,
    grime_scale: float = 6.0,
    grime_color=SOOT,
    wear: float = 0.30,
    wear_color=None,
    cavity: float = 0.60,
    cavity_color=None,
    streak: float = 0.055,
    ao_distance: float = 0.16,
    tooth: float = 0.0,
):
    """Worn metal: grime running downward, dirt in the cavities, rubbed edges.

    Three effects, and the material is dead without any one of them:

    * **Streaked grime.** Sampled through squashed object coordinates so it
      runs down the object instead of sitting in isotropic spots.
    * **Cavity darkening.** Concave geometry goes darker *and* rougher. This is
      what seats a part against its neighbour; without it every crevice is as
      bright as every face and the assembly reads as parts floating side by
      side. It was the single biggest thing missing.
    * **Edge wear.** Convex arrises go lighter and *smoother*, because that is
      where hands and tools rub metal back to bare.

    Roughness is driven by all of it plus a micro octave, so no two square
    centimetres share a highlight. A constant roughness is what makes a
    procedural surface read as plastic.
    """
    mat, nt = _new(name)
    if nt is None:
        return mat

    coords = _object_coords(nt)
    grime_fac, cavity_fac, edge_fac, micro, meso = surface(
        nt, coords, scale=grime_scale, streak=streak, cavity=cavity,
        wear=wear, grime=grime, ao_distance=ao_distance)

    base = tuple(base_color)[:3]
    if wear_color is None:
        wear_color = tuple(min(1.0, c * 1.75) for c in base) + (1.0,)
    # Cavity colour is the base gone dark and slightly warm, not black: soot
    # over iron is still iron-coloured, and crushing it to black costs the
    # material identity that has to survive game zoom.
    #
    # **It is also the cheapest place on the building to put a second hue**, and
    # that is why it is a parameter now. A cavity is AO-driven, so an explicit
    # colour here lands only on genuinely occluded pixels -- it moves the
    # sprite's hue distribution and its p5 without touching a crest, an area
    # share or a silhouette. `skills/forge/references/building-doctrine.md`
    # § Lighting asks for "ambient with colour in it"; before this the shadows
    # could only ever be the base hue
    # multiplied down, so every material in a building came out the same hue by
    # construction. Default is unchanged, so no existing material moves.
    if cavity_color is None:
        cavity_color = tuple(c * 0.34 + 0.010 for c in base) + (1.0,)
    else:
        cavity_color = _rgba(cavity_color)

    c1 = _mix(nt, _rgba(base_color), _rgba(grime_color), grime_fac, (-330, 140))
    c2 = _mix(nt, c1.outputs["Color"], _rgba(cavity_color), cavity_fac,
              (-330, -40))
    c3 = _mix(nt, c2.outputs["Color"], _rgba(wear_color), edge_fac,
              (-330, -220))

    # roughness = base + micro tooth + cavity - polish
    r0 = _math(nt, "MULTIPLY", micro, 0.16, (-520, -760))
    r1 = _math(nt, "ADD", r0.outputs["Value"], roughness - 0.08, (-360, -760))
    r2 = _math(nt, "MULTIPLY", cavity_fac, 0.26, (-520, -900))
    r3 = _math(nt, "ADD", r1.outputs["Value"], r2.outputs["Value"],
               (-200, -820))
    r4 = _math(nt, "MULTIPLY", edge_fac, 0.24, (-520, -1040))
    r5 = _math(nt, "SUBTRACT", r3.outputs["Value"], r4.outputs["Value"],
               (-40, -880))
    r5.use_clamp = True

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-160, 0)
    bsdf.inputs["Metallic"].default_value = metallic
    nt.links.new(c3.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(r5.outputs["Value"], bsdf.inputs["Roughness"])

    # Cast and wrought iron are not sheet: they carry a sand-cast orange-peel
    # and a hammered draw. Metal was the one family in this file with no normal
    # at all, so it shipped as the smoothest surface in the sprite -- which is
    # exactly backwards for the material that is meant to read as the roughest.
    # Driven off `meso` rather than `micro` for the reason in `surface`.
    if tooth > 0.0:
        bump = nt.nodes.new("ShaderNodeBump")
        bump.location = (-160, -420)
        bump.inputs["Strength"].default_value = tooth
        bump.inputs["Distance"].default_value = 0.016
        nt.links.new(meso, bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    out = nt.nodes["Material Output"]
    out.location = (120, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def stone_brick(name: str = "StoneBrick", base_color=STONE, *,
                scale: float = 5.0, mortar: float = 0.06):
    """Coursed stonework. Brick texture in object space, so it tiles with the
    model rather than with a UV layout."""
    mat, nt = _new(name)
    if nt is None:
        return mat

    coords = _object_coords(nt)

    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.location = (-900, 0)
    brick.inputs["Scale"].default_value = scale
    brick.inputs["Mortar Size"].default_value = mortar
    brick.inputs["Mortar Smooth"].default_value = 0.15
    brick.inputs["Bias"].default_value = 0.0
    brick.inputs["Brick Width"].default_value = 0.5
    brick.inputs["Row Height"].default_value = 0.25
    brick.inputs["Color1"].default_value = base_color
    brick.inputs["Color2"].default_value = tuple(
        min(1.0, c * 1.25) for c in base_color[:3]
    ) + (1.0,)
    brick.inputs["Mortar"].default_value = tuple(
        c * 0.55 for c in base_color[:3]
    ) + (1.0,)
    nt.links.new(coords, brick.inputs["Vector"])

    # 42 cells per tile is a third of a shipped pixel: it was a uniform grey
    # veil over the brick, not grit. 13 puts an aggregate lump at 0.077 tiles,
    # 2.6 shipped px -- coarse enough to read as the sharp sand it is meant to
    # be. `surface`'s 16-cells-per-tile ceiling.
    grit = nt.nodes.new("ShaderNodeTexNoise")
    grit.location = (-900, -320)
    grit.inputs["Scale"].default_value = 13.0
    grit.inputs["Detail"].default_value = 6.0
    nt.links.new(coords, grit.inputs["Vector"])

    mix = nt.nodes.new("ShaderNodeMixRGB")
    mix.location = (-620, 0)
    mix.blend_type = "OVERLAY"
    mix.inputs["Fac"].default_value = 0.34
    nt.links.new(brick.outputs["Color"], mix.inputs["Color1"])
    nt.links.new(grit.outputs["Color"], mix.inputs["Color2"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-560, -320)
    bump.inputs["Strength"].default_value = 0.45
    nt.links.new(brick.outputs["Fac"], bump.inputs["Height"])

    # The grit gets relief of its own, chained under the course joint. Mortar
    # that is only a colour is a painted line; mortar that is a rough surface
    # between two smooth ones is a joint.
    gbump = nt.nodes.new("ShaderNodeBump")
    gbump.location = (-360, -320)
    gbump.inputs["Strength"].default_value = 0.40
    gbump.inputs["Distance"].default_value = 0.020
    nt.links.new(grit.outputs["Fac"], gbump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], gbump.inputs["Normal"])

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-160, 0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.82
    nt.links.new(mix.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(gbump.outputs["Normal"], bsdf.inputs["Normal"])

    out = nt.nodes["Material Output"]
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _map_range(nt, src, lo, hi, at, to=(0.0, 1.0)):
    """Map [lo, hi] onto `to`, clamped. `_ramp`'s numeric sibling: a ColorRamp
    cannot invert its ends without swapping colours, and a stain that fades
    *downward* in Z needs `From Min > From Max`."""
    n = nt.nodes.new("ShaderNodeMapRange")
    n.location = at
    n.clamp = True
    n.inputs["From Min"].default_value = lo
    n.inputs["From Max"].default_value = hi
    n.inputs["To Min"].default_value = to[0]
    n.inputs["To Max"].default_value = to[1]
    nt.links.new(src, n.inputs["Value"])
    return n


def matte(m, level: float = 0.06):
    """Set a material's specular reflectance. Returns the material.

    **On a matte tier the SHEEN is the midtone, not the albedo** — the rule and
    its measurement are `references/modelling-materials-tone.md § On a matte tier`. Principled
    defaults `Specular IOR Level` to 0.5, a 4% white reflection sitting on top
    of whatever base colour is set, and a big dielectric plane facing the key is
    mostly that. Measured on a covered canal: albedo scaled to 0.03 of the
    palette — effectively black — still rendered median 73.5 on sheen alone.

    So matte the dielectrics (0.05–0.2: plaster, mud, reed, unglazed ceramic,
    dry timber) *before* sweeping an albedo, or the albedo is an addition rather
    than a lever. Glaze, faience, wet clay and metal keep their sheen, because
    there the sheen is what the material *is*.
    """
    for node in m.node_tree.nodes:
        if node.type != "BSDF_PRINCIPLED":
            continue
        for key in ("Specular IOR Level", "Specular"):
            if key in node.inputs:
                node.inputs[key].default_value = level
                break
    return m


# --------------------------------------------------------------------------
# The rotary kiln's firebrick, promoted
#
# A rotary kiln calibrated a red and a cream firebrick against the tone band
# and shipped them on every masonry part. The vault hearth firebox is its second
# user, and the owner asked for one brick look across the mod's masonry, so the
# graph moves here. The kiln's own `brick` is now a wrapper that passes its
# names and levers; the node graph each kiln material builds is unchanged
# (proved node for node against the pre-promotion module).
#
# The bond reads the mesh's UVs in tile units, not object coordinates: courses
# must register to the authored masonry (a plinth top, an arch springing) and
# keep full-length bricks round chamfers, which an object-space brick cannot do.
# Firing variation, dirt and soot still read object coordinates, so they stay
# attached to the part as Forge turns it.
# --------------------------------------------------------------------------

def firebrick(name: str, width: float = 0.28, shade: float = 1.0, *,
              pale: bool = False, clay=None, axial_span=None,
              end_soot: float = 0.0, lower_dirt: float = 0.0, opening=None,
              soot_origin=None, runoff=None, deposits=None):
    """Red firebrick on a UV bond of `width` by 0.18 tiles.

    `pale` gives the cream firebrick of copings and arch rings, otherwise the
    red wall brick; `shade` scales either and `clay` replaces the body colour.
    Object-space levers, all off by default:

    lower_dirt   splash dirt darkening the bottom 0.04 to 0.52 of object Z
    soot_origin  (x, z) of an opening; soot fades over 0.55 in the XZ plane
    opening      throat radius about the object's XZ origin, darkened inward
    axial_span   length of a drum whose axis `axial()` baked into local Y;
                 with `end_soot`, heat soot at both ends
    deposits     (offsets along local Y, half width): dark rims either side of
                 each drum band, with `axial_span` and `end_soot`
    runoff       (z_lo, z_hi): broad rain streaks from a coping above

    Returns the existing material unchanged when `name` is already built.
    """
    existing = bpy.data.materials.get(name)
    if existing is not None:
        return existing
    if clay is None:
        # Pale firebrick ran 7.18% of the kiln's opaque pixels above the band's
        # p95 ceiling (205) until scaled 0.75x: lit face p95 221.5 to about
        # 195, keeping the (.40, .35, .27) hue ratio, cream rather than grey.
        clay = tuple(v * shade for v in ((.30, .2625, .2025) if pale
                                         else (.23, .115, .065))) + (1,)
    m = stone_brick(name, clay, scale=1, mortar=.0055)
    nt = m.node_tree
    aggregate = next(n for n in nt.nodes
                     if n.type == 'MIX_RGB' and n.blend_type == 'OVERLAY')
    aggregate.inputs['Fac'].default_value = .16
    tc = nt.nodes.new('ShaderNodeTexCoord')
    tc.label = 'UV bond; object coordinates only drive localized age'
    b = next(n for n in nt.nodes if n.type == 'TEX_BRICK')
    joint_noise = nt.nodes.new('ShaderNodeTexNoise')
    joint_noise.inputs['Scale'].default_value = 18.0
    joint_noise.inputs['Detail'].default_value = 3.0
    nt.links.new(tc.outputs['Object'], joint_noise.inputs['Vector'])
    joint_offset = nt.nodes.new('ShaderNodeVectorMath')
    joint_offset.operation = 'SCALE'
    joint_offset.inputs['Scale'].default_value = .003 if axial_span is None else .004
    centred_noise = nt.nodes.new('ShaderNodeVectorMath')
    centred_noise.operation = 'SUBTRACT'
    centred_noise.inputs[1].default_value = (.5, .5, .5)
    nt.links.new(joint_noise.outputs['Color'], centred_noise.inputs[0])
    nt.links.new(centred_noise.outputs['Vector'] if axial_span is None
                 else joint_noise.outputs['Color'], joint_offset.inputs['Vector'])
    uneven_bond = nt.nodes.new('ShaderNodeVectorMath')
    uneven_bond.operation = 'ADD'
    nt.links.new(tc.outputs['UV'], uneven_bond.inputs[0])
    nt.links.new(joint_offset.outputs['Vector'], uneven_bond.inputs[1])
    nt.links.new(uneven_bond.outputs['Vector'], b.inputs['Vector'])
    b.inputs['Brick Width'].default_value = width
    b.inputs['Row Height'].default_value = .18
    b.inputs['Mortar Smooth'].default_value = .35
    b.inputs['Color2'].default_value = tuple(v * .78 for v in clay[:3]) + (1,)
    b.inputs['Mortar'].default_value = (.112 * shade, .078 * shade, .050 * shade, 1)
    for bump in (n for n in nt.nodes if n.type == 'BUMP'):
        if any(link.from_node == b for link in bump.inputs['Height'].links):
            bump.invert = True
            bump.inputs['Strength'].default_value = .48
            bump.inputs['Distance'].default_value = .010
        else:
            bump.inputs['Strength'].default_value = .18
            bump.inputs['Distance'].default_value = .006

    bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    source = bsdf.inputs['Base Color'].links[0].from_socket

    def math_node(op, a, b_value=None):
        node = nt.nodes.new('ShaderNodeMath')
        node.operation = op
        for index, value in enumerate((a, b_value)):
            if value is None:
                continue
            if isinstance(value, (int, float)):
                node.inputs[index].default_value = value
            else:
                nt.links.new(value, node.inputs[index])
        return node.outputs[0]

    def mapped(value, lo, hi, to_hi=1.0):
        node = nt.nodes.new('ShaderNodeMapRange')
        node.clamp = True
        node.interpolation_type = 'SMOOTHERSTEP'
        node.inputs['From Min'].default_value = lo
        node.inputs['From Max'].default_value = hi
        node.inputs['To Min'].default_value = 0.0
        node.inputs['To Max'].default_value = to_hi
        nt.links.new(value, node.inputs['Value'])
        return node.outputs['Result']

    def colour_mix(a, target, factor):
        node = nt.nodes.new('ShaderNodeMixRGB')
        node.blend_type = 'MIX'
        nt.links.new(a, node.inputs['Color1'])
        node.inputs['Color2'].default_value = target
        nt.links.new(factor, node.inputs['Fac'])
        return node.outputs['Color']

    xyz = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(tc.outputs['Object'], xyz.inputs['Vector'])
    variation = nt.nodes.new('ShaderNodeTexNoise')
    variation.inputs['Scale'].default_value = 7.0
    variation.inputs['Detail'].default_value = 3.0
    variation.inputs['Roughness'].default_value = .62
    nt.links.new(tc.outputs['Object'], variation.inputs['Vector'])
    irregular = math_node('ADD', .62,
                          math_node('MULTIPLY', variation.outputs['Fac'], .48))

    firing = nt.nodes.new('ShaderNodeTexNoise')
    firing.inputs['Scale'].default_value = 2.6
    firing.inputs['Detail'].default_value = 2.0
    firing.inputs['Roughness'].default_value = .56
    nt.links.new(tc.outputs['Object'], firing.inputs['Vector'])
    firing_fac = mapped(firing.outputs['Fac'], .34, .76, .30)
    source = colour_mix(source, (.205, .108, .064, 1), firing_fac)

    if runoff is not None:
        # Rain carries coping dirt down the wall in broad, subdued streaks.
        stretch = nt.nodes.new('ShaderNodeVectorMath')
        stretch.operation = 'MULTIPLY'
        stretch.inputs[1].default_value = (5, 5, .45)
        nt.links.new(tc.outputs['Object'], stretch.inputs[0])
        streaks = nt.nodes.new('ShaderNodeTexNoise')
        streaks.inputs['Scale'].default_value = 2
        streaks.inputs['Detail'].default_value = 1
        nt.links.new(stretch.outputs[0], streaks.inputs['Vector'])
        streak = math_node('MULTIPLY', mapped(streaks.outputs['Fac'], .48, .72, .22),
                           mapped(xyz.outputs['Z'], runoff[0], runoff[1]))
        source = colour_mix(source, (.12, .083, .048, 1), streak)

    if lower_dirt:
        low = mapped(xyz.outputs['Z'], .52, .04, lower_dirt)
        joint = math_node('MULTIPLY', b.outputs['Fac'], lower_dirt * .42)
        dirt = math_node('MINIMUM', math_node('ADD', low, joint), 1.0)
        dirt = math_node('MULTIPLY', dirt, irregular)
        source = colour_mix(source, (.105, .067, .036, 1), dirt)

    if axial_span is not None and end_soot:
        # Grading local Z would soot a drum's underside instead of its ends.
        near_front = mapped(xyz.outputs['Y'], 1.02, .02)
        near_rear = mapped(xyz.outputs['Y'], axial_span - 1.02, axial_span - .02)
        heat = math_node('MAXIMUM', near_front, near_rear)
        heat = math_node('MULTIPLY', heat, irregular)
        heat = math_node('MULTIPLY', heat, end_soot)
        source = colour_mix(source, (.090, .055, .040, 1), heat)

        if deposits is not None:
            # Axial deposits have no circumferential UV seam: local 3D values
            # stay attached to the shell through its full-turn loop.
            offsets, half_width = deposits
            rims = 0.0
            for offset in offsets:
                distance = math_node('ABSOLUTE', math_node(
                    'SUBTRACT', xyz.outputs['Y'], offset))
                edge = mapped(distance, half_width + .22, half_width, .36)
                rims = math_node('MAXIMUM', rims, edge)
            rims = math_node('MULTIPLY', rims, irregular)
            source = colour_mix(source, (.065, .043, .028, 1), rims)

    if opening is not None:
        radius2 = math_node('ADD', math_node('MULTIPLY', xyz.outputs['X'], xyz.outputs['X']),
                            math_node('MULTIPLY', xyz.outputs['Z'], xyz.outputs['Z']))
        radius = math_node('SQRT', radius2)
        # The kiln's p5 sat at 23.3 against the band's 5 to 18 until the throat
        # mix went from .62 to .82 toward near-black.
        throat = mapped(radius, opening + .42, opening, .82)
        throat = math_node('MULTIPLY', throat, irregular)
        source = colour_mix(source, (.028, .016, .011, 1), throat)

    if soot_origin is not None:
        # Carbon deposits fade away from the process opening, leaving the
        # exterior pale.
        dx = math_node('SUBTRACT', xyz.outputs['X'], soot_origin[0])
        dz = math_node('SUBTRACT', xyz.outputs['Z'], soot_origin[1])
        distance = math_node('SQRT', math_node(
            'ADD', math_node('MULTIPLY', dx, dx), math_node('MULTIPLY', dz, dz)))
        soot = math_node('MULTIPLY', mapped(distance, .55, .10, .88), irregular)
        source = colour_mix(source, (.028, .026, .023, 1), soot)

    nt.links.new(source, bsdf.inputs['Base Color'])
    roughness = math_node('ADD', .78,
                          math_node('MULTIPLY', variation.outputs['Fac'], .18))
    nt.links.new(roughness, bsdf.inputs['Roughness'])
    return matte(m, .055)


# --------------------------------------------------------------------------
# The canal's ceramic, promoted
#
# A mud canal authored a worn fired-clay material and shipped it as the whole
# visible surface of the canal. The user's in-game review of 2026-08-06 --
# "make the textures the same as the canal" -- makes the two canal structures
# its second and third users, so it moves here under the promotion rule. The
# canal's own `_ceramic_material` is now a wrapper that passes its measured
# arguments, so its node graph is unchanged; the structures pass object
# coordinates and their own height datums.
#
# The four helpers below are the canal's, copied verbatim rather than aliased
# onto this module's existing `_noise`/`_map_range`/`_mix`/`_math`: those have
# different defaults (lacunarity, ramp clamping, MixRGB vs Mix) and a promotion
# that quietly changes a node's parameters is not a promotion, it is a redesign.
# --------------------------------------------------------------------------

def _cnoise(nt, vec, scale, detail, at, roughness=0.55, lacunarity=2.0):
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.location = at
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = roughness
    n.inputs["Lacunarity"].default_value = lacunarity
    nt.links.new(vec, n.inputs["Vector"])
    return n


def _crange(nt, src, lo, hi, at, to=(0.0, 1.0)):
    r = nt.nodes.new("ShaderNodeMapRange")
    r.location = at
    r.inputs["From Min"].default_value = lo
    r.inputs["From Max"].default_value = hi
    r.inputs["To Min"].default_value = to[0]
    r.inputs["To Max"].default_value = to[1]
    r.clamp = True
    nt.links.new(src, r.inputs["Value"])
    return r


def _cmix(nt, a, b, fac, at):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "RGBA"
    n.location = at
    if isinstance(a, tuple):
        n.inputs[6].default_value = a
    else:
        nt.links.new(a, n.inputs[6])
    if isinstance(b, tuple):
        n.inputs[7].default_value = b
    else:
        nt.links.new(b, n.inputs[7])
    if isinstance(fac, float):
        n.inputs["Factor"].default_value = fac
    else:
        nt.links.new(fac, n.inputs["Factor"])
    return n


def _cmul(nt, a, b, at):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = "MULTIPLY"
    n.location = at
    nt.links.new(a, n.inputs[0])
    if isinstance(b, float):
        n.inputs[1].default_value = b
    else:
        nt.links.new(b, n.inputs[1])
    return n


def _plain_coords(nt, at=(-1900, 0)):
    """Object coordinates plus their SeparateXYZ -- the non-periodic coordinate
    source `canal_ceramic` takes when it is not on a belt.

    A structure is drawn once at one position, so it needs no tile periodicity;
    what it does need is a coordinate that varies in **z**, which the belt's
    wrapped coordinate has spent on the flow axis. Feeding a structure the
    wrapped coordinate leaves every vertical face constant down its height --
    the "stretched" read the mud canal's own docstring records.
    """
    coords = nt.nodes.new("ShaderNodeTexCoord")
    coords.location = at
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (at[0] + 170, at[1])
    nt.links.new(coords.outputs["Object"], sep.inputs["Vector"])
    return coords.outputs["Object"], sep


def canal_ceramic(name: str, v: dict, *, coords=None, crest_z: float = 0.090,
                  bed_z: float = -0.095, deep_span: float = 0.075,
                  bed_wet=(0.009, 0.019, 0.020, 1.0)):
    """Worn fired clay, the canal's own treatment. Everything is in the material.

    `v` is a treatment dict from the calling build's own variant table --
    passed in rather than named here, so the albedos, the crack structure, the
    chip density and the wear behaviour are **sampled off the canal** and cannot
    drift from what the canal ships. The shipped one is `riverclay`.

    The failure being designed against is **plastic**: uniform roughness and a
    smooth normal, which is what a single noise plus an edge-brighten gives.
    Five layers, and the ones that matter most are the last two:

    * **Body mottle** -- three octaves at wildly different scales, so the clay
      varies patch to patch as well as grain to grain.
    * **Crazing, in patches.** A Voronoi crack network *multiplied by a
      low-frequency mask*, so cracks gather where the clay is stressed and are
      absent elsewhere. Unmasked it reads as crazy paving.
    * **Chips.** Sparse Voronoi cells exposing raw unglazed body and denting the
      surface -- what makes it read as *worn* rather than as *textured*.
    * **Grit roughness**, never uniform, never smooth.
    * **Two-scale relief**: coarse forming plus a strong micro bump for tooth.

    `coords` is a callable `(nt) -> (vector_socket, separate_xyz_node)`. The
    canal passes its tile-periodic wrapped coordinate; a structure passes
    nothing and gets `_plain_coords`. `crest_z` is the height the sun-bleach
    band sits under and `bed_z` the height the silt darkening reaches up from,
    so a pier bleaches at its head and stains at its waterline the way the
    canal's rim and bed do.
    """
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.location = (620, 0)
    nt.nodes["Material Output"].location = (900, 0)
    bsdf.inputs["Metallic"].default_value = 0.0

    body, rim_c, raw_c, dark_c = v["body"], v["rim"], v["raw"], v["dark"]
    if "specular" in v:
        matte(m, v["specular"])

    vec, sep = (coords(nt) if coords is not None else _plain_coords(nt))

    macro = _cnoise(nt, vec, 3.4, 4.0, (-700, 620), roughness=0.68)
    meso = _cnoise(nt, vec, 8.0, 4.0, (-700, 420), roughness=0.55)
    micro = _cnoise(nt, vec, 26.0, 2.0, (-700, 220), roughness=0.45)

    # -- crazing, gathered into patches ----------------------------------
    craze = nt.nodes.new("ShaderNodeTexVoronoi")
    craze.location = (-700, -20)
    craze.feature = "DISTANCE_TO_EDGE"
    craze.inputs["Scale"].default_value = v["craze_scale"]
    craze.inputs["Randomness"].default_value = 1.0
    nt.links.new(vec, craze.inputs["Vector"])
    craze_line = _crange(nt, craze.outputs["Distance"], 0.0, v["craze_width"],
                         (-500, -20), to=(min(1.0, v["craze_amount"]), 0.0))
    craze_mask = _crange(nt, macro.outputs["Fac"], 0.42, 0.62, (-500, -180))
    craze_f = _cmul(nt, craze_line.outputs["Result"],
                    craze_mask.outputs["Result"], (-320, -100))

    # -- chips: sparse cells of exposed raw body -------------------------
    chip = nt.nodes.new("ShaderNodeTexVoronoi")
    chip.location = (-700, -380)
    chip.feature = "F1"
    chip.inputs["Scale"].default_value = 5.5
    chip.inputs["Randomness"].default_value = 0.95
    nt.links.new(vec, chip.inputs["Vector"])
    chip_cell = _crange(nt, chip.outputs["Distance"], 0.055, 0.020, (-500, -380),
                        to=(0.0, min(1.0, v["chip"])))
    chip_mask = _crange(nt, meso.outputs["Fac"], 0.74 - 0.24 * v["chip"],
                        0.94 - 0.24 * v["chip"], (-500, -540))
    chip_f = _cmul(nt, chip_cell.outputs["Result"], chip_mask.outputs["Result"],
                   (-320, -460))

    # -- pinholes: trapped air against the formwork -----------------------
    pin_f = None
    if v.get("pinhole", 0.0) > 0.0:
        pin = nt.nodes.new("ShaderNodeTexVoronoi")
        pin.location = (-700, -1200)
        pin.feature = "F1"
        pin.inputs["Scale"].default_value = v.get("pinhole_scale", 42.0)
        pin.inputs["Randomness"].default_value = 1.0
        nt.links.new(vec, pin.inputs["Vector"])
        pin_cell = _crange(nt, pin.outputs["Distance"], 0.020, 0.006,
                           (-500, -1200), to=(0.0, 1.0))
        pin_f = _cmul(nt, pin_cell.outputs["Result"], v["pinhole"], (-320, -1200))

    # -- height masks ----------------------------------------------------
    # The bleach must NOT be a clean band across the whole face -- that is what
    # made the canal's first rim read as one flat salmon stripe. Narrow it to
    # the top of the mass and break it with the meso octave.
    rim_band = _crange(nt, sep.outputs["Z"], crest_z - v["bleach"], crest_z,
                       (-500, 780))
    rim_m = _cmul(nt, rim_band.outputs["Result"],
                  _crange(nt, meso.outputs["Fac"], 0.36, 0.66,
                          (-500, 640)).outputs["Result"], (-320, 720))
    deep_m = _crange(nt, sep.outputs["Z"], bed_z + deep_span, bed_z, (-500, 940))

    # AO for the recess. Preferred over a z-threshold because it keeps working
    # on culvert mouths and sluices, where "in the trough" stops being a number.
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.location = (-700, -760)
    ao.samples = 12
    ao.inputs["Distance"].default_value = 0.20
    ao_f = _crange(nt, ao.outputs["AO"], 0.40, 0.96, (-500, -760), to=(0.78, 0.0))

    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-700, -980)
    wear = _crange(nt, geo.outputs["Pointiness"], 0.50, 0.62, (-500, -980))

    # -- colour ----------------------------------------------------------
    mottle = _cmix(nt, body, dark_c,
                   _crange(nt, macro.outputs["Fac"], 0.34, 0.70,
                           (-260, 620)).outputs["Result"], (-80, 620))
    grain = _cmix(nt, mottle.outputs[2],
                  tuple(min(1.0, c * 1.30) for c in body[:3]) + (1.0,),
                  _crange(nt, meso.outputs["Fac"], 0.38, 0.74,
                          (-260, 460)).outputs["Result"], (-80, 440))
    rimmed = _cmix(nt, grain.outputs[2], rim_c, rim_m.outputs["Value"],
                   (-80, 260))
    silted = _cmix(nt, rimmed.outputs[2], bed_wet, deep_m.outputs["Result"],
                   (-80, 80))
    chipped = _cmix(nt, silted.outputs[2], raw_c, chip_f.outputs["Value"],
                    (-80, -100))
    crazed = _cmix(nt, chipped.outputs[2],
                   tuple(c * 0.46 for c in body[:3]) + (1.0,),
                   craze_f.outputs["Value"], (-80, -280))
    worn_to = (raw_c if v["wear_to"] == "raw"
               else tuple(min(1.0, c * 1.20) for c in rim_c[:3]) + (1.0,))
    worn = _cmix(nt, crazed.outputs[2], worn_to,
                 _cmul(nt, wear.outputs["Result"], v["wear"],
                       (-80, -400)).outputs["Value"], (60, -320))
    shaded = _cmix(nt, worn.outputs[2],
                   tuple(c * 0.55 for c in bed_wet[:3]) + (1.0,),
                   ao_f.outputs["Result"], (140, -180))
    if pin_f is not None:
        shaded = _cmix(nt, shaded.outputs[2],
                       tuple(c * 0.70 for c in dark_c[:3]) + (1.0,),
                       pin_f.outputs["Value"], (260, -180))
    nt.links.new(shaded.outputs[2], bsdf.inputs["Base Color"])

    # -- roughness: never uniform, never smooth --------------------------
    rough = _crange(nt, micro.outputs["Fac"], 0.30, 0.70, (140, -420),
                    to=v["rough"])
    rough_chip = _cmix(nt, rough.outputs["Result"],
                       ((v["rough"][1],) * 3) + (1.0,),
                       chip_f.outputs["Value"], (320, -420))
    nt.links.new(rough_chip.outputs[2], bsdf.inputs["Roughness"])

    # -- relief: coarse forming, then real tooth -------------------------
    b_form = nt.nodes.new("ShaderNodeBump")
    b_form.location = (320, -620)
    b_form.inputs["Strength"].default_value = 0.55
    b_form.inputs["Distance"].default_value = v["form"]
    nt.links.new(macro.outputs["Fac"], b_form.inputs["Height"])

    b_chip = nt.nodes.new("ShaderNodeBump")
    b_chip.location = (440, -700)
    b_chip.inputs["Strength"].default_value = 0.85
    b_chip.inputs["Distance"].default_value = 0.030
    b_chip.invert = True
    nt.links.new(chip_f.outputs["Value"], b_chip.inputs["Height"])
    nt.links.new(b_form.outputs["Normal"], b_chip.inputs["Normal"])

    b_grit = nt.nodes.new("ShaderNodeBump")
    b_grit.location = (560, -780)
    b_grit.inputs["Strength"].default_value = 0.80
    b_grit.inputs["Distance"].default_value = v["grit"]
    nt.links.new(micro.outputs["Fac"], b_grit.inputs["Height"])
    nt.links.new(b_chip.outputs["Normal"], b_grit.inputs["Normal"])

    b_craze = nt.nodes.new("ShaderNodeBump")
    b_craze.location = (680, -860)
    b_craze.inputs["Strength"].default_value = 0.45
    b_craze.inputs["Distance"].default_value = max(
        0.008, 0.008 * 13.0 / v["craze_scale"])
    b_craze.invert = True
    nt.links.new(craze_f.outputs["Value"], b_craze.inputs["Height"])
    nt.links.new(b_grit.outputs["Normal"], b_craze.inputs["Normal"])
    last = b_craze
    if pin_f is not None:
        b_pin = nt.nodes.new("ShaderNodeBump")
        b_pin.location = (800, -940)
        b_pin.inputs["Strength"].default_value = 0.70
        b_pin.inputs["Distance"].default_value = 0.010
        b_pin.invert = True
        nt.links.new(pin_f.outputs["Value"], b_pin.inputs["Height"])
        nt.links.new(last.outputs["Normal"], b_pin.inputs["Normal"])
        last = b_pin
    nt.links.new(last.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def palm_boards(name: str, base_color, *, board: float = 0.158,
                variation: float = 0.16, seam: float = 0.55,
                grain: float = 9.0, roughness: float = 0.88,
                along: str = "y", weather=(0.26, 0.23, 0.20)):
    """Restrained palm-timber boarding. Near-flat, matte, one board at a time.

    **Written to replace `mat.timber` on a set of mud-brick gatehouses**, whose wood
    the user rejected outright on 2026-08-06 ("the wood texture is disgusting").
    The diagnosis is `references/modelling-materials.md § Texture has a frequency ceiling`
    and it is not a matter of taste: `timber` was called at `grain=38` and
    `saw=8` on sheets that ship at 32 px/tile, so the grain ran at **0.84
    shipped pixels** and the saw marks at 4. Everything below a pixel averages
    into grey mush that the eye reads as noise rather than as wood, and the
    silvering colour then speckles that mush. Three moves, all the same move --
    *fewer, bigger, deeper*:

    * **The board is the feature, not the grain.** `board` is the plank pitch in
      tiles; a seam is drawn where the coordinate crosses a board boundary, and
      the default 0.158 is 5 shipped px, which is what the gate leaves already
      are as geometry. Each board takes a deterministic per-board value shift of
      +-`variation`, so the read is a run of subtly different planks rather than
      a field of noise.
    * **Grain is 9 cells per tile**, 3.5 shipped px, under the 16/tile ceiling
      and well over the 1 px floor. It is a *gentle* modulation along the board.
    * **No silvering speckle and no saw hatching.** What is left of the wear is
      a slow drift toward `weather` on the exposed arrises, off pointiness.

    `along` names the board's long axis, so the grain runs down the board and
    the seams across it.
    """
    m, nt = _new(name)
    if nt is None:
        return m
    base = _rgba(base_color)
    coords = _object_coords(nt)

    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-1020, 0)
    nt.links.new(coords, sep.inputs["Vector"])
    # Boards are counted ACROSS their own length. A vertical gate leaf is
    # boarded across x; a horizontal beam soffit across y. Anything laid along
    # z is counted across x, which is the only free axis left.
    across = sep.outputs[{"x": "Y", "y": "X", "z": "X"}[along]]

    # -- which board is this, and where in it -----------------------------
    idx = _math(nt, "DIVIDE", across, board, (-840, 120))
    boardno = _math(nt, "FLOOR", idx.outputs["Value"], 0.0, (-680, 120))
    frac = _math(nt, "FRACT", idx.outputs["Value"], 0.0, (-680, -40))

    # Per-board value: a sine hash of the board index, so it is deterministic
    # across renders (never `random`, or the boarding crawls between frames).
    salt = _math(nt, "MULTIPLY", boardno.outputs["Value"], 12.9898, (-520, 220))
    hashed = _math(nt, "SINE", salt.outputs["Value"], 0.0, (-360, 220))
    big = _math(nt, "MULTIPLY", hashed.outputs["Value"], 43758.5453, (-200, 220))
    tone = _math(nt, "FRACT", big.outputs["Value"], 0.0, (-40, 220))

    # -- the seam: a narrow dark groove at each board edge -----------------
    # `frac` runs 0..1 across a board, so the groove is the two ends of that
    # range. One shipped pixel is 0.031 tiles; at the default pitch that is
    # 0.20 of `frac`, so the groove is kept to 0.12 either side and reads as a
    # single dark line rather than as a stripe.
    edge = _math(nt, "SUBTRACT", frac.outputs["Value"], 0.5, (-520, -40))
    edge_a = _math(nt, "ABSOLUTE", edge.outputs["Value"], 0.0, (-360, -40))
    groove = _crange(nt, edge_a.outputs["Value"], 0.38, 0.50, (-200, -40),
                     to=(0.0, seam))

    # -- grain along the board, and nothing else --------------------------
    stretch = nt.nodes.new("ShaderNodeMapping")
    stretch.location = (-1020, -320)
    scale = [1.0, 1.0, 1.0]
    scale["xyz".index(along)] = 0.16
    stretch.inputs["Scale"].default_value = tuple(scale)
    nt.links.new(coords, stretch.inputs["Vector"])
    grain_n = _cnoise(nt, stretch.outputs["Vector"], grain, 2.0, (-840, -320),
                      roughness=0.45)

    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-840, -540)
    arris = _crange(nt, geo.outputs["Pointiness"], 0.505, 0.575, (-660, -540),
                    to=(0.0, 0.30))

    pale = tuple(min(1.0, c * (1.0 + variation)) for c in base[:3]) + (1.0,)
    deep = tuple(c * (1.0 - variation) for c in base[:3]) + (1.0,)
    dark = tuple(c * 0.34 for c in base[:3]) + (1.0,)

    c1 = _cmix(nt, deep, pale, tone.outputs["Value"], (140, 220))
    c2 = _cmix(nt, c1.outputs[2], pale,
               _crange(nt, grain_n.outputs["Fac"], 0.36, 0.68, (-660, -320),
                       to=(0.0, 0.22)).outputs["Result"], (140, 40))
    c3 = _cmix(nt, c2.outputs[2], dark, groove.outputs["Result"], (140, -140))
    c4 = _cmix(nt, c3.outputs[2], _rgba(weather), arris.outputs["Result"],
               (140, -320))
    nt.links.new(c4.outputs[2], _principled(nt).inputs["Base Color"])

    bsdf = _principled(nt)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = roughness

    # Relief off the SEAM only. The groove is the one feature on this surface
    # coarse enough to survive the downsample; a grain bump at 9/tile would be
    # 3.5 px of noise on a plank that is meant to read as flat.
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (380, -300)
    bump.inputs["Strength"].default_value = 0.6
    bump.inputs["Distance"].default_value = 0.022
    bump.invert = True
    nt.links.new(groove.outputs["Result"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return matte(m, 0.05)


_PERP = {"x": ("Z", "Y"), "y": ("Z", "X"), "z": ("Y", "X")}


def _angle_about(nt, coords, axis, at):
    """0..1 sweep about `axis`, from object coordinates. Returns the socket."""
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = at
    nt.links.new(coords, sep.inputs["Vector"])
    a, b = _PERP[axis]
    ang = _math(nt, "ARCTAN2", sep.outputs[a], sep.outputs[b],
                (at[0] + 170, at[1]))
    norm = _math(nt, "DIVIDE", ang.outputs["Value"], 2.0 * math.pi,
                 (at[0] + 340, at[1]))
    turn = _math(nt, "ADD", norm.outputs["Value"], 0.5, (at[0] + 510, at[1]))
    return turn.outputs["Value"], sep


def _radius_about(nt, sep, axis, at):
    """Distance from `axis`, off an existing SeparateXYZ. Returns the socket."""
    a, b = _PERP[axis]
    sa = _math(nt, "MULTIPLY", sep.outputs[a], sep.outputs[a], at)
    sb = _math(nt, "MULTIPLY", sep.outputs[b], sep.outputs[b],
               (at[0], at[1] - 160))
    ss = _math(nt, "ADD", sa.outputs["Value"], sb.outputs["Value"],
               (at[0] + 170, at[1] - 80))
    return _math(nt, "SQRT", ss.outputs["Value"], 0.0,
                 (at[0] + 340, at[1] - 80)).outputs["Value"]


def _fmix(nt, a, b, fac, at):
    n = nt.nodes.new("ShaderNodeMix")
    n.data_type = "FLOAT"
    n.location = at
    for sock, val in ((2, a), (3, b)):
        if isinstance(val, float):
            n.inputs[sock].default_value = val
        else:
            nt.links.new(val, n.inputs[sock])
    if isinstance(fac, float):
        n.inputs[0].default_value = fac
    else:
        nt.links.new(fac, n.inputs[0])
    return n.outputs[0]


def _axis_frame(axis):
    """Orthonormal `(g, u, v)` for a grain axis given as "x"/"y"/"z" OR as an
    arbitrary 3-vector. `g` is the axis; `u`, `v` span the cross-section."""
    if isinstance(axis, str):
        g = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}[axis]
    else:
        n = math.sqrt(sum(c * c for c in axis))
        if n < 1e-9:
            raise ValueError("wood_grain: axis vector is zero-length")
        g = tuple(c / n for c in axis)
    k = min(range(3), key=lambda i: abs(g[i]))     # least-aligned basis vector
    t = [0.0, 0.0, 0.0]
    t[k] = 1.0
    d = sum(t[i] * g[i] for i in range(3))
    u = [t[i] - d * g[i] for i in range(3)]
    n = math.sqrt(sum(c * c for c in u))
    u = tuple(c / n for c in u)
    v = (g[1] * u[2] - g[2] * u[1],
         g[2] * u[0] - g[0] * u[2],
         g[0] * u[1] - g[1] * u[0])
    return g, u, v


def _dot(nt, vec, w, at):
    n = nt.nodes.new("ShaderNodeVectorMath")
    n.operation = "DOT_PRODUCT"
    n.location = at
    nt.links.new(vec, n.inputs[0])
    n.inputs[1].default_value = tuple(w)
    return n.outputs["Value"]


def _hypot(nt, a, b, at):
    sa = _math(nt, "MULTIPLY", a, a, at)
    sb = _math(nt, "MULTIPLY", b, b, (at[0], at[1] - 150))
    ss = _math(nt, "ADD", sa.outputs["Value"], sb.outputs["Value"],
               (at[0] + 160, at[1] - 75))
    return _math(nt, "SQRT", ss.outputs["Value"], 0.0,
                 (at[0] + 320, at[1] - 75)).outputs["Value"]


def wood_grain(name: str, base_color, *, late_color=None, axis="z",
               curved: bool = False, end_grain: bool = False,
               rings: float = 26.0, ring_width: float = 0.34,
               tilt_deg: float = 28.0, warp: float = 0.055,
               warp_scale: float = 2.2, fibre: float = 0.17,
               fibre_scale: float = 60.0, micro: float = 0.10,
               micro_scale: float = 3.4, segments: int = 0,
               seam: float = 0.45, seam_width: float = 0.09,
               bark: float = 0.0, bark_scale: float = 22.0,
               variation: float = 0.10, roughness: float = 0.86,
               weather=(0.30, 0.26, 0.21)):
    """Real directional wood grain: the growth lines run ALONG the member.

    Replaced `felloe_boards` and `log_timber` on 2026-08-09. Both drew grain
    from an **isotropic** noise, which has no direction at all — the eye reads
    undirected mottle on timber as *dirt*, not as wood, and no amount of colour
    work fixes it.

    Grain is a function of the member's **cross-section only**. Take the two
    coordinates across the section, `(a, b)`, and build every feature out of
    those and nothing else: anything that ignores the third coordinate is
    automatically constant *along* the member, which is what a grain line is.
    `warp` then re-introduces a slow wander off the full 3D coordinate so the
    lines are timber and not a barcode.

    **`axis` may be a named axis OR an arbitrary 3-vector**, and on real
    geometry it usually has to be the vector. A member is only axis-aligned if
    someone modelled it that way: the noria's spoke arms run at **28.1 degrees
    off object Y**, so `axis="y"` laid the grain diagonally across every arm —
    which is exactly what it looked like. **Measure the arm's long axis (PCA
    over the island, ten lines of bmesh) and pass it**; do not read it off the
    object's bounding box, which for a two-armed spoke is the box around a
    vee and points nowhere useful.

    Two ways to get `(a, b)`, which is the whole of the curved/straight split:

    * `curved=False` — `axis` is the member's length, `(a, b)` the two
      perpendiculars. Spokes, beams, the log shaft.
    * `curved=True` — `axis` is an axis of *revolution*; `a` is the radius
      about it and `b` the coordinate along it, so the grain follows the
      **arc**. A wheel rim, a hoop, a felloe.

    `tilt_deg` leans the grain across the section (plain-sawn stock, ~28) so
    the lines show on every face. At 0 the grain vanishes on one pair of faces
    — a real flat-sawn board does that, and it is almost never wanted.

    `end_grain` switches the section coordinate to the radius on faces whose
    normal runs along `axis`: concentric rings on a sawn end. A log, not a
    board.

    `segments` (curved only) adds the radial felloe joint, and **must divide
    the part's rotational fold** or the seams do not close over the loop.

    `bark` roughens and darkens the barrel — the faces `end_grain` does not
    claim. `micro` is a fine second octave that carries detail at render
    resolution without touching the ring frequency.

    **Derive `rings` from the measured section, never by eye.**
    `rings = lines / swing`, `swing = a*cos(tilt) + b*sin(tilt)` over the
    object-space section, targeting 7-9 lines on a shipped sheet. Guessed in
    one pass, the same four numbers put 31 lines across a paddle face and 2
    across a rim band.
    """
    m, nt = _new(name)
    if nt is None:
        return m
    base = _rgba(base_color)
    late = (_rgba(late_color) if late_color
            else tuple(c * 0.44 for c in base[:3]) + (1.0,))
    pale = tuple(min(1.0, c * 1.30 + 0.012) for c in base[:3]) + (1.0,)

    g, uu, vv = _axis_frame(axis)
    coords = _object_coords(nt)

    # -- the two coordinates ACROSS the section ---------------------------
    du = _dot(nt, coords, uu, (-1700, 120))
    dv = _dot(nt, coords, vv, (-1700, -40))
    if curved:
        a = _hypot(nt, du, dv, (-1540, 120))       # radius about the axis
        b = _dot(nt, coords, g, (-1700, -200))     # along the axis
    else:
        a, b = du, dv

    ta = math.radians(tilt_deg)
    ca = _math(nt, "MULTIPLY", a, math.cos(ta), (-1180, 140))
    cb = _math(nt, "MULTIPLY", b, math.sin(ta), (-1180, -20))
    cross = _math(nt, "ADD", ca.outputs["Value"], cb.outputs["Value"],
                  (-1020, 60)).outputs["Value"]

    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (-1700, -560)
    n_ax = _math(nt, "ABSOLUTE", _dot(nt, geo.outputs["Normal"], g, (-1540, -560)),
                 0.0, (-1380, -560))
    endmask = _crange(nt, n_ax.outputs["Value"], 0.55, 0.86, (-1220, -560))

    if end_grain and not curved:
        r_end = _hypot(nt, a, b, (-1180, -300))
        cross = _fmix(nt, cross, r_end, endmask.outputs["Result"], (-860, 60))

    # -- the growth lines --------------------------------------------------
    warp_n = _cnoise(nt, coords, warp_scale, 2.0, (-1560, 420), roughness=0.5)
    w0 = _math(nt, "SUBTRACT", warp_n.outputs["Fac"], 0.5, (-1380, 420))
    w1 = _math(nt, "MULTIPLY", w0.outputs["Value"], warp, (-1220, 420))
    gs = _math(nt, "ADD", cross, w1.outputs["Value"], (-700, 200))
    gi = _math(nt, "MULTIPLY", gs.outputs["Value"], rings, (-540, 200))
    gf = _math(nt, "FRACT", gi.outputs["Value"], 0.0, (-380, 200))
    ge = _math(nt, "SUBTRACT", gf.outputs["Value"], 0.5, (-220, 200))
    ga = _math(nt, "ABSOLUTE", ge.outputs["Value"], 0.0, (-60, 200))
    ring = _crange(nt, ga.outputs["Value"], 0.5 - ring_width * 0.5, 0.5,
                   (100, 200))

    # -- fine fibre: a function of the SECTION only, so it streaks along ---
    fa = _math(nt, "MULTIPLY", a, fibre_scale, (-1020, -220))
    fb = _math(nt, "MULTIPLY", b, fibre_scale, (-1020, -380))
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    comb.location = (-860, -300)
    nt.links.new(fa.outputs["Value"], comb.inputs["X"])
    nt.links.new(fb.outputs["Value"], comb.inputs["Y"])
    fib_n = _cnoise(nt, comb.outputs["Vector"], 1.0, 3.0, (-700, -300),
                    roughness=0.55)
    fib = _crange(nt, fib_n.outputs["Fac"], 0.34, 0.70, (-540, -300),
                  to=(0.0, fibre))

    # a finer second octave, for detail at render resolution
    mic_n = _cnoise(nt, comb.outputs["Vector"], micro_scale, 3.0, (-700, -460),
                    roughness=0.6)
    mic = _crange(nt, mic_n.outputs["Fac"], 0.36, 0.68, (-540, -460),
                  to=(0.0, micro))

    oi = nt.nodes.new("ShaderNodeObjectInfo")
    oi.location = (-1700, 640)
    tone = _crange(nt, oi.outputs["Random"], 0.0, 1.0, (-1520, 640),
                   to=(1.0 - variation, 1.0 + variation))

    arris = _crange(nt, geo.outputs["Pointiness"], 0.505, 0.575, (-1220, -760),
                    to=(0.0, 0.26))

    c = _cmix(nt, base, late, ring.outputs["Result"], (340, 220))
    c = _cmix(nt, c.outputs[2], pale, fib.outputs["Result"], (340, 40))
    c = _cmix(nt, c.outputs[2], late, mic.outputs["Result"], (340, -140))

    hs = nt.nodes.new("ShaderNodeHueSaturation")
    hs.location = (520, 140)
    nt.links.new(tone.outputs["Result"], hs.inputs["Value"])
    nt.links.new(c.outputs[2], hs.inputs["Color"])
    col = hs.outputs["Color"]

    rough_src = None

    if curved and segments > 0:
        ang = _math(nt, "ARCTAN2", du, dv, (-1540, 900))
        nrm = _math(nt, "DIVIDE", ang.outputs["Value"], 2.0 * math.pi, (-1380, 900))
        turn = _math(nt, "ADD", nrm.outputs["Value"], 0.5, (-1220, 900))
        idx = _math(nt, "MULTIPLY", turn.outputs["Value"], float(segments), (-1000, 900))
        frac = _math(nt, "FRACT", idx.outputs["Value"], 0.0, (-840, 900))
        edg = _math(nt, "SUBTRACT", frac.outputs["Value"], 0.5, (-680, 900))
        eda = _math(nt, "ABSOLUTE", edg.outputs["Value"], 0.0, (-520, 900))
        groove = _crange(nt, eda.outputs["Value"], 0.5 - seam_width, 0.5,
                         (-360, 900), to=(0.0, seam))
        dark = tuple(c0 * 0.30 for c0 in base[:3]) + (1.0,)
        col = _cmix(nt, col, dark, groove.outputs["Result"], (700, 260)).outputs[2]
        seam_h = groove.outputs["Result"]
    else:
        seam_h = None

    if bark > 0.0:
        # Stretch ALONG the grain axis by building the coordinate from the
        # section plus a compressed axial term -- a Mapping node cannot scale
        # along an arbitrary vector.
        along = _dot(nt, coords, g, (-1700, -1180))
        ba = _math(nt, "MULTIPLY", a, bark_scale, (-1520, -980))
        bb = _math(nt, "MULTIPLY", b, bark_scale, (-1520, -1120))
        bl = _math(nt, "MULTIPLY", along, bark_scale * 0.13, (-1520, -1260))
        bc = nt.nodes.new("ShaderNodeCombineXYZ")
        bc.location = (-1360, -1100)
        nt.links.new(ba.outputs["Value"], bc.inputs["X"])
        nt.links.new(bb.outputs["Value"], bc.inputs["Y"])
        nt.links.new(bl.outputs["Value"], bc.inputs["Z"])
        bn = _cnoise(nt, bc.outputs["Vector"], 1.0, 4.0, (-1200, -1100),
                     roughness=0.62)
        braw = _crange(nt, bn.outputs["Fac"], 0.28, 0.74, (-1040, -1100))
        barrel = _math(nt, "SUBTRACT", 1.0, endmask.outputs["Result"],
                       (-1040, -1260))
        bmask = _cmul(nt, braw.outputs["Result"], barrel.outputs["Value"],
                      (-880, -1180))
        bamt = _cmul(nt, bmask.outputs["Value"], float(bark), (-720, -1180))
        bark_col = tuple(c0 * 0.42 for c0 in base[:3]) + (1.0,)
        col = _cmix(nt, col, _rgba(bark_col), bamt.outputs["Value"],
                    (700, -120)).outputs[2]
        rough_src = bamt.outputs["Value"]
        seam_h = bamt.outputs["Value"] if seam_h is None else seam_h

    col = _cmix(nt, col, _rgba(weather), arris.outputs["Result"],
                (880, 0)).outputs[2]

    bsdf = _principled(nt)
    bsdf.location = (1120, 0)
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = 0.0
    if rough_src is None:
        bsdf.inputs["Roughness"].default_value = roughness
    else:
        rr = _math(nt, "MULTIPLY", rough_src, 0.10, (880, -300))
        r2 = _math(nt, "ADD", rr.outputs["Value"], roughness, (1000, -300))
        r2.use_clamp = True
        nt.links.new(r2.outputs["Value"], bsdf.inputs["Roughness"])

    if seam_h is not None:
        bump = nt.nodes.new("ShaderNodeBump")
        bump.location = (940, -540)
        bump.inputs["Strength"].default_value = 0.55
        bump.inputs["Distance"].default_value = 0.020
        bump.invert = True
        nt.links.new(seam_h, bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return matte(m, 0.05)


def waterline(m, *, level: float = 0.0, soak: float = 0.30, wet: float = 0.44,
              saturate: float = 1.30, algae=(0.13, 0.17, 0.09),
              band: float = 0.0, band_below: float = 0.10,
              mottle: float = 7.0,
              moss: float = 0.0, moss_level: float = None,
              moss_rise: float = 0.60, moss_scale: float = 14.0,
              moss_patch: float = 3.0,
              moss_color=(0.0075, 0.0250, 0.0090),
              moss_tip=(0.0270, 0.0520, 0.0180),
              moss_fuzz: float = 0.22, moss_shade: float = 0.55,
              moss_rough: float = 0.30,
              trail: float = 0.0, trail_from: float = None,
              trail_drop: float = 1.4, trail_freq: float = 9.0,
              trail_color=(0.030, 0.046, 0.026), trail_width: float = 0.58):
    """Darken a finished material below a WORLD height, with an optional algae
    band at the line. Wraps any material this module builds; returns it.

    **World space, and that is the entire point.** Every other coordinate in this
    module is object-local so that texture rides its part. A waterline is the one
    thing that must not: on a turning wheel the wet arc has to stay at the bottom
    of the circle while the timber moves through it. That contrast between a
    dark, just-emerged arc and a dry descending one is what makes a wheel read as
    *turning* in a single still frame, as a water wheel's brief required. Drive
    this off object coordinates and the wet patch rotates with the rim, which
    reads as a stain someone painted on the wheel.

    `soak` is the wicking height above `level` over which the wet fades out.

    `band` is the algae strength and **defaults to 0 — leave it there on
    anything that moves.** Algae is a spatial feature: it belongs on the static
    masonry a wheel turns beside, and a moving part smears it into a grey ring.

    ## `moss` vs `band`

    `band` is *algae* — a flat stripe of colour hugging the line, which is what
    a permanently submerged surface grows. `moss` is the drier thing that lives
    in the splash zone **above** the water, and it needs three properties the
    stripe does not have:

    * **A ragged top edge.** Moss retreats upward in islands, not along a
      contour. The mask thresholds a clump field against a value that *rises*
      with height, so at the bottom of the band almost every clump survives and
      at the top almost none do. A stripe with a soft gradient reads as paint;
      the raggedness is the entire realism cue.
    * **Shade preference**, off AO rather than pointiness — moss grows where a
      surface stays damp, which is the occluded corners. (Pointiness cannot see
      between two objects, and clusters too tightly to threshold; see
      `surface()`.)
    * **Relief and matte-ness.** Moss is fuzzy: it gets a Bump off its own mask
      and adds `moss_rough` to the roughness, so it does not read as a decal.

    `moss_level` is where the moss is *dense*, and it should sit **above** the
    height the engine will draw its water tile at, not on it. Everything below
    that line is covered by the tile in game, so a band centred on the true
    waterline spends most of its pixels underneath the water.

    `trail` adds vertical runoff streaks descending from `trail_from` — the lip
    a structure constantly spills over. Same moss palette, stretched into
    ribbons by scaling the noise coordinate down in z.

    No specular is touched. Wet stone wants to be glossier, but a hard sun glint
    on water is a common house-style failure, so the wetness is carried entirely by value and saturation.
    """
    nt = m.node_tree
    bsdf = _principled(nt)
    sock = bsdf.inputs["Base Color"]

    if sock.is_linked:
        src = sock.links[0].from_socket
    else:                                   # flat-coloured material: make a node
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.location = (bsdf.location[0] - 900, bsdf.location[1] + 300)
        rgb.outputs[0].default_value = sock.default_value[:]
        src = rgb.outputs[0]

    ox, oy = bsdf.location[0] - 700, bsdf.location[1] - 900

    geo = nt.nodes.new("ShaderNodeNewGeometry")
    geo.location = (ox, oy)
    wsep = nt.nodes.new("ShaderNodeSeparateXYZ")
    wsep.location = (ox + 170, oy)
    nt.links.new(geo.outputs["Position"], wsep.inputs["Vector"])   # WORLD space

    # 1 at/below `level`, 0 by `level + soak`. From Min > From Max is legal and
    # is why this uses MapRange rather than a ColorRamp.
    wet_f = _crange(nt, wsep.outputs["Z"], level + soak, level, (ox + 340, oy))

    dark = nt.nodes.new("ShaderNodeHueSaturation")
    dark.location = (ox + 340, oy + 260)
    dark.inputs["Saturation"].default_value = saturate
    dark.inputs["Value"].default_value = wet
    nt.links.new(src, dark.inputs["Color"])

    out = _cmix(nt, src, dark.outputs["Color"], wet_f.outputs["Result"],
                (ox + 560, oy + 130))

    if band > 0.0:
        # A band hugging the line: full at `level`, gone `band_below` under it
        # and `band_below * 0.6` over it. Broken up by noise so it is a growth
        # and not a painted stripe.
        d = _math(nt, "SUBTRACT", wsep.outputs["Z"], level, (ox + 340, oy - 300))
        da = _math(nt, "ABSOLUTE", d.outputs["Value"], 0.0, (ox + 500, oy - 300))
        bf = _crange(nt, da.outputs["Value"], band_below, 0.0, (ox + 660, oy - 300))
        mot = _cnoise(nt, geo.outputs["Position"], mottle, 3.0,
                      (ox + 500, oy - 520), roughness=0.6)
        mr = _crange(nt, mot.outputs["Fac"], 0.35, 0.75, (ox + 660, oy - 520))
        amt = _cmul(nt, bf.outputs["Result"], mr.outputs["Result"],
                    (ox + 830, oy - 400))
        amt2 = _cmul(nt, amt.outputs["Value"], float(band), (ox + 990, oy - 400))
        out = _cmix(nt, out.outputs[2], _rgba(algae), amt2.outputs["Value"],
                    (ox + 1160, oy + 60))

    mask = None
    if moss > 0.0:
        mz = level if moss_level is None else moss_level
        mx, my = ox, oy - 900

        # Clump field: a coarse lobe noise plus a fine one. The fine one is
        # reused as the tip/base colour break, so the light tips land on the
        # same bumps the Bump node raises.
        lobe = _cnoise(nt, geo.outputs["Position"], moss_scale, 5.0,
                       (mx, my), roughness=0.72)
        fine = _cnoise(nt, geo.outputs["Position"], moss_scale * 3.6, 3.0,
                       (mx, my - 220), roughness=0.60)
        cl0 = _cmul(nt, lobe.outputs["Fac"], 0.72, (mx + 200, my))
        cl1 = _cmul(nt, fine.outputs["Fac"], 0.28, (mx + 200, my - 220))
        craw = _math(nt, "ADD", cl0.outputs["Value"], cl1.outputs["Value"],
                     (mx + 370, my - 110))
        # Noise concentrates about its own mid level, so the raw Fac spans only
        # about 0.34-0.66 in practice. Stretch that to the full range first, or
        # every threshold below is comparing against a distribution too narrow
        # to cut cleanly.
        clump = _crange(nt, craw.outputs["Value"], 0.34, 0.66, (mx + 530, my - 110))

        # `need` is the value a clump must beat to grow here, and it climbs with
        # height, so the moss retreats upward in islands.
        #
        # **The threshold must stay INSIDE the distribution at every height.**
        # Take 1 used `clump - 0.04` at the bottom, which is under the whole
        # distribution: 100% coverage, and it rendered as a lawn.
        need = _crange(nt, wsep.outputs["Z"], mz, mz + moss_rise,
                       (mx + 200, my - 440), to=(0.28, 0.92))

        # Metre-scale patchiness. This BIASES THE THRESHOLD rather than
        # multiplying the finished mask -- take 2 multiplied it, which drags
        # every pixel toward half coverage and renders as a smooth wash with no
        # clumps at all. Penalising the threshold keeps the islands crisp and
        # merely makes them rarer in the poor patches.
        patch = _cnoise(nt, geo.outputs["Position"], moss_patch, 3.0,
                        (mx, my - 820), roughness=0.62)
        pen = _crange(nt, patch.outputs["Fac"], 0.62, 0.26, (mx + 200, my - 820),
                      to=(0.0, 0.26))
        need2 = _math(nt, "ADD", need.outputs["Result"], pen.outputs["Result"],
                      (mx + 380, my - 620))
        d = _math(nt, "SUBTRACT", clump.outputs["Result"], need2.outputs["Value"],
                  (mx + 700, my - 260))
        mh = _crange(nt, d.outputs["Value"], -0.03, 0.035, (mx + 860, my - 260))
        mh = _cmul(nt, mh.outputs["Result"], 1.0, (mx + 1020, my - 260))

        # Damp corners, from AO. `only_local` off so it sees the gap between
        # this object and its neighbours, which is where water actually sits.
        ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
        ao.location = (mx, my - 640)
        ao.samples = 8
        ao.only_local = False
        ao.inputs["Distance"].default_value = 0.55
        shade = _crange(nt, ao.outputs["AO"], 0.88, 0.34, (mx + 200, my - 640),
                        to=(1.0 - moss_shade, 1.0))
        ms = _cmul(nt, mh.outputs["Value"], shade.outputs["Result"],
                   (mx + 1020, my - 400))
        mask = _cmul(nt, ms.outputs["Value"], float(moss), (mx + 1180, my - 400))

        # Value break at TWO scales. Speckle alone is astroturf: real moss also
        # varies patch to patch, so the lobe noise carries 45% of the mix.
        t0 = _crange(nt, fine.outputs["Fac"], 0.42, 0.72, (mx + 370, my - 220),
                     to=(0.0, 0.55))
        t1 = _crange(nt, lobe.outputs["Fac"], 0.36, 0.68, (mx + 370, my - 60),
                     to=(0.0, 0.45))
        tipf = _math(nt, "ADD", t0.outputs["Result"], t1.outputs["Result"],
                     (mx + 540, my - 140))
        mcol = _cmix(nt, _rgba(moss_color), _rgba(moss_tip),
                     tipf.outputs["Value"], (mx + 700, my - 60))
        out = _cmix(nt, out.outputs[2], mcol.outputs[2], mask.outputs["Value"],
                    (mx + 1340, my + 120))

    if trail > 0.0:
        tz = (level + 1.0) if trail_from is None else trail_from
        tx, ty = ox, oy - 2000

        # Squashing the coordinate in z stretches the noise features along z,
        # which is what turns a blob field into runoff ribbons.
        tmap = nt.nodes.new("ShaderNodeMapping")
        tmap.location = (tx, ty)
        tmap.inputs["Scale"].default_value = (trail_freq, trail_freq,
                                              trail_freq * 0.085)
        nt.links.new(geo.outputs["Position"], tmap.inputs["Vector"])
        tn = _cnoise(nt, tmap.outputs["Vector"], 1.0, 4.0, (tx + 200, ty),
                     roughness=0.62)
        # Ribbon width. The low edge has to sit BELOW the noise's mid level or
        # only the thin cores of the distribution survive and the trails read as
        # scratched hairs rather than as wet bands -- same failure mode as the
        # moss threshold above, one octave down.
        lo = 0.44 + 0.20 * (1.0 - trail_width)
        ribbon = _crange(nt, tn.outputs["Fac"], lo, lo + 0.16, (tx + 380, ty))

        # Strongest at the lip, thinning downward but never quite gone -- a
        # constant spill reaches the water.
        below = _crange(nt, wsep.outputs["Z"], tz + 0.05, tz, (tx + 200, ty - 220))
        fall = _crange(nt, wsep.outputs["Z"], tz - trail_drop, tz,
                       (tx + 200, ty - 400), to=(0.34, 1.0))
        tf0 = _cmul(nt, ribbon.outputs["Result"], below.outputs["Result"],
                    (tx + 560, ty - 110))
        tf1 = _cmul(nt, tf0.outputs["Value"], fall.outputs["Result"],
                    (tx + 720, ty - 220))
        tf = _cmul(nt, tf1.outputs["Value"], float(trail), (tx + 880, ty - 220))
        out = _cmix(nt, out.outputs[2], _rgba(trail_color), tf.outputs["Value"],
                    (tx + 1060, ty + 60))
        mask = tf if mask is None else _math(
            nt, "MAXIMUM", mask.outputs["Value"], tf.outputs["Value"],
            (tx + 1060, ty - 400))

    nt.links.new(out.outputs[2], sock)

    if mask is not None:
        _mattify(nt, bsdf, mask.outputs["Value"], moss_rough, moss_fuzz,
                 geo.outputs["Position"], moss_scale,
                 (bsdf.location[0] - 700, bsdf.location[1] - 3000))
    return m


def _mattify(nt, bsdf, mask, add_rough, fuzz, pos, scale, at):
    """Roughen and raise relief wherever `mask` is set.

    Both inputs are handled linked-or-not: a material built by this module has
    Roughness driven by a node graph, one built by hand does not, and a moss
    pass must not silently discard either. Same for Normal — an existing normal
    is routed THROUGH the Bump node rather than replaced, so grain survives.
    """
    ax, ay = at
    rin = bsdf.inputs["Roughness"]
    radd = _cmul(nt, mask, float(add_rough), (ax, ay))
    if rin.is_linked:
        src = rin.links[0].from_socket
        tot = _math(nt, "ADD", src, radd.outputs["Value"], (ax + 180, ay))
    else:
        tot = _math(nt, "ADD", radd.outputs["Value"], float(rin.default_value),
                    (ax + 180, ay))
    cl = _math(nt, "MINIMUM", tot.outputs["Value"], 1.0, (ax + 340, ay))
    nt.links.new(cl.outputs["Value"], rin)

    if fuzz <= 0.0:
        return
    grit = _cnoise(nt, pos, scale * 5.5, 2.0, (ax, ay - 260), roughness=0.55)
    h0 = _cmul(nt, grit.outputs["Fac"], mask, (ax + 200, ay - 260))
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (ax + 380, ay - 260)
    bump.inputs["Strength"].default_value = float(fuzz)
    nt.links.new(h0.outputs["Value"], bump.inputs["Height"])
    nin = bsdf.inputs["Normal"]
    if nin.is_linked:
        nt.links.new(nin.links[0].from_socket, bump.inputs["Normal"])
    nt.links.new(bump.outputs["Normal"], nin)


def _principled(nt):
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.location = (620, 0)
    nt.links.new(b.outputs["BSDF"], nt.nodes["Material Output"].inputs["Surface"])
    return b


def mud_plaster(name: str, base_color, silt_color, *, scale: float = 3.4,
                streak: float = 0.09, cavity: float = 0.62, wear: float = 0.26,
                grime: float = 0.30, ao_distance: float = 0.18,
                patch_scale: float = 2.1, patch: float = 0.40,
                stain_from: float = 0.150, stain_to: float = 0.010,
                stain: float = 0.62, pale: float = 1.75, pale_lift: float = 0.015,
                deep: float = 0.18, roughness=(0.84, 0.96),
                bump: float = 0.62, bump_distance: float = 0.028,
                wash_color=None, wash: float = 0.0, wash_scale: float = 1.05,
                wash_lo: float = 0.50, wash_hi: float = 0.60,
                wash_warp: float = 0.35, wash_head=None,
                wash_head_fade: float = 0.18):
    """Slumped mud plaster over mud brick: a mud tier's main surface.

    `surface()` supplies the three masks every material here must have; this
    adds the two a rendered mud wall needs on top of them:

    * **Patch repairs**, a coarse Voronoi at ~2 cells per tile. Plaster over mud
      brick is re-rendered in patches for its whole life, and at 2 cells per
      tile a visible face carries one or two — a detail budget, not a pattern.
    * **Waterline staining**, an object-Z ramp toward wet silt below a canal's
      crest. A stain is a material on a surface that already exists.
    * **Wash islands**, optional (`wash_color` + `wash`), off by default so
      every existing caller renders unchanged. A limewash is a *patchy* layer
      over the mud body, never a second flat base colour — `_wash_islands` says
      why and owns the numbers, including `wash_head`, which stops the coat at
      a wall head so one extrusion can be a washed wall and an unwashed roof.

    **The albedo spread is authored, not lit.** A convex mass under this rig
    offers the light two orientations — a +Z roof and a set of −Y walls — and
    the fill closes most of the gap between them, so the render alone gives one
    flat mass (42/104/118 measured on the culvert's first cut). So the range
    that `skills/forge/references/building-doctrine.md` § What the band teaches
    asks for lives in the material: a bleached patch well above the body, a
    wet-silt cavity well below it, and relief coarse enough (`meso`, never
    `micro`) to survive the downsample.

    Call `matte()` on the result unless the surface is genuinely glazed.
    """
    m, nt = _new(name)
    if nt is None:
        return m

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-1500, 0)
    coords = tc.outputs["Object"]
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-1320, 700)
    nt.links.new(coords, sep.inputs["Vector"])

    grime_fac, cavity_fac, edge_fac, micro, meso = surface(
        nt, coords, scale=scale, streak=streak, cavity=cavity, wear=wear,
        grime=grime, ao_distance=ao_distance)

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-1080, 900)
    vor.inputs["Scale"].default_value = patch_scale
    vor.inputs["Randomness"].default_value = 0.95
    nt.links.new(coords, vor.inputs["Vector"])
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    bw.location = (-900, 900)
    nt.links.new(vor.outputs["Color"], bw.inputs["Color"])
    patch_fac = _map_range(nt, bw.outputs["Val"], 0.30, 0.76, (-720, 900),
                           to=(0.0, patch))

    stain_fac = _map_range(nt, sep.outputs["Z"], stain_from, stain_to,
                           (-720, 700), to=(0.0, stain))

    pale_c = tuple(min(1.0, c * pale + pale_lift)
                   for c in base_color[:3]) + (1.0,)
    deep_c = tuple(c * deep for c in base_color[:3]) + (1.0,)

    # The wash goes UNDER everything else: the repair patches, the grime, the
    # cavity and the stain all happen to whatever the wall's surface currently
    # is, whether that is bare mud or limewash over it.
    body = base_color
    if wash_color is not None and wash > 0.0:
        body = _wash_islands(nt, coords, base_color, wash_color,
                             scale=wash_scale, amount=wash,
                             lo=wash_lo, hi=wash_hi, warp=wash_warp,
                             head=wash_head, head_fade=wash_head_fade)

    c1 = _mix(nt, body, pale_c, patch_fac.outputs["Result"], (-500, 320))
    c2 = _mix(nt, c1.outputs["Color"], silt_color, grime_fac, (-500, 140))
    c3 = _mix(nt, c2.outputs["Color"], deep_c, cavity_fac, (-500, -40))
    c4 = _mix(nt, c3.outputs["Color"], pale_c, edge_fac, (-500, -220))
    c5 = _mix(nt, c4.outputs["Color"], silt_color, stain_fac.outputs["Result"],
              (-500, -400))

    rough = _map_range(nt, micro, 0.0, 1.0, (-500, -580), to=roughness)

    # Relief off `meso` only: `micro` runs 25 cells per tile here, under a
    # shipped pixel, so it drives roughness and nothing else.
    bmp = nt.nodes.new("ShaderNodeBump")
    bmp.location = (-260, -400)
    bmp.inputs["Strength"].default_value = bump
    bmp.inputs["Distance"].default_value = bump_distance
    nt.links.new(meso, bmp.inputs["Height"])

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-60, 0)
    bsdf.inputs["Metallic"].default_value = 0.0
    nt.links.new(c5.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(rough.outputs["Result"], bsdf.inputs["Roughness"])
    nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    out = nt.nodes["Material Output"]
    out.location = (200, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m


def pulse(mat, frames: int, *, base: float = 12.0, amp: float = 0.35,
          harmonics=(1, 2, 3), phase: float = 0.0) -> None:
    """Keyframe an emissive material's strength into a seamless loop.

    Built from harmonics whose periods all divide the frame count, so frame 0
    and frame `frames` are identical by construction and Factorio's wrap-around
    is invisible. Several materials at different `phase` values read as flicker
    rather than as the whole firebox breathing in unison.

    Deterministic -- no random, so a re-render reproduces the same fire.
    """
    from math import pi, sin

    em = None
    for node in mat.node_tree.nodes:
        if node.type == "EMISSION":
            em = node
            break
    if em is None:
        raise ValueError(f"{mat.name} has no emission node to pulse")

    strength = em.inputs["Strength"]
    for i in range(frames + 1):
        t = i / frames
        wave = sum(sin(2 * pi * h * t + phase * h) / h for h in harmonics)
        norm = sum(1.0 / h for h in harmonics)
        strength.default_value = max(0.0, base * (1.0 + amp * wave / norm))
        strength.keyframe_insert("default_value", frame=i)

    # Every frame carries a keyframe, so interpolation is never evaluated at
    # render time. Set it anyway so scrubbing in the GUI matches the render.
    for fc in _fcurves(mat.node_tree.animation_data.action):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"


def _fcurves(action):
    """Yield an action's fcurves across both Blender animation APIs.

    Kept as a thin alias: `bm.spin_driver` needs the same walk, so it lives in
    `forge.bl.anim` and is imported rather than written twice.
    """
    from .anim import fcurves

    yield from fcurves(action)


def ember(name: str, *, color=EMBER, strength: float = 12.0,
          coal_color=(0.028, 0.024, 0.022, 1.0), roughness: float = 0.88):
    """Coal that is dark when cold and glowing when lit.

    A plain emission shader renders in the **base** pass too -- emission needs
    no lights -- so a firebox built from `emissive()` glows in the idle sprite
    and the machine appears to burn while switched off. That is the trap the
    mod's art direction calls the `always_draw` problem.

    So: a dark rough coal BSDF *added* to an emission node. The base pass mutes
    every emission node (see forge.bl.render), leaving cold coal; the glow pass
    turns the lights off, leaving only the fire.
    """
    mat, nt = _new(name)
    if nt is None:
        return mat

    coal = nt.nodes.new("ShaderNodeBsdfPrincipled")
    coal.location = (-420, 120)
    coal.inputs["Base Color"].default_value = _rgba(coal_color)
    coal.inputs["Roughness"].default_value = roughness
    coal.inputs["Metallic"].default_value = 0.0

    em = nt.nodes.new("ShaderNodeEmission")
    em.location = (-420, -120)
    em.inputs["Color"].default_value = _rgba(color)
    em.inputs["Strength"].default_value = strength

    add = nt.nodes.new("ShaderNodeAddShader")
    add.location = (-180, 0)
    nt.links.new(coal.outputs["BSDF"], add.inputs[0])
    nt.links.new(em.outputs["Emission"], add.inputs[1])
    nt.links.new(add.outputs["Shader"], nt.nodes["Material Output"].inputs["Surface"])
    return mat


def rubble_stone(name: str, base_color=STONE, *, scale: float = 5.0,
                 variation: float = 0.34, roughness: float = 0.90,
                 bump: float = 0.30, cavity: float = 0.70, wear: float = 0.20,
                 pit_scale: float = 11.0, pit: float = 0.55):
    """Quarried stone: per-cell tone, pitted face, dirt in every joint.

    Cavity is turned up harder here than on metal. Masonry is *all* recess --
    the joint between two blocks is the deepest concavity on the building, and
    if it does not go dark the courses stop separating and a wall reads as one
    lump with a pattern painted on it.
    """
    mat, nt = _new(name)
    if nt is None:
        return mat

    coords = _object_coords(nt)
    grime_fac, cavity_fac, edge_fac, micro, meso = surface(
        nt, coords, scale=scale * 0.9, streak=0.10, cavity=cavity, wear=wear,
        grime=variation * 0.8, ao_distance=0.14)

    # Per-cell tone. Voronoi's Color output is RGB, not a scalar -- feeding it
    # straight into a mix factor is what produced pastel confetti once.
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.location = (-1080, 560)
    vor.inputs["Scale"].default_value = scale
    nt.links.new(coords, vor.inputs["Vector"])
    bw = nt.nodes.new("ShaderNodeRGBToBW")
    bw.location = (-900, 560)
    nt.links.new(vor.outputs["Color"], bw.inputs["Color"])
    cell = _ramp(nt, bw.outputs["Val"], 0.28, 0.74, (-720, 560))
    cfac = _math(nt, "MULTIPLY", cell.outputs["Color"], variation, (-540, 560))

    base = tuple(base_color)[:3]
    pale = tuple(min(1.0, c * 1.34 + 0.02) for c in base) + (1.0,)
    cav_col = tuple(c * 0.30 + 0.006 for c in base) + (1.0,)

    c1 = _mix(nt, _rgba(base_color), pale, cfac.outputs["Value"], (-330, 300))
    c2 = _mix(nt, c1.outputs["Color"], _rgba(SOOT), grime_fac, (-330, 140))
    c3 = _mix(nt, c2.outputs["Color"], cav_col, cavity_fac, (-330, -40))
    c4 = _mix(nt, c3.outputs["Color"], pale, edge_fac, (-330, -220))

    r0 = _math(nt, "MULTIPLY", micro, 0.12, (-520, -760))
    r1 = _math(nt, "ADD", r0.outputs["Value"], roughness - 0.06, (-360, -760))
    r1.use_clamp = True

    # **The pitting is driven off a dedicated coarse octave, not off `micro`.**
    # `micro` is `scale * 7.5`, which on this repo's masonry is 130-150 cells
    # per tile: 0.2 of a shipped pixel, so it averaged to a flat grey in the
    # downsample and the wall shipped as smooth blocks with a colour variation
    # on them. `pit_scale` 11 puts a pock at 0.091 tiles -- 3 shipped px -- so a
    # quarried face reads as quarried at game size, which is the whole point of
    # the material. See `surface` for the 16-cells-per-tile ceiling.
    pock = _noise(nt, coords, pit_scale, 5.0, (-1080, -900), rough=0.7)
    pock_bump = nt.nodes.new("ShaderNodeBump")
    pock_bump.location = (-160, -420)
    pock_bump.inputs["Strength"].default_value = bump
    pock_bump.inputs["Distance"].default_value = 0.02
    nt.links.new(pock.outputs["Fac"], pock_bump.inputs["Height"])

    # The fine octave keeps a job -- it is what stops the pocking reading as one
    # regular blister field -- but it is a *roughness* job now, not a relief one.
    fine = nt.nodes.new("ShaderNodeBump")
    fine.location = (-20, -420)
    fine.inputs["Strength"].default_value = pit * 0.35
    fine.inputs["Distance"].default_value = 0.006
    nt.links.new(micro, fine.inputs["Height"])
    nt.links.new(pock_bump.outputs["Normal"], fine.inputs["Normal"])

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-160, 0)
    bsdf.inputs["Metallic"].default_value = 0.0
    nt.links.new(c4.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(r1.outputs["Value"], bsdf.inputs["Roughness"])
    nt.links.new(fine.outputs["Normal"], bsdf.inputs["Normal"])

    out = nt.nodes["Material Output"]
    out.location = (120, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def timber(name: str = "Timber", base_color=TIMBER, *, grain: float = 42.0,
           variation: float = 0.30, roughness: float = 0.78,
           cavity: float = 0.55, wear: float = 0.24, streak: float = 0.05,
           saw: float = 9.0, saw_depth: float = 0.55, silver_color=None):
    """Sawn timber: directional grain, weathered edges, dirt in the joints.

    Grain is a noise sampled through hard-anisotropic coordinates, so it runs
    along the piece instead of blotching. On top of that sit the same three
    masks every surface in this repo needs -- multi-scale drift, cavity
    darkening, streaked grime -- because the barrel is the largest single
    surface in the sprite and a clean one drags the whole building down.

    Silvering matters as much as dirt: exposed timber goes *pale* and rough
    where weather hits the arrises, not just dark where dirt collects. Both
    directions are here, which is what stops it reading as flat brown plastic.
    """
    mat, nt = _new(name)
    if nt is None:
        return mat

    coords = _object_coords(nt)
    grime_fac, cavity_fac, edge_fac, micro, meso = surface(
        nt, coords, scale=grain * 0.16, streak=streak, cavity=cavity,
        wear=wear, grime=variation * 0.9, ao_distance=0.20)

    # Grain: stretch the sample hard along X so the noise draws lines.
    gmap = nt.nodes.new("ShaderNodeMapping")
    gmap.location = (-1240, 420)
    gmap.inputs["Scale"].default_value = (0.06, 1.0, 1.0)
    nt.links.new(coords, gmap.inputs["Vector"])
    gtex = _noise(nt, gmap.outputs["Vector"], grain, 6.0, (-1080, 420),
                  rough=0.62)
    gramp = _ramp(nt, gtex.outputs["Fac"], 0.34, 0.66, (-880, 420))
    gfac = _math(nt, "MULTIPLY", gramp.outputs["Color"], variation,
                 (-700, 420))

    # **Saw marks, and they are the coarse octave the grain cannot be.** Grain
    # has to be fine to read as grain, which puts it under a shipped pixel and
    # turns it into flat brown in the downsample. A pit-sawn board also carries
    # the marks of the blade -- bands across the piece at roughly a hand's
    # spacing -- and those are 3-4 shipped px, so they are what actually
    # survives to say "timber" at 64 px. Cross-grain on purpose: the two
    # frequencies are perpendicular, so neither reads as a repeat of the other.
    smap = nt.nodes.new("ShaderNodeMapping")
    smap.location = (-1240, 620)
    smap.inputs["Scale"].default_value = (1.0, 0.14, 0.14)
    nt.links.new(coords, smap.inputs["Vector"])
    stex = _noise(nt, smap.outputs["Vector"], saw, 3.0, (-1080, 620), rough=0.5)

    base = tuple(base_color)[:3]
    dark = tuple(c * 0.52 for c in base) + (1.0,)
    # Weathered timber silvers toward a cool grey, not toward a paler version of
    # itself. The default is the old warm one so nothing else in the repo moves;
    # a build that wants the real thing passes the colour. This is a hue lever
    # on an arris, i.e. on pixels that already exist, which is the cheapest kind
    # there is -- no area, no silhouette, no share.
    if silver_color is None:
        silver = tuple(min(1.0, c * 0.72 + 0.20) for c in base) + (1.0,)
    else:
        silver = _rgba(silver_color)
    cav_col = tuple(c * 0.34 + 0.008 for c in base) + (1.0,)

    c1 = _mix(nt, _rgba(base_color), dark, gfac.outputs["Value"], (-330, 300))
    c2 = _mix(nt, c1.outputs["Color"], _rgba(SOOT), grime_fac, (-330, 140))
    c3 = _mix(nt, c2.outputs["Color"], cav_col, cavity_fac, (-330, -40))
    # Weathered arrises go pale, not bright -- silvered, the way oak does.
    c4 = _mix(nt, c3.outputs["Color"], _rgba(silver), edge_fac, (-330, -220))

    r0 = _math(nt, "MULTIPLY", micro, 0.10, (-520, -760))
    r1 = _math(nt, "ADD", r0.outputs["Value"], roughness - 0.05, (-360, -760))
    r2 = _math(nt, "MULTIPLY", gfac.outputs["Value"], 0.12, (-520, -900))
    r3 = _math(nt, "ADD", r1.outputs["Value"], r2.outputs["Value"],
               (-200, -820))
    r3.use_clamp = True

    # Saw marks first and deeper, grain second and shallower, chained so the
    # board carries both. The order matters: the coarse relief is what has to
    # survive, so it is the one with the amplitude.
    sbump = nt.nodes.new("ShaderNodeBump")
    sbump.location = (-320, -420)
    sbump.inputs["Strength"].default_value = saw_depth
    sbump.inputs["Distance"].default_value = 0.030
    nt.links.new(stex.outputs["Fac"], sbump.inputs["Height"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-160, -420)
    bump.inputs["Strength"].default_value = 0.34
    bump.inputs["Distance"].default_value = 0.012
    nt.links.new(gtex.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(sbump.outputs["Normal"], bump.inputs["Normal"])

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-160, 0)
    bsdf.inputs["Metallic"].default_value = 0.0
    nt.links.new(c4.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(r3.outputs["Value"], bsdf.inputs["Roughness"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    out = nt.nodes["Material Output"]
    out.location = (120, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def glass(name: str = "Glass", tint=(0.62, 0.82, 0.78, 1.0), *,
          roughness: float = 0.06, ior: float = 1.45):
    """A sight glass or a vat lid: transmissive, tinted, faintly dirty.

    Kept slightly rough and slightly grimy on purpose. Perfectly clear glass
    renders as nothing at all at render density -- you get the contents and no
    lid, which loses the ring of specular that tells the player there is a
    cover on the vessel at all.
    """
    mat, nt = _new(name)
    if nt is None:
        return mat

    coords = _object_coords(nt)
    smudge = _noise(nt, coords, 9.0, 5.0, (-900, -120))
    r = nt.nodes.new("ShaderNodeMapRange")
    r.location = (-700, -120)
    r.inputs["To Min"].default_value = roughness
    r.inputs["To Max"].default_value = min(0.6, roughness + 0.22)
    nt.links.new(smudge.outputs["Fac"], r.inputs["Value"])

    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (-160, 0)
    bsdf.inputs["Base Color"].default_value = _rgba(tint)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["IOR"].default_value = ior
    for key in ("Transmission Weight", "Transmission"):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = 1.0
            break
    nt.links.new(r.outputs["Result"], bsdf.inputs["Roughness"])

    out = nt.nodes["Material Output"]
    out.location = (120, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    mat.use_backface_culling = False
    return mat


def emissive(name: str, color=EMBER, strength: float = 12.0):
    """Pure emitter. Everything using this shows up in the glow pass.

    Keep the mod's rule in mind: a runtime glow wired in Lua must match the glow
    baked into the render. Do not add one without the other.
    """
    mat, nt = _new(name)
    if nt is None:
        return mat
    em = nt.nodes.new("ShaderNodeEmission")
    em.location = (-200, 0)
    em.inputs["Color"].default_value = _rgba(color)
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs["Emission"], nt.nodes["Material Output"].inputs["Surface"])
    return mat


# Convenience constructors that builds still call.
def brass_polished(): return metal("BrassPolished", BRASS_POLISHED,
                                   roughness=0.22, grime=0.16, wear=0.42)
def copper():         return metal("Copper", COPPER, roughness=0.34, grime=0.30)


def reed_rope(name: str, base_color=(0.098, 0.070, 0.040, 1.0), *,
              lay: float = 46.0, fibre: float = 0.30, fuzz: float = 0.45,
              variation: float = 0.16, roughness: float = 0.95,
              specular: float = 0.04):
    """Twisted reed cord: lashings, whipping, coils, slings.

    **Deliberately not a helical lay.** A rope at this family's scale is 2-4
    shipped px across, so its twist is sub-pixel and modelling it buys nothing
    but aliasing. What actually reads is that the cord is *fibrous and matte*
    against the timber it binds: fine directionless grain, a strong bump, and a
    near-total absence of sheen. `lay` therefore sets a grain frequency, not a
    pitch.

    Per-object tone off `Object Info > Random`, so a wheel's sixteen lashings
    are sixteen pieces of cord rather than one repeated.
    """
    m, nt = _new(name)
    if nt is None:
        return m
    bsdf = _principled(nt)
    coords, sep = _plain_coords(nt, (-1500, 0))

    fine = _cnoise(nt, coords, lay, 4.0, (-1200, 200), roughness=0.62)
    grit = _cnoise(nt, coords, lay * 3.2, 2.0, (-1200, -40), roughness=0.50)

    obj = nt.nodes.new("ShaderNodeObjectInfo")
    obj.location = (-1200, -300)
    tone = _crange(nt, obj.outputs["Random"], 0.0, 1.0, (-1000, -300),
                   to=(1.0 - variation, 1.0 + variation))

    dark = tuple(c * 0.55 for c in base_color[:3]) + (1.0,)
    pale = tuple(min(1.0, c * 1.45) for c in base_color[:3]) + (1.0,)
    band = _crange(nt, fine.outputs["Fac"], 0.5 - fibre * 0.5,
                   0.5 + fibre * 0.5, (-1000, 200))
    col = _cmix(nt, dark, pale, band.outputs["Result"], (-820, 200))
    lit = nt.nodes.new("ShaderNodeVectorMath")
    lit.location = (-640, 200)
    lit.operation = "SCALE"
    nt.links.new(col.outputs[2], lit.inputs[0])
    nt.links.new(tone.outputs["Result"], lit.inputs["Scale"])
    nt.links.new(lit.outputs["Vector"], bsdf.inputs["Base Color"])

    r0 = _cmul(nt, grit.outputs["Fac"], 0.10, (-820, -140))
    r1 = _math(nt, "ADD", r0.outputs["Value"], roughness - 0.05, (-640, -140))
    nt.links.new(r1.outputs["Value"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (-440, -400)
    bump.inputs["Strength"].default_value = fuzz
    nt.links.new(grit.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return matte(m, specular)


def sector_swap(m, *, axis: str = "y", angle_deg: float = 0.0,
                width_deg: float = 20.0, color=(0.42, 0.30, 0.17, 1.0),
                blend: float = 0.85, feather_deg: float = 2.5,
                roughen: float = -0.10):
    """Recolour ONE angular sector of a turned part -- the replaced board.

    A wheel whose every felloe is identical reads as manufactured. One board
    swapped for fresh, paler timber is the cheapest possible repair story, and
    unlike a scratch or a patch of grime it survives downsampling because it is
    a *value* difference across a whole segment rather than a detail inside one.

    **Object space, on purpose.** The replaced board is part of the wheel, so it
    must turn with it — the opposite of `waterline`, which must not. Getting
    this one backwards gives a pale sector that hangs in the world while the
    timber rotates through it.

    `angle_deg` is measured in the part's OWN object frame, about `axis`.
    `roughen` is added to Roughness inside the sector: fresh timber that has not
    been polished by forty years of water is rougher, not smoother, so the
    default is negative only because the surrounding board is already at 0.86+.
    """
    nt = m.node_tree
    bsdf = _principled(nt)
    sock = bsdf.inputs["Base Color"]
    src = (sock.links[0].from_socket if sock.is_linked else None)
    if src is None:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.location = (bsdf.location[0] - 900, bsdf.location[1] + 500)
        rgb.outputs[0].default_value = sock.default_value[:]
        src = rgb.outputs[0]

    ox, oy = bsdf.location[0] - 700, bsdf.location[1] + 900
    coords, sep = _plain_coords(nt, (ox - 400, oy))
    # (numerator, denominator) for ARCTAN2 -- the node computes atan2(A, B), so
    # the first entry is the axis that leads by 90 degrees, not just "the other
    # two axes in alphabetical order".
    a, b = {"x": ("Z", "Y"), "y": ("X", "Z"), "z": ("Y", "X")}[axis.lower()]
    ang = nt.nodes.new("ShaderNodeMath")
    ang.location = (ox, oy)
    ang.operation = "ARCTAN2"
    nt.links.new(sep.outputs[a], ang.inputs[0])
    nt.links.new(sep.outputs[b], ang.inputs[1])

    # Wrap the difference into -pi..pi before taking |.| , or the sector breaks
    # in two at the seam wherever it happens to straddle it.
    d = _math(nt, "SUBTRACT", ang.outputs["Value"],
              math.radians(angle_deg), (ox + 180, oy))
    w = _math(nt, "WRAP", d.outputs["Value"], math.pi, (ox + 360, oy))
    w.inputs[2].default_value = -math.pi
    ab = _math(nt, "ABSOLUTE", w.outputs["Value"], 0.0, (ox + 540, oy))
    half = math.radians(width_deg) * 0.5
    fac = _crange(nt, ab.outputs["Value"], half,
                  half - math.radians(feather_deg), (ox + 720, oy))
    amt = _cmul(nt, fac.outputs["Result"], float(blend), (ox + 900, oy))
    out = _cmix(nt, src, _rgba(color), amt.outputs["Value"], (ox + 1080, oy))
    nt.links.new(out.outputs[2], sock)

    if roughen:
        rin = bsdf.inputs["Roughness"]
        radd = _cmul(nt, amt.outputs["Value"], float(roughen), (ox + 900, oy - 260))
        if rin.is_linked:
            tot = _math(nt, "ADD", rin.links[0].from_socket,
                        radd.outputs["Value"], (ox + 1080, oy - 260))
        else:
            tot = _math(nt, "ADD", radd.outputs["Value"],
                        float(rin.default_value), (ox + 1080, oy - 260))
        cl = _math(nt, "MINIMUM", tot.outputs["Value"], 1.0, (ox + 1260, oy - 260))
        nt.links.new(cl.outputs["Value"], rin)
    return m


# --------------------------------------------------------------------------
# Photo (image) PBR
#
# Promoted from an overseer's post build (revs 3.4-3.5, the user-approved
# exemplar) on its SECOND consumer, a reed boat build, per
# `references/reuse-workflow.md`. The two build-local bodies were 90% identical
# -- one read `TexCoord.Object -> Mapping` with BOX projection, the other
# `TexCoord.UV` flat -- so they promote as ONE private builder with two public
# faces rather than as two copies moved sideways.
#
# When to reach for a photo at all, the licence rules and the palette-retarget
# discipline are `references/image-textures.md`; this module owns only the node
# graph it describes.
# --------------------------------------------------------------------------


def _tex_image(path, *, non_color: bool = False):
    im = bpy.data.images.load(str(path), check_existing=True)
    if non_color:
        im.colorspace_settings.name = "Non-Color"
    return im


def _image_pbr(name, files, mean_linear, target, *, box, scale=1.0, rot_z=0.0,
               bump=0.30, bump_distance=0.02, rough_mul=1.0, matte_level=0.05,
               weather=None, weather_at=(0.35, 0.75), uv_map=None):
    """colour + roughness + height-driven Bump, retargeted to a palette albedo.

    `files` is `(diff, rough, height)`; `mean_linear` the diff map's measured
    linear-space mean (Pillow, 64x64 resize, per-channel mean of `srgb**2.2`),
    recorded beside the paths in the build; `target` the palette albedo the
    surface would have been authored at procedurally. The sampled colour is
    multiplied by `target / mean` per channel, so a raw photo lands inside the
    tone band instead of ignoring `style.json`.

    Normal-map files are deliberately unused: without real UVs everywhere their
    tangent basis is unreliable, and bump-from-height is orientation-free.

    `weather` is an OPTIONAL second target albedo -- the same family taken
    toward its worn end -- mixed in where the height map is LOW (crevice, stalk
    butt, wear). It is variation inside ONE material rather than a second
    material, which is what a brief means when it asks for the weathered end of
    a family without asking for a second surface. `weather_at` is the
    (low, high) height window the mix runs across.
    """
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = _principled(nt)

    tex = nt.nodes.new("ShaderNodeTexCoord")
    tex.location = (-1400, 0)
    if box:
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.location = (-1200, 0)
        nt.links.new(tex.outputs["Object"], mp.inputs["Vector"])
        mp.inputs["Scale"].default_value = (scale, scale, scale)
        # Rotation is restricted to Z: box projection picks its plane by the
        # face NORMAL before the mapping runs, so a rotation that moves an axis
        # onto Z makes every face normal to that axis sample the image edge-on
        # -- the streaked deck of the first rev 3.4 render. About-Z rotation is
        # the one that cannot degenerate a face.
        if rot_z:
            mp.inputs["Rotation"].default_value = (0.0, 0.0, rot_z)
        vector = mp.outputs["Vector"]
    else:
        vector = tex.outputs["UV"]
        if uv_map is not None:
            uvn = nt.nodes.new("ShaderNodeUVMap")
            uvn.location = (-1300, 0)
            uvn.uv_map = uv_map
            vector = uvn.outputs["UV"]
        # In the UV branch `rot_z` is safe and means something different: it
        # turns the IMAGE on the surface. It is how a set whose subject runs
        # along image-u (a rope's lay, a plank's length) is laid onto UVs whose
        # v is the along-member axis, without re-authoring the UVs per texture.
        # The image's own orientation is the material's business, not the
        # mesh's -- one UV layer then serves every set applied to that mesh.
        if rot_z:
            mp = nt.nodes.new("ShaderNodeMapping")
            mp.location = (-1150, 0)
            mp.inputs["Rotation"].default_value = (0.0, 0.0, rot_z)
            mp.inputs["Scale"].default_value = (scale, scale, scale)
            nt.links.new(vector, mp.inputs["Vector"])
            vector = mp.outputs["Vector"]

    def image_node(path, at, non_color=False):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.location = at
        n.image = _tex_image(path, non_color=non_color)
        if box:
            n.projection = "BOX"
            n.projection_blend = 0.3
        nt.links.new(vector, n.inputs["Vector"])
        return n

    diff = image_node(files[0], (-900, 200))
    height = image_node(files[2], (-900, -480), non_color=True)

    tint = nt.nodes.new("ShaderNodeMix")
    tint.data_type, tint.blend_type = "RGBA", "MULTIPLY"
    tint.location = (-560, 200)
    tint.inputs["Factor"].default_value = 1.0
    nt.links.new(diff.outputs["Color"], tint.inputs["A"])

    def _ratio(t):
        return tuple(t_ / max(m_, 1e-4) for t_, m_ in zip(t, mean_linear))

    ratio = _ratio(target)
    if weather is None:
        tint.inputs["B"].default_value = (*ratio, 1.0)
    else:
        # LOW height -> weathered. The MapRange runs high->low so the factor is
        # 1 in the crevices and 0 on the lit crowns of the relief.
        wf = _crange(nt, height.outputs["Color"], weather_at[1], weather_at[0],
                     (-900, -60))
        wmix = _cmix(nt, _rgba(ratio), _rgba(_ratio(weather)),
                     wf.outputs["Result"], (-720, -60))
        nt.links.new(wmix.outputs[2], tint.inputs["B"])
    nt.links.new(tint.outputs["Result"], bsdf.inputs["Base Color"])

    rough = image_node(files[1], (-900, -140), non_color=True)
    rmul = nt.nodes.new("ShaderNodeMath")
    rmul.operation, rmul.location = "MULTIPLY", (-560, -140)
    rmul.use_clamp = True
    nt.links.new(rough.outputs["Color"], rmul.inputs[0])
    rmul.inputs[1].default_value = rough_mul
    nt.links.new(rmul.outputs["Value"], bsdf.inputs["Roughness"])

    bnode = nt.nodes.new("ShaderNodeBump")
    bnode.location = (-560, -480)
    bnode.inputs["Strength"].default_value = bump
    bnode.inputs["Distance"].default_value = bump_distance
    nt.links.new(height.outputs["Color"], bnode.inputs["Height"])
    nt.links.new(bnode.outputs["Normal"], bsdf.inputs["Normal"])
    return matte(m, matte_level)


def pbr(name, files, mean_linear, target, **kw):
    """Photo PBR by BOX PROJECTION -- no UVs, object coordinates.

    For surfaces with no grain direction, or whose pattern direction happens to
    match the world axes: bark on a near-vertical log, a flat woven mat, ground.
    **It cannot make grain follow an arbitrary member** -- see `_image_pbr` on
    `rot_z` -- so switch to `pbr_uv` rather than trying harder.
    """
    return _image_pbr(name, files, mean_linear, target, box=True, **kw)


def pbr_uv(name, files, mean_linear, target, **kw):
    """Photo PBR reading the mesh's own UVs, projection FLAT.

    For every direction-critical surface. The orientation lives in the MESH --
    `bm.uv_member` for a straight member, `bm.loft_shells(uv_scale=...)` for a
    swept one -- so one shared material serves every member.
    """
    return _image_pbr(name, files, mean_linear, target, box=False, **kw)


# --------------------------------------------------------------------------
# Layered worn surfaces: the legacy worn groups
#
# The worn-surface graphs and their wear primitives moved to `forge.bl.materials`
# (`wear`, `metal`, `timber`; forge-product 8.2), where the material library's
# family groups share them, and the design notes went with them
# (`forge/bl/materials/wear.py`). The names here keep every caller on its pinned
# graph: `FORGE_WornMetal` and `FORGE_WornTimber` are built by the same code,
# node for node. New work takes a library material, `forge.bl.materials.get`.
# --------------------------------------------------------------------------

# `_WORN_INPUTS` rows are (socket, default): colours linear, Tone scaling the metal.
COPPER_WORN = {name: value for name, value in _WORN_INPUTS
               if not name.endswith("Field")}

# The grime layer's inputs are `materials.metal.GRIME_INPUTS`. Runs default to rust: brass and
# copper take `GRIME_VERDIGRIS`, and lead, which neither rusts nor greens,
# `GRIME_LEAD`. The presets carry none of these, so a group built without the
# layer still takes them.
GRIME_VERDIGRIS = {"Run Color": (0.075, 0.105, 0.070), "Run Light Color": (0.16, 0.22, 0.15),
                   "Run Water": 1.0}
GRIME_LEAD = {"Runs": 0.0}

# Weathered lead: a dull grey oxide over a pale bare metal that shows only on
# scraped edges, with white carbonate in the seams and grime streaking down.
LEAD_WORN = {
    **COPPER_WORN,
    "Bare Color": (0.16, 0.17, 0.18),
    "Edge Color": (0.45, 0.47, 0.50),
    "Tarnish Color": (0.065, 0.070, 0.075),
    "Tarnish Dark Color": (0.025, 0.027, 0.030),
    "Heat Color": (0.05, 0.04, 0.05),
    "Patina Color": (0.26, 0.27, 0.25),
    "Cavity Shade": (0.30, 0.30, 0.30),
    "Rim Shade": (0.42, 0.40, 0.38),
    "Drip Color": (0.025, 0.020, 0.016),
    "Dirt Color": (0.070, 0.052, 0.036),
    "Variation": 0.10,
    "Bare Roughness": 0.65,
    "Tarnish": 1.25,
    "Tarnish Roughness": 0.75,
    "Tarnish Metallic": 0.0,
    "Edge Polish": 0.70,
    "Rim": 0.95,
    "Rim Radius": 0.18,
    "Patina": 0.35,
    "Drip": 0.70,
    "Dents": 0.8,       # soft metal takes broad knocks; copper and iron stay true
}

# Weathering mixes Brown Color (fresh) toward Grey Color (sun-silvered).
TIMBER_WORN = dict(_TIMBER_INPUTS)


def worn_metal_group(grime=True):
    """Build or rebuild `FORGE_WornMetal` in place and return it. `grime`
    adds the grime layer in front of the BSDF; an asset that composes the
    layer around its own finishes, as the contact chamber does, builds
    without it."""
    return _build_metal(WORN_METAL_GROUP, grime=grime, masks=WEAR_MASKS, family=None,
                        shelter="ao")


def worn_timber_group(grain_image=None):
    """Build or rebuild `FORGE_WornTimber` in place and return it.

    `grain_image` (a loaded image, mapped by the default UV map) adds grain as
    value detail scaled by Grain, normalised to the image's own luminance
    range; without it the timber is grainless.
    """
    return _build_timber(WORN_TIMBER_GROUP, grain_image=grain_image, legacy=True)


def _values(preset, overrides):
    values = dict(preset)
    values.update({key.replace("_", " ").title(): value
                   for key, value in overrides.items()})
    return values


def worn_metal(name: str, preset=None, **overrides):
    """Point material `name` at `FORGE_WornMetal`, creating or rebuilding it.

    `preset` is a dict of group inputs (default `COPPER_WORN`); keyword
    overrides use the socket name with spaces as underscores, e.g.
    `tarnish=0.8`. The grime inputs take their defaults unless set: add
    `GRIME_VERDIGRIS` for brass and copper and `GRIME_LEAD` for lead. Soot,
    heat and patina fields come from `FORGE_WearSources` when it exists. Each
    wear mask is also written to a `wear_<mask>` shader AOV for compositing;
    register the AOVs on the view layer to receive them.
    """
    group = bpy.data.node_groups.get(WORN_METAL_GROUP) or worn_metal_group()
    return _group_material(name, group,
                           _values(COPPER_WORN if preset is None else preset, overrides),
                           WEAR_MASKS, bpy.data.node_groups.get(WEAR_SOURCES_GROUP))


def worn_timber(name: str, preset=None, **overrides):
    """Point material `name` at `FORGE_WornTimber`, creating or rebuilding it.

    As `worn_metal`, with `TIMBER_WORN` as the default preset. Build the group
    first with `worn_timber_group(grain_image)` to give it grain. Run
    `island_ids` on multi-plank meshes so each plank varies.
    """
    group = bpy.data.node_groups.get(WORN_TIMBER_GROUP) or worn_timber_group()
    return _group_material(name, group,
                           _values(TIMBER_WORN if preset is None else preset, overrides),
                           TIMBER_MASKS)


def grime_check():
    """Every rendered worn-metal material carries the grime layer: its shader
    reaches the ray cast up from the face that the runs hang from. A worn
    metal without the layer renders cleaner than the vanilla machines beside
    it. A copy of the worn-metal group keeps `WornMetal` in its name; a
    library metal's group carries `forge_family` "metal"."""
    def reached(nt, seen):
        for n in nt.nodes:
            if n.type == "GROUP" and n.node_tree and n.node_tree.name not in seen:
                seen.add(n.node_tree.name)
                yield n.node_tree
                yield from reached(n.node_tree, seen)

    materials = {slot.material for ob in bpy.context.scene.objects
                 if ob.type == "MESH" and not ob.hide_render
                 for slot in ob.material_slots if slot.material and slot.material.node_tree}
    worn, bare = [], []
    for m in sorted(materials, key=lambda m: m.name):
        trees = [m.node_tree, *reached(m.node_tree, set())]
        if not any("WornMetal" in t.name or t.get("forge_family") == _METAL_FAMILY
                   for t in trees[1:]):
            continue
        worn.append(m.name)
        if not any(n.bl_idname == "ShaderNodeRaycast" for t in trees for n in t.nodes):
            bare.append(m.name)
    return {"status": "FAIL" if bare else "PASS",
            "measurements": {"worn_metal_materials": len(worn), "without_grime": bare}}

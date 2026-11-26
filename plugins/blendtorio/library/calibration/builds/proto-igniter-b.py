"""PROTOTYPE B -- "The Bellows Lodge".

Direction study, not a shippable build, from a stone igniter's concepts brief.

A stone footing carrying a leaning half-timbered hut with a sagging shingled
roof, and a great timber bellows strapped to one flank.

The bellows is functionally honest: the mod already has a spring bellows --
*"Forces air to feed the Stone Igniter's hot draught"* -- so putting one on the
building makes the pair legible before the player reads a tooltip.

Note on the roof: it works here where concept A's canopy did not, and the
difference is not size or pitch. A roof over an **opening** always occludes at a
45 degree camera. A roof that is the **top of the building** is exactly what the
camera should see.
"""

from __future__ import annotations

from math import floor, sin

from forge.contract import EntitySpec, GlowLight, Margins, Projection

FIRE_FRAMES = 16

SPEC = EntitySpec(
    id="proto-igniter-b",
    mod="__forge-calibration__",
    tiles=(2, 2),
    model_height=1.34,
    frames=1,
    line_length=8,
    passes=("base", "shadow", "glow"),
    pass_frames=(("glow", FIRE_FRAMES),),
    glow_role="working",
    glow_filename="fire.png",
    glow_light=GlowLight(intensity=0.55, size=5.0, color=(1.0, 0.55, 0.22)),
    animation_speed=0.5,
    margins=Margins(left=0.38, right=0.38, top=0.28, bottom=0.30),
    projection=Projection(tilt_deg=45.0),
)

FRONT_Y = -0.90
STONE_TOP = 0.46
EAVE_Z = 1.02
MOUTH_HW = 0.40
MOUTH_SILL = 0.14
LEAN = 0.055          # the whole frame leans; nothing here is plumb


def _rnd(i: int, salt: float = 0.0) -> float:
    x = sin(i * 12.9898 + salt * 78.233) * 43758.5453
    return x - floor(x)


def build(spec: EntitySpec) -> None:
    import bpy

    from forge.bl import bm, mat
    from forge.bl.parts import masonry, metal, timber

    def col(name: str) -> str:
        c = bpy.data.collections.get(name)
        if c is None:
            c = bpy.data.collections.new(name)
            bpy.context.scene.collection.children.link(c)
        return c.name

    stone = mat.rubble_stone("BStone", (0.372, 0.248, 0.136, 1.0),
                             scale=24.0, variation=0.34, roughness=0.90)
    stone_pale = mat.rubble_stone("BStonePale", (0.455, 0.322, 0.186, 1.0),
                                  scale=22.0, variation=0.30, roughness=0.90)
    daub = mat.rubble_stone("BDaub", (0.430, 0.352, 0.256, 1.0), scale=11.0,
                            variation=0.16, roughness=0.95, bump=0.16)
    sooted = mat.rubble_stone("BSoot", (0.150, 0.112, 0.080, 1.0), scale=30.0,
                              variation=0.24, bump=0.25)
    oak = mat.timber("BOak", (0.268, 0.152, 0.080, 1.0))
    oak_z = mat.timber("BOakZ", (0.244, 0.136, 0.070, 1.0))
    shingle = mat.timber("BShingle", (0.196, 0.122, 0.072, 1.0),
                         grain=60.0, roughness=0.86)
    iron = mat.metal("BIron", (0.058, 0.050, 0.046, 1.0), roughness=0.80,
                     grime=0.28, wear=0.16)

    base_c, frame_c, roof_c, bel_c, iron_c, glow_c = (
        col("StoneBase"), col("Frame"), col("Roof"), col("Bellows"),
        col("Iron"), col("Glow"))

    def paint(objs, m):
        for ob in (objs if isinstance(objs, list) else [objs]):
            bm.set_material(ob, m)
        return objs

    # --- stone footing ------------------------------------------------------
    paint(masonry.footing(0.95, 0.11, depth=0.22, per_side=8,
                          collection=base_c), stone)
    for ci, (hw, z, h, gap) in enumerate(((0.92, 0.10, 0.19, 0.44),
                                          (0.90, 0.29, 0.19, 0.38))):
        paint(masonry.course_square(hw, z, h, depth=0.28, gap=gap, per_side=7,
                                    jitter=masonry.seeded(3.0 + ci),
                                    name=f"B{ci}", collection=base_c),
              stone if ci % 2 else stone_pale)
        paint(masonry.quoins(hw, z, h, size=0.18, count=1,
                             name=f"BQ{ci}", collection=base_c), stone_pale)
    paint(bm.brick(MOUTH_HW * 2, 0.50, 0.05,
                   centre=(0.0, FRONT_Y + 0.28, MOUTH_SILL - 0.05),
                   round=0.012, seed=61, name="Hearth", collection=glow_c),
          sooted)
    paint(metal.grate(-MOUTH_HW + 0.04, MOUTH_HW - 0.04, FRONT_Y + 0.04,
                      MOUTH_SILL, 0.30, bars=5, collection=iron_c), iron)

    # --- half-timbered upper ------------------------------------------------
    # Corner posts lean outward as they rise. Nothing is plumb; that is the
    # whole point of the concept.
    upper_h = EAVE_Z - STONE_TOP
    for sx in (-1, 1):
        for sy in (-1, 1):
            x0, y0 = sx * 0.80, sy * 0.80
            paint(timber.brace((x0, y0, STONE_TOP),
                               (x0 * (1.0 + LEAN), y0, EAVE_Z),
                               section=0.115, name=f"Post{sx}{sy}",
                               collection=frame_c), oak_z)
    # Sill and wall plate.
    for z, tag in ((STONE_TOP, "Sill"), (EAVE_Z - 0.05, "Plate")):
        for sy in (-1, 1):
            paint(timber.beam(1.78, 0.10, 0.09, centre=(0.0, sy * 0.80, z),
                              seed=hash(tag) % 97, name=f"{tag}Y{sy}",
                              collection=frame_c), oak)
        for sx in (-1, 1):
            paint(timber.beam(1.78, 0.10, 0.09, centre=(sx * 0.80, 0.0, z),
                              yaw=1.5708, seed=hash(tag) % 89,
                              name=f"{tag}X{sx}", collection=frame_c), oak)
    # Daubed infill panels between the frame, and a mid rail with braces.
    for sy in (-1, 1):
        paint(bm.brick(1.58, 0.07, upper_h - 0.16,
                       centre=(0.0, sy * 0.80, STONE_TOP + 0.08), round=0.014,
                       seed=200 + sy, chips=0, name=f"Daub{sy}",
                       collection=frame_c), daub)
    for sx in (-1, 1):
        paint(bm.brick(0.07, 1.58, upper_h - 0.16,
                       centre=(sx * 0.80, 0.0, STONE_TOP + 0.08), round=0.014,
                       seed=210 + sx, chips=0, name=f"DaubX{sx}",
                       collection=frame_c), daub)
    for sx in (-1, 1):
        paint(timber.brace((sx * 0.76, FRONT_Y + 0.10, STONE_TOP + 0.04),
                           (sx * 0.30, FRONT_Y + 0.10, EAVE_Z - 0.10),
                           section=0.075, name=f"Brace{sx}",
                           collection=frame_c), oak)

    # --- sagging shingled roof ----------------------------------------------
    # Asymmetric pitch and a ridge that dips. This is the silhouette.
    # Shallow. A 26 degree pitch presents nearly face-on to a 45 degree camera,
    # so on a 2x2 footprint the roof simply becomes the building -- the frame,
    # the mouth and the bellows all disappear underneath it. Pitch has to come
    # right down before anything else on the building gets to be seen.
    RIDGE_Y, RIDGE_Z = 0.16, 1.26
    for i in range(7):
        t = i / 6.0
        x = -0.94 + t * 1.88
        sag = 0.075 * (1.0 - (2 * t - 1) ** 2)     # dips in the middle
        # strut, not brace: these span in Y as well as Z, and brace is planar
        # in XZ -- it drops the Y component and lays the rafter flat.
        paint(timber.strut((x, FRONT_Y - 0.16, EAVE_Z - 0.02),
                           (x, RIDGE_Y, RIDGE_Z - sag),
                           section=0.062, seed=400 + i, name=f"RafterF{i}",
                           collection=roof_c), oak)
        paint(timber.strut((x, 0.98, EAVE_Z + 0.10),
                           (x, RIDGE_Y, RIDGE_Z - sag),
                           section=0.062, seed=450 + i, name=f"RafterB{i}",
                           collection=roof_c), oak)
    # Shingle courses down the long front slope.
    for c in range(5):
        t = c / 4.0
        y = FRONT_Y - 0.12 + t * (RIDGE_Y - FRONT_Y + 0.12) * 0.94
        z = EAVE_Z + t * (RIDGE_Z - EAVE_Z) * 0.92
        paint(timber.plank_run(-1.00, 1.00, y, z, count=9, thickness=0.036,
                               depth=0.30,
                               jitter=lambda i, cc=c: _rnd(i * 11 + cc, 5.0),
                               name=f"ShingF{c}", collection=roof_c), shingle)
    for c in range(3):
        t = c / 2.0
        y = 1.00 - t * (1.00 - RIDGE_Y) * 0.9
        z = EAVE_Z + 0.10 + t * (RIDGE_Z - EAVE_Z - 0.10) * 0.9
        paint(timber.plank_run(-1.00, 1.00, y, z, count=9, thickness=0.036,
                               depth=0.30,
                               jitter=lambda i, cc=c: _rnd(i * 13 + cc, 6.0),
                               name=f"ShingB{c}", collection=roof_c), shingle)
    paint(timber.beam(2.06, 0.11, 0.10, centre=(0.0, RIDGE_Y, RIDGE_Z - 0.03),
                      seed=33, bow=0.045, name="Ridge", collection=roof_c), oak)

    # --- the bellows --------------------------------------------------------
    # Oversized and obviously bolted on. Wedge-shaped, hinged at the narrow end.
    bx = -1.06
    paint(bm.brick(0.34, 0.72, 0.30, centre=(bx, -0.10, 0.30), yaw=0.06,
                   round=0.026, seed=300, taper=0.34, chips=0,
                   name="BellowsBody", collection=bel_c), oak)
    paint(bm.brick(0.38, 0.76, 0.06, centre=(bx, -0.10, 0.60), yaw=0.06,
                   round=0.022, seed=301, chips=0, name="BellowsTop",
                   collection=bel_c), oak)
    for i in range(3):
        paint(metal.strap(0.44, centre=(bx, -0.36 + i * 0.26, 0.44),
                          yaw=1.5708, w=0.05, t=0.024, name=f"BelStrap{i}",
                          collection=iron_c), iron)
    # Nozzle into the stone base -- the air has to visibly go somewhere.
    paint(bm.brick(0.42, 0.15, 0.15, centre=(bx + 0.30, -0.10, 0.30),
                   round=0.018, seed=302, chips=0, name="BellowsNozzle",
                   collection=bel_c), oak)
    paint(timber.post(0.30, 0.10, at=(bx, -0.40, 0.0), name="BelLeg0",
                      collection=bel_c), oak_z)
    paint(timber.post(0.30, 0.10, at=(bx, 0.20, 0.0), name="BelLeg1",
                      collection=bel_c), oak_z)

    # --- fire ---------------------------------------------------------------
    ember = []
    for i, (s, ph) in enumerate(((17.0, 0.0), (12.0, 2.1), (7.5, 4.2))):
        m = mat.ember(f"BEmber{i}", color=(1.0, 0.30 + 0.06 * i, 0.05),
                      strength=s, coal_color=(0.085, 0.070, 0.062, 1.0))
        mat.pulse(m, FIRE_FRAMES, base=s, amp=0.45, harmonics=(1, 2, 3),
                  phase=ph)
        ember.append(m)
    for row in range(3):
        y = FRONT_Y + 0.10 + row * 0.14
        for c in range(7):
            x = -MOUTH_HW + 0.07 + c * (MOUTH_HW * 2 - 0.14) / 6.0
            for k in range(1 + int(2 * (1.0 - abs(x) / (MOUTH_HW * 1.4)))):
                rr = 0.042 + 0.018 * _rnd(row * 31 + c * 7 + k, 6.0)
                lump = bm.revolve([(0.0, 0.0), (rr, rr * 0.35),
                                   (rr * 0.72, rr * 0.85), (0.0, rr)],
                                  segments=10, name=f"BC{row}{c}{k}",
                                  collection=glow_c)
                lump.location = (x, y, MOUTH_SILL + k * 0.055)
                bm.set_material(lump, ember[(c + row + k) % 3])

    for ob in bpy.context.scene.objects:
        if ob.type == "MESH" and not ob.name.startswith(("FORGE_", "BC")):
            bm.shade_auto(ob, 44.0)
    print(f"[build] proto B: "
          f"{len([o for o in bpy.context.scene.objects if o.type=='MESH'])} meshes")

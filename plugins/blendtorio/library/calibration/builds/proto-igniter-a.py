"""PROTOTYPE A -- "The Crooked Kettle".

Direction study, not a shippable build, from a stone igniter's concepts brief.

A bulbous plastered kettle with a tall flue leaning off the back and a timber
lean-to over the stoke hole. The flue is the whole idea: height, asymmetry, and
a hard diagonal against all the curves.

It leans BACK rather than sideways, so its overhang sits behind the footprint
where the player puts nothing, instead of over the neighbouring tile.
"""

from __future__ import annotations

from math import cos, floor, pi, sin

from forge.contract import EntitySpec, GlowLight, Margins, Projection

FIRE_FRAMES = 16

SPEC = EntitySpec(
    id="proto-igniter-a",
    mod="__forge-calibration__",
    tiles=(2, 2),
    model_height=2.05,
    frames=1,
    line_length=8,
    passes=("base", "shadow", "glow"),
    pass_frames=(("glow", FIRE_FRAMES),),
    glow_role="working",
    glow_filename="fire.png",
    glow_light=GlowLight(intensity=0.55, size=5.0, color=(1.0, 0.55, 0.22)),
    animation_speed=0.5,
    margins=Margins(left=0.36, right=0.36, top=0.28, bottom=0.30),
    projection=Projection(tilt_deg=45.0),
)

FRONT_Y = -0.86
MOUTH_HW = 0.42
MOUTH_SILL = 0.20
FLUE_X, FLUE_Y = 0.30, 0.46      # off-centre and to the back
FLUE_LEAN = 0.20                 # radians, leaning back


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

    stone = mat.rubble_stone("PStone", (0.395, 0.262, 0.142, 1.0),
                             scale=26.0, variation=0.34, roughness=0.90)
    # Plaster only a little lighter than the stone. Much paler and the belly
    # reads as an egg sitting in a stone nest rather than as the same building.
    plaster = mat.rubble_stone("PPlaster", (0.402, 0.300, 0.196, 1.0),
                               scale=13.0, variation=0.20, roughness=0.94,
                               bump=0.22)
    sooted = mat.rubble_stone("PSoot", (0.145, 0.108, 0.076, 1.0), scale=30.0,
                              variation=0.24, bump=0.25)
    oak = mat.timber("POak", (0.300, 0.175, 0.095, 1.0))
    oak_z = mat.timber("POakZ", (0.272, 0.156, 0.084, 1.0))
    iron = mat.metal("PIron", (0.052, 0.046, 0.042, 1.0), roughness=0.80,
                     grime=0.28, wear=0.14)
    # Anything silhouetted against the sky needs to be lighter than the iron
    # used against stone, or it renders as a black lump with no readable shape.
    iron_pale = mat.metal("PIronPale", (0.135, 0.118, 0.104, 1.0),
                          roughness=0.68, grime=0.22, wear=0.30)

    body_c, flue_c, frame_c, iron_c, glow_c = (
        col("Body"), col("Flue"), col("Timber"), col("Iron"), col("Glow"))

    def paint(objs, m):
        for ob in (objs if isinstance(objs, list) else [objs]):
            bm.set_material(ob, m)
        return objs

    # --- stone footing ------------------------------------------------------
    paint(masonry.footing(0.94, 0.13, depth=0.22, per_side=8,
                          collection=body_c), stone)

    # --- the kettle ---------------------------------------------------------
    # Revolved so the belly is a true curve. Plastered, because a smooth
    # rendered surface between the rough footing and the rough flue is what
    # makes the bulge read as a bulge.
    belly = bm.revolve(
        [(0.62, 0.12), (0.76, 0.30), (0.83, 0.52), (0.84, 0.74),
         (0.78, 0.96), (0.66, 1.14), (0.50, 1.26), (0.34, 1.32), (0.0, 1.34)],
        segments=56, name="Belly", collection=body_c, close_bottom=False,
    )
    bm.shade_auto(belly, 40.0)
    paint(belly, plaster)

    # Iron hoops. They say the thing is under pressure and being held together.
    for hz, hr in ((0.32, 0.775), (0.70, 0.845), (1.02, 0.755)):
        paint(metal.band(hr, hz, h=0.055, t=0.028, segments=48,
                         name=f"Hoop{hz}", collection=iron_c), iron)

    # --- mouth --------------------------------------------------------------
    # Deep round-arched opening. Built as piers plus an arch band, not cut.
    for sx in (-1, 1):
        paint(bm.brick(0.26, 0.30, 0.44,
                       centre=(sx * (MOUTH_HW + 0.13), FRONT_Y + 0.06,
                               MOUTH_SILL),
                       round=0.024, seed=40 + sx, name=f"Pier{sx}",
                       collection=body_c), stone)
    # Arch set INTO the belly, not standing off it. Pushed back so its inner
    # face is flush with the piers; standing proud it detaches and reads as a
    # separate hoop leaning on the building.
    arch = bm.arc_band(MOUTH_HW, MOUTH_HW + 0.20, 0.34, start_deg=0, end_deg=180,
                       segments=22, centre=(0.0, FRONT_Y - 0.02,
                                            MOUTH_SILL + 0.44),
                       name="Arch", collection=body_c)
    bm.shade_auto(arch, 26.0)
    paint(arch, stone)
    paint(bm.brick(MOUTH_HW * 2, 0.44, 0.05,
                   centre=(0.0, FRONT_Y + 0.22, MOUTH_SILL - 0.05),
                   round=0.012, seed=77, name="Hearth", collection=glow_c),
          sooted)
    paint(metal.grate(-MOUTH_HW + 0.05, MOUTH_HW - 0.05, FRONT_Y + 0.02,
                      MOUTH_SILL, 0.40, bars=5, collection=iron_c), iron)

    # --- leaning flue -------------------------------------------------------
    # Stacked stone rings, narrowing and walking backwards as they rise.
    z, r, cnt = 1.16, 0.30, 10
    ox, oy = FLUE_X, FLUE_Y
    for i in range(9):
        ring = bm.brick_ring(r, z, 0.115, count=cnt, depth=0.155,
                             phase=i * 0.31, tilt=0.0, seed0=500 + i * 23,
                             rough=0.008, chips=1,
                             name=f"Flue{i}_", collection=flue_c)
        for ob in ring:
            me = ob.data
            for v in me.vertices:
                v.co.x += ox
                v.co.y += oy
            me.update()
        paint(ring, stone)
        z += 0.098
        oy += FLUE_LEAN * 0.098      # walk backwards as it rises
        r = max(0.16, r - 0.014)
        cnt = max(7, cnt - 1)

    # Iron cowl: a tilted collar and cap. The one hard silhouette accent.
    # Open collar and a canted cap on a stub, so daylight shows under it. A
    # solid dome on top just reads as a black blob at game size.
    collar = bm.tube(r + 0.065, r + 0.010, 0.065, z=0.0, segments=22,
                     name="Cowl", collection=iron_c)
    collar.location = (ox, oy, z)
    paint(collar, iron_pale)
    for i in range(3):
        a = 2.0944 * i
        paint(bm.brick(0.030, 0.030, 0.11,
                       centre=(ox + (r + 0.02) * cos(a),
                               oy + (r + 0.02) * sin(a), z + 0.06),
                       round=0.007, seed=900 + i, chips=0,
                       name=f"CowlLeg{i}", collection=iron_c), iron_pale)
    cap = bm.revolve([(0.0, 0.0), (r + 0.11, 0.0), (r + 0.085, 0.035),
                      (0.0, 0.058)],
                     segments=22, name="CowlCap", collection=iron_c)
    cap.location = (ox, oy, z + 0.17)
    cap.rotation_euler = (0.22, 0.0, 0.5)
    paint(cap, iron_pale)

    # --- timber lean-to -----------------------------------------------------
    # A patched afterthought propped on two posts, sheltering the stoke hole.
    # NO horizontal canopy. A roof plane above and in front of the mouth is
    # geometrically incompatible with a 45 degree camera: the camera looks down
    # onto it, so it always wins and the mouth is never visible. Two attempts
    # confirmed it -- the second read as a workbench laid across the sprite.
    #
    # Instead: flanking posts and a narrow, steeply pitched hood directly over
    # the arch. Steep means it presents an EDGE to the camera rather than a
    # plane, so it frames the mouth instead of covering it.
    for sx in (-1, 1):
        paint(timber.post(0.86, 0.095, at=(sx * 0.74, FRONT_Y - 0.20, 0.0),
                          name=f"HoodPost{sx}", collection=frame_c), oak_z)
        paint(timber.brace((sx * 0.74, FRONT_Y - 0.20, 0.60),
                           (sx * 0.44, FRONT_Y - 0.20, 0.86),
                           section=0.055, name=f"Knee{sx}",
                           collection=frame_c), oak)
    # Cross-rail only, at the posts' heads and BEHIND the arch line -- no roof
    # of any kind. Three attempts confirmed the rule: at a 45 degree camera
    # nothing may sit above and forward of an opening you need to see, however
    # narrow or steeply pitched. Timber on this concept lives beside the mouth,
    # not over it.
    paint(timber.beam(1.62, 0.085, 0.075, centre=(0.0, FRONT_Y - 0.19, 0.86),
                      seed=11, name="HoodPlate", collection=frame_c), oak)
    for sx in (-1, 1):
        paint(timber.peg_pair((sx * 0.74, FRONT_Y - 0.25, 0.90), spread=0.06,
                              r=0.019, length=0.05, name=f"PostPeg{sx}",
                              collection=frame_c), oak_z)

    # --- fire ---------------------------------------------------------------
    ember = []
    for i, (s, ph) in enumerate(((17.0, 0.0), (12.0, 2.1), (7.5, 4.2))):
        m = mat.ember(f"PEmber{i}", color=(1.0, 0.30 + 0.06 * i, 0.05),
                      strength=s, coal_color=(0.085, 0.070, 0.062, 1.0))
        mat.pulse(m, FIRE_FRAMES, base=s, amp=0.45, harmonics=(1, 2, 3),
                  phase=ph)
        ember.append(m)
    for row in range(3):
        y = FRONT_Y + 0.08 + row * 0.14
        for c in range(7):
            x = -MOUTH_HW + 0.08 + c * (MOUTH_HW * 2 - 0.16) / 6.0
            for k in range(1 + int(2 * (1.0 - abs(x) / (MOUTH_HW * 1.4)))):
                rr = 0.044 + 0.018 * _rnd(row * 31 + c * 7 + k, 6.0)
                lump = bm.revolve([(0.0, 0.0), (rr, rr * 0.35),
                                   (rr * 0.72, rr * 0.85), (0.0, rr)],
                                  segments=10, name=f"C{row}{c}{k}",
                                  collection=glow_c)
                lump.location = (x, y, MOUTH_SILL + k * 0.058)
                bm.set_material(lump, ember[(c + row + k) % 3])

    for ob in bpy.context.scene.objects:
        if ob.type == "MESH" and not ob.name.startswith(("FORGE_", "C0", "C1",
                                                         "C2", "Belly")):
            bm.shade_auto(ob, 44.0)
    print(f"[build] proto A: "
          f"{len([o for o in bpy.context.scene.objects if o.type=='MESH'])} meshes")

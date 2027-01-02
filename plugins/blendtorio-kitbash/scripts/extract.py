"""Cut reusable parts out of the donor sheets and record where each one anchors. Called by build_library.py.

Row numbers such as 319 are ids in library/catalog.jsonl. Masks are in the donor cell's own pixels and were traced on
Factorio 2.1.28. A part is skipped when its donor sheet is missing or has changed since then.
"""
import hashlib
import json
import math

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, label as regions

import cuts as C
import sockets
from isolate import isolate
from kit import Missing, cut, solid

PAINTED = "painted/water"       # drawn by cuts.pool, with no donor sheet


def crusher_masks(cells):
    """Trace the two toothed drums in the horizontal crusher, keeping the dark steel between teeth."""
    # Two projected drums overlap in shadow. Shape the ends along the visible
    # arcs of the steel and keep a continuous dark strip down the middle.
    y, x = np.mgrid[:162, :200] + .5
    top = np.interp(x, [32, 38, 46, 56, 65, 73, 84, 92, 101, 110, 120, 127, 133],
                    [54, 44, 39, 35, 35, 38, 42, 37, 35, 34, 35, 39, 48])
    base = np.interp(x, [32, 37, 44, 54, 66, 77, 84, 94, 101, 114, 123, 129, 133],
                     [113, 122, 126, 126, 124, 121, 118, 122, 123, 125, 123, 118, 111])
    border = np.minimum.reduce([x - 33, 132 - x, y - top, base - y])
    alpha = np.rint(255 * gaussian_filter(np.clip(border + .5, 0, 1), .75)).astype("uint8")
    outputs = [[], [], []]
    for cell in cells:
        # Give each shaft one side of the shadow so their union reconstructs the pair.
        for out, keep in zip(outputs, [True, x < 85, x >= 85]):
            a = np.asarray(cell).copy()
            a[:, :, 3] = alpha * keep
            a[a[:, :, 3] == 0] = 0
            out.append(Image.fromarray(a))
    return outputs


def extract(rows, parts, out):
    """Write every part whose donors are present. Returns the part records and {skipped piece: missing sheet}."""
    C.P = P = parts
    out.mkdir(parents=True, exist_ok=True)
    items, skipped = [], {}

    def export(key, family, source, images, tip, anchor=None, label="Foot", r=None, speed=None, kind="Cut", offset=(0, 0)):
        cells = list(images)
        if key == "rocker-drive":       # keep the arm and drop loose pixels of its neighbours
            for a in cells:
                alpha = np.array(a.getchannel("A"))
                groups, _ = regions(alpha > 0)
                alpha[groups != groups[48, 119]] = 0
                assert alpha.any()
                a.putalpha(Image.fromarray(alpha))
        boxes = [a.getbbox() for a in cells if a.getbbox()]
        if not boxes:
            raise ValueError(f"{key} is empty")
        x, y, b, e = (fn(v[i] for v in boxes) for i, fn in enumerate((min, min, max, max)))
        w, h, n = b - x, e - y, len(cells)
        cols = min(n, max(1, min(4096 // w, math.ceil(math.sqrt(n * h / w)))))
        sheet = Image.new("RGBA", (cols * w, math.ceil(n / cols) * h))
        for i, a in enumerate(cells):
            assert a.size == cells[0].size and a.mode == "RGBA"
            sheet.paste(a.crop((x, y, b, e)), (i % cols * w, i // cols * h))
        folder = out / kind.lower()
        folder.mkdir(exist_ok=True)
        sheet.save(folder / (key + ".png"), compress_level=3)
        m = r["meta"] if r else {}
        scale = m.get("scale", .5)
        anchors = {"Foot": [w / 2, h], "Centre": [w / 2, h / 2]}
        if anchor:
            anchors[label] = [anchor[0] - x, anchor[1] - y]
        if r:
            shift = m.get("shift", [0, 0])
            anchors["Source origin"] = [size / 2 - delta * 32 / scale - start - off
                                        for size, delta, start, off in zip((r["w"], r["h"]), shift, (x, y), offset)]
        if kind == "Layer":
            label = "Centre"
            if r["id"] in (164, 165, 278):
                label = "Pivot"
                anchors[label] = [119 - x, 48 - y] if r["id"] == 278 else [r["w"] / 2 - x, r["h"] / 2 - y]
            elif ("steam-" in key or "smoke_" in key) and r["pick"] == "Fluid and heat":
                label = "Foot"
        ax, ay = anchors[label]
        seq = m.get("frame_sequence") or list(range(1, n + 1))
        assert min(seq) >= 1 and max(seq) <= n
        shown = max(seq, key=lambda i: sum(cells[i - 1].getchannel("A").resize((16, 16)).tobytes()))
        cells[shown - 1].crop((x, y, b, e)).save(folder / (key + "-preview.png"))
        row = dict(name=key, kind=kind, family=family, source=source, tip=tip, width=w, height=h, columns=cols, frames=n,
                   scale=scale, anchor=label, anchors=anchors,
                   shift_tiles=[(w / 2 - ax) * scale / 32, (h / 2 - ay) * scale / 32],
                   speed=speed if speed is not None else m.get("animation_speed"), mode=m.get("run_mode", "forward"),
                   sequence=seq, repeat=m.get("repeat_count", 1), sheet=f"{kind.lower()}/{key}.png",
                   preview=f"{kind.lower()}/{key}-preview.png")
        if r:
            row.update(reference=r["id"], donor=r["name"], pack=r["pack"], motion=r["motion"], source_fields=m,
                       source_crop=[x + offset[0], y + offset[1], b + offset[0], e + offset[1]])
        else:
            pack, path = source.split("/", 1)
            row.update(pack=pack, motion="Still" if n == 1 else "Cycle candidate")
            made = source == PAINTED or pack == "parent"
            row["source"] = [source if made else f"sheets/{pack}/graphics/entity/{path}.png"]
        row["steps"] = len(seq)
        row["unique"] = len({hashlib.sha256(a.convert("RGBa").tobytes()).digest() for a in cells})
        (folder / (key + ".json")).write_text(json.dumps(row, indent=2), encoding="utf8")
        items.append(row)

    def section(fn):
        """Run one piece of work now. Record it as skipped when this install lacks its donor."""
        try:
            fn()
        except Missing as gone:
            skipped[f"{fn.__name__}: {gone}"] = str(gone)

    def frames(r):
        m, w, h, last = r["meta"], r["w"], r["h"], -1
        for sheet in r["sheets"]:
            if sheet.removeprefix("sheets/") not in P.usable:
                raise Missing(sheet.removeprefix("sheets/"))
        for i in range(max(m["frame_sequence"]) if m.get("frame_sequence") else m.get("frame_count", 1)):
            line, col = divmod(i, r["cols"])
            page, line = divmod(line, r["lines"])
            if page != last:
                with Image.open(r["paths_on_disk"][page]) as src:
                    im = src.convert("RGBA")
                last = page
            x, y = m.get("x", 0) + col * w, m.get("y", 0) + line * h
            assert x + w <= im.width and y + h <= im.height
            yield im.crop((x, y, x + w, y + h))

    def masked(n, key, points, pin, label, tip):
        r = rows[n - 1]
        offset = tuple(map(min, zip(*points)))

        def trace():
            export(key, r["pick"], r["sheets"], [cut(a, points, .45) for a in frames(r)], tip,
                   (pin[0] - offset[0], pin[1] - offset[1]), label, r, offset=offset)
        trace.__name__ = key
        section(trace)

    def fixed(name, source, draw, tip, family="Vessels and supports", anchor=None, label="Foot"):
        """One still part. draw makes the picture, so a missing donor only skips this part."""
        def still():
            export(name, family, source, [draw()], tip, anchor, label)
        still.__name__ = name
        section(still)

    masked(319, "piston-and-gearbox", [(40, 144), (118, 145), (118, 130), (155, 126), (197, 113), (237, 114), (300, 122),
           (301, 168), (262, 175), (243, 228), (223, 229), (216, 203), (175, 202), (162, 215), (40, 215)], (240, 174), "Gear hub",
           "Seat the piston at left behind a cylinder cover. Hide the upper seam under the deck.")
    masked(319, "steam-valve", [(148, 16), (155, 0), (195, 0), (204, 28), (202, 65), (187, 76), (157, 75), (148, 63)],
           (175, 60), "Valve seat", "Sink the foot into a tank lid.")

    @section
    def crusher_drums():
        crusher = rows[2079]
        for key, anchor, label, images in zip(["crusher-teeth", "crusher-roller-left", "crusher-roller-right"],
                                              [(80, 80), (58, 80), (109, 80)], ["Throat", "Shaft", "Shaft"],
                                              crusher_masks(frames(crusher))):
            export(key, crusher["pick"], crusher["sheets"], images, "48 original frames with traced edges. Align both rollers "
                   "by Source origin, or place their shafts 51 px apart.", anchor, label, crusher)

    masked(331, "turbine-housing", C.HOUSING, (192, 52), "Shaft", "Mount the whole housing on a foot or basin.")
    for n in (2287, 2289):
        for side, x in (("left", 0), ("right", 240)):
            masked(n, f"wheel-truck-{n}-{side}", [(x, 0), (x + 57, 0), (x + 57, 149), (x, 149)], (x + 28, 75), "Axle line",
                   "Pair the two trucks under a travelling bridge.")

    @section
    def fan():
        export("fan-in-rim", "Fans and rotors", C.TURBINE, [C.rotor(i, 1) for i in range(8)],
               "Align the shaft with the centre of a vent.", (68, 52), "Shaft", speed=.6)

    fixed("pressure-tank", C.BOILER, lambda: C.long_tank(P.frame(C.BOILER)), "Cover the splice under the riveted band.")
    fixed("double-ended-drum", C.GENERATOR, C.long_drum, "Seat on two supports with pipe necks behind the ends.")
    fixed("plated-tower", C.REACTOR, C.column, "Set the foot into a foundation.")
    for name, source, area, tip in [("side-capsule", C.CRYO, C.CAPSULE, "Mount beside a larger tank."),
                                    ("rear-vessel", C.REACTOR, C.CAN, "Tuck behind a switch or panel."),
                                    ("lower-boot", C.REACTOR, C.BOOT, "Hang below the shell."),
                                    ("condenser", C.CRYO, C.CONDENSER, "Hide the base behind a tower.")]:
        fixed(name, source, lambda: cut(P.frame(source), area), tip)
    engine, switch, tank = "base/steam-engine/steam-engine-H", "base/power-switch/power-switch", "base/storage-tank/storage-tank"
    fixed("leg", engine, lambda: cut(P.frame(engine, 352, 257), C.LEG, .5), "Pair at equal ground height.")
    fixed("lower-pipe-bank", C.TURBINE, lambda: cut(P.frame(C.TURBINE, 320, 245), C.PLUMBING), "Fit below a barrel.", "Pipework")
    fixed("port-dome", C.GENERATOR, lambda: cut(C.generator(0), C.DOME), "Use behind a socket.", "Pipework")
    for name, area in (("switch-left", C.SWITCH_LEFT), ("switch-right", C.SWITCH_RIGHT)):
        fixed(name, switch, lambda: cut(C.dull(P.frame(switch, 168, 138, 0, 2)), area, .5), "Leave the top terminals clear.",
              "Instruments and power")

    @section
    def coil_and_sump():
        for name, area in (("hot-coil", C.COIL), ("sump", C.SUMP)):
            export(name, "Fluid and heat", C.GENERATOR, [cut(C.generator(i), area) for i in range(6)],
                   "Place at the foot of a tower.", speed=.3)

    @section
    def level_glass():
        for i, name in enumerate(["level-glass", "level-glass-light"]):
            export(name, "Instruments and power", C.CRYO, [C.level_glass(j, 16)[i] for j in range(16)],
                   "Align glass and light by the window centre.", (38, 22), "Window", speed=.25)

    for i, name in enumerate(["basin-rear", "basin-front"]):
        fixed(name, tank, lambda: C.basin()[i], "Sandwich water and supports between the two walls.", "Fluid and heat",
              (108, 85), "Water centre")
    water = []
    for i in range(8):
        a = C.pool(152, 104, i, 8)
        a.putalpha(C.oval(a.size, 76, 52, 76, 52))
        water.append(a)
    export("basin-water", "Fluid and heat", PAINTED, water, "Place between the basin walls.", (76, 52), "Water centre", speed=.6)

    fittings = sockets.Sockets(P)
    for side, word in sockets.WORD.items():
        cover = "base/pipe-covers/pipe-cover-" + word
        fixed("cover-" + side, cover, lambda: solid(P.frame(cover, 128, 128), 150), "Hide when connected.", "Pipework", (64, 64),
              "Port tile")
        for kind in ("plate", "hood"):
            if side == "N" and kind == "hood":
                continue

            @section
            def socket():
                a, (x, y) = getattr(fittings, kind)(side, (1, 1, 1))
                source = ("base/assembling-machine-3/assembling-machine-3-pipe-" + side if kind == "plate" else
                          "space-age/electromagnetic-plant/pipe-connections/electromagnetic-plant-pipe-" + word)
                export(f"{kind}-{side}", "Pipework", source, [a], "Anchor on the centre of the neighbouring pipe tile.",
                       (a.width / 2 - x, a.height / 2 - y), "Port tile")
    for name, (turn, side, *_) in sockets.NECKS.items():
        @section
        def neck():
            a, (x, y) = fittings.neck(name)
            export("neck-" + side, "Pipework", f"base/oil-refinery/{turn}/oil-refinery-{turn}", [a],
                   "Welded neck. Keep the supplied flange.", (a.width / 2 - x, a.height / 2 - y), "Port tile")
    for side, word in (("W", "left"), ("E", "right")):
        fixed("flange-" + side, "base/pipe/pipe-ending-" + word, lambda: fittings.ring(side),
              "Lap the faded edge over a straight tube.", "Pipework", (6, 29), "Ring")

    for name in ("straight-horizontal", "straight-vertical", "corner-down-left", "corner-down-right", "corner-up-left",
                 "corner-up-right"):
        source = "base/pipe/pipe-" + name
        fixed(name, source, lambda: solid(P.frame(source, 128, 128), 150), "Match the pipe tile centres.", "Pipework",
              (64, 64), "Port tile")
    masked(319, "piston-slide", [(41, 151), (153, 150), (154, 204), (141, 211), (44, 211)], (123, 178), "Rod axis",
           "Cover both ends with the cylinder housing.")
    masked(319, "crank-and-gears", [(153, 126), (197, 113), (237, 114), (300, 122), (301, 168), (262, 175), (243, 228),
           (223, 229), (216, 203), (175, 202), (153, 195)], (240, 174), "Gear hub",
           "Place behind a protective lip along the top edge.")
    masked(278, "rocker-drive", [(0, 0), (205, 0), (205, 171), (89, 171), (94, 69), (54, 61), (50, 106), (26, 106), (13, 100),
           (0, 100)], (119, 48), "Pivot", "Hide the left rod end behind a pump collar. Keep the full swing clear.")
    masked(21, "chain-drive", [(1, 0), (147, 0), (147, 38), (127, 60), (90, 61), (47, 62), (1, 51)], (25, 29), "Bearing",
           "Recess the lower seam under a cover.")
    masked(331, "fan-blades", [(192, 9), (216, 12), (235, 21), (247, 35), (250, 50), (246, 65), (235, 78), (214, 88), (191, 92),
           (167, 88), (150, 78), (138, 65), (134, 51), (138, 35), (152, 20), (170, 12)], (192, 52), "Shaft",
           "Seat behind a circular grille or rim.")
    for r in rows:
        if "tip" in r:
            def layer():
                export(f"{r['id']}-{r['files'][0].rsplit('/', 1)[1][:-4]}", r["pick"], r["sheets"], frames(r), r["tip"], r=r,
                       kind="Layer")
            layer.__name__ = f"layer {r['id']}"
            section(layer)
    isolate(out, items, export, section)
    (out / "parts.json").write_text(json.dumps(items, indent=2), encoding="utf8")
    return items, skipped

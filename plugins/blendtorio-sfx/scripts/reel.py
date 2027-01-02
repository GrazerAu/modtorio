"""Numbered listening videos, one per noise, so the user can pick which sounds to keep.

Run when a building needs more main sound choices. Keep noises.json in the sound library's ``candidates`` folder.
    python reel.py <noises.json> <out folder> [noise id ...]
    python reel.py <noises.json> <out folder> <noise id> --keep 7 9    write those new recordings as heard, for `sound add`
    python reel.py <noises.json> <out folder> <noise id> --check   measure gaps without writing
    python reel.py <noises.json> <out folder> <noise id> --replay 3 5   replay only these slots
    python reel.py --cuts hit recording.wav    print suggested times only, use loop for a steady run
Add --library <folder> when the sound library is not in the usual place.
Rendering never marks a take as heard. Numbers always refer to the original list.
Each candidate is {"part": a library part} or {"file": path beside noises.json, "cuts": [[start, end], ...], "turn_down": dB, "rumble": true},
plus "name", "source" and an optional "mark" such as "NEW" or "KEPT". A noise with "loop": true runs without a gap. Any other noise plays its takes on an even beat.
"""
import argparse
import json
import re
import sys
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sound as s  # noqa: E402


RATE, SLOT, GAP, LEVEL = s.RATE, 6.0, .3, -23.0


def FONT(size, bold=False):
    try:
        return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
    except OSError:  # not Windows
        return ImageFont.load_default(size=size)


def loudness(x):
    graph = av.filter.Graph()
    src = graph.add_abuffer(format="fltp", layout="stereo", sample_rate=RATE, time_base=Fraction(1, RATE))
    meter, sink = graph.add("ebur128", "framelog=quiet:metadata=1"), graph.add("abuffersink")
    src.link_to(meter)
    meter.link_to(sink)
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(x, dtype="float32"), format="fltp", layout="stereo")
    frame.sample_rate, frame.pts, frame.time_base = RATE, 0, Fraction(1, RATE)
    av.logging.set_level(av.logging.INFO)
    with av.logging.Capture(local=False) as logs:
        src.push(frame)
        src.push(None)
        while True:
            try:
                sink.pull()
            except (av.error.EOFError, av.error.BlockingIOError):
                break
        del meter, sink, src, graph
    found = re.findall(r"I:\s*(-?[0-9.]+) LUFS", " ".join(str(line[2]) for line in logs))
    return float(found[-1]) if found else s.rms(x)


def lower(x, cut, rumble=False):
    """Turn the top end down by ``cut`` dB above about 1.8 kHz, and take out ``rumble`` below 80 Hz."""
    if not cut and not rumble:
        return x
    f = np.fft.rfftfreq(x.shape[1], 1 / RATE)
    if rumble:
        x = np.fft.irfft(np.fft.rfft(x, axis=1) * np.clip((f - 50) / 60, 0, 1) ** 2, x.shape[1], axis=1).astype(np.float32)
    ramp = np.clip((np.log2(f + 1e-3) - np.log2(1300)) / np.log2(2500 / 1300), 0, 1)
    return np.fft.irfft(np.fft.rfft(x, axis=1) * 10 ** (-cut * ramp / 20), x.shape[1], axis=1).astype(np.float32)


def takes(c):
    if "part" in c:
        return [s.read(LIB.file(f)) for f in PARTS[c["part"]]["files"]][:6]
    x = lower(s.read(HERE / c["file"]), c.get("turn_down", 0), c.get("rumble"))
    return [x[:, int(a * RATE):int(b * RATE) if b else None] for a, b in c.get("cuts") or [[0, None]]]


def body(x, drop):
    """The take without its slow start and its dying tail."""
    env = s.envelope(x, 10)
    loud = np.flatnonzero(env > np.percentile(env, 90) - drop)
    return x[:, loud[0] * RATE // 100:(loud[-1] + 1) * RATE // 100]


def ring(pieces, part):
    """Join the pieces end to end and back to the start, each fading into the next."""
    n = max(64, int(min(p.shape[1] for p in pieces) * part))
    up = np.sin(np.linspace(0, np.pi / 2, n, dtype=np.float32))
    out = np.zeros((2, sum(p.shape[1] - n for p in pieces)), np.float32)
    at = 0
    for p in pieces:
        p = p.copy()
        p[:, :n] *= up
        p[:, -n:] *= up[::-1]
        where = (at + np.arange(p.shape[1])) % out.shape[1]
        np.add.at(out, (slice(None), where), p)
        at += p.shape[1] - n
    return out


def swing(x):
    env = s.envelope(np.concatenate([x, x], 1), 30)
    return float(np.percentile(env, 95) - np.percentile(env, 3))


def gapless(clips):
    """One loop with no silence in it. A game file that already loops is left as it is."""
    if len(clips) == 1 and s.loops(clips[0]) and clips[0].shape[1] >= RATE:
        return clips[0]
    if len(clips) == 1 and clips[0].shape[1] > 3 * RATE:
        x = body(clips[0], 14)
        return filled(ring([x], min(.2, .4 * RATE / x.shape[1])))
    whole = sum(x.shape[1] for x in clips)
    tries = [ring([body(x, drop) for x in clips], part) for drop in (9, 14, 20) for part in (.12, .2, .3, .4)]
    # Short loops flutter, so losing length counts against a smoother join. A heard gap counts most.
    return filled(min(tries, key=lambda y: swing(y) + 25 * (1 - y.shape[1] / whole) + 200 * max(0, quiet_gap(np.concatenate([y, y], 1)) - .05)))


def filled(x):
    """Lay shifted copies over loose material until no gap between falls is longer than 0.1 s."""
    gap = lambda y: quiet_gap(np.concatenate([y, y], 1))  # noqa: E731
    layers = x
    for _ in range(3):
        if gap(layers) <= .1:
            break
        layers = min([layers] + [layers + np.roll(x, int(x.shape[1] * k / 24), 1) for k in range(3, 22)], key=gap)
    return layers


def quiet_gap(x, drop=22):
    """Longest stretch, in seconds, that falls ``drop`` dB below the loud parts."""
    env = s.envelope(x, 10)
    best = run = 0
    for low in env < np.percentile(env, 90) - drop:
        run = run + 1 if low else 0
        best = max(best, run)
    return best / 100


def suggest_cuts(x, kind):
    """Suggest windows in seconds. Leave timing, filtering and acceptance to the caller."""
    if not x.size or not np.isfinite(x).all() or np.max(np.abs(x)) < 1e-6:
        return []
    duration = x.shape[1] / RATE
    if kind == "loop":
        # Compare 4.3 s windows at quarter-second intervals, including the join.
        env = s.envelope(x, 50)
        width = 86
        if len(env) <= width:
            return [[0, duration]]
        starts = range(0, len(env) - width + 1, 5)
        means = [float(env[i:i + width].mean()) for i in starts]
        floor = np.percentile(means, 55) - 3

        def cost(k):
            i = starts[k]
            window = x[:, i * RATE // 20:(i + width) * RATE // 20]
            if np.max(np.abs(window)) < 1e-6:
                return float("inf")
            gap = quiet_gap(np.tile(window, 2))
            low, high = np.percentile(env[i:i + width], [8, 92])
            return max(0, gap - .1) * 60 + high - low + max(0, floor - means[k])

        best = min(range(len(starts)), key=cost)
        i = starts[best]
        return [[i / 20, (i + width) / 20]] if np.isfinite(cost(best)) else []

    # Keep the attack and trailing decay, stopping before the following event.
    events = s.events(x, 18)
    env = s.envelope(x)
    cuts = []
    for i, (start, end, peak) in enumerate(events):
        limit = min(duration, start + 2.8)
        if i + 1 < len(events):
            limit = min(limit, round(events[i + 1][0] - .01, 2))
        j = round(end * 100)
        while j < len(env) and j / 100 < limit and env[j] > peak - 34:
            j += 1
        a, b = max(0, round(start - .01, 2)), min(limit, j / 100)
        if b - a >= .04:
            cuts.append((peak, [a, b]))
    return sorted(cut for _, cut in sorted(cuts, reverse=True)[:4])


def slot(c, loop):
    """One candidate's turn, and its longest quiet gap."""
    length = int((SLOT - GAP) * RATE)
    out = np.zeros((2, int(SLOT * RATE)), np.float32)
    clips = takes(c)
    gap = 0
    if loop:
        x = gapless(clips)
        x = np.tile(x, (1, length // x.shape[1] + 2))[:, :length]
        gap = quiet_gap(x)
        out[:, :length] = s.fade(x, .15, .3)
    else:
        clips = [s.fade(x[:, :int(2.8 * RATE)], .002, .05) for x in clips]
        step = max(int(.7 * RATE), max(x.shape[1] for x in clips) + int(.08 * RATE))
        for i in range(max(1, (length - max(x.shape[1] for x in clips)) // step + 1)):
            x = clips[i % len(clips)][:, :length - i * step]
            out[:, i * step:i * step + x.shape[1]] += x
    for _ in range(4):
        out = out * 10 ** ((LEVEL - loudness(out)) / 20)
        if np.abs(out).max() <= .89:
            break
        out = hold(out)
    return out, gap


def hold(x, top=.89):
    """Duck the few loudest instants so a spiky sound can play as loud as the rest."""
    need = np.minimum(1, top / (np.abs(x).max(0) + 1e-9))
    n = int(.004 * RATE)
    low = np.lib.stride_tricks.sliding_window_view(np.pad(need, n, mode="edge"), 2 * n + 1).min(1)
    soft = np.convolve(np.pad(low, n // 2, mode="edge"), np.ones(n) / n, "same")[n // 2:n // 2 + x.shape[1]]
    return (x * soft).astype(np.float32)


def card(noise, rows, now):
    half = (len(rows) + 1) // 2
    im = Image.new("RGB", (1280, 170 + 76 * half), "#101716")
    d = ImageDraw.Draw(im)
    d.text((36, 20), noise["title"], font=FONT(42, True), fill="#faf2df")
    d.text((36, 80), noise["for"], font=FONT(24), fill="#b6c3bb")
    for i, (number, c) in enumerate(rows):
        x, y = 30 + (i // half) * 615, 136 + (i % half) * 76
        on = i == now
        d.rounded_rectangle((x, y, x + 604, y + 66), 10, fill="#2b5a4c" if on else "#1b2523", outline="#88e4cc" if on else "#34443f", width=3 if on else 1)
        d.text((x + 16, y + 8), str(number), font=FONT(36, True), fill="#ffbb82")
        d.text((x + 76, y + 6), c["name"][:46], font=FONT(25, True), fill="#faf2df")
        tag = (c["source"] + (", top end turned down" if c.get("turn_down") else ""))[:66]
        if c.get("mark"):
            d.text((x + 590, y + 8), c["mark"], font=FONT(18, True), fill="#ffbb82" if c["mark"] == "NEW" else "#88e4cc", anchor="ra")
        d.text((x + 76, y + 37), tag, font=FONT(18), fill="#88e4cc" if "file" in c else "#b6c3bb")
    return im


def choices(noise, replay=()):
    """Keep the user's slot numbers even when earlier takes are skipped."""
    return [(n, c) for n, c in enumerate(noise["candidates"], 1)
            if c.get("mark") != "REJECTED" and (n in replay if replay else c.get("mark") not in ("KEPT", "HEARD"))]


def reel(noise, out, check, replay=()):
    rows, fps, sounds = choices(noise, replay), 5, []
    if len(rows) > 12:
        raise SystemExit("Choose at most 12 sounds per reel")
    if not rows:
        print(f"{noise['id']}: no new choices, no reel written")
        return
    for number, c in rows:
        x, gap = slot(c, noise.get("loop"))
        got = loudness(x)
        notes = ("  GAP" if gap > .15 else "") + ("  QUIET" if got < LEVEL - 1.5 else "")
        print(f"  {noise['id'][:2]}-{number:<2} {c['name'][:40]:40} {got:6.1f} LUFS  gap {gap:.2f} s{notes}")
        sounds.append(x)
    if check:
        return
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{noise['id']}.mp4"
    with av.open(str(target), "w", options={"movflags": "+faststart"}) as box:
        first = card(noise, rows, 0)
        video = box.add_stream("libx264", rate=fps)
        video.width, video.height, video.pix_fmt, video.options = first.width, first.height, "yuv420p", {"crf": "24", "preset": "fast"}
        track = box.add_stream("aac", rate=RATE, layout="stereo")
        track.bit_rate = 192000
        count = int(SLOT * fps)
        for i in range(len(rows)):
            frame = av.VideoFrame.from_image(card(noise, rows, i))
            for k in range(count):
                frame.pts, frame.time_base = i * count + k, Fraction(1, fps)
                box.mux(video.encode(frame))
        box.mux(video.encode(None))
        s.feed(box, track, np.concatenate(sounds, 1))
    print(f"{noise['id']}: {len(rows)} sounds, {len(rows) * SLOT:.0f} s, {target.stat().st_size // 1024} KB")


def keep(noise, out, numbers):
    for n in numbers:
        c = noise["candidates"][n - 1]
        if "file" in c:
            gap = np.zeros((2, int(.3 * RATE)), np.float32)
            x = gapless(takes(c)) if noise.get("loop") else np.concatenate([y for t in takes(c) for y in (s.fade(t), gap)][:-1], 1)
            s.write(out / f"{noise['id']}-{n}.wav", x, "pcm_s16le")
            print(f"{n} {c['name']}: \"{c['title']}\" by {c['author']}, {c['url']}, {c['licence']}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # Windows pipes are not UTF-8, and titles can be in any script
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    if sys.argv[1:2] == ["--cuts"]:
        parser.add_argument("--cuts", required=True, choices=("hit", "loop"))
        parser.add_argument("recording", type=Path)
        args = parser.parse_args()
        print(json.dumps({"cuts": suggest_cuts(s.read(args.recording), args.cuts)}))
        sys.exit(0)
    parser.add_argument("file", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--library")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep", type=int, nargs="+")
    mode.add_argument("--replay", type=int, nargs="+")
    args = parser.parse_args()
    numbers = args.keep or args.replay or []
    if numbers and len(args.ids) != 1:
        parser.error("Choose one noise ID for numbered picks or replays")
    if args.keep and args.check:
        parser.error("Use --check before exporting picks")
    HERE = args.file.resolve().parent
    groups = json.loads(args.file.read_text(encoding="utf-8"))
    if set(args.ids) - {n["id"] for n in groups}:
        parser.error("Unknown noise ID")
    try:
        LIB = s.Library.configured(args.library)
        PARTS = LIB.parts()
    except s.SoundError as problem:
        raise SystemExit(f"sound: {problem}")
    for noise in groups:
        if args.ids and noise["id"] not in args.ids:
            continue
        if any(n < 1 or n > len(noise["candidates"]) for n in numbers):
            parser.error("Slot number outside this noise's list")
        if any(noise["candidates"][n - 1].get("mark") == "REJECTED" for n in numbers):
            parser.error("Rejected takes are unavailable")
        if args.keep:
            args.out.mkdir(parents=True, exist_ok=True)
            keep(noise, args.out, args.keep)
        else:
            reel(noise, args.out, args.check, args.replay or ())

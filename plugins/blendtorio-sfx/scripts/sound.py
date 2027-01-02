"""Sound parts library: the sounds in your own Factorio install taken apart, plus sounds you add, for kitbashing.

    sound.py build --check                                                    say what would be cut and write nothing
    sound.py build [--factorio-data <folder>] [--dump <dump.json>] [--jobs N] cut the game's sounds, write the index and page
    sound.py find <words> [--kind bed|layer|hit|stroke|run] [--max N]         search by material, action, source or building
    sound.py show <part id>                                                   one part in full
    sound.py add <file> --name <id> --licence <..> --from <..> [...]          cut and record a sound from elsewhere
    sound.py mix <recipe.json> [more] --out <folder> [--picture <loop>]       playable preview, with moving picture
    sound.py wire <recipe.json> --out <folder> --mod <folder>                 working_sound Lua and the files to ship

The library lives in ~/blendtorio-sfx. Put --library <folder> before the verb, or set BLENDTORIO_SFX, for another place.
It takes about 100 MB. Whole game files stay in the install and are named by path. Cuts of them can be built again. The
sounds you add cannot, so back up the library's ``added`` folder. ``find``, ``show`` and ``build --check`` write nothing,
and nothing here writes to a mod or to the game.

The plugin ships no Factorio sound, because Wube's terms allow its assets to be distributed only as part of a mod. Keep
the built library on this computer. Build again after a Factorio update. Needs PyAV, numpy, scipy and Pillow.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import uuid
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from fractions import Fraction
from pathlib import Path

SHIPPED = Path(__file__).resolve().parent.parent / "library"  # search hints for the unmodded game, no sound
MARK = "sfx-library.json"

RATE = 44100
DUPLICATE_SECONDS = .030
LOOP_FADE_TICKS = 4
QUIET_LOUD = (-42, -25)  # beds of the base game's working buildings at their own volume, 2.1.28: pump to biolab
NOT_CUT = ("/creatures/", "/enemies/", "/programmable-speaker/")
ONLY_LOOPS_CUT = ("/walking/", "/fight/", "/bullets/", "/particles/", "/item/")
KINDS = ("bed", "layer", "hit", "stroke", "run")
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
LICENCES = {"cc0": "no credit needed", "cc-by": "needs --title, --author and --licence-url, which go in the mod's credits",
            "cc-by-nc": "as cc-by, for free mods only",
            "own": "recorded by the user", "generated": "made by a generator whose terms allow it",
            "approved": "other terms the user accepted, with both in --note"}
CREDITED = ("cc-by", "cc-by-nc")
WORDS = {  # file-name words -> plain search words
    "metal": "metal metallic iron steel clunk clank anvil rail plate pipe tank", "wood": "wood wooden timber",
    "stone": "stone rock rocks brick bricks concrete pebble ore gravel", "glass": "glass",
    "water": "water splash waterlap shallow deep river wave fluid flow pump offshore",
    "steam": "steam smoke puff hiss vent air pneumatic exhaust boiler mask",
    "fire": "fire furnace flame flamethrower burn burner boiler heating lava whoosh",
    "electric": "electric tesla lightning accumulator substation spark zap transformer beacon electromagnetic roboport",
    "gear": "gear gears mech ratchet assembling belt inserter winch chain cog",
    "motor": "engine motor turbine drill driving rotor centrifuge train",
    "scrape": "scrape slide sliding drag grind grinding crusher recycler", "click": "button switch click lock latch blip",
    "bubble": "bubble chemical biochamber bioreactor slime refinery cryogenic", "door": "open close opening closing hatch door",
    "impact": "impact hit drop hammer stop clamp blade", "alarm": "siren alarm buzzer bell",
    "explosion": "explosion explosions detonate", "plant": "plant tree bush moss growth leaves", "wind": "wind windy gust",
    "creature": "creatures biter spitter worm enemies wriggler strafer stomper demolisher roar fish spawner"}


class SoundError(Exception):
    pass


def tools():
    try:
        import av
        import numpy as np
        import scipy.ndimage
    except ImportError as exc:
        raise SoundError("PyAV, numpy, scipy and Pillow are required: python -m pip install av numpy scipy pillow") from exc
    return av, np, scipy.ndimage


def find_data() -> Path | None:
    """The data folder of a Factorio install in the usual places, or None."""
    named, home = os.environ.get("FACTORIO_DATA"), Path.home()
    places = [named] if named else [
        "C:/Program Files (x86)/Steam/steamapps/common/Factorio/data", "C:/Program Files/Factorio/data",
        home / ".steam/steam/steamapps/common/Factorio/data", home / ".local/share/Steam/steamapps/common/Factorio/data",
        home / "Library/Application Support/Steam/steamapps/common/Factorio/factorio.app/Contents/data",
        "/Applications/factorio.app/Contents/data"]
    return next((Path(p).resolve() for p in places if (Path(p) / "base/info.json").is_file()), None)


def db(value: float) -> float:
    return 20 * math.log10(max(float(value), 1e-9))


# ---- where things live -------------------------------------------------------------------------

class Library:
    """The library's three places: the game's files, the cuts made from them, and the user's own additions."""

    def __init__(self, game: Path, cuts: Path, home: Path):
        self.game, self.cuts, self.home = Path(game), Path(cuts), Path(home)

    @classmethod
    def configured(cls, home: str | None = None, data: str | None = None) -> "Library":
        place = Path(home or os.environ.get("BLENDTORIO_SFX") or Path.home() / "blendtorio-sfx").expanduser().resolve()
        known = data or read_json(place / MARK, {}).get("factorio_data")
        game = Path(known).expanduser().resolve() if known else find_data()
        if game is None or not (game / "base/info.json").is_file():
            raise SoundError(f"no Factorio {'at ' + str(game) if game else 'install'} found: "
                             "run `sound.py build --factorio-data <the folder that holds base/>`")
        version = json.loads((game / "base/info.json").read_text(encoding="utf-8"))["version"]
        return cls(game, place / "cuts" / version, place)

    def claim(self) -> None:
        """Mark the library's folder before the first write, and refuse one that holds anything else."""
        if self.home.is_relative_to(self.game):
            raise SoundError(f"{self.home} is inside the Factorio data folder: choose another with --library")
        if self.home.is_relative_to(SHIPPED.parent):
            raise SoundError(f"{self.home} is inside the plugin, which an update replaces: choose another with --library")
        if mod := mod_around(self.home):
            raise SoundError(f"{self.home} is inside the mod {mod}, which would ship it: choose another with --library")
        unfinished = (self.home / MARK).with_suffix(".tmp")
        if self.home.exists() and not (self.home / MARK).is_file() and any(p != unfinished for p in self.home.iterdir()):
            raise SoundError(f"{self.home} holds other files: choose a new or empty folder with --library")
        save_json(self.home / MARK, {"factorio_data": str(self.game), "factorio": self.cuts.name}, indent=1)
        (self.home / ".gitignore").write_text("*\n", encoding="utf-8")  # Wube's sounds must not reach a repository

    def file(self, ref: str) -> Path:
        where, _, rel = ref.partition(":")
        root = {"game": self.game, "cut": self.cuts, "added": self.home / "added"}.get(where)
        if root is None or not rel or ".." in Path(rel).parts:
            raise SoundError(f"not a library file: {ref}")
        return root / rel

    def added(self) -> list[dict]:
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.home.glob("added/*/record.json"))]

    def parts(self) -> dict[str, dict]:
        index = self.cuts / "index.json"
        if not index.is_file():
            raise SoundError("the library is not built yet: run `sound.py build`")
        rows = json.loads(index.read_text(encoding="utf-8"))["parts"] + [p for a in self.added() for p in a["parts"]]
        guesses = read_json(SHIPPED / "guesses.json", {})
        return {row["id"]: {**row, **({"sounds_like": guesses[row["id"]]} if guesses.get(row["id"]) else {})} for row in rows}

    def part(self, parts: dict[str, dict], name: str) -> dict:
        if name in parts:
            return parts[name]
        near = [i for i in parts if name.split("/")[-1].split(".")[0] in i][:6]
        raise SoundError(f"no part '{name}'" + (f"; close: {', '.join(near)}" if near else ""))


# ---- reading and writing sound -----------------------------------------------------------------

def read(path: Path):
    av, np, _ = tools()
    with av.open(str(path)) as source:
        stored = source.streams.audio[0].rate
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
        blocks = [f.to_ndarray() for g in source.decode(audio=0) for f in resampler.resample(g)]
        blocks += [f.to_ndarray() for f in resampler.resample(None)]
    if not blocks:
        raise SoundError(f"no sound in {path}")
    x = np.concatenate(blocks, 1)
    length = ogg_length(path)
    if length is None:
        return x
    # The decoder can hand back part of a block too much or too little at the end, which would click in a loop.
    length = round(length * RATE / stored)
    return x[:, :length] if x.shape[1] >= length else np.pad(x, ((0, 0), (0, min(length - x.shape[1], 1024))), mode="edge")


def ogg_length(path: Path) -> int | None:
    """The sample count an Ogg file states in its last page, which is where the game stops."""
    with open(path, "rb") as file:
        if file.read(4) != b"OggS":
            return None
        file.seek(max(0, file.seek(0, 2) - 66000))
        tail = file.read()
    at = tail.rfind(b"OggS")
    return int.from_bytes(tail[at + 6:at + 14], "little", signed=True) if at >= 0 else None


def write(path: Path, x, codec: str = "libvorbis") -> None:
    av, np, _ = tools()
    path.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(path), "w") as out:
        stream = out.add_stream(codec, rate=RATE, layout="stereo")
        if codec == "libvorbis":
            stream.codec_context.bit_rate = 160000
        feed(out, stream, x)


def feed(out, stream, x) -> None:
    av, np, _ = tools()
    planar = "s16" not in stream.codec_context.format.name
    for start in range(0, x.shape[1], 1024):
        block = np.ascontiguousarray(x[:, start:start + 1024], dtype=np.float32)
        if not planar:
            block = (np.clip(block, -1, 1) * 32767).astype(np.int16).T.reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(block), format="fltp" if planar else "s16", layout="stereo")
        frame.sample_rate, frame.pts, frame.time_base = RATE, start, Fraction(1, RATE)
        out.mux(stream.encode(frame))
    out.mux(stream.encode(None))


# ---- taking a sound apart ----------------------------------------------------------------------

def envelope(x, ms: int = 10):
    """Level in dB for each ``ms`` milliseconds."""
    _, np, _ = tools()
    size = RATE * ms // 1000
    count = x.shape[1] // size
    if not count:
        return np.array([db(np.sqrt((x ** 2).mean()))])
    return 20 * np.log10(np.sqrt((x[:, :count * size].reshape(2, count, size) ** 2).mean((0, 2))) + 1e-6)


def rms(x) -> float:
    return db(float((x ** 2).mean()) ** .5)


def split(x, loop: bool = True, size: int = 2048, hop: int = 512, window: float = 1.6):
    """(steady, moving), which add back up to ``x``. Steady is what each pitch band keeps up for ``window`` seconds."""
    _, np, nd = tools()
    length = x.shape[1]
    pad = max(size, int(RATE * window))
    y = np.pad(x, ((0, 0), (pad, pad)), mode="wrap" if loop else "constant")
    y = np.pad(y, ((0, 0), (0, (-(y.shape[1] - size)) % hop)))
    taper = np.hanning(size + 1)[:-1].astype(np.float32)
    count = (y.shape[1] - size) // hop + 1
    bands = np.fft.rfft(y[:, np.arange(size)[None] + hop * np.arange(count)[:, None]] * taper, axis=-1)
    level = nd.uniform_filter1d(np.sqrt((np.abs(bands) ** 2).mean(0)), 3, axis=1)
    coarse = level[::4]
    floor = nd.percentile_filter(coarse, 35, size=(int(window * RATE / hop / 4) | 1, 1), mode="nearest")
    floor = np.repeat(floor, 4, axis=0)[:count]
    keep = np.clip(1.6 * floor / (level + 1e-9), 0, 1)
    keep = nd.uniform_filter1d(nd.uniform_filter1d(keep, 3, axis=0), 5, axis=1)
    pieces = np.fft.irfft(bands * keep, size, axis=-1) * taper
    total, weight = np.zeros_like(y), np.zeros(y.shape[1], np.float32)
    for i in range(count):
        total[:, i * hop:i * hop + size] += pieces[:, i]
        weight[i * hop:i * hop + size] += taper * taper
    steady = (total / np.maximum(weight, 1e-3))[:, pad:pad + length]
    # Short clicks smear across a whole block above, so hold what is left near its own recent level.
    edge = "wrap" if loop else "nearest"
    power = lambda y, span: np.sqrt(np.maximum(nd.uniform_filter1d(y, span, mode=edge), 0)) + 1e-7  # noqa: E731
    fast = power((steady ** 2).mean(0), 64)
    slow = power(np.minimum(fast, 3 * np.median(fast)) ** 2, RATE // 4)
    hold = nd.minimum_filter1d(np.clip(1.6 * slow / fast, 0, 1), 64, mode=edge)
    steady = (steady * nd.uniform_filter1d(hold, 64, mode=edge)).astype(np.float32)
    return steady, x - steady


def bands_of(x) -> dict[str, object]:
    """Low rumble, middle and air, which add back up to ``x`` and loop where ``x`` loops."""
    _, np, _ = tools()
    spectrum = np.fft.rfft(x, axis=1)
    pitch = np.fft.rfftfreq(x.shape[1], 1 / RATE)
    ramp = lambda a, b: .5 - .5 * np.cos(np.pi * np.clip((np.log2(pitch + 1e-3) - math.log2(a)) / math.log2(b / a), 0, 1))  # noqa: E731
    above_low, above_mid = ramp(180, 320), ramp(2000, 3200)
    masks = {"low": 1 - above_low, "mid": above_low * (1 - above_mid), "air": above_low * above_mid}
    return {name: np.fft.irfft(spectrum * mask, x.shape[1], axis=1).astype(np.float32) for name, mask in masks.items()}


def events(x, reach: float = 14) -> list[tuple[float, float, float]]:
    """(start, end, level) in seconds and dB for each separate sound, loudest within ``reach`` dB of the top."""
    _, np, _ = tools()
    level = envelope(x)
    quiet, top = float(np.percentile(level, 20)), float(level.max())
    start_at, found, i = max(quiet + 8, top - reach, -60), [], 0
    while i < len(level):
        if level[i] < start_at:
            i += 1
            continue
        begin, end, peak = i, i, level[i]
        while begin > 0 and level[begin - 1] < level[begin] and i - begin < 4:
            begin -= 1
        while end + 1 < len(level):
            end += 1
            peak = max(peak, level[end])
            if level[end] < max(peak - 32, quiet + 2):
                break
            if end - i > 7 and level[end] > start_at and level[end] - level[end - 5:end].min() > 9:
                end -= 2
                break
        found.append((begin * .01, (end + 1) * .01, round(float(peak), 1)))
        i = end + 1
    return found


def fade(x, head: float = .002, tail: float = .03):
    _, np, _ = tools()
    x = x.copy()
    a, b = min(int(head * RATE), x.shape[1] // 2), min(int(tail * RATE), x.shape[1] // 2)
    if a:
        x[:, :a] *= np.linspace(0, 1, a, dtype=np.float32)
    if b:
        x[:, -b:] *= np.cos(np.linspace(0, math.pi / 2, b, dtype=np.float32)) ** 2
    return x


def loops(x) -> bool:
    """A sound that runs at full level through its own end and start."""
    _, np, _ = tools()
    if x.shape[1] < RATE:
        return False
    level = envelope(x, 50)
    middle = float(np.median(level))
    ends = float(max(level[0], level[1])), float(max(level[-2], level[-1]))
    return middle > -60 and min(ends) > middle - 8 and abs(ends[0] - ends[1]) < 12


def beat(x) -> float | None:
    """Seconds between the strokes of a machine that repeats itself, or None."""
    _, np, _ = tools()
    level = envelope(x)
    if len(level) < 120 or np.percentile(level, 95) - np.percentile(level, 20) < 4:
        return None
    level = np.maximum(level, np.percentile(level, 5))
    wave = np.fft.rfft(level - level.mean(), 2 * len(level))
    match = np.fft.irfft(np.abs(wave) ** 2)[:len(level)]
    match = match / (match[0] + 1e-9) * len(level) / np.arange(len(level), 0, -1)
    low, high = 25, min(400, len(level) // 2)
    if high <= low + 2 or match[low:high].max() < .45:
        return None
    best = match[low:high].max()
    for lag in range(low, high):
        if match[lag] >= best - .06 and match[lag] >= match[lag - 1] and match[lag] >= match[lag + 1]:
            return lag * .01
    return None


def shape(x, kind: str) -> dict:
    """Length, level, brightness and pace of one part."""
    _, np, _ = tools()
    power = np.abs(np.fft.rfft(x[:, :RATE * 20], axis=1)) ** 2
    power, pitch = power.sum(0), np.fft.rfftfreq(min(x.shape[1], RATE * 20), 1 / RATE)
    whole = power.sum() + 1e-12
    tone = [round(float(power[(pitch >= a) & (pitch < b)].sum() / whole), 2) for a, b in ((0, 250), (250, 2500), (2500, RATE))]
    steady_level = rms(x) if kind in ("bed", "layer") else float(envelope(x, 50).max())
    row = {"seconds": round(x.shape[1] / RATE, 2), "level": round(steady_level, 1),
           "peak": round(db(np.abs(x).max()), 1), "tone": tone}
    found = len(events(x)) if kind in ("bed", "layer", "run") else 0
    if found > 1 and np.percentile(envelope(x), 95) - np.percentile(envelope(x), 20) > 4:
        row["per_minute"] = round(found * 60 / (x.shape[1] / RATE))
    return row


def take_apart(x, looped: bool = False) -> tuple[str, list[tuple[str, str, object]]]:
    """(kind of the whole sound, [(suffix, kind, samples)]) for one file. ``looped``: the game is known to loop it."""
    _, np, _ = tools()
    if not looped and not loops(x):
        found = events(x, 18)
        if len(found) < 2 or x.shape[1] < RATE * 1.2:
            return ("hit" if x.shape[1] < RATE * 2.5 else "run"), []
        return "run", pick(x, found, "hit", 5)
    out: list[tuple[str, str, object]] = []
    steady, moving = split(x)
    found = events(moving)
    swing = np.percentile(envelope(moving, 50), 95) - np.percentile(envelope(steady, 50), 50)
    busy = bool(found) and swing > -14 and rms(steady) > -50
    if busy:
        out += [("steady", "layer", steady), ("rhythm", "layer", moving)]
    base, whole = (steady if busy else x), rms(steady if busy else x)
    split_up = {name: y for name, y in bands_of(base).items() if rms(y) > whole - 18}
    if len(split_up) > 1:
        out += [(name, "layer", y) for name, y in split_up.items()]
    if found:
        out += pick(moving, found, "hit", 6)
    period = beat(x)
    if period:
        out += strokes(x, period)
    return "bed", out


def pick(x, found, name: str, most: int) -> list[tuple[str, str, object]]:
    """Cut single events that differ most from each other. Faint ones would need too much gain to be clean."""
    _, np, _ = tools()
    cuts = []
    for start, end, level in found:
        piece = x[:, int(start * RATE):int(end * RATE)]
        if piece.shape[1] >= RATE * .08 and db(np.abs(piece).max()) > -32 and len(events(piece, 10)) == 1:
            power = np.abs(np.fft.rfft(piece.mean(0), 4096)) ** 2
            edges = np.geomspace(3, 2048, 17).astype(int)
            look = np.array([10 * np.log10(power[a:b].mean() + 1e-12) for a, b in zip(edges, edges[1:])])
            cuts.append((level, piece, np.append(look - look.mean(), 20 * math.log10(piece.shape[1] / RATE))))
    cuts.sort(key=lambda c: -c[0])
    chosen = cuts[:1]
    while len(chosen) < min(most, len(cuts)):
        far = max((c for c in cuts if not any(c is k for k in chosen)),
                  key=lambda c: min(float(np.abs(c[2] - k[2]).mean()) for k in chosen))
        if min(float(np.abs(far[2] - k[2]).mean()) for k in chosen) < 1.5:
            break
        chosen.append(far)
    return [(f"{name}-{i}", "hit", fade(c[1], .002, min(.08, c[1].shape[1] / RATE / 4))) for i, c in enumerate(chosen, 1)]


def strokes(x, period: float, most: int = 4) -> list[tuple[str, str, object]]:
    """Whole single strokes of a repeating machine, cut where it is quietest."""
    _, np, _ = tools()
    level, step = envelope(x), round(period * 100)
    rounds = len(level) // step
    quiet = int(level[:rounds * step].reshape(rounds, step).mean(0).argmin())
    starts = [s for s in range(quiet, len(level) - step, step)]
    picked = starts[::max(1, len(starts) // most)][:most]
    return [(f"stroke-{i}", "stroke", fade(x[:, s * RATE // 100:(s + step) * RATE // 100], .008, .03))
            for i, s in enumerate(picked, 1)]


def bring_up(x, kind: str):
    """Bring a cut to a working level. Beds sit at -24 dB and hits peak at -6 dB, with at most 24 dB of gain."""
    _, np, _ = tools()
    peak = db(np.abs(x).max())
    gain = -6 - peak if kind in ("hit", "stroke") else min(-24 - rms(x), -3 - peak)
    gain = round(max(-24.0, min(24.0, gain)), 1)
    return x * np.float32(10 ** (gain / 20)), gain


# ---- the index ---------------------------------------------------------------------------------

def plain_words(name: str) -> list[str]:
    found = set(re.split(r"[^a-z]+", name.lower()))
    return sorted(tag for tag, words in WORDS.items() if found & set(words.split()))


def family(rel: str) -> str:
    """``base/sound/car-metal-impact-2.ogg`` -> ``base/car-metal-impact``."""
    pack, _, rest = rel.partition("/sound/")
    bits = rest[:-4].split("/")
    if len(bits) > 1 and bits[-1].startswith(bits[-2]):
        bits.pop(-2)
    return f"{pack}/{'/'.join(b for b in bits if b != 'entity')}"


def names_for(rels: list[str]) -> dict[str, str]:
    """A short part id for each game file, with more of its path where two files would share one."""
    short: dict[str, list[str]] = {}
    for rel in rels:
        short.setdefault(family(rel), []).append(rel)
    return {rel: name if len(members) == 1 else rel[:-4].replace("/sound/", "/", 1)
            for name, members in short.items() for rel in members}


def cut_file(job: tuple[str, str, str, str, bool]) -> list[dict]:
    """Measure one game file and write its cuts. Runs in a worker process."""
    source, rel, name, cuts, looped = job
    try:
        x = read(Path(source))
        runs = loops(x) or looped and x.shape[1] > RATE * 2
        if any(skip in f"/{rel}" for skip in (NOT_CUT if runs else NOT_CUT + ONLY_LOOPS_CUT)):
            kind, pieces = ("bed" if loops(x) else "hit"), []
        else:
            kind, pieces = take_apart(x, runs)
        rows = [{"id": name, "kind": kind, "files": [f"game:{rel}"], **shape(x, kind)}]
        for suffix, piece_kind, y in pieces:
            y, gain = bring_up(y, piece_kind)
            if piece_kind == "layer" and rms(y) < -40:
                continue  # next to nothing in this layer
            target = f"{name}.{suffix}.ogg"
            write(Path(cuts) / target, y)
            rows.append({"id": f"{name}.{suffix}", "kind": piece_kind, "from": name, "gain": gain,
                         "files": [f"cut:{target}"], **shape(y, piece_kind)})
        return rows
    except Exception as exc:  # one unreadable file must not lose the rest
        return [{"id": name, "error": f"{type(exc).__name__}: {exc}"[:200]}]


def group(rows: list[dict]) -> list[dict]:
    """Put numbered takes of the same one-shot sound into one part, and point its cuts at that part."""
    taken = {row["id"] for row in rows}
    sets: dict[str, list[dict]] = {}
    for row in rows:
        key = row["id"]
        if "from" not in row and row["kind"] in ("hit", "run"):
            short = re.sub(r"[-_]?\d+$", "", key)
            key = short if short not in taken and not short.endswith("/") else key
        sets.setdefault(key, []).append(row)
    out, now = [], {}
    for key, members in sets.items():
        now.update({m["id"]: key for m in members})
        members.sort(key=lambda r: [int(n) if n.isdigit() else n for n in re.split(r"(\d+)", r["id"])])
        middle = lambda field: sorted(m[field] for m in members)[len(members) // 2]  # noqa: E731
        out.append(members[0] if len(members) == 1 else {
            "id": key, "kind": members[0]["kind"], "files": [f for m in members for f in m["files"]],
            "seconds": middle("seconds"), "level": middle("level"), "peak": max(m["peak"] for m in members),
            "tone": members[0]["tone"]})
        out[-1]["id"] = key
    for row in out:
        if "from" in row:
            row["from"] = now.get(row["from"], row["from"])
    return out


def uses_in(dump: Path) -> dict[str, list[str]]:
    """Which prototypes play each game file, and as what."""
    found: dict[str, set[str]] = {}

    def walk(node, owner: str, role: str) -> None:
        if isinstance(node, dict):
            if role == "working_sound" and node.get("probability", 1) < 1:
                role = "working sound now and then"
            for key, value in node.items():
                walk(value, owner, key if key.endswith(("sound", "sounds", "accents")) and key not in ("sound", "main_sounds") else role)
        elif isinstance(node, list):
            for value in node:
                walk(value, owner, role)
        elif isinstance(node, str) and node.endswith(".ogg") and node.startswith("__"):
            found.setdefault("game:" + node.replace("__", "", 2), set()).add(f"{owner} ({role.replace('_', ' ')})")

    for group_name, prototypes in json.loads(dump.read_text(encoding="utf-8")).items():
        if group_name not in ("recipe", "technology", "ambient-sound", "tile"):
            for name, prototype in prototypes.items():
                walk(prototype, name, "sound")
    return {ref: sorted(owners, key=lambda o: ("working sound" not in o and "accents" not in o, len(o)))[:6]
            for ref, owners in found.items()}


def describe(rows: list[dict], uses: dict[str, list[str]]) -> None:
    by_id = {row["id"]: row for row in rows}
    for row in rows:
        parent = by_id.get(row.get("from", ""), row)
        row["words"] = plain_words(parent["id"])
        used = [u for ref in parent["files"] for u in uses.get(ref, [])]
        if used:
            row["used_by"] = list(dict.fromkeys(used))[:6]


def read_json(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def save_json(path: Path, value, **kwargs) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = path.with_suffix(".tmp")
    fresh.write_text(json.dumps(value, ensure_ascii=False, **kwargs), encoding="utf-8")
    fresh.replace(path)


def build(library: Library, dump: Path | None, jobs: int, check: bool) -> int:
    files = [p for p in sorted(library.game.rglob("*.ogg")) if "/ambient/" not in p.as_posix() and "/sound/" in p.as_posix()]
    rels = [(p, p.relative_to(library.game).as_posix()) for p in files]
    names = names_for([rel for _, rel in rels])
    print(f"sound: {len(rels)} game sounds, music left out")
    if check or not rels:
        print(f"sound: Factorio {library.cuts.name} at {library.game}, library at {library.home}")
        return 0 if rels else 1
    tools()
    library.claim()
    if dump:
        save_json(library.home / "uses.json", uses_in(dump))
    uses = read_json(library.home / "uses.json", None) or read_json(SHIPPED / "uses.json", {})
    runs = lambda rel: any("(working sound)" in use for use in uses.get(f"game:{rel}", ()))  # noqa: E731
    library.cuts.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="sound-", dir=library.cuts))
    try:
        with ProcessPoolExecutor(jobs) as pool:
            rows = [row for result in pool.map(cut_file, [(str(p), rel, names[rel], str(work), runs(rel)) for p, rel in rels], chunksize=4)
                    for row in result]
        failed = [row for row in rows if "error" in row]
        rows = group([row for row in rows if "error" not in row])
        if not rows:
            raise SoundError(f"no sound could be read, so the library is unchanged. First problem: {failed[0]['error']}")
        describe(rows, uses)
        for source in work.rglob("*.ogg"):
            target = library.cuts / source.relative_to(work)
            target.parent.mkdir(parents=True, exist_ok=True)
            source.replace(target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    save_json(library.cuts / "index.json", {"parts": sorted(rows, key=lambda r: r["id"])})
    write_page(library)
    count = {kind: sum(r["kind"] == kind for r in rows) for kind in KINDS}
    print("sound: " + ", ".join(f"{n} {kind}" for kind, n in count.items()) + f"; page {library.home / 'index.html'}")
    for row in failed[:10]:
        print(f"sound: not read: {row['id']}: {row['error']}", file=sys.stderr)
    return 1 if failed else 0


def write_page(library: Library) -> None:
    page = Path(__file__).with_name("sound_page.html").read_text(encoding="utf-8")
    roots = {"game": library.game.as_uri(), "cut": library.cuts.as_uri(), "added": (library.home / "added").as_uri()}
    data = json.dumps({"roots": roots, "parts": list(library.parts().values())}, ensure_ascii=False, separators=(",", ":"))
    library.home.mkdir(parents=True, exist_ok=True)
    (library.home / "index.html").write_text(page.replace("/*DATA*/", data.replace("</", "<\\/")), encoding="utf-8")


# ---- searching ---------------------------------------------------------------------------------

def search(parts: dict[str, dict], words: list[str], kind: str | None, source: str | None) -> list[dict]:
    scored = []
    for row in parts.values():
        if (kind and row["kind"] != kind) or (source and not row["id"].startswith(source + "/")):
            continue
        name = row["id"].lower()
        score = 0
        for word in (w.lower() for w in words):
            hit = (5 if re.search(rf"(^|[^a-z]){re.escape(word)}", name) else 0) or (4 if word in row.get("words", ()) else 0) \
                or (3 if word in row.get("sounds_like", ())[:1] else 2 if word in row.get("sounds_like", ()) else 0) \
                or (2 if any(word in u for u in row.get("used_by", ())) else 0) or (3 if word in row.get("note", "").lower() else 0)
            if not hit:
                break
            score += hit
        else:
            scored.append((-score, row["id"], row))
    return [row for _, _, row in sorted(scored, key=lambda s: s[:2])]


def line(row: dict) -> str:
    low, mid, air = row["tone"]
    tone = "deep" if low > .6 else "bright" if air > .35 else "full"
    pace = f", {row['per_minute']}/min" if row.get("per_minute") else ""
    takes = f", {len(row['files'])} takes" if len(row["files"]) > 1 else ""
    like = f" ~{'/'.join(row['sounds_like'])}" if row.get("sounds_like") else ""
    used = f" | {row['used_by'][0]}" if row.get("used_by") else ""
    return f"{row['id']}  [{row['kind']}] {row['seconds']}s, {tone}, {row['level']} dB{pace}{takes}{like}{used}"


# ---- adding sounds from elsewhere --------------------------------------------------------------

def add(library: Library, args: argparse.Namespace) -> int:
    if not (library.home / MARK).is_file():
        raise SoundError("the library is not built yet: run `sound.py build`")
    if not NAME.fullmatch(args.name):
        raise SoundError("--name takes lower-case letters, digits and dashes")
    if args.licence in CREDITED and not (args.title and args.author and args.licence_url and args.source.startswith("http")):
        raise SoundError(f"{args.licence} needs --title, --author, --licence-url and a web address in --from, because the mod must credit them")
    if args.licence == "approved" and not args.note:
        raise SoundError("approved needs --note with the real licence and the user's words")
    place = library.home / "added" / args.name
    if place.exists():
        raise SoundError(f"'{args.name}' is already in the library")
    original = Path(args.file)
    x = read(original)
    first, last = int((args.start or 0) * RATE), int(args.end * RATE) if args.end else x.shape[1]
    x = x[:, first:last]
    if x.shape[1] < RATE // 50:
        raise SoundError("nothing is left between --start and --end")
    _, np, _ = tools()
    if args.loop:
        join = min(int(.05 * RATE), x.shape[1] // 4)
        up = np.sin(np.linspace(0, math.pi / 2, join, dtype=np.float32))
        x = np.concatenate([x[:, -join:] * up[::-1] + x[:, :join] * up, x[:, join:-join]], 1)
    kind, pieces = take_apart(x, args.loop)
    if not args.loop and kind == "bed":
        kind = "run" if x.shape[1] >= RATE * 2.5 else "hit"
        pieces = [p for p in pieces if p[1] in ("hit", "stroke")]
    place.parent.mkdir(parents=True, exist_ok=True)
    folder = library.home / f"unfinished-{uuid.uuid4().hex}"  # plain mkdir: a tempfile folder keeps its private access rights
    folder.mkdir()
    try:
        shutil.copy2(original, folder / f"original{original.suffix.lower()}")
        parts = []
        for suffix, piece_kind, y in [("", kind, x if args.loop else fade(x))] + pieces:
            y, gain = bring_up(y, piece_kind)
            stem = args.name + (f".{suffix}" if suffix else "")
            write(folder / f"{stem}.ogg", y)
            row = {"id": f"added/{stem}", "kind": piece_kind, "files": [f"added:{args.name}/{stem}.ogg"], "gain": gain,
                   **shape(y, piece_kind), "words": sorted(set(plain_words(args.name)) | set(args.tags)),
                   "licence": args.licence}
            parts.append({**row, **({"from": f"added/{args.name}"} if suffix else {}), **({"note": args.note} if args.note else {})})
        save_json(folder / "record.json", {
            "name": args.name, "licence": args.licence, "from": args.source, "title": args.title, "author": args.author,
            "licence_url": args.licence_url, "note": args.note, "added": date.today().isoformat(),
            "original_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
            "used": [args.start or 0, args.end], "loop": args.loop, "parts": parts}, indent=1)
        try:
            folder.rename(place)
        except OSError as exc:
            raise SoundError(f"'{args.name}' could not be put in the library: {exc}") from exc
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if (library.cuts / "index.json").is_file():
        write_page(library)
    for part in parts:
        print(line(part))
    return 0


# ---- recipes: put parts together ---------------------------------------------------------------

def number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def load_recipe(library: Library, parts: dict[str, dict], path: Path) -> dict:
    """Read a recipe and turn its part names into library rows, refusing anything the game could not play."""
    recipe = json.loads(path.read_text(encoding="utf-8"))
    recipe.setdefault("name", path.stem)
    for field in ("building", "frames", "fps", "layers"):
        if not recipe.get(field):
            raise SoundError(f"{path.name}: '{field}' is missing")
    if not all(isinstance(recipe[field], str) and NAME.fullmatch(recipe[field]) for field in ("building", "name")):
        raise SoundError(f"{path.name}: building and name take lower-case letters, digits and dashes")
    for count, layer in enumerate(recipe["layers"], 1):
        where = f"{path.name} layer {count}"
        names = layer.get("part") if isinstance(layer.get("part"), list) else [layer.get("part")]
        layer["rows"] = [library.part(parts, str(name)) for name in names]
        role = layer.setdefault("role", "bed" if layer["rows"][0]["kind"] in ("bed", "layer") else "hit")
        if role not in ("bed", "hit", "sometimes"):
            raise SoundError(f"{where}: role is bed, hit or sometimes")
        for ref in (ref for row in layer["rows"] for ref in row["files"]):
            if not library.file(ref).is_file():
                raise SoundError(f"{where}: {library.file(ref)} is missing: run `sound.py build`")
        if not number(layer.get("volume")) or layer["volume"] > 4:
            raise SoundError(f"{where}: volume is a number above 0 and at most 4")
        speed = layer.get("speed", 1)
        if not (number(speed) or isinstance(speed, list) and len(speed) == 2 and all(map(number, speed)) and speed[0] <= speed[1]):
            raise SoundError(f"{where}: speed is a number, or [lowest, highest]")
        if not number(layer.get("distance", 1)):
            raise SoundError(f"{where}: distance is a number above 0")
        if role == "hit":
            frames = layer.get("frame") if isinstance(layer.get("frame"), list) else [layer.get("frame")]
            if not all(isinstance(f, int) and 0 <= f < recipe["frames"] for f in frames):
                raise SoundError(f"{where}: frame must be 0 to {recipe['frames'] - 1}, a picture where the hit is seen")
            layer["frame"] = frames
        if role == "sometimes" and not number(layer.get("every")):
            raise SoundError(f"{where}: 'every' is the mean wait in seconds")
        if role == "bed" and any(row["kind"] not in ("bed", "layer") for row in layer["rows"]):
            raise SoundError(f"{where}: a bed must be a looping part")
        if not layer.get("why"):
            raise SoundError(f"{where}: 'why' must say what the player sees or the work it stands for")
    if not any(layer["role"] == "bed" for layer in recipe["layers"]):
        raise SoundError(f"{path.name}: a working sound needs one bed")
    return recipe


def duplicate_fraction(layer: dict, samples: int) -> float:
    """Factorio counts a playing accent by progress. At the slowest speed count at most 30 ms."""
    speed = layer.get("speed", 1)
    slowest = speed[0] if isinstance(speed, list) else speed
    return min(1.0, DUPLICATE_SECONDS * RATE * slowest / samples)


def perform(library: Library, recipe: dict, seconds: float, head_start: float, rng: random.Random, cache: dict, roles=None,
            pauses: list | None = None):
    """One building working for ``seconds``, already ``head_start`` seconds into its cycle."""
    return render(library, recipe, seconds, [(0, rng)], cache, head_start, roles, pauses)[0]


def render(library: Library, recipe: dict, seconds: float, machines: list[tuple[float, random.Random]], cache: dict,
           head_start=0., roles=None, pauses=None, *, aligned=False):
    """Mix machines starting at the given times. Return the audio and number of duplicate accents skipped."""
    _, np, _ = tools()
    total = np.zeros((2, int(seconds * RATE)), np.float32)
    suppressed = 0

    # Draw loop positions separately so changing them cannot move a cue or change a take or speed.
    loop_rngs = [random.Random(copy.copy(rng).getrandbits(128)) for _, rng in machines]

    def put(x, at: float, volume: float, speed: float = 1, loop_position=None) -> float:
        if speed != 1:
            where = np.arange(0, x.shape[1] - 1, speed)
            x = np.stack([np.interp(where, np.arange(x.shape[1]), channel) for channel in x]).astype(np.float32)
        start, skip = max(0, int(at * RATE)), max(0, -int(at * RATE))
        length = max(0, total.shape[1] - start)
        if loop_position is None:
            piece = x[:, skip:skip + length]
        else:
            # Seek within the resampled recording. The fade still starts when the machine does.
            offset = int(loop_position * x.shape[1]) + int(head_start * RATE)
            piece = np.take(x, offset + np.arange(length), axis=1, mode="wrap")
            fade = RATE * LOOP_FADE_TICKS // 60
            count = min(fade, length)
            piece[:, :count] *= np.arange(count) / fade
        total[:, start:start + piece.shape[1]] += piece * volume
        return x.shape[1] / RATE

    for layer in recipe["layers"]:
        if roles and layer["role"] not in roles:
            continue
        takes = [ref for row in layer["rows"] for ref in row["files"]]
        for ref in takes:
            if ref not in cache:
                cache[ref] = read(library.file(ref))
        volume = float(layer["volume"])
        pending = []
        for (delay, rng), loop_rng in zip(machines, loop_rngs):
            last = None

            def take():
                nonlocal last
                last = rng.choice([t for t in takes if t != last] or takes)
                speed = layer.get("speed", 1)
                return cache[last], rng.uniform(*speed) if isinstance(speed, list) else speed

            if layer["role"] == "bed":
                x, speed = take()
                put(x, delay, volume, speed, loop_position=0. if aligned else loop_rng.random())
            elif layer["role"] == "hit":
                cycle = recipe["frames"] / recipe["fps"]
                for turn in range(int((head_start + seconds - delay) / cycle) + 1):
                    for frame in layer["frame"]:
                        at = delay + turn * cycle + frame / recipe["fps"] - head_start
                        if delay <= at < seconds:
                            x, speed = take()
                            if len(takes) == 1:
                                pending.append((at, frame, speed))
                            else:
                                put(x, at, volume, speed)
            else:
                wait = rng.expovariate(1 / layer["every"])
                at = delay + wait
                while at < seconds:
                    if pauses is not None:
                        pauses.append(round(wait / layer["every"], 2))
                    x, speed = take()
                    wait = rng.expovariate(1 / layer["every"])
                    at += put(x, at, volume, speed) + wait

        # Each frame entry is a separate SoundAccent. Process starts across machines in time order.
        ready = {}
        for at, frame, speed in sorted(pending, key=lambda event: event[0]):
            if at < ready.get(frame, 0):
                suppressed += 1
                continue
            x = cache[takes[0]]
            duration = put(x, at, volume, speed)
            ready[frame] = at + duration * duplicate_fraction(layer, x.shape[1])
    # Fade only the cut at the end. A frame-zero accent needs its full attack.
    tail = min(total.shape[1], int(RATE * .3))
    if tail:
        total[:, -tail:] *= np.linspace(1, 0, tail)
    return total, suppressed


def pictures(path: Path, recipe: dict) -> list:
    """One picture per animation frame, from a folder of stills, a WebP or GIF loop, or a video."""
    from PIL import Image, ImageSequence
    if path.is_dir():
        shots = [Image.open(p).convert("RGB") for p in sorted(path.iterdir()) if p.suffix.lower() in (".png", ".webp", ".jpg")]
    elif path.suffix.lower() in (".mp4", ".webm", ".mkv"):
        av, _, _ = tools()
        with av.open(str(path)) as source:
            shots = [frame.to_image() for frame in source.decode(video=0)]
    else:
        shots = [frame.convert("RGB") for frame in ImageSequence.Iterator(Image.open(path))]
    if not shots:
        raise SoundError(f"no pictures in {path}")
    if len(shots) not in (1, recipe["frames"]):
        print(f"sound: {path.name} has {len(shots)} pictures for {recipe['frames']} frames, so they are spread evenly", file=sys.stderr)
    first = int(recipe.get("picture_start", 0))
    return [shots[((frame - first) % recipe["frames"]) * len(shots) // recipe["frames"]] for frame in range(recipe["frames"])]


def film(target: Path, shots: list, recipe: dict, sound, section_frames: int, starts: dict) -> None:
    """Show each machine from its first audible frame in each section."""
    from PIL import Image, ImageDraw, ImageFont
    av, _, _ = tools()
    width = 720
    size = lambda im, w: im.resize((w // 2 * 2, round(im.height * w / im.width) // 2 * 2), Image.LANCZOS)  # noqa: E731
    big = [size(im, width) for im in shots]
    small = [size(im, width // 2) for im in shots]
    height = big[0].height
    labels = {"alone": "One machine", "simultaneous": "Four starting together", "several": "Four starting one by one"}
    font = ImageFont.load_default(size=18)
    with av.open(str(target), "w") as out:
        video = out.add_stream("libx264", rate=Fraction(recipe["fps"]).limit_denominator(1000))
        video.width, video.height, video.pix_fmt, video.options = width, height + 40, "yuv420p", {"crf": "20", "preset": "fast"}
        track = out.add_stream("aac", rate=RATE, layout="stereo")
        track.bit_rate = 192000
        for name, delays in starts.items():
            page = Image.new("RGB", (width, height + 40), "#171a1d")
            ImageDraw.Draw(page).text((16, height + 9), labels[name], fill="#ffcb76", font=font)
            frames = big if name == "alone" else small
            for index in range(section_frames):
                for place, delay in enumerate(delays):
                    if index >= delay:
                        frame = frames[(index - delay) % len(frames)]
                        page.paste(frame, (place % 2 * frame.width, place // 2 * frame.height))
                out.mux(video.encode(av.VideoFrame.from_image(page)))
        out.mux(video.encode(None))
        feed(out, track, sound)


def mod_around(folder: Path) -> Path | None:
    """The mod that ``folder`` is in, if any."""
    for place in (folder, *folder.parents):
        try:
            info = json.loads((place / "info.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(info, dict) and {"name", "version"} <= set(info):
            return place
    return None


def output_folder(library: Library, text: str) -> Path:
    """``--out``, unless it is in a mod, the game or the library itself."""
    out = Path(text).expanduser().resolve()
    blocked = next((root for root in (library.game, library.cuts, library.home, SHIPPED.parent) if out.is_relative_to(root.resolve())),
                   None) or mod_around(out)
    if blocked:
        raise SoundError(f"--out is inside {blocked}: use a scratch folder, so nothing is shipped or lost by mistake")
    return out


def mix(library: Library, args: argparse.Namespace) -> int:
    _, np, _ = tools()
    out = output_folder(library, args.out)
    parts, cache, made = library.parts(), {}, []
    recipes = [load_recipe(library, parts, Path(p)) for p in args.recipes]
    if len({r["name"] for r in recipes}) < len(recipes):
        raise SoundError("two recipes have the same name")
    beside = load_recipe(library, parts, Path(args.beside)) if args.beside else None
    # Random treats negative integer seeds as positive. Reserve four distinct seeds and a fifth for the neighbour.
    seed = abs(args.seed)
    report = []
    for recipe in recipes:
        fps = recipe["fps"]
        # Uneven delays avoid lining up four equally spaced actions in a turn.
        staggered = [round(f * max(6, recipe["frames"])) for f in (0, .17, .43, .77)]
        starts = {"alone": [0], "simultaneous": [0] * 4, "several": staggered}
        section_frames = max(math.ceil(args.seconds * fps), staggered[-1] + max(3 * recipe["frames"], math.ceil(2 * fps)))
        seconds = section_frames / fps
        pauses: list[float] = []
        clips, suppressed = {}, {}
        for name, delays in starts.items():
            machines = [(frame / fps, random.Random(seed + i)) for i, frame in enumerate(delays)]
            clips[name], suppressed[name] = render(library, recipe, seconds, machines, cache,
                                                   pauses=pauses if name == "alone" else None)
        # Measure all loops starting at zero separately so this stress test cannot set playback gain.
        aligned, _ = render(library, recipe, seconds, [(0, random.Random(seed + i)) for i in range(4)],
                            cache, aligned=True)
        one = clips["alone"]
        bed = perform(library, recipe, seconds, 0, random.Random(seed), cache, ("bed",))
        rest = perform(library, recipe, seconds, 0, random.Random(seed), cache, ("hit", "sometimes"))
        if beside:
            clips["beside"] = one + perform(library, beside, seconds, .7, random.Random(seed + 4), cache)
        middle = slice(RATE // 2, -RATE // 2)
        hits = any(layer["role"] != "bed" for layer in recipe["layers"])
        row = {"name": recipe["name"], "bed_db": round(rms(bed[:, middle]), 1),
               "hit_db": round(float(envelope(rest, 50).max()), 1), "peak_db": round(db(np.abs(one).max()), 1),
               "aligned_peak_db": round(db(np.abs(aligned).max()), 1),
               "section_seconds": seconds, "max_sounds": int(recipe.get("max_sounds", 3)), "several": len(staggered)}
        overlap = slice(round((staggered[-1] / fps + .5) * RATE), -RATE // 2)
        for name in ("simultaneous", "several"):
            row[f"{name}_starts"] = [frame / fps for frame in starts[name]]
            row[f"{name}_suppressed"] = suppressed[name]
            row[f"{name}_peak_db"] = round(db(np.abs(clips[name]).max()), 1)
            row[f"{name}_rise_db"] = round(rms(clips[name][:, overlap]) - rms(one[:, overlap]), 1)
        if any(layer["role"] == "sometimes" for layer in recipe["layers"]):
            row["pauses_against_plan"] = pauses  # 1 is the planned wait
        if beside:
            near = perform(library, beside, seconds, .7, random.Random(seed + 4), cache, ("bed",))
            row |= {"beside_bed_db": round(rms(near[:, middle]), 1), "beside_peak_db": round(db(np.abs(clips["beside"]).max()), 1),
                    "beside_rise_db": round(rms(clips["beside"][:, middle]) - rms(one[:, middle]), 1)}
        row["warnings"] = [text for bad, text in (
            (row["bed_db"] > QUIET_LOUD[1], "the bed is louder than nearly every base game building's"),
            (row["bed_db"] < QUIET_LOUD[0], "the bed is quieter than any base game building's"),
            (hits and row["hit_db"] < row["bed_db"] + 3, "the hits are lost in the bed"),
            (row["aligned_peak_db"] > -1, "four machines with aligned loops peak above -1 dBFS"),
            (row["simultaneous_peak_db"] > -1, "four simultaneous starts peak above -1 dBFS"),
            (row["several_peak_db"] > -1, "four staggered starts peak above -1 dBFS"),
            (row.get("beside_peak_db", -99) > -1, "it reaches full scale beside its neighbour"),
            (hits and row["hit_db"] < row.get("beside_bed_db", -99), "the hits are lost beside its neighbour")) if bad]
        report.append(row)
        made.append((recipe, clips, section_frames, starts))
    gain = .7 / max(float(np.abs(c).max()) for _, clips, _, _ in made for c in clips.values())
    gain = min(gain, 8.0)
    out.mkdir(parents=True, exist_ok=True)
    for recipe, clips, section_frames, starts in made:
        stem = f"{recipe['building']}-{recipe['name']}"
        for name, clip in clips.items():
            write(out / f"{stem}-{name}.wav", clip * gain, "pcm_s16le")
        if args.picture:
            film(out / f"{stem}.mp4", pictures(Path(args.picture), recipe), recipe,
                 np.concatenate([clips[name] for name in starts], 1) * gain, section_frames, starts)
    save_json(out / "mix-report.json", {"preview_gain_db": round(db(gain), 1), "seed": args.seed, "recipes": report,
                                        "note": "Offline. Four starts together, then staggered (several). Each loop starts at a seeded random position. "
                                                "Only aligned_peak_db starts every loop at zero. "
                                                "Single-take accents use the wire limits. No distance or game voice limits."}, indent=1)
    for row in report:
        print(f"{row['name']}: bed {row['bed_db']} dB, hits {row['hit_db']} dB"
              f", four simultaneous {row['simultaneous_rise_db']:+.1f} dB, four staggered {row['several_rise_db']:+.1f} dB"
              + f", aligned peak {row['aligned_peak_db']:.1f} dBFS"
              + (f", beside its neighbour +{row['beside_rise_db']} dB" if beside else "")
              + "".join(f"\n  WARNING: {w}" for w in row["warnings"]))
    print(f"sound: previews in {out}, all turned up by {db(gain):.1f} dB")
    return 0


def lua(value, indent: int = 0) -> str:
    pad = "  " * indent
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float)):
        return f"{value:g}"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        if not any(isinstance(v, (dict, list)) for v in value):
            return "{ " + ", ".join(lua(v) for v in value) + " }"
        return "{\n" + "".join(f"{pad}  {lua(v, indent + 1)},\n" for v in value) + pad + "}"
    flat = "{ " + ", ".join(f"{k} = {lua(v)}" for k, v in value.items()) + " }"
    if len(flat) + len(pad) < 110 and "\n" not in flat:
        return flat
    return "{\n" + "".join(f"{pad}  {k} = {lua(v, indent + 1)},\n" for k, v in value.items()) + pad + "}"


def required(info: dict) -> set[str]:
    """The mods an info.json cannot load without: no prefix, or ``~``. ``+`` is only a recommendation."""
    return {m[1] for d in info.get("dependencies", []) if (m := re.match(r"\s*(?:~\s*)?([A-Za-z0-9_-]+)", d))}


def wire(library: Library, args: argparse.Namespace) -> int:
    facts = Path(args.mod).expanduser() / "info.json"
    if not facts.is_file():
        raise SoundError(f"--mod must be the mod's folder, which holds info.json: {facts} is missing")
    info = json.loads(facts.read_text(encoding="utf-8-sig"))
    needs, left = set(), required(info)
    while left:
        needs.add(name := left.pop())
        pack = library.game / name / "info.json"
        left |= (required(json.loads(pack.read_text(encoding="utf-8"))) if pack.is_file() else set()) - needs
    recipe = load_recipe(library, library.parts(), Path(args.recipe))
    out, credits = output_folder(library, args.out), {}
    if out.exists() and any(out.iterdir()):
        raise SoundError(f"--out must be new or empty, so nothing old is shipped: {out}")
    records = {r["name"]: r for r in library.added()}
    copies: dict[str, Path] = {}

    def game_path(row: dict, ref: str) -> str:
        where, _, rel = ref.partition(":")
        pack = rel.split("/")[0]
        if where != "added" and pack not in ("base", "core") and pack not in needs:
            raise SoundError(f"{row['id']} comes from {pack}, which {info['name']} does not require")
        if where == "game":
            return f"__{pack}__/{rel.partition('/')[2]}"
        if where == "added":
            record = records[rel.split("/")[0]]
            if record["licence"] in CREDITED:
                credits[record["name"]] = f"\"{record['title']}\" by {record['author']}, {record['from']}, licence {record['licence_url']}, edited"
        name = re.sub(r"[^a-z0-9.-]+", "-", rel.lower()) if where == "cut" else f"added-{Path(rel).name}"
        copies[name] = library.file(ref)
        return f"__{info['name']}__/sound/{recipe['building']}/{name}"

    def sound(layer: dict) -> dict:
        speed = layer.get("speed")
        tuned = {"min_speed": speed[0], "max_speed": speed[1]} if isinstance(speed, list) else {"speed": speed} if speed else {}
        takes = [{"filename": game_path(row, ref), "volume": layer["volume"], **tuned} for row in layer["rows"] for ref in row["files"]]
        value = {"variations": takes} if len(takes) > 1 else takes[0]
        if layer["role"] == "hit" and len(takes) == 1:
            ref = layer["rows"][0]["files"][0]
            fraction = duplicate_fraction(layer, read(library.file(ref)).shape[1])
            value["aggregation"] = {"max_count": 1, "remove": True, "count_already_playing": True,
                                    "progress_threshold": fraction}
        return {**value, **({"audible_distance_modifier": layer["distance"]} if layer.get("distance") else {})}

    beds, hits = [], []
    for layer in recipe["layers"]:
        looks = layer.get("looks")
        definition = sound(layer)
        if layer["role"] == "hit":
            for frame in layer["frame"]:
                for look in looks or [None]:
                    hits.append({"sound": definition, "frame": frame, **({"play_for_working_visualisation": look} if look else {})})
        else:
            chance = {"probability": round(1 / (60 * layer["every"]), 6)} if layer["role"] == "sometimes" else {}
            beds.append({"sound": definition, **chance, "fade_in_ticks": LOOP_FADE_TICKS, "fade_out_ticks": 20,
                         **({"play_for_working_visualisations": looks} if looks else {})})
    value = {"main_sounds": beds, **({"sound_accents": hits} if hits else {}), "max_sounds_per_prototype": int(recipe.get("max_sounds", 3))}
    target = out / f"{recipe['building']}-sound.lua"
    out.mkdir(parents=True, exist_ok=True)
    target.write_text(f"return {lua(value)}\n", encoding="utf-8", newline="\n")
    for name, source in copies.items():
        place = out / "sound" / recipe["building"] / name
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, place)
    if credits:
        (out / "credits.txt").write_text("\n".join(credits.values()) + "\n", encoding="utf-8")
    print(f"sound: {target}, {len(copies)} file(s) to ship" + (f", {len(credits)} credit(s) to add" if credits else ""))
    return 0


# ---- command line ------------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="sound.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--library", help="the library's folder (default: BLENDTORIO_SFX or ~/blendtorio-sfx)")
    verbs = parser.add_subparsers(dest="verb", required=True)
    p = verbs.add_parser("build")
    p.add_argument("--factorio-data", help="the data folder that holds base/ (default: the last one used, FACTORIO_DATA "
                                           "or the usual installs)")
    p.add_argument("--dump", type=Path, help="a data-raw-dump.json, to record which buildings use each sound")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--check", action="store_true", help="count the sounds and stop")
    p = verbs.add_parser("find")
    p.add_argument("words", nargs="*")
    p.add_argument("--kind", choices=KINDS)
    p.add_argument("--source", help="base, core, space-age, recycler, elevated-rails or added")
    p.add_argument("--max", type=int, default=25)
    p = verbs.add_parser("show")
    p.add_argument("part")
    p = verbs.add_parser("add")
    p.add_argument("file")
    p.add_argument("--name", required=True)
    p.add_argument("--licence", required=True, choices=sorted(LICENCES), help="; ".join(f"{k}: {v}" for k, v in LICENCES.items()))
    p.add_argument("--from", dest="source", required=True, help="web address, or how it was recorded or generated")
    p.add_argument("--title", help="the sound's own title at its source")
    p.add_argument("--author")
    p.add_argument("--licence-url")
    p.add_argument("--tags", nargs="*", default=[])
    p.add_argument("--start", type=float)
    p.add_argument("--end", type=float)
    p.add_argument("--loop", action="store_true", help="join the end to the start and split it like a running machine")
    p.add_argument("--note", default="")
    p = verbs.add_parser("mix")
    p.add_argument("recipes", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--picture", help="the building's animation: folder of stills, WebP, GIF or video")
    p.add_argument("--beside", help="recipe of a neighbour to play next to it")
    p.add_argument("--seconds", type=float, default=12, help="minimum per section: one, four simultaneous, four staggered")
    p.add_argument("--seed", type=int, default=4)
    p = verbs.add_parser("wire")
    p.add_argument("recipe")
    p.add_argument("--out", required=True, help="a new or empty folder outside the mod")
    p.add_argument("--mod", required=True, help="the mod's folder, read for its name and dependencies")
    args = parser.parse_args(argv)
    library = Library.configured(args.library, getattr(args, "factorio_data", None))
    if args.verb == "build":
        return build(library, args.dump, min(61, max(1, args.jobs)), args.check)
    if args.verb == "find":
        rows = search(library.parts(), args.words, args.kind, args.source)
        for row in rows[:args.max]:
            print(line(row))
        print(f"sound: {len(rows)} part(s)" + (f", first {args.max} shown" if len(rows) > args.max else ""))
        return 0 if rows else 1
    if args.verb == "show":
        row = library.part(library.parts(), args.part)
        print(json.dumps({**row, "paths": [str(library.file(f)) for f in row["files"]]}, indent=1, ensure_ascii=False))
        return 0
    if args.verb == "add":
        return add(library, args)
    return mix(library, args) if args.verb == "mix" else wire(library, args)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # Windows pipes are not UTF-8, and titles can be in any script
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (SoundError, OSError, ValueError) as problem:
        print(f"sound: {problem}", file=sys.stderr)
        raise SystemExit(2)

"""Fit a building once per facing from its rendered body. Keep the result for every pose."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Tone:
    dark: float
    median: float
    high: float
    bright: float
    edge: float
    shadow_edge: float = 0.


# Factorio 2.1.28 at 32 pixels/tile. The three assemblers count as one design.
# P20, median and P80 from vanilla-fit-9925/review/data/vanilla-study.csv.
BANDS = ((4.78, 5.57, 7.10), (48.94, 55.52, 61.31), (131.30, 140.50, 147.14),
         (6.30, 8.24, 9.27), (17.94, 20.14, 23.27))
NEUTRAL = (0., 0., 0.)
KNOTS = (0., .016, .074, .32, .72)


def measure(rgba, ppt):
    """Measure straight, display-encoded pixels in [0,1] at game scale."""
    import numpy as np

    step = max(1, round(ppt / 32))
    height, width = (d // step for d in rgba.shape[:2])
    if not height or not width:
        return None
    pixels = rgba[:height*step, :width*step]
    alpha = pixels[:, :, 3]
    luma = pixels[:, :, :3] @ np.array([.2126, .7152, .0722], dtype='f')

    def box(x):
        return x.reshape(height, step, width, step).mean(axis=(1, 3))

    coverage = box(alpha)
    y = 255 * box(luma * alpha) / np.maximum(.001, coverage)
    mask = coverage > .82
    values = y[mask]
    if values.size < 64:
        return None
    def differences(valid):
        return np.concatenate([abs(np.diff(y, axis=0))[valid[1:] & valid[:-1]],
                               abs(np.diff(y, axis=1))[valid[:, 1:] & valid[:, :-1]]])

    edges = differences(mask)
    if not edges.size:
        return None
    shadow = differences(mask & (y < 60))
    return Tone(float((values < 12).mean()*100), *map(float, np.percentile(values, (50, 90))),
                float((values > 150).mean()*100), float(np.minimum(edges, 90).mean()),
                float(shadow.mean()) if shadow.size >= 64 else 0.)


def penalty(tone, *, dark_finish=False):
    """Measure distance outside each reference interval in units of its width."""
    total = 0.
    values = (tone.dark, tone.median, tone.high, tone.bright, tone.edge)
    for value, (lo, _, hi), weight in zip(values, BANDS, (3., 1., 1., .5, .5), strict=True):
        total += weight * max(0., lo - value, value - hi) / (hi - lo)
    if dark_finish:
        lo, centre, hi = BANDS[1]
        total += max(0., tone.median - centre) / (hi - lo)
    return total


def propose(current, tone, *, dark_finish=False):
    # Gains act in linear light. Bound each step and leave in-range tones alone.
    low, middle, high = current
    if tone.dark > BANDS[0][2]:
        low = min(1.5, low + .085 * (tone.dark - BANDS[0][1]))

    def move(gain, value, band, limit):
        lo, centre, hi = band
        if dark_finish:
            # Keep authored dark tones. Aim at the lower half of the vanilla
            # band when a lit surface needs bringing down.
            if value <= centre:
                return gain
            centre = (lo + centre) / 2
        elif lo <= value <= hi:
            return gain
        factor = (centre / max(value, 1.)) ** 1.65
        return min(limit, max(-limit, (1 + gain) * factor - 1))

    middle = move(middle, tone.median, BANDS[1], .42)
    # One screen pixel can average a lit edge with a dark recess. Give the
    # recess headroom before reducing the neighbouring panel's brightness.
    return max(low, -middle * .6), middle, move(high, tone.high, BANDS[2], .27)


def optimise(sample, *, dark_finish=False):
    """Keep only a measured improvement. Never trade more near-black pixels for highlights."""
    best = current = NEUTRAL
    first = tone = sample(current)
    if first is None:
        return best
    score = penalty(first, dark_finish=dark_finish)
    for _ in range(2):
        candidate = propose(current, tone, dark_finish=dark_finish)
        if current != NEUTRAL:
            # Feedback from the actual downsampled pixels. Back off an
            # overshoot, or compensate if a dimmer panel darkened its edges.
            low = candidate[0]
            # Even a small increase disqualifies the probe. Restore shadow
            # detail first, including on buildings that began below the band.
            if tone.dark > first.dark:
                low = min(1.5, max(low, current[0] + .12 * (tone.dark - first.dark + .5)))
            elif tone.dark < BANDS[0][0] and current[0] > 0:
                target = min(first.dark, BANDS[0][1])
                fraction = (first.dark - target) / max(.01, first.dark - tone.dark)
                low = current[0] * max(.5, min(.95, fraction))
            candidate = (low, *candidate[1:])
        if candidate == current:
            break
        tone = sample(candidate)
        if tone is None:
            break
        current = candidate
        cost = penalty(tone, dark_finish=dark_finish)
        if tone.dark <= first.dark and cost < score:
            best, score = candidate, cost
    return best


def local_fit(sample, *, dark_finish=False):
    """Compare one local contrast pass with the best global fit at the same pose."""
    measured = {}

    def global_sample(gains):
        measured[gains] = sample((*gains, 0.))
        return measured[gains]

    gains = optimise(global_sample, dark_finish=dark_finish)
    base = measured[gains]
    original = (*gains, 0.)
    # Vanilla P20 and centre for adjacent pairs below 60 are 9.23 and 9.75.
    if base is None or not 0 < base.shadow_edge < 9.23:
        return original
    strength = min(.65 if dark_finish else 1., (9.75 - base.shadow_edge) / 1.6)
    candidate = (*gains, strength)
    trial = sample(candidate)
    if (trial is None or trial.dark > base.dark or trial.edge <= base.edge
            or trial.edge > BANDS[4][2] or trial.high > base.high + 2.):
        return original
    # Require real progress towards the shadow reference. A small shift in
    # other metrics is acceptable only if the local gain outweighs it.
    improvement = abs(base.shadow_edge - 9.75) - abs(trial.shadow_edge - 9.75)
    extra = penalty(trial, dark_finish=dark_finish) - penalty(base, dark_finish=dark_finish)
    if improvement <= 0 or extra > min(.12, improvement / 2):
        return original
    return candidate


def apply(controls, gains):
    for socket, value in zip(controls, gains, strict=True):
        socket.default_value = value


def fit(scene, spec, controls):
    """Probe the actual display transform and alpha. Restore the requested pose and path."""
    import bpy
    import numpy as np
    from . import gpu_queue

    frame, subframe, path = scene.frame_current, scene.frame_subframe, scene.render.filepath
    try:
        scene.frame_set(**spec.source_time(0, "base"))
        with TemporaryDirectory(prefix="forge-fit-") as folder:
            scene.render.filepath = str(Path(folder) / "body.png")

            def sample(gains):
                apply(controls, gains)
                if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                    raise RuntimeError("Building calibration render failed")
                image = bpy.data.images.load(scene.render.filepath, check_existing=False)
                try:
                    image.colorspace_settings.name = "Non-Color"
                    image.alpha_mode = "CHANNEL_PACKED"
                    pixels = np.empty(image.size[0]*image.size[1]*4, dtype='f')
                    image.pixels.foreach_get(pixels)
                    tone = measure(pixels.reshape(image.size[1], image.size[0], 4)[::-1],
                                   spec.projection.ppt)
                    print(f"[gen3] {spec.id} {gains} {tone}", flush=True)
                    return tone
                finally:
                    bpy.data.images.remove(image)

            gpu_queue.expect(4, "building calibration (up to four probes)")
            result = local_fit(sample, dark_finish=scene.get("forge_dark_finish", False))
            apply(controls, result)
            print(f"[gen3] {spec.id} selected {result}", flush=True)
            return result
    finally:
        scene.render.filepath = path
        scene.frame_set(frame=frame, subframe=subframe)

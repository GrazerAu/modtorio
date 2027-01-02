"""Compare decoded sound levels after prototype gain, not perceived loudness."""

import argparse
import json
import math
from pathlib import Path
import sys


def nonnegative(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be a finite nonnegative number")
    return number


def measure(path, gain, distance):
    try:
        import av
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("PyAV and numpy are required to decode audio") from exc

    peak = energy = count = 0
    with av.open(str(path)) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout=stream.layout.name, rate=stream.rate)
        for frame in container.decode(stream):
            for converted in resampler.resample(frame):
                samples = converted.to_ndarray().astype(np.float64)
                if not np.isfinite(samples).all():
                    raise ValueError(f"non-finite audio samples: {path}")
                peak = max(peak, float(np.max(np.abs(samples))))
                energy += float(np.sum(samples * samples))
                count += samples.size
    if not count:
        raise ValueError(f"no audio samples: {path}")

    def db(value):
        return 20 * math.log10(value) if value > 0 else None

    rms = math.sqrt(energy / count)
    return {"path": str(path), "gain": gain, "distance_modifier": distance,
            "raw_peak_dbfs": db(peak), "raw_rms_dbfs": db(rms),
            "effective_peak_dbfs": db(peak * gain), "effective_rms_dbfs": db(rms * gain)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("reference", type=Path, nargs="+")
    parser.add_argument("--candidate-gain", type=nonnegative, required=True)
    parser.add_argument("--reference-gain", type=nonnegative, required=True)
    parser.add_argument("--candidate-distance", type=nonnegative, default=1.0)
    parser.add_argument("--reference-distance", type=nonnegative, default=1.0)
    args = parser.parse_args()
    try:
        candidate = measure(args.candidate, args.candidate_gain, args.candidate_distance)
        references = [measure(p, args.reference_gain, args.reference_distance) for p in args.reference]
        for reference in references:
            for metric in ("peak", "rms"):
                a, b = candidate[f"effective_{metric}_dbfs"], reference[f"effective_{metric}_dbfs"]
                reference[f"candidate_minus_reference_{metric}_db"] = None if a is None or b is None else a - b
        summary = {}
        for metric in ("peak", "rms"):
            value = candidate[f"effective_{metric}_dbfs"]
            values = [r[f"effective_{metric}_dbfs"] for r in references if r[f"effective_{metric}_dbfs"] is not None]
            summary[f"{metric}_relative_to_reference_range"] = (
                "unavailable" if value is None or not values else
                "above" if value > max(values) else "below" if value < min(values) else "within")
        summary["distance_relative_to_reference"] = (
            "above" if args.candidate_distance > args.reference_distance else
            "below" if args.candidate_distance < args.reference_distance else "equal")
        print(json.dumps({"candidate": candidate, "references": references, "summary": summary,
                          "limitations": "Sample peak and RMS are not true peak, perceived loudness or hearing distance. "
                                         "Distance modifiers are reported, not applied to signal levels."}, indent=2))
        return 0
    except (OSError, RuntimeError, ValueError, IndexError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

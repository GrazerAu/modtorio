"""Screen outside recordings before the user hears them: talking, static behind the sound, poor old recordings, and stray sounds.

Run on every new recording before it goes into noises.json.
    python screen.py <jobs.json> <results.json>
    python screen.py --test <verdicts.json>     replay the user's own verdicts and show which rules agree
    add --download to fetch the two models the first time, about 1 GB, into the Hugging Face cache
Needs torch 2.6 or newer, transformers, scipy and soundfile. It runs on the processor when there is no CUDA card.
A job is {"id", "file", "cuts": [[start, end]], "noise": plain words, "words": the recording's title, description and tags, "wet": true for water}.

Use hit=true for individual impacts and hissy=true for deliberate steam or air noise.
Check warnings beside each choice. A warning never cancels a failure or the user's rejection.
A verdict is a job with "verdict": "good" or "bad". Relative files are read from beside the jobs file.

Checks:
  voice       the tagger hears talking in any two seconds of the recording (over .4), or in the part used (over .25)
  static      the quiet moments hold smooth hiss that does not match the loud moments. Sand and water match themselves, so they pass
  dull        nothing above 10 kHz next to the level at 3 to 6 kHz. Old film and tape recordings fail this
  worn        the sound model finds "an old, worn tape recording" much closer than "a clean modern recording"
  stray       the title or description names another sound, or a dry noise has the sea behind it
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile
from scipy.signal import resample_poly

# The limits below were set on exactly these two models, so both are pinned.
TAGGER = ("MIT/ast-finetuned-audioset-10-10-0.4593", "f826b80d28226b62986cc218e5cec390b1096902")
CLAP = ("laion/clap-htsat-unfused", "8fa0f1c6d0433df6e97c127f64b2a1d6c0dcda8a")
VOICE = {"Speech", "Male speech, man speaking", "Female speech, woman speaking", "Child speech, kid speaking", "Conversation", "Narration, monologue",
         "Shout", "Yell", "Whispering", "Laughter", "Babbling", "Speech synthesizer", "Chatter", "Crowd"}
STRAY = re.compile(r"\b(waves?|sea|ocean|beach|harbou?r|ship|birds?|traffic|voices?|talking|speaking|people|workers|crowd|music|wind|windy|rain|thunder|noisy|hiss|glass)\b")
ASKS = ["a clean modern close recording", "an old, worn, low quality tape recording with hiss and distortion", "ocean waves in the background"]


def read(path):
    x, rate = soundfile.read(path, always_2d=True, dtype="float32")
    return x.mean(1), rate


def at_rate(x, rate, want):
    g = np.gcd(rate, want)
    return resample_poly(x, want // g, rate // g).astype("float32") if rate != want else x


def level(x, top=.7):
    return x / (np.abs(x).max() + 1e-9) * top


class Ears:
    def __init__(self, download=False):
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification, ClapModel, ClapProcessor

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.torch = torch
        tagger, clap = ({"pretrained_model_name_or_path": name, "revision": revision, "local_files_only": not download}
                        for name, revision in (TAGGER, CLAP))
        self.fe = ASTFeatureExtractor.from_pretrained(**tagger)
        self.ast = ASTForAudioClassification.from_pretrained(**tagger, use_safetensors=True).to(self.device).eval()
        self.names = self.ast.config.id2label
        self.talk = [k for k, n in self.names.items() if n in VOICE]
        self.clap, self.cp = ClapModel.from_pretrained(**clap).to(self.device).eval(), ClapProcessor.from_pretrained(**clap)

    def tags(self, pieces):
        out = []
        for i in range(0, len(pieces), 48):
            f = self.fe([level(p) for p in pieces[i:i + 48]], sampling_rate=16000, return_tensors="pt")["input_values"].to(self.device)
            out.append(self.torch.sigmoid(self.ast(f).logits).cpu().numpy())
        return np.concatenate(out)

    def words(self, text):
        o = self.clap.get_text_features(**self.cp(text=text, return_tensors="pt", padding=True).to(self.device))
        return self.torch.nn.functional.normalize(getattr(o, "pooler_output", o), dim=-1)

    def sound(self, x, rate):
        o = self.clap.get_audio_features(**self.cp.feature_extractor([level(at_rate(x[:rate * 10], rate, 48000), .5)], sampling_rate=48000, return_tensors="pt").to(self.device))
        return self.torch.nn.functional.normalize(getattr(o, "pooler_output", o), dim=-1)


def behind(x, rate):
    """What is left in the quiet moments: its hiss in dB against the loud parts, and how well its tone matches them."""
    n = 2048
    if len(x) < 4 * n:
        return -99.0, 1.0
    f = np.lib.stride_tricks.sliding_window_view(x, n)[::n // 2] * np.hanning(n)
    p, hz, edge = np.abs(np.fft.rfft(f, axis=1)) ** 2, np.fft.rfftfreq(n, 1 / rate), np.geomspace(100, 16000, 23)
    b = np.stack([p[:, (hz >= a) & (hz < c)].mean(1) if ((hz >= a) & (hz < c)).any() else p[:, np.argmin(abs(hz - a))] for a, c in zip(edge, edge[1:])], 1)
    b, mid = 10 * np.log10(b + 1e-12), np.sqrt(edge[1:] * edge[:-1])
    loudness = 10 * np.log10((10 ** (b / 10)).sum(1))
    quiet, loud = b[loudness <= np.percentile(loudness, 10)].mean(0), b[loudness >= np.percentile(loudness, 90)].mean(0)
    top = (mid > 1500) & (mid < 9000)
    hiss = 10 * np.log10((10 ** (quiet[top] / 10)).sum()) - 10 * np.log10((10 ** (loud / 10)).sum())
    match = np.corrcoef(quiet, loud)[0, 1] if quiet.std() > .01 else 1.0
    return float(hiss), float(match)


def reach(x, rate):
    """Level above 10 kHz against 3 to 6 kHz."""
    f, hz = np.abs(np.fft.rfft(x)) ** 2, np.fft.rfftfreq(len(x), 1 / rate)
    band = lambda a, b: 10 * np.log10(f[(hz >= a) & (hz < b)].mean() + 1e-15)  # noqa: E731
    return float(band(10000, 15000) - band(3000, 6000))


def classify(job, flags, named):
    """Only downgrade a test that mistakes the requested sound for a defect."""
    hit = job.get("hit") is True
    hissy = job.get("hissy") is True
    warnings, fails = [], []
    for name in flags:
        if (hit and name in ("dull", "sea")) or (hissy and name in ("static", "worn") and not hit):
            warnings.append(name)
        else:
            fails.append(name)
    stray = set(named)
    if hissy and "hiss" in stray:
        stray.remove("hiss")
        warnings.append("hiss")
    if stray:
        fails.append("stray " + "/".join(sorted(stray)))
    return fails, warnings


def speech_windows(samples):
    """Include the last two seconds even when the file ends between whole seconds."""
    last = max(0, samples - 32000)
    return [*range(0, last, 16000), last]


def judge(ears, job, asks):
    x, rate = read(job["file"])
    cuts = job.get("cuts") or [[0, None]]
    used = np.concatenate([x[int(a * rate):int(b * rate) if b else None] for a, b in cuts])
    y = at_rate(x, rate, 16000)
    starts = speech_windows(len(y))
    talk = ears.tags([y[i:i + 32000] for i in starts])[:, ears.talk].max(1)
    within = [t for i, t in zip(starts, talk) if any(i / 16000 + 2 > a and i / 16000 < (b or 1e9) for a, b in cuts)]
    hiss, match = behind(used, rate)
    ear = ears.sound(used, rate)
    clean, worn, sea = (ear @ asks.T)[0].cpu().tolist()
    row = {"voice": round(float(talk.max()), 2), "voice_used": round(float(max(within or [0])), 2), "hiss": round(hiss, 1), "match": round(match, 2),
           "top": round(reach(used, rate), 1), "worn": round(worn - clean, 2), "sea": round(sea, 2)}
    if job.get("noise"):
        row["fits"] = round(float((ear @ ears.words([job["noise"]]).T)[0, 0]), 3)
    named = STRAY.findall(re.sub(r"<[^>]*>|http\S+|music by", " ", job.get("words", "").lower().replace("_", " ")))
    flags = [name for name, bad in (
        ("voice", row["voice"] > .4 or row["voice_used"] > .25), ("static", hiss > -40 and match < .78), ("dull", row["top"] < -22.5),
        ("worn", row["worn"] > .3), ("sea", not job.get("wet") and sea > .1)) if bad]
    row["fails"], row["warnings"] = classify(job, flags, named)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("jobs", type=Path)
    parser.add_argument("results", type=Path, nargs="?")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    if args.test == bool(args.results):
        parser.error("give a results file, or --test with a verdicts file")
    import torch

    torch.set_grad_enabled(False)
    try:
        ears = Ears(args.download)
    except (OSError, ValueError) as problem:
        print(f"The two models could not be loaded. Run once with --download to fetch them, about 1 GB. They need torch 2.6 or newer.\n{problem}", file=sys.stderr)
        return 2
    asks, found = ears.words(ASKS), {}
    for job in json.loads(args.jobs.read_text(encoding="utf-8")):
        if job["id"] in found:
            raise SystemExit(f"Duplicate job ID: {job['id']}")
        job["file"] = str(args.jobs.resolve().parent / job["file"])
        r = found[job["id"]] = judge(ears, job, asks)
        if args.test:
            print("agrees  " if bool(r["fails"]) == (job["verdict"] == "bad") else "DIFFERS ", job["id"], job["verdict"], r)
    if args.results:
        args.results.write_text(json.dumps(found, indent=1), encoding="utf-8")
        print(len(found), "screened,", sum(bool(r["fails"]) for r in found.values()), "failed,",
              sum(bool(r["warnings"]) and not r["fails"] for r in found.values()), "warnings only")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

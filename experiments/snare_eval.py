"""Score snare detection against the user's taps (from groovekeys.tap).

    uv run python -m experiments.snare_eval clean_audio\\song3.wav

Prints, for the raw snare detector and for the rhythm-gated version: how many of
the tapped snares were found, and how many detections were real snares.
Taps arrive ~TAP_DELAY after the sound (tool playback start + reaction time).
"""
import argparse
import json
from pathlib import Path

import numpy as np

from experiments import snare as snare_mod
from groovekeys.analysis import HOP, WINDOW, Analyzer
from groovekeys.offline import load_wav
from experiments.rhythm import SnareGate

TAP_DELAY = 0.27      # measured on song3 by aligning taps to the strongest transients
TOLERANCE = 0.08      # human taps wobble; a detection within this counts


def detect(samples, rate, crack=None, body=None, flat=None):
    """Run kick detection, the snare detector and the rhythm gate over a recording.
    Returns (kick times, raw snare times, gated snare times, share of time locked)."""
    saved = (snare_mod.MIN_CRACK_DB, snare_mod.MIN_BODY_DB, snare_mod.MIN_FLATNESS)
    try:
        if crack is not None:
            snare_mod.MIN_CRACK_DB = crack
        if body is not None:
            snare_mod.MIN_BODY_DB = body
        if flat is not None:
            snare_mod.MIN_FLATNESS = flat
        analyzer = Analyzer({"mode": "steps", "triggers": {"kick"}}, rate)
        kick_band = analyzer.bands[0][2]
        det = snare_mod.SnareDetector(analyzer.freqs, rate / HOP)
        gate = SnareGate()
        window = np.hanning(WINDOW)
        buf = np.zeros(WINDOW, np.float32)
        kicks, raw, gated, locked = [], [], [], 0
        n = len(samples) // HOP
        for i in range(n):
            hop = samples[i * HOP:(i + 1) * HOP]
            t = (i + 1) * HOP / rate
            analyzer.feed(hop)
            buf = np.concatenate((buf[HOP:], hop))
            power = np.abs(np.fft.rfft(buf * window)) ** 2
            db = 10 * np.log10(power + 1e-10)
            db = np.maximum(db, db.max() - 80)
            kick = kick_band.since == 0
            cand = det.update(power, db)
            if kick:
                kicks.append(t)
            if cand:
                raw.append(t)
            if gate.update(t, kick, cand):
                gated.append(t)
            locked += gate.beats.locked
        return np.array(kicks), np.array(raw), np.array(gated), locked / max(1, n)
    finally:
        snare_mod.MIN_CRACK_DB, snare_mod.MIN_BODY_DB, snare_mod.MIN_FLATNESS = saved


def score(found, truth, start=1.0):
    found = found[found > start]
    truth = truth[truth > start]
    if not len(truth):
        return None
    rec = float(np.mean([np.any(np.abs(found - x) <= TOLERANCE) for x in truth]))
    prec = float(np.mean([np.any(np.abs(truth - f) <= TOLERANCE) for f in found])) if len(found) else 0.0
    return rec, prec, len(found), len(truth)


def load_taps(wav):
    path = Path(wav).with_name(Path(wav).stem + ".snare_taps.json")
    if not path.exists():
        return None
    return np.array(json.loads(path.read_text())["taps"]) - TAP_DELAY


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("wavs", nargs="+")
    args = ap.parse_args(argv)
    for wav in args.wavs:
        samples, rate = load_wav(wav)
        kicks, raw, gated, locked = detect(samples, rate)
        truth = load_taps(wav)
        print(f"{Path(wav).name}: beat locked {locked * 100:.0f}% of the time")
        for name, found in (("raw detector", raw), ("rhythm-gated", gated)):
            s = score(found, truth) if truth is not None else None
            if s:
                print(f"   {name:13s}: found {s[0] * 100:3.0f}% of tapped snares, {s[1] * 100:3.0f}% of hits real ({s[2]} hits, {s[3]} taps)")
            else:
                print(f"   {name:13s}: {len(found)} hits (no taps to compare)")


if __name__ == "__main__":
    main()

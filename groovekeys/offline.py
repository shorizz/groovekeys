"""Run the core (analysis -> step mapper) over a WAV file and print when the
keyboard would change. No audio device or keyboard needed.

    uv run python -m groovekeys.offline song.wav [--levels 2]
"""
import argparse
import wave

import numpy as np

from .analysis import Analyzer, HOP
from .stepper import StepMapper


def load_wav(path):
    """Mono float32 samples and the sample rate from a 16-bit PCM WAV."""
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("only 16-bit PCM WAV files are supported")
        rate, channels = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768.0
    return data.reshape(-1, channels).mean(axis=1), rate


def run(samples, samplerate, max_level=2, settings=None, rest=None):
    """Returns (levels, changes): the 0..1 level per hop, and [(time_s, step), ...].
    settings=None uses the app's defaults; {} lets every frequency range flash.
    rest=None uses the keyboard's default resting step (Low on Off/Low/High)."""
    from .listen import DEFAULT_SETTINGS
    analyzer = Analyzer(dict(DEFAULT_SETTINGS) if settings is None else settings, samplerate)
    mapper = StepMapper(max_level, rest=rest)
    levels, changes = [], []
    for i in range(len(samples) // HOP):
        level = analyzer.feed(samples[i * HOP:(i + 1) * HOP])
        t = (i + 1) * HOP / samplerate
        levels.append(level)
        step = mapper.update(level, t)
        if step is not None:
            changes.append((t, step))
    return np.array(levels), changes


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("wav")
    ap.add_argument("--levels", type=int, default=2, help="keyboard's max level (IdeaPad: 2)")
    args = ap.parse_args()
    samples, rate = load_wav(args.wav)
    _, changes = run(samples, rate, args.levels)
    names = {0: "off", args.levels: "HIGH"}
    for t, step in changes:
        print(f"{t:8.3f}s  {names.get(step, f'level {step}')}")
    tops = sum(1 for _, s in changes if s == args.levels)
    dur = len(samples) / rate
    print(f"\n{len(changes)} changes in {dur:.1f}s ({len(changes) / dur:.1f}/s), {tops} big beats")


if __name__ == "__main__":
    main()

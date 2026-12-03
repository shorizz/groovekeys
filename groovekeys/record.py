"""Save exactly what groovekeys hears (the computer's playback, never the
microphone) to a WAV file, for tuning the beat detection on clean audio.

    uv run python -m groovekeys.record pal_pal.wav --seconds 30
"""
import argparse
import queue
import sys
import time
import wave

import numpy as np

from .audio import open_capture


def seconds(text):
    """'30', '30s', '30sec', '30 seconds' or '0:30' -> 30.0"""
    t = text.strip().lower()
    for suffix in ("seconds", "second", "secs", "sec", "s"):
        if t.endswith(suffix):
            t = t[: -len(suffix)].strip()
            break
    try:
        if ":" in t:
            m, s = t.split(":", 1)
            value = int(m) * 60 + float(s)
        else:
            value = float(t)
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' isn't a length; use a number of seconds, e.g. 30") from None
    if value <= 0:
        raise argparse.ArgumentTypeError("the length must be more than 0 seconds")
    return value


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="WAV file to write")
    ap.add_argument("--seconds", type=seconds, default=30.0, help="how long, e.g. 30 or 30s or 0:30")
    args = ap.parse_args(argv)

    chunks = queue.Queue()
    cap = open_capture(lambda samples, t: chunks.put(samples.copy()))
    cap.start()
    rate = cap.device.samplerate
    print(f"Recording {args.seconds:.0f} s from: {cap.device.name}. Play the song now.")
    got, total, start = [], int(args.seconds * rate), time.perf_counter()
    try:
        while sum(len(c) for c in got) < total:
            try:
                got.append(chunks.get(timeout=0.1))
            except queue.Empty:
                if time.perf_counter() - start > args.seconds + 30:
                    break                                   # nothing playing for a long while
            done = sum(len(c) for c in got) / rate
            sys.stdout.write(f"\r  {done:5.1f} / {args.seconds:.0f} s")
            sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        cap.stop()
    audio = np.concatenate(got)[:total] if got else np.zeros(0, np.float32)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    with wave.open(args.out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    print(f"\nSaved {len(audio) / rate:.1f} s to {args.out}")
    if len(audio) < total:
        print("(shorter than asked: Windows sends nothing while no sound is playing, so pauses are cut out)")


if __name__ == "__main__":
    main()

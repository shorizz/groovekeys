"""Play a recording and tap any key on every snare (or kick). The taps are
saved next to the WAV as an answer key for tuning the beat detection.
It plays the recording itself: pause anything else (YouTube, Spotify) first,
and keep this window in front so it gets the key presses.

    uv run python -m groovekeys.tap clean_audio\\song3.wav
    uv run python -m groovekeys.tap clean_audio\\song3.wav --what kick

Windows only (uses winsound and msvcrt). Press Esc to stop early.
"""
import argparse
import json
import msvcrt
import sys
import time
import wave
import winsound
from pathlib import Path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("wav")
    ap.add_argument("--what", default="snare", help="what you're tapping on (snare, kick...)")
    args = ap.parse_args(argv)
    path = Path(args.wav)
    with wave.open(str(path), "rb") as w:
        duration = w.getnframes() / w.getframerate()

    print("This plays the recording by itself: pause YouTube/Spotify, keep this window in front.")
    print(f"Tap any key (e.g. SPACE) on every {args.what} hit. Esc stops early.")
    for n in (3, 2, 1):
        print(f"  starting in {n}...")
        time.sleep(1)
    while msvcrt.kbhit():
        msvcrt.getch()                                   # ignore keys pressed during the countdown
    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
    start = time.perf_counter()
    taps = []
    try:
        while time.perf_counter() - start < duration + 0.5:
            if msvcrt.kbhit():
                key = msvcrt.getch()
                now = time.perf_counter() - start
                if key == b"\x1b":
                    break
                if key in (b"\x00", b"\xe0"):           # arrow/function keys send two bytes
                    msvcrt.getch()
                if key:                                 # any key counts as a tap
                    taps.append(round(now, 4))
                    sys.stdout.write(f"\r  taps: {len(taps)}   ")
                    sys.stdout.flush()
            time.sleep(0.001)
    finally:
        winsound.PlaySound(None, 0)
    out = path.with_name(f"{path.stem}.{args.what}_taps.json")
    out.write_text(json.dumps({"wav": path.name, "what": args.what, "taps": taps}, indent=1))
    print(f"\nSaved {len(taps)} taps to {out}")


if __name__ == "__main__":
    main()

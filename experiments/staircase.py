"""Try a "staircase fade" after each beat: High -> Mid -> Low instead of
snapping straight back to Low. Mid is the fake in-between brightness that
passed the pick-mid test (flipping Low/High 200 times a second, 80% on High).

Plays the same beat three ways, in random order, then asks which looked best.

    uv run python -m experiments.staircase

Pause music first and keep this window in front. The light is put back at the
end (Ctrl+C is safe too).
"""
import ctypes
import random
import time
from pathlib import Path

from experiments.dither import dither
from groovekeys.lights import open_light

LOW, HIGH = 1, 2
MID_DUTY = 0.80            # from the pick-mid test
MID_CYCLES = 100           # 200 switches/s
BEATS = 8
BEAT_GAP = 0.55            # seconds between beats (~110 BPM)
HIGH_TIME = 0.10
STYLES = {
    "snap": [],                    # High, then straight to Low (what the app does now)
    "short staircase": [0.10],     # High, Mid for 0.10 s, Low
    "long staircase": [0.22],      # High, Mid for 0.22 s, Low
}
REPORT = Path(__file__).resolve().parent.parent / "probe" / "staircase-report.txt"


def beat(light, mids):
    light.set(HIGH)
    time.sleep(HIGH_TIME)
    for seconds in mids:
        dither(light, MID_CYCLES, MID_DUTY, seconds)
    light.set(LOW)


def play(light, mids):
    start = time.perf_counter()
    for i in range(BEATS):
        while time.perf_counter() - start < i * BEAT_GAP:
            time.sleep(0.001)
        beat(light, mids)
    time.sleep(0.5)


def main():
    light = open_light()
    print(f"Keyboard: {light.name}")
    print("Pause any music and watch the keys. You'll see the same beat 3 ways: A, B, C.")
    ctypes.windll.winmm.timeBeginPeriod(1)
    lines = []
    try:
        light.set(LOW)
        names = list(STYLES)
        random.shuffle(names)
        letters = dict(zip("abc", names))
        for letter, name in letters.items():
            input(f"\nVersion {letter.upper()}: press Enter and watch...")
            play(light, STYLES[name])
        while True:
            pick = input("\nWhich looked best? (a / b / c, or r to replay all, plus any comment): ").strip().lower()
            if pick[:1] == "r":
                for letter, name in letters.items():
                    print(f"   Version {letter.upper()}...")
                    play(light, STYLES[name])
                continue
            if pick[:1] in letters:
                break
            print("   please type a, b, c or r")
        for letter, name in letters.items():
            lines.append(f"version {letter.upper()} = {name}")
        lines.append(f"picked: {pick}  -> {letters[pick[:1]]}")
        print(f"\nYou picked {pick[:1].upper()} = {letters[pick[:1]]}.")
    except KeyboardInterrupt:
        print("\nStopped early.")
    finally:
        ctypes.windll.winmm.timeEndPeriod(1)
        light.restore()
        REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Light restored. Report saved to {REPORT}")


if __name__ == "__main__":
    main()

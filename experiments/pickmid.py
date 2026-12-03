"""Pick the best fake "Mid" brightness for the keyboard.

The dither test showed that flipping Low <-> High 100-200 times a second gives
a steady glow without flicker. This finds which mix (share of time on High)
looks most clearly *in between* Low and High, then checks whether a short Mid
flash (like a snare) can be told apart from a short High flash (like a kick).

    uv run python -m experiments.pickmid

Close or pause music first and keep this window in front. The light is put
back at the end (Ctrl+C is safe too).
"""
import ctypes
import random
import time
from pathlib import Path

from experiments.dither import dither
from groovekeys.lights import open_light

CYCLES = 100                                  # Low->High->Low cycles/s = 200 switches/s
MIXES = (0.20, 0.35, 0.50, 0.65, 0.80)        # share of time on High
LOW, HIGH = 1, 2
SHOW = 1.5                                    # seconds for each of Low / mix / High
PULSE = 0.10                                  # flash length in the kick/snare demo
REPORT = Path(__file__).resolve().parent.parent / "probe" / "mid-report.txt"

SCALE = ("1 = same as Low   2 = a bit brighter than Low   3 = clearly in between\n"
         "   4 = almost High    5 = same as High    f = flickered")


def mix(light, duty, seconds):
    dither(light, CYCLES, duty, seconds)
    light.set(LOW)


def ask(prompt, allowed):
    while True:
        answer = input(prompt).strip().lower()
        if answer[:1] in allowed:
            return answer
        print(f"   please type one of: {' '.join(allowed)}")


def demo(light, duty, beats=8):
    """kick (High) ... snare (Mid) ... kick ... snare, each a short flash."""
    for i in range(beats):
        if i % 2 == 0:
            light.set(HIGH)
            time.sleep(PULSE)
            light.set(LOW)
        else:
            mix(light, duty, PULSE)
        time.sleep(0.45)


def main():
    light = open_light()
    print(f"Keyboard: {light.name}")
    print("Pause any music and watch the keys.\n")
    ctypes.windll.winmm.timeBeginPeriod(1)
    lines = []
    try:
        order = list(MIXES)
        random.shuffle(order)
        ratings = {}
        print("Each test shows: LOW, then a MIX, then HIGH. Judge the MIX (the middle one).")
        print("   " + SCALE)
        for n, duty in enumerate(order, start=1):
            input(f"\nTest {n} of {len(order)}. Press Enter and watch...")
            light.set(LOW)
            print("   LOW...")
            time.sleep(SHOW)
            print("   MIX...")
            mix(light, duty, SHOW)
            print("   HIGH...")
            light.set(HIGH)
            time.sleep(SHOW)
            light.set(LOW)
            answer = ask("   The MIX looked (1-5 or f, plus any comment): ", "12345f")
            ratings[duty] = answer
            lines.append(f"mix High {int(duty * 100):2d}%  -> {answer}")

        # best = rated closest to 3 ("clearly in between"), never a flicker
        def distance(d):
            a = ratings[d][:1]
            return 99 if a == "f" else abs(int(a) - 3)
        best = min(MIXES, key=lambda d: (distance(d), abs(d - 0.5)))
        lines.append(f"best mix: High {int(best * 100)}% (rated {ratings[best]})")

        print(f"\nLast step: a beat pattern. Bright flash = kick (High), dimmer flash = snare (Mid).")
        input("Press Enter and watch...")
        demo(light, best)
        light.set(LOW)
        seen = ask("Could you tell the kick and snare flashes apart? (y = clearly / s = sort of / n = no, plus comment): ",
                   "ysn")
        lines.append(f"kick/snare demo with mix {int(best * 100)}% -> {seen}")
    except KeyboardInterrupt:
        print("\nStopped early.")
    finally:
        ctypes.windll.winmm.timeEndPeriod(1)
        light.restore()
        REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nLight restored. Report saved to {REPORT}")


if __name__ == "__main__":
    main()

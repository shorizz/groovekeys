"""Can the keyboard fake in-between brightness by flipping Low <-> High fast?

For each speed and High/Low split it flips the light for 4 seconds, then asks
what you saw. It also measures whether the driver keeps up. The light is put
back at the end (Ctrl+C is safe too).

    uv run python -m experiments.dither
"""
import ctypes
import statistics
import time
from pathlib import Path

from groovekeys.lights import open_light

CYCLES = (25, 50, 100)        # full Low->High->Low cycles per second (= 50, 100, 200 switches/s)
DUTIES = (0.25, 0.50, 0.75)   # share of each cycle spent on High
SECONDS = 4.0
LOW, HIGH = 1, 2


def wait_until(sw_start, target):
    while True:
        left = target - (time.perf_counter() - sw_start)
        if left <= 0:
            return
        if left > 0.002:
            time.sleep(0.001)


def dither(light, cycles, duty, seconds):
    period = 1.0 / cycles
    calls, mismatches, checks = [], 0, 0
    start = time.perf_counter()
    n = int(seconds * cycles)
    for i in range(n):
        for level, at in ((HIGH, i * period), (LOW, i * period + duty * period)):
            wait_until(start, at)
            t = time.perf_counter()
            light.set(level)
            calls.append((time.perf_counter() - t) * 1000)
            if len(calls) % 10 == 0:                  # spot-check every 10th switch
                checks += 1
                mismatches += light.get() != level
    elapsed = time.perf_counter() - start
    return {
        "switches_per_s": len(calls) / elapsed,
        "call_ms_median": statistics.median(calls),
        "call_ms_max": max(calls),
        "late": elapsed > seconds * 1.05,
        "mismatches": f"{mismatches}/{checks}",
    }


def show(light, level, seconds):
    light.set(level)
    time.sleep(seconds)


def main():
    light = open_light()
    print(f"Keyboard: {light.name}")
    print("Watch the keys. After each test, type what you saw and press Enter:")
    print("   s = steady in-between glow     f = flickers / shimmers     n = can't tell / looks like Low or High")
    ctypes.windll.winmm.timeBeginPeriod(1)
    lines = []
    try:
        input("\nFirst, the two real levels for comparison. Press Enter to start...")
        print("  LOW for 3 s...")
        show(light, LOW, 3)
        print("  HIGH for 3 s...")
        show(light, HIGH, 3)
        light.set(LOW)
        for cycles in CYCLES:
            for duty in DUTIES:
                input(f"\nNext: {cycles * 2} switches/s, High {int(duty * 100)}% of the time. Press Enter...")
                r = dither(light, cycles, duty, SECONDS)
                light.set(LOW)
                seen = input("  What did you see? (s/f/n, plus any comment): ").strip()
                line = (f"{cycles * 2:3d} switches/s  High {int(duty * 100):2d}%  -> seen: {seen or '-':12s} | "
                        f"achieved {r['switches_per_s']:.0f}/s, call {r['call_ms_median']:.2f} ms "
                        f"(max {r['call_ms_max']:.1f}), readback wrong {r['mismatches']}"
                        f"{', FELL BEHIND' if r['late'] else ''}")
                print("  " + line)
                lines.append(line)
    except KeyboardInterrupt:
        print("\nStopped early.")
    finally:
        ctypes.windll.winmm.timeEndPeriod(1)
        light.restore()
        out = Path(__file__).resolve().parent.parent / "probe" / "dither-report.txt"
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\nLight restored. Report saved to {out}")


if __name__ == "__main__":
    main()

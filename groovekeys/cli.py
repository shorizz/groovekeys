"""Terminal version of groovekeys (the web interface comes in Phase 4).

    uv run python -m groovekeys                 # flash the keyboard to the music
    uv run python -m groovekeys --beats half    # follow the beat (every / half / accent)
    uv run python -m groovekeys --preview       # just show it, don't touch the keyboard
"""
import argparse
import os
import sys
import time

from .engine import Engine
from .lights import NoLight, open_light

STEP_NAMES = {0: "off ", 1: "LOW ", 2: "HIGH"}


def bar(level, width=30):
    n = int(round(level * width))
    return "#" * n + "." * (width - n)


def beat_model_problem():
    """Why beat following can't run here, or None if it can."""
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return "onnxruntime isn't installed"
    from .beatthis import MODEL_DIR
    missing = [f for f in ("beat_this.onnx", "mel-filterbank.bin") if not (MODEL_DIR / f).exists()]
    return f"model files missing in {MODEL_DIR} ({', '.join(missing)})" if missing else None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="groovekeys", description="Flash your keyboard backlight to the music.")
    ap.add_argument("--preview", action="store_true", help="don't touch the keyboard, just show what it would do")
    ap.add_argument("--offset", type=float, default=0.0, metavar="MS",
                    help="sync nudge in milliseconds: positive = light later, negative = earlier")
    ap.add_argument("--calm", type=float, default=None, metavar="SECONDS",
                    help="shortest time between flashes (default 0.35); e.g. 0.6 for busy drum beats")
    ap.add_argument("--beats", choices=("off", "every", "half", "accent"), default="every",
                    help="follow the song's beat (needs the Beat This! model in models/beat_this): "
                         "every = every beat (default, user's pick), half = every other beat, "
                         "accent = every beat, bigger on beat 1, off = kick flashes only")
    ap.add_argument("--log", metavar="FILE", default=None,
                    help="write a timeline of what happened (analyses, flashes, delays) to FILE on exit")
    args = ap.parse_args(argv)

    beats = None if args.beats == "off" else args.beats
    if beats:
        problem = beat_model_problem()
        if problem:
            print(f"Beat following is off: {problem}. Using kick flashes.")
            beats = None
    try:
        light = open_light(preview=args.preview)
    except NoLight as e:
        sys.exit(f"No keyboard light I can control: {e}\nTry --preview to see it working without the keyboard.")
    engine = Engine(light, beats=beats, log=args.log)
    engine.listener.offset = args.offset / 1000.0
    if args.calm is not None:
        engine.mapper.min_gap = max(0.1, args.calm)
    try:
        engine.start()
    except Exception as e:
        light.restore()
        sys.exit(f"Couldn't start listening: {e}")

    print(f"Keyboard: {light.name}")
    if not args.preview and not light.restores_exactly:
        print("  (your light was on Auto; when you stop, it'll be turned off. Fn+Space brings Auto back)")
    if beats:
        print(f"Beat following: {beats} (it needs ~9 s of music to learn the beat; kick flashes until then)")
    if args.log:
        print(f"Recording a timeline to {os.path.abspath(args.log)}")
    print("Play some music. Ctrl+C to stop.")
    seen = -1
    try:
        while True:
            if engine.device_changes != seen:
                seen = engine.device_changes
                dev = engine.device
                kind = "Bluetooth" if dev.bluetooth else "wired/built-in"
                print(f"\nListening to: {dev.name}  [{kind}, {dev.samplerate} Hz, "
                      f"flash delay {engine.listener.scheduler.delay * 1000:.0f} ms]")
            s = engine.output.target if engine.output.target is not None else engine.mapper.step
            step = STEP_NAMES.get(s, f"L{s}  ") if s == int(s) else "MID "
            errs = f"  light errors: {engine.light_errors}" if engine.light_errors else ""
            follow = ""
            if beats:
                p = engine.beat_period
                follow = f"  beat: {60 / p:5.1f} BPM  " if p else "  beat: learning...  "
            sys.stdout.write(f"\r  [{bar(engine.level)}] {step}  flashes: {engine.flashes:<5}{follow}{errs}")
            sys.stdout.flush()
            time.sleep(0.04)
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        print("\nStopped. Keyboard light restored.")
        if args.log:
            print(f"Timeline saved to {args.log}")


if __name__ == "__main__":
    main()

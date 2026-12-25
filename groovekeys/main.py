"""Starting groovekeys. There's no window: it runs in the background from login on
(the installer puts it in your Startup folder), and uninstalling is the off switch.

    python -m groovekeys            # run (what the Startup entry does, with pythonw: no window)
    python -m groovekeys --status   # what the running copy is doing
    python -m groovekeys --quit     # stop the running copy, light back (the uninstaller uses this)
    python -m groovekeys --preview  # run without touching the keyboard (testing)

Only one copy runs; ipc.py is how --status/--quit reach it.
"""
import argparse
import threading

from .controller import Controller, log
from .ipc import Server, find_running


def handler_for(controller):
    """What the running copy answers to (from --status / --quit)."""
    def handle(cmd, arg=None):
        if cmd == "ping":
            return {"ok": True}
        if cmd == "state":
            return controller.state()
        if cmd == "quit":
            threading.Thread(target=controller.shutdown, daemon=True).start()
            return {"ok": True}
        return {"error": f"unknown command {cmd!r}"}
    return handle


def describe(s):
    """A few plain lines about the running copy, for --status."""
    if s.get("error"):
        head = f"having trouble: {s['error']} (it keeps retrying)"
    elif not s.get("running"):
        head = "starting up"
    elif s.get("idle") and s.get("idle_reason") == "switched off":
        head = "switched off (press Ctrl+Alt+G to switch it on)"
    elif s.get("idle") and s.get("idle_reason") == "unsure":
        head = "hearing sound but no steady beat (a film or talking?): your keyboard light is yours"
    elif s.get("idle") and s.get("idle_reason") == "off":
        head = "your keyboard light is off, so it stays off (turn it on with Fn+Space and it joins in)"
    elif s.get("idle") and s.get("idle_reason") == "typing":
        head = "paused while you type (back on the beat a moment after you stop)"
    elif s.get("idle"):
        head = "waiting for music (your keyboard light is yours)"
    elif s.get("following"):
        head = f"following the beat at {s.get('bpm')} BPM"
    else:
        head = "listening for the beat (light resting until it is sure)"
    lines = [f"groovekeys is running: {head}"]
    if s.get("running") and not s.get("idle") and s.get("energy"):
        lines.append(f"  energy: {s['energy']}")
    if s.get("device"):
        lines.append(f"  sound: {s['device']}{' (Bluetooth)' if s.get('bluetooth') else ''}")
    if s.get("light"):
        lines.append(f"  keyboard: {s['light']}")
    if str(s.get("model", "")).startswith("unavailable"):
        lines.append(f"  beat model {s['model']}; flashing on kick drums")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="groovekeys", description="Flash your keyboard backlight to the music.")
    ap.add_argument("--status", action="store_true", help="show what the running copy is doing")
    ap.add_argument("--quit", action="store_true", help="stop the running copy and put the light back")
    ap.add_argument("--preview", action="store_true", help="run without touching the keyboard")
    args = ap.parse_args(argv)

    running = find_running()
    if args.status or args.quit:
        if running is None:
            print("groovekeys isn't running.")
            return
        if args.quit:
            running.call("quit")
            print("groovekeys stopped. Your keyboard light is back to normal.")
        else:
            print(describe(running.call("state")))
        running.close()
        return
    if running is not None:                        # already running: don't start a second copy
        running.close()
        return

    controller = Controller(preview=args.preview)
    server = Server(handler_for(controller))
    server.start()
    log("started")
    try:
        controller.run()                           # until --quit, logoff or shutdown
    except KeyboardInterrupt:
        pass
    finally:
        controller.shutdown()                      # stops the engine, puts the light back
        server.close()
        log("stopped")


if __name__ == "__main__":
    main()

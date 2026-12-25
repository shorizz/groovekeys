"""Runs groovekeys in the background: loads the beat model, keeps the engine going
(restarting it if anything goes wrong), and remembers settings.

Once installed, groovekeys runs from login on, takes the keyboard light while music
with a steady beat plays and hands it back otherwise. Ctrl+Alt+G switches it off and
on (remembered across restarts); uninstalling removes it.
Settings: %APPDATA%/groovekeys/settings.json.
Log (for troubleshooting): %LOCALAPPDATA%/groovekeys/groovekeys.log.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

from .lights import NoLight, open_light

SETTINGS_FILE = Path(os.environ.get("APPDATA") or Path.home()) / "groovekeys" / "settings.json"
LOG_FILE = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "groovekeys" / "groovekeys.log"
LOG_MAX = 200_000          # bytes; the log starts over when bigger
# Flight log: every flash and beat-grid change, to see what happened when something
# looked wrong ("at 9:41 it flashed off the beat"). Small, local, starts over itself.
FLIGHT_LOG = LOG_FILE.with_name("flight.txt")
# One mode, nothing to tune (user's call): flash on every beat, sync at 0 ms. While it isn't
# sure of a beat the light stays the user's; kick flashes only if the beat model is missing.
PATTERN = "every"
IDLE_AFTER = 5.0           # seconds of quiet before the light goes back to the user
CHECK_EVERY = 5.0          # seconds between health checks / settings reloads
# bt_offset_ms: timing for Bluetooth headphones only (- = light earlier), measured by
# `python -m groovekeys.calibrate`. Picked up within CHECK_EVERY seconds.
# enabled: the Ctrl+Alt+G switch (off stays off after a restart, user's call).
DEFAULTS = {"bt_offset_ms": 0, "enabled": True}


def load_settings():
    s = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        s.update({k: v for k, v in saved.items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return clean(s)


def clean(s):
    """Validate settings, falling back to defaults (old keys are dropped)."""
    out = dict(DEFAULTS)
    try:
        out["bt_offset_ms"] = int(min(400, max(-400, float(s.get("bt_offset_ms", 0)))))
    except (TypeError, ValueError):
        pass
    out["enabled"] = s.get("enabled", True) is not False
    return out


def save_settings(s):
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps(s, indent=1), encoding="utf-8")
    except OSError:
        pass


def log(text):
    """One line in the troubleshooting log (there's no window to show errors in)."""
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX:
            LOG_FILE.unlink()
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + text + "\n")
    except OSError:
        pass


class Controller:
    def __init__(self, preview=False):
        self.preview = preview
        self.settings = load_settings()
        self.engine = None
        self.light_name = None
        self.model = None
        self.model_status = "loading"          # loading | ready | unavailable: <why>
        self.error = None
        self.restarts = 0
        self.lock = threading.RLock()
        self.done = threading.Event()

    def prepare(self):
        """Load the beat model (a few seconds). Without it, kick flashes still work."""
        from .cli import beat_model_problem
        problem = beat_model_problem()
        if problem:
            self.model_status = f"unavailable: {problem}"
        else:
            try:
                from .beatthis import BeatThis
                from .engine import MODEL_THREADS
                self.model = BeatThis(threads=MODEL_THREADS)
                self.model_status = "ready"
            except Exception as e:                 # e.g. blocked or corrupt file
                self.model_status = f"unavailable: {e}"
        if self.model_status != "ready":
            log(f"beat model {self.model_status}; flashing on kick drums")

    def start(self):
        from .engine import Engine
        with self.lock:
            if self.engine is not None or self.done.is_set():
                return
            self.settings = load_settings()
            try:
                light = open_light(preview=self.preview)
            except NoLight as e:
                self._fail(f"No keyboard light I can control: {e}")
                return
            beats = PATTERN if self.model is not None else None   # no model: kick flashes only
            from .typingwatch import HotkeyWatch, TypingWatch
            engine = Engine(light, beats=beats, model=self.model, idle_after=IDLE_AFTER, log=str(FLIGHT_LOG),
                            typing=TypingWatch(), hotkey=HotkeyWatch(), enabled=self.settings["enabled"])
            engine.on_switch = self._switched
            engine.bt_offset = self.settings["bt_offset_ms"] / 1000.0
            try:
                engine.start()
            except Exception as e:                 # e.g. no sound device yet right after login
                light.restore()
                self._fail(f"Couldn't start listening: {e}")
                return
            self.engine = engine
            self.light_name = light.name
            self.error = None
            log(f"running: {light.name}, listening to {engine.device.name if engine.device else '?'}")

    def _switched(self, on):
        """Ctrl+Alt+G was pressed: remember the choice (it survives a restart)."""
        s = load_settings()
        s["enabled"] = on
        save_settings(s)
        self.settings = s
        log("switched on" if on else "switched off")

    def _fail(self, why):
        if why != self.error:                      # don't fill the log with the same line
            log(why)
        self.error = why

    def stop(self):
        with self.lock:
            engine, self.engine = self.engine, None
        if engine is not None:
            engine.stop()                          # restores the keyboard light

    def check(self):
        """Keep it going: (re)start if it isn't running or stopped working, and pick up
        a new Bluetooth timing from the settings."""
        if self.done.is_set() or self.model_status == "loading":
            return
        e = self.engine
        if e is not None and not e.healthy:
            log("stopped working; restarting")
            self.restarts += 1
            self.stop()
            e = None
        if e is None:
            self.start()
            return
        s = load_settings()
        if s["bt_offset_ms"] != self.settings["bt_offset_ms"]:
            self.settings = s
            e.set_bt_offset(s["bt_offset_ms"])
            log(f"Bluetooth timing now {s['bt_offset_ms']:+d} ms")

    def run(self):
        """Until quit: load the model, then check every few seconds."""
        self.prepare()
        while not self.done.is_set():
            try:
                self.check()
            except Exception as e:                 # never let the background copy die
                self._fail(f"error: {e}")
            self.done.wait(CHECK_EVERY)

    def state(self):
        e = self.engine
        snap = e.snapshot() if e is not None else {"running": False}
        return {**snap, "model": self.model_status, "light": self.light_name,
                "preview": self.preview, "error": self.error, "restarts": self.restarts,
                "windows": sys.platform == "win32"}

    def shutdown(self):
        self.done.set()
        self.stop()

"""The interface every keyboard light driver shares, plus the safety net that
puts the user's light back the way it was when groovekeys stops."""
import atexit
import signal
import sys
import threading
from abc import ABC, abstractmethod


class NoLight(Exception):
    """No controllable keyboard backlight found (message says why)."""


class Light(ABC):
    name = "light"
    levels = 1           # highest level: 1 = on/off, 2 = off/low/high, ...

    def __init__(self):
        self._original = None
        self._restored = False
        self._lock = threading.Lock()

    @abstractmethod
    def set(self, level): ...

    @abstractmethod
    def get(self):
        """Current level, or None if it can't be expressed as 0..levels (e.g. Auto)."""

    def mode(self):
        """The user's exact setting, to hand back later: normally the level, but a
        driver can return more (Lenovo: "auto"). None = unknown."""
        return self.get()

    def set_mode(self, mode):
        """Put back a setting from mode(). Unknown → off."""
        self.set(mode if isinstance(mode, int) else 0)

    def remember(self):
        """Save the user's current setting so give_back()/restore() can bring it back."""
        try:
            self._original = self.mode()
        except Exception:
            self._original = None

    @property
    def original(self):
        """The user's own setting, as last remembered or adopted."""
        return self._original

    def adopt(self, mode):
        """The user changed the light themselves (Fn+Space): that's their setting now."""
        if mode is not None:
            with self._lock:
                self._original = mode

    def give_back(self):
        """Quiet for a while: put the user's setting back (Auto too) but keep the light
        open, so groovekeys can take over again when music starts (see Engine idle)."""
        with self._lock:
            if self._restored:
                return
            try:
                self.set_mode(self._original)
            except Exception:
                pass

    def restore(self):
        """Put the light back. Safe to call more than once and from any thread.
        If the original setting is unknown, turn it off."""
        with self._lock:
            if self._restored:
                return
            self._restored = True
            try:
                self.set_mode(self._original)
            except Exception:
                pass
            self.close()

    def close(self):
        pass

    @property
    def restores_exactly(self):
        return self._original is not None


def restore_on_exit(light):
    """Restore the light on normal exit, Ctrl+C, unhandled errors, SIGTERM and
    (on Windows) closing the console window, logging off or shutting down.
    A hard kill such as Task Manager's "End task" can't be caught by anyone."""
    atexit.register(light.restore)
    if hasattr(signal, "SIGTERM") and threading.current_thread() is threading.main_thread():
        def on_term(signum, frame):
            light.restore()
            sys.exit(128 + signum)

        signal.signal(signal.SIGTERM, on_term)
    if sys.platform == "win32":
        _windows_console_handler(light)


_handlers = []   # keep ctypes callbacks alive


def _windows_console_handler(light):
    import ctypes

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)
    def handler(event):
        # Ctrl+C (0) and Ctrl+Break (1) are left to Python (KeyboardInterrupt -> finally/atexit).
        # Close window (2), logoff (5), shutdown (6): Windows ends us right after this returns.
        if event in (2, 5, 6):
            light.restore()
        return False

    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    _handlers.append(handler)

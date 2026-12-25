"""Typing-aware: while you type, groovekeys gives the keyboard light back so the
flashing never distracts you, and picks up the beat again a moment after you stop.

Privacy: it only asks Windows "is any typing key down right now?" (GetAsyncKeyState)
a few times a second and keeps the time of the last yes. It never records which key,
never stores anything and never sends anything anywhere. Not a keylogger: there is
no text to log.
"""
import sys
import time

POLL = 0.05        # seconds between checks
# letters, digits, space, enter, backspace, delete, tab and the punctuation keys
TYPING_KEYS = ([0x08, 0x09, 0x0D, 0x20, 0x2E] + list(range(0x30, 0x3A)) + list(range(0x41, 0x5B))
               + list(range(0xBA, 0xC1)) + list(range(0xDB, 0xDF)))


def windows_key_check():
    """A function that says whether any typing key is (or just was) pressed, or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    get = ctypes.windll.user32.GetAsyncKeyState
    get.restype = ctypes.c_short

    def pressed():
        # 0x8000 = down now, 0x0001 = pressed since the last check (catches quick taps)
        return any(get(vk) & 0x8001 for vk in TYPING_KEYS)
    pressed()                                   # clear the "since last check" bits
    return pressed


class TypingWatch:
    def __init__(self, pressed=None, clock=time.perf_counter):
        self.pressed = pressed if pressed is not None else windows_key_check()
        self.clock = clock
        self.last_typed = -1e9
        self._next_poll = -1e9

    def typed_within(self, seconds, now=None):
        now = self.clock() if now is None else now
        if self.pressed is not None and now >= self._next_poll:
            self._next_poll = now + POLL
            try:
                if self.pressed():
                    self.last_typed = now
            except Exception:
                self.pressed = None             # can't check: behave as if nobody types
        return now - self.last_typed <= seconds


# The on/off switch (user, 2026-12-26: "groovekeys gets activated even when im watching a
# movie... a switch on and off whenever i want"): Ctrl+Alt+G. Same privacy as above: it only
# asks "are these three keys held right now?".
HOTKEY = (0x11, 0x12, 0x47)        # Ctrl, Alt, G
HOTKEY_NAME = "Ctrl+Alt+G"
HOTKEY_POLL = 0.03


def windows_hotkey_check(keys=HOTKEY):
    """A function that says whether the whole shortcut is held down right now, or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    get = ctypes.windll.user32.GetAsyncKeyState
    get.restype = ctypes.c_short
    return lambda: all(get(vk) & 0x8000 for vk in keys)


class HotkeyWatch:
    """pressed_now() is True once per press of the shortcut (when it goes down)."""

    def __init__(self, held=None, clock=time.perf_counter):
        self.held = held if held is not None else windows_hotkey_check()
        self.clock = clock
        self._down = False
        self._next_poll = -1e9

    def pressed_now(self, now=None):
        now = self.clock() if now is None else now
        if self.held is None or now < self._next_poll:
            return False
        self._next_poll = now + HOTKEY_POLL
        try:
            down = bool(self.held())
        except Exception:
            self.held = None
            return False
        was, self._down = self._down, down
        return down and not was

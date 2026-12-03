"""Listening to whatever the computer plays, without changing the user's sound setup."""
import sys

from .base import Capture, Device, Rechunker


def open_capture(on_chunk) -> Capture:
    if sys.platform == "win32":
        from .windows import WindowsCapture
        return WindowsCapture(on_chunk)
    if sys.platform.startswith("linux"):
        from .linux import LinuxCapture
        return LinuxCapture(on_chunk)
    raise RuntimeError(f"groovekeys doesn't support {sys.platform} yet")


__all__ = ["Capture", "Device", "Rechunker", "open_capture"]

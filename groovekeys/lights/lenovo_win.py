"""Lenovo IdeaPad / ThinkBook keyboard backlight on Windows, through Lenovo's
EnergyDrv driver (installed with Lenovo's power management on these laptops).

The IOCTL and values come from SaltwaterC/KeyboardBacklightForLenovo (MIT).
Phase 0 on an IdeaPad Slim 5 14IPH11: no admin needed, Off/Low/High, ~0.5 ms
per switch, reliable at 50 switches/s.
"""
import ctypes
from ctypes import wintypes

from .base import Light, NoLight

DEVICE = r"\\.\EnergyDrv"
IOCTL = 0x83102144            # same code for get and set
GET_FUNCTION = 0x32           # 4-byte input that asks for the backlight status
SET_FUNCTION = 0x33           # payload = 0x33 | level << 16
# GET status, low 16 bits (some models set 0x00010000 too): 1 off, 3 low, 5 high, 7 auto
STATUS_TO_LEVEL = {1: 0, 3: 1, 5: 2}
STATUS_AUTO = 7
SET_AUTO = 3                  # SET "level 3" = Auto (tested on the IdeaPad Slim 5: reads back 0x10007)

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                             wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
_k32.DeviceIoControl.restype = wintypes.BOOL
_k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                 ctypes.c_void_p]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_INVALID = wintypes.HANDLE(-1).value


def decode_status(raw):
    """Raw 32-bit GET value -> level 0..2, 'auto', or None if unknown."""
    low = raw & 0xFFFF
    if low == STATUS_AUTO:
        return "auto"
    return STATUS_TO_LEVEL.get(low)


class LenovoEnergyDrv(Light):
    name = "Lenovo keyboard backlight (EnergyDrv)"
    levels = 2

    def __init__(self):
        super().__init__()
        h = _k32.CreateFileW(DEVICE, 0xC0000000, 3, None, 3, 0, None)   # read/write, share, open existing
        if h == _INVALID or h is None:
            err = ctypes.get_last_error()
            why = {2: "Lenovo's EnergyDrv driver isn't installed",
                   5: "access to EnergyDrv was denied (try running as administrator)"}
            raise NoLight(why.get(err, f"couldn't open EnergyDrv (Windows error {err})"))
        self._h = h
        self._in = ctypes.c_uint32()
        self._out = (ctypes.c_ubyte * 16)()     # the driver dislikes a missing output buffer
        self._n = wintypes.DWORD()
        try:
            if decode_status(self.raw_status()) is None:
                raise NoLight(f"EnergyDrv answered with an unknown status 0x{self.raw_status():08X}")
        except OSError as e:
            self.close()
            raise NoLight(f"EnergyDrv didn't answer: {e}") from None

    def _ioctl(self, value):
        self._in.value = value
        if not _k32.DeviceIoControl(self._h, IOCTL, ctypes.byref(self._in), 4,
                                    self._out, 16, ctypes.byref(self._n), None):
            raise ctypes.WinError(ctypes.get_last_error())

    def raw_status(self):
        self._ioctl(GET_FUNCTION)
        return int.from_bytes(bytes(self._out[:4]), "little")

    def get(self):
        status = decode_status(self.raw_status())
        return status if isinstance(status, int) else None

    def mode(self):
        return decode_status(self.raw_status())             # 0..2 or "auto"

    def set_mode(self, mode):
        if mode == "auto":
            self._ioctl(SET_FUNCTION | (SET_AUTO << 16))
        else:
            super().set_mode(mode)

    @property
    def was_auto(self):
        return self._original == "auto"

    def set(self, level):
        if not 0 <= level <= self.levels:
            raise ValueError(f"level must be 0..{self.levels}")
        self._ioctl(SET_FUNCTION | (level << 16))

    def close(self):
        h, self._h = getattr(self, "_h", None), None
        if h:
            _k32.CloseHandle(h)

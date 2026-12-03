"""Keyboard backlight on Linux. Works across brands (IdeaPad 'platform',
ThinkPad 'tpacpi', dell, asus...). Untested on real hardware so far.

1. /sys/class/leds/*::kbd_backlight: fastest, but writing needs root or a udev rule.
2. UPower over D-Bus (org.freedesktop.UPower.KbdBacklight): no root needed.
"""
import glob
import os

from .base import Light, NoLight


def find_sysfs_led():
    leds = sorted(glob.glob("/sys/class/leds/*kbd_backlight*"))
    return leds[0] if leds else None


class SysfsLight(Light):
    def __init__(self, path):
        super().__init__()
        self.path = path
        self.name = f"keyboard backlight ({os.path.basename(path)})"
        with open(os.path.join(path, "max_brightness")) as f:
            self.levels = int(f.read().strip())
        if self.levels < 1:
            raise NoLight(f"{path} reports no brightness levels")
        try:
            self._f = open(os.path.join(path, "brightness"), "r+")
        except PermissionError:
            raise NoLight(f"no permission to write {path}/brightness") from None

    def get(self):
        self._f.seek(0)
        return int(self._f.read().strip())

    def set(self, level):
        self._f.seek(0)
        self._f.write(str(int(level)))
        self._f.flush()

    def close(self):
        f, self._f = getattr(self, "_f", None), None
        if f:
            f.close()


class UPowerLight(Light):
    def __init__(self):
        super().__init__()
        try:
            from jeepney import DBusAddress, new_method_call
            from jeepney.io.blocking import open_dbus_connection
        except ImportError:
            raise NoLight("UPower needs the 'jeepney' package") from None
        self._call = new_method_call
        self._addr = DBusAddress("/org/freedesktop/UPower/KbdBacklight", bus_name="org.freedesktop.UPower",
                                 interface="org.freedesktop.UPower.KbdBacklight")
        try:
            self._conn = open_dbus_connection(bus="SYSTEM")
            self.levels = int(self._ask("GetMaxBrightness")[0])
        except Exception as e:
            raise NoLight(f"UPower keyboard backlight not available: {e}") from None
        if self.levels < 1:
            raise NoLight("UPower reports no keyboard backlight levels")
        self.name = "keyboard backlight (UPower)"

    def _ask(self, method, signature=None, args=()):
        msg = self._call(self._addr, method, signature, args) if signature else self._call(self._addr, method)
        return self._conn.send_and_get_reply(msg, timeout=2).body

    def get(self):
        return int(self._ask("GetBrightness")[0])

    def set(self, level):
        self._ask("SetBrightness", "i", (int(level),))

    def close(self):
        conn, self._conn = getattr(self, "_conn", None), None
        if conn:
            conn.close()


def open_linux_light():
    reasons = []
    path = find_sysfs_led()
    if path:
        try:
            return SysfsLight(path)
        except NoLight as e:
            reasons.append(str(e))
    else:
        reasons.append("no /sys/class/leds/*kbd_backlight found")
    try:
        return UPowerLight()
    except NoLight as e:
        reasons.append(str(e))
    raise NoLight("; ".join(reasons))

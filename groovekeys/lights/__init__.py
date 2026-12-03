"""Keyboard backlight drivers. All share Light: .levels, .set(level), .get(), .restore()."""
import sys

from .base import Light, NoLight, restore_on_exit
from .preview import PreviewLight


def open_light(preview=False) -> Light:
    """Find this laptop's keyboard light, remember its level, and arrange for it
    to be restored on exit. Raises NoLight (with the reason) if there isn't one."""
    if preview:
        light = PreviewLight()
    elif sys.platform == "win32":
        from .lenovo_win import LenovoEnergyDrv
        light = LenovoEnergyDrv()
    elif sys.platform.startswith("linux"):
        from .linux_sysfs import open_linux_light
        light = open_linux_light()
    else:
        raise NoLight(f"{sys.platform} isn't supported yet")
    light.remember()
    restore_on_exit(light)
    return light


__all__ = ["Light", "NoLight", "PreviewLight", "open_light", "restore_on_exit"]

"""Makes groovekeys part of the laptop: an entry in your Startup folder runs it at
every login, with no window (pythonw.exe -m groovekeys). The installer adds it and
starts groovekeys right away; the uninstaller removes it.

pythonw.exe is the signed python.org launcher. Windows Smart App Control blocks
unsigned launcher .exe files (it blocked uv's pytest.exe and an earlier venv
launcher), so no generated groovekeys.exe is used.
"""
import os
import subprocess
import sys
from pathlib import Path

PROGRAMS = Path(os.environ.get("APPDATA") or Path.home()) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
STARTUP = PROGRAMS / "Startup" / "groovekeys.lnk"
OLD_START_MENU = PROGRAMS / "groovekeys.lnk"          # from versions that had a window


def pythonw():
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def make_shortcut(path, target, args, description):
    """Create a .lnk that runs `target args` (via PowerShell's WScript.Shell)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(path)}); "
              f"$s.TargetPath = {_ps_quote(target)}; $s.Arguments = {_ps_quote(args)}; "
              f"$s.WorkingDirectory = {_ps_quote(Path.home())}; $s.Description = {_ps_quote(description)}; "
              f"$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def install_autostart():
    if sys.platform != "win32":
        raise RuntimeError("only Windows is supported")
    make_shortcut(STARTUP, pythonw(), "-m groovekeys", "groovekeys: keyboard light to the music")
    if OLD_START_MENU.exists():
        OLD_START_MENU.unlink()


def remove_autostart():
    for p in (STARTUP, OLD_START_MENU):
        if p.exists():
            p.unlink()

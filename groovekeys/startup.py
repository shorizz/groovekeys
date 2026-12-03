"""Windows shortcuts: Start menu entry and "start with Windows" (Startup folder).

Shortcuts run the signed python.org pythonw.exe (no console window) with
`-m groovekeys`. Windows Smart App Control blocks unsigned launcher .exe files
(it blocked uv's pytest.exe and an earlier venv launcher), so no generated
groovekeys.exe is used.
"""
import os
import subprocess
import sys
from pathlib import Path

PROGRAMS = Path(os.environ.get("APPDATA") or Path.home()) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
START_MENU = PROGRAMS / "groovekeys.lnk"
STARTUP = PROGRAMS / "Startup" / "groovekeys.lnk"


def pythonw():
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return w if w.exists() else exe


def _ps_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def make_shortcut(path, args, description):
    """Create a .lnk that runs pythonw with `args` (via PowerShell's WScript.Shell)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(path)}); "
              f"$s.TargetPath = {_ps_quote(pythonw())}; $s.Arguments = {_ps_quote(args)}; "
              f"$s.WorkingDirectory = {_ps_quote(Path.home())}; $s.Description = {_ps_quote(description)}; "
              f"$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                   check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def start_with_windows():
    return STARTUP.exists()


def set_start_with_windows(on):
    """Always on: start quietly at login (no page opens; the Start menu entry opens it)."""
    if sys.platform != "win32":
        raise RuntimeError("start with Windows is only available on Windows")
    if on:
        make_shortcut(STARTUP, "-m groovekeys --stay", "groovekeys: keyboard light to the music (always on)")
    elif STARTUP.exists():
        STARTUP.unlink()


def make_start_menu_entry():
    make_shortcut(START_MENU, "-m groovekeys", "groovekeys: keyboard light to the music")

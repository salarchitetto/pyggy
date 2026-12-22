"""Start pyggy at login, minimised to the tray (decision 1). Off by default.

- Linux: an XDG autostart entry in ``~/.config/autostart``
- Windows: the per-user ``Run`` registry key
- macOS: a LaunchAgent in ``~/Library/LaunchAgents``
"""

from __future__ import annotations

import contextlib
import os
import plistlib
import shlex
import sys
from pathlib import Path

LABEL = "org.pyggy.app"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
ARGS = ["--real", "--tray"]


def launch_command() -> list[str]:
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return [appimage, *ARGS]
    if getattr(sys, "frozen", False):
        return [sys.executable, *ARGS]
    return [sys.executable, "-m", "pyggy", *ARGS]


def _linux_file() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / "pyggy.desktop"


def _mac_file() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def desktop_entry(command: list[str]) -> str:
    return (
        "[Desktop Entry]\nType=Application\nName=pyggy\n"
        "Comment=Keep pyggy syncing in the tray\n"
        f"Exec={shlex.join(command)}\nIcon=pyggy\nTerminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def launch_agent(command: list[str]) -> bytes:
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": command, "RunAtLoad": True})


def is_enabled() -> bool:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                winreg.QueryValueEx(key, "pyggy")
            return True
        except OSError:
            return False
    if sys.platform == "darwin":
        return _mac_file().exists()
    return _linux_file().exists()


def set_enabled(enabled: bool) -> None:
    command = launch_command()
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                value = " ".join(f'"{c}"' if " " in c else c for c in command)
                winreg.SetValueEx(key, "pyggy", 0, winreg.REG_SZ, value)
            else:
                with contextlib.suppress(OSError):
                    winreg.DeleteValue(key, "pyggy")
        return
    path = _mac_file() if sys.platform == "darwin" else _linux_file()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        path.write_bytes(launch_agent(command))
    else:
        path.write_text(desktop_entry(command), encoding="utf-8")

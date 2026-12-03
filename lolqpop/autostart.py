"""Start with Windows: entry in HKCU\\...\\Run (current user, no admin rights)."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from .config import FROZEN, PROJECT_ROOT

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "LoLQPop"


def launch_args(frozen: bool = FROZEN, executable: str = sys.executable, project_root: Path = PROJECT_ROOT) -> list[str]:
    """Command that starts LoLQPop in the background (no console window)."""
    if frozen:
        return [executable]
    exe = Path(executable)
    pythonw = exe.with_name("pythonw.exe")
    return [str(pythonw if pythonw.exists() else exe), str(project_root / "run_lolqpop.py")]


def launch_command(args: list[str] | None = None) -> str:
    return subprocess.list2cmdline(args or launch_args())


class Autostart:
    """Reads and writes the Run entry. Only matches if it points to this installation."""

    def __init__(self, command: str | None = None) -> None:
        self.command = command or launch_command()

    def is_enabled(self) -> bool:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _ = winreg.QueryValueEx(key, VALUE_NAME)
                return value == self.command
        except OSError:
            return False

    def set_enabled(self, enabled: bool) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, self.command)
                log.info("Autostart enabled: %s", self.command)
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
                log.info("Autostart disabled")

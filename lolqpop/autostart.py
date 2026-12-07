"""Start with Windows: entry in HKCU\\...\\Run (current user, no admin rights)."""

from __future__ import annotations

import logging
import os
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


def launch_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for starting a fresh LoLQPop from the running one.

    A PyInstaller onefile exe passes its unpacked temp folder to child processes.
    A restarted LoLQPop would use that folder, which is deleted when this process
    exits (crash: "No module named 'unicodedata'"). This makes the new process unpack itself.
    """
    env = {k: v for k, v in (os.environ if environ is None else environ).items() if not k.startswith("_PYI_") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def launch_command(args: list[str] | None = None) -> str:
    return subprocess.list2cmdline(args or launch_args())


def exe_dir_from_command(command: str) -> Path | None:
    """Folder of LoLQPop.exe in a Run command (quoted path or plain path); None for anything else."""
    command = command.strip()
    if not command:
        return None
    exe = command.split('"')[1] if command.startswith('"') else command.split()[0]
    path = Path(exe)
    return path.parent if path.name.lower() == "lolqpop.exe" else None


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

    def registered_command(self) -> str:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _ = winreg.QueryValueEx(key, VALUE_NAME)
                return str(value)
        except OSError:
            return ""

    def adopt(self) -> bool:
        """Autostart points to another LoLQPop (e.g. the old exe in Downloads before installing):
        switch it to this one. Returns True if changed."""
        current = self.registered_command()
        if not current or current == self.command or "lolqpop" not in current.lower():
            return False
        self.set_enabled(True)
        return True

    def registered_exe_dir(self) -> Path | None:
        """Folder of the LoLQPop.exe the autostart entry points to (where older versions kept their files)."""
        return exe_dir_from_command(self.registered_command())

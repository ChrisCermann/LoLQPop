"""Build dist/LoLQPop.exe with PyInstaller.

Usage: python tools/build_exe.py   (needs requirements-build.txt installed)
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import PyInstaller.__main__

ROOT = Path(__file__).resolve().parent.parent
SEP = ";" if sys.platform == "win32" else ":"


def main() -> None:
    icon = ROOT / "lolqpop" / "web" / "static" / "icons" / "icon.ico"
    PyInstaller.__main__.run(
        [
            str(ROOT / "run_lolqpop.py"),
            "--name=LoLQPop",
            "--onefile",
            "--windowed",  # background app with tray icon, no console window
            "--noconfirm",
            "--clean",
            f"--icon={icon}",
            f"--distpath={ROOT / 'dist'}",
            f"--workpath={ROOT / 'build'}",
            f"--specpath={ROOT / 'build'}",
            f"--add-data={ROOT / 'lolqpop' / 'web' / 'static'}{SEP}lolqpop/web/static",
            f"--add-data={ROOT / 'config.example.toml'}{SEP}.",
            # uvicorn and websockets load their protocol implementations dynamically
            "--collect-submodules=uvicorn",
            "--collect-submodules=websockets",
            "--collect-submodules=pystray",
        ]
    )
    write_checksum(ROOT / "dist" / "LoLQPop.exe")


def write_checksum(exe: Path) -> None:
    """LoLQPop.exe.sha256 next to the exe; the updater checks downloads against it."""
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    exe.with_name(exe.name + ".sha256").write_text(f"{digest}  {exe.name}\n", encoding="ascii")
    print(f"SHA256 {digest}")


if __name__ == "__main__":
    main()

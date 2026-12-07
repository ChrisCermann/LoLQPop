"""Build dist/LoLQPop-Setup.exe with Inno Setup (needs dist/LoLQPop.exe from build_exe.py).

    python tools/build_installer.py

ISCC is looked up in the ISCC environment variable, then in the usual install folders.
Also writes LoLQPop-Setup.exe.sha256.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lolqpop import __version__  # noqa: E402

SCRIPT = ROOT / "installer" / "lolqpop.iss"
EXE = ROOT / "dist" / "LoLQPop.exe"
SETUP = ROOT / "dist" / "LoLQPop-Setup.exe"


def find_iscc() -> str:
    candidates = [
        os.environ.get("ISCC", ""),
        shutil.which("ISCC") or "",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe"),
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    sys.exit("Inno Setup (ISCC.exe) nicht gefunden. Installieren: winget install JRSoftware.InnoSetup --scope user")


def main() -> None:
    if not EXE.is_file():
        sys.exit("dist/LoLQPop.exe fehlt: zuerst python tools/build_exe.py")
    subprocess.run([find_iscc(), f"/DAppVersion={__version__}", "/Q", str(SCRIPT)], check=True)
    digest = hashlib.sha256(SETUP.read_bytes()).hexdigest()
    SETUP.with_name(SETUP.name + ".sha256").write_text(f"{digest}  {SETUP.name}\n", encoding="utf-8")
    print(f"{SETUP} ({SETUP.stat().st_size // 1024} KB)\nSHA256 {digest}")


if __name__ == "__main__":
    main()

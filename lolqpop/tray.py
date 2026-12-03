"""Background mode: tray icon next to the clock, web server in a thread."""

from __future__ import annotations

import logging
import os
import subprocess
import webbrowser
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

from .autostart import Autostart, launch_args
from .config import BUNDLE_DIR, CONFIG_PATH
from .controller import Controller
from .runtime import LOG_PATH, ServerThread, SingleInstance

log = logging.getLogger(__name__)

ICON_PATH = BUNDLE_DIR / "lolqpop" / "web" / "static" / "icons" / "icon-192.png"
if not ICON_PATH.exists():  # running from source
    ICON_PATH = Path(__file__).resolve().parent / "web" / "static" / "icons" / "icon-192.png"

STATUS_COLORS = {
    "waiting": (138, 150, 170),
    "connecting": (240, 198, 97),
    "connected": (34, 197, 94),
    "ready_check": (239, 68, 68),
}

PHASE_TEXT = {
    "Lobby": "Lobby",
    "Matchmaking": "Warteschlange",
    "ReadyCheck": "Match gefunden!",
    "ChampSelect": "Champion-Auswahl",
    "InProgress": "Im Spiel",
}


def tray_status(snapshot: dict) -> tuple[str, str]:
    """(color key, tooltip text) for a controller snapshot."""
    conn = snapshot["connection"]["status"]
    if conn != "connected":
        text = "Warte auf League of Legends" if conn == "waiting" else "Verbinde mit League …"
        return conn, f"LoLQPop – {text}"
    features = snapshot["features"]
    if features.get("ready_check", {}).get("active"):
        return "ready_check", "LoLQPop – Match gefunden!"
    phase = features.get("gameflow", {}).get("phase", "")
    return "connected", f"LoLQPop – Verbunden ({PHASE_TEXT.get(phase, phase or 'Client')})"


def status_image(base: Image.Image, color_key: str) -> Image.Image:
    """App icon with a status dot; greyed out while League is not running."""
    img = base.copy()
    if color_key == "waiting":
        alpha = img.getchannel("A")
        img = img.convert("L").convert("RGBA")
        img.putalpha(alpha)
    draw = ImageDraw.Draw(img)
    size = img.width
    r = size * 0.22
    cx, cy = size - r - 1, size - r - 1
    draw.ellipse((cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3), fill=(11, 15, 23, 255))
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(*STATUS_COLORS[color_key], 255))
    return img


class TrayApp:
    def __init__(
        self,
        controller: Controller,
        server: ServerThread,
        instance: SingleInstance,
        autostart: Autostart,
        pair_url: str,
    ) -> None:
        self.controller = controller
        self.server = server
        self.instance = instance
        self.autostart = autostart
        self.pair_url = pair_url
        self._base = Image.open(ICON_PATH).convert("RGBA").resize((64, 64), Image.LANCZOS)
        self._images = {key: status_image(self._base, key) for key in STATUS_COLORS}
        self._status = ("waiting", "LoLQPop – Warte auf League of Legends")
        self.icon = pystray.Icon(
            "LoLQPop",
            icon=self._images["waiting"],
            title=self._status[1],
            menu=self._menu(),
        )
        controller.add_change_listener(self._on_change)

    def _menu(self) -> pystray.Menu:
        item = pystray.MenuItem
        return pystray.Menu(
            item(lambda _: self._status[1].replace("LoLQPop – ", "Status: "), None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("Handy verbinden (QR-Code anzeigen)", self.show_qr, default=True),
            item(
                "Mit Windows starten",
                self.toggle_autostart,
                checked=lambda _: self.autostart.is_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            item("Einstellungen öffnen (config.toml)", self.open_config),
            item("Logdatei öffnen", self.open_log),
            item("Neu starten (nach Änderung der Einstellungen)", self.restart),
            pystray.Menu.SEPARATOR,
            item("Beenden", self.quit),
        )

    # --- status ------------------------------------------------------------

    def _on_change(self) -> None:
        # called from the server thread's event loop; pystray handles cross-thread updates
        status = tray_status(self.controller.snapshot())
        if status == self._status:
            return
        self._status = status
        self.icon.icon = self._images[status[0]]
        self.icon.title = status[1]
        self.icon.update_menu()

    # --- menu actions --------------------------------------------------------

    def show_qr(self, *_args) -> None:
        webbrowser.open(self.pair_url)

    def toggle_autostart(self, *_args) -> None:
        try:
            self.autostart.set_enabled(not self.autostart.is_enabled())
        except OSError as exc:
            log.warning("Autostart change failed: %s", exc)
        self.icon.update_menu()

    def open_config(self, *_args) -> None:
        os.startfile(CONFIG_PATH)  # opens with the default editor for .toml (asks once if none)

    def open_log(self, *_args) -> None:
        if LOG_PATH.exists():
            os.startfile(LOG_PATH)

    def _shutdown(self) -> None:
        self.server.stop()
        self.instance.release()

    def restart(self, *_args) -> None:
        log.info("Restarting")
        self._shutdown()
        subprocess.Popen(launch_args(), close_fds=True)
        self.icon.stop()

    def quit(self, *_args) -> None:
        log.info("Quit from tray")
        self._shutdown()
        self.icon.stop()

    def run(self) -> None:
        self.icon.run()

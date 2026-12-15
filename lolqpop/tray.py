"""Background mode: tray icon next to the clock, web server in a thread."""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import webbrowser
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

from . import __version__
from .autostart import Autostart, launch_args, launch_env
from .config import BUNDLE_DIR, CONFIG_PATH, DATA_DIR
from .controller import Controller
from .runtime import LOG_PATH, ServerThread, SingleInstance, message_box
from .updater import Release, UpdateError, Updater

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

# First update check shortly after the start, then every few hours
UPDATE_FIRST_DELAY = 60.0
UPDATE_INTERVAL = 6 * 3600.0
# No restart for an update while one of these is going on
BUSY_PHASES = {"ReadyCheck", "ChampSelect", "GameStart", "InProgress", "Reconnect"}
# an automatic update also waits while searching: a restart could miss the ready check
AUTO_BUSY_PHASES = BUSY_PHASES | {"Matchmaking"}

# last version that ran, for the "updated" notification
VERSION_FILE = DATA_DIR / "last-version.txt"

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


def version_note(path: Path, version: str = __version__) -> str:
    """The note "Aktualisiert auf …" once after a version change (update or installer), else ""."""
    try:
        last = path.read_text(encoding="utf-8").strip()
    except OSError:
        last = ""
    if last != version:
        try:
            path.write_text(version + "\n", encoding="utf-8")
        except OSError as exc:
            log.debug("Could not write %s: %s", path, exc)
    return f"Aktualisiert auf Version {version}." if last and last != version else ""


class TrayApp:
    def __init__(
        self,
        controller: Controller,
        server: ServerThread,
        instance: SingleInstance,
        autostart: Autostart,
        pair_url: str,
        updater: Updater | None = None,
        auto_check: bool = False,
        notes: list[str] | None = None,
    ) -> None:
        self.controller = controller
        self.server = server
        self.instance = instance
        self.autostart = autostart
        self.pair_url = pair_url
        self.updater = updater  # None when running from source
        self.auto_check = auto_check
        self.notes = notes or []  # shown as Windows notifications once the icon is visible
        self.release: Release | None = None  # newer version found
        self._notified_version = ""
        self._auto_failed_version = ""  # no endless retries of a broken automatic update
        self._auto_started = ""  # version whose automatic install was started
        self._update_lock = threading.Lock()
        self._stop = threading.Event()
        self._base = Image.open(ICON_PATH).convert("RGBA").resize((64, 64), Image.LANCZOS)
        self._images = {key: status_image(self._base, key) for key in STATUS_COLORS}
        self._status = ("waiting", "LoLQPop – Warte auf League of Legends")
        self.icon = pystray.Icon(
            "LoLQPop",
            icon=self._images["waiting"],
            title=self._status[1],
            menu=self._menu(),
        )
        update_feature = controller.features.get("update")
        if update_feature is not None:
            update_feature.supported = updater is not None
        controller.add_change_listener(self._on_change)

    def _menu(self) -> pystray.Menu:
        item = pystray.MenuItem
        return pystray.Menu(
            item(f"LoLQPop {__version__}", None, enabled=False),
            item(lambda _: "Status: " + self._status[1].split(" – ", 1)[-1], None, enabled=False),
            pystray.Menu.SEPARATOR,
            item("Handy verbinden (QR-Code anzeigen)", self.show_qr, default=True),
            item(
                "Auto-Accept (Matches automatisch annehmen)",
                self.toggle_auto_accept,
                checked=lambda _: self.controller.config.ready_check.auto_accept,
            ),
            item(
                "Mit Windows starten",
                self.toggle_autostart,
                checked=lambda _: self.autostart.is_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            item("Einstellungen öffnen (config.toml)", self.open_config),
            item("Logdatei öffnen", self.open_log),
            item("Datenordner öffnen", self.open_data_dir),
            item("Problem melden …", self.report_problem),
            item("Nach Updates suchen", self.check_updates_now),
            item(
                "Updates automatisch installieren",
                self.toggle_auto_install,
                checked=lambda _: self.controller.config.update.auto_install,
                visible=lambda _: self.updater is not None,
            ),
            item(
                lambda _: f"Update auf Version {self.release.version} installieren" if self.release else "",
                self.install_update,
                visible=lambda _: self.release is not None,
            ),
            item("Neu starten (nach Änderung der Einstellungen)", self.restart),
            pystray.Menu.SEPARATOR,
            item("Beenden", self.quit),
        )

    # --- status ------------------------------------------------------------

    def _on_change(self) -> None:
        # called from the server thread's event loop; pystray handles cross-thread updates
        self._auto_install_if_due()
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

    def toggle_auto_accept(self, *_args) -> None:
        enabled = not self.controller.config.ready_check.auto_accept
        result = self.controller.run_action_threadsafe("ready_check", "set_auto_accept", {"enabled": enabled})
        if not result.get("ok"):
            message_box(result.get("error") or "Auto-Accept konnte nicht geändert werden.", error=True)
        self.icon.update_menu()

    def toggle_auto_install(self, *_args) -> None:
        enabled = not self.controller.config.update.auto_install
        result = self.controller.run_action_threadsafe("update", "set_auto_install", {"enabled": enabled})
        if not result.get("ok"):
            message_box(result.get("error") or "Die Einstellung konnte nicht geändert werden.", error=True)
        self.icon.update_menu()
        self._auto_install_if_due()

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

    def open_data_dir(self, *_args) -> None:
        os.startfile(DATA_DIR)  # config.toml, log, certificates (https), debug files

    def report_problem(self, *_args) -> None:
        threading.Thread(target=self._report_problem, daemon=True).start()

    def _report_problem(self) -> None:
        """Report file from the PC (the phone has its own page): show it in Explorer, open the GitHub form."""
        result = self.controller.run_action_threadsafe(
            "report", "create", {"text": "", "from_pc": True}
        )
        data = result.get("data") or {}
        if not result.get("ok") or not data.get("path"):
            message_box(result.get("error") or "Der Bericht konnte nicht erstellt werden.", error=True)
            return
        subprocess.Popen(["explorer", "/select,", data["path"]])
        message_box(
            f"Bericht gespeichert:\n{data['path']}\n\n"
            "Er enthält Version, Einstellungen und das Log ohne Token, Passwörter, Spielernamen und volle IP-Adressen.\n\n"
            "Schick die Datei an den Entwickler (z. B. Discord, WhatsApp) oder häng sie an ein GitHub-Issue – "
            "das Formular öffnet sich jetzt im Browser."
        )
        webbrowser.open(data["issue_url"])

    # --- updates ---------------------------------------------------------------

    def _update_loop(self) -> None:
        delay = UPDATE_FIRST_DELAY
        while not self._stop.wait(delay):
            delay = UPDATE_INTERVAL
            try:
                self._check(user=False)
            except Exception:
                log.exception("Update check failed")

    def _check(self, user: bool) -> None:
        if self.updater is None:
            if user:
                message_box("Updates gibt es nur für die LoLQPop.exe.\nIm Quellcode-Ordner: git pull")
            return
        try:
            release = self.updater.check()
        except UpdateError as exc:
            log.warning("%s", exc)
            if user:
                message_box(str(exc), error=True)
            return
        self.release = release
        self.icon.update_menu()
        if release is None:
            self._report(waiting=False)
            if user:
                message_box(f"Du hast die neueste Version ({self.updater.current_version}).")
            return
        if self.controller.config.update.auto_install and release.version != self._auto_failed_version:
            if self._auto_install_if_due():
                return  # installing right now, it notifies itself
            text = f"Version {release.version} wird nach dem Spiel automatisch installiert."
        else:
            self._report(waiting=False)
            text = f"Version {release.version} ist da. Rechtsklick aufs Tray-Icon → „Update installieren“."
        if user or release.version != self._notified_version:
            self._notified_version = release.version
            self.icon.notify(text, "LoLQPop-Update verfügbar")

    def _phase(self) -> str:
        return self.controller.snapshot()["features"].get("gameflow", {}).get("phase", "")

    def _report(self, waiting: bool) -> None:
        """Show the found version (and whether it waits for the match) in the web app."""
        feature = self.controller.features.get("update")
        if feature is None:
            return
        available = self.release.version if self.release else ""
        self.controller.call_threadsafe(lambda: feature.set_status(available, waiting))

    def _auto_install_if_due(self) -> bool:
        """Start the automatic install when a new version is known and no match is going on.

        Called after each update check and on every state change (so it starts as soon
        as the game is over). Returns True when the install was started.
        """
        release = self.release
        if (
            self.updater is None
            or release is None
            or not self.controller.config.update.auto_install
            or release.version == self._auto_failed_version
            or self._update_lock.locked()
            or self._auto_started == release.version
        ):
            return False
        waiting = self._phase() in AUTO_BUSY_PHASES
        if not waiting:
            self._auto_started = release.version  # once; a failure sets _auto_failed_version
        self._report(waiting)
        if waiting:
            return False
        self._start_install(auto=True)
        return True

    def _start_install(self, auto: bool) -> None:
        threading.Thread(target=self._install, args=(auto,), daemon=True).start()

    def check_updates_now(self, *_args) -> None:
        threading.Thread(target=self._check, args=(True,), daemon=True).start()

    def install_update(self, *_args) -> None:
        self._start_install(auto=False)

    def _install(self, auto: bool = False) -> None:
        release = self.release
        if self.updater is None or release is None:
            return
        if not self._update_lock.acquire(blocking=False):
            return  # already downloading
        try:
            if self._phase() in (AUTO_BUSY_PHASES if auto else BUSY_PHASES):
                if not auto:
                    message_box("Gerade läuft ein Match. Installiere das Update bitte danach.")
                self._auto_started = ""  # automatic: tried again on the next state change
                return
            log.info("Installing update %s (%s)", release.version, "automatic" if auto else "from the tray")
            self.icon.notify(
                f"{'Installiere automatisch' if auto else 'Lade'} Version {release.version} …", "LoLQPop-Update"
            )
            try:
                new_file = self.updater.download(release)
                self.updater.install(new_file)
            except (UpdateError, OSError) as exc:
                log.warning("Update failed: %s", exc)
                if auto:
                    self._auto_failed_version = release.version
                    self._report(waiting=False)
                    self.icon.notify(
                        f"Update auf {release.version} fehlgeschlagen: {exc}\nÜber das Tray-Menü erneut versuchen.",
                        "LoLQPop-Update",
                    )
                else:
                    message_box(f"Update fehlgeschlagen:\n{exc}", error=True)
                return
            log.info("Update to %s installed, restarting", release.version)
            self.restart()
        finally:
            self._update_lock.release()

    def _shutdown(self) -> None:
        self._stop.set()
        self.server.stop()
        self.instance.release()

    def restart(self, *_args) -> None:
        log.info("Restarting")
        self._shutdown()
        subprocess.Popen(launch_args(), env=launch_env(), close_fds=True)
        self.icon.stop()

    def quit(self, *_args) -> None:
        log.info("Quit from tray")
        self._shutdown()
        self.icon.stop()

    def run(self) -> None:
        if self.updater is not None:
            self.updater.cleanup()
            note = version_note(VERSION_FILE)
            if note:
                self.notes.append(note)
            if self.auto_check:
                threading.Thread(target=self._update_loop, daemon=True).start()
        self.icon.run(setup=self._on_ready)

    def _on_ready(self, icon) -> None:
        icon.visible = True  # pystray: a custom setup has to show the icon itself
        for note in self.notes:
            icon.notify(note, "LoLQPop")

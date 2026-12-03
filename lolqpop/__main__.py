"""Start LoLQPop: python -m lolqpop"""

from __future__ import annotations

import io
import logging
import socket
import sys

import qrcode
import uvicorn

from . import __version__
from .config import CONFIG_PATH, FROZEN, ConfigError, ensure_config_file, load_config
from .controller import Controller
from .features import FEATURES
from .lcu import EventBus, LcuConnection
from .notify import NtfyNotifier
from .web import create_app


def detect_lan_ip() -> str:
    """IP of the interface used for outgoing traffic (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def print_qr(data: str) -> None:
    qr = qrcode.QRCode(border=1)
    qr.add_data(data)
    out = io.StringIO()
    qr.print_ascii(out=out, invert=True)
    print(out.getvalue())


REPO_URL = "https://github.com/ChrisCermann/LoLQPop"


def build_controller(config, click_url: str) -> Controller:
    bus = EventBus()
    lcu = LcuConnection(config.lcu.lockfile, bus)
    controller = Controller(config, lcu, bus, NtfyNotifier(config.ntfy, click_url))
    for feature_cls in FEATURES:
        controller.add_feature(feature_cls)
    return controller


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s", datefmt="%H:%M:%S")

    created = ensure_config_file()
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"\nFehler in der Konfiguration: {exc}\nDatei: {CONFIG_PATH}")
        return 1

    port = config.server.port
    base_url = config.server.public_url or f"http://{detect_lan_ip()}:{port}"
    login_url = f"{base_url}/?token={config.server.token}"

    print(f"\n=== LoLQPop {__version__} ===")
    if created:
        print(f"Neue Konfiguration angelegt: {CONFIG_PATH}")
    print(f"Web-App:   {base_url}")
    print(f"Erstes Mal auf dem Handy (mit Token): {login_url}")
    print_qr(login_url)
    if config.ntfy.enabled:
        print(f"ntfy-Topic: {config.ntfy.topic}  (in der ntfy-App abonnieren, Server {config.ntfy.server})")
    print(f"Auto-Accept: {'an' if config.ready_check.auto_accept else 'aus'}")
    print(f"Handy erreicht den PC nicht? Firewall-Freigabe siehe Anleitung: {REPO_URL}")
    print("Beenden: Fenster schließen oder Strg+C.\n")

    controller = build_controller(config, base_url + "/")
    app = create_app(controller)
    try:
        uvicorn.run(app, host=config.server.host, port=port, log_level="warning")
    except OSError as exc:
        print(f"Server konnte nicht starten (Port {port} belegt?): {exc}")
        return 1
    return 0


def run() -> None:
    """Entry point; keeps the console window open on errors when started as exe."""
    try:
        code = main()
    except KeyboardInterrupt:
        code = 0
    except SystemExit as exc:  # uvicorn exits like this, e.g. when the port is in use
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception:
        logging.exception("Unerwarteter Fehler")
        code = 1
    if FROZEN and code:
        input("\nEnter drücken zum Beenden …")
    sys.exit(code)


if __name__ == "__main__":
    run()

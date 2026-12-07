"""Start LoLQPop.

    python -m lolqpop            background mode with tray icon (default)
    python -m lolqpop --console  console window with QR code (for debugging)
"""

from __future__ import annotations

import asyncio
import io
import logging
import socket
import sys
import webbrowser
from pathlib import Path

import qrcode

from . import __version__
from .autostart import Autostart
from .config import (
    APP_DIR,
    CONFIG_PATH,
    DATA_DIR,
    FROZEN,
    Config,
    ConfigError,
    ensure_config_file,
    load_config,
    prepare_data_dir,
)
from .controller import Controller
from .features import FEATURES
from .lcu import EventBus, LcuConnection
from .notify import MultiNotifier, NtfyNotifier, WebPush, WebPushNotifier
from .runtime import (
    LOG_PATH,
    ServerThread,
    SingleInstance,
    make_servers,
    message_box,
    port_available,
    serve_all,
    setup_logging,
)
from .updater import Updater
from .web import create_app
from .web.pair import PairingInfo

log = logging.getLogger("lolqpop")

REPO_URL = "https://github.com/ChrisCermann/LoLQPop"
# own CA, server certificate, VAPID key and push subscriptions (stay on this PC)
HTTPS_DIR = DATA_DIR / "https"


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


def build_controller(config: Config, click_url: str, push_url: str = "") -> Controller:
    bus = EventBus()
    lcu = LcuConnection(config.lcu.lockfile, bus)
    notifiers: list = [NtfyNotifier(config.ntfy, click_url)]
    if push_url:
        try:
            notifiers.append(WebPushNotifier(WebPush(HTTPS_DIR, push_url + "/"), config.push.enabled))
        except (OSError, ValueError) as exc:
            log.warning("Web push not available: %s", exc)
    controller = Controller(config, lcu, bus, MultiNotifier(*notifiers))
    for feature_cls in FEATURES:
        controller.add_feature(feature_cls)
    return controller


def app_urls(config: Config) -> tuple[str, str]:
    """(base URL for the phone, login URL with token)."""
    base_url = config.server.public_url or f"http://{detect_lan_ip()}:{config.server.port}"
    return base_url, f"{base_url}/?token={config.server.token}"


def legacy_dirs() -> list[Path]:
    """Where versions up to 1.5 kept config.toml and certificates: next to their exe."""
    dirs = [APP_DIR]
    autostart_dir = Autostart().registered_exe_dir()
    if autostart_dir is not None:
        dirs.append(autostart_dir)
    dirs.append(Path.home() / "Downloads")  # where most people started the exe
    return dirs


def prepare_https(config: Config) -> tuple[str, tuple[str, str] | None]:
    """(HTTPS address for the phone, (cert, key) files) or ("", None) when off or impossible."""
    port = config.push.https_port
    if not port:
        return "", None
    if not port_available(config.server.host, port):
        log.warning("HTTPS port %s is in use, browser push is off", port)
        return "", None
    try:
        from .https import ensure_server_cert, local_addresses  # needs cryptography

        lan_ip = detect_lan_ip()
        files = ensure_server_cert(HTTPS_DIR, local_addresses([lan_ip]))
    except Exception:
        log.exception("Could not prepare HTTPS, browser push is off")
        return "", None
    return f"https://{lan_ip}:{port}", (str(files.cert), str(files.key))


def pairing_info(config: Config, login_url: str, autostart: Autostart) -> PairingInfo:
    return PairingInfo(login_url, autostart, config.ntfy.topic if config.ntfy.enabled else "")


def run_background() -> int:
    """Default: no console, tray icon, web server in a thread."""
    from .tray import TrayApp  # needs pystray/Pillow, only in this mode

    copied, source = prepare_data_dir(legacy_dirs=legacy_dirs())  # before logging: the log lives there
    setup_logging(console=False)
    if copied:
        log.info("Copied %s from %s to %s", ", ".join(copied), source, DATA_DIR)
    instance = SingleInstance()
    created = ensure_config_file()
    try:
        config = load_config()
    except ConfigError as exc:
        message_box(f"Fehler in der Konfiguration:\n{exc}\n\nDatei: {CONFIG_PATH}", error=True)
        return 1

    port = config.server.port
    pair_url = f"http://127.0.0.1:{port}/pair"
    if instance.already_running:
        # second start (e.g. double click on the exe): show the QR code of the running instance
        webbrowser.open(pair_url)
        return 0

    if not port_available(config.server.host, port):
        message_box(
            f"Port {port} ist schon belegt.\n\nLäuft LoLQPop schon (z. B. mit --console)? "
            f"Sonst in der config.toml unter [server] einen anderen port eintragen.\n\nDatei: {CONFIG_PATH}",
            error=True,
        )
        return 1

    base_url, login_url = app_urls(config)
    https_url, tls = prepare_https(config)
    controller = build_controller(config, base_url + "/", https_url)
    autostart = Autostart()
    if FROZEN and autostart.adopt():
        log.info("Autostart now starts this installation")
    app = create_app(controller, pairing=pairing_info(config, login_url, autostart), ca_file=HTTPS_DIR / "ca.pem")
    server = ServerThread(make_servers(app, config.server.host, port, config.push.https_port, tls))
    if not server.start():
        message_box(f"Der Server konnte nicht starten. Details in:\n{LOG_PATH}", error=True)
        return 1
    if server.https_running:
        controller.features["push"].https_url = https_url

    log.info("LoLQPop %s running in background, web app at %s", __version__, base_url)
    if created:
        webbrowser.open(pair_url + "?first=1")
    updater = Updater(Path(sys.executable)) if FROZEN else None
    TrayApp(controller, server, instance, autostart, pair_url, updater, config.update.check).run()
    return 0


def run_console() -> int:
    """Classic mode with a console window, useful for debugging."""
    if sys.stdout is None:  # windowed exe: open a console window ourselves
        import ctypes

        ctypes.windll.kernel32.AllocConsole()
        sys.stdout = sys.stderr = open("CONOUT$", "w", encoding="utf-8")
        sys.stdin = open("CONIN$", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    copied, source = prepare_data_dir(legacy_dirs=legacy_dirs())
    setup_logging(console=True)
    if copied:
        print(f"Übernommen aus {source}: {', '.join(copied)} → {DATA_DIR}")

    created = ensure_config_file()
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"\nFehler in der Konfiguration: {exc}\nDatei: {CONFIG_PATH}")
        return 1

    port = config.server.port
    base_url, login_url = app_urls(config)

    print(f"\n=== LoLQPop {__version__} ===")
    if created:
        print(f"Neue Konfiguration angelegt: {CONFIG_PATH}")
    print(f"Web-App:   {base_url}")
    print(f"Erstes Mal auf dem Handy (mit Token): {login_url}")
    print_qr(login_url)
    if config.ntfy.enabled:
        print(f"ntfy-Topic: {config.ntfy.topic}  (in der ntfy-App abonnieren, Server {config.ntfy.server})")
    print(f"Auto-Accept: {'an' if config.ready_check.auto_accept else 'aus'}")
    print(f"QR-Code am PC: http://127.0.0.1:{port}/pair")
    print(f"Handy erreicht den PC nicht? Firewall-Freigabe siehe Anleitung: {REPO_URL}")
    print("Beenden: Fenster schließen oder Strg+C.\n")

    https_url, tls = prepare_https(config)
    controller = build_controller(config, base_url + "/", https_url)
    app = create_app(controller, pairing=pairing_info(config, login_url, Autostart()), ca_file=HTTPS_DIR / "ca.pem")
    servers = make_servers(app, config.server.host, port, config.push.https_port, tls)
    if tls:
        # set before start: the console mode blocks in serve_all; a failing HTTPS server is logged
        controller.features["push"].https_url = https_url
        print(f"HTTPS (für Browser-Push): {https_url}")
    asyncio.run(serve_all(servers))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    return run_console() if "--console" in args else run_background()


def run() -> None:
    """Entry point; keeps a console window open on errors."""
    console = "--console" in sys.argv[1:]
    try:
        code = main()
    except KeyboardInterrupt:
        code = 0
    except SystemExit as exc:  # uvicorn exits like this, e.g. when the port is in use
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:
        logging.getLogger("lolqpop").exception("Unexpected error")
        if console:
            print(f"Unerwarteter Fehler: {exc}")
        else:
            message_box(f"Unerwarteter Fehler: {exc}\n\nDetails in:\n{LOG_PATH}", error=True)
        code = 1
    if FROZEN and console and code:
        input("\nEnter drücken zum Beenden …")
    sys.exit(code)


if __name__ == "__main__":
    run()

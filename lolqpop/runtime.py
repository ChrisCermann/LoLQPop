"""Process-level helpers for the background mode: logging, single instance,
message boxes and running the web server in a thread."""

from __future__ import annotations

import ctypes
import logging
import socket
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from .config import APP_DIR

log = logging.getLogger(__name__)

LOG_PATH = APP_DIR / "lolqpop.log"
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
MUTEX_NAME = "Local\\LoLQPop-single-instance"
ERROR_ALREADY_EXISTS = 183


def setup_logging(console: bool, log_path: Path = LOG_PATH) -> None:
    handlers: list[logging.Handler] = []
    if console and sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    try:
        handlers.append(RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=2, encoding="utf-8"))
    except OSError:
        pass  # e.g. read-only folder: run without a log file
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT, datefmt="%Y-%m-%d %H:%M:%S", handlers=handlers, force=True)


def message_box(text: str, error: bool = False) -> None:
    """Native Windows dialog (the background app has no console)."""
    flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
    try:
        ctypes.windll.user32.MessageBoxW(None, text, "LoLQPop", flags)
    except Exception:
        print(text)


class SingleInstance:
    """Named mutex: only one LoLQPop per Windows user session."""

    def __init__(self, name: str = MUTEX_NAME) -> None:
        self._handle = None
        self.already_running = False
        try:
            kernel32 = ctypes.windll.kernel32
            self._handle = kernel32.CreateMutexW(None, False, name)
            self.already_running = kernel32.GetLastError() == ERROR_ALREADY_EXISTS
        except Exception:
            log.warning("Single instance check not available")

    def release(self) -> None:
        if self._handle:
            ctypes.windll.kernel32.CloseHandle(self._handle)
            self._handle = None


def port_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
            return True
        except OSError:
            return False


class ServerThread:
    """Runs uvicorn in a background thread so the tray icon can own the main thread."""

    def __init__(self, app, host: str, port: int, tls: tuple[str, str] | None = None, lifespan: bool = True) -> None:
        # log_config=None: use our logging setup, uvicorn's default needs a console.
        # A second server for the same app (HTTPS) runs without lifespan: the controller runs only once.
        extra = {"ssl_certfile": tls[0], "ssl_keyfile": tls[1]} if tls else {}
        config = uvicorn.Config(
            app, host=host, port=port, log_config=None, log_level="warning", lifespan="on" if lifespan else "off", **extra
        )
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, name="uvicorn", daemon=True)

    def start(self, timeout: float = 15.0) -> bool:
        self.thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.server.started:
                return True
            if not self.thread.is_alive():
                return False
            time.sleep(0.05)
        return False

    def stop(self, timeout: float = 5.0) -> None:
        self.server.should_exit = True
        self.thread.join(timeout)

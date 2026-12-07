"""Process-level helpers for the background mode: logging, single instance,
message boxes and running the web server in a thread."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import socket
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from .config import DATA_DIR

log = logging.getLogger(__name__)

LOG_PATH = DATA_DIR / "lolqpop.log"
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


def port_owner(port: int) -> str | None:
    """Name of another program listening on this TCP port (on any address), else None.

    Binding 0.0.0.0 succeeds on Windows even when another program listens on the
    LAN IP with the same port, and that program then gets the phone's requests.
    So a bind test alone is not enough: ask the system who listens.
    """
    try:
        import psutil

        connections = psutil.net_connections(kind="tcp")
    except Exception:  # no psutil or access denied: fall back to the bind test
        return None
    own = os.getpid()
    for conn in connections:
        if conn.status == "LISTEN" and conn.laddr and conn.laddr.port == port and conn.pid != own:
            try:
                return psutil.Process(conn.pid).name() if conn.pid else "ein anderes Programm"
            except Exception:
                return "ein anderes Programm"
    return None


def port_free(host: str, port: int) -> bool:
    return port_owner(port) is None and port_available(host, port)


PORT_SEARCH = 50  # how many ports above the configured one are tried


def choose_port(host: str, preferred: int, avoid: set[int] | None = None) -> tuple[int | None, str | None]:
    """(port to use, program that blocks the preferred one).

    The preferred port when it is free, otherwise the next free one above it
    (None if none is free). The blocking program's name is reported for the user.
    """
    avoid = avoid or set()
    owner = port_owner(preferred)
    if preferred not in avoid and owner is None and port_available(host, preferred):
        return preferred, None
    blocker = owner or "ein anderes Programm"
    for port in range(preferred + 1, min(preferred + 1 + PORT_SEARCH, 65536)):
        if port not in avoid and port_free(host, port):
            return port, blocker
    return None, blocker


def make_servers(app, host: str, port: int, https_port: int = 0, tls: tuple[str, str] | None = None) -> list[uvicorn.Server]:
    """HTTP server, plus an HTTPS server for the same app when tls is given.

    Both must run in the same event loop: the controller, its LCU session and the
    WebSocket hub belong to one loop. The HTTPS server runs without lifespan, so
    the controller is started only once.
    """
    # log_config=None: use our logging setup, uvicorn's default needs a console
    servers = [uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_config=None, log_level="warning"))]
    if tls and https_port:
        servers.append(
            uvicorn.Server(
                uvicorn.Config(
                    app, host=host, port=https_port, log_config=None, log_level="warning", lifespan="off",
                    ssl_certfile=tls[0], ssl_keyfile=tls[1],
                )
            )
        )
    return servers


async def serve_all(servers: list[uvicorn.Server]) -> None:
    async def optional(server: uvicorn.Server) -> None:
        # HTTPS is optional: if it fails (uvicorn exits on bind errors), the app keeps running over HTTP
        try:
            await server.serve()
        except (SystemExit, Exception):
            log.exception("HTTPS server stopped, browser push is off")
        finally:
            server.ended = True  # type: ignore[attr-defined]  # lets ServerThread.start() stop waiting

    await asyncio.gather(servers[0].serve(), *(optional(s) for s in servers[1:]))


class ServerThread:
    """Runs the uvicorn server(s) in one background thread and one event loop,
    so the tray icon can own the main thread."""

    def __init__(self, servers: list[uvicorn.Server]) -> None:
        self.servers = servers
        self.thread = threading.Thread(target=lambda: asyncio.run(serve_all(servers)), name="uvicorn", daemon=True)

    @property
    def https_running(self) -> bool:
        return len(self.servers) > 1 and self.servers[1].started

    def start(self, timeout: float = 15.0) -> bool:
        """True when the HTTP server runs (HTTPS is optional)."""
        self.thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.servers[0].started and all(s.started or getattr(s, "ended", False) for s in self.servers[1:]):
                return True
            if not self.thread.is_alive():
                return False
            time.sleep(0.05)
        return self.servers[0].started

    def stop(self, timeout: float = 5.0) -> None:
        for server in self.servers:
            server.should_exit = True
        self.thread.join(timeout)

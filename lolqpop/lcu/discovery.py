"""Finding port and password of the running League client."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import psutil

log = logging.getLogger(__name__)

CLIENT_PROCESS_NAME = "leagueclientux.exe"


@dataclass(frozen=True)
class Credentials:
    port: int
    password: str
    pid: int | None = None
    protocol: str = "https"

    @property
    def base_url(self) -> str:
        return f"{self.protocol}://127.0.0.1:{self.port}"

    @property
    def ws_url(self) -> str:
        scheme = "wss" if self.protocol == "https" else "ws"
        return f"{scheme}://127.0.0.1:{self.port}/"


def parse_lockfile(text: str) -> Credentials:
    """Parse 'name:pid:port:password:protocol'."""
    parts = text.strip().split(":")
    if len(parts) != 5:
        raise ValueError("Unerwartetes lockfile-Format")
    _name, pid, port, password, protocol = parts
    return Credentials(port=int(port), password=password, pid=int(pid), protocol=protocol)


def parse_command_line(args: list[str]) -> Credentials | None:
    """Read --app-port and --remoting-auth-token from LeagueClientUx.exe arguments."""
    port: int | None = None
    token: str | None = None
    for arg in args:
        arg = arg.strip('"')
        if arg.startswith("--app-port="):
            try:
                port = int(arg.split("=", 1)[1])
            except ValueError:
                return None
        elif arg.startswith("--remoting-auth-token="):
            token = arg.split("=", 1)[1]
    if port and token:
        return Credentials(port=port, password=token)
    return None


def find_client_process() -> psutil.Process | None:
    for proc in psutil.process_iter(["name"]):
        if (proc.info.get("name") or "").lower() == CLIENT_PROCESS_NAME:
            return proc
    return None


def _read_lockfile(path: Path) -> Credentials | None:
    try:
        return parse_lockfile(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def find_credentials(lockfile_path: str) -> Credentials | None:
    """Return credentials if the client is running, otherwise None.

    Order: configured lockfile, lockfile next to the client exe, command line.
    A lockfile without a running client is ignored, it may be stale.
    """
    proc = find_client_process()
    if proc is None:
        return None

    candidates = [Path(lockfile_path)]
    try:
        candidates.append(Path(proc.exe()).parent / "lockfile")
    except (psutil.Error, OSError):
        pass

    for path in candidates:
        creds = _read_lockfile(path)
        if creds:
            return creds

    try:
        return parse_command_line(proc.cmdline())
    except (psutil.Error, OSError) as exc:
        log.debug("Cannot read client command line: %s", exc)
        return None

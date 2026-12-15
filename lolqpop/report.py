"""Problem reports: description + system info + the end of the log, without secrets.

The report is a plain text file the user shares (phone share sheet, mail, Discord)
or attaches to a GitHub issue. Nothing is sent anywhere by LoLQPop itself.
"""

from __future__ import annotations

import ipaddress
import platform
import re
import sys
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from . import __version__
from .config import FROZEN, Config

ISSUE_URL = "https://github.com/ChrisCermann/LoLQPop/issues/new"
LOG_LINES = 400
MAX_DESCRIPTION = 2000
REPORT_DIR_NAME = "reports"
KEEP_REPORTS = 10

# key=value / "key": "value" pairs whose value is secret (also inside JSON dumps in the log)
SECRET_KEYS = r"token|password|passwd|secret|topic|auth|authorization|cookie|jwt|p256dh|mucJwtDto|multiUserChatPassword"
SECRET_PAIR = re.compile(rf'(?i)("?(?:[\w-]*(?:{SECRET_KEYS})[\w-]*)"?\s*[:=]\s*)("[^"]*"|\'[^\']*\'|[^\s,;&{{}}\[\]]+)')
JWT = re.compile(r"\beyJ[\w-]+\.[\w-]+(?:\.[\w-]+)?")
BASIC_AUTH = re.compile(r"(?i)\b(Basic|Bearer)\s+[A-Za-z0-9+/=._-]{8,}")
URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@")
# push service endpoints contain a per-device secret path
PUSH_ENDPOINT = re.compile(r"https://[\w.-]*(?:push\.apple\.com|fcm\.googleapis\.com|push\.services\.mozilla\.com|notify\.windows\.com)/\S+")
USER_PATH = re.compile(r"(?i)([A-Z]:[\\/]+Users[\\/]+)[^\\/\s\"']+")
IPV4 = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale and other VPNs
RIOT_ID = re.compile(r"[^\s#\"'(),:]{2,16}#[A-Za-z0-9]{2,5}\b")


def mask_ip(match: re.Match[str]) -> str:
    text = match.group(0)
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return text  # e.g. a version number like 1.2.3.4 that is no address
    if ip.is_loopback or ip.is_unspecified:
        return text
    if ip.is_private or ip in CGNAT:
        # keep the network part: shows whether the phone got a LAN or a VPN address
        return f"{match.group(1)}.{match.group(2)}.x.x"
    return "<IP>"


def sanitize(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove secrets, personal paths, addresses and Riot IDs from report text."""
    for secret in sorted({s for s in secrets if s and len(s) >= 4}, key=len, reverse=True):
        text = text.replace(secret, "<geheim>")
    text = PUSH_ENDPOINT.sub("<push-adresse>", text)
    text = URL_CREDENTIALS.sub(r"\1<geheim>@", text)
    text = BASIC_AUTH.sub(r"\1 <geheim>", text)
    text = JWT.sub("<geheim>", text)
    text = SECRET_PAIR.sub(r"\1<geheim>", text)
    text = USER_PATH.sub(r"\1<user>", text)
    text = IPV4.sub(mask_ip, text)
    text = RIOT_ID.sub("<Spieler#TAG>", text)
    return text


def config_secrets(config: Config) -> list[str]:
    return [config.server.token, config.ntfy.topic]


def tail(path: Path, lines: int = LOG_LINES) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            return "".join(file.readlines()[-lines:])
    except OSError as exc:
        return f"(Log nicht lesbar: {exc})\n"


def system_info(config: Config, snapshot: dict[str, Any], device: str = "") -> list[tuple[str, str]]:
    features = snapshot.get("features", {})
    flow = features.get("gameflow", {})
    update = features.get("update", {})
    rows = [
        ("Version", f"{__version__} ({'exe' if FROZEN else 'Quellcode'})"),
        ("Windows", platform.platform()),
        ("Python", sys.version.split()[0]),
        ("League-Client", snapshot.get("connection", {}).get("status", "?")),
        ("Phase", f"{flow.get('phase', '?')} {flow.get('queue_name', '')}".strip()),
        ("Ports", f"HTTP {config.server.port}, HTTPS {config.push.https_port or 'aus'}"),
        ("Push", f"Browser {'an' if config.push.enabled else 'aus'}, ntfy {'an' if config.ntfy.enabled else 'aus'}"),
        ("Auto-Accept", "an" if config.ready_check.auto_accept else "aus"),
        ("Auto-Update", "an" if config.update.auto_install else "aus"),
    ]
    if update.get("available"):
        rows.append(("Neue Version", update["available"]))
    if device:
        rows.append(("Gerät", device[:300]))
    return rows


def build_report(
    description: str,
    config: Config,
    snapshot: dict[str, Any],
    log_path: Path,
    device: str = "",
    now: datetime | None = None,
) -> str:
    now = now or datetime.now()
    info = "\n".join(f"{key + ':':<14} {value}" for key, value in system_info(config, snapshot, device))
    text = (
        f"LoLQPop – Problembericht vom {now:%Y-%m-%d %H:%M}\n"
        f"{'=' * 50}\n\n"
        f"Beschreibung:\n{description.strip()[:MAX_DESCRIPTION] or '(keine)'}\n\n"
        f"System:\n{info}\n\n"
        f"Log (letzte {LOG_LINES} Zeilen, Geheimnisse und Adressen entfernt):\n{'-' * 50}\n"
        f"{tail(log_path)}"
    )
    return sanitize(text, config_secrets(config))


def report_name(now: datetime | None = None) -> str:
    return f"LoLQPop-Bericht-{(now or datetime.now()):%Y%m%d-%H%M%S}.txt"


def save_report(text: str, folder: Path, name: str, keep: int = KEEP_REPORTS) -> Path:
    """Write the report and remove the oldest ones beyond `keep` (only our own files)."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    old = sorted(folder.glob("LoLQPop-Bericht-*.txt"))[:-keep]
    for file in old:
        file.unlink(missing_ok=True)
    return path


def issue_url(description: str, snapshot: dict[str, Any], config: Config) -> str:
    """GitHub "new issue" link with the description and version; the log goes in as attachment."""
    flow = snapshot.get("features", {}).get("gameflow", {})
    title = description.strip().splitlines()[0][:80] if description.strip() else "Problem"
    body = (
        f"**Was ist passiert?**\n{description.strip()[:1500]}\n\n"
        f"**Version:** {__version__} · **Windows:** {platform.release()} · **Phase:** {flow.get('phase', '?')}\n\n"
        "_Bitte die Berichtsdatei (LoLQPop-Bericht-….txt) hier per Drag & Drop anhängen._\n"
    )
    return f"{ISSUE_URL}?{urlencode({'title': sanitize(title, config_secrets(config)), 'body': sanitize(body, config_secrets(config))})}"

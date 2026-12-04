"""Updates of LoLQPop.exe from the GitHub releases of the project.

Each release contains LoLQPop.exe and LoLQPop.exe.sha256. The new exe is
downloaded next to the running one, checked against the checksum and swapped
in: Windows allows renaming a running exe, so the old one becomes
LoLQPop.old.exe and is removed on the next start.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import __version__

log = logging.getLogger(__name__)

REPO = "ChrisCermann/LoLQPop"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
# Downloads are only accepted from this repository's releases
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
EXE_NAME = "LoLQPop.exe"
CHECKSUM_NAME = EXE_NAME + ".sha256"
USER_AGENT = f"LoLQPop/{__version__}"
TIMEOUT = 30

Fetch = Callable[[str], bytes]


class UpdateError(Exception):
    """Update failed, message is meant for the user."""


@dataclass(frozen=True)
class Release:
    version: str
    exe_url: str
    checksum_url: str
    page_url: str


def parse_version(text: str) -> tuple[int, ...] | None:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(int(p) for p in match.groups()) if match else None


def is_newer(latest: str, current: str) -> bool:
    new, old = parse_version(latest), parse_version(current)
    return bool(new and old and new > old)


def parse_release(data: object) -> Release | None:
    """Release from the GitHub API answer, if it has both files we need."""
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name")
    if not isinstance(tag, str) or parse_version(tag) is None:
        return None
    urls = {}
    for asset in data.get("assets") or []:
        if isinstance(asset, dict) and asset.get("name") in (EXE_NAME, CHECKSUM_NAME):
            url = asset.get("browser_download_url")
            if isinstance(url, str) and url.startswith(DOWNLOAD_PREFIX):
                urls[asset["name"]] = url
    if len(urls) != 2:
        return None
    return Release(tag.lstrip("v"), urls[EXE_NAME], urls[CHECKSUM_NAME], str(data.get("html_url") or ""))


def http_get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/octet-stream, application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def parse_checksum(text: str) -> str:
    """First word of a "sha256sum" line, e.g. "ab12…  LoLQPop.exe"."""
    words = text.strip().split()
    digest = words[0].lower() if words else ""
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise UpdateError("Die Prüfsumme des Updates ist ungültig.")
    return digest


class Updater:
    def __init__(self, exe_path: Path, current_version: str = __version__, fetch: Fetch = http_get) -> None:
        self.exe_path = exe_path
        self.current_version = current_version
        self._fetch = fetch

    @property
    def new_path(self) -> Path:
        return self.exe_path.with_name("LoLQPop.update.exe")

    @property
    def old_path(self) -> Path:
        return self.exe_path.with_name("LoLQPop.old.exe")

    def check(self) -> Release | None:
        """The latest release if it is newer than this version."""
        try:
            data = json.loads(self._fetch(LATEST_URL))
        except Exception as exc:  # network errors, rate limit, bad JSON
            raise UpdateError(f"Update-Prüfung fehlgeschlagen: {exc}") from exc
        release = parse_release(data)
        if release is None:
            log.info("Update check: no usable release found")
            return None
        newer = is_newer(release.version, self.current_version)
        log.info("Update check: latest %s, running %s", release.version, self.current_version)
        return release if newer else None

    def download(self, release: Release) -> Path:
        """Download the new exe and verify its checksum."""
        try:
            expected = parse_checksum(self._fetch(release.checksum_url).decode("ascii", "replace"))
            content = self._fetch(release.exe_url)
        except UpdateError:
            raise
        except Exception as exc:
            raise UpdateError(f"Download fehlgeschlagen: {exc}") from exc
        if hashlib.sha256(content).hexdigest() != expected:
            raise UpdateError("Die heruntergeladene Datei stimmt nicht mit der Prüfsumme überein.")
        self.new_path.write_bytes(content)
        return self.new_path

    def install(self, new_file: Path) -> None:
        """Swap the exe files. The caller restarts the app afterwards."""
        self.old_path.unlink(missing_ok=True)  # left over from an earlier update
        self.exe_path.rename(self.old_path)
        try:
            new_file.rename(self.exe_path)
        except OSError:
            self.old_path.rename(self.exe_path)  # put the old one back
            raise
        log.info("Installed version from %s", new_file.name)

    def cleanup(self) -> None:
        """Remove leftovers of an earlier update (the old exe is free after a restart)."""
        for path in (self.old_path, self.new_path):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.debug("Could not remove %s: %s", path, exc)

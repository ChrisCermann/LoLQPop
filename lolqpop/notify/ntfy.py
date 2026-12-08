"""Push notifications via ntfy.sh (or a self-hosted ntfy server)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol

import aiohttp

from ..config import NtfyConfig
from .tls import client_ssl_context

log = logging.getLogger(__name__)


class Notifier(Protocol):
    async def ready_check(self, auto_accept: bool) -> None: ...

    async def lobby_join(self, name: str, members: int, size: int) -> None: ...

    async def lobby_invite(self, name: str, queue: str) -> None: ...

    async def game_result(self, text: tuple[str, str]) -> None: ...

    async def swap_request(self, text: str) -> None: ...


class EventNotifier:
    """Texts of the notifications; subclasses only implement send()."""

    async def send(self, title: str, message: str, priority: int = 3, tags: list[str] | None = None) -> bool:
        raise NotImplementedError

    async def ready_check(self, auto_accept: bool) -> None:
        if auto_accept:
            await self.send("Match gefunden", "Wird automatisch angenommen.", priority=3, tags=["video_game"])
        else:
            await self.send(
                "Match gefunden!",
                "Jetzt annehmen – du hast etwa 10 Sekunden.",
                priority=5,
                tags=["rotating_light", "video_game"],
            )

    async def lobby_join(self, name: str, members: int, size: int) -> None:
        count = f" ({members}/{size})" if size else ""
        await self.send("Lobby", f"{name} ist deiner Lobby beigetreten{count}.", priority=3, tags=["wave"])

    async def lobby_invite(self, name: str, queue: str) -> None:
        mode = f" zu {queue}" if queue else ""
        await self.send("Einladung", f"{name} lädt dich{mode} ein. In der App annehmen oder ablehnen.", priority=4, tags=["envelope"])

    async def swap_request(self, text: str) -> None:
        await self.send("Tauschanfrage", text + " In der App annehmen oder ablehnen.", priority=4, tags=["arrows_counterclockwise"])

    async def game_result(self, text: tuple[str, str]) -> None:
        title, message = text
        tags = ["trophy"] if title.startswith("Sieg") else ["video_game"]
        await self.send(title, message, priority=3, tags=tags)


class MultiNotifier:
    """Sends every notification through several channels (ntfy and web push)."""

    def __init__(self, *notifiers: Any) -> None:
        self.notifiers = notifiers

    def get(self, cls: type) -> Any:
        return next((n for n in self.notifiers if isinstance(n, cls)), None)

    async def _all(self, method: str, *args: Any) -> None:
        results = await asyncio.gather(*(getattr(n, method)(*args) for n in self.notifiers), return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                log.warning("Notification failed: %s", result)

    async def ready_check(self, auto_accept: bool) -> None:
        await self._all("ready_check", auto_accept)

    async def lobby_join(self, name: str, members: int, size: int) -> None:
        await self._all("lobby_join", name, members, size)

    async def lobby_invite(self, name: str, queue: str) -> None:
        await self._all("lobby_invite", name, queue)

    async def swap_request(self, text: str) -> None:
        await self._all("swap_request", text)

    async def game_result(self, text: tuple[str, str]) -> None:
        await self._all("game_result", text)


class NtfyNotifier(EventNotifier):
    def __init__(self, config: NtfyConfig, click_url: str) -> None:
        self._config = config
        # Deliberately without the access token: ntfy topics are readable by anyone who knows them
        self._click_url = click_url

    def build_payload(self, title: str, message: str, priority: int, tags: list[str]) -> dict[str, Any]:
        return {
            "topic": self._config.topic,
            "title": title,
            "message": message,
            "priority": priority,
            "tags": tags,
            "click": self._click_url,
            "actions": [{"action": "view", "label": "App öffnen", "url": self._click_url, "clear": True}],
        }

    async def send(self, title: str, message: str, priority: int = 3, tags: list[str] | None = None) -> bool:
        if not self._config.enabled or not self._config.topic:
            return False
        # JSON publishing to the server root supports umlauts, headers would not
        payload = self.build_payload(title, message, priority, tags or [])
        try:
            async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=client_ssl_context())) as session:
                async with session.post(
                    self._config.server.rstrip("/"), json=payload, timeout=aiohttp.ClientTimeout(total=10)
                ) as resp:
                    if resp.status >= 400:
                        log.warning("ntfy answered HTTP %s: %s", resp.status, await resp.text())
                        return False
            return True
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            log.warning("ntfy push failed: %s", exc)
            return False

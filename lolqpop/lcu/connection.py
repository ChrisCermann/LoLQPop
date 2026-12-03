"""Connection to the League client: REST requests and the event WebSocket.

The connection waits for the client, connects, and reconnects after a
client restart (port and password change on every start).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from collections.abc import Awaitable, Callable
from enum import Enum
from typing import Any, Protocol

import aiohttp

from .discovery import Credentials, find_credentials
from .events import EventBus, parse_wamp_message, subscribe_message

log = logging.getLogger(__name__)

# Endpoint that answers as soon as the client's API is usable
READY_PROBE = "/lol-gameflow/v1/gameflow-phase"


class LcuError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class LcuNotConnectedError(LcuError):
    def __init__(self) -> None:
        super().__init__("Der League-Client ist nicht verbunden.")


class ConnectionStatus(str, Enum):
    WAITING = "waiting"  # client not running
    CONNECTING = "connecting"  # client found, API not ready yet
    CONNECTED = "connected"


class LcuApi(Protocol):
    """What features need from the connection (easy to fake in tests)."""

    status: ConnectionStatus

    async def request(self, method: str, path: str, body: Any = None) -> Any: ...

    async def get_bytes(self, path: str) -> tuple[bytes, str]: ...


StatusListener = Callable[[ConnectionStatus], Awaitable[None]]
CredentialFinder = Callable[[str], Credentials | None]


class LcuConnection:
    def __init__(
        self,
        lockfile_path: str,
        bus: EventBus,
        finder: CredentialFinder = find_credentials,
        retry_interval: float = 2.0,
        ready_timeout: float = 60.0,
    ) -> None:
        self._lockfile_path = lockfile_path
        self._bus = bus
        self._finder = finder
        self._retry_interval = retry_interval
        self._ready_timeout = ready_timeout
        self._session: aiohttp.ClientSession | None = None
        self._creds: Credentials | None = None
        self._listeners: list[StatusListener] = []
        self.status = ConnectionStatus.WAITING

    def add_status_listener(self, listener: StatusListener) -> None:
        self._listeners.append(listener)

    async def _set_status(self, status: ConnectionStatus) -> None:
        if status == self.status:
            return
        self.status = status
        log.info("LCU status: %s", status.value)
        for listener in self._listeners:
            try:
                await listener(status)
            except Exception:
                log.exception("Status listener failed")

    async def run(self) -> None:
        """Run forever: wait for the client, connect, reconnect on loss."""
        while True:
            creds = await asyncio.to_thread(self._finder, self._lockfile_path)
            if creds is None:
                await self._set_status(ConnectionStatus.WAITING)
                await asyncio.sleep(self._retry_interval)
                continue

            await self._set_status(ConnectionStatus.CONNECTING)
            try:
                await self._connect_and_listen(creds)
                log.info("LCU WebSocket closed")
            except (aiohttp.ClientError, OSError, asyncio.TimeoutError) as exc:
                log.warning("LCU connection failed: %s", exc)
            finally:
                await self._close_session()
            await self._set_status(ConnectionStatus.WAITING)
            await asyncio.sleep(self._retry_interval)

    async def _close_session(self) -> None:
        session, self._session, self._creds = self._session, None, None
        if session is not None:
            await session.close()

    async def _connect_and_listen(self, creds: Credentials) -> None:
        token = base64.b64encode(f"riot:{creds.password}".encode()).decode()
        headers = {"Authorization": f"Basic {token}"}
        self._session, self._creds = aiohttp.ClientSession(headers=headers), creds

        await self._wait_until_ready()
        # Separate session for the socket: the client answers 404 when the upgrade
        # comes over a reused keep-alive connection. It also requires the "wamp" subprotocol.
        async with aiohttp.ClientSession(headers=headers) as ws_session:
            async with ws_session.ws_connect(creds.ws_url, ssl=False, protocols=("wamp",)) as ws:
                await ws.send_json(subscribe_message())
                await self._set_status(ConnectionStatus.CONNECTED)
                async for msg in ws:
                    if msg.type == aiohttp.WSMsgType.TEXT:
                        event = parse_wamp_message(msg.data)
                        if event is not None:
                            await self._bus.publish(event)
                    elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED):
                        break

    async def _wait_until_ready(self) -> None:
        """The client opens its port before the API is usable, so probe first."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._ready_timeout
        while True:
            try:
                await self._raw_request("GET", READY_PROBE)
                return
            except LcuError as exc:
                if loop.time() > deadline:
                    raise asyncio.TimeoutError("LCU API not ready") from exc
            await asyncio.sleep(1.0)

    async def _raw_request(self, method: str, path: str, body: Any = None) -> Any:
        if self._session is None or self._creds is None:
            raise LcuNotConnectedError()
        try:
            async with self._session.request(
                method,
                self._creds.base_url + path,
                json=body,
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                text = await resp.text()
                data: Any = None
                if text:
                    try:
                        data = json.loads(text)
                    except ValueError:
                        data = text
                if resp.status >= 400:
                    message = data.get("message") if isinstance(data, dict) else None
                    raise LcuError(message or f"HTTP {resp.status}", resp.status)
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise LcuError(f"Keine Antwort vom Client ({type(exc).__name__})") from exc

    async def request(self, method: str, path: str, body: Any = None) -> Any:
        if self.status != ConnectionStatus.CONNECTED:
            raise LcuNotConnectedError()
        return await self._raw_request(method, path, body)

    async def get_bytes(self, path: str) -> tuple[bytes, str]:
        """Fetch a binary asset (icons). Returns (content, content type)."""
        if self.status != ConnectionStatus.CONNECTED or self._session is None or self._creds is None:
            raise LcuNotConnectedError()
        try:
            async with self._session.get(
                self._creds.base_url + path, ssl=False, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status >= 400:
                    raise LcuError(f"HTTP {resp.status}", resp.status)
                return await resp.read(), resp.content_type
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise LcuError(f"Keine Antwort vom Client ({type(exc).__name__})") from exc

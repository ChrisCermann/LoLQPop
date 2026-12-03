"""Pushes state snapshots to all connected browsers."""

from __future__ import annotations

import asyncio
import json
import logging

from fastapi import WebSocket

from ..controller import Controller

log = logging.getLogger(__name__)

# Events often come in bursts; coalesce them into one message
BROADCAST_DELAY = 0.05


class Hub:
    def __init__(self, controller: Controller) -> None:
        self._controller = controller
        self._clients: set[WebSocket] = set()
        self._scheduled = False
        controller.add_change_listener(self.schedule_broadcast)

    def state_message(self) -> str:
        return json.dumps({"type": "state", **self._controller.snapshot()})

    async def add(self, ws: WebSocket) -> None:
        self._clients.add(ws)
        await ws.send_text(self.state_message())

    def remove(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    def schedule_broadcast(self) -> None:
        if self._scheduled or not self._clients:
            return
        self._scheduled = True
        loop = asyncio.get_running_loop()
        loop.call_later(BROADCAST_DELAY, lambda: loop.create_task(self._broadcast()))

    async def _broadcast(self) -> None:
        self._scheduled = False
        message = self.state_message()
        for ws in list(self._clients):
            try:
                await ws.send_text(message)
            except Exception:
                self.remove(ws)

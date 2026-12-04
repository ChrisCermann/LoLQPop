"""Overall client state: lobby, queue, champ select, in game."""

from __future__ import annotations

import time
from typing import Any

from ..lcu import LcuError, LcuEvent
from .base import Feature

PHASE_URI = "/lol-gameflow/v1/gameflow-phase"
SESSION_URI = "/lol-gameflow/v1/session"
SEARCH_URI = "/lol-matchmaking/v1/search"


class GameflowFeature(Feature):
    name = "gameflow"
    subscriptions = (PHASE_URI, SESSION_URI, SEARCH_URI)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.phase = "None"
        self.game_mode = ""
        self.queue_name = ""
        self.map_id = 0
        self.game_id = 0
        self._search: dict[str, Any] | None = None
        self._search_received = 0.0

    async def on_connect(self) -> None:
        try:
            self.phase = await self.ctx.lcu.request("GET", PHASE_URI) or "None"
        except LcuError:
            self.phase = "None"
        try:
            self._apply_session(await self.ctx.lcu.request("GET", SESSION_URI))
        except LcuError:
            self._apply_session(None)
        self.ctx.changed()

    async def on_disconnect(self) -> None:
        self.phase, self._search = "None", None
        self._apply_session(None)
        self.ctx.changed()

    async def on_event(self, event: LcuEvent) -> None:
        deleted = event.event_type == "Delete"
        if event.uri == PHASE_URI:
            self.phase = "None" if deleted or not isinstance(event.data, str) else event.data
        elif event.uri == SESSION_URI:
            self._apply_session(None if deleted else event.data)
        elif event.uri == SEARCH_URI:
            self._search = None if deleted or not isinstance(event.data, dict) else event.data
            self._search_received = time.monotonic()
        else:
            return
        self.ctx.changed()

    def _apply_session(self, session: Any) -> None:
        queue = {}
        if isinstance(session, dict):
            queue = (session.get("gameData") or {}).get("queue") or {}
            self.game_mode = queue.get("gameMode") or (session.get("map") or {}).get("gameMode") or ""
            self.map_id = (session.get("map") or {}).get("id") or queue.get("mapId") or 0
            self.game_id = (session.get("gameData") or {}).get("gameId") or 0
        else:
            self.game_mode = ""
            self.map_id = 0
            self.game_id = 0
        self.queue_name = queue.get("description") or queue.get("shortName") or ""

    def state(self) -> dict[str, Any]:
        search = None
        if self._search and self._search.get("searchState") == "Searching" and self.phase == "Matchmaking":
            elapsed = time.monotonic() - self._search_received
            search = {
                "time_in_queue": float(self._search.get("timeInQueue") or 0) + elapsed,
                "estimated": float(self._search.get("estimatedQueueTime") or 0),
            }
        return {"phase": self.phase, "game_mode": self.game_mode, "queue_name": self.queue_name, "search": search}

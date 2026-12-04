"""Ready check: push notification, accept/decline, optional auto-accept."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from ..lcu import LcuError, LcuEvent
from ..config import save_setting
from .base import ActionError, Feature

log = logging.getLogger(__name__)

READY_CHECK_URI = "/lol-matchmaking/v1/ready-check"
ACCEPT_URI = READY_CHECK_URI + "/accept"
DECLINE_URI = READY_CHECK_URI + "/decline"
# The client's "timer" counts up from 0; the check expires after about 12 seconds.
READY_CHECK_DURATION = 12.0


class ReadyCheckFeature(Feature):
    name = "ready_check"
    subscriptions = (READY_CHECK_URI,)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._data: dict[str, Any] | None = None
        self._received_at = 0.0
        self._active = False
        self._auto_task: asyncio.Task[Any] | None = None

    async def on_connect(self) -> None:
        try:
            data = await self.ctx.lcu.request("GET", READY_CHECK_URI)
        except LcuError:
            data = None  # 404 outside of matchmaking
        self._update(data)

    async def on_disconnect(self) -> None:
        self._update(None)

    async def on_event(self, event: LcuEvent) -> None:
        if event.uri == READY_CHECK_URI:
            self._update(None if event.event_type == "Delete" else event.data)

    def _update(self, data: Any) -> None:
        self._data = data if isinstance(data, dict) else None
        self._received_at = time.monotonic()
        in_progress = self._data is not None and self._data.get("state") == "InProgress"

        if in_progress and not self._active:
            self._active = True
            self._on_new_ready_check()
        elif not in_progress and self._active:
            self._active = False
            if self._auto_task is not None:
                self._auto_task.cancel()
                self._auto_task = None
        self.ctx.changed()

    def _on_new_ready_check(self) -> None:
        cfg = self.ctx.config.ready_check
        log.info("Ready check started (auto accept: %s)", cfg.auto_accept)
        self.spawn(self.ctx.notifier.ready_check(auto_accept=cfg.auto_accept))
        if cfg.auto_accept:
            self._auto_task = self.spawn(self._auto_accept(cfg.auto_accept_delay))

    async def _auto_accept(self, delay: float) -> None:
        await asyncio.sleep(delay)
        if not self._active or not self._data or self._data.get("playerResponse") != "None":
            return  # already answered, e.g. declined from the phone
        try:
            await self.ctx.lcu.request("POST", ACCEPT_URI)
            log.info("Ready check accepted automatically")
        except LcuError as exc:
            log.warning("Auto accept failed: %s", exc.message)

    @property
    def remaining(self) -> float:
        if not self._data:
            return 0.0
        timer = float(self._data.get("timer") or 0)
        return max(0.0, READY_CHECK_DURATION - timer - (time.monotonic() - self._received_at))

    def state(self) -> dict[str, Any]:
        if not self._data:
            return {"active": False, "auto_accept": self.ctx.config.ready_check.auto_accept}
        return {
            "active": self._active,
            "state": self._data.get("state"),
            "player_response": self._data.get("playerResponse"),
            "remaining": round(self.remaining, 2),
            "duration": READY_CHECK_DURATION,
            "auto_accept": self.ctx.config.ready_check.auto_accept,
        }

    async def action_set_auto_accept(self, payload: dict[str, Any]) -> None:
        """Switch auto accept on/off (phone or tray) and keep it in config.toml."""
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            raise ActionError("Ungültiger Wert für Auto-Accept.")
        cfg = self.ctx.config.ready_check
        cfg.auto_accept = enabled
        log.info("Auto accept switched %s", "on" if enabled else "off")
        path = self.ctx.config.path
        if path is not None:
            try:
                await asyncio.to_thread(save_setting, path, "ready_check", "auto_accept", enabled)
            except OSError as exc:
                log.warning("Could not save auto accept: %s", exc)
                raise ActionError("Auto-Accept ist geändert, konnte aber nicht gespeichert werden.") from exc
        if not enabled and self._auto_task is not None:
            self._auto_task.cancel()
            self._auto_task = None
        elif enabled and self._active and self._auto_task is None:
            # switched on during a ready check: accept this one too
            self._auto_task = self.spawn(self._auto_accept(cfg.auto_accept_delay))
        self.ctx.changed()

    async def action_accept(self, payload: dict[str, Any]) -> None:
        await self.ctx.lcu.request("POST", ACCEPT_URI)

    async def action_decline(self, payload: dict[str, Any]) -> None:
        await self.ctx.lcu.request("POST", DECLINE_URI)

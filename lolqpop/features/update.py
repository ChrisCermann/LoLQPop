"""Update settings for the web app: automatic install on/off, and what the tray's updater found.

The tray (background mode) owns the actual updater; it reports a found version
and whether it is waiting for the match to end through set_status().
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..config import save_setting
from .base import ActionError, Feature

log = logging.getLogger(__name__)


class UpdateFeature(Feature):
    name = "update"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.supported = False  # True only for the exe in background mode
        self.available = ""  # newer version found on GitHub
        self.waiting = False  # automatic install waits for the match to end

    def state(self) -> dict[str, Any]:
        return {
            "supported": self.supported,
            "auto_install": self.ctx.config.update.auto_install,
            "available": self.available,
            "waiting": self.waiting,
        }

    def set_status(self, available: str, waiting: bool) -> None:
        """Called on the event loop (the tray uses Controller.call_threadsafe)."""
        if (available, waiting) != (self.available, self.waiting):
            self.available, self.waiting = available, waiting
            self.ctx.changed()

    async def action_set_auto_install(self, payload: dict[str, Any]) -> None:
        """Switch automatic updates on/off (phone or tray) and keep it in config.toml."""
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            raise ActionError("Ungültiger Wert für automatische Updates.")
        self.ctx.config.update.auto_install = enabled
        log.info("Automatic updates switched %s", "on" if enabled else "off")
        path = self.ctx.config.path
        if path is not None:
            try:
                await asyncio.to_thread(save_setting, path, "update", "auto_install", enabled)
            except OSError as exc:
                log.warning("Could not save automatic updates: %s", exc)
                raise ActionError("Die Einstellung ist geändert, konnte aber nicht gespeichert werden.") from exc
        self.ctx.changed()

"""Wires the LCU connection, the event bus and the features together."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from . import __version__
from .config import Config
from .features.base import ActionError, Feature, FeatureContext
from .game_data import GameData
from .lcu import ConnectionStatus, EventBus, LcuError, LcuNotConnectedError
from .lcu.connection import LcuConnection
from .notify import Notifier

log = logging.getLogger(__name__)

STATUS_MESSAGES = {
    ConnectionStatus.WAITING: "Warte auf den League-Client …",
    ConnectionStatus.CONNECTING: "League-Client gefunden, verbinde …",
    ConnectionStatus.CONNECTED: "Verbunden",
}


class Controller:
    def __init__(self, config: Config, lcu: Any, bus: EventBus, notifier: Notifier) -> None:
        self.config = config
        self.lcu = lcu
        self.bus = bus
        self.notifier = notifier
        self.game_data = GameData()
        self.features: dict[str, Feature] = {}
        self._change_listeners: list[Callable[[], None]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self.context = FeatureContext(
            lcu=lcu,
            config=config,
            notifier=notifier,
            game_data=self.game_data,
            changed=self.notify_changed,
            get_feature=self.features.get,
            snapshot=self.snapshot,
        )

    def add_feature(self, feature_cls: type[Feature]) -> Feature:
        feature = feature_cls(self.context)
        self.features[feature.name] = feature
        for uri in feature.subscriptions:
            self.bus.subscribe(uri, feature.on_event)
        return feature

    def add_change_listener(self, listener: Callable[[], None]) -> None:
        self._change_listeners.append(listener)

    def notify_changed(self) -> None:
        for listener in self._change_listeners:
            listener()

    async def on_status(self, status: ConnectionStatus) -> None:
        if status == ConnectionStatus.CONNECTED:
            await self.game_data.load(self.lcu)
            for feature in self.features.values():
                try:
                    await feature.on_connect()
                except Exception:
                    log.exception("on_connect failed for %s", feature.name)
        else:
            for feature in self.features.values():
                try:
                    await feature.on_disconnect()
                except Exception:
                    log.exception("on_disconnect failed for %s", feature.name)
        self.notify_changed()

    def run_action_threadsafe(self, feature: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Run an action from another thread (tray menu) on the server's event loop."""
        if self._loop is None:
            return {"ok": False, "error": "Server läuft noch nicht."}
        future = asyncio.run_coroutine_threadsafe(self.run_action(feature, action, payload), self._loop)
        return future.result(timeout=10)

    def call_threadsafe(self, func: Callable[[], None]) -> None:
        """Run func on the server's event loop (from the tray thread); dropped before the server runs."""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(func)

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        if isinstance(self.lcu, LcuConnection):
            self.lcu.add_status_listener(self.on_status)
            await self.lcu.run()

    def snapshot(self) -> dict[str, Any]:
        status = self.lcu.status
        return {
            "version": __version__,  # the web app reloads itself when this changes
            "connection": {"status": status.value, "message": STATUS_MESSAGES[status]},
            "game_data_version": self.game_data.version,
            "features": {name: feature.state() for name, feature in self.features.items()},
        }

    async def run_action(self, feature_name: str, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Execute an action from the web app and return {"ok": ..., "error": ...}."""
        feature = self.features.get(feature_name)
        if feature is None:
            return {"ok": False, "error": f"Unbekannte Funktion: {feature_name}"}
        try:
            data = await feature.handle_action(action, payload)
            return {"ok": True} if data is None else {"ok": True, "data": data}
        except ActionError as exc:
            log.info("Action %s.%s rejected: %s", feature_name, action, exc)
            return {"ok": False, "error": str(exc)}
        except LcuNotConnectedError as exc:
            return {"ok": False, "error": exc.message}
        except LcuError as exc:
            log.warning("Action %s.%s failed: %s (HTTP %s)", feature_name, action, exc.message, exc.status)
            return {"ok": False, "error": f"Aktion fehlgeschlagen: {exc.message}"}
        except Exception:
            log.exception("Action %s.%s failed", feature_name, action)
            return {"ok": False, "error": "Unerwarteter Fehler, siehe Konsole am PC."}

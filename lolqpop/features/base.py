"""Base class for features (ready check, champ select, later runes, skins, ...).

A feature subscribes to LCU event URIs, keeps its own state, exposes a
JSON-serializable snapshot via state() and handles actions from the web app
through methods named action_<name>(payload).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..config import Config
    from ..game_data import GameData
    from ..lcu import LcuApi, LcuEvent
    from ..notify import Notifier

log = logging.getLogger(__name__)


class ActionError(Exception):
    """An action failed with a message meant for the user."""


@dataclass
class FeatureContext:
    lcu: LcuApi
    config: Config
    notifier: Notifier
    game_data: GameData
    changed: Callable[[], None]  # call after state() would return something new
    get_feature: Callable[[str], Feature | None]
    snapshot: Callable[[], dict[str, Any]]  # everything the web app sees (for problem reports)


class Feature:
    name: str = ""
    # LCU URIs (and their children) this feature wants events for
    subscriptions: tuple[str, ...] = ()

    def __init__(self, ctx: FeatureContext) -> None:
        self.ctx = ctx
        self._tasks: set[asyncio.Task[Any]] = set()

    async def on_connect(self) -> None:
        """Client connected: load the initial state."""

    async def on_disconnect(self) -> None:
        """Client gone: reset state."""

    async def on_event(self, event: LcuEvent) -> None:
        """An event for one of the subscribed URIs."""

    def state(self) -> dict[str, Any]:
        return {}

    async def handle_action(self, action: str, payload: dict[str, Any]) -> Any:
        """Run action_<name>(payload). A returned value is sent back to the browser as "data"."""
        handler = getattr(self, f"action_{action}", None)
        if handler is None:
            raise ActionError(f"Unbekannte Aktion: {action}")
        return await handler(payload)

    def spawn(self, coro: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        """Run a background task and keep a reference so it is not garbage collected."""
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("Background task of %s failed", self.name, exc_info=task.exception())


def int_arg(payload: dict[str, Any], key: str) -> int:
    value = payload.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ActionError(f"Ungültiger Wert für {key}.")
    return value

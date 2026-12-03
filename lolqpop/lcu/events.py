"""LCU WebSocket (WAMP) events and a small event bus."""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

WAMP_SUBSCRIBE = 5
WAMP_EVENT = 8
JSON_API_EVENT = "OnJsonApiEvent"


@dataclass(frozen=True)
class LcuEvent:
    uri: str
    event_type: str  # "Create", "Update" or "Delete"
    data: Any


EventHandler = Callable[[LcuEvent], Awaitable[None]]


def subscribe_message() -> list[Any]:
    return [WAMP_SUBSCRIBE, JSON_API_EVENT]


def parse_wamp_message(raw: str) -> LcuEvent | None:
    """Turn '[8, "OnJsonApiEvent", {...}]' into an LcuEvent, ignore everything else."""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not (isinstance(msg, list) and len(msg) >= 3 and msg[0] == WAMP_EVENT and msg[1] == JSON_API_EVENT):
        return None
    payload = msg[2]
    if not isinstance(payload, dict) or not isinstance(payload.get("uri"), str):
        return None
    return LcuEvent(uri=payload["uri"], event_type=str(payload.get("eventType", "")), data=payload.get("data"))


def uri_matches(prefix: str, uri: str) -> bool:
    prefix = prefix.rstrip("/")
    return uri == prefix or uri.startswith(prefix + "/")


class EventBus:
    """Routes events to handlers subscribed to a URI or one of its parents."""

    def __init__(self) -> None:
        self._handlers: list[tuple[str, EventHandler]] = []

    def subscribe(self, prefix: str, handler: EventHandler) -> None:
        self._handlers.append((prefix, handler))

    async def publish(self, event: LcuEvent) -> None:
        for prefix, handler in self._handlers:
            if uri_matches(prefix, event.uri):
                try:
                    await handler(event)
                except Exception:
                    # one broken handler must not stop the event stream
                    log.exception("Event handler failed for %s", event.uri)

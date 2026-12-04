"""Browser push from the app: subscribe this phone, unsubscribe, send a test.

Not an LCU feature: it only manages the web push subscriptions. The phone can
subscribe only on the HTTPS address of the app (browsers require it).
"""

from __future__ import annotations

import logging
from typing import Any

from ..notify import MultiNotifier, WebPushNotifier
from .base import ActionError, Feature

log = logging.getLogger(__name__)


class PushFeature(Feature):
    name = "push"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        # set when the HTTPS server is running (address the phone has to open)
        self.https_url = ""

    def _notifier(self) -> WebPushNotifier | None:
        notifier = self.ctx.notifier
        if isinstance(notifier, WebPushNotifier):
            return notifier
        return notifier.get(WebPushNotifier) if isinstance(notifier, MultiNotifier) else None

    def state(self) -> dict[str, Any]:
        notifier = self._notifier()
        if notifier is None:
            return {"available": False, "https_url": "", "public_key": "", "devices": 0, "enabled": False}
        return {
            "available": bool(self.https_url),
            "https_url": self.https_url,
            "public_key": notifier.push.public_key,
            "devices": notifier.push.count,
            "enabled": notifier.enabled,
        }

    def _require(self) -> WebPushNotifier:
        notifier = self._notifier()
        if notifier is None:
            raise ActionError("Push ist auf dem PC nicht verfügbar.")
        return notifier

    async def action_subscribe(self, payload: dict[str, Any]) -> None:
        if not self._require().push.subscribe(payload.get("subscription")):
            raise ActionError("Ungültiges Push-Abo.")
        self.ctx.changed()

    async def action_unsubscribe(self, payload: dict[str, Any]) -> None:
        endpoint = payload.get("endpoint")
        if isinstance(endpoint, str):
            self._require().push.unsubscribe(endpoint)
        self.ctx.changed()

    async def action_status(self, payload: dict[str, Any]) -> bool:
        """Is this phone's subscription (endpoint) known on the PC?"""
        endpoint = payload.get("endpoint")
        return isinstance(endpoint, str) and self._require().push.has(endpoint)

    async def action_test(self, payload: dict[str, Any]) -> int:
        sent = await self._require().push.send("LoLQPop", "Test: Benachrichtigungen funktionieren 🎉", urgent=True, tag="test")
        if sent == 0:
            raise ActionError("Die Test-Nachricht ging an kein Gerät raus (Details im Log).")
        return sent

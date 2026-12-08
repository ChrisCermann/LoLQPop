"""Test doubles: a fake LCU with canned responses and a recording notifier."""

from __future__ import annotations

from typing import Any

from lolqpop.config import Config
from lolqpop.controller import Controller
from lolqpop.lcu import ConnectionStatus, EventBus, LcuError, LcuEvent


class FakeLcu:
    def __init__(self) -> None:
        self.status = ConnectionStatus.CONNECTED
        self.responses: dict[tuple[str, str], Any] = {}
        self.errors: dict[tuple[str, str], LcuError] = {}
        self.calls: list[tuple[str, str, Any]] = []

    def on(self, method: str, path: str, response: Any = None) -> None:
        self.responses[(method, path)] = response

    def fail(self, method: str, path: str, message: str = "Not found", status: int = 404) -> None:
        self.errors[(method, path)] = LcuError(message, status)

    async def request(self, method: str, path: str, body: Any = None) -> Any:
        self.calls.append((method, path, body))
        key = (method, path)
        if key in self.errors:
            raise self.errors[key]
        if key in self.responses:
            response = self.responses[key]
            # callables simulate a client whose answer depends on earlier calls
            return response(body) if callable(response) else response
        if method == "GET":
            raise LcuError("No active delegate", 404)
        return None

    async def get_bytes(self, path: str) -> tuple[bytes, str]:
        return b"\x89PNG", "image/png"

    def calls_to(self, method: str, path: str) -> list[Any]:
        return [body for m, p, body in self.calls if m == method and p == path]


class FakeNotifier:
    def __init__(self) -> None:
        self.ready_checks: list[bool] = []
        self.lobby_joins: list[tuple[str, int, int]] = []
        self.lobby_invites: list[tuple[str, str]] = []
        self.game_results: list[tuple[str, str]] = []
        self.swap_requests: list[str] = []

    async def ready_check(self, auto_accept: bool) -> None:
        self.ready_checks.append(auto_accept)

    async def lobby_join(self, name: str, members: int, size: int) -> None:
        self.lobby_joins.append((name, members, size))

    async def lobby_invite(self, name: str, queue: str) -> None:
        self.lobby_invites.append((name, queue))

    async def game_result(self, text: tuple[str, str]) -> None:
        self.game_results.append(text)

    async def swap_request(self, text: str) -> None:
        self.swap_requests.append(text)


def make_controller(config: Config | None = None, feature_classes=None) -> tuple[Controller, FakeLcu, FakeNotifier]:
    from lolqpop.features import FEATURES

    lcu, notifier = FakeLcu(), FakeNotifier()
    controller = Controller(config or Config(), lcu, EventBus(), notifier)
    for cls in feature_classes or FEATURES:
        controller.add_feature(cls)
    return controller, lcu, notifier


def event(uri: str, data: Any, event_type: str = "Update") -> LcuEvent:
    return LcuEvent(uri=uri, event_type=event_type, data=data)

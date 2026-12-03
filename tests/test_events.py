import json

from lolqpop.lcu.events import EventBus, LcuEvent, parse_wamp_message, subscribe_message


def test_subscribe_message():
    assert subscribe_message() == [5, "OnJsonApiEvent"]


def test_parse_event():
    raw = json.dumps([8, "OnJsonApiEvent", {"uri": "/lol-matchmaking/v1/ready-check", "eventType": "Update", "data": {"state": "InProgress"}}])
    ev = parse_wamp_message(raw)
    assert ev == LcuEvent("/lol-matchmaking/v1/ready-check", "Update", {"state": "InProgress"})


def test_parse_ignores_other_messages():
    assert parse_wamp_message("") is None
    assert parse_wamp_message("not json") is None
    assert parse_wamp_message(json.dumps([0, "session", 1, "server"])) is None
    assert parse_wamp_message(json.dumps([8, "OnJsonApiEvent", "oops"])) is None


async def test_bus_matches_uri_and_children():
    bus = EventBus()
    seen: list[str] = []

    async def handler(ev):
        seen.append(ev.uri)

    bus.subscribe("/lol-champ-select/v1/session", handler)
    for uri in ["/lol-champ-select/v1/session", "/lol-champ-select/v1/session/timer", "/lol-champ-select/v1/sessionx", "/other"]:
        await bus.publish(LcuEvent(uri, "Update", None))
    assert seen == ["/lol-champ-select/v1/session", "/lol-champ-select/v1/session/timer"]


async def test_bus_survives_failing_handler():
    bus = EventBus()
    seen = []

    async def broken(ev):
        raise RuntimeError("boom")

    async def ok(ev):
        seen.append(ev)

    bus.subscribe("/a", broken)
    bus.subscribe("/a", ok)
    await bus.publish(LcuEvent("/a", "Update", 1))
    assert len(seen) == 1

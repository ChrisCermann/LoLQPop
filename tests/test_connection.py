"""LcuConnection against a small fake LCU server (plain HTTP instead of HTTPS)."""

import asyncio
import base64

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer

from lolqpop.lcu import ConnectionStatus, Credentials, EventBus, LcuConnection, LcuError, LcuNotConnectedError

PASSWORD = "pw123"


def make_app(received: list, shutdown: asyncio.Event) -> web.Application:
    expected_auth = "Basic " + base64.b64encode(f"riot:{PASSWORD}".encode()).decode()

    @web.middleware
    async def auth(request, handler):
        if request.headers.get("Authorization") != expected_auth:
            return web.json_response({"message": "unauthorized"}, status=401)
        return await handler(request)

    async def phase(request):
        return web.json_response("Lobby")

    async def accept(request):
        return web.Response(status=204)

    async def missing(request):
        return web.json_response({"errorCode": "RPC_ERROR", "message": "Not attached to a matchmaking queue."}, status=404)

    async def ws_handler(request):
        if "wamp" not in request.headers.get("Sec-WebSocket-Protocol", ""):
            return web.Response(status=404)  # like the real client
        ws = web.WebSocketResponse(protocols=("wamp",))
        await ws.prepare(request)
        msg = await ws.receive()
        received.append(msg.json() if msg.type == WSMsgType.TEXT else None)
        await ws.send_json([8, "OnJsonApiEvent", {"uri": "/lol-gameflow/v1/gameflow-phase", "eventType": "Update", "data": "ReadyCheck"}])
        # keep open until the "client" shuts down
        await shutdown.wait()
        await ws.close()
        return ws

    app = web.Application(middlewares=[auth])
    app.router.add_get("/", ws_handler)
    app.router.add_get("/lol-gameflow/v1/gameflow-phase", phase)
    app.router.add_post("/lol-matchmaking/v1/ready-check/accept", accept)
    app.router.add_get("/lol-matchmaking/v1/ready-check", missing)
    return app


async def wait_for(predicate, timeout=3.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.02)


async def test_connect_receive_events_and_requests():
    received_subscriptions: list = []
    shutdown = asyncio.Event()
    server = TestServer(make_app(received_subscriptions, shutdown))
    await server.start_server()
    creds = Credentials(port=server.port, password=PASSWORD, protocol="http")
    client_running = {"value": True}

    bus = EventBus()
    events = []

    async def on_event(ev):
        events.append(ev)

    bus.subscribe("/lol-gameflow", on_event)
    statuses = []
    conn = LcuConnection("unused", bus, finder=lambda _: creds if client_running["value"] else None, retry_interval=0.05)

    async def on_status(status):
        statuses.append(status)

    conn.add_status_listener(on_status)
    task = asyncio.create_task(conn.run())
    try:
        await wait_for(lambda: events)
        assert received_subscriptions == [[5, "OnJsonApiEvent"]]
        assert events[0].data == "ReadyCheck"
        assert conn.status == ConnectionStatus.CONNECTED

        assert await conn.request("GET", "/lol-gameflow/v1/gameflow-phase") == "Lobby"
        assert await conn.request("POST", "/lol-matchmaking/v1/ready-check/accept") is None
        with pytest.raises(LcuError) as err:
            await conn.request("GET", "/lol-matchmaking/v1/ready-check")
        assert err.value.status == 404
        assert "matchmaking queue" in err.value.message

        # client shuts down: connection must drop back to WAITING
        client_running["value"] = False
        shutdown.set()
        await wait_for(lambda: conn.status == ConnectionStatus.WAITING)
        with pytest.raises(LcuNotConnectedError):
            await conn.request("GET", "/lol-gameflow/v1/gameflow-phase")
        assert statuses[:2] == [ConnectionStatus.CONNECTING, ConnectionStatus.CONNECTED]
    finally:
        shutdown.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await server.close()


async def test_waits_while_client_not_running():
    calls = []

    def finder(path):
        calls.append(path)
        return None

    conn = LcuConnection("C:/lockfile", EventBus(), finder=finder, retry_interval=0.01)
    task = asyncio.create_task(conn.run())
    await wait_for(lambda: len(calls) >= 3)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert conn.status == ConnectionStatus.WAITING

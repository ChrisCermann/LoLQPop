import pytest
from fastapi.testclient import TestClient

from lolqpop.config import Config
from lolqpop.features.ready_check import ACCEPT_URI
from lolqpop.web import create_app
from lolqpop.web.auth import COOKIE_NAME

from .fakes import make_controller

TOKEN = "test-token-123"


@pytest.fixture
def setup():
    config = Config()
    config.server.token = TOKEN
    controller, lcu, _ = make_controller(config)
    app = create_app(controller, start_controller=False)
    with TestClient(app, base_url="http://testserver") as client:
        yield client, lcu


def test_requires_token(setup):
    client, _ = setup
    assert client.get("/").status_code == 401
    assert client.get("/api/state").status_code == 401
    assert client.get("/?token=wrong").status_code == 401


def test_token_in_url_sets_cookie_and_redirects(setup):
    client, _ = setup
    resp = client.get(f"/?token={TOKEN}", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"
    assert client.cookies.get(COOKIE_NAME) == TOKEN
    assert client.get("/").status_code == 200
    assert client.get("/api/state").json()["connection"]["status"] == "connected"


def test_login_form(setup):
    client, _ = setup
    assert client.post("/login", data={"token": "nope"}).status_code == 401
    resp = client.post("/login", data={"token": TOKEN}, follow_redirects=False)
    assert resp.status_code == 303
    assert client.get("/api/state").status_code == 200


def test_manifest_carries_token(setup):
    client, _ = setup
    client.cookies.set(COOKIE_NAME, TOKEN)
    assert client.get("/manifest.webmanifest").json()["start_url"] == f"/?token={TOKEN}"


def test_asset_proxy_only_game_assets(setup):
    client, _ = setup
    client.cookies.set(COOKIE_NAME, TOKEN)
    ok = client.get("/api/asset", params={"path": "/lol-game-data/assets/v1/champion-icons/1.png"})
    assert ok.status_code == 200
    assert ok.headers["content-type"] == "image/png"
    assert client.get("/api/asset", params={"path": "/lol-summoner/v1/current-summoner"}).status_code == 400


def test_websocket_rejects_without_cookie(setup):
    client, _ = setup
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws") as ws:
            ws.receive_text()


def test_websocket_rejects_foreign_origin(setup):
    client, _ = setup
    from starlette.websockets import WebSocketDisconnect

    client.cookies.set(COOKIE_NAME, TOKEN)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}) as ws:
            ws.receive_text()


def test_websocket_state_and_action(setup):
    client, lcu = setup
    client.cookies.set(COOKIE_NAME, TOKEN)
    with client.websocket_connect("/ws", headers={"origin": "http://testserver"}) as ws:
        first = ws.receive_json()
        assert first["type"] == "state"
        assert "ready_check" in first["features"]
        ws.send_json({"type": "action", "id": 7, "feature": "ready_check", "action": "accept"})
        result = ws.receive_json()
        assert result == {"type": "result", "id": 7, "ok": True}
    assert lcu.calls_to("POST", ACCEPT_URI) == [None]


def test_index_links_static_files_with_version(setup):
    from lolqpop import __version__

    client, _ = setup
    client.cookies.set(COOKIE_NAME, TOKEN)
    html = client.get("/").text
    for name in ("style.css", "app.js", "runes.js"):
        assert f"/static/{name}?v={__version__}" in html
    assert client.get(f"/static/app.js?v={__version__}").status_code == 200
    assert client.get("/api/state").json()["version"] == __version__

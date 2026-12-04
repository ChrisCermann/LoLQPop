"""Pairing page, autostart command and tray status (no real tray/registry needed)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lolqpop.autostart import launch_args, launch_command
from lolqpop.config import Config
from lolqpop.web import create_app
from lolqpop.web.pair import PairingInfo, is_local_request

from .fakes import make_controller

TOKEN = "tok-abc"


class FakeAutostart:
    def __init__(self):
        self.enabled = False

    def is_enabled(self):
        return self.enabled

    def set_enabled(self, enabled):
        self.enabled = enabled


@pytest.fixture
def pairing():
    return PairingInfo(login_url=f"http://192.168.1.5:8765/?token={TOKEN}", autostart=FakeAutostart(), ntfy_topic="lolqpop-x")


def client_for(pairing, client_host="127.0.0.1", base_url="http://127.0.0.1:8765"):
    config = Config()
    config.server.token = TOKEN
    controller, _, _ = make_controller(config)
    app = create_app(controller, start_controller=False, pairing=pairing)
    return TestClient(app, base_url=base_url, client=(client_host, 50000))


def test_pair_page_local(pairing):
    with client_for(pairing) as client:
        resp = client.get("/pair?first=1")
    assert resp.status_code == 200
    assert "<svg" in resp.text
    assert TOKEN in resp.text
    assert "Autostart einschalten" in resp.text
    assert "lolqpop-x" in resp.text


def test_pair_page_blocked_from_lan(pairing):
    with client_for(pairing, client_host="192.168.1.20", base_url="http://192.168.1.5:8765") as client:
        resp = client.get("/pair")
    assert resp.status_code == 403
    assert TOKEN not in resp.text


def test_pair_page_blocked_for_foreign_host_header(pairing):
    # DNS rebinding: request comes from localhost but for another host name
    with client_for(pairing, base_url="http://evil.example:8765") as client:
        assert client.get("/pair").status_code == 403


def test_pair_page_without_pairing_info():
    with client_for(None) as client:
        assert client.get("/pair").status_code == 404


def test_autostart_toggle(pairing):
    with client_for(pairing) as client:
        resp = client.post("/pair/autostart", data={"enabled": "1"}, headers={"origin": "http://127.0.0.1:8765"}, follow_redirects=False)
        assert resp.status_code == 303
        assert pairing.autostart.enabled is True
        assert "Autostart ausschalten" in client.get("/pair").text
        client.post("/pair/autostart", data={"enabled": "0"}, headers={"origin": "http://127.0.0.1:8765"})
    assert pairing.autostart.enabled is False


def test_autostart_toggle_rejects_foreign_origin(pairing):
    with client_for(pairing) as client:
        resp = client.post("/pair/autostart", data={"enabled": "1"}, headers={"origin": "http://evil.example"})
    assert resp.status_code == 403
    assert pairing.autostart.enabled is False


@pytest.mark.parametrize(
    "client_host,host,expected",
    [
        ("127.0.0.1", "127.0.0.1:8765", True),
        ("127.0.0.1", "localhost:8765", True),
        ("::1", "[::1]:8765", True),
        ("192.168.1.2", "127.0.0.1:8765", False),
        ("127.0.0.1", "attacker.com:8765", False),
        ("127.0.0.1", None, False),
    ],
)
def test_is_local_request(client_host, host, expected):
    assert is_local_request(client_host, host) is expected


def test_launch_args_frozen():
    assert launch_args(frozen=True, executable=r"C:\Games\LoLQPop\LoLQPop.exe") == [r"C:\Games\LoLQPop\LoLQPop.exe"]


def test_launch_args_source_prefers_pythonw(tmp_path: Path):
    (tmp_path / "python.exe").write_text("")
    (tmp_path / "pythonw.exe").write_text("")
    args = launch_args(frozen=False, executable=str(tmp_path / "python.exe"), project_root=Path(r"C:\Projekte\LoLQPop"))
    assert args == [str(tmp_path / "pythonw.exe"), r"C:\Projekte\LoLQPop\run_lolqpop.py"]


def test_launch_command_quotes_spaces():
    assert launch_command([r"C:\My Games\LoLQPop.exe"]) == r'"C:\My Games\LoLQPop.exe"'


def test_tray_status():
    from lolqpop.tray import tray_status

    def snap(conn, phase="None", ready=False):
        return {
            "connection": {"status": conn},
            "features": {"gameflow": {"phase": phase}, "ready_check": {"active": ready}},
        }

    assert tray_status(snap("waiting")) == ("waiting", "LoLQPop – Warte auf League of Legends")
    assert tray_status(snap("connected", "Lobby")) == ("connected", "LoLQPop – Verbunden (Lobby)")
    assert tray_status(snap("connected", "ReadyCheck", ready=True))[0] == "ready_check"


def test_status_image_has_dot():
    from PIL import Image

    from lolqpop.tray import STATUS_COLORS, status_image

    base = Image.new("RGBA", (64, 64), (200, 155, 60, 255))
    img = status_image(base, "connected")
    assert img.getpixel((50, 50))[:3] == STATUS_COLORS["connected"]
    grey = status_image(base, "waiting").getpixel((5, 5))
    assert grey[0] == grey[1] == grey[2]


def test_launch_env_lets_the_new_exe_unpack_itself():
    from lolqpop.autostart import launch_env

    env = launch_env({"PATH": "x", "_PYI_APPLICATION_HOME_DIR": "C:/tmp/_MEI1", "_PYI_PARENT_PROCESS_LEVEL": "1", "_MEIPASS2": "y"})
    assert env == {"PATH": "x", "PYINSTALLER_RESET_ENVIRONMENT": "1"}

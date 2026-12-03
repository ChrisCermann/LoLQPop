from pathlib import Path

import pytest

from lolqpop.lcu import discovery
from lolqpop.lcu.discovery import Credentials, find_credentials, parse_command_line, parse_lockfile


def test_parse_lockfile():
    creds = parse_lockfile("LeagueClient:1234:54321:s3cr3t:https\n")
    assert creds == Credentials(port=54321, password="s3cr3t", pid=1234, protocol="https")
    assert creds.base_url == "https://127.0.0.1:54321"
    assert creds.ws_url == "wss://127.0.0.1:54321/"


@pytest.mark.parametrize("text", ["", "a:b:c", "LeagueClient:1:notaport:pw:https"])
def test_parse_lockfile_invalid(text):
    with pytest.raises(ValueError):
        parse_lockfile(text)


def test_parse_command_line():
    args = ["LeagueClientUx.exe", "--riotclient-app-port=1", '"--app-port=50000"', "--remoting-auth-token=tok123"]
    assert parse_command_line(args) == Credentials(port=50000, password="tok123")


def test_parse_command_line_missing_token():
    assert parse_command_line(["--app-port=50000"]) is None


class FakeProcess:
    def __init__(self, exe: str, cmdline: list[str]):
        self._exe, self._cmdline = exe, cmdline

    def exe(self):
        return self._exe

    def cmdline(self):
        return self._cmdline


def test_find_credentials_client_not_running(monkeypatch, tmp_path: Path):
    lockfile = tmp_path / "lockfile"
    lockfile.write_text("LeagueClient:1:2:pw:https")  # stale lockfile must be ignored
    monkeypatch.setattr(discovery, "find_client_process", lambda: None)
    assert find_credentials(str(lockfile)) is None


def test_find_credentials_prefers_lockfile(monkeypatch, tmp_path: Path):
    lockfile = tmp_path / "lockfile"
    lockfile.write_text("LeagueClient:1:2222:pw:https")
    proc = FakeProcess(str(tmp_path / "other" / "LeagueClientUx.exe"), ["--app-port=3333", "--remoting-auth-token=x"])
    monkeypatch.setattr(discovery, "find_client_process", lambda: proc)
    assert find_credentials(str(lockfile)).port == 2222


def test_find_credentials_lockfile_next_to_exe(monkeypatch, tmp_path: Path):
    (tmp_path / "lockfile").write_text("LeagueClient:1:4444:pw:https")
    proc = FakeProcess(str(tmp_path / "LeagueClientUx.exe"), [])
    monkeypatch.setattr(discovery, "find_client_process", lambda: proc)
    assert find_credentials(str(tmp_path / "missing" / "lockfile")).port == 4444


def test_find_credentials_falls_back_to_command_line(monkeypatch, tmp_path: Path):
    proc = FakeProcess(str(tmp_path / "LeagueClientUx.exe"), ["--app-port=3333", "--remoting-auth-token=x"])
    monkeypatch.setattr(discovery, "find_client_process", lambda: proc)
    assert find_credentials(str(tmp_path / "nope")) == Credentials(port=3333, password="x")

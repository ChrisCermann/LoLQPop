from pathlib import Path

import pytest

from lolqpop.config import EXAMPLE_CONFIG_PATH, ConfigError, NtfyConfig, ensure_config_file, load_config, parse_config
from lolqpop.notify.ntfy import NtfyNotifier


def test_first_start_generates_secrets(tmp_path: Path):
    path = tmp_path / "config.toml"
    assert ensure_config_file(path, EXAMPLE_CONFIG_PATH) is True
    assert ensure_config_file(path, EXAMPLE_CONFIG_PATH) is False
    config = load_config(path)
    assert len(config.server.token) >= 24
    assert config.ntfy.topic.startswith("lolqpop-")
    assert config.lcu.lockfile == r"C:\Riot Games\League of Legends\lockfile"
    # values stay the same on the next load
    assert load_config(path).server.token == config.server.token


def test_empty_token_is_filled_on_load(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text('[server]\ntoken = ""\n[ntfy]\ntopic = "mine"\n', encoding="utf-8")
    config = load_config(path)
    assert config.server.token
    assert config.ntfy.topic == "mine"
    assert config.server.token in path.read_text(encoding="utf-8")


def test_validation_errors():
    with pytest.raises(ConfigError, match="port"):
        parse_config({"server": {"port": 70000}})
    with pytest.raises(ConfigError, match="Unbekannter Schlüssel"):
        parse_config({"server": {"prot": 1}})
    with pytest.raises(ConfigError, match="favorites"):
        parse_config({"champ_select": {"favorites": "Ahri"}})
    with pytest.raises(ConfigError, match="auto_accept"):
        parse_config({"ready_check": {"auto_accept": "yes"}})


def test_int_delay_is_accepted():
    assert parse_config({"ready_check": {"auto_accept_delay": 3}}).ready_check.auto_accept_delay == 3.0


def test_ntfy_payload_has_link_without_token():
    notifier = NtfyNotifier(NtfyConfig(topic="t1"), "http://192.168.1.10:8765/")
    payload = notifier.build_payload("Match gefunden!", "Jetzt annehmen", 5, ["video_game"])
    assert payload["topic"] == "t1"
    assert payload["click"] == "http://192.168.1.10:8765/"
    assert payload["actions"][0]["url"] == "http://192.168.1.10:8765/"
    assert "token" not in str(payload)


async def test_ntfy_disabled_sends_nothing():
    notifier = NtfyNotifier(NtfyConfig(enabled=False, topic="t1"), "http://x")
    assert await notifier.send("a", "b") is False


def test_save_setting_adds_missing_key_and_section(tmp_path):
    import tomllib

    from lolqpop.config import save_setting

    path = tmp_path / "config.toml"
    path.write_text("[ready_check]\nauto_accept_delay = 2.0\n\n[lcu]\nlockfile = 'x'", encoding="utf-8")
    save_setting(path, "ready_check", "auto_accept", True)
    save_setting(path, "lobby", "notify_join", False)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["ready_check"] == {"auto_accept_delay": 2.0, "auto_accept": True}
    assert data["lobby"] == {"notify_join": False}
    assert data["lcu"] == {"lockfile": "x"}
    save_setting(path, "ready_check", "auto_accept", False)
    assert tomllib.loads(path.read_text(encoding="utf-8"))["ready_check"]["auto_accept"] is False

from datetime import datetime
from urllib.parse import parse_qs, urlparse

from lolqpop import __version__
from lolqpop.config import Config
from lolqpop.report import LOG_LINES, build_report, issue_url, sanitize, save_report

from .fakes import make_controller

TOKEN = "testTOKEN-0123456789abcdefXYZ"
TOPIC = "lolqpop-k3j4h5g6"


def config_with_secrets() -> Config:
    config = Config()
    config.server.token = TOKEN
    config.ntfy.topic = TOPIC
    return config


def test_sanitize_removes_secrets_and_personal_data():
    text = "\n".join([
        f"login http://192.168.178.20:8765/?token={TOKEN}",
        f"ntfy topic {TOPIC}",
        "LCU Authorization: Basic cmlvdDpzZWNyZXRwYXNzd29yZA==",
        "args --remoting-auth-token=AbCdEf123456 --app-port=51234",
        '{"multiUserChatPassword": "pw123456", "mucJwtDto": {"jwt": "eyJabc.def"}}',
        "push to https://web.push.apple.com/QGx3abcDEF-secret-path",
        r"exe C:\Users\cerma\AppData\Local\Programs\LoLQPop\LoLQPop.exe",
        "public 84.160.12.34, vpn 100.64.1.2, local 127.0.0.1, bind 0.0.0.0",
        "Lobby: Buddy#EUW joined",
        "version 1.10.0, colour #c8aa6e",
    ])
    clean = sanitize(text, [TOKEN, TOPIC])
    for secret in (TOKEN, TOPIC, "cmlvdDpz", "AbCdEf123456", "pw123456", "eyJabc", "QGx3abc", "cerma", "84.160", "Buddy", ".178.20"):
        assert secret not in clean, secret
    assert "192.168.x.x:8765" in clean  # network part stays: LAN or VPN?
    assert "100.64.x.x" in clean and "127.0.0.1" in clean and "0.0.0.0" in clean
    assert r"C:\Users\<user>\AppData" in clean
    assert "version 1.10.0, colour #c8aa6e" in clean
    assert "--app-port=51234" in clean


def test_report_contains_description_info_and_log_tail(tmp_path):
    log = tmp_path / "lolqpop.log"
    log.write_text("".join(f"line {i} token={TOKEN}\n" for i in range(LOG_LINES + 50)), encoding="utf-8")
    controller, _, _ = make_controller(config_with_secrets())
    controller.features["gameflow"].phase = "ChampSelect"
    text = build_report("Bann ging nicht", controller.config, controller.snapshot(), log, device="iPhone", now=datetime(2026, 12, 15, 18, 0))
    assert "Bann ging nicht" in text and f"Version:       {__version__}" in text
    assert "Phase:         ChampSelect" in text and "Gerät:         iPhone" in text
    assert "line 49 " not in text and f"line {LOG_LINES + 49} " in text  # only the end of the log
    assert TOKEN not in text


def test_missing_log_is_no_error(tmp_path):
    text = build_report("x", Config(), {}, tmp_path / "missing.log")
    assert "Log nicht lesbar" in text


def test_save_keeps_the_newest_reports(tmp_path):
    for i in range(12):
        save_report("x", tmp_path, f"LoLQPop-Bericht-20261215-1200{i:02d}.txt", keep=10)
    (tmp_path / "other.txt").write_text("mine")
    save_report("x", tmp_path, "LoLQPop-Bericht-20261215-130000.txt", keep=10)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert len(names) == 11 and "other.txt" in names
    assert "LoLQPop-Bericht-20261215-120000.txt" not in names


def test_issue_link_is_prefilled_without_secrets():
    config = config_with_secrets()
    url = issue_url(f"Lock-in geht nicht\nmein token={TOKEN}", {"features": {"gameflow": {"phase": "Lobby"}}}, config)
    parsed = urlparse(url)
    assert parsed.netloc == "github.com" and parsed.path == "/ChrisCermann/LoLQPop/issues/new"
    query = parse_qs(parsed.query)
    assert query["title"] == ["Lock-in geht nicht"]
    assert __version__ in query["body"][0] and "Lobby" in query["body"][0]
    assert TOKEN not in url


async def test_action_creates_and_saves_a_report(tmp_path):
    controller, _, _ = make_controller(config_with_secrets())
    feature = controller.features["report"]
    feature.log_path = tmp_path / "lolqpop.log"
    feature.log_path.write_text(f"hello token={TOKEN}\n", encoding="utf-8")
    feature.folder = tmp_path / "reports"
    result = await controller.run_action("report", "create", {"text": "Kaputt", "device": "Test"})
    assert result["ok"] is True
    data = result["data"]
    assert data["name"].startswith("LoLQPop-Bericht-") and "Kaputt" in data["text"] and TOKEN not in data["text"]
    assert (feature.folder / data["name"]).read_text(encoding="utf-8") == data["text"]
    assert data["issue_url"].startswith("https://github.com/")


async def test_action_needs_a_description_except_from_the_pc(tmp_path):
    controller, _, _ = make_controller()
    feature = controller.features["report"]
    feature.log_path, feature.folder = tmp_path / "none.log", None
    assert (await controller.run_action("report", "create", {"text": "  "}))["ok"] is False
    assert (await controller.run_action("report", "create", {"text": 5}))["ok"] is False
    result = await controller.run_action("report", "create", {"text": "", "from_pc": True})
    assert result["ok"] is True and "(keine)" in result["data"]["text"]

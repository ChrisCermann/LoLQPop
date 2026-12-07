import socket
import subprocess
import sys
import time

from lolqpop.config import save_setting
from lolqpop.runtime import choose_port, port_owner


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_other_program_on_a_specific_address_is_detected():
    """The friend's case: Python's http.server listened on the same port, LoLQPop still started."""
    port = free_port()
    proc = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if port_owner(port):
                break
            time.sleep(0.05)
        assert port_owner(port) is not None
        assert "python" in port_owner(port).lower()
        new_port, blocker = choose_port("0.0.0.0", port)
        assert new_port not in (None, port) and "python" in blocker.lower()
    finally:
        proc.terminate()
        proc.wait(5)


def test_choose_port_skips_taken_and_avoided_ports(monkeypatch):
    import lolqpop.runtime as runtime

    taken = {9000: "python.exe", 9001: "Steam.exe"}
    monkeypatch.setattr(runtime, "port_owner", lambda port: taken.get(port))
    monkeypatch.setattr(runtime, "port_available", lambda host, port: True)
    assert choose_port("0.0.0.0", 9000) == (9002, "python.exe")
    assert choose_port("0.0.0.0", 9000, avoid={9002}) == (9003, "python.exe")
    assert choose_port("0.0.0.0", 9005) == (9005, None)
    monkeypatch.setattr(runtime, "port_available", lambda host, port: False)
    assert choose_port("0.0.0.0", 9005) == (None, "ein anderes Programm")


def test_changed_port_is_saved(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[server]\n# web app\nport = 8765\n", encoding="utf-8")
    save_setting(path, "server", "port", 8766)
    assert path.read_text(encoding="utf-8") == "[server]\n# web app\nport = 8766\n"

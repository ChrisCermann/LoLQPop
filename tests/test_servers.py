import asyncio
import socket
import ssl

import httpx
from fastapi import FastAPI

from lolqpop.https import ensure_server_cert
from lolqpop.notify.tls import client_ssl_context
from lolqpop.runtime import ServerThread, make_servers


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_http_and_https_share_one_event_loop(tmp_path):
    """The controller and its LCU session live in one loop; the HTTPS app must use the same one."""
    app = FastAPI()

    @app.get("/loop")
    async def loop_id():
        return {"loop": id(asyncio.get_running_loop())}

    files = ensure_server_cert(tmp_path, ["127.0.0.1"])
    http_port, https_port = free_port(), free_port()
    thread = ServerThread(make_servers(app, "127.0.0.1", http_port, https_port, (str(files.cert), str(files.key))))
    assert thread.start(timeout=15) and thread.https_running
    try:
        plain = httpx.get(f"http://127.0.0.1:{http_port}/loop").json()
        secure = httpx.get(f"https://127.0.0.1:{https_port}/loop", verify=ssl.create_default_context(cafile=str(files.ca_cert))).json()
        assert plain == secure
    finally:
        thread.stop()


def test_http_keeps_running_when_https_fails(tmp_path):
    app = FastAPI()
    http_port = free_port()
    with socket.socket() as blocker:  # HTTPS port already taken
        blocker.bind(("127.0.0.1", 0))
        blocker.listen()
        busy = blocker.getsockname()[1]
        files = ensure_server_cert(tmp_path, ["127.0.0.1"])
        thread = ServerThread(make_servers(app, "127.0.0.1", http_port, busy, (str(files.cert), str(files.key))))
        assert thread.start(timeout=15)
        try:
            assert not thread.https_running
            assert httpx.get(f"http://127.0.0.1:{http_port}/docs").status_code in (200, 404)
        finally:
            thread.stop()


def test_push_connections_trust_the_certifi_bundle():
    import certifi

    ctx = client_ssl_context()
    bundle = ssl.create_default_context(cafile=certifi.where())
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname
    assert ctx.cert_store_stats()["x509_ca"] >= bundle.cert_store_stats()["x509_ca"]

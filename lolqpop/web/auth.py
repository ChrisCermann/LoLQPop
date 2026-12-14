"""Access protection: secret token in the URL once, then a cookie."""

from __future__ import annotations

import hmac
from urllib.parse import urlsplit

from .. import __version__

COOKIE_NAME = "lolqpop_token"
COOKIE_MAX_AGE = 365 * 24 * 3600


def token_valid(candidate: str | None, token: str) -> bool:
    if not candidate or not token:
        return False
    return hmac.compare_digest(candidate.encode(), token.encode())


def same_origin(origin: str | None, host: str | None) -> bool:
    """Block WebSocket connections opened by other websites (CSWSH)."""
    if not origin:
        return True  # non-browser clients send no Origin
    return bool(host) and urlsplit(origin).netloc == host


LOGIN_PAGE = """<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LoLQPop – Anmelden</title>
<style>
body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#010a13;color:#f0e6d2;font:16px system-ui,sans-serif}}
form{{width:min(90vw,360px);display:flex;flex-direction:column;gap:12px}}
input,button{{font-size:18px;padding:14px;border-radius:2px;border:1px solid #24384a;background:#0a1622;color:inherit}}
button{{background:#c8aa6e;color:#111;font-weight:700;border:0}}
h1{{font-family:"Palatino Linotype",Palatino,Georgia,serif;color:#f0d79b;margin:0}}
.err{{color:#ff8592}}
</style></head><body>
<form method="post" action="/login">
<h1>LoLQPop <small style="font-size:14px;opacity:.6">v{__version__}</small></h1>
<p>Scanne den QR-Code in der Konsole am PC oder gib den Token aus der <code>config.toml</code> ein.</p>
{error}
<input name="token" type="password" placeholder="Token" autocomplete="current-password" required>
<button type="submit">Anmelden</button>
</form></body></html>"""


def login_page(error: str = "") -> str:
    return LOGIN_PAGE.format(error=f'<p class="err">{error}</p>' if error else "", __version__=__version__)

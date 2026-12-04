"""Pairing page on the PC: QR code with the login link and the autostart switch.

Only reachable from the PC itself, because it shows the access token.
"""

from __future__ import annotations

import html
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

import qrcode
import qrcode.image.svg

from .. import __version__

LOCAL_CLIENTS = {"127.0.0.1", "::1"}
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class AutostartSetting(Protocol):
    def is_enabled(self) -> bool: ...

    def set_enabled(self, enabled: bool) -> None: ...


@dataclass
class PairingInfo:
    login_url: str  # URL for the phone, including the token
    autostart: AutostartSetting | None = None
    ntfy_topic: str = ""


def is_local_request(client_host: str | None, host_header: str | None) -> bool:
    """Client must be this PC, and the Host header too (blocks DNS rebinding)."""
    if client_host not in LOCAL_CLIENTS or not host_header:
        return False
    hostname = urlsplit("//" + host_header).hostname
    return hostname in LOCAL_HOSTS


def qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, border=2)
    return img.to_string(encoding="unicode")


def pair_page(info: PairingInfo, first_start: bool = False, message: str = "") -> str:
    autostart_html = ""
    if info.autostart is not None:
        enabled = info.autostart.is_enabled()
        hint = (
            "<p class=\"hint\">Soll LoLQPop automatisch mit Windows starten? Es läuft dann unsichtbar im Hintergrund "
            "(Symbol unten rechts neben der Uhr) und verbindet sich, sobald du League öffnest.</p>"
            if first_start and not enabled
            else ""
        )
        autostart_html = f"""
        <section>
          <h2>Mit Windows starten</h2>
          {hint}
          <form method="post" action="/pair/autostart">
            <input type="hidden" name="enabled" value="{'0' if enabled else '1'}">
            <button class="{'off' if enabled else 'on'}" type="submit">
              {'Autostart ausschalten' if enabled else 'Autostart einschalten'}
            </button>
            <span class="state">Status: <b>{'an' if enabled else 'aus'}</b></span>
          </form>
        </section>"""

    topic_html = (
        f"<p>ntfy-Topic für Push-Nachrichten: <code>{html.escape(info.ntfy_topic)}</code></p>" if info.ntfy_topic else ""
    )
    message_html = f'<p class="msg">{html.escape(message)}</p>' if message else ""
    url = html.escape(info.login_url)

    return f"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LoLQPop – Handy verbinden</title>
<link rel="icon" href="/static/icons/icon.svg" type="image/svg+xml">
<style>
body {{ margin: 0; background: #0b0f17; color: #e8ecf3; font: 16px/1.45 system-ui, "Segoe UI", sans-serif; }}
main {{ max-width: 720px; margin: 0 auto; padding: 32px 20px; }}
h1 {{ color: #f0c661; margin: 0 0 4px; }}
h2 {{ font-size: 18px; margin: 0 0 8px; }}
section {{ background: #131a26; border: 1px solid #273246; border-radius: 16px; padding: 20px; margin-top: 18px; }}
.qr {{ display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }}
.qr svg {{ width: 260px; height: 260px; background: #fff; border-radius: 12px; padding: 8px; flex: none; }}
code {{ background: #0b0f17; padding: 2px 6px; border-radius: 6px; word-break: break-all; }}
.muted, .hint {{ color: #8a96aa; }}
button {{ font: inherit; font-weight: 700; border: 0; border-radius: 10px; padding: 12px 18px; cursor: pointer; }}
button.on {{ background: #c89b3c; color: #1b1305; }}
button.off {{ background: #273246; color: #e8ecf3; }}
.state {{ margin-left: 12px; color: #8a96aa; }}
.msg {{ background: #10261a; border: 1px solid #22c55e; padding: 10px 14px; border-radius: 10px; }}
ol {{ padding-left: 20px; margin: 0; }}
</style></head><body><main>
<h1>LoLQPop <small style="font-size:14px;opacity:.6">v{__version__}</small></h1>
<p class="muted">Diese Seite ist nur hier am PC erreichbar.</p>
{message_html}
<section class="qr">
  {qr_svg(info.login_url)}
  <div>
    <h2>Handy verbinden</h2>
    <ol>
      <li>Handy ins selbe WLAN wie den PC.</li>
      <li>QR-Code mit der Kamera scannen.</li>
      <li>Optional: im Browser „Zum Startbildschirm hinzufügen“.</li>
    </ol>
    <p class="muted">Nur einmal pro Gerät nötig. Link zum Abtippen:<br><code>{url}</code></p>
    {topic_html}
  </div>
</section>
{autostart_html}
<section>
  <h2>Läuft im Hintergrund</h2>
  <p class="muted">LoLQPop sitzt als Symbol unten rechts in der Taskleiste (ggf. unter dem Pfeil ^).
  Rechtsklick darauf: QR-Code erneut anzeigen, Einstellungen, Autostart, Beenden.</p>
</section>
</main></body></html>"""

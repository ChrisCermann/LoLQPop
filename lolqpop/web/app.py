"""FastAPI application."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..controller import Controller
from ..lcu import LcuError
from .auth import COOKIE_MAX_AGE, COOKIE_NAME, login_page, same_origin, token_valid
from .hub import Hub
from .pair import PairingInfo, is_local_request, pair_page

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
ASSET_PREFIX = "/lol-game-data/assets/"
# script and style references in index.html, e.g. /static/app.js"
STATIC_URL = re.compile(r'(/static/[\w./-]+\.(?:js|css))"')


def static_hash(url: str) -> str:
    """Short checksum of a static file, so a changed file is never taken from the browser cache."""
    try:
        return hashlib.sha256((STATIC_DIR / url.removeprefix("/static/")).read_bytes()).hexdigest()[:8]
    except OSError:
        return "0"
ASSET_CACHE_SIZE = 600
# Paths reachable without the token (login itself, pairing page has its own local-only check)
PUBLIC_PATHS = {"/login", "/pair", "/pair/autostart"}


def create_app(
    controller: Controller, start_controller: bool = True, pairing: PairingInfo | None = None, ca_file: Path | None = None
) -> FastAPI:
    config = controller.config
    token = config.server.token
    hub = Hub(controller)
    asset_cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = asyncio.create_task(controller.run()) if start_controller else None
        yield
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = hub

    def set_auth_cookie(response: Response) -> None:
        response.set_cookie(COOKIE_NAME, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="lax")

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        path = request.url.path
        if path in PUBLIC_PATHS:
            return await call_next(request)

        query_token = request.query_params.get("token")
        if query_token is not None:
            if not token_valid(query_token, token):
                return HTMLResponse(login_page("Ungültiger Token."), status_code=401)
            # Remove the token from the address bar and remember it as a cookie
            response = RedirectResponse(path, status_code=303)
            set_auth_cookie(response)
            return response

        if token_valid(request.cookies.get(COOKIE_NAME), token):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"error": "Nicht angemeldet."}, status_code=401)
        return HTMLResponse(login_page(), status_code=401)

    @app.post("/login")
    async def login(request: Request):
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        if not token_valid((form.get("token") or [""])[0].strip(), token):
            return HTMLResponse(login_page("Ungültiger Token."), status_code=401)
        response = RedirectResponse("/", status_code=303)
        set_auth_cookie(response)
        return response

    def local_only(request: Request) -> Response | None:
        if pairing is None:
            return JSONResponse({"error": "Nicht verfügbar."}, status_code=404)
        host = request.client.host if request.client else None
        if not is_local_request(host, request.headers.get("host")):
            return JSONResponse({"error": "Nur am PC selbst erreichbar."}, status_code=403)
        return None

    @app.get("/pair")
    async def pair(request: Request, first: int = 0, msg: str = ""):
        denied = local_only(request)
        if denied:
            return denied
        return HTMLResponse(pair_page(pairing, first_start=bool(first), message=msg), headers={"Cache-Control": "no-store"})

    @app.post("/pair/autostart")
    async def pair_autostart(request: Request):
        denied = local_only(request)
        if denied:
            return denied
        # a foreign website could submit a form to localhost, so check the origin
        if not same_origin(request.headers.get("origin"), request.headers.get("host")):
            return JSONResponse({"error": "Ungültige Herkunft."}, status_code=403)
        if pairing.autostart is None:
            return JSONResponse({"error": "Autostart nicht verfügbar."}, status_code=404)
        form = parse_qs((await request.body()).decode("utf-8", "replace"))
        enabled = (form.get("enabled") or ["0"])[0] == "1"
        try:
            pairing.autostart.set_enabled(enabled)
            msg = "Autostart eingeschaltet." if enabled else "Autostart ausgeschaltet."
        except OSError as exc:
            log.warning("Autostart change failed: %s", exc)
            msg = "Autostart konnte nicht geändert werden."
        return RedirectResponse(f"/pair?msg={msg}", status_code=303)

    @app.get("/")
    async def index():
        # version in the script/style URLs, so a reload after an update gets the new files
        html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        html = STATIC_URL.sub(lambda m: f'{m.group(1)}?v={__version__}.{static_hash(m.group(1))}"', html)
        return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    async def service_worker():
        # served from the root so its scope covers the whole app
        return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @app.get("/manifest.webmanifest")
    async def manifest():
        # Installed PWAs (iOS) may not share cookies with the browser, so the start URL carries the token.
        # This response is only served to already authorized clients.
        data = {
            "name": "LoLQPop",
            "short_name": "LoLQPop",
            "description": "League of Legends vom Handy steuern",
            "start_url": f"/?token={token}",
            "scope": "/",
            "display": "standalone",
            "orientation": "portrait",
            "background_color": "#010a13",
            "theme_color": "#010a13",
            "icons": [
                {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
                {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            ],
        }
        return Response(json.dumps(data), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

    @app.get("/secure")
    async def secure_app():
        """Jump to the HTTPS address of the app, logged in (only reachable with a valid login)."""
        push = controller.features.get("push")
        https_url = getattr(push, "https_url", "")
        if not https_url:
            return JSONResponse({"error": "HTTPS ist nicht aktiv."}, status_code=404)
        return RedirectResponse(f"{https_url}/?token={token}", status_code=303)

    @app.get("/ca.cer")
    async def ca_certificate():
        """LoLQPop's own CA for the phone (needed once for the HTTPS app and push). Only the public certificate."""
        if ca_file is None or not ca_file.exists():
            return JSONResponse({"error": "Kein Zertifikat vorhanden."}, status_code=404)
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization

        der = x509.load_pem_x509_certificate(ca_file.read_bytes()).public_bytes(serialization.Encoding.DER)
        return Response(
            der,
            media_type="application/x-x509-ca-cert",
            headers={"Content-Disposition": 'attachment; filename="LoLQPop-Zertifikat.cer"', "Cache-Control": "no-store"},
        )

    @app.get("/api/state")
    async def state():
        return controller.snapshot()

    @app.get("/api/game-data")
    async def game_data():
        return controller.game_data.to_dict(config.champ_select.favorites)

    @app.get("/api/asset")
    async def asset(path: str):
        """Proxy for champion and spell icons (the client requires auth)."""
        if not path.startswith(ASSET_PREFIX) or ".." in path:
            return JSONResponse({"error": "Pfad nicht erlaubt."}, status_code=400)
        cached = asset_cache.get(path)
        if cached is None:
            try:
                cached = await controller.lcu.get_bytes(path)
            except LcuError as exc:
                return JSONResponse({"error": exc.message}, status_code=502 if exc.status is None else exc.status)
            asset_cache[path] = cached
            if len(asset_cache) > ASSET_CACHE_SIZE:
                asset_cache.popitem(last=False)
        else:
            asset_cache.move_to_end(path)
        content, media_type = cached
        return Response(content, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        if not token_valid(ws.cookies.get(COOKIE_NAME), token) or not same_origin(
            ws.headers.get("origin"), ws.headers.get("host")
        ):
            await ws.close(code=4401)
            return
        await ws.accept()
        await hub.add(ws)
        try:
            while True:
                try:
                    msg: Any = json.loads(await ws.receive_text())
                except ValueError:
                    continue
                if not isinstance(msg, dict) or msg.get("type") != "action":
                    continue
                payload = msg.get("payload") if isinstance(msg.get("payload"), dict) else {}
                result = await controller.run_action(str(msg.get("feature")), str(msg.get("action")), payload)
                await ws.send_text(json.dumps({"type": "result", "id": msg.get("id"), **result}))
        except WebSocketDisconnect:
            pass
        finally:
            hub.remove(ws)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app

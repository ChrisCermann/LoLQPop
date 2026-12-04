"""Lobby: who is in it, start/cancel the search, push when someone joins."""

from __future__ import annotations

import logging
from typing import Any

from ..lcu import LcuError, LcuEvent
from .base import ActionError, Feature

log = logging.getLogger(__name__)

LOBBY_URI = "/lol-lobby/v2/lobby"
SEARCH_URI = f"{LOBBY_URI}/matchmaking/search"
SUMMONER_BY_PUUID = "/lol-summoner/v2/summoners/puuid/{}"
PROFILE_ICON = "/lol-game-data/assets/v1/profile-icons/{}.jpg"


def member_key(m: dict[str, Any]) -> str:
    return str(m.get("puuid") or m.get("summonerId") or "")


def member_name(m: dict[str, Any]) -> str:
    name = m.get("gameName") or m.get("summonerName") or ""
    tag = m.get("gameTag") or m.get("tagLine") or ""
    return f"{name}#{tag}" if name and tag else name


class LobbyFeature(Feature):
    name = "lobby"
    subscriptions = (LOBBY_URI,)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._lobby: dict[str, Any] | None = None
        self._names: dict[str, str] = {}  # puuid -> Riot ID, for members without a name field

    async def on_connect(self) -> None:
        try:
            lobby = await self.ctx.lcu.request("GET", LOBBY_URI)
        except LcuError:
            lobby = None  # 404 LOBBY_NOT_FOUND
        await self._set_lobby(lobby, notify=False)

    async def on_disconnect(self) -> None:
        await self._set_lobby(None, notify=False)

    async def on_event(self, event: LcuEvent) -> None:
        if event.uri == LOBBY_URI:
            await self._set_lobby(None if event.event_type == "Delete" else event.data, notify=True)

    async def _set_lobby(self, lobby: Any, notify: bool) -> None:
        old = self._lobby
        self._lobby = lobby if isinstance(lobby, dict) else None
        if self._lobby is not None:
            await self._resolve_names()
            # only compare with the same party; joining someone else's lobby is no "join" event
            if notify and old is not None and old.get("partyId") == self._lobby.get("partyId"):
                self._notify_new_members(old, self._lobby)
        self.ctx.changed()

    def _members(self, lobby: dict[str, Any] | None) -> list[dict[str, Any]]:
        return [m for m in (lobby or {}).get("members") or [] if isinstance(m, dict)]

    def _local_key(self) -> str:
        return member_key((self._lobby or {}).get("localMember") or {})

    def _notify_new_members(self, old: dict[str, Any], new: dict[str, Any]) -> None:
        if not self.ctx.config.lobby.notify_join:
            return
        before = {member_key(m) for m in self._members(old)}
        members = self._members(new)
        size = int((new.get("gameConfig") or {}).get("maxLobbySize") or 0)
        for m in members:
            key = member_key(m)
            if key and key not in before and key != self._local_key():
                name = self._display_name(m) or "Jemand"
                log.info("Lobby: member joined")
                self.spawn(self.ctx.notifier.lobby_join(name, len(members), size))

    async def _resolve_names(self) -> None:
        for m in self._members(self._lobby):
            puuid = m.get("puuid")
            if member_name(m) or not puuid or puuid in self._names:
                continue
            try:
                summoner = await self.ctx.lcu.request("GET", SUMMONER_BY_PUUID.format(puuid))
            except LcuError:
                summoner = None
            self._names[puuid] = ""  # don't ask again for this member
            if isinstance(summoner, dict):
                self._names[puuid] = member_name({"gameName": summoner.get("gameName"), "tagLine": summoner.get("tagLine")})

    def _display_name(self, m: dict[str, Any]) -> str:
        return member_name(m) or self._names.get(str(m.get("puuid") or ""), "")

    def state(self) -> dict[str, Any]:
        lobby = self._lobby
        if lobby is None:
            return {"active": False}
        local = self._local_key()
        config = lobby.get("gameConfig") or {}
        members = []
        for m in self._members(lobby):
            icon = m.get("summonerIconId")
            members.append(
                {
                    "name": self._display_name(m),
                    "icon": PROFILE_ICON.format(icon) if isinstance(icon, int) else "",
                    "leader": bool(m.get("isLeader")),
                    "me": member_key(m) == local,
                    "positions": [
                        p.lower()
                        for p in (m.get("firstPositionPreference"), m.get("secondPositionPreference"))
                        if isinstance(p, str) and p and p != "UNSELECTED"
                    ],
                }
            )
        me = next((m for m in members if m["me"]), None)
        invitations = [
            {"name": i.get("toSummonerName") or "", "state": i.get("state") or ""}
            for i in lobby.get("invitations") or []
            if isinstance(i, dict) and i.get("state") == "Pending"
        ]
        return {
            "active": True,
            "members": members,
            "size": int(config.get("maxLobbySize") or 0),
            "queue_id": config.get("queueId") or 0,
            "is_custom": bool(config.get("isCustom")),
            "show_positions": bool(config.get("showPositionSelector")),
            "invitations": invitations,
            "is_leader": bool(me and me["leader"]),
            "can_start": bool(lobby.get("canStartActivity")) and bool(me and me["leader"]),
        }

    # --- actions -------------------------------------------------------

    async def action_start_search(self, payload: dict[str, Any]) -> None:
        state = self.state()
        if not state["active"]:
            raise ActionError("Du bist in keiner Lobby.")
        if not state["is_leader"]:
            raise ActionError("Nur der Lobby-Leiter kann die Suche starten.")
        if not state["can_start"]:
            raise ActionError("Die Suche kann gerade nicht gestartet werden (Positionen gewählt?).")
        log.info("Starting matchmaking search")
        await self.ctx.lcu.request("POST", SEARCH_URI)

    async def action_cancel_search(self, payload: dict[str, Any]) -> None:
        if self._lobby is None:
            raise ActionError("Du bist in keiner Lobby.")
        log.info("Cancelling matchmaking search")
        await self.ctx.lcu.request("DELETE", SEARCH_URI)

"""Lobby: who is in it, start/cancel the search, push when someone joins."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..lcu import LcuError, LcuEvent
from .base import ActionError, Feature, int_arg

log = logging.getLogger(__name__)

LOBBY_URI = "/lol-lobby/v2/lobby"
SEARCH_URI = f"{LOBBY_URI}/matchmaking/search"
POSITIONS_URI = f"{LOBBY_URI}/members/localMember/position-preferences"
INVITE_URI = f"{LOBBY_URI}/invitations"
RECEIVED_URI = "/lol-lobby/v2/received-invitations"
CUSTOM_START_URI = "/lol-lobby/v1/lobby/custom/start-champ-select"
QUEUES_URI = "/lol-game-queues/v1/queues"
FRIENDS_URI = "/lol-chat/v1/friends"
PARTY_TYPE_URI = f"{LOBBY_URI}/partyType"
# open: friends can join without an invitation; closed: invitation only ("privat")
PARTY_TYPES = ("open", "closed")


def member_uri(summoner_id: int, action: str) -> str:
    return f"{LOBBY_URI}/members/{summoner_id}/{action}"
# right after the client starts, its game modes are not ready yet: ask again
QUEUE_RETRY_SECONDS = 5.0
QUEUE_RETRY_TIMES = 60  # 5 minutes
POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY", "FILL", "UNSELECTED")
# Queue groups shown in the app, in this order (TFT is not League)
QUEUE_GROUPS = {
    "kSummonersRift": "Kluft der Beschwörer",
    "kARAM": "ARAM",
    "kAlternativeLeagueGameModes": "Weitere Modi",
    "kJade": "Weitere Modi",
    "kVersusAI": "Gegen KI",
}


def received_uri(invitation_id: str, action: str) -> str:
    return f"{RECEIVED_URI}/{invitation_id}/{action}"


def build_queues(raw: Any) -> list[dict[str, Any]]:
    """Queues a lobby can be opened for right now, sorted like the client's play screen."""
    queues = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict) or not isinstance(q.get("id"), int):
            continue
        if q.get("queueAvailability") != "Available" or not q.get("isVisible") or q.get("isCustom"):
            continue
        if q.get("category") not in ("PvP", "VersusAi") or q.get("gameSelectModeGroup") == "kTeamfightTactics":
            continue
        group_key = "kVersusAI" if q.get("gameSelectCategory") == "kVersusAI" else q.get("gameSelectModeGroup")
        queues.append(
            {
                "id": q["id"],
                "name": q.get("description") or q.get("name") or str(q["id"]),
                "group": QUEUE_GROUPS.get(group_key, "Weitere Modi"),
                "ranked": bool(q.get("isRanked")),
                "positions": bool(q.get("showPositionSelector")),
                "_prio": q.get("gameSelectPriority") or 0,
            }
        )
    order = list(dict.fromkeys(QUEUE_GROUPS.values()))
    queues.sort(key=lambda q: (order.index(q["group"]), -q["_prio"], q["name"]))
    for q in queues:
        del q["_prio"]
    return queues


CUSTOM_NAME_MAX = 30
CUSTOM_PASSWORD_MAX = 20
PRACTICE_ALONE = "practice"  # key of the single-player practice tool entry


def build_custom_modes(raw: Any) -> list[dict[str, Any]]:
    """Custom game modes from the client's custom queues.

    Each mode keeps what POST /lol-lobby/v2/lobby needs in "_config"; the app only sees key and name.
    The practice tool is offered twice: alone (team size 1, like the client's own button) and with others.
    """
    modes = []
    for q in raw if isinstance(raw, list) else []:
        if not isinstance(q, dict) or not isinstance(q.get("id"), int) or not q.get("isCustom"):
            continue
        if q.get("queueAvailability") != "Available" or q.get("gameMode") in (None, "", "TFT"):
            continue
        mutator = (q.get("gameTypeConfig") or {}).get("id")
        if not isinstance(mutator, int) or not isinstance(q.get("mapId"), int):
            continue
        config = {"queue_id": q["id"], "map_id": q["mapId"], "game_mode": q["gameMode"], "mutator_id": mutator, "team_size": 5}
        name = q.get("description") or q.get("name") or str(q["id"])
        if q["gameMode"] == "PRACTICETOOL":
            modes.append({"key": PRACTICE_ALONE, "name": "Übungstool (allein)", "_config": config | {"team_size": 1}})
        modes.append({"key": str(q["id"]), "name": name, "_config": config})
    # practice tool first, then the Rift, then the rest, each by name
    modes.sort(key=lambda m: (m["key"] != PRACTICE_ALONE, m["_config"]["map_id"] != 11, m["name"]))
    return modes


def custom_lobby_body(config: dict[str, Any], name: str, password: str) -> dict[str, Any]:
    return {
        "queueId": config["queue_id"],
        "isCustom": True,
        "customGameLobby": {
            "lobbyName": name,
            "lobbyPassword": password,
            "configuration": {
                "gameMode": config["game_mode"],
                "mapId": config["map_id"],
                "mutators": {"id": config["mutator_id"]},
                "teamSize": config["team_size"],
                "spectatorPolicy": "AllAllowed",
                "gameServerRegion": "",
            },
        },
    }


def build_friends(raw: Any) -> list[dict[str, Any]]:
    """League friends that can be invited: online first, then the rest by name."""
    friends = []
    for f in raw if isinstance(raw, list) else []:
        if not isinstance(f, dict) or not f.get("puuid"):
            continue
        name = f.get("gameName") or f.get("name") or ""
        if name and f.get("gameTag"):
            name = f"{name}#{f['gameTag']}"
        lol = f.get("lol") if isinstance(f.get("lol"), dict) else {}
        availability = f.get("availability") or "offline"
        in_game = lol.get("gameStatus") == "inGame"
        friends.append(
            {
                "puuid": f["puuid"],
                "summoner_id": f.get("summonerId") or 0,
                "name": name,
                "icon": PROFILE_ICON.format(f["icon"]) if isinstance(f.get("icon"), int) and f["icon"] > 0 else "",
                "status": "ingame" if in_game else availability,
                "online": availability not in ("offline", "mobile") and f.get("product") == "league_of_legends",
            }
        )
    friends.sort(key=lambda f: (not f["online"], f["status"] == "ingame", f["name"].lower()))
    return friends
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
    subscriptions = (LOBBY_URI, RECEIVED_URI)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._lobby: dict[str, Any] | None = None
        self._names: dict[str, str] = {}  # puuid -> Riot ID, for members without a name field
        self._queues: list[dict[str, Any]] = []
        self._custom_modes: list[dict[str, Any]] = []
        self._received: list[dict[str, Any]] = []
        self._notified_invites: set[str] = set()
        self._friends: list[dict[str, Any]] = []
        self._queue_retry: asyncio.Task[None] | None = None

    async def on_connect(self) -> None:
        try:
            lobby = await self.ctx.lcu.request("GET", LOBBY_URI)
        except LcuError:
            lobby = None  # 404 LOBBY_NOT_FOUND
        if not await self._load_queues():
            self._start_queue_retry()
        try:
            received = await self.ctx.lcu.request("GET", RECEIVED_URI)
        except LcuError:
            received = []
        await self._set_received(received, notify=False)
        await self._set_lobby(lobby, notify=False)

    async def _load_queues(self, quiet: bool = False) -> bool:
        """Load the game modes; False while the client has none yet (right after its start)."""
        try:
            raw = await self.ctx.lcu.request("GET", QUEUES_URI)
        except LcuError as exc:
            # a freshly started client answers "Missing configuration data" for a while
            (log.debug if quiet else log.warning)("Could not load queues: %s", exc.message)
            return False
        self._queues = build_queues(raw)
        self._custom_modes = build_custom_modes(raw)
        return bool(self._queues)

    def _start_queue_retry(self) -> None:
        if self._queue_retry is None or self._queue_retry.done():
            self._queue_retry = self.spawn(self._retry_queues())

    async def _retry_queues(self) -> None:
        for _ in range(QUEUE_RETRY_TIMES):
            await asyncio.sleep(QUEUE_RETRY_SECONDS)
            if await self._load_queues(quiet=True):
                log.info("Queues loaded (%d modes)", len(self._queues))
                self.ctx.changed()
                return
        log.warning("Queues still not available, giving up until the next connect")

    async def on_disconnect(self) -> None:
        if self._queue_retry is not None:
            self._queue_retry.cancel()
            self._queue_retry = None
        self._received, self._friends = [], []
        await self._set_lobby(None, notify=False)

    async def on_event(self, event: LcuEvent) -> None:
        if event.uri == LOBBY_URI:
            await self._set_lobby(None if event.event_type == "Delete" else event.data, notify=True)
        elif event.uri == RECEIVED_URI:
            await self._set_received(None if event.event_type == "Delete" else event.data, notify=True)

    async def _set_received(self, data: Any, notify: bool) -> None:
        pending = []
        for inv in data if isinstance(data, list) else []:
            if not isinstance(inv, dict) or inv.get("state") != "Pending" or inv.get("isSelfInvite"):
                continue
            inv_id = str(inv.get("invitationId") or "")
            if not inv_id:
                continue
            name = inv.get("fromSummonerName") or ""
            puuid = inv.get("fromPuuid")
            if not name and puuid:
                await self._resolve_puuid(puuid)
                name = self._names.get(puuid, "")
            queue_id = (inv.get("gameConfig") or {}).get("queueId")
            queue = next((q["name"] for q in self._queues if q["id"] == queue_id), "")
            pending.append(
                {"id": inv_id, "from": name or "Jemand", "queue": queue, "can_accept": inv.get("canAcceptInvitation", True) is not False}
            )
        if notify and self.ctx.config.lobby.notify_invite:
            for inv in pending:
                if inv["id"] not in self._notified_invites:
                    self.spawn(self.ctx.notifier.lobby_invite(inv["from"], inv["queue"]))
        self._notified_invites = {inv["id"] for inv in pending}
        self._received = pending
        self.ctx.changed()

    async def _set_lobby(self, lobby: Any, notify: bool) -> None:
        old = self._lobby
        self._lobby = lobby if isinstance(lobby, dict) else None
        if self._lobby is not None:
            await self._resolve_names()
            for inv in self._lobby.get("invitations") or []:
                if isinstance(inv, dict) and not inv.get("toSummonerName") and inv.get("toPuuid"):
                    await self._resolve_puuid(inv["toPuuid"])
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
            if not member_name(m) and puuid:
                await self._resolve_puuid(puuid)

    async def _resolve_puuid(self, puuid: str) -> None:
        if puuid in self._names:
            return
        try:
            summoner = await self.ctx.lcu.request("GET", SUMMONER_BY_PUUID.format(puuid))
        except LcuError:
            summoner = None
        self._names[puuid] = ""  # don't ask again for this player
        if isinstance(summoner, dict):
            self._names[puuid] = member_name({"gameName": summoner.get("gameName"), "tagLine": summoner.get("tagLine")})

    def _display_name(self, m: dict[str, Any]) -> str:
        return member_name(m) or self._names.get(str(m.get("puuid") or ""), "")

    def state(self) -> dict[str, Any]:
        lobby = self._lobby
        custom_modes = [{"key": m["key"], "name": m["name"]} for m in self._custom_modes]
        common = {"queues": self._queues, "custom_modes": custom_modes, "received": self._received}
        if lobby is None:
            return {"active": False, **common}
        config = lobby.get("gameConfig") or {}
        members = [self._member_entry(m) for m in self._members(lobby)]
        me = next((m for m in members if m["me"]), None)
        invitations = [
            {"name": i.get("toSummonerName") or self._names.get(str(i.get("toPuuid") or ""), ""), "state": i.get("state") or ""}
            for i in lobby.get("invitations") or []
            if isinstance(i, dict) and i.get("state") == "Pending"
        ]
        local_member = lobby.get("localMember") or {}
        queue_id = config.get("queueId") or 0
        return {
            **common,
            "active": True,
            "queue_name": next((q["name"] for q in self._queues if q["id"] == queue_id), ""),
            "my_positions": [local_member.get("firstPositionPreference") or "UNSELECTED", local_member.get("secondPositionPreference") or "UNSELECTED"],
            "can_invite": bool(local_member.get("allowedInviteOthers", True)) and not config.get("isLobbyFull"),
            "members": members,
            "size": int(config.get("maxLobbySize") or 0),
            "queue_id": config.get("queueId") or 0,
            "is_custom": bool(config.get("isCustom")),
            "custom": self._custom_state(config) if config.get("isCustom") else None,
            "show_positions": bool(config.get("showPositionSelector")),
            "invitations": invitations,
            "is_leader": bool(me and me["leader"]),
            "can_start": bool(lobby.get("canStartActivity")) and bool(me and me["leader"]),
            # leader rights (the client decides them, e.g. no kicking in some modes)
            "can_kick": bool(local_member.get("allowedKickOthers")),
            "can_toggle_invite": bool(local_member.get("allowedToggleInvite")),
            "party_type": lobby.get("partyType") if lobby.get("partyType") in PARTY_TYPES else "",
        }

    def chat_room(self) -> str:
        """Id of the lobby's chat room (the conversation id is "<this>@...")."""
        lobby = self._lobby or {}
        return str(lobby.get("multiUserChatId") or lobby.get("partyId") or "")

    def member_names(self) -> dict[str, str]:
        """puuid -> Riot ID of the lobby members, for chat messages."""
        return {str(m["puuid"]): self._display_name(m) for m in self._members(self._lobby) if m.get("puuid") and self._display_name(m)}

    def _member_entry(self, m: dict[str, Any]) -> dict[str, Any]:
        icon = m.get("summonerIconId")
        return {
            "name": self._display_name(m),
            "icon": PROFILE_ICON.format(icon) if isinstance(icon, int) and icon > 0 else "",
            "leader": bool(m.get("isLeader")),
            "me": member_key(m) == self._local_key(),
            "positions": [
                p.lower()
                for p in (m.get("firstPositionPreference"), m.get("secondPositionPreference"))
                if isinstance(p, str) and p and p != "UNSELECTED"
            ],
            "bot": bool(m.get("isBot")),
            "bot_champion_id": m.get("botChampionId") or 0,
            "summoner_id": m.get("summonerId") or 0,
            "may_invite": bool(m.get("allowedInviteOthers")),
        }

    def _custom_state(self, config: dict[str, Any]) -> dict[str, Any]:
        """Custom game: both teams (bots included) and spectators."""

        def team(key: str) -> list[dict[str, Any]]:
            return [self._member_entry(m) for m in config.get(key) or [] if isinstance(m, dict)]

        return {
            "name": config.get("customLobbyName") or "",
            "mode": config.get("customMutatorName") or "",
            "team_size": int(config.get("maxTeamSize") or 0),
            "teams": [team("customTeam100"), team("customTeam200")],
            "spectators": team("customSpectators"),
        }

    # --- actions -------------------------------------------------------

    async def action_start_search(self, payload: dict[str, Any]) -> None:
        state = self.state()
        if not state["active"]:
            raise ActionError("Du bist in keiner Lobby.")
        if not state["is_leader"]:
            raise ActionError("Nur der Lobby-Leiter kann die Suche starten.")
        if state["is_custom"]:
            await self._start_custom()
            return
        if not state["can_start"]:
            raise ActionError("Die Suche kann gerade nicht gestartet werden (Positionen gewählt?).")
        log.info("Starting matchmaking search")
        await self.ctx.lcu.request("POST", SEARCH_URI)

    async def _start_custom(self) -> None:
        """Custom games have no matchmaking: the leader starts champ select directly."""
        log.info("Starting custom game champ select")
        result = await self.ctx.lcu.request("POST", CUSTOM_START_URI)
        if isinstance(result, dict) and result.get("success") is False:
            failed = [p for p in result.get("failedPlayers") or [] if isinstance(p, dict)]
            log.warning("Custom game start failed: %s", [p.get("reason") for p in failed])
            reasons = ", ".join(f"{p.get('summonerName') or 'Spieler'}: {p.get('reason') or '?'}" for p in failed)
            raise ActionError("Das Spiel konnte nicht gestartet werden" + (f" ({reasons})." if reasons else "."))

    async def action_create_custom(self, payload: dict[str, Any]) -> None:
        """Open a custom game lobby (name, optional password, mode from the client's custom queues)."""
        if not self._custom_modes:
            await self._load_queues()
        mode = next((m for m in self._custom_modes if m["key"] == payload.get("mode")), None)
        if mode is None:
            raise ActionError("Diesen Modus gibt es gerade nicht.")
        name = str(payload.get("name") or "").strip()
        password = str(payload.get("password") or "").strip()
        if not name:
            raise ActionError("Gib dem Spiel einen Namen.")
        if len(name) > CUSTOM_NAME_MAX or len(password) > CUSTOM_PASSWORD_MAX:
            raise ActionError(f"Name höchstens {CUSTOM_NAME_MAX}, Passwort höchstens {CUSTOM_PASSWORD_MAX} Zeichen.")
        if self._lobby is not None and not self.state()["is_leader"]:
            raise ActionError("Nur der Lobby-Leiter kann den Modus ändern.")
        log.info("Creating custom lobby, mode %s", mode["key"])
        await self.ctx.lcu.request("POST", LOBBY_URI, custom_lobby_body(mode["_config"], name, password))

    def _other_member(self, payload: dict[str, Any]) -> dict[str, Any]:
        """A lobby member other than me, by summoner id; only the leader may manage members."""
        if self._lobby is None:
            raise ActionError("Du bist in keiner Lobby.")
        if not self.state()["is_leader"]:
            raise ActionError("Nur der Lobby-Leiter darf das.")
        summoner_id = int_arg(payload, "summoner_id")
        member = next((m for m in self._members(self._lobby) if m.get("summonerId") == summoner_id), None)
        if member is None or member.get("isBot"):
            raise ActionError("Diesen Spieler gibt es in der Lobby nicht.")
        if member_key(member) == self._local_key():
            raise ActionError("Das geht nicht mit dir selbst.")
        return member

    async def action_promote(self, payload: dict[str, Any]) -> None:
        member = self._other_member(payload)
        log.info("Promoting a lobby member to leader")
        await self.ctx.lcu.request("POST", member_uri(member["summonerId"], "promote"))

    async def action_kick(self, payload: dict[str, Any]) -> None:
        member = self._other_member(payload)
        if not self.state()["can_kick"]:
            raise ActionError("In dieser Lobby kannst du niemanden entfernen.")
        log.info("Kicking a lobby member")
        await self.ctx.lcu.request("POST", member_uri(member["summonerId"], "kick"))

    async def action_set_member_invite(self, payload: dict[str, Any]) -> None:
        """Allow or forbid a member to invite others."""
        member = self._other_member(payload)
        allowed = payload.get("allowed")
        if not isinstance(allowed, bool):
            raise ActionError("Ungültiger Wert.")
        if not self.state()["can_toggle_invite"]:
            raise ActionError("In dieser Lobby lassen sich Einladungsrechte nicht ändern.")
        log.info("%s invite rights for a lobby member", "Granting" if allowed else "Revoking")
        await self.ctx.lcu.request("POST", member_uri(member["summonerId"], "grant-invite" if allowed else "revoke-invite"))

    async def action_set_party_type(self, payload: dict[str, Any]) -> None:
        """Open lobby (friends join freely) or closed lobby (invitation only)."""
        party_type = payload.get("party_type")
        if party_type not in PARTY_TYPES:
            raise ActionError("Ungültige Einstellung.")
        if self._lobby is None:
            raise ActionError("Du bist in keiner Lobby.")
        if not self.state()["is_leader"]:
            raise ActionError("Nur der Lobby-Leiter darf das.")
        log.info("Setting party type to %s", party_type)
        await self.ctx.lcu.request("PUT", PARTY_TYPE_URI, party_type)

    async def action_cancel_search(self, payload: dict[str, Any]) -> None:
        if self._lobby is None:
            raise ActionError("Du bist in keiner Lobby.")
        log.info("Cancelling matchmaking search")
        await self.ctx.lcu.request("DELETE", SEARCH_URI)

    async def action_create_lobby(self, payload: dict[str, Any]) -> None:
        """Open a lobby for a queue, or switch the mode of my lobby."""
        queue_id = int_arg(payload, "queue_id")
        if not self._queues:
            await self._load_queues()
        if queue_id not in {q["id"] for q in self._queues}:
            raise ActionError("Diesen Modus gibt es gerade nicht.")
        if self._lobby is not None and not self.state()["is_leader"]:
            raise ActionError("Nur der Lobby-Leiter kann den Modus ändern.")
        log.info("Creating lobby for queue %s", queue_id)
        await self.ctx.lcu.request("POST", LOBBY_URI, {"queueId": queue_id})

    async def action_leave_lobby(self, payload: dict[str, Any]) -> None:
        if self._lobby is None:
            raise ActionError("Du bist in keiner Lobby.")
        log.info("Leaving lobby")
        await self.ctx.lcu.request("DELETE", LOBBY_URI)

    async def action_set_positions(self, payload: dict[str, Any]) -> None:
        first, second = payload.get("first"), payload.get("second")
        if first not in POSITIONS or second not in POSITIONS:
            raise ActionError("Ungültige Position.")
        if first == second and first not in ("FILL", "UNSELECTED"):
            raise ActionError("Wähle zwei verschiedene Positionen.")
        if first == "FILL":
            second = "UNSELECTED"  # like the client: fill needs no second choice
        if self._lobby is None:
            raise ActionError("Du bist in keiner Lobby.")
        await self.ctx.lcu.request("PUT", POSITIONS_URI, {"firstPreference": first, "secondPreference": second})

    async def action_friends(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Friends list for the invite dialog (loaded on demand, not part of the live state)."""
        self._friends = build_friends(await self.ctx.lcu.request("GET", FRIENDS_URI))
        return self._friends

    async def action_invite(self, payload: dict[str, Any]) -> None:
        puuid = payload.get("puuid")
        friend = next((f for f in self._friends if f["puuid"] == puuid), None)
        if friend is None:
            raise ActionError("Diesen Freund kenne ich nicht, lade die Freundesliste neu.")
        if self._lobby is None:
            raise ActionError("Erstelle zuerst eine Lobby.")
        if not self.state()["can_invite"]:
            raise ActionError("Du darfst in diese Lobby gerade niemanden einladen.")
        log.info("Inviting a friend")
        await self.ctx.lcu.request("POST", INVITE_URI, [{"toSummonerId": friend["summoner_id"], "toPuuid": friend["puuid"]}])

    async def _answer_invite(self, payload: dict[str, Any], answer: str) -> None:
        inv_id = payload.get("id")
        if not any(inv["id"] == inv_id for inv in self._received):
            raise ActionError("Diese Einladung gibt es nicht mehr.")
        log.info("Invitation %s", answer)
        await self.ctx.lcu.request("POST", received_uri(str(inv_id), answer))

    async def action_accept_invite(self, payload: dict[str, Any]) -> None:
        await self._answer_invite(payload, "accept")

    async def action_decline_invite(self, payload: dict[str, Any]) -> None:
        await self._answer_invite(payload, "decline")

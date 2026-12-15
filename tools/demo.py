"""Demo mode: try the web app without a real match.

Simulates a lobby (a friend joins), the search, a ready check and a ranked
draft champ select (or ARAM with --aram). Champion names, icons and skins are
taken from the running League client if available (read-only).

Usage: python tools/demo.py [--aram]   (then open the printed URL)
"""

from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import random
import ssl
import sys
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402

from lolqpop.config import ConfigError, ensure_config_file, load_config  # noqa: E402
from lolqpop.controller import Controller  # noqa: E402
from lolqpop.features import FEATURES  # noqa: E402
from lolqpop.lcu import ConnectionStatus, EventBus, LcuError, LcuEvent, find_credentials  # noqa: E402
from lolqpop.https import ensure_server_cert  # noqa: E402
from lolqpop.notify import MultiNotifier, WebPush, WebPushNotifier  # noqa: E402
from lolqpop.web import create_app  # noqa: E402

DEMO_PORT = 8766
DEMO_HTTPS_PORT = 8768
ROOT = Path(__file__).resolve().parent.parent

FALLBACK_CHAMPS = [
    {"id": 103, "name": "Ahri", "alias": "Ahri"},
    {"id": 222, "name": "Jinx", "alias": "Jinx"},
    {"id": 99, "name": "Lux", "alias": "Lux"},
    {"id": 238, "name": "Zed", "alias": "Zed"},
    {"id": 157, "name": "Yasuo", "alias": "Yasuo"},
    {"id": 412, "name": "Thresh", "alias": "Thresh"},
]
FALLBACK_POSITIONS = {str(i): {"recommendedPositions": p} for i, p in {
    103: ["MIDDLE"], 222: ["BOTTOM"], 99: ["MIDDLE", "UTILITY"], 238: ["MIDDLE"], 157: ["MIDDLE", "TOP"], 412: ["UTILITY"]}.items()}
FALLBACK_QUEUES = [
    {"id": i, "description": n, "queueAvailability": "Available", "isVisible": True, "isCustom": False, "category": "PvP",
     "gameSelectModeGroup": g, "gameSelectCategory": "kPvP", "showPositionSelector": pos}
    for i, n, g, pos in [(400, "Draft Pick", "kSummonersRift", True), (420, "Ranked Solo/Duo", "kSummonersRift", True),
                         (450, "ARAM", "kARAM", False)]
]
# Made-up friends (the real friend list is never used in the demo)
DEMO_FRIENDS = [
    {"puuid": "demo-f1", "summonerId": 11, "gameName": "Buddy", "gameTag": "EUW", "availability": "chat",
     "product": "league_of_legends", "icon": 588, "lol": {"gameStatus": "outOfGame"}},
    {"puuid": "demo-f2", "summonerId": 12, "gameName": "Kumpel", "gameTag": "EUW", "availability": "away",
     "product": "league_of_legends", "icon": 29, "lol": {}},
    {"puuid": "demo-f3", "summonerId": 13, "gameName": "Zocker", "gameTag": "EUW", "availability": "dnd",
     "product": "league_of_legends", "icon": 7, "lol": {"gameStatus": "inGame"}},
    {"puuid": "demo-f4", "summonerId": 14, "gameName": "Schläfer", "gameTag": "EUW", "availability": "offline", "product": "", "icon": 1},
]
FALLBACK_SPELLS = [
    {"id": i, "name": n, "gameModes": ["CLASSIC"], "iconPath": ""}
    for i, n in [(4, "Flash"), (14, "Ignite"), (12, "Teleport"), (7, "Heal"), (3, "Exhaust"), (11, "Smite")]
]


class RealClientAssets:
    """Read-only access to the real client for game data and icons."""

    def __init__(self) -> None:
        creds = find_credentials(r"C:\Riot Games\League of Legends\lockfile")
        self.base = creds.base_url if creds else None
        self.auth = "Basic " + base64.b64encode(f"riot:{creds.password}".encode()).decode() if creds else ""
        self.ctx = ssl._create_unverified_context()

    def get(self, path: str) -> tuple[bytes, str]:
        if not self.base:
            raise LcuError("Kein Client für Icons", 404)
        req = urllib.request.Request(self.base + path, headers={"Authorization": self.auth})
        try:
            with urllib.request.urlopen(req, context=self.ctx, timeout=5) as resp:
                return resp.read(), resp.headers.get_content_type()
        except Exception as exc:
            raise LcuError(str(exc), 404) from exc


def make_session(champ_ids: list[int]) -> dict[str, Any]:
    names = ["Ally1", "Ally2", "Me", "Ally4", "Ally5"]
    positions = ["top", "jungle", "middle", "bottom", "utility"]
    my_team = [
        {"cellId": i, "assignedPosition": positions[i], "championId": 0, "championPickIntent": 0,
         "gameName": names[i], "tagLine": "EUW", "spell1Id": 4, "spell2Id": 14 if i == 2 else 12,
         "puuid": "demo-me" if i == 2 else f"demo-ally{i}"}
        for i in range(5)
    ]
    their_team = [{"cellId": 5 + i, "assignedPosition": "", "championId": 0, "championPickIntent": 0,
                   "gameName": "", "spell1Id": 0, "spell2Id": 0} for i in range(5)]
    ban_actions = [
        {"id": i + 1, "actorCellId": i, "championId": 0, "completed": False, "isAllyAction": i < 5,
         "isInProgress": True, "type": "ban"}
        for i in range(10)
    ]
    pick_order = [0, 5, 6, 1, 2, 7, 8, 3, 4, 9]
    pick_groups = [[p] for p in pick_order]
    picks = [
        [{"id": 100 + cell, "actorCellId": cell, "championId": 0, "completed": False,
          "isAllyAction": cell < 5, "isInProgress": False, "type": "pick"}]
        for [cell] in pick_groups
    ]
    return {
        "gameId": 1,
        "localPlayerCellId": 2,
        "isCustomGame": False,
        "timer": {"phase": "BAN_PICK", "adjustedTimeLeftInPhase": 30000, "totalTimeInPhase": 30000},
        "bans": {"myTeamBans": [], "theirTeamBans": []},
        "actions": [ban_actions, *picks],
        "myTeam": my_team,
        "theirTeam": their_team,
        # swaps with teammates (states are kept up to date in DemoLcu.update_swaps)
        "trades": [{"id": 200 + c, "cellId": c, "state": "INVALID"} for c in (0, 1, 3, 4)],
        "positionSwaps": [{"id": 300 + c, "cellId": c, "state": "AVAILABLE"} for c in (0, 1, 3, 4)],
        "pickOrderSwaps": [{"id": 400 + c, "cellId": c, "state": "AVAILABLE"} for c in (0, 1, 3, 4)],
    }


class DemoLcu:
    """Pretends to be the LCU. Bots act a moment after their turn starts."""

    def __init__(self, bus: EventBus, assets: RealClientAssets, champs: list[dict], spells: list[dict]) -> None:
        self.status = ConnectionStatus.CONNECTED
        self.bus = bus
        self.assets = assets
        self.champs = champs
        self.spells = spells
        self.champ_ids = [c["id"] for c in champs if c["id"] < 10000]
        self.ready_check: dict[str, Any] | None = None
        self.session: dict[str, Any] | None = None
        self.phase = "Lobby"
        self.turn_deadline = 0.0
        self.aram = "--aram" in sys.argv
        self.searching = False
        self.lobby: dict[str, Any] | None = make_lobby()
        self.received: list[dict] = []
        queues = self._load_json("/lol-game-queues/v1/queues")  # read-only from the real client
        self.queues = queues if isinstance(queues, list) else FALLBACK_QUEUES
        self.rerolls = 2
        self.chat_id = ""
        self.game_id = 1000
        self.eog: dict | None = None
        self.dodged = False
        self.chat: list[dict] = []
        self.lobby_chat: list[dict] = []
        # Rune pages: copied once from the real client (read-only), then changed only in memory
        self.rune_pages = self._load_json("/lol-perks/v1/pages") or []
        self.rune_pages = [p for p in self.rune_pages if not p.get("isTemporary")]

    def _load_json(self, path: str) -> Any:
        try:
            return json.loads(self.assets.get(path)[0])
        except (LcuError, ValueError):
            return None

    def start_turn(self, seconds: float) -> None:
        self.turn_deadline = asyncio.get_running_loop().time() + seconds
        self.session["timer"]["totalTimeInPhase"] = int(seconds * 1000)

    async def emit(self, uri: str, data: Any, event_type: str = "Update") -> None:
        await self.bus.publish(LcuEvent(uri, event_type, data))

    async def request(self, method: str, path: str, body: Any = None) -> Any:
        if path == "/lol-game-data/assets/v1/champion-summary.json":
            return self.champs
        if path == "/lol-perks/v1/recommended-champion-positions":
            return self._load_json(path) or FALLBACK_POSITIONS  # read-only from the real client
        if path == "/lol-game-data/assets/v1/summoner-spells.json":
            return self.spells
        if path == "/lol-gameflow/v1/gameflow-phase":
            return self.phase
        if path == "/lol-matchmaking/v1/ready-check":
            if self.ready_check is None:
                raise LcuError("Not attached to a matchmaking queue.", 404)
            return self.ready_check
        if path == "/lol-matchmaking/v1/ready-check/accept":
            if self.ready_check is None:
                raise LcuError("Not attached to a matchmaking queue.", 404)
            self.ready_check["playerResponse"] = "Accepted"
            await self.emit("/lol-matchmaking/v1/ready-check", self.ready_check)
            asyncio.get_running_loop().call_later(1.5, lambda: asyncio.ensure_future(self.start_champ_select()))
            return None
        if path == "/lol-matchmaking/v1/ready-check/decline":
            if self.ready_check is None:
                raise LcuError("Not attached to a matchmaking queue.", 404)
            self.ready_check["playerResponse"] = "Declined"
            await self.emit("/lol-matchmaking/v1/ready-check", self.ready_check)
            return None
        if path == "/lol-lobby-team-builder/champ-select/v1/subset-champion-list":
            if self.session and self.session.get("suggestions") and self.current_group():
                return self.session["suggestions"]
            raise LcuError("There is no available pickable subset champion data", 404)
        if path == "/lol-lobby/v2/lobby":
            return await self.lobby_request(method, body)
        if path == "/lol-lobby/v2/lobby/partyType" and self.lobby is not None:
            self.lobby["partyType"] = body
            await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
            return None
        if path.startswith("/lol-lobby/v2/lobby/members/") and self.lobby is not None:
            return await self.member_request(path)
        if path == "/lol-lobby/v1/lobby/custom/start-champ-select":
            self.searching = True  # the run loop skips matchmaking and the ready check for custom games
            return {"success": True, "failedPlayers": []}
        if path == "/lol-lobby/v2/lobby/members/localMember/position-preferences":
            me = self.lobby["localMember"]
            me["firstPositionPreference"], me["secondPositionPreference"] = body["firstPreference"], body["secondPreference"]
            self.lobby["members"][0] = me
            await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
            return None
        if path == "/lol-lobby/v2/lobby/invitations":
            for inv in body:
                friend = next(f for f in DEMO_FRIENDS if f["puuid"] == inv["toPuuid"])
                self.lobby["invitations"].append({"toSummonerName": f"{friend['gameName']}#{friend['gameTag']}", "toPuuid": friend["puuid"], "state": "Pending"})
                asyncio.get_running_loop().call_later(3, lambda f=friend: asyncio.ensure_future(self.member_joins(f)))
            await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
            return body
        if path == "/lol-lobby/v2/received-invitations":
            return copy.deepcopy(self.received)
        if path.startswith("/lol-lobby/v2/received-invitations/"):
            inv_id, answer = path.split("/")[-2:]
            self.received = [r for r in self.received if r["invitationId"] != inv_id]
            await self.emit("/lol-lobby/v2/received-invitations", copy.deepcopy(self.received))
            if answer == "accept":
                host = {"puuid": "demo-host", "gameName": "Host", "gameTag": "EUW", "isLeader": True, "summonerIconId": 4568,
                        "firstPositionPreference": "UNSELECTED", "secondPositionPreference": "UNSELECTED"}
                me = make_lobby()["localMember"] | {"isLeader": False}
                self.lobby = make_lobby() | {"partyId": "host-party", "members": [host, me], "localMember": me, "invitations": []}
                self.lobby["gameConfig"]["queueId"] = 450
                self.lobby["gameConfig"]["showPositionSelector"] = False
                self.lobby["canStartActivity"] = False
                await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
            return None
        if path == "/lol-chat/v1/me":
            return {"puuid": "demo-me"}
        if path == "/lol-chat/v1/conversations":
            if self.phase == "EndOfGame":
                return [{"id": self.chat_id, "type": "postGame"}]
            if self.session:
                return [{"id": self.chat_id, "type": "championSelect"}]
            return [{"id": self.lobby_chat_id(), "type": "customGame"}] if self.lobby else []
        if path.startswith("/lol-chat/v1/conversations/") and path.endswith("/messages"):
            if not self.session and self.phase != "EndOfGame":
                if self.lobby and unquote(path.split("/")[4]) == self.lobby_chat_id():
                    return await self.lobby_chat_request(method, body)
                raise LcuError("Conversation not found", 404)
            if method == "POST":
                await self.chat_message("demo-me", body["body"], force=True)
                asyncio.get_running_loop().call_later(2, lambda: asyncio.ensure_future(self.chat_message("demo-ally0", "ok 👍")))
                return None
            return copy.deepcopy(self.chat)
        if path == "/lol-end-of-game/v1/eog-stats-block":
            if self.phase != "EndOfGame":
                raise LcuError("No end of game stats", 404)
            return self.eog
        if path == "/lol-lobby/v2/play-again":
            self.phase = "Lobby"  # the run loop continues in the lobby
            await self.emit("/lol-end-of-game/v1/eog-stats-block", None, "Delete")
            return None
        if path == "/lol-game-queues/v1/queues":
            return self.queues
        if path == "/lol-chat/v1/friends":
            return DEMO_FRIENDS
        if path == "/lol-lobby/v2/lobby/matchmaking/search":
            self.searching = method == "POST"
            self.phase = "Matchmaking" if self.searching else "Lobby"
            await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
            await self.emit("/lol-matchmaking/v1/search", {"searchState": "Searching", "timeInQueue": 0, "estimatedQueueTime": 95} if self.searching else None, "Update" if self.searching else "Delete")
            return None
        if path == "/lol-summoner/v1/current-summoner/rerollPoints":
            return {"numberOfRolls": self.rerolls, "maxRolls": 2}
        if path == "/lol-lobby-team-builder/champ-select/v1/session/quit" or (
            path.startswith("/lol-login/v1/session/invoke") and "quitV2" in path
        ):
            if self.session:
                self.session = None  # run_champ_select notices and ends
                self.dodged = True
            return None
        if path.startswith("/lol-perks/v1/"):
            return await self.perks_request(method, path, body)
        if path.startswith("/lol-champ-select/v1/"):
            return await self.champ_select_request(method, path, body)
        raise LcuError("Not found", 404)

    async def get_bytes(self, path: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self.assets.get, path)

    # --- scenario -----------------------------------------------------------

    async def lobby_request(self, method: str, body: Any) -> Any:
        if method == "GET":
            if self.lobby is None:
                raise LcuError("LOBBY_NOT_FOUND", 404)
            return copy.deepcopy(self.lobby)
        if method == "DELETE":
            self.lobby = None
            self.searching = False
            await self.emit("/lol-lobby/v2/lobby", None, "Delete")
            asyncio.get_running_loop().call_later(6, lambda: asyncio.ensure_future(self.invite_me()))
            return None
        # POST: create a lobby or change its mode
        if self.lobby is None:
            self.lobby = make_lobby()
            self.lobby["invitations"] = []
        queue = next((q for q in self.queues if q["id"] == body["queueId"]), {})
        config = make_lobby()["gameConfig"] | {"queueId": body["queueId"], "showPositionSelector": bool(queue.get("showPositionSelector"))}
        custom = body.get("customGameLobby")
        if custom:  # custom game: two teams, me alone in team 1, a bot in team 2
            team_size = custom["configuration"]["teamSize"]
            config |= {"isCustom": True, "showPositionSelector": False, "maxLobbySize": team_size * 2, "maxTeamSize": team_size,
                       "customLobbyName": custom["lobbyName"], "customMutatorName": queue.get("description", ""),
                       "customTeam100": [self.lobby["localMember"]],
                       "customTeam200": [{"isBot": True, "botChampionId": 22, "summonerName": "Ashe Bot"}] if team_size > 1 else [],
                       "customSpectators": []}
        self.lobby["gameConfig"] = config
        await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
        return copy.deepcopy(self.lobby)

    async def member_request(self, path: str) -> Any:
        """Leader rights: promote, kick, grant/revoke invite (like the client, the result comes as a lobby update)."""
        _, summoner_id, action = path.rsplit("/", 2)
        member = next((m for m in self.lobby["members"] if str(m.get("summonerId")) == summoner_id), None)
        if member is None:
            raise LcuError("Member not found", 404)
        me = self.lobby["localMember"]
        if action == "kick":
            self.lobby["members"].remove(member)
            for key in ("customTeam100", "customTeam200", "customSpectators"):
                if key in self.lobby["gameConfig"]:
                    self.lobby["gameConfig"][key] = [m for m in self.lobby["gameConfig"][key] if m is not member]
        elif action == "promote":
            member["isLeader"], me["isLeader"] = True, False
            me["allowedKickOthers"] = me["allowedToggleInvite"] = False
        elif action in ("grant-invite", "revoke-invite"):
            member["allowedInviteOthers"] = action == "grant-invite"
        self.lobby["members"][0] = me
        await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
        return int(summoner_id)

    def lobby_chat_id(self) -> str:
        return f"{self.lobby['partyId']}@lol-pre-game.eu1.pvp.net"

    async def lobby_chat_request(self, method: str, body: Any) -> Any:
        """Lobby chat: my message, a friend answers a moment later."""
        if method == "GET":
            return copy.deepcopy(self.lobby_chat)

        async def add(puuid: str, text: str) -> None:
            if self.lobby is None:
                return
            msg = {"id": f"l{len(self.lobby_chat) + 1}", "type": "groupchat", "fromPuuid": puuid, "body": text, "timestamp": ""}
            self.lobby_chat.append(msg)
            await self.emit(f"/lol-chat/v1/conversations/{quote(self.lobby_chat_id(), safe='')}/messages/{msg['id']}", msg, "Create")

        await add("demo-me", body["body"])
        others = [m for m in self.lobby["members"] if m.get("puuid") != "demo-me"]
        if others:
            asyncio.get_running_loop().call_later(2, lambda: asyncio.ensure_future(add(others[0]["puuid"], "bin dabei 👍")))
        return None

    async def chat_message(self, puuid: str, body: str, kind: str = "chat", force: bool = False) -> None:
        if not self.session and not force:
            return
        msg = {"id": f"m{len(self.chat) + 1}", "type": kind, "fromPuuid": puuid, "body": body, "timestamp": ""}
        self.chat.append(msg)
        await self.emit(f"/lol-chat/v1/conversations/{quote(self.chat_id, safe='')}/messages/{msg['id']}", msg, "Create")

    async def member_joins(self, friend: dict) -> None:
        if self.lobby is None:
            return
        self.lobby["invitations"] = [i for i in self.lobby["invitations"] if i["toPuuid"] != friend["puuid"]]
        member = {"puuid": friend["puuid"], "summonerId": friend["summonerId"], "allowedInviteOthers": False,
                  "gameName": friend["gameName"], "gameTag": friend["gameTag"],
                  "isLeader": False, "summonerIconId": friend["icon"],
                  "firstPositionPreference": "UTILITY", "secondPositionPreference": "BOTTOM"}
        self.lobby["members"].append(member)
        config = self.lobby["gameConfig"]
        if config.get("isCustom"):
            team = "customTeam100" if len(config["customTeam100"]) < config["maxTeamSize"] else "customTeam200"
            config[team].append(member)
        await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))

    async def invite_me(self) -> None:
        """A friend invites me a moment after I left my lobby."""
        if self.lobby is not None:
            return
        self.received = [{"invitationId": "demo-inv", "fromPuuid": "demo-host", "fromSummonerName": "Host#EUW",
                          "state": "Pending", "canAcceptInvitation": True, "gameConfig": {"queueId": 450}}]
        await self.emit("/lol-lobby/v2/received-invitations", copy.deepcopy(self.received))

    async def run(self) -> None:
        asyncio.ensure_future(self.friend_joins())
        while True:
            while self.lobby is None:  # left: wait for a new lobby (created in the app or invitation)
                if self.phase != "None":
                    self.phase = "None"
                    await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
                await asyncio.sleep(0.3)
            self.phase = "Lobby"
            await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
            await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
            self.searching = False
            while not self.searching and self.lobby is not None:  # "Suche starten" in the app
                await asyncio.sleep(0.3)
            if self.lobby is None:
                continue
            if (self.lobby or {}).get("gameConfig", {}).get("isCustom"):
                self.searching = False
                await self.start_champ_select()
                await self.run_champ_select_and_game()
                continue
            await asyncio.sleep(3)
            if not self.searching:
                continue
            self.searching = False
            await self.emit("/lol-matchmaking/v1/search", None, "Delete")
            self.phase = "ReadyCheck"
            await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
            self.ready_check = {"state": "InProgress", "playerResponse": "None", "timer": 0.0}
            for t in range(13):
                if self.ready_check["playerResponse"] != "None" or self.session:
                    break
                self.ready_check["timer"] = float(t)
                await self.emit("/lol-matchmaking/v1/ready-check", self.ready_check)
                await asyncio.sleep(1)
            while self.ready_check and self.ready_check["playerResponse"] == "Accepted" and not self.session:
                await asyncio.sleep(0.2)
            await self.run_champ_select_and_game()
            self.ready_check = None
            await self.emit("/lol-matchmaking/v1/ready-check", None, "Delete")

    async def run_champ_select_and_game(self) -> None:
        if self.session:
            self.dodged = False
            me = self.session["myTeam"][2]
            await self.run_champ_select()
            if not self.dodged:
                await self.play_game(me)

    async def play_game(self, me: dict) -> None:
        """A very short "game", then the result screen with post game chat."""
        import random

        self.phase = "InProgress"
        await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
        await asyncio.sleep(4)
        self.game_id += 1
        my_champ = me["championId"] or random.choice(self.champ_ids)

        def player(name, champ, local=False):
            return {"riotIdGameName": name, "riotIdTagLine": "EUW", "championId": champ, "isLocalPlayer": local,
                    "stats": {"CHAMPIONS_KILLED": random.randint(0, 12), "NUM_DEATHS": random.randint(0, 9),
                              "ASSISTS": random.randint(0, 15), "MINIONS_KILLED": random.randint(20, 220),
                              "NEUTRAL_MINIONS_KILLED": random.randint(0, 30),
                              "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS": random.randint(5000, 40000), "GOLD_EARNED": random.randint(7000, 16000)}}

        win = random.random() < 0.5
        champs = random.sample(self.champ_ids, 9)
        allies = [player("Me", my_champ, True)] + [player(f"Ally{i}", c) for i, c in enumerate(champs[:4], 1)]
        for i, p in enumerate(allies):
            p["puuid"] = "demo-me" if i == 0 else f"demo-ally{i - 1}"
        enemies = [player(f"Enemy{i}", c) for i, c in enumerate(champs[4:], 1)]
        self.eog = {"gameId": self.game_id, "gameLength": random.randint(1200, 2400), "gameMode": "CLASSIC",
                    "gameEndedInEarlySurrender": False,
                    "teams": [{"isPlayerTeam": True, "isWinningTeam": win, "players": allies},
                              {"isPlayerTeam": False, "isWinningTeam": not win, "players": enemies}]}
        self.post_chat_id = f"{self.game_id}-eog@lol-post-game.eu1.pvp.net"
        self.chat_id, self.chat = self.post_chat_id, []
        self.phase = "EndOfGame"
        await self.emit("/lol-gameflow/v1/session", {"gameData": {"gameId": self.game_id, "queue": {}}, "map": {}})
        await self.emit("/lol-chat/v1/conversations/" + self.post_chat_id, {"id": self.post_chat_id, "type": "postGame"}, "Create")
        await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
        await self.emit("/lol-end-of-game/v1/eog-stats-block", self.eog, "Create")
        asyncio.get_running_loop().call_later(3, lambda: asyncio.ensure_future(self.chat_message("demo-ally0", "gg wp", force=True)))
        while self.phase == "EndOfGame":  # until "Erneut spielen"
            await asyncio.sleep(0.3)

    async def friend_joins(self) -> None:
        await asyncio.sleep(6)
        if self.lobby is None:
            return
        self.lobby["members"].append(
            {"puuid": "demo-friend", "summonerId": 10, "allowedInviteOthers": False, "gameName": "Buddy", "gameTag": "EUW", "isLeader": False, "summonerIconId": 588,
             "firstPositionPreference": "UTILITY", "secondPositionPreference": "BOTTOM"}
        )
        self.lobby["invitations"] = []
        await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))

    async def start_champ_select(self) -> None:
        if self.session:
            return
        self.ready_check = None
        await self.emit("/lol-matchmaking/v1/ready-check", None, "Delete")
        self.phase = "ChampSelect"
        await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
        self.session = make_aram_session(self.champ_ids) if self.aram else make_session(self.champ_ids)
        room = f"demo-room-{random.randint(1000, 9999)}"
        self.session.update(id=room, chatDetails={"multiUserChatId": room})
        self.chat_id = f"{room}@lol-champ-select.eu1.pvp.net"
        self.chat = []
        self.start_turn(30)
        await self.push_session()
        await self.emit(f"/lol-chat/v1/conversations/{self.chat_id}", {"id": self.chat_id, "type": "championSelect"}, "Create")
        for cell in (0, 1):
            await self.chat_message(f"demo-ally{cell}", "joined_room", "system")
        asyncio.get_running_loop().call_later(4, lambda: asyncio.ensure_future(self.chat_message("demo-ally1", "ich geh jungle")))

    def taken(self) -> set[int]:
        return {a["championId"] for g in self.session["actions"] for a in g if a["completed"] and a["championId"]}

    def available(self) -> list[int]:
        taken = self.taken()
        return [c for c in self.champ_ids if c not in taken]

    async def push_session(self) -> None:
        if not self.session:
            return
        left = max(0.0, self.turn_deadline - asyncio.get_running_loop().time())
        self.session["timer"]["adjustedTimeLeftInPhase"] = int(left * 1000)
        self.update_swaps()
        await self.emit("/lol-champ-select/v1/session", copy.deepcopy(self.session))

    def team_member(self, cell: int) -> dict:
        return next(p for p in self.session["myTeam"] if p["cellId"] == cell)

    def update_swaps(self) -> None:
        """Like the client: champions can be traded once both have locked; roles until the picks are done."""
        me = self.team_member(self.session["localPlayerCellId"])
        final = self.session["timer"]["phase"] == "FINALIZATION"
        for t in self.session.get("trades", []):
            if t["state"] not in ("SENT", "RECEIVED"):
                both = me["championId"] and self.team_member(t["cellId"])["championId"] and self.locked(t["cellId"]) and self.locked(me["cellId"])
                t["state"] = "AVAILABLE" if both else "INVALID"
        for t in self.session.get("positionSwaps", []):
            if t["state"] not in ("SENT", "RECEIVED"):
                t["state"] = "INVALID" if final else "AVAILABLE"
        for t in self.session.get("pickOrderSwaps", []):
            if t["state"] not in ("SENT", "RECEIVED"):  # only while both picks are still to come
                t["state"] = "AVAILABLE" if self.pick_is_open(me["cellId"]) and self.pick_is_open(t["cellId"]) else "INVALID"

    def pick_is_open(self, cell: int) -> bool:
        return any(a["type"] == "pick" and a["actorCellId"] == cell and not a["completed"] and not a["isInProgress"]
                   for g in self.session["actions"] for a in g)

    def locked(self, cell: int) -> bool:
        if self.session.get("benchEnabled"):
            return True
        return any(a["type"] == "pick" and a["actorCellId"] == cell and a["completed"] for g in self.session["actions"] for a in g)

    def do_swap(self, kind: str, cell: int) -> None:
        a, b = self.team_member(self.session["localPlayerCellId"]), self.team_member(cell)
        if kind == "trades":
            a["championId"], b["championId"] = b["championId"], a["championId"]
            a["selectedSkinId"] = a["championId"] * 1000
            for g in self.session["actions"]:
                for act in g:
                    if act["type"] == "pick" and act["actorCellId"] in (a["cellId"], b["cellId"]):
                        act["championId"] = a["championId"] if act["actorCellId"] == a["cellId"] else b["championId"]
        elif kind == "pickOrderSwaps":
            other = {a["cellId"]: b["cellId"], b["cellId"]: a["cellId"]}
            for g in self.session["actions"]:
                for act in g:
                    if act["type"] == "pick" and act["actorCellId"] in other:
                        act["actorCellId"] = other[act["actorCellId"]]
        else:
            a["assignedPosition"], b["assignedPosition"] = b["assignedPosition"], a["assignedPosition"]

    async def swap_request(self, path: str) -> None:
        kind = "trades" if "/champion-swaps/" in path else "pickOrderSwaps" if "/pick-order-swaps/" in path else "positionSwaps"
        swap_id, verb = int(path.rsplit("/", 2)[1]), path.rsplit("/", 1)[1]
        swap = next((t for t in self.session.get(kind, []) if t["id"] == swap_id), None)
        if swap is None:
            raise LcuError("Swap not found", 404)
        if verb == "request":
            swap["state"] = "SENT"

            async def answer() -> None:  # the teammate says yes after a moment
                await asyncio.sleep(2)
                if self.session and swap["state"] == "SENT":
                    self.do_swap(kind, swap["cellId"])
                    swap["state"] = "ACCEPTED"
                    await self.push_session()
            asyncio.ensure_future(answer())
        elif verb == "accept":
            self.do_swap(kind, swap["cellId"])
            swap["state"] = "ACCEPTED"
        else:  # decline / cancel
            swap["state"] = "AVAILABLE"
        await self.push_session()

    def offer_trade(self, kind: str, cell: int) -> None:
        """A teammate asks me (once per champ select)."""
        swap = next((t for t in self.session.get(kind, []) if t["cellId"] == cell), None)
        if swap and swap["state"] == "AVAILABLE":
            swap["state"] = "RECEIVED"

    def current_group(self) -> list[dict] | None:
        for group in self.session["actions"]:
            if any(not a["completed"] for a in group):
                return group
        return None

    async def run_champ_select(self) -> None:
        import random

        if self.aram:
            self.start_turn(20)
            for _ in range(40):  # start choice: up to 20 s, then champions are assigned
                await asyncio.sleep(0.5)
                if not self.session or self.session["actions"][0][2]["completed"]:
                    break
                await self.push_session()
            if self.session:
                for a in self.session["actions"][0]:
                    if not a["completed"]:
                        pool = self.session["suggestions"] if a["actorCellId"] == 2 else self.available()
                        a["championId"] = a["championId"] or random.choice(pool)
                        a["completed"], a["isInProgress"] = True, False
                        self.sync_team(a)
                rest = [c for c in self.available() if c not in self.session["suggestions"]]
                self.session["benchChampions"] = [{"championId": c, "isPriority": False} for c in random.sample(rest, 3)]
                self.session["timer"]["phase"] = "FINALIZATION"
                self.session["trades"] = [{"id": 200 + c, "cellId": c, "state": "AVAILABLE"} for c in (0, 1, 3, 4)]
                self.session["positionSwaps"] = self.session["pickOrderSwaps"] = []
            self.start_turn(45)
            for i in range(90):
                if not self.session:
                    break
                if i == 10:
                    self.update_swaps()
                    self.offer_trade("trades", 3)  # a teammate wants my random champion
                await asyncio.sleep(0.5)
                await self.push_session()
            self.session = None
            await self.emit("/lol-champ-select/v1/session", None, "Delete")
            return
        # planning phase like the real client: the first bans are already "in progress"
        # but can only be completed in BAN_PICK; picks can be declared as intent
        self.session["timer"]["phase"] = "PLANNING"
        for a in self.session["actions"][0]:
            a["isInProgress"] = True
        self.start_turn(12)
        for i in range(24):
            if not self.session:
                break
            await asyncio.sleep(0.5)
            if i == 6:
                self.update_swaps()
                self.offer_trade("positionSwaps", 1)  # jungle wants my role
            if i == 14:
                self.update_swaps()
                self.offer_trade("pickOrderSwaps", 4)  # support wants to pick earlier
            await self.push_session()
        if self.session:
            self.session["timer"]["phase"] = "BAN_PICK"
        while self.session:
            group = self.current_group()
            if group is None:
                self.session["timer"]["phase"] = "FINALIZATION"
                self.start_turn(20)
                for i in range(40):
                    if not self.session:
                        break
                    if i == 4:
                        self.update_swaps()
                        self.offer_trade("trades", 0)  # top wants my champion
                    await asyncio.sleep(0.5)
                    await self.push_session()
                break
            for a in group:
                a["isInProgress"] = not a["completed"]
            self.start_turn(30)
            await self.push_session()
            for _ in range(60):  # up to 30 s per turn
                await asyncio.sleep(0.5)
                if not self.session:  # left (dodge)
                    break
                for a in group:
                    if a["actorCellId"] != 2 and not a["completed"] and random.random() < 0.15:
                        a["championId"] = random.choice(self.available())
                        a["completed"], a["isInProgress"] = True, False
                        self.sync_team(a)
                        await self.push_session()
                if all(a["completed"] for a in group):
                    break
            if not self.session:
                break
            for a in group:  # time ran out: complete whatever is left
                if not a["completed"]:
                    a["completed"], a["isInProgress"] = True, False
                    if a["type"] == "pick" and not a["championId"]:
                        a["championId"] = random.choice(self.available())
                    self.sync_team(a)
            await self.push_session()
        self.session = None
        await self.emit("/lol-champ-select/v1/session", None, "Delete")

    def sync_team(self, action: dict) -> None:
        if action["type"] != "pick":
            return
        for p in self.session["myTeam"] + self.session["theirTeam"]:
            if p["cellId"] == action["actorCellId"]:
                p["championId"] = action["championId"]

    async def perks_request(self, method: str, path: str, body: Any) -> Any:
        if method == "GET":
            if path == "/lol-perks/v1/pages":
                return self.rune_pages
            if path == "/lol-perks/v1/inventory":
                return {"canAddCustomPage": False, "ownedPageCount": len(self.rune_pages)}
            # styles, perks, recommendations: read-only from the real client
            data = await asyncio.to_thread(self._load_json, path)
            if data is None:
                raise LcuError("Not found", 404)
            return data
        if path == "/lol-perks/v1/currentpage" and method == "PUT":
            for p in self.rune_pages:
                p["current"] = p["id"] == body
            current = next((p for p in self.rune_pages if p["current"]), None)
            await self.emit("/lol-perks/v1/currentpage", current)
            await self.emit("/lol-perks/v1/pages", self.rune_pages)
            return None
        if path.startswith("/lol-perks/v1/pages/") and method == "PUT":
            page_id = int(path.rsplit("/", 1)[1])
            page = next(p for p in self.rune_pages if p["id"] == page_id)
            page.update({k: v for k, v in body.items() if k in ("name", "primaryStyleId", "subStyleId", "selectedPerkIds")})
            await self.emit("/lol-perks/v1/pages", self.rune_pages)
            return page
        raise LcuError("Not supported in demo", 400)

    async def champ_select_request(self, method: str, path: str, body: Any) -> Any:
        if not self.session:
            raise LcuError("No active delegate", 404)
        if path.endswith("/pickable-champion-ids") or path.endswith("/bannable-champion-ids"):
            return self.available()  # like the real client: all owned, offers come separately
        if path == "/lol-champ-select/v1/session":
            return self.session
        me = next(p for p in self.session["myTeam"] if p["cellId"] == self.session["localPlayerCellId"])
        if path == "/lol-champ-select/v1/session/my-selection":
            if "selectedSkinId" in body:
                me["selectedSkinId"] = body["selectedSkinId"]
            else:
                me["spell1Id"], me["spell2Id"] = body["spell1Id"], body["spell2Id"]
            await self.push_session()
            return None
        if path == "/lol-champ-select/v1/skin-carousel-skins":
            return await asyncio.to_thread(self.skin_carousel, me["championId"] or me["championPickIntent"])
        if any(f"/{name}-swaps/" in path for name in ("champion", "position", "pick-order")):
            await self.swap_request(path)
            return None
        if path.startswith("/lol-champ-select/v1/session/bench/swap/"):
            new = int(path.rsplit("/", 1)[1])
            bench = self.session["benchChampions"]
            bench[:] = [b for b in bench if b["championId"] != new] + [{"championId": me["championId"], "isPriority": False}]
            me["championId"], me["selectedSkinId"] = new, new * 1000
            await self.push_session()
            return None
        if path == "/lol-champ-select/v1/session/my-selection/reroll":
            import random

            if self.rerolls <= 0:
                raise LcuError("No rerolls", 400)
            self.rerolls -= 1
            self.session["benchChampions"].append({"championId": me["championId"], "isPriority": False})
            me["championId"] = random.choice(self.available())
            me["selectedSkinId"] = me["championId"] * 1000
            await self.push_session()
            return None
        if "/actions/" in path:
            action_id = int(path.split("/actions/")[1].split("/")[0])
            action = next(a for g in self.session["actions"] for a in g if a["id"] == action_id)
            if action["isInProgress"] and isinstance(body, dict) and body.get("championId"):
                action["championId"] = body["championId"]
            if path.endswith("/complete") or (isinstance(body, dict) and body.get("completed")):
                if self.session["timer"]["phase"] == "PLANNING":
                    return None  # the real client answers OK but does not complete anything
                if not action["isInProgress"]:
                    raise LcuError("Action is not in progress", 500)
                if action["championId"] in self.taken():
                    raise LcuError("Champion already picked or banned", 500)
                action["completed"], action["isInProgress"] = True, False
                self.sync_team(action)
            else:
                if action["isInProgress"] or action["type"] != "pick":
                    action["championId"] = body["championId"]
                if action["type"] == "pick":
                    # like the real client: before my turn only the intent is stored
                    key = "championId" if action["isInProgress"] else "championPickIntent"
                    self.session["myTeam"][2][key] = body["championId"]
            await self.push_session()
            return None
        raise LcuError("Not found", 404)


    def skin_carousel(self, champion_id: int) -> list[dict]:
        """Skins of the champion from the real client's game data, all marked as owned."""
        if not champion_id:
            return []
        try:
            data = json.loads(self.assets.get(f"/lol-game-data/assets/v1/champions/{champion_id}.json")[0])
        except (LcuError, ValueError):
            return []
        return [
            {"id": sk["id"], "championId": champion_id, "name": sk["name"], "unlocked": True, "disabled": False,
             "tilePath": sk.get("tilePath"),
             "childSkins": [{"id": c["id"], "name": c.get("name", ""), "unlocked": True, "colors": c.get("colors", []),
                             "chromaPreviewPath": c.get("chromaPath")} for c in sk.get("chromas") or []]}
            for sk in data.get("skins") or []
        ]


def make_lobby() -> dict[str, Any]:
    me = {"puuid": "demo-me", "summonerId": 1, "gameName": "Me", "gameTag": "EUW", "isLeader": True, "summonerIconId": 29,
          "firstPositionPreference": "MIDDLE", "secondPositionPreference": "TOP",
          "allowedKickOthers": True, "allowedToggleInvite": True, "allowedInviteOthers": True}
    return {"partyId": "demo", "partyType": "open", "canStartActivity": True, "localMember": me, "members": [me],
            "invitations": [{"toSummonerName": "Buddy", "state": "Pending"}],
            "gameConfig": {"queueId": 420, "maxLobbySize": 5, "isCustom": False, "showPositionSelector": True}}


def make_aram_session(champ_ids: list[int]) -> dict[str, Any]:
    import random

    # like ARAM: Mayhem: first everyone picks one of a few suggestions at the same time
    session = make_session(champ_ids)
    actions = [{"id": cell, "actorCellId": cell, "championId": 0, "completed": False, "isAllyAction": True,
                "isInProgress": True, "type": "pick"} for cell in range(5)]
    session.update(benchEnabled=True, allowRerolling=True, allowSubsetChampionPicks=True, actions=[actions],
                   benchChampions=[], suggestions=random.sample(champ_ids, 3))
    for p in session["myTeam"]:
        p.update(assignedPosition="")
    session["theirTeam"] = []
    return session


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    ensure_config_file()
    try:
        config = load_config()
    except ConfigError as exc:
        print(exc)
        return
    config.server.host = "127.0.0.1"
    # own port, so the demo never collides with a running LoLQPop
    config.server.port = DEMO_PORT
    config.ntfy.enabled = False
    config.path = None  # settings changed in the demo are not written to config.toml

    assets = RealClientAssets()
    try:
        champs = json.loads(assets.get("/lol-game-data/assets/v1/champion-summary.json")[0])
        spells = json.loads(assets.get("/lol-game-data/assets/v1/summoner-spells.json")[0])
    except LcuError:
        print("League-Client läuft nicht: Demo mit wenigen Champions und ohne Icons.")
        champs, spells = FALLBACK_CHAMPS, FALLBACK_SPELLS

    bus = EventBus()

    class _Notifier:
        async def ready_check(self, auto_accept: bool) -> None:
            print("(Demo) Push: Match gefunden")

        async def lobby_join(self, name: str, members: int, size: int) -> None:
            print(f"(Demo) Push: {name} ist deiner Lobby beigetreten ({members}/{size})")

        async def lobby_invite(self, name: str, queue: str) -> None:
            print(f"(Demo) Push: {name} lädt dich zu {queue} ein")

        async def swap_request(self, text: str) -> None:
            print(f"(Demo) Push: {text}")

        async def game_result(self, text: tuple[str, str]) -> None:
            print(f"(Demo) Push: {text[0]} {text[1]}")

    # HTTPS for the push setup, with its own CA in a demo folder (never the real one)
    https_dir = ROOT / "tools" / ".demo-https"
    https_url = f"https://127.0.0.1:{DEMO_HTTPS_PORT}"
    tls = ensure_server_cert(https_dir, ["127.0.0.1"])
    push = WebPush(https_dir, https_url + "/")

    lcu = DemoLcu(bus, assets, champs, spells)
    controller = Controller(config, lcu, bus, MultiNotifier(_Notifier(), WebPushNotifier(push)))
    for cls in FEATURES:
        controller.add_feature(cls)
    controller.features["push"].https_url = https_url
    # show the automatic update switch like the installed exe does (the demo never installs)
    controller.features["update"].supported = True
    controller.features["update"].available = "9.9.9"
    controller.features["report"].folder = None  # reports only on the phone, nothing written in the project
    await controller.on_status(ConnectionStatus.CONNECTED)

    url = f"http://127.0.0.1:{config.server.port}/?token={config.server.token}"
    print(f"\nDemo läuft: {url}\nHTTPS (Push-Einrichtung): {https_url}  CA: {tls.ca_cert}")
    print("In der Lobby auf „Suche starten“ tippen. Beenden mit Strg+C.\n")
    app = create_app(controller, start_controller=False, ca_file=tls.ca_cert)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=config.server.port, log_level="warning"))
    https_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=DEMO_HTTPS_PORT, log_level="warning",
                                                 lifespan="off", ssl_certfile=str(tls.cert), ssl_keyfile=str(tls.key)))
    await asyncio.gather(server.serve(), https_server.serve(), lcu.run())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

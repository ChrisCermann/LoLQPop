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
import ssl
import sys
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402

from lolqpop.config import ConfigError, ensure_config_file, load_config  # noqa: E402
from lolqpop.controller import Controller  # noqa: E402
from lolqpop.features import FEATURES  # noqa: E402
from lolqpop.lcu import ConnectionStatus, EventBus, LcuError, LcuEvent, find_credentials  # noqa: E402
from lolqpop.web import create_app  # noqa: E402

DEMO_PORT = 8766

FALLBACK_CHAMPS = [
    {"id": 103, "name": "Ahri", "alias": "Ahri"},
    {"id": 222, "name": "Jinx", "alias": "Jinx"},
    {"id": 99, "name": "Lux", "alias": "Lux"},
    {"id": 238, "name": "Zed", "alias": "Zed"},
    {"id": 157, "name": "Yasuo", "alias": "Yasuo"},
    {"id": 412, "name": "Thresh", "alias": "Thresh"},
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
         "gameName": names[i], "tagLine": "EUW", "spell1Id": 4, "spell2Id": 14 if i == 2 else 12}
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
        self.lobby = make_lobby()
        self.rerolls = 2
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
            return copy.deepcopy(self.lobby)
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
            return None
        if path.startswith("/lol-perks/v1/"):
            return await self.perks_request(method, path, body)
        if path.startswith("/lol-champ-select/v1/"):
            return await self.champ_select_request(method, path, body)
        raise LcuError("Not found", 404)

    async def get_bytes(self, path: str) -> tuple[bytes, str]:
        return await asyncio.to_thread(self.assets.get, path)

    # --- scenario -----------------------------------------------------------

    async def run(self) -> None:
        asyncio.ensure_future(self.friend_joins())
        while True:
            self.phase = "Lobby"
            await self.emit("/lol-gameflow/v1/gameflow-phase", self.phase)
            await self.emit("/lol-lobby/v2/lobby", copy.deepcopy(self.lobby))
            self.searching = False
            while not self.searching:  # "Suche starten" in the app
                await asyncio.sleep(0.3)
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
            if self.session:
                await self.run_champ_select()
            self.ready_check = None
            await self.emit("/lol-matchmaking/v1/ready-check", None, "Delete")

    async def friend_joins(self) -> None:
        await asyncio.sleep(6)
        self.lobby["members"].append(
            {"puuid": "demo-friend", "gameName": "Buddy", "gameTag": "EUW", "isLeader": False, "summonerIconId": 588,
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
        self.start_turn(30)
        await self.push_session()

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
        await self.emit("/lol-champ-select/v1/session", copy.deepcopy(self.session))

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
            self.start_turn(45)
            for _ in range(90):
                if not self.session:
                    break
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
        for _ in range(24):
            if not self.session:
                break
            await asyncio.sleep(0.5)
            await self.push_session()
        if self.session:
            self.session["timer"]["phase"] = "BAN_PICK"
        while self.session:
            group = self.current_group()
            if group is None:
                self.session["timer"]["phase"] = "FINALIZATION"
                self.start_turn(15)
                await self.push_session()
                await asyncio.sleep(15)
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
    me = {"puuid": "demo-me", "gameName": "Me", "gameTag": "EUW", "isLeader": True, "summonerIconId": 29,
          "firstPositionPreference": "MIDDLE", "secondPositionPreference": "TOP"}
    return {"partyId": "demo", "canStartActivity": True, "localMember": me, "members": [me],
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

    lcu = DemoLcu(bus, assets, champs, spells)
    controller = Controller(config, lcu, bus, _Notifier())
    for cls in FEATURES:
        controller.add_feature(cls)
    await controller.on_status(ConnectionStatus.CONNECTED)

    url = f"http://127.0.0.1:{config.server.port}/?token={config.server.token}"
    print(f"\nDemo läuft: {url}\nIn der Lobby auf „Suche starten“ tippen. Beenden mit Strg+C.\n")
    server = uvicorn.Server(uvicorn.Config(create_app(controller, start_controller=False), host="127.0.0.1",
                                           port=config.server.port, log_level="warning"))
    await asyncio.gather(server.serve(), lcu.run())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

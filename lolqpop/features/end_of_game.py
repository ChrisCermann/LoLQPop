"""After the game: result, own stats, both teams, play again, push with the result."""

from __future__ import annotations

import json
import logging
from typing import Any

from ..config import DATA_DIR
from ..lcu import LcuError, LcuEvent
from .base import ActionError, Feature

log = logging.getLogger(__name__)

EOG_URI = "/lol-end-of-game/v1/eog-stats-block"
PHASE_URI = "/lol-gameflow/v1/gameflow-phase"
PLAY_AGAIN_URI = "/lol-lobby/v2/play-again"
END_PHASES = ("WaitingForStats", "PreEndOfGame", "EndOfGame")
# The first result is kept to check the field names against a real game
DUMP_PATH = DATA_DIR / "endofgame-last.json"
SECRET_KEYS = {"multiUserChatPassword", "mucJwtDto"}


def _stat(stats: dict[str, Any], *keys: str) -> int:
    total = 0
    for key in keys:
        value = stats.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += int(value)
    return total


def player_summary(p: dict[str, Any]) -> dict[str, Any]:
    stats = p.get("stats") if isinstance(p.get("stats"), dict) else {}
    name = p.get("riotIdGameName") or p.get("summonerName") or ""
    if name and p.get("riotIdTagLine"):
        name = f"{name}#{p['riotIdTagLine']}"
    return {
        "name": name,
        "champion_id": p.get("championId") or 0,
        "kills": _stat(stats, "CHAMPIONS_KILLED"),
        "deaths": _stat(stats, "NUM_DEATHS"),
        "assists": _stat(stats, "ASSISTS"),
        "cs": _stat(stats, "MINIONS_KILLED", "NEUTRAL_MINIONS_KILLED"),
        "damage": _stat(stats, "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"),
        "gold": _stat(stats, "GOLD_EARNED"),
        "me": bool(p.get("isLocalPlayer")),
    }


def build_result(block: Any) -> dict[str, Any] | None:
    """Reduce /eog-stats-block to what the phone shows."""
    if not isinstance(block, dict) or not block.get("gameId"):
        return None
    teams = []
    me = None
    win = None
    for team in block.get("teams") or []:
        if not isinstance(team, dict):
            continue
        players = [player_summary(p) for p in team.get("players") or [] if isinstance(p, dict)]
        mine = bool(team.get("isPlayerTeam")) or any(p["me"] for p in players)
        if mine:
            win = bool(team.get("isWinningTeam"))
        me = me or next((p for p in players if p["me"]), None)
        teams.append({"mine": mine, "win": bool(team.get("isWinningTeam")), "players": players})
    teams.sort(key=lambda t: not t["mine"])  # my team first
    local = block.get("localPlayer") if isinstance(block.get("localPlayer"), dict) else None
    if me is None and local:
        me = player_summary({**local, "isLocalPlayer": True})
    if win is None and local:
        stats = local.get("stats") if isinstance(local.get("stats"), dict) else {}
        win = bool(stats.get("WIN")) if "WIN" in stats else None
    return {
        "game_id": block["gameId"],
        "win": win,
        "remake": bool(block.get("gameEndedInEarlySurrender")),
        "duration": int(block.get("gameLength") or 0),
        "mode": str(block.get("gameMode") or ""),
        "me": me,
        "teams": teams,
    }


def fmt_duration(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


class EndOfGameFeature(Feature):
    name = "end_of_game"
    subscriptions = (EOG_URI, PHASE_URI)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._result: dict[str, Any] | None = None
        self._notified_game: Any = None
        self._dumped = False
        self._player_names: dict[str, str] = {}  # puuid -> Riot ID, for the post game chat

    async def on_connect(self) -> None:
        await self._load()

    async def on_disconnect(self) -> None:
        self._result = None
        self.ctx.changed()

    async def on_event(self, event: LcuEvent) -> None:
        if event.uri == EOG_URI:
            self._set(None if event.event_type == "Delete" else event.data, notify=True)
        elif event.uri == PHASE_URI and event.data in END_PHASES and self._result is None:
            await self._load()  # the block may be ready before its event arrives
        elif event.uri == PHASE_URI:
            self.ctx.changed()

    async def _load(self) -> None:
        try:
            block = await self.ctx.lcu.request("GET", EOG_URI)
        except LcuError:
            block = None  # 404 when no game has ended
        self._set(block, notify=True)

    def _set(self, block: Any, notify: bool) -> None:
        result = build_result(block)
        if result is None:
            if block is None:
                self._result = None
                self.ctx.changed()
            return
        self._result = result
        self._player_names = {
            p["puuid"]: player_summary(p)["name"]
            for team in block.get("teams") or []
            if isinstance(team, dict)
            for p in team.get("players") or []
            if isinstance(p, dict) and p.get("puuid")
        }
        if not self._dumped:
            self._dump(block)
        if notify and self._notified_game != result["game_id"]:
            self._notified_game = result["game_id"]
            if self.ctx.config.end_of_game.notify_result:
                self.spawn(self.ctx.notifier.game_result(self._push_text(result)))
        self.ctx.changed()

    def _push_text(self, result: dict[str, Any]) -> tuple[str, str]:
        title = "Remake" if result["remake"] else {True: "Sieg!", False: "Niederlage"}.get(result["win"], "Spiel vorbei")
        me = result["me"] or {}
        champion = self.ctx.game_data.champions.get(me.get("champion_id") or 0)
        parts = []
        if me:
            parts.append(f"{champion.name if champion else 'Dein Champion'} {me['kills']}/{me['deaths']}/{me['assists']}")
        if result["duration"]:
            parts.append(fmt_duration(result["duration"]))
        return title, " · ".join(parts) or "Das Spiel ist vorbei."

    def _dump(self, block: dict[str, Any]) -> None:
        self._dumped = True
        try:
            data = {k: v for k, v in block.items() if k not in SECRET_KEYS}
            DUMP_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            log.debug("Could not write end of game dump: %s", exc)

    def player_names(self) -> dict[str, str]:
        return self._player_names

    def state(self) -> dict[str, Any]:
        gameflow = self.ctx.get_feature("gameflow")
        phase = getattr(gameflow, "phase", "")
        if self._result is None or phase not in END_PHASES:
            return {"active": False}
        return {"active": True, **self._result}

    async def action_play_again(self, payload: dict[str, Any]) -> None:
        """Back to the lobby with the same mode and group."""
        gameflow = self.ctx.get_feature("gameflow")
        if getattr(gameflow, "phase", "") not in END_PHASES:
            raise ActionError("Das Spiel ist noch nicht vorbei.")
        log.info("Play again")
        await self.ctx.lcu.request("POST", PLAY_AGAIN_URI)

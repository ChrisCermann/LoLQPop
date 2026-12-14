"""Champ select: view model for the web app, hover, lock-in, summoner spells."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any

from ..config import DATA_DIR, save_setting
from ..lcu import LcuError, LcuEvent
from .base import ActionError, Feature, int_arg

log = logging.getLogger(__name__)

BASE = "/lol-champ-select/v1"
SESSION_URI = f"{BASE}/session"
PICKABLE_URI = f"{BASE}/pickable-champion-ids"
BANNABLE_URI = f"{BASE}/bannable-champion-ids"
MY_SELECTION_URI = f"{SESSION_URI}/my-selection"
SKINS_URI = f"{BASE}/skin-carousel-skins"
# ARAM: Mayhem start choice: the few champions offered to me (not part of the session)
SUBSET_URI = "/lol-lobby-team-builder/champ-select/v1/subset-champion-list"
REROLL_URI = f"{MY_SELECTION_URI}/reroll"
REROLL_POINTS_URI = "/lol-summoner/v1/current-summoner/rerollPoints"
ARAM_DUMP_PATH = DATA_DIR / "champselect-aram.json"
# Leaving champ select ("dodge"): the client has no REST endpoint for queues, only this RMS call.
DODGE_URI = (
    "/lol-login/v1/session/invoke?destination=lcdsServiceProxy&method=call"
    "&args=%5B%22%22%2C%22teambuilder-draft%22%2C%22quitV2%22%2C%22%22%5D"
)
CUSTOM_CANCEL_URI = "/lol-lobby/v1/lobby/custom/cancel-champ-select"
# What the client's own quit button uses (team builder champ select, also the new custom games)
QUIT_URI = "/lol-lobby-team-builder/champ-select/v1/session/quit"
# After leaving, check this many times (delay LOCK_CONFIRM_DELAY) whether champ select is really over
LEAVE_CONFIRM_CHECKS = 6
ASSET_PREFIX = "/lol-game-data/assets/"
# Swap requests with teammates: kind -> (session list, endpoint name)
SWAP_KINDS = {
    "champion": ("trades", "champion-swaps"),
    "position": ("positionSwaps", "position-swaps"),
    "pick_order": ("pickOrderSwaps", "pick-order-swaps"),
}
SWAP_NAMES = {"champion": "Champion-Tausch", "position": "Rollen-Tausch", "pick_order": "Tausch der Pick-Reihenfolge"}
SWAP_VERBS = ("request", "accept", "decline", "cancel")
TEAM_BUILDER_BASE = "/lol-lobby-team-builder/champ-select/v1"
MAX_FAVORITES = 30
POSITION_NAMES = {"top": "Top", "jungle": "Jungle", "middle": "Mid", "bottom": "Bot", "utility": "Support"}
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}")
DEBUG_DUMP_PATH = DATA_DIR / "champselect-debug.json"
# After a lock-in request, check the session this many times with this delay (seconds)
LOCK_CONFIRM_CHECKS = 3
LOCK_CONFIRM_DELAY = 0.3


def action_uri(action_id: int) -> str:
    return f"{SESSION_URI}/actions/{action_id}"


def bench_swap_uri(champion_id: int) -> str:
    return f"{SESSION_URI}/bench/swap/{champion_id}"


def is_bench_mode(session: dict[str, Any]) -> bool:
    """ARAM-like modes: random champions, a shared bench and rerolls instead of pick turns."""
    return bool(session.get("benchEnabled"))


def _raw_actions(session: dict[str, Any]) -> list[dict[str, Any]]:
    return [a for group in session.get("actions") or [] for a in group if isinstance(a, dict)]


def my_open_pick(session: dict[str, Any]) -> dict[str, Any] | None:
    """My pick that is not completed yet (also in bench modes, e.g. the start choice in ARAM: Mayhem)."""
    local = session.get("localPlayerCellId")
    for a in _raw_actions(session):
        if a.get("actorCellId") == local and a.get("type") == "pick" and not a.get("completed"):
            return a
    return None


def in_bench_phase(session: dict[str, Any]) -> bool:
    """Bench mode and my champion is assigned: swap from the bench or reroll.

    ARAM: Mayhem starts with a normal pick from a few suggested champions;
    until that pick is done, the session is handled like a normal pick.
    """
    return is_bench_mode(session) and my_open_pick(session) is None


def bench_champions(session: dict[str, Any]) -> list[int]:
    ids = []
    for entry in session.get("benchChampions") or []:
        cid = entry.get("championId") if isinstance(entry, dict) else entry
        if isinstance(cid, int) and cid > 0:
            ids.append(cid)
    # older clients: plain id list
    ids += [c for c in session.get("benchChampionIds") or [] if isinstance(c, int) and c > 0 and c not in ids]
    return ids


# Session fields with chat credentials: never written to debug files
SECRET_SESSION_KEYS = {"chatDetails"}


def sanitize_session(session: Any) -> Any:
    if not isinstance(session, dict):
        return session
    return {k: v for k, v in session.items() if k not in SECRET_SESSION_KEYS}


def flatten_actions(session: dict[str, Any]) -> list[dict[str, Any]]:
    # Once my champion is assigned in a bench mode there is nothing left to pick or lock
    if in_bench_phase(session):
        return []
    return _raw_actions(session)


def is_planning(session: dict[str, Any]) -> bool:
    """Planning phase of draft: everyone declares a pick intent, nobody bans or picks yet.

    The client already marks the first ban actions as "in progress" here, but
    completing them only works once the BAN_PICK phase starts.
    """
    return (session.get("timer") or {}).get("phase") == "PLANNING"


def my_current_action(session: dict[str, Any]) -> dict[str, Any] | None:
    """My action that is in progress right now (ban or pick)."""
    if is_planning(session):
        return None
    local = session.get("localPlayerCellId")
    for a in flatten_actions(session):
        if a.get("actorCellId") == local and a.get("isInProgress") and not a.get("completed"):
            return a
    return None


def my_pending_pick(session: dict[str, Any]) -> dict[str, Any] | None:
    """My not yet completed pick action (used to show a pick intent before my turn)."""
    local = session.get("localPlayerCellId")
    for a in flatten_actions(session):
        if a.get("actorCellId") == local and a.get("type") == "pick" and not a.get("completed"):
            return a
    return None


def _player(
    p: dict[str, Any], local_cell: Any, locked_cells: set[int], acting_cells: set[int], ally: bool, bench: bool = False
) -> dict[str, Any]:
    cell = p.get("cellId")
    champion = p.get("championId") or 0
    intent = 0 if bench else p.get("championPickIntent") or 0
    name = p.get("gameName") or ""
    if name and p.get("tagLine"):
        name = f"{name}#{p['tagLine']}"
    return {
        "cell_id": cell,
        "position": (p.get("assignedPosition") or "").lower(),
        "name": name,
        "champion_id": champion or intent,
        "locked": champion > 0 and cell in locked_cells,
        "intent": champion == 0 and intent > 0,
        "acting": cell in acting_cells,
        "is_me": ally and cell == local_cell,
        "spell1_id": p.get("spell1Id") or 0,
        "spell2_id": p.get("spell2Id") or 0,
        "skin_id": p.get("selectedSkinId") or 0,
    }


def _asset(path: Any) -> str:
    """Only game asset paths can be shown through the icon proxy."""
    return path if isinstance(path, str) and path.startswith(ASSET_PREFIX) else ""


def _color(value: Any) -> str:
    """Chroma colors end up in a style attribute: only plain hex colors."""
    return value if isinstance(value, str) and HEX_COLOR.fullmatch(value) else ""


def build_skins(carousel: Any, champion_id: int) -> list[dict[str, Any]]:
    """Owned skins (and chromas) of my champion from /skin-carousel-skins."""
    if not isinstance(carousel, list) or not champion_id:
        return []
    skins = []
    for skin in carousel:
        if not isinstance(skin, dict) or skin.get("championId") != champion_id:
            continue
        if not skin.get("unlocked") or skin.get("disabled"):
            continue
        chromas = [
            {
                "id": c.get("id"),
                "name": c.get("name") or "",
                "color": _color(next(iter(c.get("colors") or []), "")),
                "icon": _asset(c.get("chromaPreviewPath")),
            }
            for c in skin.get("childSkins") or []
            if isinstance(c, dict) and c.get("unlocked") and not c.get("disabled") and isinstance(c.get("id"), int)
        ]
        skins.append(
            {
                "id": skin.get("id"),
                "name": skin.get("name") or "",
                "tile": _asset(skin.get("tilePath")) or _asset(skin.get("loadScreenPath")),
                "chromas": chromas,
            }
        )
    return [s for s in skins if isinstance(s["id"], int)]


def ban_blocked(session: dict[str, Any]) -> dict[int, str]:
    """Champions I cannot ban right now, with the reason.

    Computed from the session instead of /bannable-champion-ids: at the switch
    from PLANNING to BAN_PICK the client still answered with an outdated list
    and the app greyed out every champion.
    """
    blocked: dict[int, str] = {}
    for a in _raw_actions(session):
        cid = a.get("championId")
        if a.get("completed") and isinstance(cid, int) and cid > 0:
            blocked[cid] = "Dieser Champion ist schon gebannt." if a.get("type") == "ban" else "Dieser Champion ist schon gewählt."
    local = session.get("localPlayerCellId")
    for p in session.get("myTeam") or []:
        if p.get("cellId") == local:
            continue
        for cid in (p.get("championPickIntent"), p.get("championId")):
            if isinstance(cid, int) and cid > 0:
                blocked.setdefault(cid, "Ein Mitspieler will diesen Champion spielen, bannen geht nicht.")
    return blocked


def swap_uri(kind: str, swap_id: int, verb: str, base: str = BASE) -> str:
    return f"{base}/session/{SWAP_KINDS[kind][1]}/{swap_id}/{verb}"


def build_swaps(session: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """kind -> {cell id -> {"id", "state"}} with lowercase states (available, sent, received, busy, ...).

    In bench modes (ARAM, also Mayhem) there are no roles and no pick order, so only champion trades count.
    """
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for kind, (field, _) in SWAP_KINDS.items():
        if kind != "champion" and is_bench_mode(session):
            result[kind] = {}
            continue
        entries = {}
        for swap in session.get(field) or []:
            if isinstance(swap, dict) and isinstance(swap.get("id"), int) and swap.get("cellId") is not None:
                entries[str(swap["cellId"])] = {"id": swap["id"], "state": str(swap.get("state") or "").lower()}
        result[kind] = entries
    return result


def pick_order(session: dict[str, Any]) -> dict[Any, int]:
    """cell id -> when this teammate picks (1 = first of my team); empty in modes without turns."""
    if is_bench_mode(session):
        return {}
    cells = [a.get("actorCellId") for a in flatten_actions(session) if a.get("type") == "pick" and a.get("isAllyAction")]
    return {cell: i for i, cell in enumerate(dict.fromkeys(cells), 1)}


def build_view(session: dict[str, Any]) -> dict[str, Any]:
    """Reduce the LCU session to what the phone needs to show."""
    local = session.get("localPlayerCellId")
    actions = flatten_actions(session)
    in_progress = [] if is_planning(session) else [a for a in actions if a.get("isInProgress") and not a.get("completed")]
    acting_cells = {a.get("actorCellId") for a in in_progress}
    locked_cells = {a.get("actorCellId") for a in actions if a.get("type") == "pick" and a.get("completed")}
    bench = in_bench_phase(session)
    if bench:
        # the champion in myTeam is the assigned one, there is no separate lock
        locked_cells = {p.get("cellId") for p in (session.get("myTeam") or []) + (session.get("theirTeam") or [])}

    my_team = [_player(p, local, locked_cells, acting_cells, True, bench) for p in session.get("myTeam") or []]
    their_team = [_player(p, local, locked_cells, acting_cells, False, bench) for p in session.get("theirTeam") or []]
    me = next((p for p in my_team if p["is_me"]), None)
    swaps = build_swaps(session)
    order = pick_order(session)
    for p in my_team:
        p["pick_order"] = order.get(p["cell_id"], 0)
        cell = str(p["cell_id"])
        p["swaps"] = {kind: swaps[kind].get(cell, {}).get("state", "") for kind in SWAP_KINDS} if not p["is_me"] else {}
    # requests waiting for my answer (received) or for the other player's (sent)
    swap_requests = [
        {"kind": kind, "id": entry["id"], "cell_id": int(cell) if cell.lstrip("-").isdigit() else cell, "state": entry["state"]}
        for kind, cells in swaps.items()
        for cell, entry in cells.items()
        if entry["state"] in ("received", "sent")
    ]

    ally_bans = [a["championId"] for a in actions if a.get("type") == "ban" and a.get("completed") and a.get("isAllyAction") and a.get("championId")]
    enemy_bans = [a["championId"] for a in actions if a.get("type") == "ban" and a.get("completed") and not a.get("isAllyAction") and a.get("championId")]
    bans = session.get("bans") or {}
    ally_bans = ally_bans or [c for c in bans.get("myTeamBans") or [] if c]
    enemy_bans = enemy_bans or [c for c in bans.get("theirTeamBans") or [] if c]

    # who banned what; bans without a matching action (some modes) go to the players in order
    banned_by = {a.get("actorCellId"): a["championId"] for a in actions if a.get("type") == "ban" and a.get("completed") and a.get("championId")}
    for team, team_bans in ((my_team, ally_bans), (their_team, enemy_bans)):
        rest = iter([c for c in team_bans if c not in banned_by.values()])
        for p in team:
            p["ban_id"] = banned_by.get(p["cell_id"]) or next(rest, 0)

    current = my_current_action(session)
    pending_pick = my_pending_pick(session)
    turn_type = in_progress[0].get("type") if in_progress else None
    timer = session.get("timer") or {}

    return {
        "active": True,
        "phase": timer.get("phase") or "",
        "time_left_ms": int(timer.get("adjustedTimeLeftInPhase") or 0),
        "total_time_ms": int(timer.get("totalTimeInPhase") or 0),
        "turn": {
            "type": turn_type,  # "ban", "pick" or other
            "mine": current is not None,
            "ally": any(a.get("isAllyAction") for a in in_progress),
        },
        "me": {
            "cell_id": local,
            "position": me["position"] if me else "",
            "champion_id": me["champion_id"] if me else 0,
            "locked": bool(me and me["locked"]),
            "spell1_id": me["spell1_id"] if me else 0,
            "spell2_id": me["spell2_id"] if me else 0,
            "skin_id": me["skin_id"] if me else 0,
            "action": (
                {"id": current.get("id"), "type": current.get("type"), "champion_id": current.get("championId") or 0}
                if current
                else None
            ),
            "can_set_intent": current is None and pending_pick is not None,
        },
        "my_team": my_team,
        "their_team": their_team,
        "swap_requests": swap_requests,
        "bans": {"ally": ally_bans, "enemy": enemy_bans},
        "is_custom": bool(session.get("isCustomGame")),
        "bench": {
            "enabled": bench,
            # bench mode, but my start pick is still open (ARAM: Mayhem suggestions)
            "picking": is_bench_mode(session) and not bench,
            "champions": bench_champions(session) if bench else [],
            "can_reroll": bench and bool(session.get("allowRerolling")),
            "rerolls": session.get("rerollsRemaining") if isinstance(session.get("rerollsRemaining"), int) else None,
        },
    }


class ChampSelectFeature(Feature):
    name = "champ_select"
    subscriptions = (BASE, SUBSET_URI)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._session: dict[str, Any] | None = None
        self._received_at = 0.0
        self._notified_swaps: set[tuple[str, int]] = set()
        self._pickable: list[int] = []
        self._subset: list[int] = []
        self._bannable: list[int] = []
        self._last_action_key: tuple[Any, ...] | None = None
        self._skins_raw: Any = None
        self._skins_champion = 0
        self._reroll_points: int | None = None
        self._aram_dumped_game: Any = None
        self._aram_dumps: dict[str, Any] = {}

    # --- state updates -------------------------------------------------

    async def on_connect(self) -> None:
        try:
            session = await self.ctx.lcu.request("GET", SESSION_URI)
        except LcuError:
            session = None  # 404 "No active delegate" outside of champ select
        await self._set_session(session)

    async def on_disconnect(self) -> None:
        await self._set_session(None)

    async def on_event(self, event: LcuEvent) -> None:
        deleted = event.event_type == "Delete"
        if event.uri == SESSION_URI:
            await self._set_session(None if deleted else event.data)
        elif event.uri == PICKABLE_URI and isinstance(event.data, list):
            self._pickable = event.data
            self.ctx.changed()
        elif event.uri == BANNABLE_URI and isinstance(event.data, list):
            self._bannable = event.data
            self.ctx.changed()
        elif event.uri == SUBSET_URI:
            self._subset = [c for c in event.data if isinstance(c, int)] if isinstance(event.data, list) and not deleted else []
            self.ctx.changed()
        elif event.uri == SKINS_URI:
            self._skins_raw = None if deleted else event.data
            self.ctx.changed()

    async def _set_session(self, session: Any) -> None:
        if self._session is None and isinstance(session, dict):
            await self.ctx.game_data.ensure_positions(self.ctx.lcu)
        self._session = session if isinstance(session, dict) else None
        self._received_at = time.monotonic()
        if self._session is None:
            self._notified_swaps = set()
            self._pickable, self._bannable, self._last_action_key = [], [], None
            self._subset = []
            self._skins_raw, self._skins_champion = None, 0
            self._reroll_points = None
        else:
            # Availability changes with every turn (picks/bans of others), refresh when it advances
            current = my_current_action(self._session)
            key = (
                self._session.get("gameId"),
                (self._session.get("timer") or {}).get("phase"),
                current.get("id") if current else None,
                sum(1 for a in flatten_actions(self._session) if a.get("completed")),
            )
            if key != self._last_action_key:
                self._last_action_key = key
                await self._refresh_available()
            elif self._wants_subset() and not self._subset:
                await self._refresh_subset()  # offers may arrive a moment after the session
                if is_bench_mode(self._session):
                    await self._refresh_reroll_points()
            self._notify_swaps()
            champion = build_view(self._session)["me"]["champion_id"]
            if is_bench_mode(self._session):
                self._dump_bench_stage()
            if champion != self._skins_champion:
                self._skins_champion = champion
                await self._refresh_skins()
        self.ctx.changed()

    def _notify_swaps(self) -> None:
        """Push once per incoming swap request (the phone may be locked)."""
        session = self._session or {}
        view = build_view(session)
        team = {str(p["cell_id"]): p for p in view["my_team"]}
        for req in view["swap_requests"]:
            key = (req["kind"], req["id"])
            if req["state"] != "received" or key in self._notified_swaps:
                continue
            self._notified_swaps.add(key)
            other = team.get(str(req["cell_id"]), {})
            champion = self.ctx.game_data.champions.get(other.get("champion_id") or 0)
            who = champion.name if champion else other.get("name") or "Ein Mitspieler"
            if req["kind"] == "champion":
                text = f"{who} möchte Champions tauschen."
            elif req["kind"] == "pick_order":
                text = f"{who} möchte die Pick-Reihenfolge tauschen (du wärst {other.get('pick_order') or '?'}. Pick)."
            else:
                text = f"{who} möchte die Rolle tauschen ({POSITION_NAMES.get(other.get('position', ''), other.get('position', '') or '?')})."
            self.spawn(self.ctx.notifier.swap_request(text))

    async def _refresh_skins(self) -> None:
        if not self._skins_champion:
            self._skins_raw = None
            return
        try:
            self._skins_raw = await self.ctx.lcu.request("GET", SKINS_URI)
        except LcuError as exc:
            log.debug("Could not load skins: %s", exc.message)
            self._skins_champion = 0  # try again with the next session update

    async def _refresh_reroll_points(self) -> None:
        try:
            points = await self.ctx.lcu.request("GET", REROLL_POINTS_URI)
        except LcuError as exc:
            log.debug("Could not load reroll points: %s", exc.message)
            return
        if isinstance(points, dict) and isinstance(points.get("numberOfRolls"), int):
            self._reroll_points = points["numberOfRolls"]

    async def _refresh_available(self) -> None:
        for uri, attr in ((PICKABLE_URI, "_pickable"), (BANNABLE_URI, "_bannable")):
            try:
                ids = await self.ctx.lcu.request("GET", uri)
                if isinstance(ids, list):
                    setattr(self, attr, ids)
            except LcuError as exc:
                log.debug("Could not load %s: %s", uri, exc.message)
        await self._refresh_subset()

    def _wants_subset(self) -> bool:
        session = self._session or {}
        return bool(session.get("allowSubsetChampionPicks")) and my_open_pick(session) is not None

    async def _refresh_subset(self) -> None:
        if not self._wants_subset():
            self._subset = []
            return
        try:
            ids = await self.ctx.lcu.request("GET", SUBSET_URI)
        except LcuError as exc:  # 404 while there is no offer
            log.debug("Could not load champion offers: %s", exc.message)
            return
        if isinstance(ids, list):
            self._subset = [c for c in ids if isinstance(c, int)]

    def _effective_pickable(self) -> list[int]:
        """With an offer (ARAM: Mayhem) only the offered champions can be picked."""
        return self._subset if self._subset and self._wants_subset() else self._pickable

    def state(self) -> dict[str, Any]:
        if self._session is None:
            return {"active": False}
        view = build_view(self._session)
        elapsed_ms = int((time.monotonic() - self._received_at) * 1000)
        view["time_left_ms"] = max(0, view["time_left_ms"] - elapsed_ms)
        view["pickable"] = self._effective_pickable()
        view["offers"] = self._subset if self._wants_subset() else []
        view["skins"] = build_skins(self._skins_raw, view["me"]["champion_id"])
        view["bannable"] = self._bannable
        view["ban_blocked"] = sorted(ban_blocked(self._session))
        if view["bench"]["enabled"] and view["bench"]["rerolls"] is None:
            view["bench"]["rerolls"] = self._reroll_points
        gameflow = self.ctx.get_feature("gameflow")
        view["spells"] = self.ctx.game_data.spells_for_mode(getattr(gameflow, "game_mode", ""))
        return view

    def chat_room(self) -> str:
        """Id of this champ select's chat room (start of the chat conversation id)."""
        session = self._session or {}
        details = session.get("chatDetails") or {}
        return str(details.get("multiUserChatId") or session.get("id") or "")

    def team_names(self) -> dict[str, str]:
        """puuid -> name shown in the chat (champion name when names are hidden in ranked)."""
        names = {}
        for p in (self._session or {}).get("myTeam") or []:
            puuid = p.get("puuid")
            if not puuid:
                continue
            champion = self.ctx.game_data.champions.get(p.get("championId") or p.get("championPickIntent") or 0)
            names[puuid] = p.get("gameName") or (champion.name if champion else "") or "Mitspieler"
        return names

    # --- actions -------------------------------------------------------

    def _require_session(self) -> dict[str, Any]:
        if self._session is None:
            raise ActionError("Keine Champion-Auswahl aktiv.")
        return self._session

    async def _check_available(self, action_type: str, champion_id: int) -> None:
        if action_type == "ban":
            reason = ban_blocked(self._session or {}).get(champion_id)
            if reason:
                raise ActionError(reason)
            if self._bannable and champion_id not in self._bannable:
                # only for analysis: the client list was wrong before, the client checks the ban itself
                log.info("Ban of %s although /bannable-champion-ids (%s entries) does not list it", champion_id, len(self._bannable))
            return
        pickable = self._effective_pickable()
        if action_type == "pick" and pickable and champion_id not in pickable:
            await self._refresh_available()
            pickable = self._effective_pickable()
            if pickable and champion_id not in pickable:
                raise ActionError("Dieser Champion ist nicht verfügbar.")

    async def action_set_favorites(self, payload: dict[str, Any]) -> list[int]:
        """Favorites from the phone (ordered champion ids), kept as names in config.toml."""
        ids = payload.get("champion_ids")
        if not isinstance(ids, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ActionError("Ungültige Favoritenliste.")
        if len(ids) > MAX_FAVORITES:
            raise ActionError(f"Höchstens {MAX_FAVORITES} Favoriten.")
        names: list[str] = []
        for champion_id in dict.fromkeys(ids):  # keep order, drop duplicates
            champion = self.ctx.game_data.champions.get(champion_id)
            if champion is None or champion.variant:
                raise ActionError("Diesen Champion kenne ich nicht.")
            names.append(champion.name)
        self.ctx.config.champ_select.favorites = names
        log.info("Favorites changed (%d champions)", len(names))
        path = self.ctx.config.path
        if path is not None:
            try:
                await asyncio.to_thread(save_setting, path, "champ_select", "favorites", names)
            except OSError as exc:
                log.warning("Could not save favorites: %s", exc)
                raise ActionError("Favoriten sind geändert, konnten aber nicht gespeichert werden.") from exc
        return self.ctx.game_data.resolve_favorites(names)

    async def action_hover(self, payload: dict[str, Any]) -> None:
        """Select a champion without locking it (or set the pick intent before my turn)."""
        session = self._require_session()
        champion_id = int_arg(payload, "champion_id")
        action = my_current_action(session) or my_pending_pick(session)
        if action is None:
            raise ActionError("Du hast gerade keine Auswahl zu treffen.")
        await self._check_available(action.get("type", ""), champion_id)
        await self.ctx.lcu.request("PATCH", action_uri(action["id"]), {"championId": champion_id})

    async def action_lock(self, payload: dict[str, Any]) -> None:
        """Lock in the hovered champion (pick or ban)."""
        session = self._require_session()
        action = my_current_action(session)
        if action is None:
            self._dump_session("lock without current action")
            raise ActionError("Du bist gerade nicht an der Reihe.")
        champion_id = payload.get("champion_id") or action.get("championId") or 0
        if not champion_id and action.get("type") == "pick":
            # pick intent chosen before my turn
            champion_id = build_view(session)["me"]["champion_id"]
        if not isinstance(champion_id, int) or champion_id <= 0:
            raise ActionError("Wähle zuerst einen Champion aus.")
        await self._check_available(action.get("type", ""), champion_id)
        action_id = action["id"]
        uri = action_uri(action_id)
        log.info("Lock-in: action %s (%s), champion %s", action_id, action.get("type"), champion_id)

        # The client may answer "success" without locking (seen in the practice tool),
        # so every attempt is verified against a fresh session.
        attempts = (
            ("PATCH completed", "PATCH", uri, {"championId": champion_id, "completed": True}),
            ("POST complete", "POST", uri + "/complete", None),
        )
        errors = []
        for label, method, attempt_uri, body in attempts:
            try:
                if method == "POST" and champion_id != action.get("championId"):
                    await self.ctx.lcu.request("PATCH", uri, {"championId": champion_id})
                await self.ctx.lcu.request(method, attempt_uri, body)
            except LcuError as exc:
                log.warning("Lock-in via %s failed: %s (HTTP %s)", label, exc.message, exc.status)
                errors.append(exc.message)
                continue
            if await self._action_completed(action_id):
                log.info("Lock-in via %s confirmed", label)
                return
            log.warning("Lock-in via %s answered OK but the action is not completed", label)

        self._dump_session(f"lock not confirmed: {errors or 'client accepted but did not lock'}")
        raise ActionError(
            "Der Client hat das Lock-in nicht übernommen. "
            + (f"Meldung: {errors[-1]}" if errors else "Details stehen in lolqpop.log.")
        )

    async def _action_completed(self, action_id: int) -> bool:
        """Ask the client for the current session and check whether the action is done."""
        for _ in range(LOCK_CONFIRM_CHECKS):
            await asyncio.sleep(LOCK_CONFIRM_DELAY)
            try:
                session = await self.ctx.lcu.request("GET", SESSION_URI)
            except LcuError as exc:
                # 404: champ select is over (game starting), so the lock went through
                return exc.status == 404
            if not isinstance(session, dict):
                return False
            await self._set_session(session)
            action = next((a for a in flatten_actions(session) if a.get("id") == action_id), None)
            if action is None or action.get("completed"):
                return True
        return False

    def _dump_bench_stage(self) -> None:
        """Keep the first session of an ARAM game and the one after my champion is assigned."""
        session = self._session or {}
        if self._aram_dumped_game != session.get("gameId"):
            self._aram_dumped_game, self._aram_dumps = session.get("gameId"), {}
        stage = "assigned" if in_bench_phase(session) and build_view(session)["me"]["champion_id"] else "start"
        if stage in self._aram_dumps:
            return
        self._aram_dumps[stage] = sanitize_session(session)
        self._write_dump(ARAM_DUMP_PATH, {"reason": "bench mode session", **self._aram_dumps})

    def _dump_session(self, reason: str, path=None) -> None:
        """Save the raw session next to the config to analyse problems with a mode."""
        self._write_dump(path or DEBUG_DUMP_PATH, {"reason": reason, "session": sanitize_session(self._session)})

    def _write_dump(self, path, data: dict[str, Any]) -> None:
        reason = data.get("reason")
        try:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            log.info("Champ select debug dump written to %s (%s)", path, reason)
        except OSError as exc:
            log.warning("Could not write debug dump: %s", exc)

    async def action_spells(self, payload: dict[str, Any]) -> None:
        self._require_session()
        spell1, spell2 = int_arg(payload, "spell1_id"), int_arg(payload, "spell2_id")
        if spell1 == spell2:
            raise ActionError("Zweimal derselbe Zauber geht nicht.")
        known = self.ctx.game_data.spells
        if known and (spell1 not in known or spell2 not in known):
            raise ActionError("Unbekannter Beschwörerzauber.")
        await self.ctx.lcu.request("PATCH", MY_SELECTION_URI, {"spell1Id": spell1, "spell2Id": spell2})

    async def action_skin(self, payload: dict[str, Any]) -> None:
        """Choose one of my skins (or a chroma) for the selected champion."""
        session = self._require_session()
        skin_id = int_arg(payload, "skin_id")
        champion = build_view(session)["me"]["champion_id"]
        owned = {s["id"] for s in build_skins(self._skins_raw, champion)}
        owned |= {c["id"] for s in build_skins(self._skins_raw, champion) for c in s["chromas"]}
        if skin_id not in owned:
            raise ActionError("Diesen Skin besitzt du nicht.")
        await self.ctx.lcu.request("PATCH", MY_SELECTION_URI, {"selectedSkinId": skin_id})

    async def action_bench_swap(self, payload: dict[str, Any]) -> None:
        """ARAM: take a champion from the bench."""
        session = self._require_session()
        if not is_bench_mode(session):
            raise ActionError("In diesem Modus gibt es keine Bank.")
        if not in_bench_phase(session):
            raise ActionError("Wähle zuerst deinen Champion, danach kannst du tauschen.")
        champion_id = int_arg(payload, "champion_id")
        if champion_id not in bench_champions(session):
            raise ActionError("Dieser Champion liegt nicht (mehr) auf der Bank.")
        log.info("Bench swap to champion %s", champion_id)
        await self.ctx.lcu.request("POST", bench_swap_uri(champion_id))

    async def action_reroll(self, payload: dict[str, Any]) -> None:
        """ARAM: reroll my random champion."""
        session = self._require_session()
        if not is_bench_mode(session) or not session.get("allowRerolling"):
            raise ActionError("Neu würfeln geht in diesem Modus nicht.")
        if not in_bench_phase(session):
            raise ActionError("Wähle zuerst deinen Champion, danach kannst du neu würfeln.")
        remaining = session.get("rerollsRemaining")
        if not isinstance(remaining, int):
            remaining = self._reroll_points
        if remaining == 0:
            raise ActionError("Keine Würfe mehr übrig.")
        log.info("Reroll")
        await self.ctx.lcu.request("POST", REROLL_URI)
        await self._refresh_reroll_points()
        self.ctx.changed()

    def _find_swap(self, payload: dict[str, Any], states: tuple[str, ...]) -> tuple[str, dict[str, Any]]:
        kind = payload.get("kind")
        if kind not in SWAP_KINDS:
            raise ActionError("Ungültige Tauschart.")
        swaps = build_swaps(self._require_session())[kind]
        if "swap_id" in payload:
            swap_id = int_arg(payload, "swap_id")
            entry = next((e for e in swaps.values() if e["id"] == swap_id), None)
        else:
            entry = swaps.get(str(int_arg(payload, "cell_id")))
        if entry is None or entry["state"] not in states:
            raise ActionError(f"Dieser {SWAP_NAMES[kind]} ist gerade nicht möglich.")
        return kind, entry

    async def _swap(self, kind: str, swap_id: int, verb: str) -> None:
        try:
            await self.ctx.lcu.request("POST", swap_uri(kind, swap_id, verb))
        except LcuError as exc:
            if exc.status != 404:
                raise
            # older/newer clients only offer the team builder variant
            await self.ctx.lcu.request("POST", swap_uri(kind, swap_id, verb, TEAM_BUILDER_BASE))
        log.info("Swap %s %s", kind, verb)

    async def action_swap_request(self, payload: dict[str, Any]) -> None:
        kind, entry = self._find_swap(payload, ("available",))
        await self._swap(kind, entry["id"], "request")

    async def action_swap_accept(self, payload: dict[str, Any]) -> None:
        kind, entry = self._find_swap(payload, ("received",))
        await self._swap(kind, entry["id"], "accept")

    async def action_swap_decline(self, payload: dict[str, Any]) -> None:
        kind, entry = self._find_swap(payload, ("received",))
        await self._swap(kind, entry["id"], "decline")

    async def action_swap_cancel(self, payload: dict[str, Any]) -> None:
        kind, entry = self._find_swap(payload, ("sent",))
        await self._swap(kind, entry["id"], "cancel")

    async def action_dodge(self, payload: dict[str, Any]) -> None:
        """Leave champ select. In queues this is a dodge (LP loss and queue lockout)."""
        session = self._require_session()
        if payload.get("confirm") is not True:
            raise ActionError("Verlassen muss bestätigt werden.")
        custom = bool(session.get("isCustomGame"))
        game_id = session.get("gameId")
        log.warning("Leaving champ select (%s)", "custom game" if custom else "dodge")
        # cancel-champ-select answered OK in custom games while champ select went on and
        # the game started anyway, so every way is checked against the client
        attempts = [("session quit", QUIT_URI), ("custom cancel", CUSTOM_CANCEL_URI) if custom else ("quitV2", DODGE_URI)]
        errors = []
        for label, uri in attempts:
            try:
                await self.ctx.lcu.request("POST", uri)
            except LcuError as exc:
                log.warning("Leaving via %s failed: %s (HTTP %s)", label, exc.message, exc.status)
                errors.append(exc.message)
                continue
            if await self._left_champ_select(game_id):
                log.info("Left champ select via %s", label)
                return
            log.warning("Leaving via %s answered OK but champ select goes on", label)
        self._dump_session(f"leave not confirmed: {errors or 'client accepted but stayed'}")
        raise ActionError(
            "Verlassen hat nicht geklappt, die Champion-Auswahl läuft weiter. Bitte am PC im Client verlassen."
        )

    async def _left_champ_select(self, game_id: Any) -> bool:
        for _ in range(LEAVE_CONFIRM_CHECKS):
            await asyncio.sleep(LOCK_CONFIRM_DELAY)
            try:
                session = await self.ctx.lcu.request("GET", SESSION_URI)
            except LcuError as exc:
                if exc.status == 404:
                    return True  # no champ select any more
                continue
            if not isinstance(session, dict) or session.get("gameId") != game_id:
                return True  # a different champ select (e.g. requeued after the dodge)
        return False

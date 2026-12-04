"""Chat in the lobby, in champ select and after the game: read and write from the phone.

The client keeps one conversation per room. Old rooms of earlier games stay in
the list, so the room is matched exactly: the lobby by its multi user chat id
(= party id), champ select by its chat room id, after the game by the game id
("<gameId>-eog@...").
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote, unquote

from ..lcu import LcuError, LcuEvent
from .base import ActionError, Feature

log = logging.getLogger(__name__)

CONVERSATIONS_URI = "/lol-chat/v1/conversations"
ME_URI = "/lol-chat/v1/me"
SUMMONER_BY_PUUID = "/lol-summoner/v2/summoners/puuid/{}"
PHASE_URI = "/lol-gameflow/v1/gameflow-phase"
CHAMP_SELECT_URI = "/lol-champ-select/v1/session"
LOBBY_URI = "/lol-lobby/v2/lobby"
# gameflow phase -> room shown in the app
ROOMS = {
    "Lobby": "lobby",
    "Matchmaking": "lobby",
    "ChampSelect": "champ_select",
    "WaitingForStats": "post_game",
    "PreEndOfGame": "post_game",
    "EndOfGame": "post_game",
}
# conversation type per room; the lobby room's type differs (e.g. "customGame"), its id is exact anyway
ROOM_TYPES = {"champ_select": "championSelect", "post_game": "postGame", "lobby": None}
MAX_MESSAGES = 100
MAX_LENGTH = 200
# don't reload the conversation list more often than this while the room is missing
LIST_RETRY_SECONDS = 2.0
SYSTEM_TEXT = {"joined_room": "{name} ist beigetreten", "left_room": "{name} hat den Chat verlassen"}


def messages_uri(conversation_id: str) -> str:
    return f"{CONVERSATIONS_URI}/{quote(conversation_id, safe='')}/messages"


def split_message_uri(uri: str) -> str | None:
    """Conversation id of an event URI like /lol-chat/v1/conversations/<id>/messages/<mid>."""
    rest = uri[len(CONVERSATIONS_URI) + 1 :]
    if "/messages" not in rest:
        return None
    return unquote(rest.split("/messages", 1)[0])


class ChatFeature(Feature):
    name = "chat"
    # phase, lobby and champ select session decide which room is shown
    subscriptions = (CONVERSATIONS_URI, PHASE_URI, CHAMP_SELECT_URI, LOBBY_URI)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._conversations: dict[str, str] = {}  # id -> type
        self._current: str | None = None
        self._current_room = ""  # "lobby" | "champ_select" | "post_game"
        self._messages: list[dict[str, Any]] = []
        self._my_puuid = ""
        self._names: dict[str, str] = {}
        self._last_list_load = 0.0

    # --- room selection ---------------------------------------------------

    async def on_connect(self) -> None:
        try:
            me = await self.ctx.lcu.request("GET", ME_URI)
            self._my_puuid = str((me or {}).get("puuid") or "")
        except LcuError:
            self._my_puuid = ""
        await self._load_conversations()
        await self._sync()

    async def on_disconnect(self) -> None:
        self._conversations, self._current, self._messages = {}, None, []
        self.ctx.changed()

    async def _load_conversations(self) -> None:
        self._last_list_load = time.monotonic()
        try:
            data = await self.ctx.lcu.request("GET", CONVERSATIONS_URI)
        except LcuError as exc:
            log.debug("Could not load conversations: %s", exc.message)
            return
        for conv in data if isinstance(data, list) else []:
            if isinstance(conv, dict) and conv.get("id"):
                self._conversations[str(conv["id"])] = str(conv.get("type") or "")

    def _wanted(self) -> tuple[str, str] | None:
        """(room, conversation id prefix) for the current phase."""
        gameflow = self.ctx.get_feature("gameflow")
        room = ROOMS.get(getattr(gameflow, "phase", ""))
        if room == "lobby":
            lobby = self.ctx.get_feature("lobby")
            chat_id = lobby.chat_room() if lobby is not None else ""
            return (room, f"{chat_id}@") if chat_id else None
        if room == "champ_select":
            champ = self.ctx.get_feature("champ_select")
            chat_id = champ.chat_room() if champ is not None else ""
            return (room, f"{chat_id}@") if chat_id else None
        if room == "post_game":
            game_id = getattr(gameflow, "game_id", 0)
            return (room, f"{game_id}-eog@") if game_id else None
        return None

    def _find(self, wanted: tuple[str, str]) -> str | None:
        room, prefix = wanted
        conv_type = ROOM_TYPES[room]
        return next(
            (cid for cid, t in self._conversations.items() if (conv_type is None or t == conv_type) and cid.startswith(prefix)),
            None,
        )

    async def _sync(self) -> None:
        wanted = self._wanted()
        if wanted is None:
            if self._current is not None:
                self._current, self._current_room, self._messages = None, "", []
                self.ctx.changed()
            return
        cid = self._find(wanted)
        if cid is None and time.monotonic() - self._last_list_load > LIST_RETRY_SECONDS:
            await self._load_conversations()  # the room may exist before its create event arrived
            cid = self._find(wanted)
        if cid == self._current:
            return
        self._current, self._current_room, self._messages = cid, wanted[0], []
        if cid is not None:
            await self._load_messages(cid)
        self.ctx.changed()

    async def _load_messages(self, cid: str) -> None:
        try:
            data = await self.ctx.lcu.request("GET", messages_uri(cid))
        except LcuError as exc:
            log.debug("Could not load chat messages: %s", exc.message)
            return
        for msg in data if isinstance(data, list) else []:
            await self._add(msg)

    # --- events -------------------------------------------------------------

    async def on_event(self, event: LcuEvent) -> None:
        if event.uri in (PHASE_URI, CHAMP_SELECT_URI, LOBBY_URI):
            await self._sync()
            return
        if not event.uri.startswith(CONVERSATIONS_URI + "/"):
            return
        cid = split_message_uri(event.uri)
        if cid is not None:
            if cid == self._current and event.event_type == "Create" and await self._add(event.data):
                self.ctx.changed()
            return
        # a conversation was created, changed or removed
        conv_id = unquote(event.uri[len(CONVERSATIONS_URI) + 1 :])
        if event.event_type == "Delete":
            self._conversations.pop(conv_id, None)
        elif isinstance(event.data, dict):
            self._conversations[conv_id] = str(event.data.get("type") or "")
        await self._sync()

    async def _add(self, msg: Any) -> bool:
        """Add a message to the current room; False if it is unknown or already there."""
        if not isinstance(msg, dict) or not msg.get("id"):
            return False
        mid = str(msg["id"])
        if any(m["id"] == mid for m in self._messages):
            return False
        kind = msg.get("type")
        body = str(msg.get("body") or "")
        puuid = str(msg.get("fromPuuid") or "")
        name = await self._name(puuid)
        if kind == "system":
            template = SYSTEM_TEXT.get(body)
            if template is None:
                return False
            body = template.format(name=name)
        elif kind not in ("chat", "groupchat"):
            return False
        self._messages.append(
            {
                "id": mid,
                "from": name,
                "me": bool(puuid) and puuid == self._my_puuid,
                "body": body,
                "time": str(msg.get("timestamp") or ""),
                "system": kind == "system",
            }
        )
        del self._messages[:-MAX_MESSAGES]
        return True

    async def _name(self, puuid: str) -> str:
        if puuid and puuid == self._my_puuid:
            return "Du"
        champ = self.ctx.get_feature("champ_select")
        if champ is not None and self._current_room == "champ_select":
            team = champ.team_names()
            if puuid in team:
                return team[puuid]
        lobby = self.ctx.get_feature("lobby")
        if lobby is not None and self._current_room == "lobby" and lobby.member_names().get(puuid):
            return lobby.member_names()[puuid]
        eog = self.ctx.get_feature("end_of_game")
        if eog is not None and self._current_room == "post_game" and eog.player_names().get(puuid):
            return eog.player_names()[puuid]
        if puuid and puuid not in self._names:
            self._names[puuid] = ""
            try:
                summoner = await self.ctx.lcu.request("GET", SUMMONER_BY_PUUID.format(puuid))
            except LcuError:
                summoner = None
            if isinstance(summoner, dict) and summoner.get("gameName"):
                self._names[puuid] = f"{summoner['gameName']}#{summoner.get('tagLine') or ''}".rstrip("#")
        return self._names.get(puuid) or "Spieler"

    def state(self) -> dict[str, Any]:
        if self._current is None:
            return {"room": None, "messages": []}
        return {"room": self._current_room, "messages": self._messages}

    # --- actions ----------------------------------------------------------------

    async def action_send(self, payload: dict[str, Any]) -> None:
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ActionError("Die Nachricht ist leer.")
        text = text.strip()
        if len(text) > MAX_LENGTH:
            raise ActionError(f"Die Nachricht ist zu lang (höchstens {MAX_LENGTH} Zeichen).")
        if self._current is None:
            raise ActionError("Gerade gibt es keinen Chat.")
        await self.ctx.lcu.request("POST", messages_uri(self._current), {"body": text, "type": "chat"})

from urllib.parse import quote

from lolqpop.features.chat import (
    CHAMP_SELECT_URI,
    CONVERSATIONS_URI,
    LOBBY_URI,
    ME_URI,
    PHASE_URI,
    messages_uri,
    split_message_uri,
)

from .fakes import event, make_controller

ROOM = "d77b3901-174c-4d79-92a3-97cbe25902a9"
CHAMP_CHAT = f"{ROOM}@lol-champ-select.eu1.pvp.net"
OLD_CHAT = "11111111-2222-3333-4444-555555555555@lol-champ-select.eu1.pvp.net"
POST_CHAT = "8065363239-eog@lol-post-game.eu1.pvp.net"
SESSION = {
    "id": ROOM,
    "gameId": 1,
    "localPlayerCellId": 0,
    "chatDetails": {"multiUserChatId": ROOM},
    "timer": {"phase": "BAN_PICK"},
    "actions": [],
    # ranked: ally names hidden, the champion is shown instead
    "myTeam": [
        {"cellId": 0, "puuid": "p-me", "gameName": "Me", "championId": 0},
        {"cellId": 1, "puuid": "p-ally", "gameName": "", "championId": 103},
    ],
    "theirTeam": [],
}


def msg(mid, puuid, body, kind="chat"):
    return {"id": mid, "type": kind, "fromPuuid": puuid, "body": body, "timestamp": "2026-12-04T13:44:35.544Z"}


async def in_champ_select(conversations=None, messages=None):
    controller, lcu, _ = make_controller()
    controller.game_data.set_data([{"id": 103, "name": "Ahri", "alias": "Ahri"}], [])
    lcu.on("GET", ME_URI, {"puuid": "p-me"})
    lcu.on("GET", CONVERSATIONS_URI, conversations if conversations is not None else [
        {"id": OLD_CHAT, "type": "championSelect"}, {"id": CHAMP_CHAT, "type": "championSelect"}, {"id": "x@pvp.net", "type": "chat"},
    ])
    lcu.on("GET", messages_uri(CHAMP_CHAT), messages if messages is not None else [
        msg("m1", "p-ally", "joined_room", "system"), msg("m2", "p-ally", "hi"), msg("m3", "p-me", "hello"),
    ])
    controller.features["gameflow"].phase = "ChampSelect"
    await controller.features["champ_select"].on_event(event("/lol-champ-select/v1/session", SESSION, "Create"))
    chat = controller.features["chat"]
    await chat.on_connect()
    return controller, lcu, chat


def test_split_message_uri():
    uri = f"{CONVERSATIONS_URI}/{quote(CHAMP_CHAT, safe='')}/messages/abc"
    assert split_message_uri(uri) == CHAMP_CHAT
    assert split_message_uri(f"{CONVERSATIONS_URI}/{CHAMP_CHAT}/messages/abc") == CHAMP_CHAT
    assert split_message_uri(f"{CONVERSATIONS_URI}/{CHAMP_CHAT}") is None


async def test_picks_the_room_of_this_champ_select():
    controller, lcu, chat = await in_champ_select()
    state = chat.state()
    assert state["room"] == "champ_select"
    assert [(m["from"], m["body"], m["me"], m["system"]) for m in state["messages"]] == [
        ("Ahri", "Ahri ist beigetreten", False, True),  # hidden name -> champion
        ("Ahri", "hi", False, False),
        ("Du", "hello", True, False),
    ]
    assert lcu.calls_to("GET", messages_uri(OLD_CHAT)) == []


async def test_new_message_event_and_duplicates():
    controller, lcu, chat = await in_champ_select()
    uri = f"{messages_uri(CHAMP_CHAT)}/m4"
    await chat.on_event(event(uri, msg("m4", "p-ally", "gl hf"), "Create"))
    await chat.on_event(event(uri, msg("m4", "p-ally", "gl hf"), "Create"))
    await chat.on_event(event(f"{messages_uri(OLD_CHAT)}/m9", msg("m9", "p-x", "old room"), "Create"))
    assert [m["body"] for m in chat.state()["messages"]][-1] == "gl hf"
    assert len(chat.state()["messages"]) == 4


async def test_room_created_after_champ_select_started():
    controller, lcu, chat = await in_champ_select(conversations=[])
    assert chat.state() == {"room": None, "messages": []}
    await chat.on_event(event(f"{CONVERSATIONS_URI}/{CHAMP_CHAT}", {"id": CHAMP_CHAT, "type": "championSelect"}, "Create"))
    assert chat.state()["room"] == "champ_select" and len(chat.state()["messages"]) == 3


async def test_send_message():
    controller, lcu, chat = await in_champ_select()
    assert (await controller.run_action("chat", "send", {"text": "  mid pls  "}))["ok"] is True
    assert lcu.calls_to("POST", messages_uri(CHAMP_CHAT)) == [{"body": "mid pls", "type": "chat"}]
    for bad in ({"text": "   "}, {"text": "x" * 201}, {"text": 5}, {}):
        assert (await controller.run_action("chat", "send", bad))["ok"] is False
    assert len(lcu.calls_to("POST", messages_uri(CHAMP_CHAT))) == 1


async def test_no_chat_outside_champ_select_and_after_leaving():
    controller, lcu, chat = await in_champ_select()
    controller.features["gameflow"].phase = "Lobby"
    await chat.on_event(event(PHASE_URI, "Lobby"))
    assert chat.state() == {"room": None, "messages": []}
    assert (await controller.run_action("chat", "send", {"text": "hi"}))["ok"] is False


async def test_post_game_room_by_game_id():
    controller, lcu, chat = await in_champ_select(conversations=[{"id": POST_CHAT, "type": "postGame"}])
    lcu.on("GET", messages_uri(POST_CHAT), [msg("p1", "p-enemy", "gg")])
    lcu.on("GET", "/lol-summoner/v2/summoners/puuid/p-enemy", {"gameName": "Enemy", "tagLine": "EUW"})
    gameflow = controller.features["gameflow"]
    gameflow.phase, gameflow.game_id = "EndOfGame", 8065363239
    await chat.on_event(event(PHASE_URI, "EndOfGame"))
    state = chat.state()
    assert state["room"] == "post_game"
    assert [(m["from"], m["body"]) for m in state["messages"]] == [("Enemy#EUW", "gg")]


async def test_champ_select_session_event_triggers_sync():
    controller, lcu, chat = await in_champ_select(conversations=[])
    lcu.on("GET", CONVERSATIONS_URI, [{"id": CHAMP_CHAT, "type": "championSelect"}])
    chat._last_list_load = 0  # pretend the last list load is long ago
    await chat.on_event(event(CHAMP_SELECT_URI, SESSION))
    assert chat.state()["room"] == "champ_select"


PARTY = "e7d4b172-6696-4c17-8c2a-18c43d64b96e"
LOBBY_CHAT = f"{PARTY}@lol-pre-game.eu1.pvp.net"
OLD_LOBBY_CHAT = "99999999-6696-4c17-8c2a-18c43d64b96e@lol-pre-game.eu1.pvp.net"
LOBBY = {
    "partyId": PARTY,
    "multiUserChatId": PARTY,
    "gameConfig": {"queueId": 420, "maxLobbySize": 5},
    "localMember": {"puuid": "p-me", "gameName": "Me", "gameTag": "EUW", "isLeader": True},
    "members": [
        {"puuid": "p-me", "gameName": "Me", "gameTag": "EUW", "isLeader": True},
        {"puuid": "p-friend", "gameName": "Friend", "gameTag": "1234"},
    ],
    "invitations": [],
}


async def in_lobby():
    controller, lcu, _ = make_controller()
    lcu.on("GET", ME_URI, {"puuid": "p-me"})
    lcu.on("GET", LOBBY_URI, LOBBY)
    # the lobby room's type is not "lobby" (custom games: "customGame"), the id decides
    lcu.on("GET", CONVERSATIONS_URI, [{"id": OLD_LOBBY_CHAT, "type": "customGame"}, {"id": LOBBY_CHAT, "type": "customGame"}])
    lcu.on("GET", messages_uri(LOBBY_CHAT), [msg("m1", "p-friend", "hi"), msg("m2", "p-me", "hey")])
    controller.features["gameflow"].phase = "Lobby"
    await controller.features["lobby"].on_connect()
    chat = controller.features["chat"]
    await chat.on_connect()
    return controller, lcu, chat


async def test_lobby_room_by_party_chat_id():
    controller, lcu, chat = await in_lobby()
    state = chat.state()
    assert state["room"] == "lobby"
    assert [(m["from"], m["body"], m["me"]) for m in state["messages"]] == [("Friend#1234", "hi", False), ("Du", "hey", True)]
    assert lcu.calls_to("GET", messages_uri(OLD_LOBBY_CHAT)) == []
    assert (await controller.run_action("chat", "send", {"text": "los?"}))["ok"] is True
    assert lcu.calls_to("POST", messages_uri(LOBBY_CHAT)) == [{"body": "los?", "type": "chat"}]


async def test_lobby_room_stays_while_searching_and_goes_without_lobby():
    controller, lcu, chat = await in_lobby()
    controller.features["gameflow"].phase = "Matchmaking"
    await chat.on_event(event(PHASE_URI, "Matchmaking"))
    assert chat.state()["room"] == "lobby"
    await controller.features["lobby"].on_event(event(LOBBY_URI, None, "Delete"))
    controller.features["gameflow"].phase = "None"
    await chat.on_event(event(LOBBY_URI, None, "Delete"))
    assert chat.state() == {"room": None, "messages": []}

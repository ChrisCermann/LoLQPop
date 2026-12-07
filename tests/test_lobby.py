import asyncio
import copy

from lolqpop.config import Config
from lolqpop.features.lobby import LOBBY_URI, SEARCH_URI, SUMMONER_BY_PUUID

from .fakes import event, make_controller

ME = {"puuid": "p-me", "gameName": "Me", "gameTag": "EUW", "isLeader": True, "summonerIconId": 29,
      "firstPositionPreference": "MIDDLE", "secondPositionPreference": "UNSELECTED"}
FRIEND = {"puuid": "p-friend", "summonerName": "", "isLeader": False, "summonerIconId": 7,
          "firstPositionPreference": "UTILITY", "secondPositionPreference": "BOTTOM"}
LOBBY = {
    "partyId": "party-1",
    "canStartActivity": True,
    "gameConfig": {"queueId": 420, "maxLobbySize": 2, "isCustom": False, "showPositionSelector": True},
    "localMember": ME,
    "members": [ME],
    "invitations": [{"toSummonerName": "Buddy", "state": "Pending"}, {"toSummonerName": "Old", "state": "Declined"}],
}


def with_friend(lobby=LOBBY):
    new = copy.deepcopy(lobby)
    new["members"].append(FRIEND)
    return new


async def started(lobby=LOBBY, config=None):
    controller, lcu, notifier = make_controller(config)
    lcu.on("GET", LOBBY_URI, lobby)
    lcu.on("GET", SUMMONER_BY_PUUID.format("p-friend"), {"gameName": "Friend", "tagLine": "1234"})
    feature = controller.features["lobby"]
    await feature.on_connect()
    return controller, lcu, notifier, feature


async def settle():
    await asyncio.sleep(0)
    await asyncio.sleep(0)


async def test_state():
    _, _, _, feature = await started(with_friend())
    state = feature.state()
    assert state["active"] and state["size"] == 2 and state["queue_id"] == 420
    assert state["members"][0] == {"name": "Me#EUW", "icon": "/lol-game-data/assets/v1/profile-icons/29.jpg",
                                   "leader": True, "me": True, "positions": ["middle"],
                                   "bot": False, "bot_champion_id": 0, "summoner_id": 0, "may_invite": False}
    friend = state["members"][1]
    assert friend["name"] == "Friend#1234"  # resolved by puuid
    assert friend["positions"] == ["utility", "bottom"] and friend["me"] is False
    assert state["invitations"] == [{"name": "Buddy", "state": "Pending"}]
    assert state["is_leader"] and state["can_start"]


async def test_no_lobby():
    controller, lcu, _ = make_controller()
    feature = controller.features["lobby"]
    await feature.on_connect()  # GET answers 404
    assert feature.state() == {"active": False, "queues": [], "custom_modes": [], "received": []}


async def test_push_when_someone_joins():
    _, _, notifier, feature = await started()
    await feature.on_event(event(LOBBY_URI, with_friend()))
    await settle()
    assert notifier.lobby_joins == [("Friend#1234", 2, 2)]
    # updates without new members don't push again
    await feature.on_event(event(LOBBY_URI, with_friend()))
    await settle()
    assert len(notifier.lobby_joins) == 1


async def test_no_push_when_joining_another_party_or_on_start():
    _, _, notifier, feature = await started(with_friend())  # initial state: no push
    other = with_friend(dict(LOBBY, partyId="party-2"))
    await feature.on_event(event(LOBBY_URI, other))
    await feature.on_event(event(LOBBY_URI, None, "Delete"))
    await feature.on_event(event(LOBBY_URI, with_friend()))  # new lobby after none
    await settle()
    assert notifier.lobby_joins == []


async def test_push_can_be_disabled():
    config = Config()
    config.lobby.notify_join = False
    _, _, notifier, feature = await started(config=config)
    await feature.on_event(event(LOBBY_URI, with_friend()))
    await settle()
    assert notifier.lobby_joins == []


async def test_start_and_cancel_search():
    controller, lcu, _, _ = await started()
    assert (await controller.run_action("lobby", "start_search", {}))["ok"] is True
    assert (await controller.run_action("lobby", "cancel_search", {}))["ok"] is True
    assert lcu.calls_to("POST", SEARCH_URI) == [None]
    assert lcu.calls_to("DELETE", SEARCH_URI) == [None]


async def test_start_search_only_as_leader_and_when_allowed():
    not_leader = copy.deepcopy(LOBBY)
    not_leader["members"][0]["isLeader"] = False
    controller, lcu, _, _ = await started(not_leader)
    result = await controller.run_action("lobby", "start_search", {})
    assert result == {"ok": False, "error": "Nur der Lobby-Leiter kann die Suche starten."}

    controller, lcu, _, _ = await started(dict(LOBBY, canStartActivity=False))
    assert (await controller.run_action("lobby", "start_search", {}))["ok"] is False
    assert lcu.calls_to("POST", SEARCH_URI) == []


async def test_actions_without_lobby():
    controller, lcu, _ = make_controller()
    assert (await controller.run_action("lobby", "start_search", {}))["ok"] is False
    assert (await controller.run_action("lobby", "cancel_search", {}))["ok"] is False


# --- lobby from the phone -------------------------------------------------------

from lolqpop.features.lobby import (  # noqa: E402
    CUSTOM_START_URI,
    FRIENDS_URI,
    INVITE_URI,
    POSITIONS_URI,
    QUEUES_URI,
    RECEIVED_URI,
    build_custom_modes,
    build_friends,
    build_queues,
    received_uri,
)

QUEUES = [
    {"id": 420, "description": "Ranked Solo/Duo", "queueAvailability": "Available", "isVisible": True, "isCustom": False,
     "category": "PvP", "gameSelectModeGroup": "kSummonersRift", "gameSelectCategory": "kPvP", "gameSelectPriority": 20,
     "isRanked": True, "showPositionSelector": True},
    {"id": 400, "description": "Draft Pick", "queueAvailability": "Available", "isVisible": True, "isCustom": False,
     "category": "PvP", "gameSelectModeGroup": "kSummonersRift", "gameSelectCategory": "kPvP", "gameSelectPriority": 30,
     "showPositionSelector": True},
    {"id": 450, "description": "ARAM", "queueAvailability": "Available", "isVisible": True, "isCustom": False,
     "category": "PvP", "gameSelectModeGroup": "kARAM", "gameSelectCategory": "kPvP", "gameSelectPriority": 40},
    {"id": 890, "description": "Intermediate", "queueAvailability": "Available", "isVisible": True, "isCustom": False,
     "category": "VersusAi", "gameSelectModeGroup": "kSummonersRift", "gameSelectCategory": "kVersusAI", "gameSelectPriority": 50},
    {"id": 6110, "description": "TFT", "queueAvailability": "Available", "isVisible": True, "isCustom": False,
     "category": "PvP", "gameSelectModeGroup": "kTeamfightTactics"},
    {"id": 999, "description": "Gone", "queueAvailability": "DoesntMeetRequirements", "isVisible": True, "category": "PvP"},
    {"id": 3270, "description": "Custom", "queueAvailability": "Available", "isVisible": True, "isCustom": True, "category": "Custom"},
]
FRIENDS = [
    {"puuid": "p-off", "summonerId": 1, "gameName": "Sleepy", "gameTag": "EUW", "availability": "offline", "product": "", "icon": 1},
    {"puuid": "p-on", "summonerId": 2, "gameName": "Buddy", "gameTag": "EUW", "availability": "chat",
     "product": "league_of_legends", "icon": 588, "lol": {"gameStatus": "outOfGame"}},
    {"puuid": "p-game", "summonerId": 3, "gameName": "Busy", "gameTag": "EUW", "availability": "dnd",
     "product": "league_of_legends", "icon": 7, "lol": {"gameStatus": "inGame"}},
    {"summonerId": 4, "gameName": "NoPuuid"},
]
INVITE = {"invitationId": "inv-1", "fromPuuid": "p-friend", "fromSummonerName": "", "state": "Pending",
          "canAcceptInvitation": True, "gameConfig": {"queueId": 450}}


def test_build_queues_sorted_and_filtered():
    queues = build_queues(QUEUES)
    assert [(q["id"], q["group"]) for q in queues] == [
        (400, "Kluft der Beschwörer"), (420, "Kluft der Beschwörer"), (450, "ARAM"), (890, "Gegen KI"),
    ]
    assert queues[1] == {"id": 420, "name": "Ranked Solo/Duo", "group": "Kluft der Beschwörer", "ranked": True, "positions": True}


def test_build_friends_online_first():
    friends = build_friends(FRIENDS)
    assert [(f["name"], f["status"], f["online"]) for f in friends] == [
        ("Buddy#EUW", "chat", True), ("Busy#EUW", "ingame", True), ("Sleepy#EUW", "offline", False),
    ]
    assert friends[0]["icon"] == "/lol-game-data/assets/v1/profile-icons/588.jpg"


async def no_lobby_controller():
    controller, lcu, notifier = make_controller()
    lcu.on("GET", QUEUES_URI, QUEUES)
    lcu.on("GET", FRIENDS_URI, FRIENDS)
    lcu.on("GET", SUMMONER_BY_PUUID.format("p-friend"), {"gameName": "Friend", "tagLine": "1234"})
    feature = controller.features["lobby"]
    await feature.on_connect()
    return controller, lcu, notifier, feature


async def test_create_lobby_and_change_mode():
    controller, lcu, _, feature = await no_lobby_controller()
    assert [q["id"] for q in feature.state()["queues"]] == [400, 420, 450, 890]
    assert (await controller.run_action("lobby", "create_lobby", {"queue_id": 450}))["ok"] is True
    assert (await controller.run_action("lobby", "create_lobby", {"queue_id": 6110}))["ok"] is False  # TFT not offered
    assert lcu.calls_to("POST", LOBBY_URI) == [{"queueId": 450}]


async def test_only_leader_changes_mode():
    not_leader = copy.deepcopy(LOBBY)
    not_leader["members"][0]["isLeader"] = False
    controller, lcu, _, _ = await started(not_leader)
    lcu.on("GET", QUEUES_URI, QUEUES)
    result = await controller.run_action("lobby", "create_lobby", {"queue_id": 450})
    assert result == {"ok": False, "error": "Nur der Lobby-Leiter kann den Modus ändern."}


async def test_leave_lobby():
    controller, lcu, _, _ = await started()
    assert (await controller.run_action("lobby", "leave_lobby", {}))["ok"] is True
    assert lcu.calls_to("DELETE", LOBBY_URI) == [None]


async def test_set_positions():
    controller, lcu, _, feature = await started()
    assert feature.state()["my_positions"] == ["MIDDLE", "UNSELECTED"]
    assert (await controller.run_action("lobby", "set_positions", {"first": "JUNGLE", "second": "TOP"}))["ok"] is True
    assert (await controller.run_action("lobby", "set_positions", {"first": "FILL", "second": "TOP"}))["ok"] is True
    assert (await controller.run_action("lobby", "set_positions", {"first": "TOP", "second": "TOP"}))["ok"] is False
    assert (await controller.run_action("lobby", "set_positions", {"first": "SUPPORT", "second": "TOP"}))["ok"] is False
    assert lcu.calls_to("PUT", POSITIONS_URI) == [
        {"firstPreference": "JUNGLE", "secondPreference": "TOP"},
        {"firstPreference": "FILL", "secondPreference": "UNSELECTED"},
    ]


async def test_invite_friend():
    controller, lcu, _, _ = await started()
    lcu.on("GET", FRIENDS_URI, FRIENDS)
    assert (await controller.run_action("lobby", "invite", {"puuid": "p-on"}))["ok"] is False  # list not loaded yet
    friends = await controller.run_action("lobby", "friends", {})
    assert friends["ok"] and friends["data"][0]["name"] == "Buddy#EUW"
    assert (await controller.run_action("lobby", "invite", {"puuid": "p-on"}))["ok"] is True
    assert lcu.calls_to("POST", INVITE_URI) == [[{"toSummonerId": 2, "toPuuid": "p-on"}]]


async def test_invite_needs_lobby():
    controller, lcu, _, _ = await no_lobby_controller()
    await controller.run_action("lobby", "friends", {})
    result = await controller.run_action("lobby", "invite", {"puuid": "p-on"})
    assert result == {"ok": False, "error": "Erstelle zuerst eine Lobby."}


async def test_received_invitation_push_accept_decline():
    controller, lcu, notifier, feature = await no_lobby_controller()
    await feature.on_event(event(RECEIVED_URI, [INVITE, dict(INVITE, invitationId="old", state="Declined")]))
    await feature.on_event(event(RECEIVED_URI, [INVITE]))  # same invitation again: no second push
    await settle()
    assert feature.state()["received"] == [{"id": "inv-1", "from": "Friend#1234", "queue": "ARAM", "can_accept": True}]
    assert notifier.lobby_invites == [("Friend#1234", "ARAM")]
    assert (await controller.run_action("lobby", "accept_invite", {"id": "inv-1"}))["ok"] is True
    assert (await controller.run_action("lobby", "decline_invite", {"id": "inv-1"}))["ok"] is True
    assert (await controller.run_action("lobby", "accept_invite", {"id": "nope"}))["ok"] is False
    assert lcu.calls_to("POST", received_uri("inv-1", "accept")) == [None]
    assert lcu.calls_to("POST", received_uri("inv-1", "decline")) == [None]


async def test_invite_push_can_be_disabled():
    config = Config()
    config.lobby.notify_invite = False
    controller, lcu, notifier = make_controller(config)
    feature = controller.features["lobby"]
    await feature.on_event(event(RECEIVED_URI, [INVITE]))
    await settle()
    assert notifier.lobby_invites == [] and len(feature.state()["received"]) == 1


# --- custom games ---------------------------------------------------------------

CUSTOM_QUEUES = [
    {"id": 3100, "isCustom": True, "queueAvailability": "Available", "mapId": 11, "gameMode": "CLASSIC",
     "description": "SR Blind Pick Custom", "gameTypeConfig": {"id": 19}},
    {"id": 3140, "isCustom": True, "queueAvailability": "Available", "mapId": 11, "gameMode": "PRACTICETOOL",
     "description": "Multiplayer Practice Tool Custom", "gameTypeConfig": {"id": 19}},
    {"id": 3200, "isCustom": True, "queueAvailability": "Available", "mapId": 12, "gameMode": "ARAM",
     "description": "Howling Abyss Blind Custom", "gameTypeConfig": {"id": 19}},
    {"id": 3000, "isCustom": True, "queueAvailability": "Available", "mapId": 22, "gameMode": "TFT",
     "description": "TFT Standard Custom", "gameTypeConfig": {"id": 19}},
    {"id": 3150, "isCustom": True, "queueAvailability": "PlatformDisabled", "mapId": 11, "gameMode": "URF",
     "description": "", "gameTypeConfig": {"id": 21}},
]


def test_build_custom_modes():
    modes = build_custom_modes(QUEUES + CUSTOM_QUEUES)
    assert [(m["key"], m["name"]) for m in modes] == [
        ("practice", "Übungstool (allein)"),
        ("3140", "Multiplayer Practice Tool Custom"),
        ("3100", "SR Blind Pick Custom"),
        ("3200", "Howling Abyss Blind Custom"),
    ]
    assert modes[0]["_config"]["team_size"] == 1 and modes[1]["_config"]["team_size"] == 5


async def test_create_custom_game():
    controller, lcu, _ = make_controller()
    lcu.on("GET", QUEUES_URI, QUEUES + CUSTOM_QUEUES)
    feature = controller.features["lobby"]
    await feature.on_connect()
    assert [m["key"] for m in feature.state()["custom_modes"]] == ["practice", "3140", "3100", "3200"]
    assert "_config" not in feature.state()["custom_modes"][0]
    ok = await controller.run_action("lobby", "create_custom", {"mode": "practice", "name": " Test ", "password": ""})
    assert ok["ok"] is True
    assert lcu.calls_to("POST", LOBBY_URI) == [{
        "queueId": 3140,
        "isCustom": True,
        "customGameLobby": {
            "lobbyName": "Test",
            "lobbyPassword": "",
            "configuration": {"gameMode": "PRACTICETOOL", "mapId": 11, "mutators": {"id": 19}, "teamSize": 1,
                              "spectatorPolicy": "AllAllowed", "gameServerRegion": ""},
        },
    }]
    for payload in ({"mode": "3000", "name": "x"}, {"mode": "3100", "name": "  "}, {"mode": "3100", "name": "x" * 31}):
        assert (await controller.run_action("lobby", "create_custom", payload))["ok"] is False
    assert len(lcu.calls_to("POST", LOBBY_URI)) == 1


CUSTOM_LOBBY = copy.deepcopy(LOBBY)
CUSTOM_LOBBY["gameConfig"] = {
    "queueId": 3100, "isCustom": True, "maxLobbySize": 10, "maxTeamSize": 5, "showPositionSelector": False,
    "customLobbyName": "Abend", "customMutatorName": "Blind Pick",
    "customTeam100": [ME], "customTeam200": [{"isBot": True, "botChampionId": 22, "summonerName": "Ashe Bot"}],
    "customSpectators": [],
}


async def test_custom_lobby_state_and_start():
    controller, lcu, _, feature = await started(CUSTOM_LOBBY)
    custom = feature.state()["custom"]
    assert custom["name"] == "Abend" and custom["mode"] == "Blind Pick" and custom["team_size"] == 5
    assert custom["teams"][0][0]["me"] is True
    assert custom["teams"][1][0]["bot"] is True and custom["teams"][1][0]["bot_champion_id"] == 22
    lcu.on("POST", CUSTOM_START_URI, {"success": True, "failedPlayers": []})
    assert (await controller.run_action("lobby", "start_search", {}))["ok"] is True
    assert lcu.calls_to("POST", CUSTOM_START_URI) == [None]
    assert lcu.calls_to("POST", SEARCH_URI) == []  # no matchmaking for custom games


async def test_custom_start_failure_is_reported():
    controller, lcu, _, _ = await started(CUSTOM_LOBBY)
    lcu.on("POST", CUSTOM_START_URI, {"success": False, "failedPlayers": [{"summonerName": "Bob", "reason": "NOT_READY"}]})
    result = await controller.run_action("lobby", "start_search", {})
    assert result == {"ok": False, "error": "Das Spiel konnte nicht gestartet werden (Bob: NOT_READY)."}


async def test_normal_lobby_has_no_custom_state():
    _, _, _, feature = await started()
    assert feature.state()["custom"] is None


# --- leader rights -------------------------------------------------------------

from lolqpop.features.lobby import PARTY_TYPE_URI, member_uri  # noqa: E402


def rights_lobby(leader=True, kick=True, toggle=True):
    lobby = with_friend()
    me = dict(lobby["members"][0], summonerId=1, isLeader=leader, allowedKickOthers=kick, allowedToggleInvite=toggle)
    friend = dict(lobby["members"][1], summonerId=2, allowedInviteOthers=False)
    lobby.update(members=[me, friend], localMember=me, partyType="open")
    return lobby


async def test_rights_in_state():
    _, _, _, feature = await started(rights_lobby())
    state = feature.state()
    assert state["can_kick"] and state["can_toggle_invite"] and state["party_type"] == "open"
    assert state["members"][1]["summoner_id"] == 2 and state["members"][1]["may_invite"] is False


async def test_promote_kick_and_invite_rights():
    controller, lcu, _, _ = await started(rights_lobby())
    assert (await controller.run_action("lobby", "promote", {"summoner_id": 2}))["ok"] is True
    assert (await controller.run_action("lobby", "kick", {"summoner_id": 2}))["ok"] is True
    assert (await controller.run_action("lobby", "set_member_invite", {"summoner_id": 2, "allowed": True}))["ok"] is True
    assert (await controller.run_action("lobby", "set_member_invite", {"summoner_id": 2, "allowed": False}))["ok"] is True
    assert lcu.calls_to("POST", member_uri(2, "promote")) == [None]
    assert lcu.calls_to("POST", member_uri(2, "kick")) == [None]
    assert lcu.calls_to("POST", member_uri(2, "grant-invite")) == [None]
    assert lcu.calls_to("POST", member_uri(2, "revoke-invite")) == [None]
    # not myself, not unknown players
    assert (await controller.run_action("lobby", "kick", {"summoner_id": 1}))["ok"] is False
    assert (await controller.run_action("lobby", "promote", {"summoner_id": 99}))["ok"] is False


async def test_rights_need_leader_and_client_permission():
    controller, lcu, _, _ = await started(rights_lobby(leader=False))
    result = await controller.run_action("lobby", "kick", {"summoner_id": 2})
    assert result == {"ok": False, "error": "Nur der Lobby-Leiter darf das."}
    assert (await controller.run_action("lobby", "set_party_type", {"party_type": "closed"}))["ok"] is False
    controller, lcu, _, _ = await started(rights_lobby(kick=False, toggle=False))
    assert (await controller.run_action("lobby", "kick", {"summoner_id": 2}))["ok"] is False
    assert (await controller.run_action("lobby", "set_member_invite", {"summoner_id": 2, "allowed": True}))["ok"] is False
    assert [c for c in lcu.calls if c[0] == "POST"] == []


async def test_set_party_type():
    controller, lcu, _, _ = await started(rights_lobby())
    assert (await controller.run_action("lobby", "set_party_type", {"party_type": "closed"}))["ok"] is True
    assert (await controller.run_action("lobby", "set_party_type", {"party_type": "secret"}))["ok"] is False
    assert lcu.calls_to("PUT", PARTY_TYPE_URI) == ["closed"]


async def test_queues_are_loaded_again_after_client_start(monkeypatch):
    import lolqpop.features.lobby as lobby_module

    monkeypatch.setattr(lobby_module, "QUEUE_RETRY_SECONDS", 0.01)
    controller, lcu, _ = make_controller()
    lcu.fail("GET", QUEUES_URI, "Missing configuration data", 404)
    feature = controller.features["lobby"]
    await feature.on_connect()
    assert feature.state()["queues"] == []
    # the client is ready a moment later
    lcu.errors.pop(("GET", QUEUES_URI))
    lcu.on("GET", QUEUES_URI, QUEUES)
    for _ in range(50):
        await asyncio.sleep(0.01)
        if feature.state()["queues"]:
            break
    assert [q["id"] for q in feature.state()["queues"]] == [400, 420, 450, 890]
    await feature.on_disconnect()

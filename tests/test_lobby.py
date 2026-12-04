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
                                   "leader": True, "me": True, "positions": ["middle"]}
    friend = state["members"][1]
    assert friend["name"] == "Friend#1234"  # resolved by puuid
    assert friend["positions"] == ["utility", "bottom"] and friend["me"] is False
    assert state["invitations"] == [{"name": "Buddy", "state": "Pending"}]
    assert state["is_leader"] and state["can_start"]


async def test_no_lobby():
    controller, lcu, _ = make_controller()
    feature = controller.features["lobby"]
    await feature.on_connect()  # GET answers 404
    assert feature.state() == {"active": False}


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

import asyncio
import json

from lolqpop.config import Config
from lolqpop.features.end_of_game import EOG_URI, PHASE_URI, PLAY_AGAIN_URI, build_result

from .fakes import event, make_controller


def player(name, champ, k, d, a, me=False, cs=(150, 10)):
    return {"riotIdGameName": name, "riotIdTagLine": "EUW", "championId": champ, "isLocalPlayer": me,
            "stats": {"CHAMPIONS_KILLED": k, "NUM_DEATHS": d, "ASSISTS": a, "MINIONS_KILLED": cs[0],
                      "NEUTRAL_MINIONS_KILLED": cs[1], "TOTAL_DAMAGE_DEALT_TO_CHAMPIONS": 21000, "GOLD_EARNED": 12000}}


BLOCK = {
    "gameId": 4242,
    "gameLength": 1935,
    "gameMode": "CLASSIC",
    "gameEndedInEarlySurrender": False,
    "multiUserChatPassword": "secret",
    "teams": [
        {"isPlayerTeam": False, "isWinningTeam": False, "players": [player("Enemy", 238, 3, 8, 2)]},
        {"isPlayerTeam": True, "isWinningTeam": True, "players": [player("Me", 103, 8, 2, 10, me=True), player("Ally", 222, 5, 5, 5)]},
    ],
}


def test_build_result():
    result = build_result(BLOCK)
    assert result["win"] is True and result["duration"] == 1935 and result["remake"] is False
    assert result["me"] == {"name": "Me#EUW", "champion_id": 103, "kills": 8, "deaths": 2, "assists": 10,
                            "cs": 160, "damage": 21000, "gold": 12000, "me": True}
    assert [t["mine"] for t in result["teams"]] == [True, False]  # my team first
    assert build_result(None) is None and build_result({"teams": []}) is None


def test_build_result_tolerates_missing_stats():
    block = {"gameId": 1, "teams": [{"isPlayerTeam": True, "isWinningTeam": False, "players": [{"isLocalPlayer": True, "stats": None}]}]}
    result = build_result(block)
    assert result["win"] is False and result["me"]["kills"] == 0


async def end_of_game(config=None):
    controller, lcu, notifier = make_controller(config)
    controller.game_data.set_data([{"id": 103, "name": "Ahri", "alias": "Ahri"}], [])
    controller.features["gameflow"].phase = "EndOfGame"
    feature = controller.features["end_of_game"]
    return controller, lcu, notifier, feature


async def test_result_state_and_push_once(no_dumps_in_project):
    controller, lcu, notifier, feature = await end_of_game()
    await feature.on_event(event(EOG_URI, BLOCK, "Create"))
    await feature.on_event(event(EOG_URI, BLOCK, "Update"))
    await asyncio.sleep(0)
    state = feature.state()
    assert state["active"] is True and state["win"] is True and state["me"]["champion_id"] == 103
    assert notifier.game_results == [("Sieg!", "Ahri 8/2/10 · 32:15")]
    dump = json.loads((no_dumps_in_project / "endofgame-last.json").read_text(encoding="utf-8"))
    assert dump["gameId"] == 4242 and "multiUserChatPassword" not in dump


async def test_result_only_shown_after_the_game():
    controller, lcu, notifier, feature = await end_of_game()
    await feature.on_event(event(EOG_URI, BLOCK, "Create"))
    controller.features["gameflow"].phase = "Lobby"
    assert feature.state() == {"active": False}


async def test_result_loaded_when_phase_changes():
    controller, lcu, notifier, feature = await end_of_game()
    lcu.on("GET", EOG_URI, BLOCK)
    await feature.on_event(event(PHASE_URI, "EndOfGame"))
    assert feature.state()["active"] is True


async def test_push_can_be_disabled():
    config = Config()
    config.end_of_game.notify_result = False
    controller, lcu, notifier, feature = await end_of_game(config)
    await feature.on_event(event(EOG_URI, BLOCK, "Create"))
    await asyncio.sleep(0)
    assert notifier.game_results == [] and feature.state()["active"] is True


async def test_remake_title():
    controller, lcu, notifier, feature = await end_of_game()
    await feature.on_event(event(EOG_URI, dict(BLOCK, gameEndedInEarlySurrender=True), "Create"))
    await asyncio.sleep(0)
    assert notifier.game_results[0][0] == "Remake"


async def test_play_again():
    controller, lcu, notifier, feature = await end_of_game()
    assert (await controller.run_action("end_of_game", "play_again", {}))["ok"] is True
    assert lcu.calls_to("POST", PLAY_AGAIN_URI) == [None]
    controller.features["gameflow"].phase = "InProgress"
    assert (await controller.run_action("end_of_game", "play_again", {}))["ok"] is False


async def test_post_game_chat_uses_names_from_result():
    from lolqpop.features.chat import CONVERSATIONS_URI, ME_URI, messages_uri

    controller, lcu, notifier, feature = await end_of_game()
    block = json.loads(json.dumps(BLOCK))
    block["teams"][0]["players"][0]["puuid"] = "p-enemy"
    await feature.on_event(event(EOG_URI, block, "Create"))
    room = "4242-eog@lol-post-game.eu1.pvp.net"
    lcu.on("GET", ME_URI, {"puuid": "p-me"})
    lcu.on("GET", CONVERSATIONS_URI, [{"id": room, "type": "postGame"}])
    lcu.on("GET", messages_uri(room), [{"id": "m1", "type": "chat", "fromPuuid": "p-enemy", "body": "gg"}])
    controller.features["gameflow"].game_id = 4242
    chat = controller.features["chat"]
    await chat.on_connect()
    assert [(m["from"], m["body"]) for m in chat.state()["messages"]] == [("Enemy#EUW", "gg")]

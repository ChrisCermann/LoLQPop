import json

from lolqpop.features.champ_select import (
    REROLL_POINTS_URI,
    REROLL_URI,
    SESSION_URI,
    action_uri,
    bench_swap_uri,
    build_view,
)

from .fakes import event
from .test_champ_select import AHRI, JINX, LUX, ZED, started

# ARAM session (trimmed): no pick turns, random champions, bench and rerolls.
# Some clients still list a pick action per player, which must be ignored.
ARAM_SESSION = {
    "gameId": 815,
    "localPlayerCellId": 1,
    "benchEnabled": True,
    "allowRerolling": True,
    "benchChampions": [{"championId": LUX, "isPriority": False}, {"championId": ZED, "isPriority": True}],
    "timer": {"phase": "BAN_PICK", "adjustedTimeLeftInPhase": 50000, "totalTimeInPhase": 60000},
    "actions": [[
        {"id": 7, "actorCellId": 1, "championId": AHRI, "completed": False, "isAllyAction": True, "isInProgress": True, "type": "pick"},
    ]],
    "myTeam": [
        {"cellId": 0, "championId": JINX, "championPickIntent": 0, "gameName": "Ally", "tagLine": "EUW", "spell1Id": 4, "spell2Id": 32},
        {"cellId": 1, "championId": AHRI, "championPickIntent": 99, "gameName": "Me", "tagLine": "EUW", "spell1Id": 4, "spell2Id": 32},
    ],
    "theirTeam": [],
}


def test_view_bench_mode():
    view = build_view(ARAM_SESSION)
    assert view["bench"] == {"enabled": True, "champions": [LUX, ZED], "can_reroll": True, "rerolls": None}
    assert view["me"]["champion_id"] == AHRI  # the assigned champion, not a pick intent
    assert view["me"]["locked"] is True
    assert view["me"]["action"] is None and view["me"]["can_set_intent"] is False
    assert view["turn"]["mine"] is False


def test_view_normal_mode_has_no_bench():
    from .test_champ_select import SESSION_BAN_PHASE

    assert build_view(SESSION_BAN_PHASE)["bench"]["enabled"] is False


async def test_bench_swap():
    controller, lcu, _ = await started(ARAM_SESSION)
    assert (await controller.run_action("champ_select", "bench_swap", {"champion_id": ZED}))["ok"] is True
    assert lcu.calls_to("POST", bench_swap_uri(ZED)) == [None]
    result = await controller.run_action("champ_select", "bench_swap", {"champion_id": JINX})
    assert result["ok"] is False


async def test_no_hover_or_lock_in_bench_mode():
    controller, lcu, _ = await started(ARAM_SESSION)
    assert (await controller.run_action("champ_select", "hover", {"champion_id": LUX}))["ok"] is False
    assert (await controller.run_action("champ_select", "lock", {"champion_id": LUX}))["ok"] is False
    assert lcu.calls_to("PATCH", action_uri(7)) == []


async def test_reroll_with_points():
    controller, lcu, feature = await started(ARAM_SESSION)
    # loaded at start: none available yet in the fake
    lcu.on("GET", REROLL_POINTS_URI, {"numberOfRolls": 2, "maxRolls": 2})
    assert (await controller.run_action("champ_select", "reroll", {}))["ok"] is True
    assert lcu.calls_to("POST", REROLL_URI) == [None]
    assert feature.state()["bench"]["rerolls"] == 2


async def test_reroll_without_points_rejected():
    controller, lcu, feature = await started(ARAM_SESSION)
    lcu.on("GET", REROLL_POINTS_URI, {"numberOfRolls": 0})
    await feature._refresh_reroll_points()
    assert (await controller.run_action("champ_select", "reroll", {}))["ok"] is False
    assert lcu.calls_to("POST", REROLL_URI) == []


async def test_reroll_not_allowed():
    session = dict(ARAM_SESSION, allowRerolling=False)
    controller, lcu, _ = await started(session)
    assert (await controller.run_action("champ_select", "reroll", {}))["ok"] is False


async def test_aram_session_dumped_once_per_game(no_dumps_in_project):
    controller, lcu, feature = await started(ARAM_SESSION)
    dump = no_dumps_in_project / "champselect-aram.json"
    assert json.loads(dump.read_text(encoding="utf-8"))["session"]["gameId"] == 815
    dump.unlink()
    await feature.on_event(event(SESSION_URI, ARAM_SESSION))
    assert not dump.exists()

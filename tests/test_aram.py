import copy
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

# ARAM session after the champions are assigned (trimmed from a real ARAM: Mayhem dump):
# the pick actions are completed, champions come from myTeam, bench and rerolls.
ARAM_SESSION = {
    "gameId": 815,
    "localPlayerCellId": 1,
    "benchEnabled": True,
    "allowRerolling": True,
    "allowSubsetChampionPicks": True,
    "hasSimultaneousPicks": True,
    "chatDetails": {"multiUserChatPassword": "secret-jwt"},
    "benchChampions": [{"championId": LUX, "isPriority": False}, {"championId": ZED, "isPriority": True}],
    "timer": {"phase": "FINALIZATION", "adjustedTimeLeftInPhase": 30000, "totalTimeInPhase": 30000},
    "actions": [[
        {"id": 0, "actorCellId": 0, "championId": JINX, "completed": True, "isAllyAction": True, "isInProgress": False, "type": "pick"},
        {"id": 1, "actorCellId": 1, "championId": AHRI, "completed": True, "isAllyAction": True, "isInProgress": False, "type": "pick"},
    ]],
    "myTeam": [
        {"cellId": 0, "championId": JINX, "championPickIntent": 0, "gameName": "Ally", "tagLine": "EUW", "spell1Id": 4, "spell2Id": 32},
        {"cellId": 1, "championId": AHRI, "championPickIntent": 0, "gameName": "Me", "tagLine": "EUW", "spell1Id": 4, "spell2Id": 32},
    ],
    "theirTeam": [],
}


def mayhem_start():
    """ARAM: Mayhem start: everyone picks one of a few suggested champions at the same time."""
    s = copy.deepcopy(ARAM_SESSION)
    s["timer"]["phase"] = "BAN_PICK"
    for a in s["actions"][0]:
        a.update(championId=0, completed=False, isInProgress=True)
    for p in s["myTeam"]:
        p["championId"] = 0
    return s


def test_view_bench_mode():
    view = build_view(ARAM_SESSION)
    assert view["bench"] == {"enabled": True, "picking": False, "champions": [LUX, ZED], "can_reroll": True, "rerolls": None}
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


async def test_no_hover_or_lock_after_assignment():
    controller, lcu, _ = await started(ARAM_SESSION)
    assert (await controller.run_action("champ_select", "hover", {"champion_id": LUX}))["ok"] is False
    assert (await controller.run_action("champ_select", "lock", {"champion_id": LUX}))["ok"] is False
    assert lcu.calls_to("PATCH", action_uri(1)) == []


def test_view_mayhem_start_is_a_normal_pick():
    view = build_view(mayhem_start())
    assert view["bench"]["enabled"] is False and view["bench"]["picking"] is True
    assert view["me"]["action"] == {"id": 1, "type": "pick", "champion_id": 0}
    assert view["me"]["locked"] is False
    assert view["turn"]["mine"] is True


async def test_mayhem_start_pick_from_suggestions():
    # pickable ids = the suggested champions
    controller, lcu, _ = await started(mayhem_start(), pickable=(LUX, ZED))
    assert (await controller.run_action("champ_select", "hover", {"champion_id": AHRI}))["ok"] is False
    assert (await controller.run_action("champ_select", "hover", {"champion_id": ZED}))["ok"] is True
    assert lcu.calls_to("PATCH", action_uri(1)) == [{"championId": ZED}]
    # no bench swap or reroll before my champion is assigned
    assert (await controller.run_action("champ_select", "bench_swap", {"champion_id": LUX}))["ok"] is False
    assert (await controller.run_action("champ_select", "reroll", {}))["ok"] is False
    assert lcu.calls_to("POST", bench_swap_uri(LUX)) == []


async def test_reroll_with_points():
    session = {k: v for k, v in ARAM_SESSION.items()}  # no rerollsRemaining: points from the summoner
    controller, lcu, feature = await started(session)
    # loaded at start: none available yet in the fake
    lcu.on("GET", REROLL_POINTS_URI, {"numberOfRolls": 2, "maxRolls": 2})
    assert (await controller.run_action("champ_select", "reroll", {}))["ok"] is True
    assert lcu.calls_to("POST", REROLL_URI) == [None]
    assert feature.state()["bench"]["rerolls"] == 2


async def test_reroll_rejected_when_session_says_none_left():
    controller, lcu, _ = await started(dict(ARAM_SESSION, rerollsRemaining=0))
    assert (await controller.run_action("champ_select", "reroll", {}))["ok"] is False
    assert lcu.calls_to("POST", REROLL_URI) == []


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


async def test_aram_sessions_dumped_at_start_and_assignment(no_dumps_in_project):
    controller, lcu, feature = await started(mayhem_start())
    dump = no_dumps_in_project / "champselect-aram.json"
    data = json.loads(dump.read_text(encoding="utf-8"))
    assert set(data) == {"reason", "start"}
    await feature.on_event(event(SESSION_URI, ARAM_SESSION))
    data = json.loads(dump.read_text(encoding="utf-8"))
    assert data["start"]["gameId"] == 815 and data["assigned"]["myTeam"][1]["championId"] == AHRI
    assert "secret-jwt" not in dump.read_text(encoding="utf-8")  # chat credentials are never written
    dump.unlink()
    await feature.on_event(event(SESSION_URI, ARAM_SESSION))
    assert not dump.exists()  # once per game


async def test_mayhem_offers_are_the_only_pickable_champions():
    from lolqpop.features.champ_select import SUBSET_URI

    session = dict(mayhem_start())
    controller, lcu, feature = await started(session, pickable=(LUX, ZED, AHRI, JINX))
    assert feature.state()["offers"] == []  # endpoint answered 404 so far
    lcu.on("GET", SUBSET_URI, [ZED, AHRI])
    await feature.on_event(event(SESSION_URI, session))  # next update fetches the offers
    state = feature.state()
    assert state["offers"] == [ZED, AHRI] and state["pickable"] == [ZED, AHRI]
    assert (await controller.run_action("champ_select", "hover", {"champion_id": LUX}))["ok"] is False
    assert (await controller.run_action("champ_select", "hover", {"champion_id": ZED}))["ok"] is True
    # after the pick is done there are no offers any more
    await feature.on_event(event(SESSION_URI, ARAM_SESSION))
    assert feature.state()["offers"] == []


async def test_mayhem_offers_from_event():
    from lolqpop.features.champ_select import SUBSET_URI

    controller, lcu, feature = await started(mayhem_start())
    await feature.on_event(event(SUBSET_URI, [ZED, AHRI]))
    assert feature.state()["offers"] == [ZED, AHRI]

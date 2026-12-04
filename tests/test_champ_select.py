import copy

import pytest

from lolqpop.features.champ_select import (
    BANNABLE_URI,
    MY_SELECTION_URI,
    PICKABLE_URI,
    SESSION_URI,
    action_uri,
    build_view,
)

from lolqpop.lcu import LcuError

from .fakes import event, make_controller

AHRI, LUX, JINX, ZED, YASUO, THRESH = 103, 99, 222, 238, 157, 412

# Shape of a ranked draft session (LCU /lol-champ-select/v1/session), trimmed to the fields we use.
# Ban phase, it's my turn to ban (cell 2, mid). Ally cell 0 already banned Zed.
SESSION_BAN_PHASE = {
    "gameId": 4711,
    "localPlayerCellId": 2,
    "isCustomGame": False,
    "timer": {"phase": "BAN_PICK", "adjustedTimeLeftInPhase": 27000, "totalTimeInPhase": 30000},
    "bans": {"myTeamBans": [], "theirTeamBans": [], "numBans": 10},
    "actions": [
        [
            {"id": 1, "actorCellId": 0, "championId": ZED, "completed": True, "isAllyAction": True, "isInProgress": False, "type": "ban"},
            {"id": 2, "actorCellId": 2, "championId": 0, "completed": False, "isAllyAction": True, "isInProgress": True, "type": "ban"},
            {"id": 3, "actorCellId": 5, "championId": 0, "completed": False, "isAllyAction": False, "isInProgress": True, "type": "ban"},
        ],
        [
            {"id": 11, "actorCellId": 0, "championId": 0, "completed": False, "isAllyAction": True, "isInProgress": False, "type": "pick"},
            {"id": 12, "actorCellId": 2, "championId": 0, "completed": False, "isAllyAction": True, "isInProgress": False, "type": "pick"},
        ],
    ],
    "myTeam": [
        {"cellId": 0, "assignedPosition": "top", "championId": 0, "championPickIntent": 0, "gameName": "Ally", "tagLine": "EUW", "spell1Id": 4, "spell2Id": 12},
        {"cellId": 2, "assignedPosition": "middle", "championId": 0, "championPickIntent": AHRI, "gameName": "Player", "tagLine": "EUW", "spell1Id": 4, "spell2Id": 14},
    ],
    "theirTeam": [
        {"cellId": 5, "assignedPosition": "", "championId": 0, "championPickIntent": 0, "gameName": "", "spell1Id": 0, "spell2Id": 0},
    ],
}


def pick_phase_session(hovered: int = 0) -> dict:
    s = copy.deepcopy(SESSION_BAN_PHASE)
    ban_actions, pick_actions = s["actions"]
    ban_actions[1].update(championId=YASUO, completed=True, isInProgress=False)
    ban_actions[2].update(championId=THRESH, completed=True, isInProgress=False)
    pick_actions[0].update(championId=JINX, completed=True)
    pick_actions[1].update(isInProgress=True, championId=hovered)
    s["myTeam"][0]["championId"] = JINX
    s["myTeam"][1]["championId"] = hovered
    return s


async def started(session, pickable=(AHRI, LUX), bannable=(AHRI, LUX, YASUO)):
    controller, lcu, _ = make_controller()
    lcu.on("GET", PICKABLE_URI, list(pickable))
    lcu.on("GET", BANNABLE_URI, list(bannable))
    feature = controller.features["champ_select"]
    await feature.on_event(event(SESSION_URI, session, "Create"))
    return controller, lcu, feature


def test_view_ban_phase():
    view = build_view(SESSION_BAN_PHASE)
    assert view["phase"] == "BAN_PICK"
    assert view["turn"] == {"type": "ban", "mine": True, "ally": True}
    assert view["me"]["position"] == "middle"
    assert view["me"]["action"] == {"id": 2, "type": "ban", "champion_id": 0}
    assert view["bans"] == {"ally": [ZED], "enemy": []}
    me = next(p for p in view["my_team"] if p["is_me"])
    assert me["champion_id"] == AHRI and me["intent"] is True and me["locked"] is False
    assert me["name"] == "Player#EUW"
    assert view["their_team"][0]["acting"] is True


def test_view_pick_phase():
    view = build_view(pick_phase_session(hovered=AHRI))
    assert view["turn"] == {"type": "pick", "mine": True, "ally": True}
    assert view["bans"] == {"ally": [ZED, YASUO], "enemy": [THRESH]}
    ally = view["my_team"][0]
    assert ally["champion_id"] == JINX and ally["locked"] is True
    me = view["my_team"][1]
    assert me["champion_id"] == AHRI and me["locked"] is False and me["acting"] is True


def test_view_uses_bans_field_as_fallback():
    s = copy.deepcopy(SESSION_BAN_PHASE)
    s["actions"] = []
    s["bans"] = {"myTeamBans": [ZED], "theirTeamBans": [THRESH]}
    assert build_view(s)["bans"] == {"ally": [ZED], "enemy": [THRESH]}


async def test_state_includes_available_champions_and_spells():
    controller, lcu, feature = await started(SESSION_BAN_PHASE)
    controller.game_data.set_data(
        [{"id": AHRI, "name": "Ahri", "alias": "Ahri"}],
        [
            {"id": 4, "name": "Flash", "gameModes": ["CLASSIC", "ARAM"], "iconPath": "/x"},
            {"id": 32, "name": "Mark", "gameModes": ["ARAM"], "iconPath": "/y"},
        ],
    )
    state = feature.state()
    assert state["active"] is True
    assert state["pickable"] == [AHRI, LUX]
    assert state["bannable"] == [AHRI, LUX, YASUO]
    assert state["spells"] == [4]  # no gameflow mode known -> CLASSIC
    assert 0 < state["time_left_ms"] <= 27000


async def test_session_end():
    controller, lcu, feature = await started(SESSION_BAN_PHASE)
    await feature.on_event(event(SESSION_URI, None, "Delete"))
    assert feature.state() == {"active": False}


async def test_available_lists_refreshed_only_when_turn_changes():
    controller, lcu, feature = await started(SESSION_BAN_PHASE)
    await feature.on_event(event(SESSION_URI, SESSION_BAN_PHASE))  # timer tick, same turn
    assert len(lcu.calls_to("GET", PICKABLE_URI)) == 1
    await feature.on_event(event(SESSION_URI, pick_phase_session()))
    assert len(lcu.calls_to("GET", PICKABLE_URI)) == 2


async def test_hover_ban():
    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    assert await controller.run_action("champ_select", "hover", {"champion_id": YASUO}) == {"ok": True}
    assert lcu.calls_to("PATCH", action_uri(2)) == [{"championId": YASUO}]


async def test_hover_rejects_unavailable_champion():
    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    result = await controller.run_action("champ_select", "hover", {"champion_id": ZED})
    assert result == {"ok": False, "error": "Dieser Champion ist schon gebannt."}
    assert lcu.calls_to("PATCH", action_uri(2)) == []


async def test_hover_sets_intent_when_not_my_turn():
    s = copy.deepcopy(SESSION_BAN_PHASE)
    s["actions"][0][1].update(completed=True, isInProgress=False, championId=YASUO)
    controller, lcu, feature = await started(s)
    assert feature.state()["me"]["can_set_intent"] is True
    assert (await controller.run_action("champ_select", "hover", {"champion_id": LUX}))["ok"] is True
    assert lcu.calls_to("PATCH", action_uri(12)) == [{"championId": LUX}]


@pytest.fixture(autouse=True)
def fast_lock_checks(monkeypatch, no_dumps_in_project):
    from lolqpop.features import champ_select

    monkeypatch.setattr(champ_select, "LOCK_CONFIRM_DELAY", 0)
    return no_dumps_in_project / "champselect-debug.json"


def simulate_client(lcu, session, locks_via):
    """Fake client: GET session reflects a lock only if it came via one of `locks_via`."""

    def get_session(_body):
        s = copy.deepcopy(session)
        locked = any(
            (m, p) in locks_via and (m != "PATCH" or (b or {}).get("completed"))
            for m, p, b in lcu.calls
        )
        if locked:
            s["actions"][1][1].update(completed=True, isInProgress=False)
        return s

    lcu.on("GET", SESSION_URI, get_session)


LOCK_PATCH = ("PATCH", action_uri(12))
LOCK_POST = ("POST", action_uri(12) + "/complete")


async def test_lock_via_patch_completed():
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    simulate_client(lcu, session, {LOCK_PATCH})
    assert await controller.run_action("champ_select", "lock", {}) == {"ok": True}
    assert lcu.calls_to("PATCH", action_uri(12)) == [{"championId": AHRI, "completed": True}]
    assert lcu.calls_to(*LOCK_POST) == []


async def test_lock_falls_back_to_post_when_patch_is_ignored():
    # the practice tool answered OK without locking: the next way must be tried
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    simulate_client(lcu, session, {LOCK_POST})
    assert await controller.run_action("champ_select", "lock", {}) == {"ok": True}
    assert lcu.calls_to(*LOCK_POST) == [None]


async def test_lock_falls_back_to_post_when_patch_fails():
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    simulate_client(lcu, session, {LOCK_POST})
    lcu.fail("PATCH", action_uri(12), "Invalid request", 400)
    assert await controller.run_action("champ_select", "lock", {}) == {"ok": True}


async def test_lock_with_other_champion_uses_that_champion():
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    simulate_client(lcu, session, {LOCK_PATCH})
    assert (await controller.run_action("champ_select", "lock", {"champion_id": LUX}))["ok"] is True
    assert lcu.calls_to("PATCH", action_uri(12)) == [{"championId": LUX, "completed": True}]


async def test_lock_uses_pick_intent_when_action_is_empty():
    s = pick_phase_session(hovered=0)
    s["myTeam"][1]["championPickIntent"] = LUX
    controller, lcu, _ = await started(s)
    simulate_client(lcu, s, {LOCK_PATCH})
    assert await controller.run_action("champ_select", "lock", {}) == {"ok": True}
    assert lcu.calls_to("PATCH", action_uri(12)) == [{"championId": LUX, "completed": True}]


async def test_lock_not_confirmed_reports_error_and_dumps(fast_lock_checks):
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    simulate_client(lcu, session, set())  # accepts every request, never locks
    result = await controller.run_action("champ_select", "lock", {})
    assert result["ok"] is False
    assert "nicht übernommen" in result["error"]
    assert lcu.calls_to(*LOCK_POST) == [None]
    assert '"localPlayerCellId": 2' in fast_lock_checks.read_text(encoding="utf-8")


async def test_lock_failure_message_from_client(fast_lock_checks):
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    simulate_client(lcu, session, set())
    lcu.fail("PATCH", action_uri(12), "Champion already picked", 500)
    lcu.fail(*LOCK_POST, "Champion already picked", 500)
    result = await controller.run_action("champ_select", "lock", {})
    assert result == {"ok": False, "error": "Der Client hat das Lock-in nicht übernommen. Meldung: Champion already picked"}


async def test_lock_done_when_champ_select_ends():
    session = pick_phase_session(hovered=AHRI)
    controller, lcu, _ = await started(session)
    lcu.fail("GET", SESSION_URI, "No active delegate", 404)
    # session gone right after the request (game starting): counts as locked
    assert await controller.run_action("champ_select", "lock", {}) == {"ok": True}
    assert lcu.calls_to(*LOCK_POST) == []


async def test_lock_without_selection():
    s = pick_phase_session(hovered=0)
    s["myTeam"][1]["championPickIntent"] = 0
    controller, lcu, _ = await started(s)
    result = await controller.run_action("champ_select", "lock", {})
    assert result == {"ok": False, "error": "Wähle zuerst einen Champion aus."}


async def test_lock_when_not_my_turn():
    s = pick_phase_session()
    s["actions"][1][1]["isInProgress"] = False
    controller, lcu, _ = await started(s)
    result = await controller.run_action("champ_select", "lock", {})
    assert result == {"ok": False, "error": "Du bist gerade nicht an der Reihe."}


async def test_spells():
    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    assert (await controller.run_action("champ_select", "spells", {"spell1_id": 14, "spell2_id": 4}))["ok"] is True
    assert lcu.calls_to("PATCH", MY_SELECTION_URI) == [{"spell1Id": 14, "spell2Id": 4}]


@pytest.mark.parametrize("payload", [{"spell1_id": 4, "spell2_id": 4}, {"spell1_id": "4", "spell2_id": 14}, {}])
async def test_spells_invalid(payload):
    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    assert (await controller.run_action("champ_select", "spells", payload))["ok"] is False
    assert lcu.calls_to("PATCH", MY_SELECTION_URI) == []


async def test_actions_without_champ_select():
    controller, lcu, _ = make_controller()
    result = await controller.run_action("champ_select", "hover", {"champion_id": AHRI})
    assert result == {"ok": False, "error": "Keine Champion-Auswahl aktiv."}


def test_favorites_resolution():
    from lolqpop.game_data import GameData

    gd = GameData()
    gd.set_data(
        [
            {"id": -1, "name": "None", "alias": "None"},
            {"id": 145, "name": "Kai'Sa", "alias": "Kaisa"},
            {"id": 21, "name": "Miss Fortune", "alias": "MissFortune"},
            {"id": 62, "name": "Wukong", "alias": "MonkeyKing"},
            {"id": 60062, "name": "Wukong", "alias": "Jade_MonkeyKing"},
        ],
        [],
    )
    assert gd.resolve_favorites(["kaisa", "Miss Fortune", "MonkeyKing", "Unknown", "Kai'Sa"]) == [145, 21, 62]
    assert -1 not in gd.champions
    assert gd.champions[60062].variant and not gd.champions[62].variant


def leave_client(lcu, session, leaves_via):
    """Client that ends champ select only for the given request (others answer OK and do nothing)."""
    state = {"left": False}

    def get_session(_body):
        if state["left"]:
            raise LcuError("No active delegate", 404)
        return session

    def leave(_body):
        state["left"] = True

    lcu.on("GET", SESSION_URI, get_session)
    lcu.on("POST", leaves_via, leave)
    return state


async def test_dodge_needs_confirmation():
    from lolqpop.features.champ_select import QUIT_URI

    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    leave_client(lcu, SESSION_BAN_PHASE, QUIT_URI)
    assert (await controller.run_action("champ_select", "dodge", {}))["ok"] is False
    assert (await controller.run_action("champ_select", "dodge", {"confirm": "yes"}))["ok"] is False
    assert lcu.calls_to("POST", QUIT_URI) == []
    assert (await controller.run_action("champ_select", "dodge", {"confirm": True}))["ok"] is True
    assert lcu.calls_to("POST", QUIT_URI) == [None]


async def test_dodge_falls_back_to_quit_v2():
    from lolqpop.features.champ_select import DODGE_URI, QUIT_URI

    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    leave_client(lcu, SESSION_BAN_PHASE, DODGE_URI)
    assert (await controller.run_action("champ_select", "dodge", {"confirm": True}))["ok"] is True
    assert lcu.calls_to("POST", QUIT_URI) == [None]
    assert lcu.calls_to("POST", DODGE_URI) == [None]
    assert "quitV2" in __import__("urllib.parse").parse.unquote(DODGE_URI)


async def test_leave_custom_game_champ_select():
    from lolqpop.features.champ_select import CUSTOM_CANCEL_URI, QUIT_URI

    session = dict(SESSION_BAN_PHASE, isCustomGame=True)
    controller, lcu, _ = await started(session)
    leave_client(lcu, session, CUSTOM_CANCEL_URI)
    assert (await controller.run_action("champ_select", "dodge", {"confirm": True}))["ok"] is True
    assert lcu.calls_to("POST", QUIT_URI) == [None]
    assert lcu.calls_to("POST", CUSTOM_CANCEL_URI) == [None]


async def test_leave_not_confirmed_reports_error(fast_lock_checks):
    from lolqpop.features.champ_select import CUSTOM_CANCEL_URI, QUIT_URI

    # seen in a real custom game: the client answers OK, but champ select goes on
    session = dict(SESSION_BAN_PHASE, isCustomGame=True)
    controller, lcu, _ = await started(session)
    lcu.on("GET", SESSION_URI, session)
    result = await controller.run_action("champ_select", "dodge", {"confirm": True})
    assert result["ok"] is False and "Verlassen hat nicht geklappt" in result["error"]
    assert lcu.calls_to("POST", QUIT_URI) == [None] and lcu.calls_to("POST", CUSTOM_CANCEL_URI) == [None]
    assert fast_lock_checks.exists()  # session saved for analysis


async def test_leave_counts_new_champ_select_as_left():
    from lolqpop.features.champ_select import QUIT_URI

    controller, lcu, _ = await started(SESSION_BAN_PHASE)
    lcu.on("GET", SESSION_URI, dict(SESSION_BAN_PHASE, gameId=9999))
    assert (await controller.run_action("champ_select", "dodge", {"confirm": True}))["ok"] is True
    assert lcu.calls_to("POST", QUIT_URI) == [None]


def planning_session():
    """Draft right after loading in (from a real dump): the ban is already marked in progress."""
    s = copy.deepcopy(SESSION_BAN_PHASE)
    s["timer"]["phase"] = "PLANNING"
    s["myTeam"][1]["championPickIntent"] = 0
    s["actions"][0].append({"id": 100, "actorCellId": -1, "championId": 0, "completed": False,
                            "isAllyAction": False, "isInProgress": False, "type": "ten_bans_reveal"})
    return s


def test_view_planning_allows_pick_intent_not_ban():
    view = build_view(planning_session())
    assert view["me"]["action"] is None
    assert view["me"]["can_set_intent"] is True
    assert view["turn"] == {"type": None, "mine": False, "ally": False}


async def test_planning_hover_sets_pick_intent():
    controller, lcu, _ = await started(planning_session())
    assert (await controller.run_action("champ_select", "hover", {"champion_id": AHRI}))["ok"] is True
    assert lcu.calls_to("PATCH", action_uri(12)) == [{"championId": AHRI}]  # pick action, not the ban
    assert lcu.calls_to("PATCH", action_uri(2)) == []
    result = await controller.run_action("champ_select", "lock", {"champion_id": AHRI})
    assert result["ok"] is False


async def test_ban_ignores_outdated_bannable_list():
    # seen in a real draft: after PLANNING the client's list did not contain the champions
    controller, lcu, feature = await started(SESSION_BAN_PHASE, bannable=(AHRI,))
    assert (await controller.run_action("champ_select", "hover", {"champion_id": LUX}))["ok"] is True
    assert lcu.calls_to("PATCH", action_uri(2)) == [{"championId": LUX}]


def test_ban_blocked_from_session():
    from lolqpop.features.champ_select import ban_blocked

    session = pick_phase_session(hovered=AHRI)
    session["myTeam"].append({"cellId": 1, "championId": 0, "championPickIntent": LUX})
    blocked = ban_blocked(session)
    assert blocked[ZED] == "Dieser Champion ist schon gebannt."
    assert blocked[JINX] == "Dieser Champion ist schon gewählt."
    assert blocked[LUX] == "Ein Mitspieler will diesen Champion spielen, bannen geht nicht."
    assert AHRI not in blocked  # my own hover does not block


async def test_state_lists_ban_blocked():
    controller, lcu, feature = await started(SESSION_BAN_PHASE)
    assert feature.state()["ban_blocked"] == [ZED]


async def test_ban_of_teammate_intent_explained():
    session = copy.deepcopy(SESSION_BAN_PHASE)
    session["myTeam"][0]["championPickIntent"] = LUX
    controller, lcu, _ = await started(session, bannable=(AHRI,))
    result = await controller.run_action("champ_select", "hover", {"champion_id": LUX})
    assert result == {"ok": False, "error": "Ein Mitspieler will diesen Champion spielen, bannen geht nicht."}

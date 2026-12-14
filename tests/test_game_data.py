from lolqpop.features.champ_select import SESSION_URI, build_view
from lolqpop.game_data import CHAMPION_POSITIONS, CHAMPION_SUMMARY, SUMMONER_SPELLS

from .fakes import event, make_controller
from .test_champ_select import SESSION_BAN_PHASE, THRESH, YASUO, ZED, pick_phase_session

POSITIONS = {"99": {"recommendedPositions": ["MIDDLE", "UTILITY"]}, "103": {"recommendedPositions": ["MIDDLE"]}}
CHAMPIONS = [{"id": 99, "name": "Lux", "alias": "Lux"}, {"id": 103, "name": "Ahri", "alias": "Ahri"}, {"id": 1, "name": "Annie", "alias": "Annie"}]


def roles(controller):
    return {c["name"]: c["positions"] for c in controller.game_data.to_dict([])["champions"]}


async def test_champion_roles_from_the_client():
    controller, lcu, _ = make_controller()
    lcu.on("GET", CHAMPION_SUMMARY, CHAMPIONS)
    lcu.on("GET", SUMMONER_SPELLS, [])
    lcu.on("GET", CHAMPION_POSITIONS, POSITIONS)
    await controller.game_data.load(lcu)
    assert roles(controller) == {"Ahri": ["middle"], "Annie": [], "Lux": ["middle", "utility"]}


async def test_missing_roles_are_loaded_with_the_next_champ_select():
    controller, lcu, _ = make_controller()
    lcu.on("GET", CHAMPION_SUMMARY, CHAMPIONS)
    lcu.on("GET", SUMMONER_SPELLS, [])
    lcu.fail("GET", CHAMPION_POSITIONS, "Missing configuration data")
    await controller.game_data.load(lcu)
    version = controller.game_data.version
    assert version and roles(controller)["Ahri"] == []
    lcu.errors.clear()
    lcu.on("GET", CHAMPION_POSITIONS, POSITIONS)
    await controller.features["champ_select"].on_event(event(SESSION_URI, SESSION_BAN_PHASE, "Create"))
    assert roles(controller)["Ahri"] == ["middle"]
    assert controller.game_data.version > version  # the phone loads the data again


def test_bans_belong_to_the_player_who_made_them():
    view = build_view(pick_phase_session())
    assert [(p["cell_id"], p["ban_id"]) for p in view["my_team"] + view["their_team"]] == [(0, ZED), (2, YASUO), (5, THRESH)]
    assert build_view(SESSION_BAN_PHASE)["my_team"][1]["ban_id"] == 0


def test_bans_without_actions_are_spread_over_the_team():
    session = {**SESSION_BAN_PHASE, "actions": [], "bans": {"myTeamBans": [ZED, 0], "theirTeamBans": [THRESH]}}
    view = build_view(session)
    assert [p["ban_id"] for p in view["my_team"]] == [ZED, 0]
    assert view["their_team"][0]["ban_id"] == THRESH

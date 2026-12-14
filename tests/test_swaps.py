import asyncio

from lolqpop.features.champ_select import BANNABLE_URI, PICKABLE_URI, SESSION_URI, TEAM_BUILDER_BASE, build_view, swap_uri

from .fakes import event, make_controller
from .test_champ_select import AHRI, JINX, pick_phase_session


def swap_session(trade_state="AVAILABLE", position_state="AVAILABLE", pick_state="AVAILABLE", bench=False):
    s = pick_phase_session(hovered=AHRI)
    s["myTeam"][1]["championId"] = AHRI  # me (cell 2): Ahri, ally (cell 0): Jinx
    s["trades"] = [{"id": 7, "cellId": 0, "state": trade_state}]
    s["positionSwaps"] = [{"id": 8, "cellId": 0, "state": position_state}]
    s["pickOrderSwaps"] = [{"id": 9, "cellId": 0, "state": pick_state}]
    if bench:
        s["benchEnabled"] = True
    return s


async def started(session):
    controller, lcu, notifier = make_controller()
    controller.game_data.set_data([{"id": JINX, "name": "Jinx", "alias": "Jinx"}, {"id": AHRI, "name": "Ahri", "alias": "Ahri"}], [])
    lcu.on("GET", PICKABLE_URI, [])
    lcu.on("GET", BANNABLE_URI, [])
    feature = controller.features["champ_select"]
    await feature.on_event(event(SESSION_URI, session, "Create"))
    await asyncio.sleep(0)
    return controller, lcu, notifier, feature


def test_view_shows_swap_options_per_teammate():
    view = build_view(swap_session())
    ally, me = view["my_team"]
    assert ally["swaps"] == {"champion": "available", "position": "available", "pick_order": "available"}
    assert (ally["pick_order"], me["pick_order"]) == (1, 2)
    assert me["swaps"] == {}
    assert view["swap_requests"] == []


def test_aram_only_trades_champions():
    view = build_view(swap_session(bench=True))
    assert view["my_team"][0]["swaps"] == {"champion": "available", "position": "", "pick_order": ""}
    assert view["my_team"][0]["pick_order"] == 0


async def test_request_and_cancel_champion_swap():
    controller, lcu, _, feature = await started(swap_session())
    assert (await controller.run_action("champ_select", "swap_request", {"kind": "champion", "cell_id": 0}))["ok"] is True
    assert lcu.calls_to("POST", swap_uri("champion", 7, "request")) == [None]
    # cancelling needs a sent request
    assert (await controller.run_action("champ_select", "swap_cancel", {"kind": "champion", "swap_id": 7}))["ok"] is False
    await feature.on_event(event(SESSION_URI, swap_session(trade_state="SENT"), "Update"))
    assert feature.state()["swap_requests"] == [{"kind": "champion", "id": 7, "cell_id": 0, "state": "sent"}]
    assert (await controller.run_action("champ_select", "swap_cancel", {"kind": "champion", "swap_id": 7}))["ok"] is True
    assert lcu.calls_to("POST", swap_uri("champion", 7, "cancel")) == [None]


async def test_incoming_role_swap_pushes_once_and_can_be_accepted():
    controller, lcu, notifier, feature = await started(swap_session(position_state="RECEIVED"))
    await feature.on_event(event(SESSION_URI, swap_session(position_state="RECEIVED"), "Update"))
    await asyncio.sleep(0)
    assert notifier.swap_requests == ["Jinx möchte die Rolle tauschen (Top)."]
    result = await controller.run_action("champ_select", "swap_accept", {"kind": "position", "swap_id": 8})
    assert result["ok"] is True
    assert lcu.calls_to("POST", swap_uri("position", 8, "accept")) == [None]
    assert (await controller.run_action("champ_select", "swap_decline", {"kind": "champion", "swap_id": 7}))["ok"] is False


async def test_swap_falls_back_to_team_builder_endpoint():
    controller, lcu, _, _ = await started(swap_session())
    lcu.fail("POST", swap_uri("champion", 7, "request"), "Not found", 404)
    assert (await controller.run_action("champ_select", "swap_request", {"kind": "champion", "cell_id": 0}))["ok"] is True
    assert lcu.calls_to("POST", swap_uri("champion", 7, "request", TEAM_BUILDER_BASE)) == [None]


async def test_unavailable_swap_is_refused():
    controller, lcu, _, _ = await started(swap_session(trade_state="BUSY"))
    result = await controller.run_action("champ_select", "swap_request", {"kind": "champion", "cell_id": 0})
    assert result == {"ok": False, "error": "Dieser Champion-Tausch ist gerade nicht möglich."}
    assert (await controller.run_action("champ_select", "swap_request", {"kind": "pick", "cell_id": 0}))["ok"] is False


async def test_pick_order_swap_request_and_incoming():
    controller, lcu, notifier, feature = await started(swap_session())
    assert (await controller.run_action("champ_select", "swap_request", {"kind": "pick_order", "cell_id": 0}))["ok"] is True
    assert lcu.calls_to("POST", "/lol-champ-select/v1/session/pick-order-swaps/9/request") == [None]
    await feature.on_event(event(SESSION_URI, swap_session(pick_state="RECEIVED"), "Update"))
    await asyncio.sleep(0)
    assert notifier.swap_requests == ["Jinx möchte die Pick-Reihenfolge tauschen (du wärst 1. Pick)."]
    assert (await controller.run_action("champ_select", "swap_accept", {"kind": "pick_order", "swap_id": 9}))["ok"] is True
    assert lcu.calls_to("POST", swap_uri("pick_order", 9, "accept")) == [None]

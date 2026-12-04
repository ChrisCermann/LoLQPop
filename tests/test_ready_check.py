import asyncio

from lolqpop.config import Config
from lolqpop.features.ready_check import ACCEPT_URI, DECLINE_URI, READY_CHECK_URI

from .fakes import event, make_controller


def ready_check(state="InProgress", response="None", timer=0.0):
    return {"state": state, "playerResponse": response, "timer": timer, "declinerIds": [], "dodgeWarning": "None"}


async def test_new_ready_check_sends_push_once():
    controller, lcu, notifier = make_controller()
    feature = controller.features["ready_check"]

    await feature.on_event(event(READY_CHECK_URI, ready_check(timer=0.0)))
    await feature.on_event(event(READY_CHECK_URI, ready_check(timer=1.0)))
    await feature.on_event(event(READY_CHECK_URI, ready_check(timer=2.0)))
    await asyncio.sleep(0)

    assert notifier.ready_checks == [False]
    state = feature.state()
    assert state["active"] is True
    assert 9.0 < state["remaining"] <= 10.0


async def test_ready_check_ends_on_delete_and_next_one_notifies_again():
    controller, lcu, notifier = make_controller()
    feature = controller.features["ready_check"]

    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    await feature.on_event(event(READY_CHECK_URI, None, "Delete"))
    assert feature.state() == {"active": False, "auto_accept": False}
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    await asyncio.sleep(0)
    assert notifier.ready_checks == [False, False]


async def test_accept_and_decline_actions():
    controller, lcu, _ = make_controller()
    assert await controller.run_action("ready_check", "accept", {}) == {"ok": True}
    assert await controller.run_action("ready_check", "decline", {}) == {"ok": True}
    assert [(m, p) for m, p, _ in lcu.calls] == [("POST", ACCEPT_URI), ("POST", DECLINE_URI)]


async def test_accept_failure_gives_readable_error():
    controller, lcu, _ = make_controller()
    lcu.fail("POST", ACCEPT_URI, "Not attached to a matchmaking queue.")
    result = await controller.run_action("ready_check", "accept", {})
    assert result == {"ok": False, "error": "Aktion fehlgeschlagen: Not attached to a matchmaking queue."}


async def test_unknown_action():
    controller, _, _ = make_controller()
    assert (await controller.run_action("ready_check", "explode", {}))["ok"] is False
    assert (await controller.run_action("nope", "accept", {}))["ok"] is False


def auto_config(delay=0.0) -> Config:
    config = Config()
    config.ready_check.auto_accept = True
    config.ready_check.auto_accept_delay = delay
    return config


async def test_auto_accept():
    controller, lcu, notifier = make_controller(auto_config())
    feature = controller.features["ready_check"]
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    await asyncio.sleep(0.05)
    assert lcu.calls_to("POST", ACCEPT_URI) == [None]
    assert notifier.ready_checks == [True]


async def test_auto_accept_skipped_if_declined_meanwhile():
    controller, lcu, _ = make_controller(auto_config(delay=0.05))
    feature = controller.features["ready_check"]
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    await feature.on_event(event(READY_CHECK_URI, ready_check(response="Declined")))
    await asyncio.sleep(0.1)
    assert lcu.calls_to("POST", ACCEPT_URI) == []


async def test_auto_accept_cancelled_when_ready_check_ends():
    controller, lcu, _ = make_controller(auto_config(delay=0.05))
    feature = controller.features["ready_check"]
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    await feature.on_event(event(READY_CHECK_URI, None, "Delete"))
    await asyncio.sleep(0.1)
    assert lcu.calls_to("POST", ACCEPT_URI) == []


async def test_on_connect_without_ready_check():
    controller, lcu, notifier = make_controller()
    await controller.on_status(controller.lcu.status)  # CONNECTED, all GETs answer 404
    snapshot = controller.snapshot()
    assert snapshot["connection"]["status"] == "connected"
    assert snapshot["features"]["ready_check"] == {"active": False, "auto_accept": False}
    assert snapshot["features"]["gameflow"]["phase"] == "None"
    assert notifier.ready_checks == []


async def test_switch_auto_accept_and_save(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[ready_check]\n# comment stays\nauto_accept = false\nauto_accept_delay = 0.0\n\n[lcu]\nlockfile = 'x'\n", encoding="utf-8")
    config = Config()
    config.path = path
    config.ready_check.auto_accept_delay = 0.0
    controller, lcu, _ = make_controller(config)
    feature = controller.features["ready_check"]

    assert (await controller.run_action("ready_check", "set_auto_accept", {"enabled": True}))["ok"] is True
    assert config.ready_check.auto_accept is True and feature.state()["auto_accept"] is True
    text = path.read_text(encoding="utf-8")
    assert "auto_accept = true" in text and "# comment stays" in text and "[lcu]" in text

    # the next ready check is accepted automatically
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    await asyncio.sleep(0.01)
    assert lcu.calls_to("POST", ACCEPT_URI) == [None]


async def test_switch_on_during_ready_check_accepts_it():
    controller, lcu, _ = make_controller()  # Config without path: only in memory
    feature = controller.features["ready_check"]
    controller.config.ready_check.auto_accept_delay = 0.0
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    assert (await controller.run_action("ready_check", "set_auto_accept", {"enabled": True}))["ok"] is True
    await asyncio.sleep(0.01)
    assert lcu.calls_to("POST", ACCEPT_URI) == [None]


async def test_switch_off_cancels_pending_auto_accept():
    controller, lcu, _ = make_controller(auto_config(delay=0.05))
    feature = controller.features["ready_check"]
    await feature.on_event(event(READY_CHECK_URI, ready_check()))
    assert (await controller.run_action("ready_check", "set_auto_accept", {"enabled": False}))["ok"] is True
    await asyncio.sleep(0.1)
    assert lcu.calls_to("POST", ACCEPT_URI) == []


async def test_switch_auto_accept_invalid_value():
    controller, lcu, _ = make_controller()
    assert (await controller.run_action("ready_check", "set_auto_accept", {"enabled": "yes"}))["ok"] is False


def test_tray_switches_auto_accept_from_another_thread():
    import threading

    controller, lcu, _ = make_controller()
    assert controller.run_action_threadsafe("ready_check", "set_auto_accept", {"enabled": True})["ok"] is False  # no loop yet

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    controller._loop = loop  # what Controller.run() does on the server thread
    try:
        result = controller.run_action_threadsafe("ready_check", "set_auto_accept", {"enabled": True})
        assert result == {"ok": True} and controller.config.ready_check.auto_accept is True
    finally:
        loop.call_soon_threadsafe(loop.stop)
        thread.join(2)
        loop.close()

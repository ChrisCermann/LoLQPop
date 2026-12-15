from lolqpop.config import Config

from .fakes import make_controller


async def test_switch_auto_install_and_save(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[update]\n# comment stays\ncheck = true\n\n[lcu]\nlockfile = 'x'\n", encoding="utf-8")
    config = Config()
    config.path = path
    controller, _, _ = make_controller(config)
    feature = controller.features["update"]
    assert feature.state()["auto_install"] is True  # default, also for old config files

    assert (await controller.run_action("update", "set_auto_install", {"enabled": False}))["ok"] is True
    assert config.update.auto_install is False and feature.state()["auto_install"] is False
    text = path.read_text(encoding="utf-8")
    assert "auto_install = false" in text and "# comment stays" in text and "[lcu]" in text


async def test_switch_auto_install_invalid_value():
    controller, _, _ = make_controller()
    assert (await controller.run_action("update", "set_auto_install", {"enabled": "yes"}))["ok"] is False


def test_status_from_the_tray_is_in_the_snapshot():
    controller, _, _ = make_controller()
    changes = []
    controller.add_change_listener(lambda: changes.append(1))
    feature = controller.features["update"]
    feature.set_status("9.9.9", True)
    feature.set_status("9.9.9", True)  # unchanged: no extra update for the phone
    state = controller.snapshot()["features"]["update"]
    assert state == {"supported": False, "auto_install": True, "available": "9.9.9", "waiting": True}
    assert len(changes) == 1

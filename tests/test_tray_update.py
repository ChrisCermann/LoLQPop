import pytest

from lolqpop import tray as tray_module
from lolqpop.updater import Release, UpdateError

from .fakes import make_controller

RELEASE = Release("9.9.9", "exe", "sum", "page")


class FakeUpdater:
    current_version = "1.3.0"

    def __init__(self, release=RELEASE, fail=None):
        self.release, self.fail = release, fail
        self.installed = []

    def check(self):
        if self.fail:
            raise UpdateError(self.fail)
        return self.release

    def download(self, release):
        return "new.exe"

    def install(self, path):
        self.installed.append(path)

    def cleanup(self):
        pass


@pytest.fixture
def app(monkeypatch):
    boxes, notes = [], []
    monkeypatch.setattr(tray_module, "message_box", lambda text, error=False: boxes.append(text))

    class FakeIcon:  # a real pystray icon registers a window class per test (flaky on Windows)
        def __init__(self, *args, **kwargs):
            pass

    monkeypatch.setattr(tray_module.pystray, "Icon", FakeIcon)
    controller, lcu, _ = make_controller()

    controller.call_threadsafe = lambda func: func()  # no server loop in tests

    def build(updater, phase="Lobby", auto=False):
        controller.features["gameflow"].phase = phase
        controller.config.update.auto_install = auto
        tray = tray_module.TrayApp(controller, server=None, instance=None, autostart=None, pair_url="x", updater=updater)
        tray.icon.notify = lambda text, title="": notes.append(text)
        tray.icon.update_menu = lambda: None
        tray.restarted = False
        tray.restart = lambda *a: setattr(tray, "restarted", True)
        tray._start_install = lambda auto: tray._install(auto)  # synchronous instead of a thread
        return tray

    return build, boxes, notes


def test_check_notifies_once_per_version(app):
    build, boxes, notes = app
    tray = build(FakeUpdater())
    tray._check(user=False)
    tray._check(user=False)
    assert tray.release == RELEASE and len(notes) == 1 and boxes == []


def test_check_up_to_date_only_tells_when_asked(app):
    build, boxes, notes = app
    tray = build(FakeUpdater(release=None))
    tray._check(user=False)
    assert boxes == [] and notes == []
    tray._check(user=True)
    assert "neueste Version" in boxes[0]


def test_check_error_shown_only_when_asked(app):
    build, boxes, _ = app
    tray = build(FakeUpdater(fail="kaputt"))
    tray._check(user=False)
    assert boxes == []
    tray._check(user=True)
    assert boxes == ["kaputt"]


def test_install_and_restart(app):
    build, boxes, _ = app
    updater = FakeUpdater()
    tray = build(updater)
    tray._check(user=False)
    tray._install()
    assert updater.installed == ["new.exe"] and tray.restarted and boxes == []


def test_no_install_during_a_match(app):
    build, boxes, _ = app
    updater = FakeUpdater()
    tray = build(updater, phase="ChampSelect")
    tray._check(user=False)
    tray._install()
    assert updater.installed == [] and not tray.restarted
    assert "Match" in boxes[0]


def test_running_from_source_has_no_updates(app):
    build, boxes, _ = app
    tray = build(None)
    tray._check(user=True)
    assert "git pull" in boxes[0]


# --- automatic updates ---------------------------------------------------------


class FailingUpdater(FakeUpdater):
    def download(self, release):
        raise UpdateError("Download fehlgeschlagen: offline")


def test_auto_install_right_away_when_idle(app):
    build, boxes, notes = app
    updater = FakeUpdater()
    tray = build(updater, phase="Lobby", auto=True)
    tray._check(user=False)
    assert updater.installed == ["new.exe"] and tray.restarted and boxes == []
    assert "automatisch" in notes[0]


def test_auto_install_waits_for_the_match_then_installs(app):
    build, boxes, notes = app
    updater = FakeUpdater()
    tray = build(updater, phase="InProgress", auto=True)
    tray._check(user=False)
    update = tray.controller.features["update"]
    assert updater.installed == [] and not tray.restarted and boxes == []
    assert update.state()["available"] == "9.9.9" and update.state()["waiting"] is True
    assert "nach dem Spiel" in notes[0]
    tray.controller.features["gameflow"].phase = "EndOfGame"
    tray._on_change()  # any state change after the game
    assert updater.installed == ["new.exe"] and tray.restarted


def test_auto_install_waits_while_searching(app):
    build, _, _ = app
    updater = FakeUpdater()
    tray = build(updater, phase="Matchmaking", auto=True)
    tray._check(user=False)
    assert updater.installed == []


def test_manual_install_still_allowed_while_searching(app):
    build, _, _ = app
    updater = FakeUpdater()
    tray = build(updater, phase="Matchmaking", auto=False)
    tray._check(user=False)
    assert updater.installed == []  # nothing automatic
    tray._install()
    assert updater.installed == ["new.exe"]


def test_auto_install_off_only_notifies(app):
    build, boxes, notes = app
    updater = FakeUpdater()
    tray = build(updater, auto=False)
    tray._check(user=False)
    tray._on_change()
    assert updater.installed == [] and "Tray" in notes[0]
    assert tray.controller.features["update"].state()["waiting"] is False


def test_switching_auto_on_later_installs(app):
    build, _, _ = app
    updater = FakeUpdater()
    tray = build(updater, auto=False)
    tray._check(user=False)
    tray.controller.config.update.auto_install = True  # e.g. switched on from the phone
    tray._on_change()
    assert updater.installed == ["new.exe"]


def test_failed_auto_install_is_not_retried_endlessly(app):
    build, boxes, notes = app
    updater = FailingUpdater()
    tray = build(updater, auto=True)
    tray._check(user=False)
    tray._on_change()
    tray._on_change()
    assert boxes == [] and not tray.restarted
    assert sum("fehlgeschlagen" in n for n in notes) == 1


def test_version_note_once_after_a_change(tmp_path):
    path = tmp_path / "last-version.txt"
    assert tray_module.version_note(path, "1.9.0") == ""  # first start ever
    assert tray_module.version_note(path, "1.9.0") == ""
    assert tray_module.version_note(path, "1.10.0") == "Aktualisiert auf Version 1.10.0."
    assert tray_module.version_note(path, "1.10.0") == ""

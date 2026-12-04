import pytest


@pytest.fixture(autouse=True)
def no_dumps_in_project(monkeypatch, tmp_path):
    """Debug dumps of champ select sessions go to a temp dir during tests."""
    from lolqpop.features import champ_select

    monkeypatch.setattr(champ_select, "DEBUG_DUMP_PATH", tmp_path / "champselect-debug.json")
    monkeypatch.setattr(champ_select, "ARAM_DUMP_PATH", tmp_path / "champselect-aram.json")
    from lolqpop.features import end_of_game

    monkeypatch.setattr(end_of_game, "DUMP_PATH", tmp_path / "endofgame-last.json")
    return tmp_path

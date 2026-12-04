import tomllib

from lolqpop.config import Config, save_setting

from .fakes import make_controller


def test_save_list_setting_replaces_single_and_multi_line_lists(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[champ_select]\n# my picks\nfavorites = [\n  "Ahri",\n  "Lux", # mid\n]\n\n[lcu]\nlockfile = "x"\n', encoding="utf-8")
    save_setting(path, "champ_select", "favorites", ["Kai'Sa", 'Quote"Test'])
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["champ_select"]["favorites"] == ["Kai'Sa", 'Quote"Test']
    assert data["lcu"]["lockfile"] == "x" and "# my picks" in path.read_text(encoding="utf-8")
    save_setting(path, "champ_select", "favorites", [])
    assert tomllib.loads(path.read_text(encoding="utf-8"))["champ_select"]["favorites"] == []


async def test_set_favorites_from_the_phone(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[champ_select]\nfavorites = ["Ahri"]\n', encoding="utf-8")
    config = Config()
    config.path = path
    controller, _, _ = make_controller(config)
    controller.game_data.set_data(
        [{"id": 103, "name": "Ahri", "alias": "Ahri"}, {"id": 145, "name": "Kai'Sa", "alias": "Kaisa"},
         {"id": 222, "name": "Jinx", "alias": "Jinx"}],
        [],
    )
    result = await controller.run_action("champ_select", "set_favorites", {"champion_ids": [145, 103, 145]})
    assert result == {"ok": True, "data": [145, 103]}
    assert config.champ_select.favorites == ["Kai'Sa", "Ahri"]
    assert tomllib.loads(path.read_text(encoding="utf-8"))["champ_select"]["favorites"] == ["Kai'Sa", "Ahri"]

    for bad in ([999], ["Ahri"], [True], "103", list(range(1, 40))):
        assert (await controller.run_action("champ_select", "set_favorites", {"champion_ids": bad}))["ok"] is False
    assert config.champ_select.favorites == ["Kai'Sa", "Ahri"]

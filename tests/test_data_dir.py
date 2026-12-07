from pathlib import Path

from lolqpop.autostart import exe_dir_from_command
from lolqpop.config import default_data_dir, prepare_data_dir


def test_data_dir_of_the_exe_is_in_appdata():
    assert default_data_dir(frozen=True, environ={"APPDATA": r"C:\Users\x\AppData\Roaming"}) == Path(
        r"C:\Users\x\AppData\Roaming\LoLQPop"
    )


def make_old_install(folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder / "config.toml").write_text('[server]\ntoken = "old"\n', encoding="utf-8")
    (folder / "https").mkdir()
    (folder / "https" / "ca.pem").write_text("CA", encoding="utf-8")
    (folder / "lolqpop.log").write_text("log", encoding="utf-8")


def test_old_files_are_copied_once_and_kept(tmp_path):
    data, exe_dir, downloads = tmp_path / "data", tmp_path / "Programs", tmp_path / "Downloads"
    exe_dir.mkdir()
    make_old_install(downloads)
    copied, source = prepare_data_dir(data, [exe_dir, downloads])
    assert copied == ["config.toml", "https"] and source == downloads
    assert (data / "config.toml").read_text(encoding="utf-8") == '[server]\ntoken = "old"\n'
    assert (data / "https" / "ca.pem").read_text(encoding="utf-8") == "CA"
    assert (downloads / "config.toml").exists() and (downloads / "https").exists()  # nothing deleted
    # second start: the data folder already has a config, nothing is copied again
    (downloads / "config.toml").write_text("changed", encoding="utf-8")
    assert prepare_data_dir(data, [downloads]) == ([], None)
    assert "old" in (data / "config.toml").read_text(encoding="utf-8")


def test_first_candidate_with_a_config_wins_and_fresh_install(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    make_old_install(first)
    make_old_install(second)
    assert prepare_data_dir(tmp_path / "data", [first, second])[1] == first
    assert prepare_data_dir(tmp_path / "fresh", [tmp_path / "nothing"]) == ([], None)
    assert (tmp_path / "fresh").is_dir()


def test_exe_dir_from_autostart_command():
    assert exe_dir_from_command(r'"C:\Users\x\Downloads\LoLQPop.exe"') == Path(r"C:\Users\x\Downloads")
    assert exe_dir_from_command(r"C:\Tools\LoLQPop.exe") == Path(r"C:\Tools")
    assert exe_dir_from_command(r'"C:\Python\pythonw.exe" "C:\x\run_lolqpop.py"') is None
    assert exe_dir_from_command("") is None

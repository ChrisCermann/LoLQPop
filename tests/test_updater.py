import hashlib
import json

import pytest

from lolqpop.updater import (
    CHECKSUM_NAME,
    DOWNLOAD_PREFIX,
    EXE_NAME,
    LATEST_URL,
    UpdateError,
    Updater,
    is_newer,
    parse_checksum,
    parse_release,
    parse_version,
)

NEW_EXE = b"MZ new version"
EXE_URL = DOWNLOAD_PREFIX + "v1.4.0/" + EXE_NAME
SUM_URL = DOWNLOAD_PREFIX + "v1.4.0/" + CHECKSUM_NAME


def release_json(tag="v1.4.0", exe_url=EXE_URL, **extra):
    return {
        "tag_name": tag,
        "html_url": "https://github.com/ChrisCermann/LoLQPop/releases/tag/" + tag,
        "assets": [
            {"name": EXE_NAME, "browser_download_url": exe_url},
            {"name": CHECKSUM_NAME, "browser_download_url": SUM_URL},
        ],
        **extra,
    }


def fake_fetch(responses):
    def fetch(url):
        if url not in responses:
            raise OSError(f"unexpected url {url}")
        return responses[url]

    return fetch


def test_versions():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.10.0") == (1, 10, 0)
    assert parse_version("1.2") is None and parse_version("v1.2.3-beta") is None
    assert is_newer("1.10.0", "1.9.9")
    assert not is_newer("1.3.0", "1.3.0") and not is_newer("1.2.0", "1.3.0")
    assert not is_newer("garbage", "1.3.0")


def test_parse_release():
    release = parse_release(release_json())
    assert release.version == "1.4.0" and release.exe_url == EXE_URL and release.checksum_url == SUM_URL


@pytest.mark.parametrize(
    "data",
    [
        release_json(exe_url="https://evil.example.com/LoLQPop.exe"),  # foreign download
        release_json(prerelease=True),
        release_json(draft=True),
        release_json(tag="nightly"),
        {"tag_name": "v1.4.0", "assets": []},
        None,
    ],
)
def test_parse_release_rejects(data):
    assert parse_release(data) is None


def test_parse_checksum():
    digest = "a" * 64
    assert parse_checksum(f"{digest.upper()}  LoLQPop.exe\r\n") == digest
    with pytest.raises(UpdateError):
        parse_checksum("not a checksum")


def test_check_finds_newer(tmp_path):
    updater = Updater(tmp_path / EXE_NAME, "1.3.0", fake_fetch({LATEST_URL: json.dumps(release_json()).encode()}))
    assert updater.check().version == "1.4.0"
    current = Updater(tmp_path / EXE_NAME, "1.4.0", fake_fetch({LATEST_URL: json.dumps(release_json()).encode()}))
    assert current.check() is None


def test_check_network_error(tmp_path):
    updater = Updater(tmp_path / EXE_NAME, "1.3.0", fake_fetch({}))
    with pytest.raises(UpdateError):
        updater.check()


def test_download_verify_and_install(tmp_path):
    exe = tmp_path / EXE_NAME
    exe.write_bytes(b"MZ old version")
    digest = hashlib.sha256(NEW_EXE).hexdigest()
    responses = {
        LATEST_URL: json.dumps(release_json()).encode(),
        SUM_URL: f"{digest}  LoLQPop.exe\n".encode(),
        EXE_URL: NEW_EXE,
    }
    updater = Updater(exe, "1.3.0", fake_fetch(responses))
    new_file = updater.download(updater.check())
    updater.install(new_file)
    assert exe.read_bytes() == NEW_EXE
    assert updater.old_path.read_bytes() == b"MZ old version"
    assert not new_file.exists()
    updater.cleanup()  # next start
    assert not updater.old_path.exists()


def test_download_with_wrong_checksum_is_rejected(tmp_path):
    exe = tmp_path / EXE_NAME
    exe.write_bytes(b"MZ old version")
    responses = {SUM_URL: ("0" * 64 + "  LoLQPop.exe").encode(), EXE_URL: NEW_EXE}
    updater = Updater(exe, "1.3.0", fake_fetch(responses))
    with pytest.raises(UpdateError):
        updater.download(parse_release(release_json()))
    assert not updater.new_path.exists()
    assert exe.read_bytes() == b"MZ old version"

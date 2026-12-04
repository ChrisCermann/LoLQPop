from lolqpop.features.champ_select import MY_SELECTION_URI, SESSION_URI, SKINS_URI, build_skins

from .fakes import event
from .test_champ_select import AHRI, pick_phase_session, started

CAROUSEL = [
    {"id": 103000, "championId": AHRI, "name": "Ahri", "unlocked": True, "disabled": False,
     "tilePath": "/lol-game-data/assets/v1/champion-tiles/103/103000.jpg", "childSkins": []},
    {"id": 103001, "championId": AHRI, "name": "Dynasty Ahri", "unlocked": True, "disabled": False,
     "tilePath": "/lol-game-data/assets/v1/champion-tiles/103/103001.jpg",
     "childSkins": [
         {"id": 103010, "name": "Ruby", "unlocked": True, "colors": ["#c00", "#fff"],
          "chromaPreviewPath": "/lol-game-data/assets/v1/champion-chroma-images/103/103010.png"},
         {"id": 103011, "name": "Pearl", "unlocked": False, "colors": ["#eee"]},
         {"id": 103012, "name": "Evil", "unlocked": True, "colors": ["red;background:url(x)"]},
     ]},
    {"id": 103002, "championId": AHRI, "name": "Midnight Ahri", "unlocked": False, "disabled": False,
     "tilePath": "/lol-game-data/assets/v1/champion-tiles/103/103002.jpg"},
    {"id": 103003, "championId": AHRI, "name": "Evil", "unlocked": True, "tilePath": "https://example.com/x.jpg"},
]


def test_build_skins_only_owned():
    skins = build_skins(CAROUSEL, AHRI)
    assert [s["id"] for s in skins] == [103000, 103001, 103003]
    assert skins[1]["chromas"] == [
        {"id": 103010, "name": "Ruby", "color": "#c00",
         "icon": "/lol-game-data/assets/v1/champion-chroma-images/103/103010.png"},
        {"id": 103012, "name": "Evil", "color": "", "icon": ""},
    ]
    assert skins[2]["tile"] == ""  # foreign URLs are not passed to the asset proxy


def test_build_skins_other_champion_or_garbage():
    assert build_skins(CAROUSEL, 99) == []
    assert build_skins(None, AHRI) == []
    assert build_skins({"x": 1}, AHRI) == []


async def test_skins_loaded_when_champion_chosen_and_selectable():
    controller, lcu, feature = await started(pick_phase_session())
    lcu.on("GET", SKINS_URI, CAROUSEL)
    assert feature.state()["skins"] == []
    session = pick_phase_session(hovered=AHRI)
    session["myTeam"][1]["selectedSkinId"] = 103000
    await feature.on_event(event(SESSION_URI, session))
    state = feature.state()
    assert len(lcu.calls_to("GET", SKINS_URI)) == 2  # first try failed (404), retried
    assert [s["id"] for s in state["skins"]] == [103000, 103001, 103003]
    assert state["me"]["skin_id"] == 103000

    assert (await controller.run_action("champ_select", "skin", {"skin_id": 103010}))["ok"] is True
    assert lcu.calls_to("PATCH", MY_SELECTION_URI) == [{"selectedSkinId": 103010}]


async def test_skin_not_owned_rejected():
    controller, lcu, feature = await started(pick_phase_session())
    lcu.on("GET", SKINS_URI, CAROUSEL)
    await feature.on_event(event(SESSION_URI, pick_phase_session(hovered=AHRI)))
    for skin in (103002, 103011, 999):
        result = await controller.run_action("champ_select", "skin", {"skin_id": skin})
        assert result["ok"] is False
    assert lcu.calls_to("PATCH", MY_SELECTION_URI) == []


async def test_skins_follow_carousel_events():
    controller, lcu, feature = await started(pick_phase_session(hovered=AHRI))
    await feature.on_event(event(SKINS_URI, CAROUSEL[:1]))
    assert [s["id"] for s in feature.state()["skins"]] == [103000]

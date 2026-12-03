import pytest

from lolqpop.features.base import ActionError
from lolqpop.features.runes import (
    CURRENT_URI,
    INVENTORY_URI,
    PAGES_URI,
    RECOMMENDED_POSITIONS_URI,
    recommended_uri,
    validate_page,
)

from .fakes import event, make_controller

SHARDS = [
    {"type": "kStatMod", "perks": [5008, 5005, 5007]},
    {"type": "kStatMod", "perks": [5008, 5010, 5001]},
    {"type": "kStatMod", "perks": [5011, 5013, 5001]},
]


def style(style_id, allowed, base):
    """Synthetic rune path: keystones base+1..4, rows base+10.., base+20.., base+30.."""
    return {
        "id": style_id,
        "name": f"Style {style_id}",
        "iconPath": f"/lol-game-data/assets/v1/perk-images/Styles/{style_id}.png",
        "allowedSubStyles": allowed,
        "slots": [
            {"type": "kKeyStone", "perks": [base + 1, base + 2, base + 3, base + 4]},
            {"type": "kMixedRegularSplashable", "perks": [base + 11, base + 12, base + 13]},
            {"type": "kMixedRegularSplashable", "perks": [base + 21, base + 22, base + 23]},
            {"type": "kMixedRegularSplashable", "perks": [base + 31, base + 32, base + 33]},
            *SHARDS,
        ],
    }


STYLES = [style(8000, [8100, 8200], 8000), style(8100, [8000, 8200], 8100), style(8200, [8000, 8100], 8200)]
VALID = dict(primary=8000, sub=8100, perks=[8001, 8011, 8021, 8031, 8111, 8131, 5008, 5010, 5011])


def page(page_id, name, current=False, editable=True, **extra):
    return {
        "id": page_id,
        "name": name,
        "current": current,
        "isEditable": editable,
        "isTemporary": False,
        "isValid": True,
        "primaryStyleId": 8000,
        "subStyleId": 8100,
        "selectedPerkIds": VALID["perks"],
        **extra,
    }


async def setup(pages, can_add=False):
    controller, lcu, _ = make_controller()
    controller.game_data.set_rune_data(STYLES, [{"id": 8001, "name": "Keystone", "iconPath": "/x"}])
    lcu.on("GET", PAGES_URI, pages)
    lcu.on("GET", INVENTORY_URI, {"canAddCustomPage": can_add})
    feature = controller.features["runes"]
    await feature.on_connect()
    return controller, lcu, feature


def styles_map():
    from lolqpop.game_data import GameData

    gd = GameData()
    gd.set_rune_data(STYLES, [])
    return gd.rune_styles


def test_validate_accepts_valid_page():
    validate_page(styles_map(), **VALID)


@pytest.mark.parametrize(
    "change,message",
    [
        ({"sub": 8000}, "Nebenpfad"),
        ({"primary": 9999}, "Unbekannter"),
        ({"perks": VALID["perks"][:8]}, "unvollständig"),
        ({"perks": [8011] + VALID["perks"][1:]}, "Hauptpfad"),
        ({"perks": VALID["perks"][:4] + [8111, 8112] + VALID["perks"][6:]}, "verschiedenen Reihen"),
        ({"perks": VALID["perks"][:4] + [8101, 8131] + VALID["perks"][6:]}, "Nebenpfad ist ungültig"),
        ({"perks": VALID["perks"][:8] + [5005]}, "Splitter"),
    ],
)
def test_validate_rejects(change, message):
    with pytest.raises(ActionError, match=message):
        validate_page(styles_map(), **{**VALID, **change})


async def test_state_lists_pages_without_temporary():
    pages = [page(1, "A", current=True), page(2, "B"), page(3, "Preview", isTemporary=True)]
    _, _, feature = await setup(pages)
    state = feature.state()
    assert [p["name"] for p in state["pages"]] == ["A", "B"]
    assert state["current_id"] == 1
    assert state["can_add"] is False


async def test_current_page_event_updates_state():
    _, _, feature = await setup([page(1, "A", current=True), page(2, "B")])
    await feature.on_event(event(CURRENT_URI, page(2, "B", current=True)))
    state = feature.state()
    assert state["current_id"] == 2
    assert [p["current"] for p in state["pages"]] == [False, True]


async def test_select_page():
    controller, lcu, _ = await setup([page(1, "A", current=True), page(2, "B")])
    assert (await controller.run_action("runes", "select_page", {"page_id": 2}))["ok"] is True
    assert lcu.calls_to("PUT", CURRENT_URI) == [2]
    assert (await controller.run_action("runes", "select_page", {"page_id": 99}))["ok"] is False


async def test_save_edits_given_page():
    controller, lcu, _ = await setup([page(1, "A", current=True), page(2, "B")])
    result = await controller.run_action("runes", "save", {**VALID, "page_id": 2})
    assert result == {"ok": True, "data": {"saved": "B"}}
    body = lcu.calls_to("PUT", f"{PAGES_URI}/2")[0]
    assert body["selectedPerkIds"] == VALID["perks"] and body["name"] == "B" and body["id"] == 2
    assert lcu.calls_to("PUT", CURRENT_URI) == [2]


async def test_save_reuses_lolqpop_page():
    controller, lcu, _ = await setup([page(1, "A", current=True), page(5, "LoLQPop")])
    result = await controller.run_action("runes", "save", VALID)
    assert result["data"] == {"saved": "LoLQPop"}
    assert len(lcu.calls_to("PUT", f"{PAGES_URI}/5")) == 1


async def test_save_creates_page_when_slot_free():
    controller, lcu, _ = await setup([page(1, "A", current=True)], can_add=True)
    lcu.on("POST", PAGES_URI, {"id": 77, "name": "LoLQPop"})
    result = await controller.run_action("runes", "save", VALID)
    assert result["data"] == {"saved": "LoLQPop"}
    assert lcu.calls_to("POST", PAGES_URI)[0]["name"] == "LoLQPop"
    assert lcu.calls_to("PUT", CURRENT_URI) == [77]


async def test_save_asks_before_overwriting_active_page():
    controller, lcu, _ = await setup([page(1, "Main", current=True), page(2, "B")])
    result = await controller.run_action("runes", "save", VALID)
    assert "confirm" in result["data"] and "Main" in result["data"]["confirm"]
    assert lcu.calls_to("PUT", f"{PAGES_URI}/1") == []

    result = await controller.run_action("runes", "save", {**VALID, "overwrite": True})
    assert result["data"] == {"saved": "LoLQPop"}
    assert lcu.calls_to("PUT", f"{PAGES_URI}/1")[0]["name"] == "LoLQPop"


async def test_save_rejects_invalid_page():
    controller, lcu, _ = await setup([page(5, "LoLQPop", current=True)])
    result = await controller.run_action("runes", "save", {**VALID, "sub": 8000})
    assert result["ok"] is False
    assert not [c for c in lcu.calls if c[0] in ("PUT", "POST")]


async def test_recommendations_use_position_and_map():
    controller, lcu, _ = await setup([page(1, "A", current=True)])
    rec = {
        "primaryPerkStyleId": 8000,
        "secondaryPerkStyleId": 8100,
        "perks": [{"id": p} for p in VALID["perks"]],
        "primaryRecommendationAttribute": "kCooldown",
        "secondaryRecommendationAttribute": "kMana",
    }
    lcu.on("GET", recommended_uri(103, "MIDDLE", 11), [rec])
    result = await controller.run_action("runes", "recommendations", {"champion_id": 103, "position": "middle"})
    assert result["data"]["position"] == "MIDDLE"
    assert result["data"]["pages"] == [
        {"primary": 8000, "sub": 8100, "perks": VALID["perks"], "label": "Abklingzeit · Mana"}
    ]


async def test_recommendations_without_position_use_champion_default():
    controller, lcu, _ = await setup([page(1, "A", current=True)])
    lcu.on("GET", RECOMMENDED_POSITIONS_URI, {"103": {"recommendedPositions": ["MIDDLE", "UTILITY"]}})
    lcu.on("GET", recommended_uri(103, "MIDDLE", 11), [])
    result = await controller.run_action("runes", "recommendations", {"champion_id": 103})
    assert result["data"] == {"position": "MIDDLE", "pages": []}


def test_game_data_exports_runes():
    from lolqpop.game_data import GameData

    gd = GameData()
    gd.set_rune_data(STYLES, [{"id": 8001, "name": "Keystone", "iconPath": "/k.png"}])
    runes = gd.to_dict([])["runes"]
    assert [s["id"] for s in runes["styles"]] == [8000, 8100, 8200]
    assert runes["styles"][0]["slots"][0] == {"type": "kKeyStone", "perks": [8001, 8002, 8003, 8004]}
    assert runes["perks"]["8001"] == {"name": "Keystone", "icon": "/k.png"}

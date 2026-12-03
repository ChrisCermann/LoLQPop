"""Rune pages: select a page, apply Riot's recommendation, edit and save."""

from __future__ import annotations

import logging
from typing import Any

from ..game_data import RuneStyle
from ..lcu import LcuError, LcuEvent
from .base import ActionError, Feature, int_arg

log = logging.getLogger(__name__)

BASE = "/lol-perks/v1"
PAGES_URI = f"{BASE}/pages"
CURRENT_URI = f"{BASE}/currentpage"
INVENTORY_URI = f"{BASE}/inventory"
RECOMMENDED_POSITIONS_URI = f"{BASE}/recommended-champion-positions"
LOLQPOP_PAGE_NAME = "LoLQPop"
DEFAULT_MAP_ID = 11  # Summoner's Rift
PAGE_SIZE = 9  # keystone + 3 primary + 2 secondary + 3 shards

# Champ select positions (lower case) -> positions of the recommendation endpoint
POSITIONS = {"top": "TOP", "jungle": "JUNGLE", "middle": "MIDDLE", "bottom": "BOTTOM", "utility": "UTILITY"}

ATTRIBUTE_LABELS = {
    "kCooldown": "Abklingzeit",
    "kMana": "Mana",
    "kHealing": "Heilung",
    "kDamage": "Schaden",
    "kDurability": "Haltbarkeit",
    "kMobility": "Mobilität",
    "kUtility": "Nutzen",
    "kAttackSpeed": "Angriffstempo",
    "kBurst": "Burst",
    "kPoke": "Poke",
    "kSustain": "Sustain",
}


def recommended_uri(champion_id: int, position: str, map_id: int) -> str:
    return f"{BASE}/recommended-pages/champion/{champion_id}/position/{position}/map/{map_id}"


def validate_page(styles: dict[int, RuneStyle], primary: int, sub: int, perks: list[int]) -> None:
    """Check a page against the rune tree before sending it to the client."""
    p, s = styles.get(primary), styles.get(sub)
    if p is None or s is None:
        raise ActionError("Unbekannter Runenpfad.")
    if sub == primary or (p.allowed_sub_styles and sub not in p.allowed_sub_styles):
        raise ActionError("Dieser Nebenpfad passt nicht zum Hauptpfad.")
    if len(perks) != PAGE_SIZE or not all(isinstance(x, int) for x in perks):
        raise ActionError("Die Seite ist unvollständig: Es fehlen noch Runen.")

    main_slots = p.main_slots
    shard_slots = p.shard_slots
    if len(main_slots) != 4 or len(shard_slots) != 3:
        raise ActionError("Unerwarteter Aufbau des Runenpfads.")
    for perk, slot in zip(perks[:4], main_slots):
        if perk not in slot.perks:
            raise ActionError("Eine Rune im Hauptpfad ist ungültig.")

    rows = []
    for perk in perks[4:6]:
        row = next((i for i, slot in enumerate(s.secondary_slots) if perk in slot.perks), None)
        if row is None:
            raise ActionError("Eine Rune im Nebenpfad ist ungültig.")
        rows.append(row)
    if rows[0] == rows[1]:
        raise ActionError("Im Nebenpfad müssen die zwei Runen aus verschiedenen Reihen sein.")

    for perk, slot in zip(perks[6:], shard_slots):
        if perk not in slot.perks:
            raise ActionError("Ein Werte-Splitter ist ungültig.")


def _page_view(page: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": page.get("id"),
        "name": page.get("name") or "",
        "editable": bool(page.get("isEditable")),
        "current": bool(page.get("current")),
        "valid": bool(page.get("isValid", True)),
        "primary": page.get("primaryStyleId") or 0,
        "sub": page.get("subStyleId") or 0,
        "perks": [p for p in page.get("selectedPerkIds") or [] if isinstance(p, int)],
    }


class RunesFeature(Feature):
    name = "runes"
    subscriptions = (BASE,)

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._pages: list[dict[str, Any]] = []
        self._current_id: int | None = None
        self._can_add = False
        self._loaded = False

    # --- state ---------------------------------------------------------

    async def on_connect(self) -> None:
        await self.refresh()

    async def on_disconnect(self) -> None:
        self._pages, self._current_id, self._can_add, self._loaded = [], None, False, False
        self.ctx.changed()

    async def refresh(self) -> None:
        try:
            pages = await self.ctx.lcu.request("GET", PAGES_URI)
            inventory = await self.ctx.lcu.request("GET", INVENTORY_URI)
        except LcuError as exc:
            log.debug("Could not load rune pages: %s", exc.message)
            return
        self._set_pages(pages)
        if isinstance(inventory, dict):
            self._can_add = bool(inventory.get("canAddCustomPage"))
        self._loaded = True
        self.ctx.changed()

    def _set_pages(self, pages: Any) -> None:
        if not isinstance(pages, list):
            return
        # temporary pages are the client's own previews, not real pages
        self._pages = [p for p in pages if isinstance(p, dict) and not p.get("isTemporary")]
        current = next((p for p in self._pages if p.get("current")), None)
        self._current_id = current.get("id") if current else None

    async def on_event(self, event: LcuEvent) -> None:
        if event.uri == PAGES_URI and isinstance(event.data, list):
            self._set_pages(event.data)
            self.ctx.changed()
        elif event.uri == CURRENT_URI and isinstance(event.data, dict):
            self._current_id = event.data.get("id")
            for p in self._pages:
                p["current"] = p.get("id") == self._current_id
            self.ctx.changed()
        elif event.uri == INVENTORY_URI and isinstance(event.data, dict):
            self._can_add = bool(event.data.get("canAddCustomPage"))
            self.ctx.changed()

    def state(self) -> dict[str, Any]:
        return {
            "loaded": self._loaded,
            "pages": [_page_view(p) for p in self._pages],
            "current_id": self._current_id,
            "can_add": self._can_add,
        }

    def _page(self, page_id: Any) -> dict[str, Any] | None:
        return next((p for p in self._pages if p.get("id") == page_id), None)

    # --- actions -------------------------------------------------------

    async def action_select_page(self, payload: dict[str, Any]) -> None:
        page_id = int_arg(payload, "page_id")
        if self._page(page_id) is None:
            raise ActionError("Diese Runenseite gibt es nicht mehr.")
        await self.ctx.lcu.request("PUT", CURRENT_URI, page_id)

    async def action_recommendations(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Riot's recommended pages for a champion and position."""
        champion_id = int_arg(payload, "champion_id")
        position = POSITIONS.get(str(payload.get("position") or "").lower())
        if position is None:
            position = await self._default_position(champion_id)
        gameflow = self.ctx.get_feature("gameflow")
        map_id = getattr(gameflow, "map_id", 0) or DEFAULT_MAP_ID

        recs = await self.ctx.lcu.request("GET", recommended_uri(champion_id, position, map_id))
        pages = []
        for rec in recs if isinstance(recs, list) else []:
            perks = [p.get("id") for p in rec.get("perks") or [] if isinstance(p, dict)]
            if len(perks) != PAGE_SIZE:
                continue
            attrs = [rec.get("primaryRecommendationAttribute"), rec.get("secondaryRecommendationAttribute")]
            pages.append(
                {
                    "primary": rec.get("primaryPerkStyleId"),
                    "sub": rec.get("secondaryPerkStyleId"),
                    "perks": perks,
                    "label": " · ".join(ATTRIBUTE_LABELS.get(a, (a or "").lstrip("k")) for a in attrs if a),
                }
            )
        return {"position": position, "pages": pages}

    async def _default_position(self, champion_id: int) -> str:
        try:
            positions = await self.ctx.lcu.request("GET", RECOMMENDED_POSITIONS_URI)
            recommended = (positions or {}).get(str(champion_id), {}).get("recommendedPositions") or []
            if recommended:
                return recommended[0]
        except LcuError:
            pass
        return "NONE"

    async def action_save(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Save a page and make it active.

        payload: primary, sub, perks, optional page_id (edit this page),
        optional overwrite (confirmed to replace the active page when all slots are used).
        """
        primary, sub = int_arg(payload, "primary"), int_arg(payload, "sub")
        perks = payload.get("perks")
        if not isinstance(perks, list):
            raise ActionError("Ungültige Runen.")
        validate_page(self.ctx.game_data.rune_styles, primary, sub, perks)
        body = {"primaryStyleId": primary, "subStyleId": sub, "selectedPerkIds": perks, "current": True}

        page_id = payload.get("page_id")
        if page_id is not None:
            page = self._page(page_id)
            if page is None or not page.get("isEditable"):
                raise ActionError("Diese Seite kann nicht bearbeitet werden.")
            return await self._put_page(page, body, page.get("name") or LOLQPOP_PAGE_NAME)

        own = next((p for p in self._pages if p.get("name") == LOLQPOP_PAGE_NAME and p.get("isEditable")), None)
        if own is not None:
            return await self._put_page(own, body, LOLQPOP_PAGE_NAME)
        if self._can_add:
            created = await self.ctx.lcu.request("POST", PAGES_URI, {**body, "name": LOLQPOP_PAGE_NAME})
            await self.refresh()
            if isinstance(created, dict) and created.get("id") is not None:
                await self.ctx.lcu.request("PUT", CURRENT_URI, created["id"])
            return {"saved": LOLQPOP_PAGE_NAME}

        current = self._page(self._current_id)
        if current is None or not current.get("isEditable"):
            raise ActionError("Alle Runenseiten sind belegt. Wähle zuerst eine bearbeitbare Seite aus.")
        if not payload.get("overwrite"):
            return {"confirm": f"Alle Runenseiten sind belegt. Die aktive Seite „{current.get('name')}“ überschreiben?"}
        return await self._put_page(current, body, LOLQPOP_PAGE_NAME)

    async def _put_page(self, page: dict[str, Any], body: dict[str, Any], name: str) -> dict[str, Any]:
        await self.ctx.lcu.request("PUT", f"{PAGES_URI}/{page['id']}", {**body, "id": page["id"], "name": name})
        if self._current_id != page["id"]:
            await self.ctx.lcu.request("PUT", CURRENT_URI, page["id"])
        await self.refresh()
        return {"saved": name}

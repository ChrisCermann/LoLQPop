"""Static game data from the client: champion names and summoner spells."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from .lcu import LcuApi, LcuError

log = logging.getLogger(__name__)

CHAMPION_SUMMARY = "/lol-game-data/assets/v1/champion-summary.json"
SUMMONER_SPELLS = "/lol-game-data/assets/v1/summoner-spells.json"
DEFAULT_GAME_MODE = "CLASSIC"
# Regular champions have ids below 1000, special game modes add copies above
VARIANT_ID_START = 10000


@dataclass(frozen=True)
class Champion:
    id: int
    name: str
    alias: str

    @property
    def icon(self) -> str:
        return f"/lol-game-data/assets/v1/champion-icons/{self.id}.png"

    @property
    def variant(self) -> bool:
        """Mode-specific copies like 'Jade_Ahri' (id 60103) of a regular champion."""
        return self.id >= VARIANT_ID_START


@dataclass(frozen=True)
class Spell:
    id: int
    name: str
    icon: str
    game_modes: tuple[str, ...]


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


class GameData:
    def __init__(self) -> None:
        self.champions: dict[int, Champion] = {}
        self.spells: dict[int, Spell] = {}
        self.version = 0  # bumped on every reload so browsers refetch

    @property
    def loaded(self) -> bool:
        return bool(self.champions)

    async def load(self, lcu: LcuApi) -> None:
        try:
            champions = await lcu.request("GET", CHAMPION_SUMMARY)
            spells = await lcu.request("GET", SUMMONER_SPELLS)
        except LcuError as exc:
            log.warning("Could not load game data: %s", exc.message)
            return
        self.set_data(champions, spells)

    def set_data(self, champions: Any, spells: Any) -> None:
        self.champions = {
            c["id"]: Champion(c["id"], c.get("name", ""), c.get("alias", ""))
            for c in champions or []
            if isinstance(c, dict) and isinstance(c.get("id"), int) and c["id"] > 0
        }
        self.spells = {}
        for s in spells or []:
            if not isinstance(s, dict) or not s.get("name") or not s.get("gameModes"):
                continue
            # the client lists placeholder spells with id 2^32-1
            if not isinstance(s.get("id"), int) or s["id"] <= 0 or s["id"] >= 2**31:
                continue
            self.spells[s["id"]] = Spell(s["id"], s["name"], s.get("iconPath", ""), tuple(s["gameModes"]))
        self.version += 1

    def spells_for_mode(self, game_mode: str | None) -> list[int]:
        mode = game_mode or DEFAULT_GAME_MODE
        return [s.id for s in self.spells.values() if mode in s.game_modes]

    def resolve_favorites(self, names: list[str]) -> list[int]:
        """Map configured names/aliases to champion ids, keeping the config order."""
        lookup: dict[str, int] = {}
        for champ in self.champions.values():
            if champ.variant:
                continue
            lookup[_normalize(champ.name)] = champ.id
            lookup[_normalize(champ.alias)] = champ.id
        result: list[int] = []
        for name in names:
            champ_id = lookup.get(_normalize(name))
            if champ_id is None:
                log.warning("Favorite champion not found: %s", name)
            elif champ_id not in result:
                result.append(champ_id)
        return result

    def to_dict(self, favorites: list[str]) -> dict[str, Any]:
        return {
            "version": self.version,
            "champions": [
                {"id": c.id, "name": c.name, "alias": c.alias, "icon": c.icon, "variant": c.variant}
                for c in sorted(self.champions.values(), key=lambda c: c.name)
            ],
            "favorites": self.resolve_favorites(favorites),
            "spells": [{"id": s.id, "name": s.name, "icon": s.icon} for s in self.spells.values()],
        }

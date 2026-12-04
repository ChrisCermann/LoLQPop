"""All features. To add one (runes, position presets, skins, lobby chat, ...),
create a Feature subclass in this package and append it to FEATURES."""

from .base import ActionError, Feature, FeatureContext
from .champ_select import ChampSelectFeature
from .gameflow import GameflowFeature
from .lobby import LobbyFeature
from .ready_check import ReadyCheckFeature
from .runes import RunesFeature

FEATURES: list[type[Feature]] = [GameflowFeature, LobbyFeature, ReadyCheckFeature, ChampSelectFeature, RunesFeature]

__all__ = ["FEATURES", "ActionError", "Feature", "FeatureContext"]

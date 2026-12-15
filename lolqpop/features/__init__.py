"""All features. To add one (runes, position presets, skins, lobby chat, ...),
create a Feature subclass in this package and append it to FEATURES."""

from .base import ActionError, Feature, FeatureContext
from .champ_select import ChampSelectFeature
from .chat import ChatFeature
from .end_of_game import EndOfGameFeature
from .gameflow import GameflowFeature
from .lobby import LobbyFeature
from .push import PushFeature
from .ready_check import ReadyCheckFeature
from .report import ReportFeature
from .runes import RunesFeature
from .update import UpdateFeature

# ChatFeature last: it reads the phase, lobby and champ select session updated by the others
FEATURES: list[type[Feature]] = [GameflowFeature, LobbyFeature, ReadyCheckFeature, ChampSelectFeature, RunesFeature, EndOfGameFeature, PushFeature, UpdateFeature, ReportFeature, ChatFeature]

__all__ = ["FEATURES", "ActionError", "Feature", "FeatureContext"]

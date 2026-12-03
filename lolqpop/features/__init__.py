"""All features. To add one (runes, position presets, skins, lobby chat, ...),
create a Feature subclass in this package and append it to FEATURES."""

from .base import ActionError, Feature, FeatureContext
from .gameflow import GameflowFeature
from .ready_check import ReadyCheckFeature

FEATURES: list[type[Feature]] = [GameflowFeature, ReadyCheckFeature]

__all__ = ["FEATURES", "ActionError", "Feature", "FeatureContext"]

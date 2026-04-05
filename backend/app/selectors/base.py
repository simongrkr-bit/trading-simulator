"""
AssetSelector Interface.
V1 nutzt FixedAssetSelector.
Später: DailyRuleBasedAssetSelector (noch NICHT implementiert).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from app.models.pydantic_models import Asset


class BaseAssetSelector(ABC):
    """Interface für Asset-Selektoren."""

    @abstractmethod
    def get_assets(self) -> List[Asset]:
        """Gibt die aktuell zu handelnden Assets zurück."""
        ...

    @property
    def name(self) -> str:
        return self.__class__.__name__

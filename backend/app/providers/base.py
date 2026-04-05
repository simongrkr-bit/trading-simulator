"""
DataProvider Interface.
Alle Kursquellen implementieren dieses Interface.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional

from app.models.pydantic_models import Asset, PriceQuote, ProviderStatus


class BaseDataProvider(ABC):
    """Interface für Kursdaten-Provider."""

    @abstractmethod
    def get_quote(self, asset: Asset) -> Optional[PriceQuote]:
        """
        Gibt einen aktuellen Kurs für ein Asset zurück.
        Gibt None zurück wenn kein Kurs verfügbar.
        """
        ...

    @abstractmethod
    def get_quotes(self, assets: List[Asset]) -> List[PriceQuote]:
        """
        Gibt Kurse für mehrere Assets zurück.
        Assets ohne Kurs werden übersprungen (kein Crash).
        """
        ...

    @abstractmethod
    def get_status(self) -> ProviderStatus:
        """Gibt den aktuellen Status des Providers zurück."""
        ...

    @property
    def name(self) -> str:
        return self.__class__.__name__

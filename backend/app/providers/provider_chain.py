"""
ProviderChain: Kombiniert AlpacaProvider und ScrapingFallbackProvider.
Für jedes Asset: erst Alpaca versuchen, dann Scraping-Fallback.
Gibt immer das beste verfügbare Ergebnis zurück.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from app.models.pydantic_models import Asset, PriceQuote, ProviderStatus
from app.providers.alpaca_provider import AlpacaProvider
from app.providers.scraping_provider import ScrapingFallbackProvider

logger = logging.getLogger(__name__)


class ProviderChain:
    """
    Koordiniert mehrere Kursquellen.
    Priorität: Alpaca → Scraping-Fallback.
    """

    def __init__(self, alpaca: AlpacaProvider, scraping: ScrapingFallbackProvider):
        self._alpaca = alpaca
        self._scraping = scraping

    def get_quote(self, asset: Asset) -> Optional[PriceQuote]:
        # Alpaca zuerst (wenn alpaca_symbol vorhanden)
        if asset.alpaca_symbol:
            quote = self._alpaca.get_quote(asset)
            if quote is not None:
                return quote
            logger.info(
                f"ProviderChain: Alpaca fehlgeschlagen für {asset.symbol} "
                f"– wechsle zu Scraping-Fallback"
            )

        # Scraping-Fallback
        if asset.fallback_url:
            quote = self._scraping.get_quote(asset)
            if quote is not None:
                return quote

        logger.warning(f"ProviderChain: Kein Kurs für {asset.symbol} – übersprungen")
        return None

    def get_quotes(self, assets: List[Asset]) -> List[PriceQuote]:
        quotes = []
        for asset in assets:
            q = self.get_quote(asset)
            if q is not None:
                quotes.append(q)
            else:
                logger.warning(
                    f"ProviderChain: Kein Kurs für {asset.symbol} "
                    f"– wird in diesem Zyklus übersprungen"
                )
        return quotes

    def get_all_statuses(self) -> List[ProviderStatus]:
        return [
            self._alpaca.get_status(),
            self._scraping.get_status(),
        ]

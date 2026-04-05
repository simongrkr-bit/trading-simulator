"""
ScrapingFallbackProvider: Holt Kurse per HTTP-Scraping für EU-Assets
die nicht über Alpaca verfügbar sind.

Strategie (V1, pragmatisch):
- Versucht, den Preis von der fallback_url des Assets zu lesen
- Nutzt eine einfache Heuristik: sucht nach einem numerischen Kursfeld
- Bei Fehler: gibt None zurück, kein Crash

WICHTIG: Für Phase 1 ist dies ein Grundgerüst.
Die tatsächlichen Selektoren müssen ggf. manuell kalibriert werden
(je nach DOM-Struktur der Zielseite).
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import List, Optional

import httpx
import pytz
from bs4 import BeautifulSoup

from app.models.pydantic_models import Asset, PriceQuote, ProviderName, ProviderStatus

logger = logging.getLogger(__name__)
BERLIN_TZ = pytz.timezone("Europe/Berlin")

# Heuristik: sucht Preise im Format "123,45" oder "123.45"
PRICE_PATTERN = re.compile(r"(\d{1,6}[.,]\d{1,4})")


class ScrapingFallbackProvider:
    """
    Fallback-Provider: Scrapt Kurse für EU-Assets von öffentlichen Seiten.
    Nur für Assets mit gesetzter fallback_url nutzbar.
    """

    def __init__(self, timeout: int = 10):
        self._timeout = timeout
        self._last_error: Optional[str] = None
        self._stats = {"ok": 0, "failed": 0}

    def get_quote(self, asset: Asset) -> Optional[PriceQuote]:
        if not asset.fallback_url:
            logger.debug(f"ScrapingFallback: Keine fallback_url für {asset.symbol}")
            return None

        try:
            with httpx.Client(
                timeout=self._timeout,
                headers={"User-Agent": "Mozilla/5.0 TradingSimulator/1.0"},
                follow_redirects=True,
            ) as client:
                resp = client.get(asset.fallback_url)

            if resp.status_code != 200:
                logger.warning(
                    f"ScrapingFallback: HTTP {resp.status_code} für {asset.symbol} "
                    f"({asset.fallback_url})"
                )
                self._stats["failed"] += 1
                return None

            price = self._extract_price(resp.text, asset)
            if price is None:
                logger.warning(
                    f"ScrapingFallback: Kein Preis gefunden für {asset.symbol}"
                )
                self._stats["failed"] += 1
                return None

            self._stats["ok"] += 1
            return PriceQuote(
                symbol=asset.symbol,
                price=price,
                currency=asset.currency,
                timestamp=datetime.now(tz=BERLIN_TZ),
                provider=ProviderName.SCRAPING,
                is_fallback=True,
                note=f"scraped from {asset.fallback_url}",
            )

        except Exception as e:
            logger.error(f"ScrapingFallback: Fehler bei {asset.symbol}: {e}")
            self._last_error = str(e)
            self._stats["failed"] += 1
            return None

    def _extract_price(self, html: str, asset: Asset) -> Optional[float]:
        """
        Heuristischer Preis-Extraktor.
        Sucht zunächst nach bekannten CSS-Klassen (LS-spezifisch),
        fällt auf Regex-Suche im Text zurück.
        """
        try:
            soup = BeautifulSoup(html, "html.parser")

            # Versuch 1: LS-TC spezifische Selektoren (typische Klassenamen)
            for selector in [
                "[data-id='bidPrice']",
                "[data-id='lastPrice']",
                ".instrument-price",
                ".price",
                "#price",
                "[class*='price']",
            ]:
                elem = soup.select_one(selector)
                if elem:
                    text = elem.get_text(strip=True)
                    price = self._parse_price_text(text)
                    if price is not None:
                        return price

            # Versuch 2: Regex über den gesamten Text
            text = soup.get_text()
            matches = PRICE_PATTERN.findall(text)
            if matches:
                # Nimmt den ersten vernünftigen Treffer (>0.01)
                for m in matches[:10]:
                    price = self._parse_price_text(m)
                    if price and price > 0.01:
                        return price

        except Exception as e:
            logger.error(f"ScrapingFallback: Parsing-Fehler: {e}")

        return None

    def _parse_price_text(self, text: str) -> Optional[float]:
        """Normalisiert deutsche/englische Preisformate."""
        text = text.strip().replace(" ", "")
        # Deutsches Format: 1.234,56 -> 1234.56
        if re.match(r"^\d{1,3}(\.\d{3})*(,\d+)$", text):
            text = text.replace(".", "").replace(",", ".")
        # Englisches Format: 1,234.56 -> 1234.56
        elif re.match(r"^\d{1,3}(,\d{3})*(\.\d+)$", text):
            text = text.replace(",", "")
        # Einfaches Komma-Format: 12,34 -> 12.34
        elif re.match(r"^\d+,\d+$", text):
            text = text.replace(",", ".")
        try:
            return float(text)
        except ValueError:
            return None

    def get_quotes(self, assets: List[Asset]) -> List[PriceQuote]:
        quotes = []
        for asset in assets:
            q = self.get_quote(asset)
            if q is not None:
                quotes.append(q)
        return quotes

    def get_status(self) -> ProviderStatus:
        return ProviderStatus(
            provider=ProviderName.SCRAPING,
            is_available=True,
            last_checked=datetime.now(tz=BERLIN_TZ),
            error_message=self._last_error,
            assets_available=self._stats["ok"],
            assets_failed=self._stats["failed"],
        )

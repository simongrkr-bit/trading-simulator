"""
AlpacaProvider: Holt Kurse über die kostenlose Alpaca Market Data API.

Alpaca Free Tier deckt US-Aktien und US-ETFs ab (IEX Feed).
EU-UCITS ETFs sind NICHT direkt verfügbar.
Für diese Assets wird alpaca_symbol aus dem Mapping als Proxy genutzt.
Falls kein alpaca_symbol gesetzt, wird None zurückgegeben.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import List, Optional

import httpx
import pytz

from app.models.pydantic_models import Asset, PriceQuote, ProviderName, ProviderStatus

logger = logging.getLogger(__name__)

BERLIN_TZ = pytz.timezone("Europe/Berlin")


class AlpacaProvider:
    """
    Primärer Kursdaten-Provider via Alpaca Market Data API (kostenlos, IEX).
    Nur US-Assets über alpaca_symbol verfügbar.
    """

    BASE_URL = "https://data.alpaca.markets/v2"

    def __init__(self, api_key: str, secret_key: str, feed: str = "iex"):
        self._api_key = api_key
        self._secret_key = secret_key
        self._feed = feed
        self._available = bool(api_key and secret_key)
        self._last_error: Optional[str] = None
        self._stats = {"ok": 0, "failed": 0}

    def _headers(self) -> dict:
        return {
            "APCA-API-KEY-ID": self._api_key,
            "APCA-API-SECRET-KEY": self._secret_key,
        }

    def get_quote(self, asset: Asset) -> Optional[PriceQuote]:
        symbol = asset.alpaca_symbol
        if not symbol:
            logger.debug(f"Alpaca: Kein alpaca_symbol für {asset.symbol} – übersprungen")
            return None
        if not self._available:
            logger.warning("Alpaca: API-Keys nicht konfiguriert")
            return None

        try:
            url = f"{self.BASE_URL}/stocks/{symbol}/trades/latest"
            params = {"feed": self._feed}
            with httpx.Client(timeout=8.0) as client:
                resp = client.get(url, headers=self._headers(), params=params)

            if resp.status_code == 200:
                data = resp.json()
                trade = data.get("trade", {})
                price = trade.get("p")
                ts_raw = trade.get("t")

                if price is None:
                    logger.warning(f"Alpaca: Kein Preis in Response für {symbol}")
                    self._stats["failed"] += 1
                    return None

                # Zeitstempel normalisieren
                if ts_raw:
                    ts = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
                else:
                    ts = datetime.now(tz=timezone.utc)

                self._stats["ok"] += 1
                return PriceQuote(
                    symbol=asset.symbol,
                    price=float(price),
                    currency="USD",  # Alpaca liefert in USD
                    timestamp=ts.astimezone(BERLIN_TZ),
                    provider=ProviderName.ALPACA,
                    is_fallback=False,
                    note=f"alpaca_symbol={symbol}",
                )
            elif resp.status_code == 403:
                logger.error(f"Alpaca: Authentifizierung fehlgeschlagen (403)")
                self._available = False
                self._last_error = "403 Forbidden – API-Keys prüfen"
                self._stats["failed"] += 1
                return None
            elif resp.status_code == 404:
                logger.warning(f"Alpaca: Symbol {symbol} nicht gefunden (404)")
                self._stats["failed"] += 1
                return None
            else:
                logger.warning(f"Alpaca: HTTP {resp.status_code} für {symbol}")
                self._stats["failed"] += 1
                return None

        except Exception as e:
            logger.error(f"Alpaca: Fehler bei {symbol}: {e}")
            self._last_error = str(e)
            self._stats["failed"] += 1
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
            provider=ProviderName.ALPACA,
            is_available=self._available,
            last_checked=datetime.now(tz=BERLIN_TZ),
            error_message=self._last_error,
            assets_available=self._stats["ok"],
            assets_failed=self._stats["failed"],
        )

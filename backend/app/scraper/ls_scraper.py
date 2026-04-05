"""
LS-Universe-Scraper: Grundlage für tägliches Lang & Schwarz Universum-Update.

V1-Scope:
- Scrapet die öffentliche LS-TC Suchseite / Produktliste
- Überführt Ergebnisse in UniverseAsset-Format
- Bei Fehler: robuster Fallback auf lokale JSON-Datei
- Noch keine vollständige Abdeckung aller Assetklassen (Phase 2-Grundlage)

Annahme (dokumentiert):
- LS-TC hat keine öffentliche API; das Scraping basiert auf HTML-Parsing
  und kann bei DOM-Änderungen brechen → lokaler Fallback als Sicherheitsnetz
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import httpx
import pytz
from bs4 import BeautifulSoup

from app.models.pydantic_models import UniverseAsset

logger = logging.getLogger(__name__)
BERLIN_TZ = pytz.timezone("Europe/Berlin")

# LS-TC Produktsuche (öffentlich, kein Login)
LS_SEARCH_URLS = {
    "etf": "https://www.ls-tc.de/de/etf/liste",
    "aktien": "https://www.ls-tc.de/de/aktie/liste",
}


class LSUniverseScraper:
    """
    Scrapt das Lang & Schwarz Handelsuniversum.
    Gibt UniverseAsset-Objekte zurück.
    Bei Fehler: Fallback auf gespeicherte JSON-Datei.
    """

    def __init__(
        self,
        fallback_path: Path,
        timeout: int = 10,
    ):
        self._fallback_path = fallback_path
        self._timeout = timeout

    def fetch_universe(self, category: str = "etf") -> List[UniverseAsset]:
        """
        Versucht das Universum live zu laden.
        Fällt bei Fehler auf lokale Fallback-Datei zurück.
        """
        url = LS_SEARCH_URLS.get(category)
        if not url:
            logger.warning(f"LSUniverseScraper: Unbekannte Kategorie '{category}'")
            return self._load_fallback()

        try:
            assets = self._scrape(url, category)
            if assets:
                logger.info(
                    f"LSUniverseScraper: {len(assets)} Assets aus '{category}' geladen"
                )
                return assets
        except Exception as e:
            logger.error(f"LSUniverseScraper: Live-Scraping fehlgeschlagen: {e}")

        logger.warning("LSUniverseScraper: Nutze lokalen Fallback")
        return self._load_fallback()

    def _scrape(self, url: str, category: str) -> List[UniverseAsset]:
        """
        Scrapt die LS-TC Listenseite.
        Angepasst an die typische LS-TC HTML-Struktur (Stand 2025).
        Wenn DOM sich ändert: Fallback greift automatisch.
        """
        with httpx.Client(
            timeout=self._timeout,
            headers={"User-Agent": "Mozilla/5.0 TradingSimulator/1.0"},
            follow_redirects=True,
        ) as client:
            resp = client.get(url)

        if resp.status_code != 200:
            raise ValueError(f"HTTP {resp.status_code} von {url}")

        soup = BeautifulSoup(resp.text, "html.parser")
        assets = []
        now = datetime.now(tz=BERLIN_TZ)

        # Typische LS-TC Tabellenstruktur (Selector kann angepasst werden)
        rows = soup.select("table.instrument-list tbody tr, .product-table tbody tr")
        if not rows:
            # Fallback: alle Links mit ISIN-Muster
            rows = soup.find_all("a", href=lambda h: h and len(h) > 10)

        for row in rows[:100]:  # Limit für V1
            asset = self._parse_row(row, category, now)
            if asset:
                assets.append(asset)

        return assets

    def _parse_row(
        self, row, category: str, scraped_at: datetime
    ) -> Optional[UniverseAsset]:
        """Parsed eine Tabellenzeile in ein UniverseAsset."""
        try:
            if hasattr(row, "find_all"):
                cells = row.find_all(["td", "th"])
                if len(cells) >= 2:
                    name = cells[0].get_text(strip=True)
                    # ISIN aus Link oder Text extrahieren
                    isin = None
                    link = row.find("a", href=True)
                    if link:
                        href = link.get("href", "")
                        # ISINs sind 12-stellig alphanumerisch
                        m = re.search(r"[A-Z]{2}[A-Z0-9]{10}", href)
                        if m:
                            isin = m.group(0)

                    symbol = isin or name[:10].replace(" ", "")
                    if not name or len(name) < 2:
                        return None

                    return UniverseAsset(
                        symbol=symbol,
                        name=name,
                        isin=isin,
                        category=category,
                        scraped_at=scraped_at,
                        source_url=link.get("href") if link else None,
                    )
        except Exception as e:
            logger.debug(f"LSUniverseScraper: Row-Parsing-Fehler: {e}")
        return None

    def _load_fallback(self) -> List[UniverseAsset]:
        """Lädt lokale Fallback-Datei wenn Scraping fehlschlägt."""
        if not self._fallback_path.exists():
            logger.warning(
                f"LSUniverseScraper: Fallback-Datei nicht gefunden: {self._fallback_path}"
            )
            return []

        try:
            with open(self._fallback_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            assets = []
            for entry in data:
                try:
                    assets.append(UniverseAsset(**entry))
                except Exception as e:
                    logger.debug(f"LSUniverseScraper: Fallback-Entry fehlerhaft: {e}")
            logger.info(
                f"LSUniverseScraper: {len(assets)} Assets aus Fallback geladen"
            )
            return assets
        except Exception as e:
            logger.error(f"LSUniverseScraper: Fallback-Datei konnte nicht gelesen werden: {e}")
            return []

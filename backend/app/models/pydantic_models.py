"""
Pydantic-Modelle für Validierung, API-Responses und interne Datenstrukturen.
Zeitzone: Europe/Berlin durchgehend.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field
import pytz

BERLIN_TZ = pytz.timezone("Europe/Berlin")


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class AssetCategory(str, Enum):
    STOCK = "stock"
    ETF_BROAD = "etf_broad"
    ETF_LEVERAGED = "etf_leveraged"
    ETF_COMMODITY = "etf_commodity"
    MONEY_MARKET = "money_market"
    BOND_ETF = "bond_etf"


class ProviderName(str, Enum):
    ALPACA = "alpaca"
    SCRAPING = "scraping"
    FALLBACK_STATIC = "fallback_static"


# ---------------------------------------------------------------------------
# Asset-Modelle
# ---------------------------------------------------------------------------

class AssetSeedConfig(BaseModel):
    """
    Eintrag in der festen Seed-Datei assets_seed.json.
    Repräsentiert ein handelbares Asset in V1.
    """
    name: str = Field(..., description="Anzeigename, z.B. 'MSCI World ETF'")
    symbol: str = Field(..., description="Primäres Handelssymbol (Alpaca oder intern)")
    isin: Optional[str] = Field(None, description="ISIN soweit bekannt")
    wkn: Optional[str] = Field(None, description="WKN soweit bekannt")
    category: AssetCategory
    currency: str = Field(default="EUR")
    alpaca_symbol: Optional[str] = Field(None, description="Symbol bei Alpaca, falls abweichend")
    fallback_url: Optional[str] = Field(None, description="Scraping-URL für Fallback-Provider")
    fallback_selector: Optional[str] = Field(None, description="CSS-Selektor oder JSON-Pfad für Preis-Scraping")
    note: Optional[str] = Field(None, description="Kommentar, z.B. 'Alpaca nicht verfügbar – Scraping primär'")


class Asset(BaseModel):
    """Normalisiertes Asset-Objekt für interne Verarbeitung."""
    symbol: str
    name: str
    category: AssetCategory
    currency: str = "EUR"
    isin: Optional[str] = None
    wkn: Optional[str] = None
    alpaca_symbol: Optional[str] = None
    fallback_url: Optional[str] = None
    fallback_selector: Optional[str] = None
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Universe-Modell (LS-Scraper Output)
# ---------------------------------------------------------------------------

class UniverseAsset(BaseModel):
    """
    Ein Asset aus dem täglich gescrapten Lang & Schwarz Universum.
    Noch kein Handelsobjekt, nur Rohdaten aus dem Scraper.
    """
    symbol: str
    name: str
    isin: Optional[str] = None
    category: Optional[str] = None
    last_price: Optional[float] = None
    currency: Optional[str] = None
    scraped_at: Optional[datetime] = None
    source_url: Optional[str] = None
    raw_data: Optional[dict] = None


# ---------------------------------------------------------------------------
# Kurs-Modelle
# ---------------------------------------------------------------------------

class PriceQuote(BaseModel):
    """
    Normalisiertes Preiszitat von einem Provider.
    Einheitliches Rückgabeformat aller DataProvider.
    """
    symbol: str
    price: float
    currency: str = "EUR"
    timestamp: datetime
    provider: ProviderName
    is_fallback: bool = False
    note: Optional[str] = None


class ProviderStatus(BaseModel):
    """Status eines einzelnen Providers."""
    provider: ProviderName
    is_available: bool
    last_checked: Optional[datetime] = None
    error_message: Optional[str] = None
    assets_available: int = 0
    assets_failed: int = 0


# ---------------------------------------------------------------------------
# App-Konfiguration
# ---------------------------------------------------------------------------

class AppConfig(BaseModel):
    """
    Laufzeitkonfiguration des Simulators.
    Werte kommen aus .env / Umgebungsvariablen, mit Defaults.
    """
    initial_capital: float = Field(default=10_000.0, description="Startkapital in EUR")
    rebalance_interval_minutes: int = Field(default=30, description="Rebalance-Intervall in Minuten")
    trading_start: str = Field(default="07:30", description="Handelsbeginn Europe/Berlin")
    trading_end: str = Field(default="23:00", description="Handelsende Europe/Berlin")
    eod_cashout_time: str = Field(default="22:55", description="EOD-Cash-Out-Zeit Europe/Berlin")
    fee_per_trade_eur: float = Field(default=1.0, description="Gebühr pro Kauf oder Verkauf in EUR")
    capital_gains_tax_rate: float = Field(default=0.30, description="Kapitalertragssteuer inkl. Soli + KiSt ~30%")
    timezone: str = Field(default="Europe/Berlin")
    alpaca_base_url: str = Field(default="https://data.alpaca.markets")
    num_assets: int = Field(default=10, description="Anzahl der gehandelten Assets (V1 fix)")

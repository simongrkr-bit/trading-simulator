"""
Basistests für Phase 1.
- Seed-Assets laden
- FixedAssetSelector
- Mapping-Datei
- PriceQuote-Normalisierung
- Provider-Fallback-Verhalten
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import pytz

# Pfad-Anpassung für Tests ohne Installation
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.models.pydantic_models import (
    Asset,
    AssetCategory,
    AssetSeedConfig,
    PriceQuote,
    ProviderName,
    ProviderStatus,
)
from app.selectors.fixed_selector import FixedAssetSelector
from app.providers.alpaca_provider import AlpacaProvider
from app.providers.scraping_provider import ScrapingFallbackProvider
from app.providers.provider_chain import ProviderChain

BERLIN_TZ = pytz.timezone("Europe/Berlin")
SEED_PATH = Path(__file__).parent.parent / "config" / "assets_seed.json"
MAPPING_PATH = Path(__file__).parent.parent / "config" / "symbol_mapping.json"


# ---------------------------------------------------------------------------
# Test: Seed-Assets laden
# ---------------------------------------------------------------------------

def test_seed_file_exists():
    assert SEED_PATH.exists(), f"Seed-Datei nicht gefunden: {SEED_PATH}"


def test_seed_file_valid_json():
    with open(SEED_PATH) as f:
        data = json.load(f)
    assert isinstance(data, list)
    assert len(data) == 10, f"Erwartet 10 Assets, gefunden: {len(data)}"


def test_seed_assets_valid_schema():
    with open(SEED_PATH) as f:
        data = json.load(f)
    for entry in data:
        seed = AssetSeedConfig(**entry)
        assert seed.symbol
        assert seed.name
        assert seed.category in [c.value for c in AssetCategory]


# ---------------------------------------------------------------------------
# Test: FixedAssetSelector
# ---------------------------------------------------------------------------

def test_fixed_selector_loads_10_assets():
    selector = FixedAssetSelector(seed_path=SEED_PATH)
    assets = selector.get_assets()
    assert len(assets) == 10


def test_fixed_selector_returns_asset_objects():
    selector = FixedAssetSelector(seed_path=SEED_PATH)
    assets = selector.get_assets()
    for a in assets:
        assert isinstance(a, Asset)
        assert a.symbol
        assert a.name


def test_fixed_selector_missing_file():
    with pytest.raises(FileNotFoundError):
        FixedAssetSelector(seed_path=Path("/nonexistent/path/assets.json"))


# ---------------------------------------------------------------------------
# Test: Mapping-Datei
# ---------------------------------------------------------------------------

def test_mapping_file_exists():
    assert MAPPING_PATH.exists(), f"Mapping-Datei nicht gefunden: {MAPPING_PATH}"


def test_mapping_file_valid_json():
    with open(MAPPING_PATH) as f:
        data = json.load(f)
    assert isinstance(data, dict)


def test_mapping_covers_all_seed_symbols():
    with open(SEED_PATH) as f:
        seed_data = json.load(f)
    with open(MAPPING_PATH) as f:
        mapping_data = json.load(f)

    seed_symbols = {entry["symbol"] for entry in seed_data}
    mapping_symbols = set(mapping_data.keys()) - {"_comment"}
    assert seed_symbols == mapping_symbols, (
        f"Symbole stimmen nicht überein.\n"
        f"Nur in Seed: {seed_symbols - mapping_symbols}\n"
        f"Nur in Mapping: {mapping_symbols - seed_symbols}"
    )


# ---------------------------------------------------------------------------
# Test: PriceQuote Normalisierung
# ---------------------------------------------------------------------------

def test_price_quote_creation():
    q = PriceQuote(
        symbol="AAPL",
        price=175.50,
        currency="USD",
        timestamp=datetime.now(tz=BERLIN_TZ),
        provider=ProviderName.ALPACA,
        is_fallback=False,
    )
    assert q.symbol == "AAPL"
    assert q.price == 175.50
    assert q.provider == ProviderName.ALPACA
    assert q.is_fallback is False


def test_price_quote_fallback_flag():
    q = PriceQuote(
        symbol="IWDA",
        price=85.20,
        currency="EUR",
        timestamp=datetime.now(tz=BERLIN_TZ),
        provider=ProviderName.SCRAPING,
        is_fallback=True,
        note="scraped from ls-tc.de",
    )
    assert q.is_fallback is True
    assert q.provider == ProviderName.SCRAPING


# ---------------------------------------------------------------------------
# Test: Provider-Fallback-Verhalten
# ---------------------------------------------------------------------------

def test_alpaca_provider_no_keys_returns_none():
    """Ohne API-Keys gibt AlpacaProvider None zurück."""
    provider = AlpacaProvider(api_key="", secret_key="")
    asset = Asset(
        symbol="APC",
        name="Apple",
        category=AssetCategory.STOCK,
        alpaca_symbol="AAPL",
    )
    result = provider.get_quote(asset)
    assert result is None


def test_alpaca_provider_no_alpaca_symbol_returns_none():
    """Asset ohne alpaca_symbol liefert None."""
    provider = AlpacaProvider(api_key="key", secret_key="secret")
    asset = Asset(
        symbol="IWDA",
        name="iShares MSCI World",
        category=AssetCategory.ETF_BROAD,
        alpaca_symbol=None,
    )
    result = provider.get_quote(asset)
    assert result is None


def test_scraping_provider_no_fallback_url_returns_none():
    """Asset ohne fallback_url liefert None."""
    provider = ScrapingFallbackProvider()
    asset = Asset(
        symbol="TEST",
        name="Test Asset",
        category=AssetCategory.ETF_BROAD,
        fallback_url=None,
    )
    result = provider.get_quote(asset)
    assert result is None


def test_provider_chain_uses_scraping_when_alpaca_fails():
    """
    ProviderChain soll Scraping-Fallback nutzen wenn Alpaca None zurückgibt.
    """
    alpaca = MagicMock()
    alpaca.get_quote.return_value = None

    scraping = MagicMock()
    scraping.get_quote.return_value = PriceQuote(
        symbol="IWDA",
        price=80.0,
        currency="EUR",
        timestamp=datetime.now(tz=BERLIN_TZ),
        provider=ProviderName.SCRAPING,
        is_fallback=True,
    )

    chain = ProviderChain(alpaca=alpaca, scraping=scraping)
    asset = Asset(
        symbol="IWDA",
        name="iShares MSCI World",
        category=AssetCategory.ETF_BROAD,
        alpaca_symbol="PROXY",
        fallback_url="https://example.com/IWDA",
    )
    result = chain.get_quote(asset)
    assert result is not None
    assert result.is_fallback is True
    assert result.provider == ProviderName.SCRAPING


def test_provider_chain_returns_none_when_both_fail():
    """Wenn beide Provider fehlschlagen, gibt die Chain None zurück."""
    alpaca = MagicMock()
    alpaca.get_quote.return_value = None
    scraping = MagicMock()
    scraping.get_quote.return_value = None

    chain = ProviderChain(alpaca=alpaca, scraping=scraping)
    asset = Asset(
        symbol="FAIL",
        name="Failing Asset",
        category=AssetCategory.ETF_BROAD,
        alpaca_symbol="FAIL",
        fallback_url="https://example.com/FAIL",
    )
    result = chain.get_quote(asset)
    assert result is None

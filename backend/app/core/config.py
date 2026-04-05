"""
Zentrale Konfiguration via Umgebungsvariablen / .env.
Wird einmalig beim Start geladen.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# .env aus backend/ laden
load_dotenv(dotenv_path=Path(__file__).parent.parent.parent / ".env")

BASE_DIR = Path(__file__).parent.parent.parent  # backend/


def _get(key: str, default: str | None = None) -> str | None:
    return os.environ.get(key, default)


# ---------------------------------------------------------------------------
# Alpaca
# ---------------------------------------------------------------------------
ALPACA_API_KEY: str = _get("ALPACA_API_KEY", "")
ALPACA_SECRET_KEY: str = _get("ALPACA_SECRET_KEY", "")
ALPACA_BASE_URL: str = _get("ALPACA_BASE_URL", "https://data.alpaca.markets")
ALPACA_FEED: str = _get("ALPACA_FEED", "iex")  # iex = kostenlos

# ---------------------------------------------------------------------------
# Simulator
# ---------------------------------------------------------------------------
INITIAL_CAPITAL: float = float(_get("INITIAL_CAPITAL", "10000.0"))
REBALANCE_INTERVAL_MINUTES: int = int(_get("REBALANCE_INTERVAL_MINUTES", "30"))
TRADING_START: str = _get("TRADING_START", "07:30")
TRADING_END: str = _get("TRADING_END", "23:00")
EOD_CASHOUT_TIME: str = _get("EOD_CASHOUT_TIME", "22:55")
FEE_PER_TRADE_EUR: float = float(_get("FEE_PER_TRADE_EUR", "1.0"))
CAPITAL_GAINS_TAX_RATE: float = float(_get("CAPITAL_GAINS_TAX_RATE", "0.30"))

# ---------------------------------------------------------------------------
# Dateipfade
# ---------------------------------------------------------------------------
ASSETS_SEED_PATH: Path = BASE_DIR / "config" / "assets_seed.json"
SYMBOL_MAPPING_PATH: Path = BASE_DIR / "config" / "symbol_mapping.json"
DB_PATH: str = str(BASE_DIR / "data" / "simulator.db")

# ---------------------------------------------------------------------------
# Scraper
# ---------------------------------------------------------------------------
LS_UNIVERSE_FALLBACK_PATH: Path = BASE_DIR / "config" / "ls_universe_fallback.json"
SCRAPER_TIMEOUT_SECONDS: int = int(_get("SCRAPER_TIMEOUT_SECONDS", "10"))

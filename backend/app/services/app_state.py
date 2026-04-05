"""
AppState: Zentraler Zustandscontainer für den laufenden Simulator.

Hält alle Singletons (SimulationEngine, StrategyEngine, ProviderChain, Selector)
und den aktuellen Simulationsstatus (running / stopped).

In Phase 5 wird dieser Container von API-Endpunkten und Scheduler genutzt.
"""
from __future__ import annotations

import logging
from datetime import datetime
from enum import Enum
from typing import Optional

import pytz

from app.core import config as cfg
from app.models.pydantic_models import AppConfig
from app.providers.alpaca_provider import AlpacaProvider
from app.providers.scraping_provider import ScrapingFallbackProvider
from app.providers.provider_chain import ProviderChain
from app.scraper.ls_scraper import LSUniverseScraper
from app.selectors.fixed_selector import FixedAssetSelector
from app.simulation.engine import SimulationEngine
from app.strategy.momentum import MomentumStrategy

logger = logging.getLogger(__name__)
BERLIN_TZ = pytz.timezone("Europe/Berlin")


class SimulatorStatus(str, Enum):
    STOPPED = "stopped"
    RUNNING = "running"


class AppState:
    """
    Einmaliger Zustandscontainer (Singleton via Modul-Level-Instanz).
    Wird beim Start der FastAPI-App initialisiert.
    """

    def __init__(self):
        self.status: SimulatorStatus = SimulatorStatus.STOPPED
        self.started_at: Optional[datetime] = None
        self.stopped_at: Optional[datetime] = None
        self.last_rebalance: Optional[datetime] = None
        self.last_eod: Optional[datetime] = None

        # Konfiguration
        self.config = AppConfig(
            initial_capital=cfg.INITIAL_CAPITAL,
            rebalance_interval_minutes=cfg.REBALANCE_INTERVAL_MINUTES,
            trading_start=cfg.TRADING_START,
            trading_end=cfg.TRADING_END,
            eod_cashout_time=cfg.EOD_CASHOUT_TIME,
            fee_per_trade_eur=cfg.FEE_PER_TRADE_EUR,
            capital_gains_tax_rate=cfg.CAPITAL_GAINS_TAX_RATE,
        )

        # Provider
        self.alpaca = AlpacaProvider(
            api_key=cfg.ALPACA_API_KEY,
            secret_key=cfg.ALPACA_SECRET_KEY,
            feed=cfg.ALPACA_FEED,
        )
        self.scraping = ScrapingFallbackProvider(timeout=cfg.SCRAPER_TIMEOUT_SECONDS)
        self.provider_chain = ProviderChain(alpaca=self.alpaca, scraping=self.scraping)

        # Asset-Selektor
        self.selector = FixedAssetSelector(seed_path=cfg.ASSETS_SEED_PATH)

        # Scraper
        self.scraper = LSUniverseScraper(fallback_path=cfg.LS_UNIVERSE_FALLBACK_PATH)

        # Simulation & Strategie
        self.engine = SimulationEngine(
            initial_capital=cfg.INITIAL_CAPITAL,
            fee_per_trade=cfg.FEE_PER_TRADE_EUR,
            tax_rate=cfg.CAPITAL_GAINS_TAX_RATE,
        )
        self.strategy = MomentumStrategy(top_n=3, min_score=0.0, equal_weight=True)

    def is_running(self) -> bool:
        return self.status == SimulatorStatus.RUNNING

    def start(self) -> None:
        self.status = SimulatorStatus.RUNNING
        self.started_at = datetime.now(tz=BERLIN_TZ)
        self.stopped_at = None
        logger.info(f"AppState: Simulator gestartet um {self.started_at}")

    def stop(self) -> None:
        self.status = SimulatorStatus.STOPPED
        self.stopped_at = datetime.now(tz=BERLIN_TZ)
        logger.info(f"AppState: Simulator gestoppt um {self.stopped_at}")

    def set_alpaca_keys(self, api_key: str, secret_key: str) -> bool:
        """
        Setzt Alpaca-Keys zur Laufzeit (ohne Neustart).
        Gibt True zurück wenn Keys nicht leer sind.
        """
        if not api_key or not secret_key:
            return False
        self.alpaca._api_key = api_key
        self.alpaca._secret_key = secret_key
        self.alpaca._available = True
        self.alpaca._last_error = None
        self.alpaca._stats = {"ok": 0, "failed": 0}
        logger.info("AppState: Alpaca-Keys gesetzt (Laufzeit)")
        return True

    def alpaca_key_configured(self) -> bool:
        """True wenn ein Key gesetzt ist (aus .env oder Laufzeit)."""
        return bool(self.alpaca._api_key and self.alpaca._secret_key)

    def reset(self, export_trades=None) -> list:
        """
        Setzt den Simulationszustand zurück.
        Gibt Trades (für Export) zurück, dann leert die Engine.
        """
        trades = self.engine.reset()
        self.status = SimulatorStatus.STOPPED
        self.started_at = None
        self.stopped_at = None
        self.last_rebalance = None
        self.last_eod = None
        # Strategie-Preishistorie ebenfalls zurücksetzen
        self.strategy = MomentumStrategy(
            top_n=3, min_score=0.0, equal_weight=True
        )
        logger.info("AppState: Reset abgeschlossen")
        return trades


# Modulweite Singleton-Instanz
state = AppState()

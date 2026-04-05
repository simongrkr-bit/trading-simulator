"""
Tests für Phase 4–8:
- Gebührenberechnung
- EOD-Cash-Out
- Reset-Logik
- Backlog-Export
- Strategie-Scoring
- Scheduler-Hilfsfunktionen
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import pytz

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.models.pydantic_models import Asset, AssetCategory, PriceQuote, ProviderName
from app.simulation.engine import SimulationEngine, TradeRecord
from app.strategy.momentum import MomentumStrategy
from app.storage.backlog import BacklogService, ExportService
from app.models.db_models import init_db

BERLIN_TZ = pytz.timezone("Europe/Berlin")

# Testdatenbank (in-memory nicht direkt mit SQLite unterstützt via Dateiname,
# daher temporäre Test-DB)
TEST_DB = "/tmp/test_simulator.db"


def make_asset(symbol="AAPL", category=AssetCategory.STOCK) -> Asset:
    return Asset(
        symbol=symbol,
        name=f"Test {symbol}",
        category=category,
        alpaca_symbol=symbol,
    )


def make_engine(capital=10_000.0, fee=1.0, tax=0.30) -> SimulationEngine:
    return SimulationEngine(
        initial_capital=capital,
        fee_per_trade=fee,
        tax_rate=tax,
    )


# ===========================================================================
# Tests: Gebührenberechnung
# ===========================================================================

class TestFees:

    def test_buy_deducts_fee(self):
        engine = make_engine()
        asset = make_asset()
        record = engine.buy(asset, price=100.0, amount_eur=500.0)

        assert record is not None
        assert record.fee_eur == 1.0
        # Cash = 10000 - 500 (Kaufbetrag) - 1 (Gebühr)
        assert abs(record.cash_after - 9499.0) < 0.01

    def test_sell_deducts_fee_no_gain(self):
        """Verkauf ohne Gewinn: nur 1€ Gebühr, keine Steuer."""
        engine = make_engine()
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=1000.0)
        # Zum selben Preis verkaufen → kein Gewinn
        record = engine.sell(asset, price=100.0)

        assert record is not None
        # Gebühr = 1€, Steuer = 0 (kein Gewinn)
        assert record.fee_eur == 1.0

    def test_sell_with_gain_applies_tax(self):
        """Verkauf mit Gewinn: 30% Steuer auf Gewinn."""
        engine = make_engine(fee=1.0, tax=0.30)
        asset = make_asset()
        # Kaufe 10 Stück à 100€ = 1000€ + 1€ Gebühr
        engine.buy(asset, price=100.0, amount_eur=1000.0)
        qty = engine.positions[asset.symbol].quantity  # ~10 Stück

        # Verkaufe zum doppelten Preis
        record = engine.sell(asset, price=200.0)

        assert record is not None
        gain = (200.0 - 100.0) * qty
        expected_tax = gain * 0.30
        # fee_eur im Record enthält Gebühr + Steuer
        assert abs(record.fee_eur - (1.0 + expected_tax)) < 0.01

    def test_buy_insufficient_cash(self):
        """Kauf mit zu wenig Cash gibt None zurück."""
        engine = make_engine(capital=100.0)
        asset = make_asset()
        record = engine.buy(asset, price=100.0, amount_eur=200.0)
        assert record is None
        assert engine.cash == 100.0  # Cash unverändert

    def test_fee_1_eur_default(self):
        """Default-Gebühr ist 1€."""
        engine = make_engine()
        assert engine._fee == 1.0

    def test_multiple_buys_accumulate_position(self):
        """Mehrere Käufe desselben Assets summieren Menge."""
        engine = make_engine()
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=500.0)
        qty1 = engine.positions[asset.symbol].quantity
        engine.buy(asset, price=100.0, amount_eur=500.0)
        qty2 = engine.positions[asset.symbol].quantity
        assert qty2 > qty1


# ===========================================================================
# Tests: EOD-Cash-Out
# ===========================================================================

class TestEOD:

    def test_liquidate_all_clears_positions(self):
        """EOD-Cash-Out liquidiert alle offenen Positionen."""
        engine = make_engine()
        a1 = make_asset("AAPL")
        a2 = make_asset("GLD", AssetCategory.ETF_COMMODITY)
        engine.buy(a1, price=150.0, amount_eur=2000.0)
        engine.buy(a2, price=180.0, amount_eur=2000.0)

        assert len(engine.positions) == 2

        quotes = {"AAPL": 155.0, "GLD": 185.0}
        records = engine.liquidate_all(quotes)

        assert len(records) == 2
        assert len(engine.positions) == 0

    def test_liquidate_all_uses_last_price_when_quote_missing(self):
        """EOD ohne Kurs für ein Asset: letzter bekannter Preis wird genutzt."""
        engine = make_engine()
        asset = make_asset("IWDA", AssetCategory.ETF_BROAD)
        engine.buy(asset, price=80.0, amount_eur=1000.0)

        records = engine.liquidate_all({})  # kein Kurs übergeben

        assert len(records) == 1
        assert records[0].action == "EOD_SELL"
        assert records[0].price == 80.0  # letzter bekannter Preis

    def test_liquidate_empty_portfolio_returns_empty(self):
        """EOD ohne offene Positionen gibt leere Liste zurück."""
        engine = make_engine()
        records = engine.liquidate_all({})
        assert records == []

    def test_eod_sell_action_label(self):
        """EOD-Verkäufe haben action='EOD_SELL'."""
        engine = make_engine()
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=500.0)
        records = engine.liquidate_all({"AAPL": 100.0})
        assert records[0].action == "EOD_SELL"

    def test_cash_increases_after_eod(self):
        """Nach EOD ist der Cash-Bestand höher als Portfolio-Value vorher."""
        engine = make_engine(capital=10_000.0)
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=5000.0)
        cash_before_eod = engine.cash
        pv_before = engine.portfolio_value

        engine.liquidate_all({"AAPL": 100.0})

        # Nach EOD: Cash > cash_before_eod (Position wurde zu Cash)
        assert engine.cash > cash_before_eod
        assert len(engine.positions) == 0


# ===========================================================================
# Tests: Reset-Logik
# ===========================================================================

class TestReset:

    def test_reset_restores_initial_capital(self):
        engine = make_engine(capital=10_000.0)
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=5000.0)
        engine.reset()
        assert engine.cash == 10_000.0

    def test_reset_clears_positions(self):
        engine = make_engine()
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=1000.0)
        engine.reset()
        assert len(engine.positions) == 0

    def test_reset_returns_all_trades_plus_reset_record(self):
        engine = make_engine()
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=1000.0)
        engine.sell(asset, price=110.0)

        trades = engine.reset()

        # 2 normale Trades + 1 RESET-Record
        assert len(trades) == 3
        assert trades[-1].action == "RESET"

    def test_reset_clears_trade_history(self):
        engine = make_engine()
        asset = make_asset()
        engine.buy(asset, price=100.0, amount_eur=1000.0)
        engine.reset()
        assert engine.trades == []


# ===========================================================================
# Tests: Backlog-Export
# ===========================================================================

class TestBacklogExport:

    def setup_method(self):
        """Test-DB initialisieren."""
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)
        init_db(db_path=TEST_DB)
        # BacklogService auf Test-DB umleiten
        from app.storage import backlog as bl
        from app.models.db_models import get_engine as ge
        bl._engine = ge(TEST_DB)

    def teardown_method(self):
        if os.path.exists(TEST_DB):
            os.remove(TEST_DB)

    def test_append_and_retrieve_trade(self):
        record = TradeRecord(
            timestamp=datetime.now(tz=BERLIN_TZ),
            trade_day="2026-01-01",
            asset_name="Apple",
            symbol="AAPL",
            action="BUY",
            quantity=5.0,
            price=150.0,
            fee_eur=1.0,
            cash_before=10_000.0,
            cash_after=9249.0,
            position_after=5.0,
            portfolio_value_after=10000.0,
        )
        BacklogService.append_trade(record)
        trades = BacklogService.get_all_trades()
        assert len(trades) == 1
        assert trades[0].symbol == "AAPL"
        assert trades[0].action == "BUY"

    def test_night_cash_upsert(self):
        BacklogService.append_night_cash("2026-01-01", 9800.0, -200.0, 9800.0)
        BacklogService.append_night_cash("2026-01-01", 9900.0, -100.0, 9900.0)  # Update
        entries = BacklogService.get_all_night_cash()
        assert len(entries) == 1
        assert entries[0].end_of_day_cash == 9900.0

    def test_csv_export_contains_header(self):
        record = TradeRecord(
            timestamp=datetime.now(tz=BERLIN_TZ),
            trade_day="2026-01-01",
            asset_name="Gold",
            symbol="IGLN",
            action="EOD_SELL",
            quantity=2.0,
            price=85.0,
            fee_eur=1.0,
            cash_before=9000.0,
            cash_after=9170.0,
            position_after=0.0,
            portfolio_value_after=9170.0,
        )
        BacklogService.append_trade(record)
        csv = ExportService.export_csv()
        assert "timestamp" in csv
        assert "IGLN" in csv
        assert "EOD_SELL" in csv

    def test_json_export_valid_structure(self):
        record = TradeRecord(
            timestamp=datetime.now(tz=BERLIN_TZ),
            trade_day="2026-01-01",
            asset_name="DAX ETF",
            symbol="DBXD",
            action="BUY",
            quantity=10.0,
            price=120.0,
            fee_eur=1.0,
            cash_before=10000.0,
            cash_after=8799.0,
            position_after=10.0,
            portfolio_value_after=10000.0,
        )
        BacklogService.append_trade(record)
        json_str = ExportService.export_json()
        data = json.loads(json_str)
        assert "trades" in data
        assert "night_cash" in data
        assert "exported_at" in data
        assert data["trades"][0]["symbol"] == "DBXD"

    def test_clear_all_empties_backlog(self):
        record = TradeRecord(
            timestamp=datetime.now(tz=BERLIN_TZ),
            trade_day="2026-01-01",
            asset_name="X",
            symbol="X",
            action="BUY",
            quantity=1.0,
            price=100.0,
            fee_eur=1.0,
            cash_before=10000.0,
            cash_after=9899.0,
            position_after=1.0,
            portfolio_value_after=10000.0,
        )
        BacklogService.append_trade(record)
        BacklogService.clear_all()
        assert BacklogService.get_trade_count() == 0


# ===========================================================================
# Tests: Strategie
# ===========================================================================

class TestMomentumStrategy:

    def _make_quote(self, symbol, price) -> PriceQuote:
        return PriceQuote(
            symbol=symbol,
            price=price,
            currency="EUR",
            timestamp=datetime.now(tz=BERLIN_TZ),
            provider=ProviderName.ALPACA,
        )

    def test_scoring_returns_scores_for_all_assets(self):
        strategy = MomentumStrategy()
        assets = {s: make_asset(s) for s in ["AAPL", "GLD", "TQQQ"]}
        quotes = [self._make_quote(s, p) for s, p in [("AAPL", 150), ("GLD", 180), ("TQQQ", 50)]]

        decision = strategy.decide_rebalance(
            quotes=quotes,
            assets_by_symbol=assets,
            current_positions={},
            available_cash=10000.0,
            portfolio_value=10000.0,
        )
        # Erster Zyklus: alle Momentums 0 → trotzdem Scores berechnet
        assert decision is not None
        assert len(decision.scores) == 3

    def test_positive_momentum_leads_to_buy(self):
        """Asset mit steigendem Preis soll zum Kauf führen."""
        strategy = MomentumStrategy(top_n=1, min_score=-999)
        assets = {s: make_asset(s) for s in ["AAPL", "GLD"]}

        # Erster Zyklus (Preishistorie aufbauen)
        q1 = [self._make_quote("AAPL", 100), self._make_quote("GLD", 100)]
        strategy.decide_rebalance(
            quotes=q1, assets_by_symbol=assets,
            current_positions={}, available_cash=10000.0, portfolio_value=10000.0,
        )

        # Zweiter Zyklus: AAPL steigt, GLD fällt
        q2 = [self._make_quote("AAPL", 110), self._make_quote("GLD", 90)]
        decision = strategy.decide_rebalance(
            quotes=q2, assets_by_symbol=assets,
            current_positions={}, available_cash=10000.0, portfolio_value=10000.0,
        )

        # AAPL sollte top sein
        assert len(decision.buy) > 0
        top_sym = decision.buy[0][0].symbol
        assert top_sym == "AAPL"

    def test_all_negative_momentum_holds_cash(self):
        """Alle Assets fallen → Cash halten (min_score=0)."""
        strategy = MomentumStrategy(top_n=3, min_score=0.0)
        assets = {s: make_asset(s) for s in ["A", "B", "C"]}

        # Erster Zyklus
        q1 = [self._make_quote(s, 100) for s in ["A", "B", "C"]]
        strategy.decide_rebalance(
            quotes=q1, assets_by_symbol=assets,
            current_positions={}, available_cash=10000.0, portfolio_value=10000.0,
        )

        # Alle fallen
        q2 = [self._make_quote(s, 90) for s in ["A", "B", "C"]]
        decision = strategy.decide_rebalance(
            quotes=q2, assets_by_symbol=assets,
            current_positions={}, available_cash=10000.0, portfolio_value=10000.0,
        )

        assert len(decision.buy) == 0


# ===========================================================================
# Tests: Scheduler-Hilfsfunktionen
# ===========================================================================

class TestSchedulerHelpers:

    def test_is_trading_time_weekday_in_window(self):
        from app.scheduler.scheduler import is_trading_time
        from unittest.mock import patch

        # Simuliere Dienstag 12:00 Berlin
        berlin = pytz.timezone("Europe/Berlin")
        tuesday_noon = datetime(2026, 4, 7, 12, 0, 0, tzinfo=berlin)  # Dienstag

        with patch("app.scheduler.scheduler.datetime") as mock_dt:
            mock_dt.now.return_value = tuesday_noon
            result = is_trading_time("07:30", "23:00")
        assert result is True

    def test_is_trading_time_weekend_false(self):
        from app.scheduler.scheduler import is_trading_time
        from unittest.mock import patch

        berlin = pytz.timezone("Europe/Berlin")
        saturday = datetime(2026, 4, 11, 12, 0, 0, tzinfo=berlin)  # Samstag

        with patch("app.scheduler.scheduler.datetime") as mock_dt:
            mock_dt.now.return_value = saturday
            result = is_trading_time("07:30", "23:00")
        assert result is False

    def test_is_trading_time_before_open_false(self):
        from app.scheduler.scheduler import is_trading_time
        from unittest.mock import patch

        berlin = pytz.timezone("Europe/Berlin")
        early = datetime(2026, 4, 7, 6, 0, 0, tzinfo=berlin)

        with patch("app.scheduler.scheduler.datetime") as mock_dt:
            mock_dt.now.return_value = early
            result = is_trading_time("07:30", "23:00")
        assert result is False

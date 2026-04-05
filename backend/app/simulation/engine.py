"""
SimulationEngine: Verwaltet das virtuelle Portfolio.

Verantwortlichkeiten:
- Positionen kaufen/verkaufen mit Gebühren
- Cash-Bestand tracken
- EOD-Cash-Out: alle Positionen vollständig liquidieren
- Kapitalertragssteuer bei Gewinn berechnen
- Keine echten Orders, kein Broker, nur Simulation
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

import pytz

from app.models.pydantic_models import Asset, PriceQuote

logger = logging.getLogger(__name__)
BERLIN_TZ = pytz.timezone("Europe/Berlin")


@dataclass
class Position:
    """Offene Position im virtuellen Portfolio."""
    symbol: str
    asset_name: str
    quantity: float
    avg_buy_price: float        # durchschnittlicher Einstandspreis
    last_price: float
    category: str

    @property
    def market_value(self) -> float:
        return self.quantity * self.last_price

    @property
    def unrealized_pnl(self) -> float:
        return (self.last_price - self.avg_buy_price) * self.quantity


@dataclass
class TradeRecord:
    """Einzelner simulierter Trade für das Backlog."""
    timestamp: datetime
    trade_day: str
    asset_name: str
    symbol: str
    action: str          # BUY / SELL / EOD_SELL / RESET
    quantity: float
    price: float
    fee_eur: float
    cash_before: float
    cash_after: float
    position_after: float
    portfolio_value_after: float
    note: str = ""


class SimulationEngine:
    """
    Virtuelles Portfolio mit Gebühren und EOD-Liquidation.

    Annahmen (dokumentiert):
    - Alle Kurse werden als EUR behandelt (Alpaca-Proxies liefern USD,
      werden in Phase 4 ohne Währungsumrechnung als Preis-Proxy genutzt –
      für ein korrektes V2 wäre FX-Umrechnung nötig)
    - Fractional Shares erlaubt (kein Roundlot-Zwang für MVP)
    - Steuern werden nur beim Verkauf mit Gewinn abgezogen
    - Keine Short-Positionen in V1
    """

    def __init__(
        self,
        initial_capital: float,
        fee_per_trade: float,
        tax_rate: float,
    ):
        self._initial_capital = initial_capital
        self._fee = fee_per_trade
        self._tax_rate = tax_rate

        self._cash: float = initial_capital
        self._positions: Dict[str, Position] = {}
        self._trades: List[TradeRecord] = []
        self._start_time: Optional[datetime] = None

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def cash(self) -> float:
        return self._cash

    @property
    def positions(self) -> Dict[str, Position]:
        return dict(self._positions)

    @property
    def trades(self) -> List[TradeRecord]:
        return list(self._trades)

    @property
    def portfolio_value(self) -> float:
        """Gesamtwert: Cash + Marktwert aller Positionen."""
        return self._cash + sum(p.market_value for p in self._positions.values())

    @property
    def total_return_pct(self) -> float:
        if self._initial_capital == 0:
            return 0.0
        return ((self.portfolio_value - self._initial_capital) / self._initial_capital) * 100

    # ------------------------------------------------------------------
    # Kern-Operationen
    # ------------------------------------------------------------------

    def buy(self, asset: Asset, price: float, amount_eur: float) -> Optional[TradeRecord]:
        """
        Kauft soviel wie möglich vom Asset für den gegebenen EUR-Betrag.
        Gibt None zurück wenn nicht genug Cash vorhanden.
        """
        if price <= 0:
            logger.warning(f"SimulationEngine.buy: Ungültiger Preis {price} für {asset.symbol}")
            return None

        total_cost = amount_eur + self._fee
        if total_cost > self._cash:
            logger.info(
                f"SimulationEngine: Nicht genug Cash für {asset.symbol} "
                f"(benötigt {total_cost:.2f}, verfügbar {self._cash:.2f})"
            )
            return None

        quantity = amount_eur / price
        cash_before = self._cash
        self._cash -= total_cost

        # Position aktualisieren
        if asset.symbol in self._positions:
            pos = self._positions[asset.symbol]
            total_qty = pos.quantity + quantity
            pos.avg_buy_price = (
                (pos.avg_buy_price * pos.quantity + price * quantity) / total_qty
            )
            pos.quantity = total_qty
            pos.last_price = price
        else:
            self._positions[asset.symbol] = Position(
                symbol=asset.symbol,
                asset_name=asset.name,
                quantity=quantity,
                avg_buy_price=price,
                last_price=price,
                category=asset.category.value,
            )

        now = datetime.now(tz=BERLIN_TZ)
        record = TradeRecord(
            timestamp=now,
            trade_day=now.strftime("%Y-%m-%d"),
            asset_name=asset.name,
            symbol=asset.symbol,
            action="BUY",
            quantity=quantity,
            price=price,
            fee_eur=self._fee,
            cash_before=cash_before,
            cash_after=self._cash,
            position_after=self._positions[asset.symbol].quantity,
            portfolio_value_after=self.portfolio_value,
        )
        self._trades.append(record)
        logger.info(
            f"BUY  {asset.symbol:6} qty={quantity:.4f} @ {price:.4f} "
            f"fee={self._fee:.2f} cash={self._cash:.2f}"
        )
        return record

    def sell(
        self,
        asset: Asset,
        price: float,
        quantity: Optional[float] = None,
        action: str = "SELL",
    ) -> Optional[TradeRecord]:
        """
        Verkauft eine Position (komplett oder teilweise).
        Berechnet Kapitalertragssteuer bei Gewinn.
        """
        if asset.symbol not in self._positions:
            logger.debug(f"SimulationEngine.sell: Keine Position in {asset.symbol}")
            return None

        pos = self._positions[asset.symbol]
        qty = quantity if quantity is not None else pos.quantity

        if qty <= 0 or price <= 0:
            return None

        gross_proceeds = qty * price
        gain = (price - pos.avg_buy_price) * qty
        tax = max(0.0, gain * self._tax_rate)
        net_proceeds = gross_proceeds - self._fee - tax

        cash_before = self._cash
        self._cash += net_proceeds

        # Position reduzieren oder entfernen
        pos.quantity -= qty
        pos.last_price = price
        if pos.quantity < 1e-8:
            del self._positions[asset.symbol]
            position_after = 0.0
        else:
            position_after = pos.quantity

        note = ""
        if tax > 0:
            note = f"Steuer={tax:.2f}€ (Gewinn={gain:.2f}€)"

        now = datetime.now(tz=BERLIN_TZ)
        record = TradeRecord(
            timestamp=now,
            trade_day=now.strftime("%Y-%m-%d"),
            asset_name=asset.name,
            symbol=asset.symbol,
            action=action,
            quantity=qty,
            price=price,
            fee_eur=self._fee + tax,
            cash_before=cash_before,
            cash_after=self._cash,
            position_after=position_after,
            portfolio_value_after=self.portfolio_value,
            note=note,
        )
        self._trades.append(record)
        logger.info(
            f"{action} {asset.symbol:6} qty={qty:.4f} @ {price:.4f} "
            f"fee+tax={self._fee + tax:.2f} cash={self._cash:.2f}"
        )
        return record

    def update_price(self, symbol: str, price: float) -> None:
        """Aktualisiert den letzten Kurs einer Position (für Portfoliowert-Berechnung)."""
        if symbol in self._positions:
            self._positions[symbol].last_price = price

    def liquidate_all(self, quotes: Dict[str, float]) -> List[TradeRecord]:
        """
        EOD-Cash-Out: Alle offenen Positionen zum aktuellen Kurs verkaufen.
        Gibt eine leere Liste zurück wenn keine Positionen vorhanden.
        """
        if not self._positions:
            logger.info("SimulationEngine.liquidate_all: Keine offenen Positionen")
            return []

        records = []
        symbols = list(self._positions.keys())

        for symbol in symbols:
            pos = self._positions.get(symbol)
            if pos is None:
                continue
            price = quotes.get(symbol)
            if price is None or price <= 0:
                logger.warning(
                    f"SimulationEngine EOD: Kein Kurs für {symbol} – "
                    f"verwende letzten bekannten Preis {pos.last_price:.4f}"
                )
                price = pos.last_price

            # Dummy-Asset für sell()-Aufruf
            from app.models.pydantic_models import AssetCategory
            dummy = Asset(
                symbol=symbol,
                name=pos.asset_name,
                category=AssetCategory(pos.category),
            )
            record = self.sell(dummy, price, action="EOD_SELL")
            if record:
                records.append(record)

        logger.info(
            f"EOD-Cash-Out: {len(records)} Positionen liquidiert, "
            f"Cash={self._cash:.2f}€"
        )
        return records

    def reset(self) -> List[TradeRecord]:
        """
        Setzt den Simulationszustand zurück.
        Gibt alle bisherigen Trades zurück (für Export vor dem Leeren).
        """
        old_trades = list(self._trades)

        now = datetime.now(tz=BERLIN_TZ)
        reset_record = TradeRecord(
            timestamp=now,
            trade_day=now.strftime("%Y-%m-%d"),
            asset_name="",
            symbol="RESET",
            action="RESET",
            quantity=0,
            price=0,
            fee_eur=0,
            cash_before=self._cash,
            cash_after=self._initial_capital,
            position_after=0,
            portfolio_value_after=self._initial_capital,
            note=f"Reset – Kapital zurückgesetzt auf {self._initial_capital:.2f}€",
        )
        old_trades.append(reset_record)

        # Zustand leeren
        self._cash = self._initial_capital
        self._positions = {}
        self._trades = []
        self._start_time = None

        logger.info(f"SimulationEngine: Reset – Kapital={self._initial_capital:.2f}€")
        return old_trades

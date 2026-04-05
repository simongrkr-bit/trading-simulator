"""
BacklogService: Persistiert simulierte Trades und NightCash-Einträge in SQLite.
ExportService: Exportiert das Backlog als CSV oder JSON.

Beide Services arbeiten auf derselben SQLite-DB (via SQLAlchemy).
Thread-safe durch SQLAlchemy-Session-Management.
"""
from __future__ import annotations

import csv
import io
import json
import logging
from datetime import datetime
from typing import List, Optional

import pytz
from sqlalchemy.orm import Session

from app.core import config as cfg
from app.models.db_models import NightCashEntryDB, TradeLogDB, get_engine
from app.simulation.engine import TradeRecord

logger = logging.getLogger(__name__)
BERLIN_TZ = pytz.timezone("Europe/Berlin")

_engine = get_engine(cfg.DB_PATH)


class BacklogService:
    """Schreibt Trade- und NightCash-Einträge in SQLite."""

    @staticmethod
    def append_trade(record: TradeRecord) -> None:
        """Speichert einen TradeRecord in der DB."""
        try:
            with Session(_engine) as session:
                entry = TradeLogDB(
                    timestamp=record.timestamp,
                    trade_day=record.trade_day,
                    asset_name=record.asset_name,
                    symbol=record.symbol,
                    action=record.action,
                    quantity=record.quantity,
                    price=record.price,
                    fee_eur=record.fee_eur,
                    cash_before=record.cash_before,
                    cash_after=record.cash_after,
                    position_after=record.position_after,
                    portfolio_value_after=record.portfolio_value_after,
                    note=record.note,
                )
                session.add(entry)
                session.commit()
        except Exception as e:
            logger.error(f"BacklogService.append_trade: {e}")

    @staticmethod
    def append_night_cash(
        trade_day: str,
        end_of_day_cash: float,
        realized_day_pnl: float,
        total_equity_end: float,
    ) -> None:
        """Speichert den nächtlichen Cashbestand."""
        try:
            with Session(_engine) as session:
                # Upsert: existierenden Eintrag überschreiben
                existing = session.query(NightCashEntryDB).filter_by(
                    trade_day=trade_day
                ).first()
                if existing:
                    existing.end_of_day_cash = end_of_day_cash
                    existing.realized_day_pnl = realized_day_pnl
                    existing.total_equity_end = total_equity_end
                else:
                    entry = NightCashEntryDB(
                        trade_day=trade_day,
                        end_of_day_cash=end_of_day_cash,
                        realized_day_pnl=realized_day_pnl,
                        total_equity_end=total_equity_end,
                    )
                    session.add(entry)
                session.commit()
        except Exception as e:
            logger.error(f"BacklogService.append_night_cash: {e}")

    @staticmethod
    def get_all_trades() -> List[TradeLogDB]:
        """Gibt alle Trade-Einträge zurück."""
        try:
            with Session(_engine) as session:
                return session.query(TradeLogDB).order_by(TradeLogDB.timestamp).all()
        except Exception as e:
            logger.error(f"BacklogService.get_all_trades: {e}")
            return []

    @staticmethod
    def get_all_night_cash() -> List[NightCashEntryDB]:
        """Gibt alle NightCash-Einträge zurück."""
        try:
            with Session(_engine) as session:
                return session.query(NightCashEntryDB).order_by(
                    NightCashEntryDB.trade_day
                ).all()
        except Exception as e:
            logger.error(f"BacklogService.get_all_night_cash: {e}")
            return []

    @staticmethod
    def clear_all() -> None:
        """Löscht alle Trade- und NightCash-Einträge (nach Export beim Reset)."""
        try:
            with Session(_engine) as session:
                session.query(TradeLogDB).delete()
                session.query(NightCashEntryDB).delete()
                session.commit()
            logger.info("BacklogService: Backlog gelöscht")
        except Exception as e:
            logger.error(f"BacklogService.clear_all: {e}")

    @staticmethod
    def get_trade_count() -> int:
        try:
            with Session(_engine) as session:
                return session.query(TradeLogDB).count()
        except Exception:
            return 0


class ExportService:
    """Exportiert das Backlog als CSV oder JSON (als String im Speicher)."""

    @staticmethod
    def export_csv() -> str:
        """Gibt das vollständige Backlog als CSV-String zurück."""
        trades = BacklogService.get_all_trades()
        night_cash = BacklogService.get_all_night_cash()

        output = io.StringIO()
        writer = csv.writer(output)

        # Trades-Sektion
        writer.writerow([
            "timestamp", "trade_day", "asset_name", "symbol", "action",
            "quantity", "price", "fee_eur", "cash_before", "cash_after",
            "position_after", "portfolio_value_after", "note"
        ])
        for t in trades:
            writer.writerow([
                t.timestamp.isoformat() if t.timestamp else "",
                t.trade_day, t.asset_name, t.symbol, t.action,
                f"{t.quantity:.6f}" if t.quantity else "0",
                f"{t.price:.4f}" if t.price else "0",
                f"{t.fee_eur:.2f}" if t.fee_eur else "0",
                f"{t.cash_before:.2f}" if t.cash_before else "0",
                f"{t.cash_after:.2f}" if t.cash_after else "0",
                f"{t.position_after:.6f}" if t.position_after else "0",
                f"{t.portfolio_value_after:.2f}" if t.portfolio_value_after else "0",
                t.note or "",
            ])

        # NightCash-Sektion (getrennt durch Leerzeile)
        writer.writerow([])
        writer.writerow(["--- NightCash Entries ---"])
        writer.writerow(["trade_day", "end_of_day_cash", "realized_day_pnl", "total_equity_end"])
        for nc in night_cash:
            writer.writerow([
                nc.trade_day,
                f"{nc.end_of_day_cash:.2f}",
                f"{nc.realized_day_pnl:.2f}" if nc.realized_day_pnl else "0",
                f"{nc.total_equity_end:.2f}" if nc.total_equity_end else "0",
            ])

        return output.getvalue()

    @staticmethod
    def export_json() -> str:
        """Gibt das vollständige Backlog als JSON-String zurück."""
        trades = BacklogService.get_all_trades()
        night_cash = BacklogService.get_all_night_cash()

        data = {
            "exported_at": datetime.now(tz=BERLIN_TZ).isoformat(),
            "trades": [
                {
                    "timestamp": t.timestamp.isoformat() if t.timestamp else None,
                    "trade_day": t.trade_day,
                    "asset_name": t.asset_name,
                    "symbol": t.symbol,
                    "action": t.action,
                    "quantity": t.quantity,
                    "price": t.price,
                    "fee_eur": t.fee_eur,
                    "cash_before": t.cash_before,
                    "cash_after": t.cash_after,
                    "position_after": t.position_after,
                    "portfolio_value_after": t.portfolio_value_after,
                    "note": t.note,
                }
                for t in trades
            ],
            "night_cash": [
                {
                    "trade_day": nc.trade_day,
                    "end_of_day_cash": nc.end_of_day_cash,
                    "realized_day_pnl": nc.realized_day_pnl,
                    "total_equity_end": nc.total_equity_end,
                }
                for nc in night_cash
            ],
        }
        return json.dumps(data, ensure_ascii=False, indent=2)

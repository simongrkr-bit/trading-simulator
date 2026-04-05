"""
SQLAlchemy ORM-Modelle für SQLite.
Nur Tabellen, die in Phase 1–3 gebraucht werden (universe_assets).
Backlog-Tabellen kommen in Phase 6.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Column, String, Float, Boolean, DateTime, JSON, Integer, create_engine
from sqlalchemy.orm import DeclarativeBase, Session


class Base(DeclarativeBase):
    pass


class UniverseAssetDB(Base):
    """Persistiertes Lang & Schwarz Universum-Asset."""
    __tablename__ = "universe_assets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String, nullable=False, index=True)
    name = Column(String, nullable=False)
    isin = Column(String, nullable=True)
    category = Column(String, nullable=True)
    last_price = Column(Float, nullable=True)
    currency = Column(String, default="EUR")
    scraped_at = Column(DateTime, nullable=True)
    source_url = Column(String, nullable=True)
    raw_data = Column(JSON, nullable=True)


# ---------------------------------------------------------------------------
# Platzhalter-Tabellen für spätere Phasen (noch nicht aktiv genutzt)
# ---------------------------------------------------------------------------

class TradeLogDB(Base):
    """
    Platzhalter: Backlog-Eintrag für simulierte Trades.
    Wird in Phase 6 vollständig implementiert.
    """
    __tablename__ = "trade_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, nullable=False)
    trade_day = Column(String, nullable=False)
    asset_name = Column(String, nullable=True)
    symbol = Column(String, nullable=False)
    action = Column(String, nullable=False)       # BUY / SELL / EOD_SELL / RESET
    quantity = Column(Float, nullable=True)
    price = Column(Float, nullable=True)
    fee_eur = Column(Float, default=1.0)
    cash_before = Column(Float, nullable=True)
    cash_after = Column(Float, nullable=True)
    position_after = Column(Float, nullable=True)
    portfolio_value_after = Column(Float, nullable=True)
    note = Column(String, nullable=True)


class NightCashEntryDB(Base):
    """
    Platzhalter: Nächtlicher Cashbestand zwischen Handelstagen.
    Wird in Phase 6 vollständig implementiert.
    """
    __tablename__ = "night_cash"

    id = Column(Integer, primary_key=True, autoincrement=True)
    trade_day = Column(String, nullable=False, unique=True)
    end_of_day_cash = Column(Float, nullable=False)
    realized_day_pnl = Column(Float, nullable=True)
    total_equity_end = Column(Float, nullable=True)


def get_engine(db_path: str = "data/simulator.db"):
    return create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})


def init_db(db_path: str = "data/simulator.db"):
    """Erstellt alle Tabellen falls nicht vorhanden."""
    engine = get_engine(db_path)
    Base.metadata.create_all(engine)
    return engine

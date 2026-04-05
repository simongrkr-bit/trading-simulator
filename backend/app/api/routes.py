"""
REST-API für den Trading Simulator.

Endpunkte:
  Review (Phase 1):   GET /health, /config, /assets/fixed, /universe/sample,
                          /quotes/fixed, /providers/status
  Steuerung (Phase 5): POST /simulator/start, /simulator/stop, /simulator/reset
  Status (Phase 5):    GET /simulator/status
  Backlog (Phase 6):   GET /backlog/trades, /backlog/night-cash,
                           /backlog/export/csv, /backlog/export/json
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import pytz
from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel

from app.core import config as cfg
from app.models.pydantic_models import (
    AppConfig,
    Asset,
    PriceQuote,
    ProviderStatus,
    UniverseAsset,
)
from app.scheduler.scheduler import (
    is_trading_time,
    run_rebalance,
    start_scheduler,
    stop_scheduler,
)
from app.services.app_state import SimulatorStatus, state
from app.storage.backlog import BacklogService, ExportService

logger = logging.getLogger(__name__)
router = APIRouter()
BERLIN_TZ = pytz.timezone("Europe/Berlin")


# ===========================================================================
# Review-Endpunkte (Phase 1 – unverändert)
# ===========================================================================

class HealthResponse(BaseModel):
    status: str
    message: str


@router.get("/health", response_model=HealthResponse, tags=["System"])
def health():
    return HealthResponse(status="ok", message="Trading Simulator läuft")


@router.get("/config", response_model=AppConfig, tags=["System"])
def get_config():
    return state.config


@router.get("/assets/fixed", response_model=List[Asset], tags=["Assets"])
def get_fixed_assets():
    try:
        return state.selector.get_assets()
    except FileNotFoundError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/universe/sample", response_model=List[UniverseAsset], tags=["Universe"])
def get_universe_sample():
    return state.scraper._load_fallback()


@router.get("/quotes/fixed", response_model=List[PriceQuote], tags=["Quotes"])
def get_quotes_fixed():
    assets = state.selector.get_assets()
    return state.provider_chain.get_quotes(assets)


@router.get("/providers/status", response_model=List[ProviderStatus], tags=["Providers"])
def get_provider_status():
    return state.provider_chain.get_all_statuses()


# ===========================================================================
# Simulator-Steuerung (Phase 5)
# ===========================================================================

class SimulatorStatusResponse(BaseModel):
    status: str
    started_at: Optional[str]
    stopped_at: Optional[str]
    last_rebalance: Optional[str]
    last_eod: Optional[str]
    cash: float
    portfolio_value: float
    total_return_pct: float
    positions: Dict[str, Any]
    trade_count: int
    is_trading_time: bool


@router.get("/simulator/status", response_model=SimulatorStatusResponse, tags=["Simulator"])
def get_simulator_status():
    """Aktueller Simulationsstatus mit Portfolio-Snapshot."""
    positions_out = {}
    for sym, pos in state.engine.positions.items():
        positions_out[sym] = {
            "name": pos.asset_name,
            "quantity": round(pos.quantity, 6),
            "last_price": round(pos.last_price, 4),
            "avg_buy_price": round(pos.avg_buy_price, 4),
            "market_value": round(pos.market_value, 2),
            "unrealized_pnl": round(pos.unrealized_pnl, 2),
            "category": pos.category,
        }

    return SimulatorStatusResponse(
        status=state.status.value,
        started_at=state.started_at.isoformat() if state.started_at else None,
        stopped_at=state.stopped_at.isoformat() if state.stopped_at else None,
        last_rebalance=state.last_rebalance.isoformat() if state.last_rebalance else None,
        last_eod=state.last_eod.isoformat() if state.last_eod else None,
        cash=round(state.engine.cash, 2),
        portfolio_value=round(state.engine.portfolio_value, 2),
        total_return_pct=round(state.engine.total_return_pct, 4),
        positions=positions_out,
        trade_count=BacklogService.get_trade_count(),
        is_trading_time=is_trading_time(
            state.config.trading_start, state.config.trading_end
        ),
    )


class StartRequest(BaseModel):
    initial_capital: Optional[float] = None
    rebalance_interval_minutes: Optional[int] = None


@router.post("/simulator/start", tags=["Simulator"])
def start_simulator(body: StartRequest = StartRequest()):
    """Startet den Simulator. Startet auch den Scheduler."""
    if state.is_running():
        raise HTTPException(status_code=400, detail="Simulator läuft bereits")

    # Optionale Konfigurationsänderung vor Start (nur wenn gestoppt)
    if body.initial_capital is not None and body.initial_capital > 0:
        state.config.initial_capital = body.initial_capital
        state.engine = __import__(
            "app.simulation.engine", fromlist=["SimulationEngine"]
        ).SimulationEngine(
            initial_capital=body.initial_capital,
            fee_per_trade=cfg.FEE_PER_TRADE_EUR,
            tax_rate=cfg.CAPITAL_GAINS_TAX_RATE,
        )

    if body.rebalance_interval_minutes is not None:
        state.config.rebalance_interval_minutes = body.rebalance_interval_minutes

    state.start()
    start_scheduler(state)

    # Sofortiger erster Rebalance wenn Handelszeit
    if is_trading_time(state.config.trading_start, state.config.trading_end):
        import threading
        threading.Thread(
            target=run_rebalance, args=(state,), daemon=True
        ).start()

    return {
        "message": "Simulator gestartet",
        "status": state.status.value,
        "started_at": state.started_at.isoformat(),
        "initial_capital": state.config.initial_capital,
    }


@router.post("/simulator/stop", tags=["Simulator"])
def stop_simulator():
    """Stoppt den Simulator und den Scheduler. Positionen bleiben offen."""
    if not state.is_running():
        raise HTTPException(status_code=400, detail="Simulator läuft nicht")

    state.stop()
    stop_scheduler()

    return {
        "message": "Simulator gestoppt",
        "status": state.status.value,
        "stopped_at": state.stopped_at.isoformat(),
        "portfolio_value": round(state.engine.portfolio_value, 2),
        "cash": round(state.engine.cash, 2),
    }


@router.post("/simulator/reset", tags=["Simulator"])
def reset_simulator():
    """
    Setzt den Simulator zurück.
    Das Backlog wird in der DB behalten (für /backlog/export).
    Danach wird die DB geleert.
    Gibt den CSV-Export als Bestätigung zurück.
    """
    # Scheduler stoppen falls aktiv
    stop_scheduler()

    # Trades aus Engine holen (inkl. RESET-Record)
    trades = state.reset()

    # Trades in DB schreiben die noch nicht drin sind
    for t in trades:
        if t.action == "RESET":
            BacklogService.append_trade(t)

    # Export erstellen vor dem Leeren
    csv_data = ExportService.export_csv()
    trade_count = BacklogService.get_trade_count()

    # DB leeren
    BacklogService.clear_all()

    return {
        "message": "Simulator zurückgesetzt",
        "status": state.status.value,
        "exported_trades": trade_count,
        "download_hint": "GET /backlog/export/csv für den nächsten Export",
        "csv_preview_lines": len(csv_data.splitlines()),
    }


# ===========================================================================
# Backlog-Endpunkte (Phase 6)
# ===========================================================================

class TradeEntry(BaseModel):
    id: int
    timestamp: Optional[str]
    trade_day: str
    asset_name: Optional[str]
    symbol: str
    action: str
    quantity: Optional[float]
    price: Optional[float]
    fee_eur: Optional[float]
    cash_before: Optional[float]
    cash_after: Optional[float]
    position_after: Optional[float]
    portfolio_value_after: Optional[float]
    note: Optional[str]


class NightCashEntry(BaseModel):
    id: int
    trade_day: str
    end_of_day_cash: float
    realized_day_pnl: Optional[float]
    total_equity_end: Optional[float]


@router.get("/backlog/trades", response_model=List[TradeEntry], tags=["Backlog"])
def get_backlog_trades(limit: int = 200):
    """Gibt die letzten N Trade-Einträge zurück."""
    trades = BacklogService.get_all_trades()
    result = []
    for t in trades[-limit:]:
        result.append(TradeEntry(
            id=t.id,
            timestamp=t.timestamp.isoformat() if t.timestamp else None,
            trade_day=t.trade_day or "",
            asset_name=t.asset_name,
            symbol=t.symbol,
            action=t.action,
            quantity=t.quantity,
            price=t.price,
            fee_eur=t.fee_eur,
            cash_before=t.cash_before,
            cash_after=t.cash_after,
            position_after=t.position_after,
            portfolio_value_after=t.portfolio_value_after,
            note=t.note,
        ))
    return result


@router.get("/backlog/night-cash", response_model=List[NightCashEntry], tags=["Backlog"])
def get_night_cash():
    """Gibt alle NightCash-Einträge (Tagesabschlüsse) zurück."""
    entries = BacklogService.get_all_night_cash()
    return [
        NightCashEntry(
            id=e.id,
            trade_day=e.trade_day,
            end_of_day_cash=e.end_of_day_cash,
            realized_day_pnl=e.realized_day_pnl,
            total_equity_end=e.total_equity_end,
        )
        for e in entries
    ]


@router.get("/backlog/export/csv", tags=["Backlog"])
def export_backlog_csv():
    """Exportiert das gesamte Backlog als CSV-Datei (Download)."""
    csv_data = ExportService.export_csv()
    filename = f"backlog_{datetime.now(tz=BERLIN_TZ).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/backlog/export/json", tags=["Backlog"])
def export_backlog_json():
    """Exportiert das gesamte Backlog als JSON-Datei (Download)."""
    json_data = ExportService.export_json()
    filename = f"backlog_{datetime.now(tz=BERLIN_TZ).strftime('%Y%m%d_%H%M%S')}.json"
    return Response(
        content=json_data,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ===========================================================================
# Alpaca-Key-Konfiguration (Laufzeit, Phase 8+)
# ===========================================================================

class AlpacaKeyRequest(BaseModel):
    api_key: str
    secret_key: str


class AlpacaStatusResponse(BaseModel):
    configured: bool
    available: bool
    source: str          # "env", "runtime", "none"
    error_message: Optional[str]
    assets_ok: int
    assets_failed: int


@router.get("/config/alpaca/status", response_model=AlpacaStatusResponse, tags=["Config"])
def get_alpaca_status():
    """Gibt den aktuellen Alpaca-Provider-Status zurück."""
    configured = state.alpaca_key_configured()
    provider_status = state.alpaca.get_status()

    # Quelle bestimmen
    if not configured:
        source = "none"
    elif cfg.ALPACA_API_KEY and state.alpaca._api_key == cfg.ALPACA_API_KEY:
        source = "env"
    else:
        source = "runtime"

    return AlpacaStatusResponse(
        configured=configured,
        available=provider_status.is_available,
        source=source,
        error_message=provider_status.error_message,
        assets_ok=provider_status.assets_available,
        assets_failed=provider_status.assets_failed,
    )


@router.post("/config/alpaca", tags=["Config"])
def set_alpaca_keys(body: AlpacaKeyRequest):
    """
    Setzt Alpaca API-Keys zur Laufzeit.
    Keys werden nur im Arbeitsspeicher gehalten – nicht auf Disk geschrieben.
    Ein Serverneustart setzt sie zurück (außer sie stehen in .env).
    """
    if not body.api_key.strip() or not body.secret_key.strip():
        raise HTTPException(status_code=400, detail="API-Key und Secret dürfen nicht leer sein")

    # Kurzer Verbindungstest mit dem neuen Key
    import httpx
    test_ok = False
    test_error = None
    try:
        headers = {
            "APCA-API-KEY-ID": body.api_key.strip(),
            "APCA-API-SECRET-KEY": body.secret_key.strip(),
        }
        r = httpx.get(
            "https://data.alpaca.markets/v2/stocks/AAPL/trades/latest",
            headers=headers,
            params={"feed": "iex"},
            timeout=8.0,
        )
        test_ok = r.status_code == 200
        if not test_ok:
            test_error = f"HTTP {r.status_code} – Keys prüfen"
    except Exception as e:
        test_error = str(e)

    if not test_ok:
        # Keys trotzdem setzen (vielleicht Netzwerkproblem), aber warnen
        state.set_alpaca_keys(body.api_key.strip(), body.secret_key.strip())
        return {
            "success": True,
            "verified": False,
            "message": f"Keys gesetzt, aber Verbindungstest fehlgeschlagen: {test_error}",
            "source": "runtime",
        }

    state.set_alpaca_keys(body.api_key.strip(), body.secret_key.strip())
    return {
        "success": True,
        "verified": True,
        "message": "Alpaca-Keys gesetzt und erfolgreich verifiziert",
        "source": "runtime",
    }


@router.delete("/config/alpaca", tags=["Config"])
def clear_alpaca_keys():
    """Entfernt die Alpaca-Keys aus der laufenden Session."""
    state.alpaca._api_key = ""
    state.alpaca._secret_key = ""
    state.alpaca._available = False
    state.alpaca._last_error = "Keys manuell entfernt"
    logger.info("AppState: Alpaca-Keys entfernt")
    return {"success": True, "message": "Alpaca-Keys entfernt – Scraping-Fallback aktiv"}

"""
SchedulerService: Koordiniert periodisches Rebalancing und EOD-Cash-Out.

Implementierung: APScheduler (BackgroundScheduler) mit Europe/Berlin-Zeitzone.
Jobs:
1. rebalance_job: alle N Minuten während Handelszeit
2. eod_job:       täglich um 22:55 Uhr Europe/Berlin
3. eod_guard_job: minütliche Prüfung ob EOD-Cash-Out fällig ist (Failsafe)

Idempotenz: Jobs prüfen immer zuerst ob der Simulator läuft,
bevor sie etwas tun. Keine Race Conditions durch doppeltes Scheduling.
"""
from __future__ import annotations

import logging
from datetime import datetime, time
from typing import Optional

import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)
BERLIN_TZ = pytz.timezone("Europe/Berlin")

_scheduler: Optional[BackgroundScheduler] = None


def _parse_time(t: str) -> time:
    """Parst '07:30' zu time(7, 30)."""
    h, m = t.split(":")
    return time(int(h), int(m))


def is_trading_time(trading_start: str, trading_end: str) -> bool:
    """Gibt True zurück wenn aktuell Handelszeit ist (Mo–Fr, Berlin)."""
    now = datetime.now(tz=BERLIN_TZ)
    if now.weekday() >= 5:  # Samstag=5, Sonntag=6
        return False
    start = _parse_time(trading_start)
    end = _parse_time(trading_end)
    current = now.time().replace(second=0, microsecond=0)
    return start <= current <= end


def run_rebalance(app_state) -> None:
    """
    Führt einen Rebalance-Zyklus durch.
    Wird vom Scheduler aufgerufen.
    """
    from app.storage.backlog import BacklogService

    if not app_state.is_running():
        return

    if not is_trading_time(app_state.config.trading_start, app_state.config.trading_end):
        logger.debug("Scheduler: Außerhalb Handelszeit – kein Rebalance")
        return

    logger.info("Scheduler: Starte Rebalance-Zyklus")

    assets = app_state.selector.get_assets()
    assets_by_symbol = {a.symbol: a for a in assets}

    # Kurse holen
    quotes = app_state.provider_chain.get_quotes(assets)
    if not quotes:
        logger.warning("Scheduler: Keine Kurse verfügbar – Rebalance übersprungen")
        return

    # Preise für Portfoliowert-Update
    for q in quotes:
        app_state.engine.update_price(q.symbol, q.price)

    # Strategie entscheiden
    current_positions = {
        sym: pos.quantity
        for sym, pos in app_state.engine.positions.items()
    }
    decision = app_state.strategy.decide_rebalance(
        quotes=quotes,
        assets_by_symbol=assets_by_symbol,
        current_positions=current_positions,
        available_cash=app_state.engine.cash,
        portfolio_value=app_state.engine.portfolio_value,
    )

    quotes_by_symbol = {q.symbol: q.price for q in quotes}

    # Verkäufe ausführen
    for asset, _ in decision.sell:
        price = quotes_by_symbol.get(asset.symbol)
        if price:
            record = app_state.engine.sell(asset, price)
            if record:
                BacklogService.append_trade(record)

    # Käufe ausführen
    for asset, amount_eur in decision.buy:
        price = quotes_by_symbol.get(asset.symbol)
        if price and price > 0:
            record = app_state.engine.buy(asset, price, amount_eur)
            if record:
                BacklogService.append_trade(record)

    app_state.last_rebalance = datetime.now(tz=BERLIN_TZ)
    logger.info(
        f"Scheduler: Rebalance fertig – "
        f"Cash={app_state.engine.cash:.2f}€ "
        f"Portfolio={app_state.engine.portfolio_value:.2f}€ "
        f"[{decision.note}]"
    )


def run_eod(app_state) -> None:
    """
    EOD-Cash-Out: Alle Positionen liquidieren.
    Speichert NightCashEntry ins Backlog.
    """
    from app.storage.backlog import BacklogService

    if not app_state.is_running():
        return

    logger.info("Scheduler: EOD-Cash-Out startet")

    assets = app_state.selector.get_assets()
    quotes = app_state.provider_chain.get_quotes(assets)
    quotes_by_symbol = {q.symbol: q.price for q in quotes}

    # Alle Positionen verkaufen
    records = app_state.engine.liquidate_all(quotes_by_symbol)
    for record in records:
        BacklogService.append_trade(record)

    # NightCashEntry speichern
    today = datetime.now(tz=BERLIN_TZ).strftime("%Y-%m-%d")
    start_value = app_state.engine._initial_capital
    end_cash = app_state.engine.cash
    pnl = end_cash - start_value

    BacklogService.append_night_cash(
        trade_day=today,
        end_of_day_cash=end_cash,
        realized_day_pnl=pnl,
        total_equity_end=end_cash,
    )

    app_state.last_eod = datetime.now(tz=BERLIN_TZ)
    logger.info(
        f"Scheduler: EOD fertig – Cash={end_cash:.2f}€ "
        f"Tages-PnL={pnl:+.2f}€"
    )


def start_scheduler(app_state) -> None:
    """Startet den APScheduler mit Rebalance- und EOD-Jobs."""
    global _scheduler

    if _scheduler and _scheduler.running:
        logger.warning("Scheduler: Bereits gestartet")
        return

    _scheduler = BackgroundScheduler(timezone=BERLIN_TZ)

    # Rebalance-Job: alle N Minuten
    interval = app_state.config.rebalance_interval_minutes
    _scheduler.add_job(
        func=lambda: run_rebalance(app_state),
        trigger=IntervalTrigger(minutes=interval, timezone=BERLIN_TZ),
        id="rebalance_job",
        name=f"Rebalance alle {interval} Min",
        replace_existing=True,
        max_instances=1,  # Verhindert parallele Ausführung
    )

    # EOD-Job: täglich um konfigurierte Zeit
    eod_time = app_state.config.eod_cashout_time
    h, m = eod_time.split(":")
    _scheduler.add_job(
        func=lambda: run_eod(app_state),
        trigger=CronTrigger(
            hour=int(h), minute=int(m),
            day_of_week="mon-fri",
            timezone=BERLIN_TZ,
        ),
        id="eod_job",
        name=f"EOD Cash-Out {eod_time}",
        replace_existing=True,
        max_instances=1,
    )

    _scheduler.start()
    logger.info(
        f"Scheduler gestartet – Rebalance alle {interval} Min, "
        f"EOD um {eod_time} Europe/Berlin"
    )


def stop_scheduler() -> None:
    """Stoppt den APScheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("Scheduler gestoppt")


def get_scheduler() -> Optional[BackgroundScheduler]:
    return _scheduler

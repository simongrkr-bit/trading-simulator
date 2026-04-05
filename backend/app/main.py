"""
FastAPI-Einstiegspunkt für den Trading Simulator.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import os

from app.api.routes import router
from app.core.logging_config import setup_logging
from app.models.db_models import init_db
from app.core import config as cfg
from app.scheduler.scheduler import stop_scheduler

# Logging konfigurieren
setup_logging(level=logging.INFO)
logger = logging.getLogger(__name__)

# DB initialisieren
init_db(db_path=cfg.DB_PATH)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Trading Simulator startet")
    yield
    # Sauberes Shutdown
    logger.info("Trading Simulator fährt herunter – Scheduler wird gestoppt")
    stop_scheduler()


app = FastAPI(
    title="Trading Simulator",
    description=(
        "Minimalistischer intraday Trading-Simulator. "
        "Nur ein Simulator – keine echte Brokeranbindung, keine echten Orders."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

# Statische Frontend-Dateien servieren (Phase 7)
# Nur wenn das build-Verzeichnis existiert
_frontend_build = os.path.join(
    os.path.dirname(__file__), "..", "..", "frontend", "dist"
)
if os.path.isdir(_frontend_build):
    app.mount("/", StaticFiles(directory=_frontend_build, html=True), name="frontend")
    logger.info(f"Frontend aus {_frontend_build} geladen")
